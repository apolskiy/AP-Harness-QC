# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Exchange reports and roster answers for the request timing cases.

Created: 2026-12-03
Last updated: 2026-12-09

This file contains ``RUN``, the run the cases' records belong to;
``GEMINI_URL`` and ``CLAUDE_URL``, where each engine's attempts were sent;
``attempt``, one wire attempt as a report records it; ``exchange_report``, a
report in which gemini answers twice and claude judges each answer;
``timing``, one record as a timings file holds it; ``roster_model``, a
roster's answer for an engine and role; and ``MappedAttempt``, an attempt as a
recorded result holds one, for a report the harness builds.

Used by ``tests/execution/mqc_uni_request_timings.py``.
"""

from typing import Any, Final, Optional

from execution.request_timings import CANDIDATE, JUDGE, RequestTiming, RunContext

__all__ = (
    "CLAUDE_URL", "GEMINI_URL", "RUN", "MappedAttempt", "attempt", "exchange_report",
    "roster_model", "timing",
)


class MappedAttempt:
    """A recorded wire attempt, offering the mapping a report builder reads."""

    def __init__(self, url: str, elapsed_ms: int) -> None:
        """Hold the attempt as ``attempt`` builds it.

        Args:
            url (str): Where it was sent.
            elapsed_ms (int): How long it took.

        Returns:
            None
        """
        self._mapping = attempt(url, elapsed_ms)

    def as_mapping(self) -> dict[str, Any]:
        """Return the attempt as the report carries it.

        Returns:
            dict[str, Any]: The fields.
        """
        return dict(self._mapping)

RUN: Final[RunContext] = RunContext("101", "evaluate-gemini-scheduled.yml", "c0de", "ca5e")
GEMINI_URL: Final[str] = (
    "https://generativelanguage.googleapis.com/v1beta/models/gemini-wire:generateContent"
)
CLAUDE_URL: Final[str] = "https://api.anthropic.com/v1/messages"


def attempt(url: str, elapsed_ms: int, index: int = 0, status: Any = 200,
            error: str = "") -> dict[str, Any]:
    """Return one wire attempt as a report records it.

    Args:
        url (str): Where it was sent.
        elapsed_ms (int): How long it took.
        index (int): Its place among the dispatch's attempts.
        status (Any): The HTTP status, None where none arrived.
        error (str): The transport error's class.

    Returns:
        dict: The attempt.
    """
    return {
        "attempt_index": index, "method": "POST", "url": url, "status": status,
        "error": error, "elapsed_ms": elapsed_ms, "body_sha256": "ab",
        "response_headers": {"date": f"Wed, 02 Dec 2026 10:00:0{index} GMT"},
    }


def exchange_report() -> dict[str, Any]:
    """Return an exchange report: gemini answers twice, claude judges each.

    Returns:
        dict: Observation 0 retried once after a 503, observation 1 answered
        at once; both judged by claude.
    """
    return {
        "case_id": "MQC_EVL_EVAL_134500_case",
        "exchanges": [
            {
                "observation_index": 0,
                "response": {"requested_model": "gemini-4-carbon"},
                "wire_attempts": [
                    attempt(GEMINI_URL, 900, 0, status=503),
                    attempt(GEMINI_URL, 55405, 1),
                ],
                "judge": {"wire_attempts": [attempt(CLAUDE_URL, 4281)]},
            },
            {
                "observation_index": 1,
                "response": {"requested_model": "gemini-4-carbon"},
                "wire_attempts": [attempt(GEMINI_URL, 3148)],
                "judge": {"wire_attempts": [attempt(CLAUDE_URL, 3500)]},
            },
        ],
    }


def timing(engine: str, model: str, role: str, elapsed_ms: int,
           status: Optional[int] = 200) -> RequestTiming:
    """Return one record, as a timings file holds it.

    Args:
        engine (str): The engine.
        model (str): The model requested.
        role (str): ``candidate`` or ``judge``.
        elapsed_ms (int): How long it took.
        status (Optional[int]): The HTTP status, None where none arrived.

    Returns:
        RequestTiming: The record, in run ``101``.
    """
    return RequestTiming(
        run_id=RUN.run_id, workflow=RUN.workflow, code_ref=RUN.code_ref, case_ref=RUN.case_ref,
        case_id="MQC_EVL_EVAL_134500_case", observation_index=0, role=role, engine=engine,
        model=model, attempt_index=0, status=status, error="", elapsed_ms=elapsed_ms,
        responded_at=f"{elapsed_ms}",
    )


def roster_model(engine: str, role: str) -> str:
    """Answer as a roster naming ``<engine>-roster`` for each engine, in either role.

    Args:
        engine (str): The engine.
        role (str): The role.

    Returns:
        str: The model, empty for a role that is neither.
    """
    return f"{engine}-roster" if role in (CANDIDATE, JUDGE) else ""
