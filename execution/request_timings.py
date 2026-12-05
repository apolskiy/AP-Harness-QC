# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""How long each live request took, one record per HTTP attempt, kept as a committed file.

Created: 2026-12-03
Last updated: 2026-12-05

This file contains ``RunContext``, the run a set of records belongs to;
``RequestTiming``, one HTTP attempt's role, engine, model, status and elapsed
time; ``ENGINE_HOSTS``, the API host each engine's SDK sends to;
``timings_from_report``, which reads the records out of one exchange report;
``write_timings`` and ``read_timings``, which keep them as JSON lines; and
``roster_models``, which answers the model an engine was asked for in a role.

**Every live request already records its elapsed time** on its wire attempt
(``tier2_execution.md`` section 7.15.1), inside report artifacts that expire.
These records are the same figures in a file the case repository commits, so
the timeout each engine is given can be read from every run there has been.

Specified by ``docs/design/tier2_execution.md`` section 7.15.8.
"""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Final, Iterable, Optional
from urllib.parse import urlsplit

from cmn.config import load_engines, load_judge_engine, load_judge_model

__all__ = (
    "CANDIDATE", "ENGINE_HOSTS", "JUDGE", "RequestTiming", "RunContext",
    "read_timings", "roster_models", "timings_from_report", "write_timings",
)

CANDIDATE: Final[str] = "candidate"
JUDGE: Final[str] = "judge"

# THE HOST EACH ENGINE'S SDK SENDS TO BY DEFAULT, which names the engine of an
# attempt the report does not label: the judge's attempts carry no engine of
# their own. `460037` asserts every registered engine is here.
ENGINE_HOSTS: Final[dict[str, str]] = {
    "api.anthropic.com": "claude",
    "generativelanguage.googleapis.com": "gemini",
    "api.x.ai": "grok",
    "api.openai.com": "openai",
}

_ENCODING: Final[str] = "utf-8"


@dataclass(frozen=True)
class RunContext:
    """The run a set of records belongs to.

    Attributes:
        run_id (str): The CI run's identifier.
        workflow (str): The workflow that ran it.
        code_ref (str): The harness commit the run installed.
        case_ref (str): The case repository commit it ran.
    """

    run_id: str
    workflow: str
    code_ref: str
    case_ref: str


@dataclass(frozen=True)
class RequestTiming:
    """One HTTP attempt a live run made, and how long it took.

    Attributes:
        run_id (str): The CI run.
        workflow (str): The workflow that ran it.
        code_ref (str): The harness commit.
        case_ref (str): The case repository commit.
        case_id (str): The case the attempt answered.
        observation_index (int): Which observation of the case.
        role (str): ``candidate`` or ``judge``.
        engine (str): The engine the attempt was sent to.
        model (str): The model requested, empty where it cannot be read.
        attempt_index (int): Its place among the dispatch's attempts.
        status (Optional[int]): The HTTP status, None where none arrived.
        error (str): The transport error's class where none arrived.
        elapsed_ms (int): From sending to the response headers arriving.
        responded_at (str): The provider's ``date`` header, empty where absent.
    """

    run_id: str
    workflow: str
    code_ref: str
    case_ref: str
    case_id: str
    observation_index: int
    role: str
    engine: str
    model: str
    attempt_index: int
    status: Optional[int]
    error: str
    elapsed_ms: int
    responded_at: str

    def sort_key(self) -> tuple[Any, ...]:
        """Return the order records are written in.

        Returns:
            tuple: Case, observation, role, attempt and time of response.
        """
        return (self.case_id, self.observation_index, self.role, self.attempt_index,
                self.responded_at, self.elapsed_ms)


def roster_models(roster: Path) -> Callable[[str, str], str]:
    """Return the model each engine was asked for in each role, per the roster.

    Args:
        roster (Path): The engines file.

    Returns:
        Callable[[str, str], str]: Engine and role to the model; the judge
        engine's judge model in the judge role, the engine's own otherwise,
        and empty for an engine the roster does not name.
    """
    engines = load_engines(roster)
    judge_engine = load_judge_engine(roster)
    judge_model = load_judge_model(roster, engines)

    def model_for(engine: str, role: str) -> str:
        if role == JUDGE and engine == judge_engine:
            return judge_model
        entry = engines.get(engine)
        return entry.model if entry is not None else ""

    return model_for


def _engine_of(url: str) -> str:
    """Return the engine an attempt was sent to, read from its host.

    Args:
        url (str): The attempt's URL.

    Returns:
        str: The engine, or the host itself where no engine uses it.
    """
    host = urlsplit(url).hostname or ""
    return ENGINE_HOSTS.get(host, host)


def _model_in_url(url: str) -> str:
    """Return the model a URL names, as gemini's does, or empty.

    Args:
        url (str): The attempt's URL.

    Returns:
        str: The model, or empty.
    """
    path = urlsplit(url).path
    if "/models/" not in path:
        return ""
    return path.split("/models/", 1)[1].split(":", 1)[0]


def _records(
    attempts: Any, base: dict[str, Any], model_for: Callable[[str, str], str]
) -> list[RequestTiming]:
    """Return one record per well-formed attempt.

    Args:
        attempts (Any): The ``wire_attempts`` list, or anything else.
        base (dict): The fields shared by every attempt of this list.
        model_for (Callable): The model for an engine and role where neither
            the response nor the URL names one.

    Returns:
        list[RequestTiming]: The records; an attempt without a URL or an
        elapsed time is not one.
    """
    records: list[RequestTiming] = []
    for attempt in attempts if isinstance(attempts, list) else []:
        if not isinstance(attempt, dict) or "elapsed_ms" not in attempt or not attempt.get("url"):
            continue
        url = str(attempt["url"])
        engine = _engine_of(url)
        headers = attempt.get("response_headers") or {}
        status = attempt.get("status")
        records.append(RequestTiming(
            **{key: value for key, value in base.items() if key != "model"},
            engine=engine,
            model=base.get("model") or _model_in_url(url) or model_for(engine, base["role"]),
            attempt_index=int(attempt.get("attempt_index", 0)),
            status=int(status) if isinstance(status, int) else None,
            error=str(attempt.get("error") or ""),
            elapsed_ms=int(attempt["elapsed_ms"]),
            responded_at=str(headers.get("date", "")) if isinstance(headers, dict) else "",
        ))
    return records


def timings_from_report(
    report: Any, run: RunContext, model_for: Callable[[str, str], str]
) -> list[RequestTiming]:
    """Return the records of every attempt one exchange report holds.

    **The candidate's model is the one its response says it requested**; the
    judge's is the one its URL names, where the provider puts it there, and
    otherwise ``model_for`` answers for the engine and role.

    Args:
        report (Any): One parsed report attachment. Anything that is not an
            exchange report yields nothing.
        run (RunContext): The run it came from.
        model_for (Callable): Engine and role to the model requested.

    Returns:
        list[RequestTiming]: The candidate's attempts and the judge's, for
        every exchange.
    """
    if not isinstance(report, dict) or not isinstance(report.get("exchanges"), list):
        return []
    case_id = str(report.get("case_id", ""))
    records: list[RequestTiming] = []
    for exchange in report["exchanges"]:
        if not isinstance(exchange, dict):
            continue
        shared = {
            "run_id": run.run_id, "workflow": run.workflow, "code_ref": run.code_ref,
            "case_ref": run.case_ref, "case_id": case_id,
            "observation_index": int(exchange.get("observation_index", 0)),
        }
        response = exchange.get("response") if isinstance(exchange.get("response"), dict) else {}
        records += _records(
            exchange.get("wire_attempts"),
            {**shared, "role": CANDIDATE, "model": str(response.get("requested_model") or "")},
            model_for,
        )
        judge = exchange.get("judge") if isinstance(exchange.get("judge"), dict) else {}
        records += _records(judge.get("wire_attempts"), {**shared, "role": JUDGE}, model_for)
    return records


def write_timings(path: Path, records: Iterable[RequestTiming]) -> int:
    """Write the records as JSON lines, each attempt once, in a fixed order.

    **Once**: an attempt reported in two attachments is the same attempt, so
    an identical record is written a single time.

    Args:
        path (Path): The file, replaced whole.
        records (Iterable[RequestTiming]): The records.

    Returns:
        int: How many were written.
    """
    unique = sorted(set(records), key=RequestTiming.sort_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(asdict(record), sort_keys=True) + "\n" for record in unique)
    path.write_text(text, encoding=_ENCODING, newline="\n")
    return len(unique)


def read_timings(path: Path) -> list[RequestTiming]:
    """Return the records a timings file holds.

    Args:
        path (Path): The file.

    Returns:
        list[RequestTiming]: In the file's order.

    Raises:
        ValueError: With ``QC_HARNESS_PARSER_ERROR`` naming the line that is
            not a record.
    """
    records: list[RequestTiming] = []
    for number, line in enumerate(path.read_text(encoding=_ENCODING).splitlines(), start=1):
        if not line.strip():
            continue
        try:
            records.append(RequestTiming(**json.loads(line)))
        except (TypeError, ValueError) as error:
            raise ValueError(
                f"QC_HARNESS_PARSER_ERROR: {path} line {number} is not a request timing: {error}"
            ) from error
    return records
