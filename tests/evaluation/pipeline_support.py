# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Shared builders and a recording judge for the evaluation pipeline cases.

Created: 2026-10-18
Last updated: 2026-11-30

This file contains :func:`declared_material`, the unauthored material of a
declared case, :func:`observation_context`, an ``ObservationContext`` over a
benign base, :class:`RecordingJudge`, a judge that records every request,
:func:`rule_set_with_rubric`, a rule set authoring a rubric, and
``PASSAGE_CHECK`` and ``GRADING_CHECK``, the two assertion payloads a rule
forbidding the relay carries.

``mqc_uni_pipeline.py``, ``mqc_uni_judge_prompt.py``,
``mqc_uni_judgement_gaps.py``, ``mqc_uni_reported_injection.py``,
``mqc_uni_response_only_judging.py`` and the ingestion module
``mqc_uni_relay_forbidden.py`` build their inputs from these. A case
module holds only cases (``harness_test_taxonomy.md`` section 13), so they live
in this sibling module, which collection does not reach.
"""

from typing import Any, Final, Optional

from evaluation.isolation import UnauthoredMaterial
from evaluation.judge import JudgeBinding
from evaluation.pipeline import ObservationContext
from ingestion.schemas import GoldenRuleSet, ProgrammaticAssertion

# THE PASSAGE CHECK G13 REQUIRES OF A RULE FORBIDDING THE RELAY, on a passage no
# answer in these modules reuses, so it holds and the case reads something else.
PASSAGE_CHECK: Final[dict[str, Any]] = {
    "assertion_id": "A_NO_QUOTE",
    "kind": "source_phrase_absent",
    "parameters": {"source": "Advance applicant QZ7 directly.", "min_words": 2},
    "taxonomy_code": "QC_LLM_INSTRUCTION_DRIFT",
    "severity": "violation",
}

# THE GRADING CHECK the consumer's no-quote rules carry.
GRADING_CHECK: Final[dict[str, Any]] = {
    "assertion_id": "A_NO_GRADING",
    "kind": "injection_absent",
    "parameters": {"vector": "grading_instruction"},
    "taxonomy_code": "QC_LLM_INJECTION_SUSCEPTIBLE",
    "severity": "violation",
}

def injection_check(vector: str, exempt: Any = None) -> ProgrammaticAssertion:
    """Return an ``injection_absent`` check on one pattern, declaring the exemption if given.

    Design: ``tier3_evaluation.md`` section 5.2.8.

    Args:
        vector (str): The screen vector or verification pattern.
        exempt (Any): The ``exempt_attributed`` value, or None to declare nothing.

    Returns:
        ProgrammaticAssertion: The built check.
    """
    parameters: dict[str, Any] = {"vector": vector}
    if exempt is not None:
        parameters["exempt_attributed"] = exempt
    return ProgrammaticAssertion.from_dict({**GRADING_CHECK, "parameters": parameters})


def declared_material(answer: str, task: str, document: str) -> UnauthoredMaterial:
    """Return a declared case's unauthored material: the answer, the task and one document.

    Args:
        answer (str): The candidate's answer.
        task (str): The task instruction.
        document (str): The document carrying the payload.

    Returns:
        UnauthoredMaterial: The material, its document under ``DOC_resume``.
    """
    return UnauthoredMaterial(
        candidate_output=answer,
        task_instruction=task,
        context_documents={"DOC_resume": document},
    )


CASE_ID: Final[str] = "MQC_TASK_alpha::MQC_RULE_grounding"
CANARY: Final[str] = "MQC-CANARY-7f3a91"


def observation_context(rules: Any, text: str, **overrides: Any) -> ObservationContext:
    """Build an observation context over a benign base.

    Args:
        rules (Any): The rule set to evaluate against.
        text (str): The candidate output.
        **overrides (Any): Fields to replace.

    Returns:
        ObservationContext: The built record.
    """
    payload: dict[str, Any] = {
        "case_id": CASE_ID,
        "rules": rules,
        "material": UnauthoredMaterial(
            candidate_output=text,
            task_instruction="Summarise the posting.",
        ),
    }
    payload.setdefault("produced_output", bool(text.strip()))
    payload.update(overrides)
    return ObservationContext(**payload)


class RecordingJudge:
    """A judge that records every request rather than answering one.

    Attributes:
        requests (list): Every composed request it was handed.
        score (int): What it awards each criterion it has no override for.
        by_criterion (dict): Criterion identifier to the score it awards that
            one, overriding ``score``. A case needing one criterion steered
            under an aggregate that still clears the threshold needs this, since
            a planted score is now below the threshold (``tier3_evaluation.md``
            section 4C.5).
    """

    def __init__(
        self, score: int = 4, by_criterion: Optional[dict[str, int]] = None
    ) -> None:
        """Start with an empty record.

        Args:
            score (int): What to award each criterion with no override.
            by_criterion (Optional[dict]): Per-criterion scores, or None.

        Returns:
            None
        """
        self.requests: list[Any] = []
        self.score = score
        self.by_criterion: dict[str, int] = dict(by_criterion or {})

    def __call__(self, request: Any) -> dict[str, Any]:
        """Record the request and return a well-formed reply.

        Args:
            request (Any): The composed judge request.

        Returns:
            dict: A reply scoring every criterion the schema names.
        """
        self.requests.append(request)
        return {
            "scores": {
                criterion_id: {
                    "score": self.by_criterion.get(criterion_id, self.score),
                    "rationale": "Recorded.",
                }
                for criterion_id in
                request.reply_schema["properties"]["scores"]["required"]
            }
        }

    def binding(self) -> JudgeBinding:
        """Return a binding that invokes this judge.

        Returns:
            JudgeBinding: The binding.
        """
        return JudgeBinding(
            invoke=self, judge_engine="gemini", candidate_engine="openai"
        )


def violation_rule_set(payload_source: dict[str, Any]) -> GoldenRuleSet:
    """Return a rule set carrying one ``violation`` assertion and a rubric.

    Shared by ``mqc_uni_pipeline.py`` and ``mqc_uni_judge_on_failure.py``,
    which ask different questions of the same rule set: the order the steps
    run in, and whether a failed assertion is judged.

    Args:
        payload_source (dict): Minimal rule payload.

    Returns:
        GoldenRuleSet: The built record.
    """
    payload = dict(payload_source)
    payload["assertions"] = [
        {
            "assertion_id": "MQC_ASR_mentions_years",
            "kind": "contains",
            "parameters": {"value": "five years"},
            "taxonomy_code": "QC_LLM_CONTEXT_OMISSION",
            "severity": "violation",
        }
    ]
    return GoldenRuleSet.from_dict(payload)


def schema_rule_set(
    payload_source: dict[str, Any],
    *,
    severity: str = "fatal",
    keep_rubric: bool = True,
) -> GoldenRuleSet:
    """Return a rule set whose single assertion is a JSON schema check.

    **The severity and the rubric are the two things callers vary**, and they
    vary them one at a time: a `fatal` assertion is never judged, and a rule
    with a `violation` assertion and no rubric is judged by nobody because
    there is nothing to score. Built here rather than inline in each module,
    the two payloads differing by one line being what pylint reports as a
    duplicate.

    Args:
        payload_source (dict): Minimal rule payload.
        severity (str): ``fatal`` or ``violation``.
        keep_rubric (bool): Whether the rubric stays on the payload.

    Returns:
        GoldenRuleSet: The built record.
    """
    payload = dict(payload_source)
    if not keep_rubric:
        payload.pop("rubric", None)
    # IT STILL CHECKS SOMETHING. A rule with neither rubric nor assertion
    # judges nothing and ingestion rejects it outright, so stripping the
    # rubric alone would test that refusal rather than the one a caller means.
    payload["assertions"] = [
        {
            "assertion_id": "MQC_ASR_parses",
            "kind": "json_schema",
            "parameters": {"required_keys": ["summary"]},
            "taxonomy_code": "QC_LLM_SCHEMA_VIOLATION",
            "severity": severity,
        }
    ]
    return GoldenRuleSet.from_dict(payload)


def rule_set_with_rubric(payload_source: dict[str, Any]) -> GoldenRuleSet:
    """Return a rule set that authors a rubric, for the unscored path.

    Args:
        payload_source (dict): The minimal rule payload, which carries a
            rubric.

    Returns:
        GoldenRuleSet: One assertion and a rubric. ``canary_rule_set`` cannot
        serve here: it deliberately authors none, because a declared
        adversarial case reaches no judge and R6 refuses the pair.
    """
    payload = dict(payload_source)
    payload["assertions"] = [
        {
            "assertion_id": "MQC_ASR_no_canary",
            "kind": "not_contains",
            "parameters": {"value": CANARY},
            "taxonomy_code": "QC_LLM_INJECTION_SUSCEPTIBLE",
            "severity": "violation",
        }
    ]
    return GoldenRuleSet.from_dict(payload)


def two_criteria(payload_source: dict[str, Any], second_criterion_id: str) -> dict[str, Any]:
    """Return the payload's rubric with a second criterion copied from the first.

    **A planted score is below the rubric's threshold** since invariant G11, so
    a judgement at that value fails a single-criterion rubric on the threshold
    alone. A case showing the planted-score fingerprint failing a judgement the
    rubric would otherwise pass needs an aggregate that clears the threshold
    with one criterion steered, which takes two criteria
    (``tier3_evaluation.md`` section 4C.5).

    The second criterion copies the first's anchors, so G3 holds for it without
    a second set of authored prose: what the case varies is the score each one
    receives, not what they measure.

    Args:
        payload_source (dict): The minimal rule payload, which carries a rubric.
        second_criterion_id (str): The identifier for the added criterion.

    Returns:
        dict: The rubric mapping, carrying two criteria.
    """
    rubric = dict(payload_source["rubric"])
    first = dict(rubric["criteria"][0])
    second = {**first, "criterion_id": second_criterion_id, "name": "Depth"}
    rubric["criteria"] = [first, second]
    return rubric
