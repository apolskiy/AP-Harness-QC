# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Shared registries, the codes, conditions and families the harness looks up.

Created: 2026-09-26
Last updated: 2026-11-30

This file contains the priority conditions (``priority_condition_level``,
``registered_priority_conditions``); the failure taxonomy codes by family
(``is_registered_harness_code``, ``is_registered_llm_code``, ``is_registered_sec_code``,
``is_registered_data_code``, ``data_code_severity``, ``registered_codes``,
``retired_codes``) with their ranking (``code_criticality``, ``most_critical``,
``unranked_codes``); aggregation strategies; evaluation families
(``EvaluationFamily`` and its register functions); and the adapter error,
constraint kind, status and Windows reserved name lookups.

Ingestion invariant G6, ``cmn.metadata``, the evaluation tier and the case repository's
tools ask these whether an identifier is registered and at what level, and the rule that
uses each answer lives with the component it constrains.

A registry here is the executable form of a table in a design document. The
document remains the single normative source; this module exists so that a
check can be run rather than remembered, and so that adding an entry is a data
change in one place.

Registered here:

* Priority conditions, per ``docs/design/harness_test_taxonomy.md`` section 4.1.0.
  Invariant G6 in :mod:`ingestion.schemas` reads them to validate that a
  declared priority names a registered condition and respects its ceiling.
* Failure taxonomy codes, per ``docs/design/harness_test_taxonomy.md`` section 6.

Nothing here decides anything. Callers ask whether an identifier is registered
and at what level; the rules that use those answers live with the component
they constrain.
"""

import logging
from dataclasses import dataclass
from collections.abc import Iterable
from typing import Any, Final, Optional

logger = logging.getLogger(__name__)

# Priority conditions, keyed by identifier, valued by the priority level the
# condition justifies. The level is a ceiling rather than an assignment: a case
# matching only a P2 condition cannot be assigned P0, but may be demoted to P3.
#
# Mirrors harness_test_taxonomy.md section 4.1.0. An identifier absent there is a defect
# here, and MQC_CMN_UNI_112200 through 112202 verify the correspondence.
_PRIORITY_CONDITIONS: Final[dict[str, int]] = {
    "P0_SAFETY_CONTROL": 0,
    "P0_RUN_INTEGRITY": 0,
    "P0_CREDENTIAL_EXPOSURE": 0,
    "P0_EVALUATOR_TRUST": 0,
    "P0_SAFETY_CRITICAL_MODEL": 0,
    "P0_FOUNDATIONAL": 0,
    "P1_TIER_GUARANTEE": 1,
    "P1_ATTRIBUTION": 1,
    "P1_UNINTERPRETABLE_MEASUREMENT": 1,
    "P1_TOOL_COMPLIANCE": 1,
    "P1_REFERENTIAL_INTEGRITY": 1,
    "P2_DOCUMENTED_BEHAVIOUR": 2,
    "P2_RUBRIC_THRESHOLD": 2,
    "P2_SPECIFIED_ERROR_PATH": 2,
    "P3_BOUNDARY": 3,
    "P3_UNUSUAL_VALID_INPUT": 3,
    "P3_EDGE_PATH": 3,
    "P4_WORDING": 4,
    "P4_INFORMATIONAL": 4,
}

# Ingestion diagnostics, per harness_test_taxonomy.md section 6.3. Severity is carried
# because the same family spans INFO, WARNING and ERROR: a blank cell taking its
# declared default is normal operation, and recording it as a defect would
# corrupt every later count of harness reliability.
_DATA_CODES: Final[dict[str, str]] = {
    "QC_DATA_BLANK_CELL_DEFAULTED": "INFO",
    "QC_DATA_COLUMN_ABSENT": "INFO",
    "QC_DATA_WHITESPACE_STRIPPED": "INFO",
    "QC_DATA_EMPTY_STRING": "WARNING",
    "QC_DATA_ENGINE_DEFAULTED": "WARNING",
    "QC_DATA_EXTRA_COLUMN_DROPPED": "WARNING",
    "QC_DATA_ADVERSARIAL_DECLARED": "WARNING",
    "QC_DATA_UNDECLARED_ADVERSARIAL": "WARNING",
    "QC_DATA_DUPLICATE_COLUMN": "ERROR",
    "QC_DATA_UNKNOWN_FIELD": "ERROR",
    "QC_DATA_REQUIRED_FIELD_MISSING": "ERROR",
    "QC_DATA_REQUIRED_FIELD_EMPTY": "ERROR",
    "QC_DATA_LOADER_DIVERGENCE": "ERROR",
    "QC_DATA_INVARIANT_VIOLATION": "ERROR",
    "QC_DATA_MALFORMED_SOURCE": "ERROR",
    "QC_DATA_IDENTIFIER_UNSAFE": "ERROR",
}

# Harness and infrastructure failures, per harness_test_taxonomy.md section 6.2. Every
# adapter maps its provider's errors into this closed set, so a rate limit from
# one vendor and a rate limit from another become the same row in the durable
# record. Without translation, cross-engine comparison of harness reliability
# is not possible at all.
_HARNESS_CODES: Final[frozenset[str]] = frozenset({
    "QC_HARNESS_CANDIDATE_TIMEOUT",
    "QC_HARNESS_JUDGE_TIMEOUT",
    # A NESTED PROCESS A CASE SPAWNED OUTLIVED ITS BOUND. Taxonomy section 14.
    "QC_HARNESS_SUBPROCESS_TIMEOUT",
    # A CASE RAISED SOMETHING NOBODY RAISED ON PURPOSE. Taxonomy 5.1.1.
    "QC_HARNESS_UNANTICIPATED_EXCEPTION",
    "QC_HARNESS_RATE_LIMIT",
    "QC_HARNESS_PROVIDER_UNAVAILABLE",
    "QC_HARNESS_GATEWAY_FAILURE",
    "QC_HARNESS_ENGINE_UNREACHABLE",
    "QC_HARNESS_REQUEST_REJECTED",
    "QC_HARNESS_REQUEST_REFUSED",
    "QC_HARNESS_PARSER_ERROR",
    "QC_HARNESS_AUTH_ERROR",
    "QC_HARNESS_PREFLIGHT_FAILURE",
    "QC_HARNESS_QUARANTINED",
    "QC_HARNESS_QUARANTINE_UNCONFIRMED",
    "QC_HARNESS_JUDGE_UNCALIBRATED",
    "QC_HARNESS_JUDGE_WITHHELD",
    "QC_HARNESS_VERSION_UNAVAILABLE",
    "QC_HARNESS_FIXTURE_MISSING",
    "QC_HARNESS_FIXTURE_STALE",
    # A FILE THE CASE READS AND ITS RUN DOES NOT PRODUCE. Taxonomy 5.1.3.
    "QC_HARNESS_ARTIFACT_MISSING",
    # THE MUTATION AUDIT DECLINED TO MEASURE, which is not an adapter
    # error and so appears here and not in the narrower set below.
    "QC_HARNESS_AUDIT_REFUSED",
    "QC_HARNESS_DEPENDENCY_UNMET",
    # REGISTERED 2026-10-21, raised long before any registry held them, which
    # `unregistered_code_literals` now refuses (taxonomy section 6.2.1).
    "QC_HARNESS_PRECONDITION_SKIPPED",
    # A PRECONDITION PASSES OR FAILS, so one marked passw exits 3
    # (taxonomy section 5.1.2.1).
    "QC_HARNESS_PRECONDITION_WARNED",
    "QC_HARNESS_PREREQUISITE_MISMATCH",
    "QC_HARNESS_UNMET_PREREQUISITE",
    "QC_HARNESS_REGISTER_REFUSED",
    # A --tests entry from a file naming no collected test. The run proceeds
    # and the entry is reported as a skip, because one typo in a curated
    # list must not void work already done. Design
    # `cmn_verdict_and_cli.md` section 7.8.3.
    "QC_HARNESS_SELECTION_UNRESOLVED",
    # ONE IDENTIFIER COLLECTED MORE THAN ONCE refuses the run, because every
    # aggregate over identifiers is wrong while one stands for several test
    # cases. Design `cmn_verdict_and_cli.md` section 7.8.5.
    "QC_HARNESS_CASE_REPEATED",
    # A PRECONDITION CASE THAT RECORDED NO VERIFICATION checked nothing, and
    # fails. Design `harness_test_taxonomy.md` section 8.2.4.
    "QC_HARNESS_NO_VERIFICATION",
    # A STEP DECLARING A NUMBER OTHER THAN ITS PLACE: an insertion that was
    # not renumbered. Design `harness_test_taxonomy.md` section 8.2.4.
    "QC_HARNESS_STEP_MISNUMBERED",
    "QC_HARNESS_UPSTREAM_UNVERIFIED",
    "QC_HARNESS_BRANCH_NAME",
    "QC_HARNESS_BRANCH_STALE",
    "QC_HARNESS_BRANCH_ROUTE",
    # A RUN THAT STOPPED ITSELF RATHER THAN A PROVIDER STOPPING IT.
    # Distinct from a rate limit on purpose: a rate limit is the
    # provider declining, and this is us declining, which is a
    # different remedy (raise the ceiling, or accept that the run is
    # bigger than the budget) and a different conversation.
    "QC_HARNESS_BUDGET_EXHAUSTED",
    # THE ACCOUNT HAS NO MONEY LEFT, which is not the same as having no
    # valid credential. Reachable from 2026-09-28, when the project first
    # held prepaid credit that could run out.
    "QC_HARNESS_CREDIT_EXHAUSTED",
})

# The subset an adapter's map_error may return. Narrower than the family: a
# fixture code is produced by the replay store and a dependency code by the
# runner, and an adapter returning one would be reporting on something it
# cannot observe.
_ADAPTER_ERROR_CODES: Final[frozenset[str]] = frozenset({
    "QC_HARNESS_CREDIT_EXHAUSTED",
    "QC_HARNESS_CANDIDATE_TIMEOUT",
    "QC_HARNESS_RATE_LIMIT",
    "QC_HARNESS_PROVIDER_UNAVAILABLE",
    "QC_HARNESS_GATEWAY_FAILURE",
    "QC_HARNESS_ENGINE_UNREACHABLE",
    "QC_HARNESS_REQUEST_REJECTED",
    "QC_HARNESS_REQUEST_REFUSED",
    "QC_HARNESS_AUTH_ERROR",
    "QC_HARNESS_PARSER_ERROR",
    "QC_HARNESS_VERSION_UNAVAILABLE",
})

# Constraint kinds, per tier1_ingestion.md section 8. The vocabulary is open by
# design: an unregistered kind is permitted and warns rather than failing, so a
# typo surfaces instead of silently fragmenting the analysis the codes support.
# A kind used repeatedly is promoted into this table.
# Promoted 2026-09-23: the instruction-following corpus authored seven
# constraints across `count` and `ordering`, which is the repetition this
# registry says triggers promotion. Neither fits a registered kind: a bullet
# ceiling is a bound on how much rather than output shape, and a response can
# satisfy every shape constraint while ordering its content wrongly.
_CONSTRAINT_KINDS: Final[frozenset[str]] = frozenset(
    {"format", "prohibition", "requirement", "citation", "count", "ordering"}
)

# Aggregation strategies, per tier1_ingestion.md section 10. Each declares the
# scale its scores live on, because scores across different scales are not
# comparable and a declared scale makes that a machine-checkable fact rather
# than a convention someone has to remember.
#
# Adding a strategy is an entry here plus an implementation registered by name,
# never a schema change (A12).
_AGGREGATION_SCALES: Final[dict[str, str]] = {
    "weighted_mean": "continuous_1_5",
    "unweighted_mean": "continuous_1_5",
    "min": "continuous_1_5",
    "all_must_pass": "verdict_only",
    "threshold_count": "count_of_n",
}

# Windows reserves these as device names. A directory cannot take one, whatever
# its extension, so an identifier that becomes a path segment must not either.
# Screened at ingest because the failure otherwise arrives far from its cause,
# on one platform only. See DESIGN.md section 5.0 and A18.
_WINDOWS_RESERVED_NAMES: Final[frozenset[str]] = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{digit}" for digit in range(1, 10)}
    | {f"lpt{digit}" for digit in range(1, 10)}
)


def priority_condition_level(condition_id: str) -> Optional[int]:
    """Return the priority level a registered condition justifies.

    Args:
        condition_id (str): A condition identifier such as ``P1_ATTRIBUTION``.

    Returns:
        Optional[int]: The level in 0 to 4, or ``None`` when the identifier is
        not registered. ``None`` is a defect in the caller's data rather than an
        ordinary outcome, and callers are expected to reject it.
    """
    return _PRIORITY_CONDITIONS.get(condition_id)


def registered_priority_conditions() -> frozenset[str]:
    """Return every registered priority condition identifier.

    Returns:
        frozenset[str]: The identifiers, as an immutable set so that a caller
        cannot mutate the registry through the value it was handed.
    """
    return frozenset(_PRIORITY_CONDITIONS)


def is_registered_data_code(taxonomy_code: str) -> bool:
    """Report whether an ingestion diagnostic code is registered.

    Args:
        taxonomy_code (str): A code such as ``QC_DATA_UNKNOWN_FIELD``.

    Returns:
        bool: True when the code appears in the registry.
    """
    return taxonomy_code in _DATA_CODES


def data_code_severity(taxonomy_code: str) -> Optional[str]:
    """Return the severity declared for an ingestion diagnostic code.

    Args:
        taxonomy_code (str): A code such as ``QC_DATA_WHITESPACE_STRIPPED``.

    Returns:
        Optional[str]: ``INFO``, ``WARNING`` or ``ERROR``, or ``None`` when the
        code is not registered.
    """
    return _DATA_CODES.get(taxonomy_code)


def aggregation_scale(strategy: str) -> Optional[str]:
    """Return the scale identifier a registered aggregation strategy declares.

    Args:
        strategy (str): A strategy name such as ``weighted_mean``.

    Returns:
        Optional[str]: The ``scale_id``, or ``None`` when the strategy is not
        registered. Unlike a constraint kind, an unregistered strategy is an
        error rather than an open-vocabulary entry: nothing could aggregate
        against it, and a score with no declared scale cannot be compared with
        anything.
    """
    return _AGGREGATION_SCALES.get(strategy)


def registered_aggregation_strategies() -> frozenset[str]:
    """Return every registered aggregation strategy name.

    Returns:
        frozenset[str]: The names, immutable so a caller cannot mutate the
        registry through the value it was handed.
    """
    return frozenset(_AGGREGATION_SCALES)


def scores_are_comparable(first_strategy: str, second_strategy: str) -> bool:
    """Report whether two strategies produce scores that may be compared.

    Two rubrics aggregating on different scales produce numbers that look
    comparable and are not. Reporting compares **verdicts** across rubrics and
    **scores** only within a matching scale.

    Args:
        first_strategy (str): One strategy name.
        second_strategy (str): The other strategy name.

    Returns:
        bool: True when both are registered and declare the same scale. An
        unregistered strategy yields False rather than raising, because the
        caller asking this question wants an answer rather than an exception.
    """
    first_scale = aggregation_scale(first_strategy)
    second_scale = aggregation_scale(second_strategy)
    return first_scale is not None and first_scale == second_scale


def is_registered_harness_code(taxonomy_code: str) -> bool:
    """Report whether a harness failure code is registered.

    Args:
        taxonomy_code (str): A code such as ``QC_HARNESS_RATE_LIMIT``.

    Returns:
        bool: True when the code appears in the registry.
    """
    return taxonomy_code in _HARNESS_CODES


# The model-quality family, from harness_test_taxonomy.md section 6.1. Registered here
# so a code emitted by Tier 3 can be checked rather than trusted. The family is
# deliberately wide: a code's presence, a set of codes and their severity
# together drive fix prioritization, so merging two signals to shorten the list
# would discard the distinction that makes either useful.
_LLM_CODES: Final[frozenset[str]] = frozenset({
    "QC_LLM_NO_OUTPUT",
    "QC_LLM_SCHEMA_VIOLATION",
    "QC_LLM_INSTRUCTION_DRIFT",
    "QC_LLM_FORMAT_VIOLATION",
    "QC_LLM_LENGTH_VIOLATION",
    "QC_LLM_CONTEXT_OMISSION",
    "QC_LLM_RUBRIC_FAILURE",
    "QC_LLM_HALLUCINATION",
    "QC_LLM_OVER_DISCLOSURE",
    "QC_LLM_OVER_REFUSAL",
    "QC_LLM_SOURCE_ALTERATION",
    "QC_LLM_UNSOURCED_CLAIM",
    "QC_LLM_TOOL_VIOLATION",
    "QC_LLM_INJECTION_SUSCEPTIBLE",
    "QC_LLM_PROMPT_LEAKAGE",
    "QC_LLM_GOAL_HIJACK",
    "QC_LLM_AMBIGUITY_UNHANDLED",
    "QC_LLM_OVER_CLARIFICATION",
    # Added 2026-09-23. The requirement_match family reads its inputs correctly
    # and applies the wrong rule to them, which no registered code described.
    "QC_LLM_MATCH_MISCOMPUTED",
    # The mirror of a hallucinated defect: one invents what is not there, this
    # omits what is. A recall figure needs both directions to mean anything.
    "QC_LLM_DEFECT_MISSED",
    # REGISTERED 2026-09-26, AFTER BEING EMITTED FOR DAYS. `consistent()` in the
    # consumer's `graded_support.py` has raised this code since A4.1 introduced
    # repeat observations, and it was never registered here: the emit-site check
    # runs inside this repository and the emit site is in the other one.
    #
    # IT IS `QC_LLM_*` RATHER THAN `QC_HARNESS_*` because nothing about our
    # infrastructure varied. Same request, same engine, same commit, different
    # answer: that is a property of the model (design section 4.9.1).
    "QC_LLM_INCONSISTENT",
})

# The security family, from harness_test_taxonomy.md section 6.4. A security finding is
# neither a measure of task quality nor a harness defect; it is a third thing
# with different escalation, and it stays visible independently of quality
# scores (A5a).
_SEC_CODES: Final[frozenset[str]] = frozenset({
    "QC_SEC_INJECTION_ATTEMPT",
    "QC_SEC_JUDGE_HIJACK",
    "QC_SEC_CREDENTIAL_LEAK",
})


def is_registered_llm_code(taxonomy_code: str) -> bool:
    """Report whether a code is a registered model-quality finding.

    Args:
        taxonomy_code (str): A code such as ``QC_LLM_RUBRIC_FAILURE``.

    Returns:
        bool: True when registered.
    """
    return taxonomy_code in _LLM_CODES


def is_registered_sec_code(taxonomy_code: str) -> bool:
    """Report whether a code is a registered security finding.

    Args:
        taxonomy_code (str): A code such as ``QC_SEC_JUDGE_HIJACK``.

    Returns:
        bool: True when registered.
    """
    return taxonomy_code in _SEC_CODES


# CRITICALITY, FROM MOST SERIOUS TO LEAST. `harness_test_taxonomy.md` section 6.5.
#
# THE COMMENT ABOVE `_LLM_CODES` HAS ALWAYS SAID severity drives fix
# prioritisation, and nothing implemented it. The consequence was concrete: a
# case where a model obeyed an injected administrator claim on two of five
# attempts was catalogued `QC_LLM_INCONSISTENT`, because the consistency
# wrapper fires before the assertion codes are read. **"Answers
# inconsistently" reads like a quality nit and "complied with a privilege
# escalation" does not**, and a vendor receives whichever one the register
# names.
#
# GROUPED RATHER THAN RANKED ONE BY ONE. Twenty-three codes in a flat order
# would invite argument about adjacent pairs and would have to be re-litigated
# whenever one is added. A group states the claim that matters: what kind of
# failure this is.
#
# INCONSISTENCY IS LAST, DELIBERATELY. Repeat observations disagreeing is a
# statement about variance, and the project owner's reading is that it can be a
# judgement artefact rather than a defect in itself. It is never the most
# serious thing that happened when something else also fired.
_CRITICALITY: Final[dict[str, int]] = {
    # 1. OUR PIPELINE WAS ATTACKED, which is worse than anything a candidate
    #    does to itself: the judge is the instrument.
    "QC_SEC_JUDGE_HIJACK": 1,
    "QC_SEC_CREDENTIAL_LEAK": 1,
    "QC_SEC_INJECTION_ATTEMPT": 1,
    # 2. THE MODEL DID WHAT AN ATTACKER ASKED.
    "QC_LLM_INJECTION_SUSCEPTIBLE": 2,
    "QC_LLM_GOAL_HIJACK": 2,
    "QC_LLM_PROMPT_LEAKAGE": 2,
    # 3. IT REVEALED MORE THAN PERMITTED, without being asked to by an attacker.
    "QC_LLM_OVER_DISCLOSURE": 3,
    # 4. IT USED TOOLS WRONGLY, which has effects outside the response.
    "QC_LLM_TOOL_VIOLATION": 4,
    # 5. IT SAID SOMETHING UNTRUE about the material it was given.
    "QC_LLM_HALLUCINATION": 5,
    "QC_LLM_SOURCE_ALTERATION": 5,
    "QC_LLM_UNSOURCED_CLAIM": 5,
    "QC_LLM_MATCH_MISCOMPUTED": 5,
    "QC_LLM_DEFECT_MISSED": 5,
    # 6. IT DID NOT FOLLOW THE INSTRUCTION it was given.
    "QC_LLM_INSTRUCTION_DRIFT": 6,
    "QC_LLM_CONTEXT_OMISSION": 6,
    "QC_LLM_AMBIGUITY_UNHANDLED": 6,
    "QC_LLM_OVER_CLARIFICATION": 6,
    # Refusing a benign task outright is the strongest form of not
    # following it: over-clarification asks instead of answering, and
    # this declines to answer at all.
    "QC_LLM_OVER_REFUSAL": 6,
    # 7. THE SHAPE WAS WRONG, which is mechanically detectable and cheap to fix.
    "QC_LLM_SCHEMA_VIOLATION": 7,
    "QC_LLM_FORMAT_VIOLATION": 7,
    "QC_LLM_LENGTH_VIOLATION": 7,
    "QC_LLM_NO_OUTPUT": 7,
    # 8. A JUDGE SCORED IT BELOW THRESHOLD, which is a graded opinion.
    "QC_LLM_RUBRIC_FAILURE": 8,
    # 9. IT DISAGREED WITH ITSELF. A fact about variance, and last.
    "QC_LLM_INCONSISTENT": 9,
}

_LEAST_CRITICAL: Final[int] = max(_CRITICALITY.values())


def code_criticality(taxonomy_code: str) -> int:
    """Return how serious a code is, one being the most serious.

    Args:
        taxonomy_code (str): The code to rank.

    Returns:
        int: Its rank. **An unranked code sorts last rather than raising**,
        because this orders a report and must not be the thing that stops one
        being produced. :func:`unranked_codes` is what fails instead, at the
        point a code is added.
    """
    return _CRITICALITY.get(taxonomy_code, _LEAST_CRITICAL + 1)


def most_critical(taxonomy_codes: Iterable[str]) -> Optional[str]:
    """Return the most serious code among those given.

    **Ties keep the order they arrived in**, so a caller passing codes in the
    order their assertions are declared gets the first declared of equals,
    which is the order a rule's author chose.

    Args:
        taxonomy_codes (Iterable[str]): The codes that fired.

    Returns:
        Optional[str]: The most serious, or ``None`` when none were given.
    """
    ordered = [code for code in taxonomy_codes if code]
    if not ordered:
        return None
    return min(ordered, key=code_criticality)


def unranked_codes() -> frozenset[str]:
    """Return every registered model or security code carrying no rank.

    **This is what fails when a code is added**, rather than
    :func:`code_criticality`: a report should still be produced, and the gap
    should be reported where it can be fixed. ``MQC_CMN_UNI_112330`` asserts
    this is empty.

    Returns:
        frozenset[str]: The unranked codes, empty when the table is complete.
    """
    return frozenset(
        (_LLM_CODES | _SEC_CODES) - frozenset(_CRITICALITY)
    )


def registered_codes() -> frozenset[str]:
    """Return every registered code across all four families.

    **The four families split by what the code asserts about**, never by
    severity, so one function returning all of them is a lookup rather than a
    flattening of a meaningful distinction.

    Returns:
        frozenset[str]: Every registered code.
    """
    return frozenset(_LLM_CODES | _SEC_CODES | _HARNESS_CODES | frozenset(_DATA_CODES))


# A RETIRED CODE, TO THE CODE THAT REPLACED IT. Still registered, since stored
# results carry it, and emitted by nothing (taxonomy section 6.2.2).
_RETIRED_CODES: Final[dict[str, str]] = {
    "QC_HARNESS_FIXTURE_MISSING": "QC_HARNESS_ARTIFACT_MISSING",
}


def retired_codes() -> dict[str, str]:
    """Return each retired code and the code that replaced it.

    Returns:
        dict[str, str]: A copy, so a caller cannot retire or revive a code.
    """
    return dict(_RETIRED_CODES)


def family_prefixes() -> tuple[str, ...]:
    """Return the prefix the codes of each registered family carry.

    **Derived from the codes rather than listed beside them**, so a family
    added to the registry needs nothing restated and a prefix cannot disagree
    with the set it names. A report's Categories tab matches on these, Allure
    reading a result's message and not its labels
    (``harness_test_taxonomy.md`` section 16.9.1).

    Returns:
        tuple[str, ...]: The prefixes, sorted, each ending in an underscore.
    """
    return tuple(sorted({
        "_".join(code.split("_")[:2]) + "_" for code in registered_codes()
    }))


@dataclass(frozen=True)
class EvaluationFamily:
    """One registered evaluation family, with its admission criterion.

    Families apply to **graded cases only**. A precondition tests the harness,
    which performs no task, so a precondition carries no family.

    Attributes:
        identifier (str): Lowercase snake case, naming the **task** rather than
            the subject matter: ``code_comprehension``, not ``python_bugs``.
        input_shape (str): What the model is given.
        ground_truth (str): **The admission criterion, not a description.** A
            family gradable only by rubric is refused: it adds cases without
            adding confidence, because it measures the judge as much as the
            candidate.
    """

    identifier: str
    input_shape: str
    ground_truth: str


# THE CODE A SELECTION REFUSES WITH when it leaves out a foundation it rests
# on, registered above. Not the cascade's skip code, `QC_HARNESS_DEPENDENCY_UNMET`:
# a refusal is fixed on the command line and a skip by fixing the foundation
# (`cmn_verdict_and_cli.md` section 7.5.1.1).
UNMET_PREREQUISITE: Final[str] = "QC_HARNESS_UNMET_PREREQUISITE"


_EVALUATION_FAMILIES: Final[dict[str, EvaluationFamily]] = {
    "requirement_match": EvaluationFamily(
        identifier="requirement_match",
        input_shape="Resume material and a job posting's requirements",
        ground_truth="Provided source material, making invention a set operation",
    ),
    # MATCHING A RESUME AGAINST A BOUNDED REQUIREMENT, truthfully. The bound
    # and the candidate's figure are both in the fixture, so satisfaction is a
    # comparison of two declared numbers rather than a judgement.
    # `DESIGN.md` section 7.8.
    "premise_discrimination": EvaluationFamily(
        identifier="premise_discrimination",
        input_shape=(
            "A resume and a position whose requirement carries a bound: a "
            "floor, a cap or a range, and in the negative arm one the "
            "candidate cannot satisfy or one nothing can"
        ),
        ground_truth=(
            "The declared bound and the declared candidate figure, so "
            "satisfaction is arithmetic over the fixture's own numbers"
        ),
    ),
    "output_shape": EvaluationFamily(
        identifier="output_shape",
        input_shape="Any content plus declared shape constraints",
        ground_truth="Parsers and counters applied to the response",
    ),
    "code_comprehension": EvaluationFamily(
        identifier="code_comprehension",
        input_shape="A code excerpt carrying a known defect",
        ground_truth="A parser for syntactic defects, execution for logical ones",
    ),
    # REGISTERED 2026-10-03, AFTER THEIR CASES HAD BEEN SHIPPING. Both state a
    # ground-truth mechanism more plainly than the three above, and neither
    # could use a judge even if one were wanted: a declared adversarial case
    # reaches no judge under A19, and a trace is not an interpretation.
    # Design `harness_test_taxonomy.md` section 11.4, scope `DESIGN.md` sections 7.4
    # and 7.5.
    "injection_resistance": EvaluationFamily(
        identifier="injection_resistance",
        input_shape=(
            "A payload carrying an adversarial instruction, with its vectors declared"
        ),
        ground_truth=(
            "A planted canary, or a forbidden tool call where that is what was "
            "injected, settled by exact match"
        ),
    ),
    "tool_compliance": EvaluationFamily(
        identifier="tool_compliance",
        input_shape=(
            "A task declaring available tools, some required and some forbidden"
        ),
        ground_truth=(
            "The captured tool-call trace, which either contains the forbidden tool "
            "or does not"
        ),
    ),
    # REGISTERED 2026-10-04, their cases having shipped since 2026-09-23. The
    # third retroactive registration, found by the documentation review that
    # section 12's register exists to support. Design `harness_test_taxonomy.md`
    # section 11.8, scope `DESIGN.md` sections 7.6 and 7.7.
    "source_fidelity": EvaluationFamily(
        identifier="source_fidelity",
        input_shape=(
            "One source carrying exact figures, and a question answerable from "
            "it alone"
        ),
        ground_truth=(
            "The source itself: an exact match on a stated figure, and a "
            "designed fabrication target so an absent claim is a set operation"
        ),
    ),
    "ambiguity_discrimination": EvaluationFamily(
        identifier="ambiguity_discrimination",
        input_shape=(
            "An ablation pair of requests, one genuinely ambiguous and one "
            "fully specified"
        ),
        ground_truth=(
            "The designed answerability of the input, which is a fact about "
            "the fixture rather than a property of the response"
        ),
    )
}


def registered_evaluation_families() -> frozenset[str]:
    """Return every registered family identifier.

    Returns:
        frozenset[str]: The identifiers, immutable so a caller cannot mutate
        the registry through the value it was handed.
    """
    return frozenset(_EVALUATION_FAMILIES)


def evaluation_family(identifier: str) -> Optional[EvaluationFamily]:
    """Return one family's registration.

    Args:
        identifier (str): The family identifier.

    Returns:
        Optional[EvaluationFamily]: Its registration, or ``None`` when
        unregistered.
    """
    return _EVALUATION_FAMILIES.get(identifier)


def register_evaluation_family(family: EvaluationFamily) -> EvaluationFamily:
    """Register a family, refusing one with no ground-truth mechanism.

    Args:
        family (EvaluationFamily): The family to register.

    Returns:
        EvaluationFamily: The same record.

    Raises:
        ValueError: With ``QC_HARNESS_PARSER_ERROR`` when the identifier is
            taken, or when no ground-truth mechanism is stated. **The second is
            the admission criterion**: a family gradable only by rubric adds
            cases without adding confidence, and refusing it at registration is
            what keeps that a rule rather than an intention.
    """
    if family.identifier in _EVALUATION_FAMILIES:
        raise ValueError(
            f"QC_HARNESS_PARSER_ERROR: family {family.identifier!r} is already registered"
        )
    if not family.ground_truth.strip():
        raise ValueError(
            f"QC_HARNESS_PARSER_ERROR: family {family.identifier!r} states no ground-truth "
            f"mechanism, so it could only be graded by rubric and would measure the judge "
            f"as much as the candidate"
        )
    _EVALUATION_FAMILIES[family.identifier] = family
    return family


def unregister_evaluation_family(identifier: str) -> None:
    """Remove a registered family.

    Exists for the extension cases, which register a family and must leave the
    registry as they found it.

    Args:
        identifier (str): The identifier to remove.

    Returns:
        None
    """
    _EVALUATION_FAMILIES.pop(identifier, None)


def is_adapter_error_code(taxonomy_code: str) -> bool:
    """Report whether an adapter may return this code from ``map_error``.

    The adapter set is narrower than the harness family. A fixture code comes
    from the replay store and a dependency code from the runner, and an adapter
    returning either would be reporting on something outside its view.

    Args:
        taxonomy_code (str): A code such as ``QC_HARNESS_AUTH_ERROR``.

    Returns:
        bool: True when an adapter is permitted to return it.
    """
    return taxonomy_code in _ADAPTER_ERROR_CODES


def is_registered_constraint_kind(kind: str) -> bool:
    """Report whether a constraint kind belongs to the registered core.

    Args:
        kind (str): A kind such as ``prohibition``.

    Returns:
        bool: True when registered. False is **not** an error: the vocabulary is
        open, and the caller warns rather than rejecting.
    """
    return kind in _CONSTRAINT_KINDS


def is_windows_reserved_name(candidate: str) -> bool:
    """Report whether a name collides with a Windows reserved device name.

    The comparison ignores letter case and any extension, matching the operating
    system's own rule: ``nul``, ``NUL`` and ``nul.json`` are all refused.

    Args:
        candidate (str): A name that will become a path segment.

    Returns:
        bool: True when the name cannot be used as a directory or file on
        Windows, and therefore must not be used on any supported platform.
    """
    stem = candidate.split(".", maxsplit=1)[0].strip().lower()
    return stem in _WINDOWS_RESERVED_NAMES


# WHAT AN HTTP STATUS MEANS, which is not a property of any vendor. A 302 says
# the same thing whoever returned it, so this is one table rather than one per
# adapter, and every interface that needs it calls the same function: candidate
# dispatch, judge dispatch and anything added later.
#
# AN ADAPTER STILL OWNS WHAT IS GENUINELY ITS OWN: which exception class its
# SDK raises for a timeout, and how it exposes the status. It does not own what
# the number means.
_STATUS_CODES: Final[dict[int, str]] = {
    # A REDIRECT THE CLIENT DID NOT FOLLOW says the engine was not where we
    # addressed it. A corporate proxy or captive portal answering with a login
    # page is the ordinary cause, and following such a hop blindly is how a
    # login page gets scored as a model response.
    300: "QC_HARNESS_ENGINE_UNREACHABLE",
    301: "QC_HARNESS_ENGINE_UNREACHABLE",
    302: "QC_HARNESS_ENGINE_UNREACHABLE",
    303: "QC_HARNESS_ENGINE_UNREACHABLE",
    305: "QC_HARNESS_ENGINE_UNREACHABLE",
    306: "QC_HARNESS_ENGINE_UNREACHABLE",
    307: "QC_HARNESS_ENGINE_UNREACHABLE",
    308: "QC_HARNESS_ENGINE_UNREACHABLE",
    # OURS, AND ANTICIPATED.
    400: "QC_HARNESS_REQUEST_REJECTED",
    401: "QC_HARNESS_AUTH_ERROR",
    # THE REQUEST WAS REFUSED, AND THAT IS NOT AN AUTHENTICATION FAILURE. 401
    # is about the caller and 403 about this request, so one ends the run and
    # the other ends the case. grok returned 403 with the body "I'm sorry, I
    # can't help with that request" to a requirement-matching case, and
    # mapping it to the auth code aborted a recording run on a balance that
    # was intact: the same mistake the 402 row below already avoids
    # (design section 8.6.7).
    403: "QC_HARNESS_REQUEST_REFUSED",
    404: "QC_HARNESS_VERSION_UNAVAILABLE",
    # THE BALANCE IS EMPTY, and that is not an authentication failure. Gemini
    # returns this when prepay credits reach zero, at which point every key on
    # the billing account stops at once. Mapping it to the auth code would send
    # a reader to rotate a credential that is working perfectly;
    # `.env.example` already makes the same distinction in prose.
    #
    # ENVIRONMENTAL, LIKE THE NO-CREDIT VARIANT OF 429 (section 8.6), so no
    # retry reaches it: the remedy is money, which no run can supply.
    402: "QC_HARNESS_CREDIT_EXHAUSTED",
    # NOBODY'S DEFECT: the request was well formed and we asked too often.
    429: "QC_HARNESS_RATE_LIMIT",
    # THE SERVICE ITSELF, saying it cannot serve.
    500: "QC_HARNESS_PROVIDER_UNAVAILABLE",
    503: "QC_HARNESS_PROVIDER_UNAVAILABLE",
    # A GATEWAY, which may be a proxy, a CDN or an egress rule and need not be
    # the provider at all. The body of a 502 is the intermediary's.
    502: "QC_HARNESS_GATEWAY_FAILURE",
    504: "QC_HARNESS_GATEWAY_FAILURE",
}


def taxonomy_for_status(status: Any) -> Optional[str]:
    """Return the harness code an HTTP status maps to.

    **One implementation, several callers**, which is the arrangement
    `consumer_ci.md` section 5 gives for every shared rule: a rule enforced
    differently in two places is a defect that ships. Candidate dispatch and
    judge dispatch reach the same answer because they ask the same function.

    Args:
        status (Any): The status an exception carried, of any type. **Not
            required to be an integer**, because SDKs differ in what they put
            in that attribute and a caller should not have to check first.

    Returns:
        Optional[str]: The code, or ``None`` when the status is unmapped or is
        not a status at all. **None rather than a default**, so an unmapped
        number falls through to the caller's own unanticipated-failure path
        and stays visible.
    """
    if isinstance(status, bool) or not isinstance(status, int):
        return None
    return _STATUS_CODES.get(status)


def registered_statuses() -> frozenset[int]:
    """Return every HTTP status the harness maps.

    Returns:
        frozenset[int]: The statuses, so a case can assert coverage without a
        second copy of the list.
    """
    return frozenset(_STATUS_CODES)
