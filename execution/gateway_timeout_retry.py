# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""The 504 retry: a request answered 504 is sent once more with a longer timeout.

Created: 2026-12-05
Last updated: 2026-12-05

This file contains ``send_once_more_on_504``, which sends one request through
an adapter and, where it is answered 504, sends it once more on a new
connection with the timeout raised by a step, then restores the timeout;
``GatewayTimeoutCount``, one role's consecutive harness attempts answered 504;
``end_job_at_six``, which ends the job when a count reaches six;
``http_status``, which reads the status a provider exception carries; and the
504 status, the threshold of six and the default step of 60 seconds.

**The candidate dispatcher and the judge channel both send through it**, in
``execution/dispatch.py`` and ``execution/judge_channel.py``, each with its own
count. What follows a failure, a skip or a stopped judge, and the job ending
at the sixth attempt, stays with each caller.

**The SDK retries everything else, and the harness nothing else.** A 502 is
not retried, and a client timeout is not a 504.

Specified by ``docs/design/tier2_execution.md`` section 8.5.8.
"""

import logging
from dataclasses import dataclass
from typing import Any, Callable, Final, Optional

logger = logging.getLogger(__name__)

__all__ = (
    "DEFAULT_GATEWAY_RETRY_STEP_SEC", "GATEWAY_TIMEOUT_STATUS", "GATEWAY_TIMEOUT_THRESHOLD",
    "GatewayTimeoutCount", "end_job_at_six", "http_status", "send_once_more_on_504",
)

GATEWAY_TIMEOUT_STATUS: Final[int] = 504
GATEWAY_TIMEOUT_THRESHOLD: Final[int] = 6
DEFAULT_GATEWAY_RETRY_STEP_SEC: Final[float] = 60.0


def http_status(error: Exception) -> Optional[int]:
    """Return the HTTP status a provider exception carries, if it carries one.

    The openai and anthropic SDKs carry it in ``status_code`` and the Gen AI
    SDK in ``code``. Read apart from the taxonomy because ``502`` and ``504``
    share a code and only a ``504`` is retried.

    Args:
        error (Exception): The provider's exception.

    Returns:
        Optional[int]: The status, or None where the exception carries no
        integer one, such as a client timeout.
    """
    status = getattr(error, "status_code", getattr(error, "code", None))
    return status if isinstance(status, int) and not isinstance(status, bool) else None


@dataclass
class GatewayTimeoutCount:
    """One role's consecutive harness attempts answered 504.

    Each harness attempt counts once, whatever the SDK sent inside it; one
    ending any other way resets the count.

    Attributes:
        attempts (int): The consecutive attempts answered 504.
    """

    attempts: int = 0

    def note(self, answered_504: bool) -> int:
        """Fold one harness attempt into the count.

        Args:
            answered_504 (bool): Whether the attempt was answered 504.

        Returns:
            int: The count after it.
        """
        self.attempts = self.attempts + 1 if answered_504 else 0
        return self.attempts

    @property
    def reached(self) -> bool:
        """Report whether the count has reached the threshold that ends the job.

        Returns:
            bool: True at six or more.
        """
        return self.attempts >= GATEWAY_TIMEOUT_THRESHOLD


def end_job_at_six(
    count: GatewayTimeoutCount, state: Any, role: str, code: str, detail: str
) -> bool:
    """End the job where a role's count has reached six, and report whether it did.

    Args:
        count (GatewayTimeoutCount): The role's 504 count.
        state (Any): The run's :class:`execution.job_end.JobState`, or None
            where there is no run to end.
        role (str): ``candidate`` or ``judge``.
        code (str): The failure's harness code.
        detail (str): The failure, as ``failure_detail`` states it.

    Returns:
        bool: True where the count has reached six, the job then ended.
    """
    if not count.reached:
        return False
    logger.error(
        "%s: %d consecutive %s attempts answered 504 end the job", code, count.attempts, role,
    )
    if state is not None:
        state.end_job(role, code, count.attempts, detail)
    return True


def send_once_more_on_504(
    adapter: Any,
    request: Any,
    count: GatewayTimeoutCount,
    step_sec: float,
    *,
    role: str,
    before_attempt: Optional[Callable[[], None]] = None,
) -> Any:
    """Send a request, and once more on a new connection where it was answered 504.

    The retry goes at the adapter's timeout plus ``step_sec``, and is not sent
    where the count has reached six. The adapter's timeout is restored
    afterwards, whatever happened. Every attempt is folded into ``count``.

    Args:
        adapter (Any): The :class:`ProviderAdapter` to send through.
        request (Any): The provider request.
        count (GatewayTimeoutCount): The role's 504 count.
        step_sec (float): What the retry adds to the timeout.
        role (str): ``candidate`` or ``judge``, for the log line.
        before_attempt (Optional[Callable]): Called before each attempt, and
            free to raise to stop before sending.

    Returns:
        Any: The provider's response.

    Raises:
        Exception: Whatever the last attempt raised, or ``before_attempt``.
    """
    base_ms = adapter.timeout_ms
    try:
        for attempt in (1, 2):
            if before_attempt is not None:
                before_attempt()
            try:
                raw = adapter.dispatch(request)
            except Exception as error:  # pylint: disable=broad-exception-caught
                answered_504 = http_status(error) == GATEWAY_TIMEOUT_STATUS
                count.note(answered_504)
                if not answered_504 or attempt == 2 or count.reached:
                    raise
                retry_ms = base_ms + int(round(step_sec * 1000))
                logger.warning(
                    "QC_HARNESS_GATEWAY_FAILURE: %s %s answered 504, sent once more "
                    "with a %d ms timeout", role, adapter.engine_name, retry_ms,
                )
                # A NEW CONNECTION, since the failed one can stay pinned to the
                # path that timed out (design section 7.11).
                adapter.release()
                adapter.set_timeout_ms(retry_ms)
                continue
            count.note(False)
            return raw
        raise AssertionError("unreachable: the second attempt returns or raises")
    finally:
        if adapter.timeout_ms != base_ms:
            adapter.release()
            adapter.set_timeout_ms(base_ms)
