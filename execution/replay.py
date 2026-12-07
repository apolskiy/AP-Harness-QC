# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Records model responses and judge replies to disk and replays them in later runs.

Created: 2026-09-26
Last updated: 2026-12-07

This file contains the candidate side of the fixture store, ``record_fixture``
and ``load_fixture`` keyed by a ``FixtureKey`` and checked against
``hash_request``, with ``retire_stale_siblings`` and
``stored_observation_count``; the judge side, ``record_judgement`` and
``load_judgement`` keyed by a ``JudgementKey``; the ``FixtureMissing`` and
``FixtureStale`` errors a load raises, the first carrying the missing artifact,
kind ``recording`` or ``judgement``, for a file absent or unreadable; and
``fixture_credential_problems``, which reports any stored fixture carrying a
credential.

**Dispatch and the judge channel read and write it.** A live run with
recording on writes each observation here, and a replay run reads it back
instead of calling a provider. A missing or
stale fixture becomes a skip with its harness code, never a live call.

Specified by ``docs/design/tier2_execution.md`` section 7.

**Locating by identity keeps fixtures findable; verifying by hash keeps them
honest.** Without the hash, changing prompt composition would silently replay a
recorded answer to a **different question**, which is the same class of
corruption as an unmarked replay (A6) and considerably harder to notice.

**Every observation is stored and every observation is replayed.** A4 gives
three observations per case, and a live recording captures three genuinely
different responses. Replaying one of them three times would show zero variance
and falsely imply the model is deterministic, destroying the same-commit
reliability signal repeat observation exists to produce.
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Optional

from cmn.credentials import credential_shaped_name, credential_shaped_value
from cmn.missing_artifact import MissingArtifact
from execution.replayed_models import CANDIDATE_ROLE, JUDGEMENT_ROLE, note_replayed

logger = logging.getLogger(__name__)

_ENCODING: Final[str] = "utf-8"

# The hash covers the composed request and nothing else. Including the response
# would make every fixture stale the moment a model answered differently, which
# is the event replay exists to preserve rather than to detect.
_HASH_ALGORITHM: Final[str] = "sha256"

# Mirrors ingestion.cases. Declared rather than imported, because Tier 2
# importing a Tier 1 module to learn how an identifier is punctuated would
# couple dispatch to ingestion for a two-character fact.
_CASE_ID_SEPARATOR: Final[str] = "::"


@dataclass(frozen=True)
class FixtureKey:
    """What locates one stored observation.

    Attributes:
        case_id (str): Which case.
        engine (str): Which provider produced it.
        observation_index (int): Which of the three observations, zero based.
    """

    case_id: str
    engine: str
    observation_index: int

    @property
    def task_id(self) -> str:
        """Return the task half of the case identifier.

        Returns:
            str: Everything before the separator.
        """
        return self.case_id.split(_CASE_ID_SEPARATOR, maxsplit=1)[0]

    @property
    def rule_id(self) -> str:
        """Return the rule-set half of the case identifier.

        Returns:
            str: Everything after the separator, or the whole identifier when
            it carries none, so a malformed key still produces a usable path
            rather than an index error.
        """
        parts = self.case_id.split(_CASE_ID_SEPARATOR, maxsplit=1)
        return parts[1] if len(parts) == 2 else parts[0]

    def as_path(self, root: Path) -> Path:
        """Return the file this observation is stored at.

        **The key is the tuple; the path splits it** (design section 7.2.1). A
        `case_id` cannot be a path segment: it carries a colon, which Windows
        treats as the drive separator and refuses outright. The two halves are
        already validated identifiers, so splitting needs no encoding and keeps
        a fixture findable by reading the path.

        Args:
            root (Path): The fixture root directory.

        Returns:
            Path: The fixture file path.
        """
        return (
            root / self.engine / self.task_id / self.rule_id
            / f"{self.observation_index}.json"
        )


@dataclass(frozen=True)
class StoredFixture:
    """One recorded observation, with the identity it was recorded under.

    Attributes:
        request_hash (str): Hash of the request that produced the response.
        response (dict): The recorded response, already normalized.
        resolved_model (str): The model identity the recording came from, so
            replaying against a later version is visible in the record rather
            than assumed away.
        request (Optional[dict]): The composed request that produced the
            response, so the exact call is recoverable from the fixture alone
            (design section 7.13). **None for a fixture recorded before the
            field existed**, which is a record that predates it rather than a
            request that was empty. Such a fixture is re-recorded rather than
            repaired, because a derived request is a second mechanism used once
            (section 7.13.2).
    """

    request_hash: str
    response: dict[str, Any]
    resolved_model: str
    request: Optional[dict[str, Any]] = None


class FixtureStale(Exception):
    """A fixture exists and was recorded under a different request."""


class FixtureMissing(Exception):
    """A recording or judgement is absent, or present and unreadable.

    Its message is the missing artifact's, led by ``QC_HARNESS_ARTIFACT_MISSING``.
    Design: ``tier2_execution.md`` section 7.6.2.

    Attributes:
        missing (MissingArtifact): The kind, the path and what was wrong.
    """

    def __init__(self, missing: MissingArtifact) -> None:
        """Hold the missing artifact and take its message.

        Args:
            missing (MissingArtifact): What could not be read.

        Returns:
            None
        """
        super().__init__(missing.message())
        self.missing = missing


def _missing(kind: str, path: Path, detail: str) -> FixtureMissing:
    """Return the error for one recording or judgement that could not be used, logging it.

    Args:
        kind (str): ``recording`` or ``judgement``.
        path (Path): Where it was looked for.
        detail (str): What was wrong.

    Returns:
        FixtureMissing: Carrying the missing artifact.
    """
    missing = MissingArtifact(kind=kind, path=str(path), detail=detail)
    logger.warning("%s", missing.message())
    return FixtureMissing(missing)


def hash_request(request: Any) -> str:
    """Return the stable hash of a composed request.

    Serialized with sorted keys and no whitespace variance, so two structurally
    identical requests hash identically regardless of how they were built.

    **Line endings are normalized before hashing.** Without it, the same commit
    checked out on Windows and on Linux produces different hashes for the same
    fixture, and every replay reports stale on whichever platform did not record
    it (A18). `.gitattributes` also pins this; both exist because either alone
    is a single point of failure.

    **No serializer fallback is configured.** A fallback would stringify a
    provider object into its repr, which carries a memory address and therefore
    changes every run: the hash would never match, every replay would report
    stale, and nothing would say why. Raising is the louder failure and the
    correct one.

    Args:
        request (Any): The composed request, as a JSON-serializable structure.

    Returns:
        str: The hexadecimal digest.

    Raises:
        ValueError: With ``QC_HARNESS_PARSER_ERROR`` when the request cannot be
            serialized, which means it carries a provider object that should
            have stopped at the adapter.
    """
    try:
        serialized = json.dumps(
            _normalize_newlines(request), sort_keys=True, separators=(",", ":")
        )
    except (TypeError, ValueError) as error:
        raise ValueError(
            "QC_HARNESS_PARSER_ERROR: request is not serializable, which means a provider "
            "object reached the hash; it should have stopped at the adapter"
        ) from error
    digest = hashlib.new(_HASH_ALGORITHM)
    digest.update(serialized.encode(_ENCODING))
    return digest.hexdigest()


def _normalize_newlines(value: Any) -> Any:
    """Return the value with every string's line endings normalized to LF.

    **Normalization happens before serialization, not after.** ``json.dumps``
    escapes a carriage return into a two-character sequence, so a replacement
    applied to the serialized text finds no control character and silently does
    nothing. The same commit then hashes differently on Windows and on Linux,
    which is the defect this exists to prevent.

    Args:
        value (Any): Any part of the request structure.

    Returns:
        Any: The same structure with strings normalized. Mappings and sequences
        are walked, because a prompt is as likely to sit in a nested field as at
        the top level.
    """
    if isinstance(value, str):
        return value.replace("\r\n", "\n").replace("\r", "\n")
    if isinstance(value, dict):
        return {key: _normalize_newlines(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize_newlines(item) for item in value]
    return value


def load_fixture(root: Path, key: FixtureKey, request_hash: str) -> StoredFixture:
    """Load one observation, refusing a stale or absent one.

    Args:
        root (Path): The fixture root directory.
        key (FixtureKey): What to load.
        request_hash (str): Hash of the request about to be replayed.

    Returns:
        StoredFixture: The recorded observation.

    Raises:
        FixtureMissing: Carrying kind ``recording`` and the path, when the
            file is absent or cannot be read as a recording.
        FixtureStale: With ``QC_HARNESS_FIXTURE_STALE``, naming the case. The
            run skips rather than failing, because a stale fixture is an
            instrument defect
            and not a finding about a model.
    """
    stored = _checked_fixture(root, key)
    _refuse_moved_request(key, stored, request_hash)
    return stored


def replay_fixture(root: Path, key: FixtureKey, request: Any) -> StoredFixture:
    """Load one observation for a replay, comparing today's request under the model that answered.

    The model the stored request named is put in place of the one today's
    request names before hashing, so a recording differing from today's request
    only in its model replays, and one differing in anything else is stale.
    Each replay is counted for the closing lines of
    :mod:`execution.replayed_models`. Design: ``tier2_execution.md`` section
    7.16.1.

    Args:
        root (Path): The fixture root directory.
        key (FixtureKey): What to load.
        request (Any): Today's composed request.

    Returns:
        StoredFixture: The recorded observation.

    Raises:
        FixtureMissing: As :func:`load_fixture`.
        FixtureStale: As :func:`load_fixture`, when the request differs in
            anything besides its model. A recording stored without its request
            is compared exactly, having no model to put in place.
        ValueError: With ``QC_HARNESS_PARSER_ERROR`` when today's request names
            no top-level model.
    """
    named = request_model(request)
    stored = _checked_fixture(root, key)
    # A RECORDING STORED WITHOUT ITS REQUEST is compared exactly, so a match
    # means its request named today's model. The version served is never the
    # recorded model (section 7.16.1).
    recorded = str(stored.request.get("model", named)) if stored.request is not None else named
    _refuse_moved_request(key, stored, hash_request(with_model(request, recorded)))
    note_replayed(CANDIDATE_ROLE, recorded, named)
    return stored


def request_model(request: Any) -> str:
    """Return the model a composed request names at its top level.

    Args:
        request (Any): A composed request.

    Returns:
        str: Its ``model``.

    Raises:
        ValueError: With ``QC_HARNESS_PARSER_ERROR`` when the request is not a
            mapping or names no top-level model, since every adapter writes it
            there and a request naming it elsewhere cannot be compared.
    """
    if not isinstance(request, dict) or "model" not in request:
        raise ValueError(
            "QC_HARNESS_PARSER_ERROR: the composed request names no top-level model, "
            "so it cannot be compared under the model that answered"
        )
    return str(request["model"])


def with_model(request: dict[str, Any], model: str) -> dict[str, Any]:
    """Return a copy of a composed request naming another model.

    Args:
        request (dict): A composed request naming a top-level model.
        model (str): The model to name instead.

    Returns:
        dict: The copy.
    """
    return {**request, "model": model}


def _checked_fixture(root: Path, key: FixtureKey) -> StoredFixture:
    """Read one observation and check its stored request against its own hash.

    Args:
        root (Path): The fixture root directory.
        key (FixtureKey): What to load.

    Returns:
        StoredFixture: The recorded observation.

    Raises:
        FixtureMissing: When the file is absent or cannot be read.
        FixtureStale: When the stored request does not hash to the hash stored
            beside it.
    """
    path = key.as_path(root)
    if not path.is_file():
        raise _missing(
            "recording", path,
            f"is absent: no recording of {key.case_id} on {key.engine} "
            f"observation {key.observation_index}",
        )

    stored = _read_fixture(path, key)
    # THE STORED REQUEST IS CHECKED AGAINST ITS OWN HASH, which is what the
    # hash is for once the request itself is the record (design section
    # 7.13.1). A fixture whose two halves disagree has been edited or was
    # written by a composer that has since changed.
    if stored.request is not None and hash_request(stored.request) != stored.request_hash:
        logger.warning(
            "QC_HARNESS_FIXTURE_STALE %s engine %s observation %d disagrees with its own hash",
            key.case_id, key.engine, key.observation_index,
        )
        raise FixtureStale(
            f"QC_HARNESS_FIXTURE_STALE: {key.case_id} on {key.engine} observation "
            f"{key.observation_index} stores a request that does not hash to the "
            f"hash recorded beside it"
        )
    return stored


def _refuse_moved_request(key: FixtureKey, stored: StoredFixture, request_hash: str) -> None:
    """Raise when a recording's hash differs from the one it is compared with.

    Args:
        key (FixtureKey): What was loaded.
        stored (StoredFixture): The recording.
        request_hash (str): The hash compared.

    Returns:
        None

    Raises:
        FixtureStale: When the two differ.
    """
    if stored.request_hash != request_hash:
        logger.warning(
            "QC_HARNESS_FIXTURE_STALE %s engine %s observation %d",
            key.case_id, key.engine, key.observation_index,
        )
        raise FixtureStale(
            f"QC_HARNESS_FIXTURE_STALE: {key.case_id} on {key.engine} observation "
            f"{key.observation_index} was recorded under a different request"
        )


def record_fixture(
    root: Path, key: FixtureKey, request_hash: str, response: dict[str, Any],
    resolved_model: str, request: Optional[dict[str, Any]] = None,
) -> Path:
    """Write one observation, with the identity it was recorded under.

    Recording happens only in live mode. A recorded fixture carries the model
    identity it came from, so replaying it against a later model version is
    visible in the record rather than assumed away.

    Args:
        root (Path): The fixture root directory.
        key (FixtureKey): What is being recorded.
        request_hash (str): Hash of the request that produced the response.
        response (dict): The normalized response.
        resolved_model (str): The model the provider reported serving.
        request (Optional[dict]): The composed request that produced the
            response. **Stored rather than only hashed** (design section 7.13):
            a ticket needs the exact call, and the hash was standing in for the
            record instead of checking it. Omitted only by a caller that has no
            request, such as a test double.

    Returns:
        Path: Where the fixture was written.
    """
    path = key.as_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "request_hash": request_hash,
        "resolved_model": resolved_model,
        "response": response,
    }
    # WRITTEN ONLY WHEN SUPPLIED, so a caller holding no request does not
    # record a null that a reader cannot tell from an empty call.
    if request is not None:
        payload["request"] = _normalize_newlines(request)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding=_ENCODING, newline="\n"
    )
    # THE JUDGEMENTS OF THE RESPONSE JUST REPLACED GO WITH IT (design section
    # 7.14.1), before any judge is called, so a run whose screen aborts leaves
    # no score for text the store no longer holds.
    _retire_judgements(path.parent, path.stem)
    retired = retire_stale_siblings(path.parent, request_hash)
    if retired:
        logger.info(
            "Retired %d observation(s) of %s answering a superseded request",
            retired, key.case_id,
        )
    logger.info("Recorded %s observation %d", key.case_id, key.observation_index)
    return path


def retire_stale_siblings(pair: Path, request_hash: str) -> int:
    """Remove observations in one pair that answer a different request, and their judgements.

    **A pair answers one request** (design section 7.14). The key is the pair
    and the observation index, and the request is composed from the task and
    the engine, so an observation carrying a different hash was recorded
    against a question the corpus no longer asks.

    **A re-record that needs fewer observations leaves the surplus behind.**
    The previous run escalated to five, the new one agrees at three, and
    observations 3 and 4 survive. Nothing reads them until an escalation does,
    and then it reads two runs as one population.

    Args:
        pair (Path): The directory holding one pair's observations.
        request_hash (str): The hash just recorded, which the pair must match.

    Returns:
        int: How many were removed. **Zero is the ordinary case**, because a
        pair that was already answering this request has nothing stale in it.
    """
    retired = 0
    for sibling in sorted(pair.glob("*.json")):
        try:
            stored = json.loads(sibling.read_text(encoding=_ENCODING))
        except (json.JSONDecodeError, UnicodeDecodeError):
            # UNREADABLE IS NOT THIS FUNCTION'S FINDING. `load_fixture`
            # reports it, and removing a file we cannot read would destroy
            # evidence rather than tidy it.
            continue
        if str(stored.get("request_hash", "")) == request_hash:
            continue
        sibling.unlink()
        _retire_judgements(pair, sibling.stem)
        retired += 1
    return retired


def _retire_judgements(pair: Path, observation: str) -> int:
    """Remove every judge engine's judgement of one observation of one pair.

    The pair directory is ``<root>/<engine>/<task>/<rule>``, as
    :meth:`FixtureKey.as_path` lays it out, and the judgements of its
    observations sit under ``<root>/judgements/<engine>/<judge>/<task>/<rule>``,
    as :meth:`JudgementKey.path` does. Design section 7.14.1.

    Args:
        pair (Path): The directory holding one pair's observations.
        observation (str): The observation index, as its file stem.

    Returns:
        int: How many judgements were removed.
    """
    judged_root = pair.parents[2] / "judgements" / pair.parents[1].name
    removed = 0
    for judged in sorted(judged_root.glob(f"*/{pair.parent.name}/{pair.name}/{observation}.json")):
        judged.unlink()
        removed += 1
    if removed:
        logger.info(
            "Retired %d judgement(s) of %s/%s observation %s with their recording",
            removed, pair.parent.name, pair.name, observation,
        )
    return removed


def fixture_credential_problems(root: Path) -> list[str]:
    """Report every stored fixture carrying a credential-shaped field or value.

    **The boundary is what makes storing a request safe, and this asserts it.**
    A credential enters at client construction and never the composed payload
    (design section 7.13.3), so a fixture should carry none. A redaction nothing
    checks lapses the first time an adapter composes a field differently.

    Args:
        root (Path): The fixture root to walk. **Passed in rather than
            discovered**, because the harness owns no fixtures and each
            repository calls this with its own store.

    Returns:
        list[str]: One entry per offending field, naming the fixture and the
        field and **never the value**, which would put the secret in the report
        that found it. Empty where the store is clean or absent.
    """
    problems: list[str] = []
    if not root.is_dir():
        return problems
    for path in sorted(root.rglob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding=_ENCODING))
        except (json.JSONDecodeError, UnicodeDecodeError):
            # UNREADABLE IS NOT THIS CHECK'S FINDING. `load_fixture` reports it.
            continue
        relative = path.relative_to(root).as_posix()
        problems.extend(
            f"{relative}: {complaint}" for complaint in _credential_fields(payload, "")
        )
    return problems


def _credential_fields(payload: Any, trail: str) -> list[str]:
    """Return the credential-shaped fields and values inside one structure.

    Args:
        payload (Any): Any part of the parsed fixture.
        trail (str): The dotted path reached so far, for the message.

    Returns:
        list[str]: One complaint per offending field, naming neither value.
    """
    found: list[str] = []
    if isinstance(payload, dict):
        for key, value in payload.items():
            where = f"{trail}.{key}" if trail else str(key)
            if credential_shaped_name(key):
                found.append(f"field {where} is named like a credential")
            elif credential_shaped_value(value):
                found.append(f"field {where} holds a value shaped like a credential")
            found.extend(_credential_fields(value, where))
    elif isinstance(payload, list):
        for index, entry in enumerate(payload):
            found.extend(_credential_fields(entry, f"{trail}[{index}]"))
    return found


def stored_observation_count(root: Path, case_id: str, engine: str) -> int:
    """Count the observations stored for one case on one engine.

    Args:
        root (Path): The fixture root directory.
        case_id (str): The case.
        engine (str): The engine.

    Returns:
        int: How many observations exist. A count below the configured
        observation count means replay cannot reproduce the recorded run, which
        is the condition `MQC_EXE_UNI_113601` covers.
    """
    key = FixtureKey(case_id=case_id, engine=engine, observation_index=0)
    directory = key.as_path(root).parent
    if not directory.is_dir():
        return 0
    return len([entry for entry in directory.glob("*.json") if entry.is_file()])


def _read_fixture(path: Path, key: FixtureKey) -> StoredFixture:
    """Parse one fixture file.

    Args:
        path (Path): The fixture file.
        key (FixtureKey): What it should hold, for the message.

    Returns:
        StoredFixture: The parsed record.

    Raises:
        FixtureMissing: When the file exists and cannot be read as a fixture.
            Treated as missing rather than stale, because a fixture that cannot
            be parsed carries no hash to compare and a stale report would claim
            more than is known.
    """
    try:
        payload = json.loads(path.read_text(encoding=_ENCODING))
        if not isinstance(payload.get("response"), dict):
            raise TypeError("the response is not a mapping")
        return StoredFixture(
            request_hash=str(payload["request_hash"]),
            response=dict(payload["response"]),
            resolved_model=str(payload["resolved_model"]),
            request=(
                dict(payload["request"]) if payload.get("request") is not None else None
            ),
        )
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise _missing(
            "recording", path,
            f"cannot be read as a recording of {key.case_id} on {key.engine} "
            f"observation {key.observation_index}: {type(error).__name__}",
        ) from error


@dataclass(frozen=True)
class JudgementKey:
    """What locates one stored judgement.

    **Keyed by both engines.** A judgement is a measurement made by an
    instrument of something, and both halves are part of its identity: two
    judges scoring one observation produce two judgements, and one judge
    scoring two candidates produces two as well.

    **The second half was missing until 2026-10-01**, and recording a second
    candidate engine overwrote 96 of the first one's judgements in place. The
    request hash refused them rather than reading them as scores for the wrong
    response, so the cost was the data and not a published result; a guard that
    detects a collision after it has destroyed what it guarded is not a key.
    Design section 7.9.3 carries it.

    Attributes:
        case_id (str): The case the judged observation belongs to.
        candidate_engine (str): Which engine produced what was graded.
        judge_engine (str): Which engine graded it.
        observation_index (int): Which of the observations, zero based.
    """

    case_id: str
    candidate_engine: str
    judge_engine: str
    observation_index: int

    def path(self, root: Path) -> Path:
        """Return where this judgement is stored.

        Args:
            root (Path): The fixture root directory.

        Returns:
            Path: The judgement file path, under a ``judgements`` subtree so it
            never collides with a candidate fixture for an engine of the same
            name.

            **Candidate engine above judge engine**, matching the order the
            rest of the tree already reads: candidates live under
            ``replay/<candidate_engine>/``, so everything one engine produced
            is found under one name in both subtrees.
        """
        task_id, _, rule_id = self.case_id.partition("::")
        return (
            root / "judgements" / self.candidate_engine / self.judge_engine
            / task_id / (rule_id or "_") / f"{self.observation_index}.json"
        )


@dataclass(frozen=True)
class StoredJudgement:
    """One recorded judgement, with the identity it was recorded under.

    Attributes:
        request_hash (str): Hash of the judge request that produced it. Covers
            the case, the rubric and the candidate material, because all three
            are in the composed request.
        judge_model (str): The resolved model that produced it. **Stored
            separately because it is not part of the request**, so a hash
            comparison alone cannot see a provider updating the judge.
        reply (Any): The judge reply, as recorded.
    """

    request_hash: str
    judge_model: str
    reply: Any


def load_judgement(
    root: Path, key: JudgementKey, request_hash: str, judge_model: str
) -> StoredJudgement:
    """Return a recorded judgement, or refuse to replay a stale one.

    Args:
        root (Path): The fixture root.
        key (JudgementKey): What to load.
        request_hash (str): Hash of the judge request about to be replayed.
        judge_model (str): The model that would judge now.

    Returns:
        StoredJudgement: The recorded judgement.

    Raises:
        FixtureMissing: Carrying kind ``judgement`` and the path, when none
            exists or the one stored cannot be read as a judgement.
            **It raises rather than returning anything a caller could mistake
            for a score**, so the fail-open path does not exist to be taken by
            accident. A replay run records a skip; it never calls a judge live.
        FixtureStale: With ``QC_HARNESS_FIXTURE_STALE`` when the request hash or
            the judge model has moved. **Reported separately**, because a hash
            mismatch means the question changed and a model mismatch means the
            question is the same and the instrument is not, and the operator
            response differs.
    """
    stored = _read_judgement(root, key)
    _refuse_moved_judge_request(key, stored, request_hash)
    if stored.judge_model != judge_model:
        raise FixtureStale(
            f"QC_HARNESS_FIXTURE_STALE: {key.case_id} was judged by "
            f"{stored.judge_model} and would now be judged by {judge_model}. "
            f"The question is unchanged and the instrument is not"
        )
    return stored


def replay_judgement(root: Path, key: JudgementKey, request: Any) -> StoredJudgement:
    """Load a judgement for a replay, comparing today's request under the judge model that made it.

    The recorded judge model is put in place of the one today's request names
    before hashing, so a judgement differing only in its judge model replays,
    and one whose prompt, rubric or response moved is stale. Each replay is
    counted for the closing lines of :mod:`execution.replayed_models`.
    Design: ``tier2_execution.md`` section 7.16.1.

    Args:
        root (Path): The fixture root.
        key (JudgementKey): What to load.
        request (Any): Today's composed judge request.

    Returns:
        StoredJudgement: The recorded judgement.

    Raises:
        FixtureMissing: As :func:`load_judgement`.
        FixtureStale: When the request differs in anything besides its model.
        ValueError: With ``QC_HARNESS_PARSER_ERROR`` when today's request names
            no top-level model.
    """
    named = request_model(request)
    stored = _read_judgement(root, key)
    _refuse_moved_judge_request(
        key, stored, hash_request(with_model(request, stored.judge_model))
    )
    note_replayed(JUDGEMENT_ROLE, stored.judge_model, named)
    return stored


def _refuse_moved_judge_request(
    key: JudgementKey, stored: StoredJudgement, request_hash: str
) -> None:
    """Raise when a judgement's hash differs from the one it is compared with.

    Args:
        key (JudgementKey): What was loaded.
        stored (StoredJudgement): The judgement.
        request_hash (str): The hash compared.

    Returns:
        None

    Raises:
        FixtureStale: When the two differ.
    """
    if stored.request_hash != request_hash:
        raise FixtureStale(
            f"QC_HARNESS_FIXTURE_STALE: the judge request for {key.case_id} no "
            f"longer matches the one this judgement was recorded against, so "
            f"replaying it would answer a different question. Recorded against "
            f"{stored.request_hash[:12]}, would now send {request_hash[:12]}"
        )


def _read_judgement(root: Path, key: JudgementKey) -> StoredJudgement:
    """Read one stored judgement.

    Args:
        root (Path): The fixture root.
        key (JudgementKey): What to read.

    Returns:
        StoredJudgement: The judgement.

    Raises:
        FixtureMissing: When none exists or the one stored cannot be read.
    """
    path = key.path(root)
    if not path.is_file():
        raise _missing(
            "judgement", path,
            f"is absent: no judgement of {key.case_id} observation "
            f"{key.observation_index} by {key.judge_engine}",
        )

    # A JUDGEMENT THAT WILL NOT PARSE IS MISSING, as a recording is
    # (`tier2_execution.md` section 7.6.2). Its decoding or key error escaped
    # until 2026-11-17 and reached the pipeline as an unusable reply.
    try:
        payload = json.loads(path.read_text(encoding=_ENCODING))
        stored = StoredJudgement(
            request_hash=str(payload["request_hash"]),
            judge_model=str(payload["judge_model"]),
            reply=payload["reply"],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise _missing(
            "judgement", path,
            f"cannot be read as a judgement of {key.case_id} observation "
            f"{key.observation_index} by {key.judge_engine}: {type(error).__name__}",
        ) from error
    return stored


def record_judgement(
    root: Path, key: JudgementKey, request_hash: str, judge_model: str, reply: Any,
    *, prompt: str = "",
) -> Path:
    """Store a judgement for later replay, with the prompt it scored.

    Args:
        root (Path): The fixture root.
        key (JudgementKey): What is being stored.
        request_hash (str): Hash of the judge request that produced it.
        judge_model (str): The resolved model that produced it.
        reply (Any): The judge reply.
        prompt (str): The rendered request the judge was sent, stored beside
            the hash and read by nothing that loads it (section 7.9.4).

    Returns:
        Path: Where it was written.
    """
    path = key.path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    stored: dict[str, Any] = {
        "request_hash": request_hash,
        "judge_model": judge_model,
        "reply": reply,
    }
    if prompt:
        stored["prompt"] = prompt
    path.write_text(
        json.dumps(
            stored,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding=_ENCODING,
        newline="\n",
    )
    logger.info("Recorded judgement for %s at %s", key.case_id, path)
    return path
