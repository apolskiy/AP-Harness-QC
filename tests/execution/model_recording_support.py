# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Recordings and judgements made under a named model, for the replay-across-models cases.

Created: 2026-12-06
Last updated: 2026-12-07

This file contains ``record_under``, which records one claude observation of a
case as composed for a given model; ``replay_under``, which records
observations under one model and replays them under another;
``marked_item``, a stand-in for a case carrying one layer marker;
``judge_request`` and ``record_judgement_under``, which build a judge request
and record its judgement as composed for a given judge model;
``forbid_dispatch`` and ``counted_dispatch``, which make an adapter's
``dispatch`` fail the case or answer and log each call; and ``AWARDED``, the
reply those judgements carry.

``mqc_uni_replay_across_models.py`` and ``mqc_uni_replayed_models.py`` read
them. Specified by ``docs/design/tier2_execution.md`` section 7.16.
"""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final, Optional

from evaluation.isolation import JudgeRequest
from execution.adapters.claude import ClaudeAdapter
from execution.adapters.gemini import GeminiAdapter
from execution.replay import (
    FixtureKey,
    JudgementKey,
    hash_request,
    record_fixture,
    record_judgement,
    replay_fixture,
)
from ingestion.cases import EvaluationCase
from tests.execution.provider_doubles import claude_response

AWARDED: Final[dict[str, Any]] = {"scores": {"C_ONE": {"score": 4, "rationale": "Grounded."}}}


def record_under(
    root: Path, case: EvaluationCase, model: str, observation: int = 0, served: str = "",
    *, keep_request: bool = True,
) -> dict[str, Any]:
    """Record one claude observation of a case as composed for a model.

    Args:
        root (Path): The fixture root.
        case (EvaluationCase): The case recorded.
        model (str): The model the request names.
        observation (int): Which observation.
        served (str): The version the provider reports serving, the model
            where empty.
        keep_request (bool): Whether the request is stored beside its hash, as
            every recording since section 7.13.1 is; an older one stores the
            hash alone.

    Returns:
        dict: The composed request that was recorded.
    """
    adapter = ClaudeAdapter(model)
    request = adapter.compose_request(case)
    response = adapter.normalize_response(claude_response(), case.case_id)
    record_fixture(
        root, FixtureKey(case.case_id, "claude", observation), hash_request(request),
        response.as_mapping(), served or model, request if keep_request else None,
    )
    return request


def replay_under(
    root: Path, case: EvaluationCase, recorded: str, named: str, count: int
) -> None:
    """Record observations under one model and replay each under another.

    Args:
        root (Path): The fixture root.
        case (EvaluationCase): The case.
        recorded (str): The model the observations are recorded under.
        named (str): The model today's request names.
        count (int): How many observations.

    Returns:
        None
    """
    for observation in range(count):
        record_under(root, case, recorded, observation)
        replay_fixture(
            root, FixtureKey(case.case_id, "claude", observation),
            ClaudeAdapter(named).compose_request(case),
        )


def marked_item(marker: str) -> SimpleNamespace:
    """Return a stand-in for a collected case carrying one layer marker.

    Args:
        marker (str): The marker it carries, ``unit`` or ``system``.

    Returns:
        SimpleNamespace: An item whose ``get_closest_marker`` finds that
        marker and no other.
    """
    def closest(name: str) -> Optional[str]:
        """Return the marker's name when asked for it.

        Args:
            name (str): The marker asked for.

        Returns:
            Optional[str]: ``name`` when it is the item's marker, else None.
        """
        return name if name == marker else None

    return SimpleNamespace(get_closest_marker=closest, nodeid=f"tests/{marker}::case")


def judge_request(instruction: str = "Score the response against the rubric.") -> JudgeRequest:
    """Return one judge request for observation 0.

    Args:
        instruction (str): The judge instruction.

    Returns:
        JudgeRequest: The request.
    """
    return JudgeRequest(
        case_id="MQC_TASK_alpha::MQC_RULE_grounding",
        instruction=instruction,
        reply_schema={"type": "object", "properties": {"scores": {}}},
        data={"candidate_output": "A grounded summary."},
        observation_index=0,
    )


def record_judgement_under(root: Path, model: str, request: JudgeRequest) -> None:
    """Record ``AWARDED`` as the judgement of a request composed for a judge model.

    Args:
        root (Path): The fixture root.
        model (str): The judge model the composed request names.
        request (JudgeRequest): What was judged.

    Returns:
        None
    """
    composed = GeminiAdapter(model).compose_judgement(request.rendered(), request.reply_schema)
    record_judgement(
        root, JudgementKey(request.case_id, "gemini", "gemini", request.observation_index),
        hash_request(composed), model, AWARDED,
    )


def forbid_dispatch(monkeypatch: Any, adapter: type) -> None:
    """Make an adapter's dispatch fail the case if reached.

    Args:
        monkeypatch (Any): pytest's patcher.
        adapter (type): The adapter class.

    Returns:
        None
    """
    def forbidden(self: Any, request: Any) -> Any:
        """Refuse to be dispatched.

        Args:
            self (Any): The adapter.
            request (Any): The composed request.

        Returns:
            Any: Never.

        Raises:
            AssertionError: Always.
        """
        assert self is not None and request is not None
        raise AssertionError("a replay reached the provider")

    monkeypatch.setattr(adapter, "dispatch", forbidden)


def counted_dispatch(monkeypatch: Any, adapter: type, reply: Any) -> list[Any]:
    """Make an adapter's dispatch answer and log each call.

    Args:
        monkeypatch (Any): pytest's patcher.
        adapter (type): The adapter class.
        reply (Any): What each call returns.

    Returns:
        list: Every request dispatched.
    """
    calls: list[Any] = []

    def answer(self: Any, request: Any) -> Any:
        """Log the request and reply.

        Args:
            self (Any): The adapter.
            request (Any): The composed request.

        Returns:
            Any: The reply.
        """
        assert self is not None
        calls.append(request)
        return reply

    monkeypatch.setattr(adapter, "dispatch", answer)
    return calls
