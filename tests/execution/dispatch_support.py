# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Support the dispatch cases share: a clock that never waits, a script, and a plan builder.

Created: 2026-10-30
Last updated: 2026-12-06

This file contains ``FakeClock``, a monotonic clock that advances only when a
case tells it to; ``scripted_claude``, which scripts what the claude adapter's
dispatch returns or raises; ``plan_for``, which builds a
:class:`DispatchPlan` rooted in a temporary fixture store; ``gateway_plan``,
the live plan the 504 cases dispatch with; and ``record_constructions``, which
records the arguments an SDK client is built with. They sit here rather than
in a collected module, whose definitions collection reads as cases.

**It carries no case and no fixture.** A ``@pytest.fixture`` is discovered in the
module that declares it, so each collected module keeps its own two-line wiring
and calls these. Support defined inside a collected case module is reported by
``MQC_CMN_UNI_112328``, and this file discharges the declaration
``config/support_extraction.yaml`` carried for ``mqc_uni_dispatch.py``.

Specified by ``docs/design/harness_test_taxonomy.md`` section 13.
"""

from typing import Any, Callable, Optional

from execution.adapters.claude import ClaudeAdapter
from execution.dispatch import DispatchPlan


class FakeClock:
    """A monotonic clock that advances only when asked.

    Real time would make a spacing case a sleeping case, and a bounded-backoff
    case a case that sleeps repeatedly.

    Attributes:
        now (float): The current reading, in seconds.
    """

    def __init__(self) -> None:
        """Start the clock at zero.

        Returns:
            None
        """
        self.now = 0.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        """Return the current reading.

        Returns:
            float: Seconds since the clock started.
        """
        return self.now

    def sleep(self, seconds: float) -> None:
        """Advance the clock instead of waiting.

        Args:
            seconds (float): How long the dispatcher asked to wait.

        Returns:
            None
        """
        self.slept.append(seconds)
        self.now += seconds


def scripted_claude(
    monkeypatch: Any, entry: Optional[Callable[[Any, Any], Any]] = None
) -> Callable[..., list[Any]]:
    """Return a helper that scripts what the claude adapter's dispatch does.

    Patching the adapter rather than registering a test double keeps the
    registry, and therefore the conformance battery, exactly as it ships.

    Args:
        monkeypatch (Any): pytest's patcher.
        entry (Optional[Callable]): What each attempt logs, given the adapter
            and the request; the request itself where absent.

    Returns:
        Callable: Takes the responses to return or exceptions to raise, in
        order, the last repeated once exhausted, and returns the log of every
        request dispatched, shared across calls.
    """
    calls: list[Any] = []

    def script(*results: Any) -> list[Any]:
        """Install a scripted dispatch and return its call log.

        Args:
            *results (Any): Responses to return or exceptions to raise.

        Returns:
            list: Every request the adapter was asked to dispatch.
        """
        remaining = list(results)

        def fake_dispatch(adapter: Any, request: Any) -> Any:
            calls.append(request if entry is None else entry(adapter, request))
            outcome = remaining.pop(0) if len(remaining) > 1 else remaining[0]
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        monkeypatch.setattr(ClaudeAdapter, "dispatch", fake_dispatch)
        return calls

    return script


def plan_for(tmp_path: Any, mode: str = "live", record: bool = False) -> DispatchPlan:
    """Build a dispatch plan rooted in a temporary fixture store.

    Args:
        tmp_path (Any): pytest's temporary directory.
        mode (str): ``live`` or ``replay``.
        record (bool): Whether a live response is recorded.

    Returns:
        DispatchPlan: The plan.
    """
    return DispatchPlan(mode=mode, fixture_root=tmp_path, record=record)


# THE ROSTER TIMEOUT THE 504 CASES DISPATCH WITH, and the step they raise it by.
GATEWAY_ROSTER_MS = 120000
GATEWAY_STEP_SEC = 60.0


def gateway_plan(tmp_path: Any) -> DispatchPlan:
    """Build a live plan at the roster timeout and step the 504 cases use.

    Args:
        tmp_path (Any): pytest's temporary directory.

    Returns:
        DispatchPlan: Live, recording nothing.
    """
    return DispatchPlan(
        mode="live", fixture_root=tmp_path, timeout_ms=GATEWAY_ROSTER_MS,
        gateway_retry_step_sec=GATEWAY_STEP_SEC,
    )


def record_constructions(monkeypatch: Any, module: Any, name: str) -> list[dict[str, Any]]:
    """Replace an SDK client class with a recorder of the arguments it is built with.

    Args:
        monkeypatch (Any): pytest's patcher.
        module (Any): The SDK module holding the class.
        name (str): The class's name.

    Returns:
        list: One mapping of keyword arguments per construction.
    """
    built: list[dict[str, Any]] = []

    def record(**kwargs: Any) -> object:
        """Keep the keyword arguments of one construction.

        Args:
            **kwargs (Any): What the client was built with.

        Returns:
            object: A stand-in client.
        """
        built.append(kwargs)
        return object()

    monkeypatch.setattr(module, name, record)
    return built
