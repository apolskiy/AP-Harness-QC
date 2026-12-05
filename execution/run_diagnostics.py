# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""What a run's requests took, what they cost in tokens, and why the failed ones failed.

Created: 2026-12-04
Last updated: 2026-12-04

This file contains ``Attempt``, one HTTP attempt with its duration, tokens,
status and the provider's message; ``attempts_from_recordings``,
``attempts_from_report`` and ``attempts_from_timings``, which read attempts
out of candidate recordings, an exchange report and a timings file;
``explain``, which gives a failed attempt its code and, for a timeout, the
TIMEOUT REACHED explanation; ``summary``, ``failures`` and ``compare``, the
three readings ``execution/run_diagnostics_cli.py`` prints; ``render``, which turns a
reading into text lines; and ``screen``, which replaces every
credential-shaped value in what is about to be printed.

It reads what a run already recorded and decides nothing: no verdict, no
timeout and no rerun come from here. The command line in
``execution/run_diagnostics_cli.py`` chooses the sources and prints the result.

Specified by ``docs/design/tier2_execution.md`` section 7.15.11.
"""

import json
import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Final, Iterable, Mapping, Optional
from urllib.parse import urlsplit

from cmn.credentials import credential_value_pattern
from cmn.log_scrubbing import REDACTED, credential_values
from cmn.registries import taxonomy_for_status
from execution.adapters.registry import reproduction_curl, reproduction_snippet
from execution.request_timings import CANDIDATE, ENGINE_HOSTS, JUDGE, read_timings

__all__ = (
    "Attempt", "CLIENT_TIMEOUT", "PROVIDER_DEADLINE", "attempts_from_recordings",
    "attempts_from_report", "attempts_from_reports", "attempts_from_timings", "compare",
    "explain", "failures", "render", "screen", "summary",
)

PROVIDER_DEADLINE: Final[str] = (
    "TIMEOUT REACHED: the provider ended the request at the deadline sent with it"
)
CLIENT_TIMEOUT: Final[str] = "TIMEOUT REACHED: the client stopped waiting"

_TIMEOUT_CODES: Final[dict[str, str]] = {
    CANDIDATE: "QC_HARNESS_CANDIDATE_TIMEOUT", JUDGE: "QC_HARNESS_JUDGE_TIMEOUT",
}
_MESSAGE_LIMIT: Final[int] = 300
_ENCODING: Final[str] = "utf-8"


@dataclass(frozen=True)
class Attempt:
    """One HTTP attempt, as far as the source it was read from records it.

    Attributes:
        case_id (str): The case it answered.
        observation_index (int): Which observation of the case.
        attempt_index (int): Its place among the dispatch's attempts.
        role (str): ``candidate`` or ``judge``.
        engine (str): The engine it was sent to.
        model (str): The model requested, empty where unknown.
        elapsed_ms (int): How long it took.
        status (Optional[int]): The HTTP status, None where none arrived.
        error (str): The transport error's class where no status arrived.
        thinking_tokens (Optional[int]): Thinking tokens, None where unreported.
        input_tokens (Optional[int]): Input tokens, None where unreported.
        output_tokens (Optional[int]): Output tokens, None where unreported.
        message (str): The provider's error message or body, cut short.
        request (Optional[dict]): The composed candidate request, where held.
    """

    case_id: str
    observation_index: int
    attempt_index: int
    role: str
    engine: str
    model: str
    elapsed_ms: int
    status: Optional[int]
    error: str
    thinking_tokens: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    message: str = ""
    request: Optional[dict[str, Any]] = field(default=None, compare=False)

    @property
    def succeeded(self) -> bool:
        """Report whether a reply arrived with a 2xx status.

        Returns:
            bool: True for a 2xx status with no transport error.
        """
        return self.status is not None and 200 <= self.status < 300 and not self.error


def _optional_int(value: Any) -> Optional[int]:
    """Return an integer field, or None where it is absent or not a number.

    Args:
        value (Any): The field.

    Returns:
        Optional[int]: The number.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def attempts_from_recordings(root: Path) -> list[Attempt]:
    """Return one successful candidate attempt per recorded observation under a directory.

    Judgement recordings are skipped: they hold no duration.

    Args:
        root (Path): A replay directory, read at any depth.

    Returns:
        list[Attempt]: In path order; a file that is not a recording adds none.
    """
    found: list[Attempt] = []
    for path in sorted(root.rglob("*.json")):
        if "judgements" in path.relative_to(root).parts:
            continue
        try:
            payload = json.loads(path.read_text(encoding=_ENCODING))
        except (UnicodeDecodeError, ValueError):
            continue
        response = payload.get("response") if isinstance(payload, dict) else None
        if not isinstance(response, dict) or _optional_int(response.get("duration_ms")) is None:
            continue
        found.append(Attempt(
            case_id=str(response.get("case_id", "")),
            observation_index=int(path.stem) if path.stem.isdigit() else 0,
            role=CANDIDATE,
            engine=str(response.get("engine", "")),
            model=str(response.get("resolved_model") or response.get("requested_model") or ""),
            attempt_index=0, status=200, error="",
            elapsed_ms=int(response["duration_ms"]),
            thinking_tokens=_optional_int(response.get("thinking_tokens")),
            input_tokens=_optional_int(response.get("input_tokens")),
            output_tokens=_optional_int(response.get("output_tokens")),
            request=payload.get("request") if isinstance(payload.get("request"), dict) else None,
        ))
    return found


def _engine_and_model(url: str) -> tuple[str, str]:
    """Return the engine a URL's host names and the model its path names.

    Args:
        url (str): The attempt's URL.

    Returns:
        tuple[str, str]: The engine, or the host where no engine uses it, and
        the model, or empty.
    """
    parts = urlsplit(url)
    host = parts.hostname or ""
    model = ""
    if "/models/" in parts.path:
        model = parts.path.split("/models/", 1)[1].split(":", 1)[0]
    return ENGINE_HOSTS.get(host, host), model


def _message(wire: dict[str, Any]) -> str:
    """Return the provider's message for an attempt, cut short.

    Args:
        wire (dict): The attempt as the report holds it.

    Returns:
        str: The message, the body otherwise, empty where neither is held.
    """
    text = str(wire.get("error_message") or wire.get("error_body") or "")
    return " ".join(text.split())[:_MESSAGE_LIMIT]


def _from_wire(
    wires: Any, base: dict[str, Any], model_for: Callable[[str, str], str]
) -> list[Attempt]:
    """Return one attempt per well-formed wire attempt.

    Args:
        wires (Any): The ``wire_attempts`` list, or anything else.
        base (dict): Case, observation, role, model and request.
        model_for (Callable): Engine and role to the roster's model.

    Returns:
        list[Attempt]: The attempts; one without a URL or a time is not one.
    """
    found: list[Attempt] = []
    for wire in wires if isinstance(wires, list) else []:
        if not isinstance(wire, dict) or not wire.get("url") or "elapsed_ms" not in wire:
            continue
        engine, url_model = _engine_and_model(str(wire["url"]))
        status = wire.get("status")
        found.append(Attempt(
            case_id=base["case_id"], observation_index=base["observation_index"],
            role=base["role"], engine=engine,
            model=base["model"] or url_model or model_for(engine, base["role"]),
            attempt_index=int(wire.get("attempt_index", 0)),
            status=status if isinstance(status, int) and not isinstance(status, bool) else None,
            error=str(wire.get("error") or ""), elapsed_ms=int(wire["elapsed_ms"]),
            message=_message(wire), request=base["request"],
        ))
    return found


def _with_tokens(attempts: list[Attempt], response: dict[str, Any]) -> list[Attempt]:
    """Return the attempts with the response's tokens on the last one that answered.

    Args:
        attempts (list[Attempt]): One exchange's candidate attempts.
        response (dict): The normalized response, possibly empty.

    Returns:
        list[Attempt]: The same attempts, the answering one carrying tokens.
    """
    answered = [index for index, item in enumerate(attempts) if item.succeeded]
    if not answered or not response:
        return attempts
    index = answered[-1]
    attempts[index] = replace(
        attempts[index],
        thinking_tokens=_optional_int(response.get("thinking_tokens")),
        input_tokens=_optional_int(response.get("input_tokens")),
        output_tokens=_optional_int(response.get("output_tokens")),
    )
    return attempts


def attempts_from_report(report: Any, model_for: Callable[[str, str], str]) -> list[Attempt]:
    """Return every candidate and judge attempt one exchange report holds.

    Args:
        report (Any): One parsed report attachment; anything that is not an
            exchange report yields nothing.
        model_for (Callable): Engine and role to the roster's model.

    Returns:
        list[Attempt]: Each observation's candidate attempts, the answering one
        carrying the response's tokens, then its judge's attempts.
    """
    if not isinstance(report, dict) or not isinstance(report.get("exchanges"), list):
        return []
    found: list[Attempt] = []
    for exchange in report["exchanges"]:
        if not isinstance(exchange, dict):
            continue
        response = exchange.get("response") if isinstance(exchange.get("response"), dict) else {}
        request = exchange.get("request") if isinstance(exchange.get("request"), dict) else None
        base = {
            "case_id": str(report.get("case_id", "")),
            "observation_index": int(exchange.get("observation_index", 0)),
            "role": CANDIDATE, "model": str(response.get("requested_model") or ""),
            "request": request,
        }
        found += _with_tokens(_from_wire(exchange.get("wire_attempts"), base, model_for), response)
        judge = exchange.get("judge") if isinstance(exchange.get("judge"), dict) else {}
        found += _from_wire(judge.get("wire_attempts"),
                            {**base, "role": JUDGE, "model": "", "request": None}, model_for)
    return found


def attempts_from_reports(root: Path, model_for: Callable[[str, str], str]) -> list[Attempt]:
    """Return the attempts of every exchange report under a directory, each once.

    Args:
        root (Path): Downloaded artifacts, read at any depth.
        model_for (Callable): Engine and role to the roster's model.

    Returns:
        list[Attempt]: An attempt attached twice is returned once.
    """
    seen: set[Attempt] = set()
    found: list[Attempt] = []
    for path in sorted(root.rglob("*.json")):
        try:
            report = json.loads(path.read_text(encoding=_ENCODING))
        except (UnicodeDecodeError, ValueError):
            continue
        for item in attempts_from_report(report, model_for):
            if item not in seen:
                seen.add(item)
                found.append(item)
    return found


def attempts_from_timings(path: Path) -> list[Attempt]:
    """Return the attempts a timings file holds, with no tokens.

    Args:
        path (Path): A ``records/timings/<run>.jsonl`` file.

    Returns:
        list[Attempt]: In the file's order.
    """
    return [
        Attempt(case_id=rec.case_id, observation_index=rec.observation_index, role=rec.role,
                engine=rec.engine, model=rec.model, attempt_index=rec.attempt_index,
                status=rec.status, error=rec.error, elapsed_ms=rec.elapsed_ms)
        for rec in read_timings(path)
    ]


def explain(attempt: Attempt) -> tuple[str, str]:
    """Return a failed attempt's code and, for a timeout, what timed out.

    Args:
        attempt (Attempt): The attempt.

    Returns:
        tuple[str, str]: The code, empty where none is registered for it, and
        the explanation, empty unless a timeout was reached.
    """
    if attempt.error and "timeout" in attempt.error.lower():
        return _TIMEOUT_CODES.get(attempt.role, _TIMEOUT_CODES[CANDIDATE]), CLIENT_TIMEOUT
    code = taxonomy_for_status(attempt.status) or ""
    if attempt.status == 504 and "deadline" in attempt.message.lower():
        return code, PROVIDER_DEADLINE
    return code, ""


def _percentiles(values: Iterable[int]) -> dict[str, Optional[int]]:
    """Return p50, p90 and max by nearest rank, None where there are no values.

    Args:
        values (Iterable[int]): The values.

    Returns:
        dict: ``p50``, ``p90``, ``max`` and ``count``.
    """
    ordered = sorted(values)
    if not ordered:
        return {"count": 0, "p50": None, "p90": None, "max": None}

    def rank(percent: int) -> int:
        return ordered[max(0, math.ceil(percent * len(ordered) / 100) - 1)]

    return {"count": len(ordered), "p50": rank(50), "p90": rank(90), "max": ordered[-1]}


def _group_key(attempt: Attempt) -> tuple[str, str, str]:
    """Return the role, engine and model an attempt is summarised under.

    Args:
        attempt (Attempt): The attempt.

    Returns:
        tuple[str, str, str]: Role, engine, model.
    """
    return attempt.role, attempt.engine, attempt.model


def _figures(attempts: list[Attempt]) -> dict[str, Any]:
    """Return the counts and percentiles of one group of attempts.

    Args:
        attempts (list[Attempt]): The group.

    Returns:
        dict: Attempts, failed, duration and thinking-token percentiles, and
        failures by code.
    """
    good = [item for item in attempts if item.succeeded]
    codes: dict[str, int] = {}
    for item in attempts:
        if not item.succeeded:
            fallback = f"status {item.status}" if item.status is not None else item.error
            code = explain(item)[0] or fallback or "unknown"
            codes[code] = codes.get(code, 0) + 1
    return {
        "attempts": len(attempts),
        "failed": len(attempts) - len(good),
        "elapsed_ms": _percentiles(item.elapsed_ms for item in good),
        "thinking_tokens": _percentiles(
            item.thinking_tokens for item in good if item.thinking_tokens is not None),
        "failures": dict(sorted(codes.items())),
    }


def summary(attempts: list[Attempt], top: int = 5) -> dict[str, Any]:
    """Return the figures per role, engine and model, and the slowest replies.

    Args:
        attempts (list[Attempt]): Every attempt read.
        top (int): How many of the slowest successful attempts to list.

    Returns:
        dict: ``groups``, one per role, engine and model in sorted order, and
        ``slowest``.
    """
    grouped: dict[tuple[str, str, str], list[Attempt]] = {}
    for item in attempts:
        grouped.setdefault(_group_key(item), []).append(item)
    slowest = sorted((item for item in attempts if item.succeeded),
                     key=lambda item: item.elapsed_ms, reverse=True)[:top]
    return {
        "groups": [
            {"role": key[0], "engine": key[1], "model": key[2], **_figures(grouped[key])}
            for key in sorted(grouped)
        ],
        "slowest": [
            {"case_id": item.case_id, "observation_index": item.observation_index,
             "role": item.role, "engine": item.engine, "model": item.model,
             "elapsed_ms": item.elapsed_ms, "thinking_tokens": item.thinking_tokens}
            for item in slowest
        ],
    }


def _reproduction(attempt: Attempt) -> Optional[dict[str, str]]:
    """Return the reproduction of a failed candidate attempt, where its request is held.

    Args:
        attempt (Attempt): The attempt.

    Returns:
        Optional[dict]: ``python``, and ``curl_bash`` and ``curl_powershell``
        where the engine's recording is the wire body; None for a judge
        attempt or one whose request is not held.
    """
    if attempt.role != CANDIDATE or not attempt.request:
        return None
    python = reproduction_snippet(attempt.engine, attempt.request)
    if not python:
        return None
    reproduction = {"python": python}
    bash = reproduction_curl(attempt.engine, attempt.request)
    if bash:
        reproduction["curl_bash"] = bash
        reproduction["curl_powershell"] = reproduction_curl(
            attempt.engine, attempt.request, shell="powershell")
    return reproduction


def failures(
    attempts: list[Attempt], timeout_for: Callable[[str, str], Optional[int]]
) -> list[dict[str, Any]]:
    """Return every failed attempt with its code, explanation, timeout and reproduction.

    Args:
        attempts (list[Attempt]): Every attempt read.
        timeout_for (Callable): Engine and role to the roster's timeout in
            milliseconds, None for an engine the roster does not name.

    Returns:
        list[dict]: One entry per failed attempt, in case and attempt order.
    """
    failed = sorted((item for item in attempts if not item.succeeded),
                    key=lambda item: (item.case_id, item.observation_index, item.role,
                                      item.attempt_index))
    entries: list[dict[str, Any]] = []
    for item in failed:
        code, explanation = explain(item)
        entries.append({
            "case_id": item.case_id, "observation_index": item.observation_index,
            "role": item.role, "engine": item.engine, "model": item.model,
            "attempt_index": item.attempt_index, "status": item.status, "error": item.error,
            "code": code, "message": item.message, "elapsed_ms": item.elapsed_ms,
            "timeout_ms": timeout_for(item.engine, item.role), "explanation": explanation,
            "request": item.request if item.role == CANDIDATE else None,
            "reproduction": _reproduction(item),
        })
    return entries


def _slowest_by_case(attempts: list[Attempt]) -> dict[tuple[str, str], int]:
    """Return each case and role's slowest successful attempt.

    Args:
        attempts (list[Attempt]): The attempts.

    Returns:
        dict: Case and role to milliseconds.
    """
    slowest: dict[tuple[str, str], int] = {}
    for item in attempts:
        if item.succeeded:
            key = (item.case_id, item.role)
            slowest[key] = max(slowest.get(key, 0), item.elapsed_ms)
    return slowest


def _delta(before: Optional[int], after: Optional[int]) -> Optional[int]:
    """Return after minus before, None where either is absent.

    Args:
        before (Optional[int]): The baseline figure.
        after (Optional[int]): The target figure.

    Returns:
        Optional[int]: The difference.
    """
    return None if before is None or after is None else after - before


def _compared_group(
    baseline: list[Attempt], target: list[Attempt], key: tuple[str, str]
) -> dict[str, Any]:
    """Return one role and engine's figures on each side, the deltas and the models.

    Args:
        baseline (list[Attempt]): The baseline's attempts.
        target (list[Attempt]): The target's attempts.
        key (tuple[str, str]): The role and engine.

    Returns:
        dict: ``role``, ``engine``, ``models``, ``baseline``, ``target`` and
        ``delta``.
    """
    before = [item for item in baseline if (item.role, item.engine) == key]
    after = [item for item in target if (item.role, item.engine) == key]
    old, new = _figures(before), _figures(after)
    return {
        "role": key[0], "engine": key[1],
        "models": {"baseline": sorted({item.model for item in before}),
                   "target": sorted({item.model for item in after})},
        "baseline": old, "target": new,
        "delta": {
            figure: {stat: _delta(old[figure][stat], new[figure][stat])
                     for stat in ("p50", "p90", "max")}
            for figure in ("elapsed_ms", "thinking_tokens")
        },
    }


def compare(
    baseline: list[Attempt], target: list[Attempt], slower_than: float = 1.5
) -> dict[str, Any]:
    """Return how the target run differs from the baseline.

    Args:
        baseline (list[Attempt]): The baseline's attempts.
        target (list[Attempt]): The target's attempts.
        slower_than (float): The factor past which a case's slowest reply is
            reported as slowed.

    Returns:
        dict: ``groups`` per role and engine with each side's figures, the
        deltas and the models served; ``slowed``; and ``newly_failing``.
    """
    groups = [_compared_group(baseline, target, key)
              for key in sorted({(item.role, item.engine) for item in baseline + target})]
    old_slowest, new_slowest = _slowest_by_case(baseline), _slowest_by_case(target)
    slowed = [
        {"case_id": case_id, "role": role, "baseline_ms": old_slowest[(case_id, role)],
         "target_ms": elapsed}
        for (case_id, role), elapsed in sorted(new_slowest.items())
        if (case_id, role) in old_slowest and elapsed > slower_than * old_slowest[(case_id, role)]
    ]
    failed_before = {(item.case_id, item.role) for item in baseline if not item.succeeded}
    newly_failing = sorted({(item.case_id, item.role) for item in target
                            if not item.succeeded} - failed_before)
    return {
        "groups": groups, "slower_than": slower_than, "slowed": slowed,
        "newly_failing": [{"case_id": case_id, "role": role} for case_id, role in newly_failing],
    }


def _seconds(milliseconds: Optional[int]) -> str:
    """Return milliseconds as seconds to one decimal, or a dash.

    Args:
        milliseconds (Optional[int]): The figure.

    Returns:
        str: For example ``600.4 s``.
    """
    return "-" if milliseconds is None else f"{milliseconds / 1000:.1f} s"


def _stats(figure: Mapping[str, Any], unit: Callable[[Optional[int]], str]) -> str:
    """Return p50, p90 and max on one line.

    Args:
        figure (Mapping): A percentiles mapping.
        unit (Callable): How each value is written.

    Returns:
        str: The line.
    """
    return f"p50 {unit(figure['p50'])}, p90 {unit(figure['p90'])}, max {unit(figure['max'])}"


def _tokens(value: Optional[int]) -> str:
    """Return a token count, or a dash.

    Args:
        value (Optional[int]): The count.

    Returns:
        str: The count.
    """
    return "-" if value is None else str(value)


def _render_summary(reading: dict[str, Any]) -> list[str]:
    """Return a summary as text lines.

    Args:
        reading (dict): What :func:`summary` returned.

    Returns:
        list[str]: The lines.
    """
    lines: list[str] = []
    for group in reading["groups"]:
        lines.append(f"{group['role']} {group['engine']} {group['model'] or '(model unknown)'}: "
                     f"{group['attempts']} attempts, {group['failed']} failed")
        lines.append(f"  duration: {_stats(group['elapsed_ms'], _seconds)}")
        thinking = group["thinking_tokens"]
        lines.append(f"  thinking tokens: {_stats(thinking, _tokens)}" if thinking["count"]
                     else "  thinking tokens: not reported")
        for code, count in group["failures"].items():
            lines.append(f"  failed {count}: {code}")
    lines.append("slowest:")
    for item in reading["slowest"]:
        lines.append(f"  {_seconds(item['elapsed_ms'])} {item['role']} {item['engine']} "
                     f"{item['case_id']} observation {item['observation_index']}, "
                     f"thinking tokens {_tokens(item['thinking_tokens'])}")
    return lines


def _render_failures(reading: list[dict[str, Any]]) -> list[str]:
    """Return failed attempts as text lines.

    Args:
        reading (list[dict]): What :func:`failures` returned.

    Returns:
        list[str]: The lines, ``no failed attempts`` where there are none.
    """
    if not reading:
        return ["no failed attempts"]
    lines: list[str] = []
    for item in reading:
        what = f"status {item['status']}" if item["status"] is not None else item["error"]
        lines.append(f"{item['case_id']} observation {item['observation_index']} {item['role']} "
                     f"{item['engine']} {item['model']} attempt {item['attempt_index']}: "
                     f"{item['code'] or 'no code'}, {what}")
        lines.append(f"  elapsed {_seconds(item['elapsed_ms'])} of "
                     f"{_seconds(item['timeout_ms'])} timeout")
        if item["explanation"]:
            lines.append(f"  {item['explanation']}")
        if item["message"]:
            lines.append(f"  provider: {item['message']}")
        reproduction = item["reproduction"]
        if reproduction:
            for label, text in reproduction.items():
                lines.append(f"  reproduction, {label.replace('_', ' ')}:")
                lines.extend(f"    {line}" for line in text.splitlines())
        elif item["role"] == JUDGE:
            lines.append("  reproduction: none, the report holds the judge's prompt only")
    return lines


def _render_compare(reading: dict[str, Any]) -> list[str]:
    """Return a comparison as text lines.

    Args:
        reading (dict): What :func:`compare` returned.

    Returns:
        list[str]: The lines.
    """
    lines: list[str] = []
    for group in reading["groups"]:
        models = group["models"]
        lines.append(f"{group['role']} {group['engine']}: baseline "
                     f"{', '.join(models['baseline']) or 'none'}, target "
                     f"{', '.join(models['target']) or 'none'}")
        for figure, unit in (("elapsed_ms", _seconds), ("thinking_tokens", _tokens)):
            name = "duration" if figure == "elapsed_ms" else "thinking tokens"
            lines.append(f"  {name}: baseline {_stats(group['baseline'][figure], unit)}; "
                         f"target {_stats(group['target'][figure], unit)}")
        lines.append(f"  failed: baseline {group['baseline']['failed']} of "
                     f"{group['baseline']['attempts']}, target {group['target']['failed']} of "
                     f"{group['target']['attempts']}")
    lines.append(f"slowed past {reading['slower_than']}x: {len(reading['slowed'])}")
    lines.extend(f"  {item['case_id']} {item['role']}: {_seconds(item['baseline_ms'])} to "
                 f"{_seconds(item['target_ms'])}" for item in reading["slowed"])
    lines.append(f"newly failing: {len(reading['newly_failing'])}")
    lines.extend(f"  {item['case_id']} {item['role']}" for item in reading["newly_failing"])
    return lines


def render(mode: str, reading: Any) -> list[str]:
    """Return a reading as text lines.

    Args:
        mode (str): ``summary``, ``failures`` or ``compare``.
        reading (Any): What that mode's function returned.

    Returns:
        list[str]: The lines.
    """
    renderers: dict[str, Callable[[Any], list[str]]] = {
        "summary": _render_summary, "failures": _render_failures, "compare": _render_compare,
    }
    return renderers[mode](reading)


def screen(text: str, environ: Optional[Mapping[str, str]] = None) -> tuple[str, int]:
    """Return the text with every credential-shaped value replaced, and how many were.

    Args:
        text (str): What is about to be printed.
        environ (Optional[Mapping]): The environment whose credential-shaped
            variables' values are replaced, or the process's own.

    Returns:
        tuple[str, int]: The text, and the number of values replaced.
    """
    replaced = 0
    for value in credential_values(environ):
        replaced += text.count(value)
        text = text.replace(value, REDACTED)
    text, found = credential_value_pattern().subn(REDACTED, text)
    return text, replaced + found
