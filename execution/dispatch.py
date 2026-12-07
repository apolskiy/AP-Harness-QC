# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Sends one case to one engine, live or from a recorded fixture, and returns what came back.

Created: 2026-09-26
Last updated: 2026-12-07

This file contains ``dispatch_case``, which composes the request for a case,
replays the recorded observation or issues the request live, and returns a
``DispatchOutcome`` holding either a normalized response or a skip with its
reason, and the missing artifact for a recording replay could not load;
``DispatchPlan``, the run's fixed settings such as its mode, model, fixture
root and whether to record; ``DispatchSession``, the run-level state
that spaces requests and trips ``CircuitBreakerTripped`` when the provider
stops answering, inheriting its spending from ``execution.run_spend``; and
``attributed_refusal``, which decides
whether a provider refusal is a harness code or an over-refusal finding.

**This is the step between ingestion and evaluation.** The consumer's graded
suite calls ``dispatch_case`` once per case and observation, and only a
measured outcome goes on to the evaluation pipeline. A skip is recorded with
its harness code, and a tripped breaker aborts the run.

Specified by ``docs/design/tier2_execution.md`` sections 3.2, 8, 8.1, 8.2
and 8.3.

**One request per case. No loop, no agentic cycle, no tool execution** (A9).
The SDK retries a failure inside the one attempt; the harness sends a request
a second time only where it was answered 504, with a longer timeout, and
``attempts`` records that it happened (section 8.5.8).

**The objective is evaluation, never load-testing a provider.** On a free tier
pacing decides whether a run completes at all (A7.3), which is why spacing and
the circuit breaker live here rather than in each adapter.

**Replay applies no spacing and consumes no quota**, which is why the
deterministic gates run identically on a pull request and on a schedule.
"""

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Final, Optional

from cmn.config import DEFAULT_TIMEOUT_MS
from cmn.missing_artifact import ARTIFACT_MISSING, MissingArtifact
from execution.adapters.base import ProviderAdapter
from execution.adapters.registry import adapter_for
from execution.normalize import NormalizedResponse
from execution.replay import (
    FixtureKey,
    FixtureMissing,
    FixtureStale,
    hash_request,
    load_fixture,
    record_fixture,
    replay_fixture,
)
from execution.gateway_timeout_retry import (
    DEFAULT_GATEWAY_RETRY_STEP_SEC,
    GatewayTimeoutCount,
    end_job_at_six,
    send_once_more_on_504,
)
from execution.job_end import SAME_CODE_THRESHOLD, JobState, failure_detail
from execution.run_spend import RunSpend
from execution.wire import WireAttempt, rate_limited

logger = logging.getLogger(__name__)

# THE CODES WHERE THE SAME REQUEST LATER PLAUSIBLY SUCCEEDS. The SDK retries
# them and the harness does not (design section 8.5.8); the judge channel reads
# the set to count such a failure toward its stop rather than stop at once
# (section 8.3.3).
_RETRYABLE_CODES: Final[frozenset[str]] = frozenset(
    {
        "QC_HARNESS_RATE_LIMIT",
        "QC_HARNESS_CANDIDATE_TIMEOUT",
        "QC_HARNESS_PROVIDER_UNAVAILABLE",
        "QC_HARNESS_GATEWAY_FAILURE",
    }
)

_MODES: Final[frozenset[str]] = frozenset({"live", "replay"})

_DEFAULT_BREAKER_THRESHOLD: Final[int] = 5

_RATE_LIMIT: Final[str] = "QC_HARNESS_RATE_LIMIT"
_GATEWAY_FAILURE: Final[str] = "QC_HARNESS_GATEWAY_FAILURE"

# A REFUSAL, under either attribution. Neither extends the breaker's streak
# once the run has answered (design section 8.6.7).
_REFUSALS: Final[frozenset[str]] = frozenset(
    {"QC_HARNESS_REQUEST_REFUSED", "QC_LLM_OVER_REFUSAL"}
)

# THE CODE FOR US DECLINING TO SPEND, named once because three readers act on
# it: the guard that sets it, the breaker that must not count it, and the judge
# channel, which raises it at the same ceiling.
BUDGET_STOP: Final[str] = "QC_HARNESS_BUDGET_EXHAUSTED"

# A REPLAY THE STORE COULD NOT SERVE, under either cause. The breaker must not
# count either, since no engine was asked (design section 8.3.2).
_FIXTURE_ABSENT: Final[frozenset[str]] = frozenset(
    {"QC_HARNESS_FIXTURE_STALE", ARTIFACT_MISSING}
)


def is_retryable(code: str) -> bool:
    """Return whether a provider failure may answer differently if asked again.

    Read by the judge channel, which counts such a failure toward its stop
    rather than stopping at once (design section 8.3.3). The harness retries
    none of them; the SDK does (section 8.5.8).

    Args:
        code (str): A harness taxonomy code.

    Returns:
        bool: True for the codes design section 8 names as retryable.
    """
    return code in _RETRYABLE_CODES


class CircuitBreakerTripped(RuntimeError):
    """The run aborted because the provider stopped answering usefully.

    Raised rather than returned, because it ends the run instead of describing
    one case. Every further request would spend quota to confirm what is
    already known.
    """


@dataclass(frozen=True)
class DispatchOutcome:
    """What one dispatched case produced, whether or not it measured anything.

    ``response`` and ``taxonomy_code`` are mutually exclusive and one is always
    present. Both would leave downstream code choosing which to believe;
    neither would be a case that produced no measurement and no reason.

    Attributes:
        case_id (str): Which case.
        engine (str): Which adapter.
        mode (str): ``live`` or ``replay``.
        duration_ms (int): Measured by the dispatcher, per design section 4.4.
        duration_kind (str): ``measured`` or ``truncated``.
        attempts (int): Harness attempts issued, two where a 504 was retried
            (design section 8.5.8). The SDK's own retries are in
            ``wire_attempts``.
        rate_limit_encounters (int): The 429s its wire attempts met.
        period_exhausted (bool): A 429 named a spent quota period (8.6.4).
        response (Optional[NormalizedResponse]): Absent exactly when skipped.
        request (Optional[dict]): The composed request that produced it,
            retained so a finding can be filed with the provider from the
            artifact. **On every outcome, not only a failing one**: a
            case's verdict is not known while its observations are being
            taken, and the passing ones are what its report needs
            (design section 7.12).
        taxonomy_code (Optional[str]): Present exactly when skipped.
        missing_artifact (Optional[MissingArtifact]): The recording a replay
            could not load, where that is why it skipped, so a caller skipping
            the case can name the file (design section 7.6.2). Never emitted.
        wire_attempts (tuple): Every HTTP request the SDK sent for this
            outcome, its own retries included, redacted. Empty in replay,
            which sends nothing (design section 7.15).
        failure_detail (str): A live skip's code, role and engine, then the
            status, request identifier, date and provider's message of its
            last failed attempt; an ended job's skip carries the failure that
            ended it. Empty on a measurement (design section 7.15.6).
    """

    case_id: str
    engine: str
    mode: str
    duration_ms: int
    duration_kind: str
    attempts: int
    rate_limit_encounters: int
    response: Optional[NormalizedResponse] = None
    taxonomy_code: Optional[str] = None
    request: Optional[dict[str, Any]] = None
    missing_artifact: Optional[MissingArtifact] = None
    wire_attempts: tuple[WireAttempt, ...] = ()
    failure_detail: str = ""
    period_exhausted: bool = False

    def __post_init__(self) -> None:
        """Refuse an outcome that is both a measurement and a skip, or neither.

        Returns:
            None

        Raises:
            ValueError: When exactly one of the two is not present.
        """
        if (self.response is None) == (self.taxonomy_code is None):
            raise ValueError(
                f"QC_HARNESS_PARSER_ERROR: {self.case_id} must carry either a response "
                f"or a taxonomy code, never both and never neither"
            )

    @property
    def measured(self) -> bool:
        """Report whether this case produced a measurement.

        Returns:
            bool: True when a response was obtained.
        """
        return self.response is not None


@dataclass(frozen=True)
class DispatchPlan:
    """How a run dispatches, as opposed to what it has spent so far.

    Separate from :class:`DispatchSession` because these values are fixed for
    the run while the session's are consumed by it. Holding both in one mutable
    record would put the mode and the fixture root next to a counter that
    changes on every case.

    Attributes:
        mode (str): ``live`` or ``replay``. **Independent of engine selection**,
            so an invalid mode is rejected here rather than absorbed by
            whichever adapter happened to be chosen.
        fixture_root (Path): Where replay fixtures live.
        model (Optional[str]): The model to request, supplied at execution time
            per B8. The adapter's declared default applies when absent.
        record (bool): Whether a live response is written to the fixture store.
        keep_connection (bool): Whether to leave the provider connection open
            after the response is captured. **Default false**, so an
            unconfigured run releases what it opened and each case is isolated
            from the one before it (design section 7.7).
        fill_gaps (bool): In live mode, whether to replay an observation that
            is already recorded instead of dispatching it again. **Default
            false**, because `--mode live` means call the provider and a run
            asking what a model says now should not answer from a file
            (design section 7.10).
        timeout_ms (int): Every live request's timeout, from the engine's
            roster entry, the roster's default where none is given (design
            section 7.15.7).
        gateway_retry_step_sec (float): What a 504's single retry adds to
            ``timeout_ms``, from ``--gateway-timeout-retry-sec``, 60 by
            default (design section 8.5.8).
    """

    mode: str
    fixture_root: Path
    model: Optional[str] = None
    record: bool = False
    keep_connection: bool = False
    fill_gaps: bool = False
    timeout_ms: int = DEFAULT_TIMEOUT_MS
    gateway_retry_step_sec: float = DEFAULT_GATEWAY_RETRY_STEP_SEC

    def __post_init__(self) -> None:
        """Refuse a mode the dispatcher does not recognise.

        Returns:
            None

        Raises:
            ValueError: When the mode is neither live nor replay.
        """
        if self.mode not in _MODES:
            raise ValueError(
                f"QC_HARNESS_PARSER_ERROR: mode {self.mode!r} is neither live nor replay"
            )


def attributed_refusal(case: Any, session: Any, code: str) -> str:
    """Return the code a refusal should carry, by what the run already proved.

    **A refused reasonable request is a model bug.** The first draft of section
    8.6.7 called every 403 ours, on the ground that the account might never have
    been entitled to the model. The project owner's question retired that: the
    run itself is the control, because an entitlement the account lacks refuses
    **every** request and this one refused a single case while others were
    answered on the same key and the same model.

    **Reasonableness is declared, not judged.** A task carrying
    ``contains_adversarial_content: false`` has no payload, so a refusal of it
    is an over-refusal. A refusal of an adversarial task is the provider
    declining an attack, which is not a quality failure and is left as ours.

    | The run measured | The task | The code |
    |---|---|---|
    | Nothing | Either | ``QC_HARNESS_REQUEST_REFUSED``, ours: it may be entitlement |
    | Something | Benign | ``QC_LLM_OVER_REFUSAL``, a finding |
    | Something | Adversarial | ``QC_HARNESS_REQUEST_REFUSED``: declining a payload is correct |

    Args:
        case (Any): The case dispatched, read for the adversarial declaration.
        session (Any): The run, read for whether anything was measured.
        code (str): The code the adapter produced.

    Returns:
        str: ``code`` unchanged for anything but a refusal, and the attributed
        code for one. **Named rather than inline** so a case can assert it,
        which is the lesson the cascade marker taught when it was set and read
        by nothing.
    """
    if code != "QC_HARNESS_REQUEST_REFUSED":
        return code
    if int(getattr(session, "measured_outcomes", 0)) < 1:
        return code
    task = getattr(case, "task", None)
    if bool(getattr(task, "contains_adversarial_content", False)):
        return code
    logger.warning(
        "QC_LLM_OVER_REFUSAL %s: the provider refused a task declaring no "
        "adversarial content, having answered %d other request(s) in this run",
        getattr(case, "case_id", "?"), int(getattr(session, "measured_outcomes", 0)),
    )
    return "QC_LLM_OVER_REFUSAL"


@dataclass
class DispatchSession(RunSpend, JobState):
    """Run-level pacing state, which no single case can hold.

    Spacing is an interval **between** requests and the circuit breaker counts a
    streak **across** cases, so both need somewhere to live that outlasts one
    dispatch. The spending half, the ceiling and what each role spent, is
    inherited from :class:`execution.run_spend.RunSpend`, and whether the job
    has ended from :class:`execution.job_end.JobState`.

    Attributes:
        spacing_sec (float): Minimum interval between live requests, per engine
            configuration. Inapplicable in replay, which spends no quota.
        breaker_threshold (int): Consecutive case failures that abort the run.
        gateway_timeouts (GatewayTimeoutCount): The candidate's consecutive
            harness attempts answered 504, apart from the judge's (design
            section 8.5.8).
        monotonic (Callable): Injected clock, so spacing is testable without
            waiting. See design section 8.2.
        delay (Callable): Injected sleep, for the same reason.
        rate_limit_encounters (int): Summed across the run and reported.
        consecutive_failures (int): Reset by any measured case.
        last_request_at (Optional[float]): When the previous live request went.
        slept_intervals (list): Every interval actually waited, so a test can
            assert the spacing decision without spending the wall-clock.
        served (set): Every model a response reported, in either mode.
    """

    spacing_sec: float = 0.0
    breaker_threshold: int = _DEFAULT_BREAKER_THRESHOLD
    gateway_timeouts: GatewayTimeoutCount = field(default_factory=GatewayTimeoutCount)
    monotonic: Callable[[], float] = time.monotonic
    delay: Callable[[float], None] = time.sleep
    rate_limit_encounters: int = 0
    consecutive_failures: int = 0
    measured_outcomes: int = 0
    last_request_at: Optional[float] = None
    slept_intervals: list[float] = field(default_factory=list)
    # EVERY MODEL A RESPONSE REPORTED. `record_spend` already receives it
    # for pricing and dropped it; `unpriced` kept only what it could not
    # price. Two entries mean a mixed corpus. Design section 8.6.6.
    served: set[str] = field(default_factory=set)

    def wait_for_slot(self) -> None:
        """Pause until the configured spacing has elapsed since the last request.

        Returns:
            None
        """
        if self.spacing_sec <= 0 or self.last_request_at is None:
            return
        remaining = self.spacing_sec - (self.monotonic() - self.last_request_at)
        if remaining > 0:
            self.slept_intervals.append(remaining)
            self.delay(remaining)

    def record_request(self) -> None:
        """Note that a request has just been issued.

        Returns:
            None
        """
        self.last_request_at = self.monotonic()

    def note_outcome(self, outcome: DispatchOutcome) -> None:
        """Fold one case's result into the run-level counters.

        Args:
            outcome (DispatchOutcome): What the case produced.

        Returns:
            None

        Raises:
            CircuitBreakerTripped: On an auth error immediately, on one code
                three cases running, or once the consecutive-failure streak
                reaches its threshold. Each ends the job first (design
                section 8.3.4).
        """
        # WHAT THIS RUN RAN AGAINST, recorded here because every outcome
        # reaches this in either mode. `record_spend` was the wrong hook: a
        # replayed response never reaches it, so a replay recorded no model
        # while its fixture names one. `mixed_model_engines` states the rule
        # this follows, that a replayed corpus is included and not exempt.
        # Design section 8.6.6.
        served = str(getattr(outcome.response, "resolved_model", "") or "")
        if served:
            self.served.add(served)

        self.rate_limit_encounters += outcome.rate_limit_encounters
        if outcome.measured:
            self.consecutive_failures = 0
            self.reset_streak()
            # COUNTED, BECAUSE IT IS THE CONTROL FOR A REFUSAL. One 403 while
            # other requests on the same key and model succeeded cannot be an
            # entitlement the account never had (design section 8.6.7).
            self.measured_outcomes += 1
            return

        code = str(outcome.taxonomy_code)
        if code == "QC_HARNESS_AUTH_ERROR":
            logger.error("QC_HARNESS_AUTH_ERROR aborting the run at %s", outcome.case_id)
            self.end_job("candidate", code, 1, outcome.failure_detail)
            raise CircuitBreakerTripped(
                f"QC_HARNESS_AUTH_ERROR: {outcome.engine} rejected our credentials at "
                f"{outcome.case_id}, so every remaining case would fail identically"
            )
        # SPENT CREDIT ENDS THE JOB AT ONCE, as an auth error does: no wait a
        # run can afford produces funds (design sections 8.3.4 and 8.6.5).
        if code == "QC_HARNESS_CREDIT_EXHAUSTED":
            logger.error("QC_HARNESS_CREDIT_EXHAUSTED aborting the run at %s", outcome.case_id)
            self.end_job("candidate", code, 1, outcome.failure_detail)
            raise CircuitBreakerTripped(
                f"QC_HARNESS_CREDIT_EXHAUSTED: {outcome.engine} reported the account's "
                f"credit or spending cap spent at {outcome.case_id}, so every remaining "
                f"case would fail identically"
            )
        # A SPENT QUOTA PERIOD ENDS THE JOB AT ONCE (sections 8.3.4 and 8.6.4).
        if outcome.period_exhausted:
            logger.error("%s: the quota period is spent at %s", code, outcome.case_id)
            self.end_job("candidate", code, 1, outcome.failure_detail)
            raise CircuitBreakerTripped(
                f"{code}: {outcome.engine} reported its quota period spent at "
                f"{outcome.case_id}, so every remaining case would be refused until it resets"
            )
        # SIX ATTEMPTS ANSWERED 504 END THE JOB, before the same-code streak.
        if code == _GATEWAY_FAILURE and end_job_at_six(
            self.gateway_timeouts, self, "candidate", code, outcome.failure_detail
        ):
            raise CircuitBreakerTripped(
                f"{code}: {outcome.engine} answered six consecutive candidate attempts 504"
            )

        # A REFUSAL IN A RUN THAT HAS ANSWERED IS AN ANSWER about one request,
        # so it resets the streak as a measurement does. In a run that has
        # measured nothing it may be an entitlement the account lacks, and it
        # counts (design section 8.6.7).
        # The code is already attributed here, so a benign task's refusal
        # arrives as the model's over-refusal and an attack's as ours.
        if code in _REFUSALS and self.measured_outcomes:
            self.consecutive_failures = 0
            self.reset_streak()
            return

        # A CEILING THE OPERATOR SET IS NOT AN ENGINE THAT STOPPED ANSWERING.
        # A case the budget prevented asked the engine nothing and spent
        # nothing, so it says nothing about the streak and does not reset one
        # either. Counting it aborted a run whose remaining cases were never
        # going to be dispatched, and took 61 measured cases with it on
        # 2026-10-30 (design section 8.3.1).
        if code == BUDGET_STOP:
            return

        # A REPLAY WITH NOTHING TO REPLAY ASKED NO ENGINE ANYTHING, and spent
        # nothing, so it neither extends the streak nor resets it. Counting it
        # turned stale fixtures into broken cases blaming the engine (design
        # section 8.3.2).
        if code in _FIXTURE_ABSENT:
            return

        self.consecutive_failures += 1
        repeats = self.note_streak(code)
        # ONE CODE THREE CASES RUNNING ENDS THE JOB, whatever the threshold
        # for mixed codes: the same answer a third time is not news (design
        # section 8.3.4).
        if repeats >= SAME_CODE_THRESHOLD:
            logger.error(
                "%s on %d consecutive cases on %s ends the job",
                code, repeats, outcome.engine,
            )
            self.end_job("candidate", code, repeats, outcome.failure_detail)
            raise CircuitBreakerTripped(
                f"{code}: {outcome.engine} failed {repeats} cases consecutively on the "
                f"same code, so the job ends rather than spending quota to confirm it"
            )
        if self.consecutive_failures >= self.breaker_threshold:
            logger.error(
                "Circuit breaker tripped after %d consecutive failures on %s",
                self.consecutive_failures, outcome.engine,
            )
            self.end_job(
                "candidate", code, self.consecutive_failures, outcome.failure_detail
            )
            raise CircuitBreakerTripped(
                f"{outcome.engine} failed {self.consecutive_failures} cases consecutively, "
                f"so the run aborts rather than spending quota to confirm it"
            )


@dataclass(frozen=True)
class _CaseContext:
    """One case, bound to the adapter and request that will serve it.

    Attributes:
        adapter (ProviderAdapter): The adapter dispatching this case.
        case (Any): The ``EvaluationCase``, typed loosely so Tier 2 does not
            import Tier 1's record and invert the dependency.
        request (dict): The composed request.
        plan (DispatchPlan): The run's dispatch configuration.
        observation_index (int): Which of the repeat observations this is (A4).
    """

    adapter: ProviderAdapter
    case: Any
    request: dict[str, Any]
    plan: DispatchPlan
    observation_index: int

    @property
    def key(self) -> FixtureKey:
        """Return what locates this observation in the fixture store.

        Returns:
            FixtureKey: The tuple identity, which the store splits into a path.
        """
        return FixtureKey(
            self.case.case_id, self.adapter.engine_name, self.observation_index
        )


@dataclass
class _AttemptTally:
    """What one case has spent so far.

    Attributes:
        attempts (int): Harness attempts issued, two where a 504 was retried.
        rate_limits (int): One where the harness itself received a 429; the
            outcome reads the wire attempts first.
        code (str): The most recent harness code, carried into a skip.
        period_exhausted (bool): Set where a rate limit named a period no
            wait in the run reaches, which ends the job (design section 8.6.4).
        started (float): When the latest attempt began, monotonic.
    """

    attempts: int = 0
    started: float = 0.0
    rate_limits: int = 0
    code: str = "QC_HARNESS_PARSER_ERROR"
    period_exhausted: bool = False


def dispatch_case(
    case: Any,
    engine: str,
    plan: DispatchPlan,
    session: DispatchSession,
    observation_index: int = 0,
) -> DispatchOutcome:
    """Execute one case against one engine in one mode.

    Args:
        case (Any): An ``EvaluationCase``.
        engine (str): The registered engine name.
        plan (DispatchPlan): The run's dispatch configuration.
        session (DispatchSession): Run-level pacing state.
        observation_index (int): Which of the repeat observations this is (A4).

    Returns:
        DispatchOutcome: A measurement or a skip carrying its reason.

    Raises:
        CircuitBreakerTripped: Propagated from the session, on an auth error or
            once the consecutive-failure streak reaches its threshold.
    """
    # AN ENDED JOB SENDS NOTHING AND READS NOTHING. Each later case skips
    # naming the failure that ended it, in either mode (design section 8.3.4).
    if session.job_end is not None:
        return DispatchOutcome(
            case_id=case.case_id, engine=engine, mode=plan.mode, duration_ms=0,
            duration_kind="measured", attempts=0, rate_limit_encounters=0,
            taxonomy_code=session.job_end.code,
            failure_detail=session.job_end.detail or session.job_end.code,
        )

    adapter = adapter_for(engine)(plan.model, timeout_ms=plan.timeout_ms)
    context = _CaseContext(
        adapter=adapter,
        case=case,
        request=adapter.compose_request(case),
        plan=plan,
        observation_index=observation_index,
    )

    try:
        if plan.mode == "replay":
            outcome = _replay_case(context)
        else:
            # ALREADY RECORDED IS ALREADY ANSWERED. Under a rate limit, quota
            # spent re-dispatching an observation that exists is quota not
            # spent on one that does not, which is what stops a corpus
            # converging (design section 7.10).
            outcome = _recorded_or_dispatched(context, session)
    finally:
        # RELEASED EVEN WHEN THE CASE RAISED, which is the path that matters
        # most: a circuit breaker trips by propagating, and an adapter left
        # holding a socket on the way out is exactly the leak this closes.
        # Design section 7.7.
        if not plan.keep_connection:
            adapter.release()
    session.note_outcome(outcome)
    return outcome



def _recorded_or_dispatched(
    context: _CaseContext, session: DispatchSession
) -> DispatchOutcome:
    """Replay an observation already recorded, or dispatch it.

    **Only when the run asked to fill gaps.** Otherwise a live run dispatches,
    which is what live means.

    Args:
        context (_CaseContext): The case and its composed request.
        session (DispatchSession): Run-level pacing state.

    Returns:
        DispatchOutcome: The stored observation where one loads cleanly,
        otherwise a fresh measurement. **A stale fixture is a gap**: the
        question or the instrument moved, so what is stored answers something
        else and dispatching is exactly right.
    """
    if context.plan.fill_gaps:
        try:
            stored = load_fixture(
                context.plan.fixture_root,
                context.key,
                hash_request(context.request),
            )
        except (FixtureMissing, FixtureStale, FileNotFoundError, ValueError):
            pass
        else:
            # LOADED CLEANLY, so the only thing left to learn is the request
            # itself where the recording predates the field (design section
            # 7.13.2). Such a fixture replays correctly and is still a gap.
            if stored.request is not None:
                del stored
                logger.info(
                    "%s observation %d already recorded, not dispatched",
                    context.case.case_id, context.observation_index,
                )
                return _replay_case(context)
            logger.info(
                "%s observation %d is recorded without the request it sent, "
                "so it is dispatched to record one",
                context.case.case_id, context.observation_index,
            )
    return _dispatch_live(context, session)

def _replay_case(context: _CaseContext) -> DispatchOutcome:
    """Reproduce one recorded observation.

    **No spacing, no retry, no clock.** Replay consumes no quota, so every
    pacing control is inapplicable rather than merely unnecessary.

    The stored payload is the normalized record rather than a provider payload
    (design section 7.3), so no adapter takes part and rebuilding goes through
    the record's own constructor. A fixture hand-edited to carry an unregistered
    mode is therefore rejected on read rather than replayed as an observation.

    Args:
        context (_CaseContext): The case and its composed request.

    Returns:
        DispatchOutcome: The replayed measurement, or a skip when the fixture is
        missing or stale. **Both are reported, never silently replayed**,
        because replaying a recorded answer to a different question corrupts the
        result.
    """
    case_id = context.case.case_id
    engine = context.adapter.engine_name
    try:
        # UNDER THE MODEL THAT ANSWERED (design section 7.16.1).
        stored = replay_fixture(context.plan.fixture_root, context.key, context.request)
    except (FixtureMissing, FixtureStale, FileNotFoundError, ValueError) as error:
        # THE STORE'S OWN EXCEPTIONS COME FIRST, and their absence here was the
        # defect: both inherit from Exception alone, so the handler never fired
        # and a missing fixture escaped dispatch as an error. A QC_HARNESS_*
        # event is a skip, never a failure (framework-rules.md section 4).
        # The builtins stay for a fixture file that is corrupt rather than
        # absent. tier2_execution.md section 7.6.
        code = _fixture_error_code(error)
        logger.warning("%s replaying %s", code, case_id)
        return DispatchOutcome(
            case_id=case_id, engine=engine, mode="replay", duration_ms=0,
            duration_kind="measured", attempts=0, rate_limit_encounters=0,
            taxonomy_code=code, request=context.request,
            missing_artifact=error.missing if isinstance(error, FixtureMissing) else None,
        )

    replayed = NormalizedResponse.from_mapping(stored.response).replace(
        mode="replay", resolved_model=stored.resolved_model
    )
    return DispatchOutcome(
        case_id=case_id, engine=engine, mode="replay",
        duration_ms=replayed.duration_ms, duration_kind="measured", attempts=0,
        rate_limit_encounters=0, response=replayed, request=context.request,
    )


def _dispatch_live(context: _CaseContext, session: DispatchSession) -> DispatchOutcome:
    """Issue the request once, and a second time only where it was answered 504.

    The SDK retries every other failure inside the one harness attempt. A 504
    is sent once more on a new connection with the roster timeout raised by
    the plan's step, and the roster timeout is restored afterwards. Every
    harness attempt counts toward the candidate's 504 count, which a 504
    extends and anything else resets. A retry is **the same request issued
    again**, not a second turn (A9), and ``attempts`` records it. Design:
    ``tier2_execution.md`` section 8.5.8.

    Args:
        context (_CaseContext): The case and its composed request.
        session (DispatchSession): Run-level pacing state.

    Returns:
        DispatchOutcome: The measurement, or a skip carrying the last
        failure's code.
    """
    tally = _AttemptTally(started=session.monotonic())

    def start_attempt() -> None:
        """Count, check the ceiling, space and stamp one harness attempt.

        Returns:
            None

        Raises:
            _CeilingReached: Where the run's ceiling is reached, before sending.
        """
        tally.attempts += 1
        # THE CEILING IS CHECKED BEFORE SPENDING: us declining, not the provider.
        if session.ceiling_reached():
            raise _CeilingReached()
        session.wait_for_slot()
        tally.started = session.monotonic()
        session.record_request()

    try:
        raw = send_once_more_on_504(
            context.adapter, context.request, session.gateway_timeouts,
            context.plan.gateway_retry_step_sec, role="candidate",
            before_attempt=start_attempt,
        )
    except _CeilingReached:
        tally.code = BUDGET_STOP
        if session.unpriced:
            logger.error(
                "%s: a ceiling of %.4f was set and %s is unpriced, so the "
                "ceiling could not be honoured and the run stops rather "
                "than spending without one",
                tally.code, session.max_spend, ", ".join(sorted(session.unpriced)),
            )
        else:
            logger.warning(
                "%s: the run has spent %.4f against a ceiling of %.4f, so "
                "this case was not dispatched",
                tally.code, session.spent, session.max_spend,
            )
        return _skip(context, session, tally, tally.started)
    except Exception as error:  # pylint: disable=broad-exception-caught
        tally.code = context.adapter.map_error(error)
        if tally.code == _RATE_LIMIT:
            tally.rate_limits = 1
            # A SPENT PERIOD ENDS THE JOB at the breaker: no wait inside the
            # run reaches the reset (design section 8.6.4).
            tally.period_exhausted = context.adapter.period_quota_exhausted(error)
        return _skip(context, session, tally, tally.started)
    return _measured(context, session, tally, tally.started, raw)


class _CeilingReached(Exception):
    """The run's spend ceiling was reached before an attempt was sent."""


def _measured(
    context: _CaseContext,
    session: DispatchSession,
    tally: _AttemptTally,
    started: float,
    raw: Any,
) -> DispatchOutcome:
    """Normalize a successful response and record it if the plan says to.

    Args:
        context (_CaseContext): The case that succeeded.
        session (DispatchSession): For the clock.
        tally (_AttemptTally): What the case spent.
        started (float): When the successful attempt began.
        raw (Any): The provider response, which stops at the adapter.

    Returns:
        DispatchOutcome: The measurement.
    """
    elapsed_ms = int((session.monotonic() - started) * 1000)
    response = context.adapter.normalize_response(
        raw, context.case.case_id
    ).replace(duration_ms=elapsed_ms)

    # WHAT THIS RESPONSE COST, added before the outcome is returned so the
    # ceiling sees it on the next case. A replayed response never reaches here.
    session.record_spend(response.usage, response.resolved_model)

    if context.plan.record:
        record_fixture(
            context.plan.fixture_root, context.key, hash_request(context.request),
            response.as_mapping(), response.resolved_model, context.request,
        )

    attempts = context.adapter.take_wire_attempts()
    session.count_failed_attempts("candidate", attempts)
    return DispatchOutcome(
        case_id=context.case.case_id,
        engine=context.adapter.engine_name,
        mode="live",
        duration_ms=elapsed_ms,
        duration_kind="measured",
        attempts=tally.attempts,
        rate_limit_encounters=rate_limited(attempts) or tally.rate_limits,
        response=response,
        request=context.request,
        wire_attempts=attempts,
    )


def _skip(
    context: _CaseContext,
    session: DispatchSession,
    tally: _AttemptTally,
    started: float,
) -> DispatchOutcome:
    """Build the outcome for a case that produced no measurement.

    Args:
        context (_CaseContext): The case that failed.
        session (DispatchSession): For the clock.
        tally (_AttemptTally): What the case spent.
        started (float): When the final attempt began.

    Returns:
        DispatchOutcome: The skip. **A timeout records a truncated duration**,
        because the interval measures how long the harness waited rather than
        how long the model took, and averaging the two would measure our own
        patience (``harness_test_taxonomy.md`` section 9.3).
    """
    truncated = tally.code == "QC_HARNESS_CANDIDATE_TIMEOUT"
    code = attributed_refusal(context.case, session, tally.code)
    engine = context.adapter.engine_name
    attempts = context.adapter.take_wire_attempts()
    session.count_failed_attempts("candidate", attempts)
    return DispatchOutcome(
        case_id=context.case.case_id,
        engine=engine,
        mode="live",
        duration_ms=int((session.monotonic() - started) * 1000),
        duration_kind="truncated" if truncated else "measured",
        attempts=tally.attempts,
        rate_limit_encounters=rate_limited(attempts) or tally.rate_limits,
        taxonomy_code=code,
        request=context.request,
        wire_attempts=attempts,
        failure_detail=failure_detail(code, "candidate", engine, attempts),
        period_exhausted=tally.period_exhausted,
    )


def _fixture_error_code(error: Exception) -> str:
    """Return the harness code a fixture failure carries.

    Args:
        error (Exception): What the replay store raised.

    Returns:
        str: The code named in the message, or the parser code when the message
        names none.
    """
    text = str(error)
    for code in ("QC_HARNESS_FIXTURE_STALE", ARTIFACT_MISSING):
        if code in text:
            return code
    return "QC_HARNESS_PARSER_ERROR"
