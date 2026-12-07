# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""States, at a run's start, the engine, model, mode and timeout in force for each role.

Created: 2026-12-07
Last updated: 2026-12-07

This file contains ``timeout_lines``, which reads the roster and the run's
options and returns one line for the candidate and one for the judge, logging
each; and ``role_line``, which writes one role's line.

**It runs before any case.** The consumer's conftest prints the lines in the
run's header, so a reader of a band's log has the timeout each request was sent
with in front of them. A role that replays or is withheld sends no request, so
its line says so instead of naming a timeout.

Specified by ``docs/design/tier2_execution.md`` section 7.15.12.
"""

import logging
from pathlib import Path
from typing import Final

from cmn.config import (
    DEFAULT_JUDGE_TIMEOUT_MS, DEFAULT_TIMEOUT_MS, load_engines, load_judge_engine,
)
from cmn.options import resolve_judge_mode
from execution.request_durations import seconds_text
from execution.request_timings import CANDIDATE, JUDGE, roster_models

logger = logging.getLogger(__name__)

__all__ = ("role_line", "timeout_lines")

_LIVE: Final[str] = "live"


def role_line(role: str, engine: str, model: str, mode: str, timeout_ms: int) -> str:
    """Return one role's line.

    Args:
        role (str): ``candidate`` or ``judge``.
        engine (str): The engine the role is sent to.
        model (str): The model that engine is asked for in the role.
        mode (str): ``live``, ``replay`` or ``off``.
        timeout_ms (int): The timeout each of the role's requests is sent with.

    Returns:
        str: ``<role>: <engine> <model>, live, timeout <seconds>`` for a live
        role, and ``<role>: <engine> <model>, <mode>, no request sent``
        otherwise.
    """
    if mode == _LIVE:
        return f"{role}: {engine} {model}, {mode}, timeout {seconds_text(timeout_ms)}"
    return f"{role}: {engine} {model}, {mode}, no request sent"


def timeout_lines(
    roster: Path, *, engine: str, mode: str, judge_engine: str = "", judge_mode: str = ""
) -> list[str]:
    """Return the candidate's line and the judge's, and log each.

    Args:
        roster (Path): The engines file the run reads.
        engine (str): ``--engine``.
        mode (str): ``--mode``.
        judge_engine (str): ``--judge-engine``, empty for the roster's judge.
        judge_mode (str): ``--judge-mode``, empty to follow ``mode``.

    Returns:
        list[str]: Two lines. The candidate's timeout is the roster's
        ``timeout_ms`` for its engine and the judge's the roster's
        ``judge_timeout_ms`` for the judge engine, each the default where the
        roster gives the engine no entry; the judge's mode is the one
        ``resolve_judge_mode`` gives it.

    Raises:
        ValueError: With ``QC_HARNESS_PARSER_ERROR`` where the roster will not
            load or the modes are a combination the run refuses.
    """
    engines = load_engines(roster)
    model_for = roster_models(roster)
    judging = judge_engine or load_judge_engine(roster)
    candidate_entry = engines.get(engine)
    judge_entry = engines.get(judging)
    lines = [
        role_line(
            CANDIDATE, engine, model_for(engine, CANDIDATE), mode,
            candidate_entry.timeout_ms if candidate_entry else DEFAULT_TIMEOUT_MS,
        ),
        role_line(
            JUDGE, judging, model_for(judging, JUDGE), resolve_judge_mode(mode, judge_mode),
            judge_entry.judge_timeout_ms if judge_entry else DEFAULT_JUDGE_TIMEOUT_MS,
        ),
    ]
    for line in lines:
        logger.info("%s", line)
    return lines
