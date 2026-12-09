# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Result emission, which publishes each case's observations to its Allure result.

Created: 2026-10-04
Last updated: 2026-12-09

This file contains ``begin_case``, which clears the previous case's record,
with ``current_run_context`` and ``reset_run_context`` for the context it keeps;
``record_observation``, which stores each observation a case takes with the
call and evaluation behind it; ``publish_result``, which writes the case's
parameters to its Allure result once its outcome is known; ``attach_history``
and ``attach_exchanges``, which attach the calls and prompts of a case;
``attach_calibration_exchanges``, which attaches a calibration case's judge
exchanges, one per sample; and
the readers ``recorded_observations``, ``representative``,
``published_fields`` and ``attributed_observations``.

The case repository's graded support calls ``record_observation`` as a case
runs, and both repositories' ``conftest.py`` call ``begin_case`` at setup and
``publish_result`` from the report hook, so every published result says which
engine and model produced it.

Specified by ``docs/design/cmn_verdict_and_cli.md`` sections 5.2 to 5.4.1.

**Written 2026-10-03, closing the gap section 5.1 recorded.** Every part of the
record shipped and nothing published it: ``emit_result`` returned the whole
section 9 mapping, ``observation_parameters`` and ``vendor_report`` built the
published forms, and none had a caller outside the test suite. A real Allure
result carried empty parameters and a severity label, so a collector could not
say which engine produced it and the three-engine comparison was
unattributable from the artifact.

**The hook is where the two halves meet** (section 5.4.1). ``observe`` has the
configuration and what the tiers measured; the pytest item has the case. So the
measured half is recorded here as a run takes it, and the reporting hook
publishes it once the case's verdict is known, which is also the first point
that knows whether to attach the reproduction.

**Nothing here decides anything.** The parameters come from ``cmn.reporting``
and the fields from ``cmn.metadata``, both pure, because a function that called
into Allure could only be tested by running a reporter.

**Published through ``cmn.reporter`` rather than through Allure itself**, so
a machine with no reporting library installed runs the suite and publishes
nothing, instead of failing to import this module (section 16.7).
"""

import json
import logging
from dataclasses import replace
from typing import Any, Final, Optional, Sequence

from cmn.dependencies import inquest_dependency
from cmn.observations import Observation, RunContext
from cmn.reporter import reporter
from cmn.reporting import (
    calibration_exchange_report,
    exchange_report,
    observation_parameters,
    vendor_report,
)
from execution.request_durations import note_exchange_report

logger = logging.getLogger(__name__)

# WHAT THE CURRENT CASE HAS MEASURED, cleared when it starts. A case's
# observations are taken in one call and published in the hook that reports it,
# so the two need a place to meet that neither owns. Design section 5.4.1.
_RECORDED: Final[list[tuple[Observation, Any]]] = []
# EACH OBSERVATION'S EVALUATION, in the same order, for the exchanges (5.5).
_EVALUATED: Final[list[Any]] = []
_RUN: Final[dict[str, Optional[RunContext]]] = {"context": None}


def begin_case(run: Optional[RunContext] = None) -> None:
    """Forget the previous case's observations and adopt the run context.

    Called from ``pytest_runtest_setup``, so a case that records nothing
    publishes nothing rather than republishing its predecessor's measurements.

    Args:
        run (Optional[RunContext]): The run-scoped fields, kept across cases
            when not supplied.

    Returns:
        None
    """
    _RECORDED.clear()
    _EVALUATED.clear()
    if run is not None:
        _RUN["context"] = run


def current_run_context() -> Optional[RunContext]:
    """Return the run context the current case carries.

    Returns:
        Optional[RunContext]: The context adopted at the session's start, or
        None before one was.
    """
    return _RUN["context"]


def reset_run_context() -> None:
    """Forget the adopted run context, for a case that adopted one of its own.

    Returns:
        None
    """
    _RUN["context"] = None


def record_observation(
    observation: Observation, outcome: Any = None, result: Any = None
) -> None:
    """Record one observation, the call that produced it, and how it was evaluated.

    **The call is retained on every observation, passing or failing**, because
    a case's verdict is not known while its observations are being taken: the
    passing observations of a failing case are exactly the ones a provider
    report needs. The condition is on the attachment, not on the record
    (section 5.3).

    Args:
        observation (Observation): What was measured.
        outcome (Any): The dispatch outcome, carrying the request and the
            response. Absent where nothing was dispatched.
        result (Any): The evaluation result, carrying the screen, the checks
            and the judge prompt (section 5.5). Absent where nothing was
            evaluated.

    Returns:
        None
    """
    _RECORDED.append((observation, outcome))
    _EVALUATED.append(result)


def recorded_observations() -> tuple[tuple[Observation, Any], ...]:
    """Return what the current case has recorded, in the order taken.

    Returns:
        tuple: Each observation with the outcome that produced it.
    """
    return tuple(_RECORDED)


def representative(observations: list[Observation]) -> Observation:
    """Return the observation whose fields describe the case.

    **The first failing one, and the first otherwise.** A reader scanning a
    failed case wants the call that failed rather than whichever was dispatched
    first; on a passing case every observation agreed, so the first is as good
    as any. Design section 5.2.1.

    Args:
        observations (list[Observation]): Every observation, in index order.

    Returns:
        Observation: The representative.

    Raises:
        ValueError: With ``QC_HARNESS_PARSER_ERROR`` when the list is empty,
            because a case with no observation has nothing to represent and
            publishing a default would describe a measurement nobody took.
    """
    if not observations:
        raise ValueError(
            "QC_HARNESS_PARSER_ERROR: no observation to represent, so there is "
            "nothing to publish and a default would describe a measurement "
            "nobody took"
        )
    for observation in observations:
        if not observation.passed:
            return observation
    return observations[0]


def published_fields(
    observations: list[Observation], run: Optional[RunContext] = None
) -> dict[str, str]:
    """Return every parameter a case publishes, aggregates included.

    Design: ``cmn_verdict_and_cli.md`` section 5.2.1.

    Args:
        observations (list[Observation]): Every observation, in index order.
        run (Optional[RunContext]): The run-scoped fields.

    Returns:
        dict[str, str]: Parameter name to its rendered value. Carries the
        representative observation's fields, the population the case measured,
        and ``resolved_models`` **only where more than one model served it**,
        which is the unsound-run condition section 4.9.6 gates on and is
        otherwise already published as ``resolved_model``.
    """
    chosen = representative(observations)
    fields = dict(observation_parameters(chosen, run))
    fields["observations_taken"] = str(len(observations))
    fields["observations_passed"] = str(
        sum(1 for observation in observations if observation.passed)
    )

    served = sorted({
        observation.resolved_model for observation in observations
        if observation.resolved_model
    })
    if len(served) > 1:
        fields["resolved_models"] = ";".join(served)
    return fields


def attributed_observations(
    item: Any, observations: list[Observation]
) -> list[Observation]:
    """Return the observations as they should be published, by attribution.

    **A case dispatched despite a broken foundation is attributed to nothing.**
    Its assertions ran and may have failed for its own reason or for the
    foundation's, and nothing can tell which, so the outcome is
    ``unattributed`` and counts in no denominator.

    **Named rather than inline so it can be asserted directly.** The marker was
    set from 2026-10-07 and read by nothing, and the two cases guarding it
    tested the predicate and the registry entry, neither of which reaches the
    artifact: a transformation with no name is a transformation no case calls.

    Design: ``cmn_verdict_and_cli.md`` sections 10.28.2.2 and 10.28.2.3.

    Args:
        item (Any): The test that ran, read for the cascade's marker.
        observations (list[Observation]): What the case recorded.

    Returns:
        list[Observation]: The same observations, or every one restated as
        ``unattributed`` where the cascade dispatched the case despite a
        foundation that did not hold. **All of them or none**, because the
        attribution is a property of the case rather than of one observation.
    """
    despite = inquest_dependency(item)
    if not despite:
        return list(observations)
    logger.info(
        "%s was dispatched despite %s not holding, so its %d observation(s) "
        "are unattributed and counted in no denominator",
        getattr(item, "name", "?"), despite, len(observations),
    )
    return [
        replace(observation, outcome="unattributed")
        for observation in observations
    ]


def publish_result(item: Any, report: Any) -> int:
    """Publish the current case's record to the artifact.

    **Called from the reporting hook on the call phase**, which is the only
    place holding both the measured half and the case, and where the verdict is
    known. Verified 2026-10-03 by emitting from it and reading the produced
    raw result: a parameter, a label and an attachment all reach the open
    result there (section 5.2.1.2).

    **A failing case attaches every call it made**; a passing one and a
    skipped one do not, per section 5.3. Nothing is filed about a pass, and a
    skip holds no response for a provider to read.

    **A case dispatched despite a broken foundation publishes as
    `unattributed`**, whatever its assertions did: it was measured and cannot be
    attributed while its premise is broken (section 10.28.2.3).

    Args:
        item (Any): The test that ran, read for its name.
        report (Any): The phase report pytest produced.

    Returns:
        int: How many observations were published, zero where the phase is not
        the call or the case recorded none. **A precondition records nothing
        and publishes nothing**, which is correct rather than a gap: it
        measures the harness and has no observation of a model.
    """
    if getattr(report, "when", "") != "call":
        return 0
    recorded = recorded_observations()
    if not recorded:
        return 0

    observations = attributed_observations(
        item, [observation for observation, _ in recorded]
    )
    for name, value in published_fields(observations, _RUN["context"]).items():
        reporter.dynamic.parameter(name, value)

    # ALSO A LABEL, which `testing-standards.md` section 4 requires so that
    # root-cause class is filterable rather than only readable.
    chosen = representative(observations)
    if chosen.taxonomy_code is not None:
        reporter.dynamic.label("taxonomy_code", chosen.taxonomy_code)

    # ON A FAILURE, AND A SKIP IS NOT ONE. A skipped report is not passed
    # either, so reading `passed` alone began filing a vendor report for every
    # quarantined case the moment a skip started recording an observation
    # (section 5.3). Nothing is filed about a case nobody measured: there is no
    # response in it for a provider to read.
    if not report.passed and not getattr(report, "skipped", False):
        attach_history(item, recorded)
    # EVERY CASE THAT DISPATCHED, whatever its verdict, so the prompt is in the
    # artefact for a pass as for a failure (section 5.5), and for a case whose
    # every request failed, which holds a request and no response (5.5.1).
    if any(_dispatched(outcome) for _, outcome in recorded):
        attach_exchanges(item, recorded, tuple(_EVALUATED))
    return len(observations)


def _dispatched(outcome: Any) -> bool:
    """Report whether an observation's outcome sent anything.

    Args:
        outcome (Any): The dispatch outcome, or None where nothing was dispatched.

    Returns:
        bool: True where it holds a response, a request or a wire attempt.
    """
    if outcome is None:
        return False
    return (
        getattr(outcome, "response", None) is not None
        or getattr(outcome, "request", None) is not None
        or bool(getattr(outcome, "wire_attempts", ()))
    )


def attach_exchanges(
    item: Any, recorded: tuple[tuple[Observation, Any], ...], results: tuple[Any, ...]
) -> None:
    """Attach every exchange a case made, its prompts and how each answer was read.

    The same report is counted into the run's request durations
    (``tier2_execution.md`` section 7.15.13). Design: section 5.5.

    Args:
        item (Any): The test that ran, whose name identifies the case.
        recorded (tuple): Each observation with the outcome that produced it.
        results (tuple): Each observation's evaluation result, in the same order.

    Returns:
        None
    """
    report = exchange_report(
        getattr(item, "name", "unknown"),
        [outcome for _, outcome in recorded],
        list(results),
        [observation.passed for observation, _ in recorded],
    )
    note_exchange_report(report)
    reporter.attach(
        json.dumps(report, indent=2, default=str),
        name="exchanges",
        attachment_type=reporter.attachment_type.JSON,
    )


def attach_calibration_exchanges(case_id: str, outcomes: Sequence[Any]) -> None:
    """Attach a calibration case's judge exchanges, one per sample, passing or failing.

    The same report is counted into the run's request durations, as
    :func:`attach_exchanges` counts a graded case's. Design:
    ``cmn_verdict_and_cli.md`` section 5.5.2.

    Args:
        case_id (str): The calibration case.
        outcomes (Sequence): Each sample's ``CalibrationOutcome``, in the order
            evaluated, an unjudged one included.

    Returns:
        None
    """
    report = calibration_exchange_report(case_id, outcomes)
    note_exchange_report(report)
    reporter.attach(
        json.dumps(report, indent=2, default=str),
        name="exchanges",
        attachment_type=reporter.attachment_type.JSON,
    )


def attach_history(item: Any, recorded: tuple[tuple[Observation, Any], ...]) -> None:
    """Attach every call a failing case made, for a provider ticket.

    **Every observation, including the ones that passed.** A single
    disagreement earns two more observations, so the failing call is frequently
    not the first, and ``QC_LLM_INCONSISTENT`` is a claim about the set: a
    report carrying one call could not support it.

    Credentials are removed by :func:`cmn.reporting.vendor_report` before
    anything is written, because a credential in a durable record is disclosed
    to everyone who can read it.

    Args:
        item (Any): The test that ran, whose name identifies the case.
        recorded (tuple): Each observation with the outcome that produced it.

    Returns:
        None
    """
    # ALIGNED, NOT FILTERED. `vendor_report` reads the outcome for a call by
    # its position, so dropping an observation that dispatched nothing would
    # attribute the next one's result to the wrong call. An absent outcome
    # contributes its taxonomy code and no call, which the builder handles.
    calls = [outcome for _, outcome in recorded]
    report = vendor_report(
        getattr(item, "name", "unknown"),
        calls,
        [observation.passed for observation, _ in recorded],
    )
    reporter.attach(
        json.dumps(report, indent=2, default=str),
        name="vendor-report",
        attachment_type=reporter.attachment_type.JSON,
    )
    logger.info(
        "attached %d call(s) for %s, which is what a provider ticket is "
        "written from",
        sum(1 for call in calls if call is not None), report["case_id"],
    )
