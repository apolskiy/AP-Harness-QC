# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""The connection the LLM judge is called through, kept apart from the model under test.

Created: 2026-09-26
Last updated: 2026-12-07

This file contains :class:`JudgeChannel`, which owns one judge engine's
adapter and connection, paces its own requests, and through ``invoke`` returns
a live or a recorded judgement for a composed judge request;
:class:`JudgementPlan`, the run's choice of live or replay, fixture root and
recording; and ``judge_channel_from_roster``, which builds the channel for the
judge engine the roster configures.

**The consumer's graded suite builds a channel once and hands its ``invoke``
to evaluation**, which calls it at the judging step for every response that
clears the screen and the assertions. A judgement missing in replay raises,
and the run records a skip rather than calling the judge live. A judge that
will not answer stops the channel for the rest of the run and ends the run's
job, and ``stopped`` names the code and ``stopped_detail`` what the provider
said, so a consumer skips every later case before buying its response.

Specified by ``docs/design/tier2_execution.md`` sections 7.7.3 and 8.3.3.

**This module hands out a callable and nothing else.** Tier 3 holds the judge
binding and knows only that ``invoke`` can be called with a composed request;
it does not import this module and this module does not import it. Neither tier
imports the other today, in either direction, and a factory returning a
``JudgeBinding`` would have been the first breach.

**The channel builds its own adapter rather than accepting one.** A judge
frequently names the same provider as the candidate under the zero-cost
configuration (A3), which is exactly what makes sharing a client tempting and
wrong: it blurs which call spent which part of one free-tier quota, and it puts
the judge's request on the socket that has just carried adversarial content.

**And it paces itself.** Judge calls were previously unpaced while candidate
calls waited out a configured interval, both against the same quota.

**Each live judgement that returns logs one ``judge usage:`` line** naming the
engine, model, case, observation and token counts of that call.

**A channel whose plan carries the run's session as ``budget`` spends against
``--max-spend``.** It asks the run's ceiling before each live request and
raises ``QC_HARNESS_BUDGET_EXHAUSTED`` once it is reached, sending nothing, and
charges the run's ``spent`` with each live judgement's cost.
"""

import dataclasses
import logging
from dataclasses import dataclass, field
from pathlib import Path
from types import TracebackType
from typing import Any, Optional

from cmn.tokens import TokenUsage
from cmn.config import (
    DEFAULT_JUDGE_TIMEOUT_MS,
    load_engines,
    load_judge_engine,
    load_judge_model,
    resolve_judge_engine,
)
from execution.adapters.registry import (
    JUDGE_ROLE,
    adapter_for,
    engines_for_role,
)
from execution.dispatch import BUDGET_STOP, DispatchSession, is_retryable
from execution.gateway_timeout_retry import (
    DEFAULT_GATEWAY_RETRY_STEP_SEC,
    GatewayTimeoutCount,
    end_job_at_six,
    send_once_more_on_504,
)
from execution.job_end import failure_detail
from execution.wire import WireAttempt
from execution.replay import (
    FixtureMissing,
    FixtureStale,
    JudgementKey,
    hash_request,
    load_judgement,
    record_judgement,
    replay_judgement,
)

logger = logging.getLogger(__name__)



@dataclass(frozen=True)
class JudgementPlan:
    """How a judge channel obtains a judgement, as opposed to which judge.

    Mirrors :class:`~execution.dispatch.DispatchPlan`, and is separate from the
    channel for the same reason: the channel holds an adapter and a connection,
    while this holds the run's choices.

    Attributes:
        mode (str): ``live`` or ``replay``, already resolved by
            :func:`cmn.options.resolve_judge_mode`, which defaults it to
            ``--mode`` and refuses the incoherent quadrant (design 5A.5).
        fixture_root (Optional[Path]): Where judgements are stored. **Required
            for replay**, and absent means a live channel that records nothing,
            which is what a test wants.
        candidate_engine (Optional[str]): Which engine produced the output being
            graded. **Required wherever a fixture root is**, because it is half
            the judgement's identity and omitting it is what let a second
            engine's recording overwrite the first's (design 7.9.3). Absent is
            permitted only for a channel that touches no fixtures.
        record (bool): Whether a live judgement is stored for later replay.
        fill_gaps (bool): In live mode, whether to replay a judgement that
            is already recorded instead of asking again. **Mirrors
            `DispatchPlan.fill_gaps`**, which the candidate path has had
            since recording was a multi-day activity; without it here, a
            run needing two judgements re-judged all ninety-two.
        budget (Optional[DispatchSession]): The run's own session, holding
            ``--max-spend``. Read for the ceiling before each live request and
            charged after each live judgement; its pacing is not used. Absent
            means the judge spends against no ceiling. **Excluded from
            comparison and hashing**, being state rather than a choice.
        timeout_ms (int): Every judge request's timeout, separate from the
            candidate's `DispatchPlan.timeout_ms`;
            :func:`judge_channel_from_roster` sets it from the judge engine's
            roster `judge_timeout_ms` (design section 7.15.9).
        gateway_retry_step_sec (float): What a judge 504's single retry adds
            to ``timeout_ms``, the candidate's step, 60 by default (design
            section 8.5.8).
    """

    mode: str = "live"
    fixture_root: Optional[Path] = None
    candidate_engine: Optional[str] = None
    fill_gaps: bool = False
    record: bool = False
    budget: Optional[DispatchSession] = field(default=None, compare=False, hash=False)
    timeout_ms: int = DEFAULT_JUDGE_TIMEOUT_MS
    gateway_retry_step_sec: float = DEFAULT_GATEWAY_RETRY_STEP_SEC

    def __post_init__(self) -> None:
        """Refuse a plan that cannot do what it says.

        Returns:
            None

        Raises:
            ValueError: With ``QC_HARNESS_PARSER_ERROR`` for an unregistered
                mode, or for replay with nowhere to read from. **Refused here
                rather than at the first judgement**, so a misconfigured run
                does not spend candidate quota before discovering it cannot
                grade what it bought.
        """
        if self.mode not in ("live", "replay"):
            raise ValueError(
                f"QC_HARNESS_PARSER_ERROR: {self.mode!r} is not a judge mode"
            )
        if self.mode == "replay" and self.fixture_root is None:
            raise ValueError(
                "QC_HARNESS_PARSER_ERROR: judge replay names no fixture root, "
                "so there is nothing to replay from"
            )
        # REFUSED HERE RATHER THAN AT THE FIRST JUDGEMENT, for the same reason
        # the clause above is: a fixture root without a candidate engine
        # addresses a file shared by every engine, which is the state that
        # destroyed 96 judgements before anything noticed.
        if self.fixture_root is not None and self.candidate_engine is None:
            raise ValueError(
                "QC_HARNESS_PARSER_ERROR: judge fixtures are named without a "
                "candidate engine, so two engines would address one file"
            )


class JudgeChannel:
    """One judge engine, with its own adapter, pacing and release.

    Usable as a context manager, which is the form that releases on the way out
    of an exception as well as a return.

    Attributes:
        engine (str): The engine that grades.
    """

    def __init__(
        self,
        engine: str,
        model: Optional[str] = None,
        spacing_sec: float = 0.0,
        *,
        keep_connection: bool = False,
        plan: Optional[JudgementPlan] = None,
    ) -> None:
        """Construct a judge channel and the adapter it owns.

        **The adapter is built here, never passed in.** Accepting one would
        make sharing the candidate's client a caller's decision, and the point
        of this class is that it is not available as a decision.

        Args:
            engine (str): The registered engine that grades.
            model (Optional[str]): The model to request, or the adapter's
                declared default.
            spacing_sec (float): Minimum interval between judge requests, from
                the engine roster. **The judge's own budget**, tracked
                separately from the candidate's so neither absorbs the other's
                waiting.
            keep_connection (bool): Whether to hold the connection between
                judgements. Default false, matching the candidate rule in
                design section 7.7.2.
            plan (Optional[JudgementPlan]): How judgements are obtained, and
                the timeout each judge request is sent with. Absent means live
                with no recording, against no ceiling, at the default timeout.

        Returns:
            None
        """
        self._plan = plan or JudgementPlan()
        self._adapter = adapter_for(engine)(model, timeout_ms=self._plan.timeout_ms)
        self._session = DispatchSession(spacing_sec=spacing_sec)
        self._keep_connection = keep_connection
        # WHAT THE JUDGE HAS COST SO FAR, accumulated because a run asks
        # once at the end and a single judgement cannot answer it. Replayed
        # judgements add nothing, which is correct: a stored reply was paid for
        # when it was recorded, not when it is read.
        self._usage = TokenUsage()
        # THE HTTP ATTEMPTS OF THE LAST LIVE JUDGEMENT, until the pipeline
        # takes them through the binding (design section 7.15.1).
        self._wire_attempts: tuple[WireAttempt, ...] = ()
        self._budget = self._plan.budget
        # THE CODE THE JUDGE STOPPED ON, held for the run (design section
        # 8.3.3). The count of consecutive failures lives on the session,
        # beside the threshold the candidate breaker reads.
        self._stopped: Optional[str] = None
        self._stopped_detail = ""
        # THE JUDGE'S CONSECUTIVE ATTEMPTS ANSWERED 504, never added to the
        # candidate's (design section 8.5.8).
        self._gateway_timeouts = GatewayTimeoutCount()

    @property
    def engine(self) -> str:
        """Return the engine that grades.

        Returns:
            str: The registered engine name.
        """
        return self._adapter.engine_name

    @property
    def adapter(self) -> Any:
        """Return the adapter this channel owns.

        Exposed so that ``MQC_EXE_UNI_113212`` can establish it is not the
        candidate's. **Reading it is not borrowing it**: nothing dispatches
        through an adapter it did not build.

        Returns:
            Any: The :class:`ProviderAdapter` constructed for this channel.
        """
        return self._adapter

    @property
    def plan(self) -> JudgementPlan:
        """Return how this channel obtains judgements.

        Read-only, and exposed so a consumer can assert what it configured
        arrived. A flag set on a plan the channel never received reads as
        working until a bill says otherwise.

        Returns:
            JudgementPlan: The plan this channel was built with.
        """
        return self._plan

    @property
    def stopped(self) -> Optional[str]:
        """Return the code the judge stopped on, or None while it answers.

        Design: ``tier2_execution.md`` section 8.3.3.

        Returns:
            Optional[str]: The harness code of the failure that stopped the
            channel. Once set it holds for the life of the channel.
        """
        return self._stopped

    @property
    def stopped_detail(self) -> str:
        """Return the failure the judge stopped on, with its status, request id and message.

        Design: ``tier2_execution.md`` section 7.15.6.

        Returns:
            str: As :func:`execution.job_end.failure_detail` states it, or
            empty while the judge answers.
        """
        return self._stopped_detail

    def invoke(self, request: Any) -> dict[str, Any]:
        """Issue one judge request, paced on the judge's own interval.

        **One call, like every other.** A judgement is a single request with no
        loop, for the same reason a candidate dispatch is (A19).

        **The prompt arrives already composed.** Tier 3 owns the isolation
        split, so this renders what it was given and never rebuilds it: an
        adapter composing the instruction itself could put candidate output
        into it, which is the one thing isolation exists to prevent.

        Args:
            request (Any): A ``JudgeRequest``, typed loosely so Tier 2 does not
                import Tier 3's record and invert the dependency.

        Returns:
            dict[str, Any]: The reply as a mapping, which is what
            ``validate_judge_reply`` reads. **Parsed, not validated**: whether
            the scores are in range and whether the shape is evidence of hijack
            both belong to Tier 3.

        Raises:
            ValueError: Led by the mapped harness code, when the judge could
                not be reached or the channel has stopped (design section
                8.3.3), or by ``QC_HARNESS_BUDGET_EXHAUSTED`` when the run's
                ceiling is reached (section 7.7.3). Both raise without
                sending anything.
        """
        if self._stopped is not None:
            raise ValueError(
                f"{self._stopped_detail or self._stopped}; the judge stopped answering "
                f"earlier in this run, so {request.case_id} was not sent"
            )
        composed = self._adapter.compose_judgement(
            request.rendered(), request.reply_schema
        )
        key = JudgementKey(
            case_id=request.case_id,
            # NOT `self.engine`, WHICH IS THE JUDGE. Under the zero-cost
            # configuration the two are routinely equal (A3), which is why the
            # missing dimension stayed invisible for the project's whole life.
            candidate_engine=self._plan.candidate_engine or self.engine,
            judge_engine=self.engine,
            observation_index=request.observation_index,
        )
        request_hash = hash_request(composed)

        if self._plan.mode == "replay":
            # NO FALL BACK TO A LIVE CALL. load_judgement raises rather than
            # returning anything mistakable for a score, and catching it here
            # would create the fail-open path section 7.9.1 says must not
            # exist: a replay run that quietly judges spends quota on every
            # pull request.
            return self._stored_reply(key, composed)

        if self._plan.fill_gaps and self._plan.fixture_root is not None:
            # THE SAME RULE THE CANDIDATE PATH USES. A judgement that loads
            # cleanly is returned, and a stale one is a gap: the rubric or
            # the response moved, so what is stored answers a different
            # question and asking again is exactly right.
            #
            # THIS IS NOT THE FALL-BACK SECTION 7.9.1 FORBIDS. That rule is
            # about `--mode replay`, which still refuses above and is the
            # mode a pull request runs; this branch is only reached when a
            # live judge was asked for explicitly.
            try:
                stored = load_judgement(
                    self._plan.fixture_root, key, request_hash,
                    self._adapter.requested_model,
                )
            except (FixtureMissing, FixtureStale, ValueError):
                pass
            else:
                logger.info(
                    "%s observation %d already judged, not re-judged",
                    key.case_id, key.observation_index,
                )
                return dict(stored.reply)

        # THE RUN'S CEILING, ASKED BEFORE SPENDING, as the candidate path asks
        # it. Not a judge failure: the judge was not asked, so the breaker does
        # not count it (design section 7.7.3).
        if self._budget is not None and self._budget.ceiling_reached():
            logger.warning(
                "%s: the run has spent %.4f against a ceiling of %.4f, so %s "
                "observation %d was not judged",
                BUDGET_STOP, self._budget.spent, self._budget.max_spend,
                request.case_id, request.observation_index,
            )
            raise ValueError(
                f"{BUDGET_STOP}: the run reached its spend ceiling, so "
                f"{request.case_id} was not sent to the judge"
            )

        self._session.wait_for_slot()
        try:
            # THE RAW RESPONSE IS HELD LONG ENOUGH TO READ ITS USAGE.
            # `parse_judgement` returns a dict, so dispatching straight into it
            # discarded every token count the judge had just billed for. The
            # judge is the expensive half of a graded case: its input carries the
            # rubric, the anchors and the candidate's response.
            # A 504 IS SENT ONCE MORE at the judge timeout plus the step,
            # counted on the judge's own count (design section 8.5.8).
            raw = send_once_more_on_504(
                self._adapter, composed, self._gateway_timeouts,
                self._plan.gateway_retry_step_sec, role="judge",
            )
            billed = self._adapter.read_usage(raw)
            self._usage = self._usage + billed
            reply = self._adapter.parse_judgement(raw)
        except ValueError:
            # ALREADY OURS AND ALREADY SHAPED. `parse_judgement` raises this
            # carrying its own code, and the pipeline reads it.
            #
            # A HIJACK FINDING CANNOT ARRIVE HERE and is deliberately not
            # named: it is raised by `validate_judge_reply`, which runs in
            # Tier 3 after this returns. Naming it would make `execution/`
            # import `evaluation/`, which neither tier does in either
            # direction (design section 7.7.3).
            raise
        except Exception as error:
            # THE SAME TAXONOMY THE CANDIDATE PATH USES, reached through the
            # same adapter method. Before this, every provider failure during
            # judging escaped as a raw SDK exception, so a busy provider that
            # the candidate path handles as a retryable skip crashed a judged
            # case outright (design section 8.5.5).
            #
            # Raised as a ValueError led by the mapped code, which the pipeline
            # reads to record `judgement_unavailable`: a harness event on the
            # judge path is a skip with a code, as it is everywhere else
            # (tier3 section 6.5.1).
            code = self._adapter.map_error(error)
            attempts = self._take_attempts()
            self._charge_failed(attempts)
            detail = failure_detail(code, "judge", self.engine, attempts)
            logger.warning("%s; judging %s", detail, request.case_id)
            self._end_on_gateway_timeouts(code, detail)
            self._count_failure(code, detail)
            raise ValueError(
                f"{detail}; the judge could not be reached for {request.case_id}"
            ) from error
        finally:
            self._session.last_request_at = self._session.monotonic()
            # TAKEN WHETHER THE JUDGEMENT RETURNED OR RAISED: a judge that
            # could not be reached is the attempt most worth reading.
            self._take_attempts()
            if not self._keep_connection:
                self._adapter.release()

        self._session.consecutive_failures = 0
        # ONE LINE PER LIVE JUDGEMENT THAT RETURNED, tokens only (design
        # section 7.7.3). A replayed or recorded judgement returned above.
        logger.info(
            "judge usage: engine=%s model=%s case=%s observation=%d input=%d "
            "output=%d thinking=%d cached=%d",
            self.engine, self._adapter.requested_model, request.case_id,
            request.observation_index, billed.input_tokens, billed.output_tokens,
            billed.thinking_tokens, billed.cached_input_tokens,
        )
        if self._budget is not None:
            self._budget.charge_judgement(billed, self._served_model(raw))
        if self._plan.record and self._plan.fixture_root is not None:
            record_judgement(
                self._plan.fixture_root, key, request_hash,
                self._adapter.requested_model, reply, prompt=request.rendered(),
            )
        return reply

    def take_wire_attempts(self) -> tuple[WireAttempt, ...]:
        """Return the HTTP attempts of the judgements since the last take, and forget them.

        A binding carries this as its ``wire_attempts`` callable (design
        section 7.15.1). A replayed or stored judgement sent nothing, so it
        adds none.

        Returns:
            tuple[WireAttempt, ...]: In the order they were sent.
        """
        taken = self._wire_attempts
        self._wire_attempts = ()
        return taken

    def _take_attempts(self) -> tuple[WireAttempt, ...]:
        """Take the adapter's attempts, keep them for the binding, and count the failed ones.

        Returns:
            tuple[WireAttempt, ...]: The attempts taken by this call.
        """
        attempts = self._adapter.take_wire_attempts()
        self._wire_attempts = self._wire_attempts + attempts
        if self._budget is not None:
            self._budget.count_failed_attempts("judge", attempts)
        return attempts

    def _charge_failed(self, attempts: tuple[WireAttempt, ...]) -> None:
        """Charge the usage a failed judgement's error bodies report, to the judge.

        **A failed call is not assumed free**: where the provider reports
        tokens, they are the judge's, and they reach the run's spend as its
        share (design section 7.7.3).

        Args:
            attempts (tuple[WireAttempt, ...]): The failed judgement's attempts.

        Returns:
            None
        """
        for attempt in attempts:
            billed = attempt.reported_usage()
            if billed == TokenUsage():
                continue
            self._usage = self._usage + billed
            if self._budget is not None:
                self._budget.charge_judgement(billed, str(self._adapter.requested_model))

    def _served_model(self, raw: Any) -> str:
        """Return the model a judge reply reports serving, or the one requested.

        Design: ``tier2_execution.md`` section 7.7.3.

        Args:
            raw (Any): The provider's judgement response.

        Returns:
            str: The resolved model, or the requested model where the reply
            names none.
        """
        try:
            return self._adapter.resolve_model_version(raw)
        except ValueError:
            return str(self._adapter.requested_model)


    def _end_on_gateway_timeouts(self, code: str, detail: str) -> None:
        """Stop the channel and end the job at the judge's sixth consecutive attempt answered 504.

        Counted apart from the candidate's (design section 8.5.8).

        Args:
            code (str): The harness code the failure mapped to.
            detail (str): The failure, as :func:`failure_detail` states it.

        Returns:
            None
        """
        if end_job_at_six(self._gateway_timeouts, self._budget, "judge", code, detail):
            self._stopped = code
            self._stopped_detail = detail

    def _count_failure(self, code: str, detail: str) -> None:
        """Stop the channel on a failure that will repeat, or at the threshold, ending the job.

        A code outside the retryable set stops it at once; a retryable code
        stops it at the session's breaker threshold of consecutive failures.
        **A stop ends the run's job** where the plan carries the run's
        session, cases with no rubric included. Design: ``tier2_execution.md``
        sections 8.3.3 and 8.3.4.

        Args:
            code (str): The harness code the failure mapped to.
            detail (str): The failure, as :func:`failure_detail` states it.

        Returns:
            None
        """
        self._session.consecutive_failures += 1
        if (not is_retryable(code)
                or self._session.consecutive_failures >= self._session.breaker_threshold):
            self._stopped = code
            self._stopped_detail = detail
            logger.warning(
                "%s: the judge is stopped, and the job ended, after %d "
                "consecutive failures", code, self._session.consecutive_failures,
            )
            if self._budget is not None:
                self._budget.end_job(
                    "judge", code, self._session.consecutive_failures, detail
                )

    def _stored_reply(self, key: JudgementKey, composed: Any) -> dict[str, Any]:
        """Return a recorded judgement, compared under the judge model that made it.

        Design: ``tier2_execution.md`` section 7.16.1.

        Args:
            key (JudgementKey): What to load.
            composed (Any): The judge request that would be sent now.

        Returns:
            dict[str, Any]: The stored reply.

        Raises:
            FixtureMissing: When none exists, which a replay run records as a
                skip.
            FixtureStale: When the request has moved in anything besides its
                judge model.
        """
        stored = replay_judgement(self._plan.fixture_root, key, composed)
        return dict(stored.reply)

    @property
    def usage(self) -> TokenUsage:
        """Return every token this channel's judge has billed for.

        Returns:
            TokenUsage: The running total across every live judgement this
            channel obtained. **Replayed judgements contribute nothing**,
            because a stored reply was paid for when it was recorded; counting
            it again would make a replay run look like it spent money.
        """
        return self._usage

    def release(self) -> None:
        """Drop the judge's connection.

        Idempotent, and safe before any judgement.

        Returns:
            None
        """
        self._adapter.release()

    def __enter__(self) -> "JudgeChannel":
        """Enter the channel's scope.

        Returns:
            JudgeChannel: This channel.
        """
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_value: Optional[BaseException],
        traceback: Optional[TracebackType],
    ) -> None:
        """Release the connection on the way out, raised or returned.

        Args:
            exc_type (Optional[type]): The exception class, if one is in
                flight.
            exc_value (Optional[BaseException]): The exception.
            traceback (Optional[TracebackType]): Its traceback.

        Returns:
            None
        """
        self.release()


def judge_channel_from_roster(
    roster_path: Path,
    engine: Optional[str] = None,
    *,
    keep_connection: bool = False,
    plan: Optional[JudgementPlan] = None,
) -> JudgeChannel:
    """Build a judge channel from the configured roster.

    **The resolution already existed and had no caller.** ``cmn/config.py``
    could name a judge engine, refuse one that does not declare the capability
    and fall back to the roster model, and nothing in production built a judge
    from it. This is that caller.

    Args:
        roster_path (Path): The engine roster file.
        engine (Optional[str]): Overrides the configured judge, as
            ``--judge-engine`` does. Absent means the configured one.
        keep_connection (bool): Whether to hold the connection between
            judgements. Default false, matching the candidate rule.
        plan (Optional[JudgementPlan]): How judgements are obtained. Absent
            means live with no recording. **Its timeout is replaced** by the
            resolved engine's roster `judge_timeout_ms` (design section
            7.15.9).

    Returns:
        JudgeChannel: Paced and timed out from the roster entry for the
        resolved engine, and carrying its own adapter.

    Raises:
        ValueError: With ``QC_HARNESS_PREFLIGHT_FAILURE`` when the roster
            names nothing, or when the engine is not on it or does not declare
            structured output. **Refused
            here rather than at the first judgement**, which is the difference
            between a run that does not start and a run that spends candidate
            quota and then cannot grade what it bought.
    """
    roster = load_engines(roster_path)
    if not roster:
        # AN ABSENT ROSTER READS AS AN EMPTY ONE, and the resolver below would
        # report the judge engine missing from a roster it never read. That is
        # what a consumer saw when it located the file by directory adjacency
        # and CI had no sibling checkout: a true statement about the wrong
        # thing, three layers from the cause. The verdict tool legitimately
        # configures no engine, so this is refused here rather than in the
        # loader.
        raise ValueError(
            f"QC_HARNESS_PREFLIGHT_FAILURE: the engine roster at {roster_path} "
            f"names nothing, so no engine can judge. The file is absent or "
            f"empty, which is a misconfigured instrument"
        )
    resolved = resolve_judge_engine(
        engine or load_judge_engine(roster_path),
        roster,
        can_judge=lambda name: name in engines_for_role(JUDGE_ROLE),
    )
    entry = roster.get(resolved)
    return JudgeChannel(
        resolved,
        model=load_judge_model(roster_path, roster) if engine is None else None,
        spacing_sec=entry.spacing_sec if entry is not None else 0.0,
        keep_connection=keep_connection,
        plan=dataclasses.replace(
            plan or JudgementPlan(),
            timeout_ms=entry.judge_timeout_ms if entry is not None else DEFAULT_JUDGE_TIMEOUT_MS,
        ),
    )
