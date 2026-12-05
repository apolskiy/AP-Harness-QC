# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Recordings, reports, attempts, git and a fake gh for the run diagnostics cases.

Created: 2026-12-04
Last updated: 2026-12-04

This file contains ``DEADLINE_BODY``, gemini's 504 body when the deadline sent
with a request runs out; ``PLANTED_KEY``, a value shaped as an issued key;
``recording`` and ``write_recordings``, candidate recordings as the replay
store holds them; ``failing_report``, an exchange report with a 503 retried,
a judge deadline 504 and a client timeout; ``timed``, one gemini attempt;
``run_git``, a bounded git command; and ``FakeGh``, which answers ``gh`` as
GitHub would for a run whose workflow last passed in an earlier run.

Used by ``tests/execution/mqc_uni_run_diagnostics.py``.
"""

import json
import subprocess
from pathlib import Path
from typing import Any, Final, Optional

from execution.request_timings import CANDIDATE
from execution.run_diagnostics import Attempt
from tests.execution.request_timing_doubles import CLAUDE_URL, GEMINI_URL, attempt

__all__ = (
    "DEADLINE_BODY", "FakeGh", "PLANTED_KEY", "failing_report", "recording", "run_git",
    "timed", "write_recordings",
)

DEADLINE_BODY: Final[str] = (
    '{"error": {"code": 504, "message": "Deadline expired before operation could complete."}}'
)
PLANTED_KEY: Final[str] = "sk-" + "a1b2c3d4e5f6g7h8i9j0"
_GIT_TIMEOUT_SEC: Final[int] = 60


def recording(case_id: str, duration_ms: int, thinking: int,
              model: str = "gemini-4-carbon") -> dict[str, Any]:
    """Return one gemini candidate recording as the replay store holds it.

    Args:
        case_id (str): The case.
        duration_ms (int): The reply's duration.
        thinking (int): Its thinking tokens.
        model (str): The model that served it.

    Returns:
        dict: The recording.
    """
    return {
        "request": {"model": model, "contents": "hello"},
        "response": {"case_id": case_id, "duration_ms": duration_ms, "engine": "gemini",
                     "resolved_model": model, "thinking_tokens": thinking,
                     "input_tokens": 144, "output_tokens": 67},
    }


def write_recordings(root: Path, recordings: dict[str, dict[str, Any]]) -> None:
    """Write recordings under a replay directory.

    Args:
        root (Path): The directory.
        recordings (dict): Relative path to recording.

    Returns:
        None
    """
    for relative, payload in recordings.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")


def failing_report() -> dict[str, Any]:
    """Return a report: claude answers after a 503, and gemini's judgement hits its deadline.

    Returns:
        dict: Observation 0's candidate retried once; its judge answered 504
        "Deadline expired"; observation 1's candidate timed out on our client.
    """
    overloaded = {**attempt(CLAUDE_URL, 900, 0, status=503), "error_body": "overloaded"}
    deadline = {**attempt(GEMINI_URL, 600_412, 0, status=504), "error_body": DEADLINE_BODY}
    return {
        "case_id": "MQC_EVL_EVAL_134500_case",
        "exchanges": [
            {"observation_index": 0,
             "request": {"model": "claude-x", "max_tokens": 10,
                         "messages": [{"role": "user", "content": "hello"}]},
             "response": {"requested_model": "claude-x", "thinking_tokens": 3000,
                          "input_tokens": 100, "output_tokens": 50},
             "wire_attempts": [overloaded, attempt(CLAUDE_URL, 55_405, 1)],
             "judge": {"wire_attempts": [deadline]}},
            {"observation_index": 1,
             "request": {"model": "claude-x", "max_tokens": 10,
                         "messages": [{"role": "user", "content": "again"}]},
             "response": None,
             "wire_attempts": [attempt(CLAUDE_URL, 120_001, 0, status=None,
                                       error="ReadTimeout")]},
        ],
    }


def timed(elapsed_ms: int, case_id: str = "case_a", **fields: Any) -> Attempt:
    """Return one successful gemini-4-carbon candidate attempt, with any field replaced.

    Args:
        elapsed_ms (int): How long it took.
        case_id (str): The case.
        **fields (Any): ``status``, ``model``, ``thinking_tokens``, ``error``
            or ``role`` in place of the defaults.

    Returns:
        Attempt: The attempt.
    """
    defaults: dict[str, Any] = {"status": 200, "model": "gemini-4-carbon", "error": "",
                                "role": CANDIDATE, "thinking_tokens": None}
    return Attempt(case_id=case_id, observation_index=0, engine="gemini", attempt_index=0,
                   elapsed_ms=elapsed_ms, **{**defaults, **fields})


def run_git(repo: Path, *arguments: str) -> str:
    """Run git in a repository as a fixed author, bounded and with no standard input.

    Args:
        repo (Path): The repository, created by ``init``.
        *arguments (str): The git command.

    Returns:
        str: What it wrote to standard output.
    """
    command = ["git", "-C", str(repo), "-c", "user.name=diagnostics",
               "-c", "user.email=diagnostics@example.invalid", *arguments]
    return subprocess.run(command, check=True, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=_GIT_TIMEOUT_SEC).stdout


class FakeGh:
    """Answers ``gh`` as GitHub would for run 300, whose workflow last passed in run 200."""

    def __init__(self, reports: dict[str, dict[str, Any]], fail: bool = False,
                 runs: Optional[list[dict[str, Any]]] = None) -> None:
        """Hold the report each run's download writes.

        Args:
            reports (dict): Run identifier to the exchange report it holds.
            fail (bool): Whether every call exits 1, as GitHub's 502 does.
            runs (Optional[list]): The workflow's successful runs, or the five
                around run 300.

        Returns:
            None
        """
        self._reports = reports
        self._fail = fail
        self._runs = runs if runs is not None else [
            {"databaseId": 400, "createdAt": "2026-12-04T10:00:00Z"},
            {"databaseId": 300, "createdAt": "2026-12-03T10:00:00Z"},
            {"databaseId": 299, "createdAt": "2026-12-03T10:00:00Z"},
            {"databaseId": 200, "createdAt": "2026-12-02T10:00:00Z"},
            {"databaseId": 100, "createdAt": "2026-12-01T10:00:00Z"},
        ]
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str]) -> subprocess.CompletedProcess:
        """Answer one command.

        Args:
            command (list[str]): The command.

        Returns:
            subprocess.CompletedProcess: What gh would have written.
        """
        self.commands.append(command)
        if self._fail:
            return subprocess.CompletedProcess(command, 1, b"", b"HTTP 502: Bad Gateway")
        if command[1:3] == ["run", "view"]:
            out: Any = {"workflowDatabaseId": 7, "createdAt": "2026-12-03T10:00:00Z"}
        elif command[1:3] == ["run", "list"]:
            out = self._runs
        else:
            target = Path(command[command.index("--dir") + 1]) / "artifact"
            target.mkdir(parents=True, exist_ok=True)
            (target / "a-attachment.json").write_text(
                json.dumps(self._reports[command[3]]), encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, b"", b"")
        return subprocess.CompletedProcess(command, 0, json.dumps(out).encode(), b"")
