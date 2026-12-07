# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Tallies how long a run's HTTP requests took, per role, and states it at the run's close.

Created: 2026-12-07
Last updated: 2026-12-07

This file contains ``note_exchange_report``, which takes every candidate and
judge attempt out of one case's exchange report; ``request_duration_lines``,
the closing lines giving per role the count, median, mean, p95 and max of the
attempts' elapsed time and how many reached the timeout they were sent with;
``forget_unit_case_durations``, which empties the tally after a unit case,
whose attempts are doubles; ``reset_request_durations``; and
``seconds_text``, the form every duration and timeout is printed in.

**It runs at the end of every run.** ``cmn.emission.attach_exchanges`` hands
it each report it builds, and both repositories' conftests print the lines in
their closing summary after the counts. The lines change no outcome.

Specified by ``docs/design/tier2_execution.md`` section 7.15.13.
"""

import logging
import math
import statistics
from typing import Any, Final, Mapping, Optional

logger = logging.getLogger(__name__)

__all__ = (
    "forget_unit_case_durations", "note_exchange_report", "request_duration_lines",
    "reset_request_durations", "seconds_text",
)

_CANDIDATE: Final[str] = "candidate"
_JUDGE: Final[str] = "judge"
_ROLES: Final[tuple[str, ...]] = (_CANDIDATE, _JUDGE)
_P95: Final[float] = 0.95

# ONE TALLY PER PROCESS, which is one pytest session: the lines describe the
# run that printed them. Each attempt is its elapsed time and the timeout it
# was sent with, None where the attempt recorded none.
_TALLY: dict[str, list[tuple[int, Optional[int]]]] = {role: [] for role in _ROLES}


def seconds_text(milliseconds: float) -> str:
    """Return a duration in seconds to a tenth.

    Args:
        milliseconds (float): The duration.

    Returns:
        str: For example ``12.4 s``.
    """
    return f"{milliseconds / 1000:.1f} s"


def note_exchange_report(report: Mapping[str, Any]) -> None:
    """Count every HTTP attempt one case's exchange report carries, under its role.

    The candidate's attempts sit on each exchange and the judge's under its
    ``judge`` entry, as ``cmn.reporting.exchange_report`` builds them.

    Args:
        report (Mapping): One case's exchange report.

    Returns:
        None
    """
    for exchange in report.get("exchanges") or ():
        for attempt in exchange.get("wire_attempts") or ():
            _note(_CANDIDATE, attempt)
        for attempt in (exchange.get("judge") or {}).get("wire_attempts") or ():
            _note(_JUDGE, attempt)


def _note(role: str, attempt: Mapping[str, Any]) -> None:
    """Count one attempt, if it records its elapsed time.

    Args:
        role (str): ``candidate`` or ``judge``.
        attempt (Mapping): The attempt as the report carries it.

    Returns:
        None
    """
    elapsed = attempt.get("elapsed_ms")
    if elapsed is None:
        return
    timeout = attempt.get("timeout_ms")
    _TALLY[role].append((int(elapsed), int(timeout) if timeout is not None else None))


def request_duration_lines() -> list[str]:
    """Return one closing line per role, and log each.

    Returns:
        list[str]: For each role, ``<role> requests: none`` where it sent
        nothing, otherwise the count, median, mean, p95 by nearest rank and
        max, and how many attempts' elapsed time reached their timeout.
    """
    lines = [_role_line(role, _TALLY[role]) for role in _ROLES]
    for line in lines:
        logger.info("%s", line)
    return lines


def _role_line(role: str, attempts: list[tuple[int, Optional[int]]]) -> str:
    """Return one role's line.

    Args:
        role (str): ``candidate`` or ``judge``.
        attempts (list): Each attempt's elapsed time and timeout.

    Returns:
        str: The line.
    """
    if not attempts:
        return f"{role} requests: none"
    durations = sorted(elapsed for elapsed, _timeout in attempts)
    nearest_rank = math.ceil(_P95 * len(durations))
    reached = sum(
        1 for elapsed, timeout in attempts if timeout is not None and elapsed >= timeout
    )
    return (
        f"{role} requests: {len(durations)}, "
        f"median {seconds_text(statistics.median(durations))}, "
        f"mean {seconds_text(statistics.fmean(durations))}, "
        f"p95 {seconds_text(durations[nearest_rank - 1])}, "
        f"max {seconds_text(durations[-1])}, "
        f"{reached} at or over its timeout"
    )


def forget_unit_case_durations(item: Any) -> None:
    """Empty the tally after a case marked ``unit``, and keep it after any other.

    A unit case's attempts come from doubles and say nothing about the run.
    Both repositories' conftests call this from ``pytest_runtest_teardown``.
    Design: ``tier2_execution.md`` section 7.15.13.

    Args:
        item (Any): The collected case finishing.

    Returns:
        None
    """
    if item.get_closest_marker("unit") is not None:
        reset_request_durations()


def reset_request_durations() -> None:
    """Empty the tally.

    Returns:
        None
    """
    for attempts in _TALLY.values():
        attempts.clear()
