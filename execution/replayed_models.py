# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Tallies the models a run's replayed recordings and judgements came from, and states them.

Created: 2026-12-06
Last updated: 2026-12-07

This file contains ``note_replayed``, which the replay store calls for each
recording or judgement it replays, with the model that made it and the model
the run names; ``replayed_model_lines``, the closing lines stating the models
per role with counts and a warning for each model differing from the one the
run names; ``forget_unit_case_replays``, which empties the tally after a unit
case, whose synthetic replays are not the run's; ``reset_replayed_models``;
and the two role names.

**It runs at the end of every replay run.** Both repositories' conftests print
the lines in their closing summary, after the band's result. A warning does
not change the outcome: the replay measured what it exists to measure, and the
warning says the current model has not been measured by a regression run.

Specified by ``docs/design/tier2_execution.md`` section 7.16.3.
"""

import logging
from collections import Counter
from typing import Any, Final

logger = logging.getLogger(__name__)

CANDIDATE_ROLE: Final[str] = "candidate recordings"
JUDGEMENT_ROLE: Final[str] = "judgements"
_ROLES: Final[tuple[str, ...]] = (CANDIDATE_ROLE, JUDGEMENT_ROLE)

# ONE TALLY PER PROCESS, which is one pytest session: the lines describe the
# run that printed them. Keyed by role, the model that made the fixture, and
# the model the run named when it replayed it.
_TALLY: Counter[tuple[str, str, str]] = Counter()


def note_replayed(role: str, recorded: str, named: str) -> None:
    """Count one replayed fixture under its role and its two models.

    Args:
        role (str): ``CANDIDATE_ROLE`` or ``JUDGEMENT_ROLE``.
        recorded (str): The model that made the fixture.
        named (str): The model today's request names.

    Returns:
        None
    """
    _TALLY[(role, recorded, named)] += 1


def replayed_model_lines() -> list[str]:
    """Return the closing lines, and log a warning for each model that differs.

    Returns:
        list[str]: One line per role that replayed anything, naming each
        recorded model with its count, in first-seen order; then, for each
        recorded model differing from the model the run named, a line opening
        ``WARNING`` that states the count, the role and both models. Empty
        where nothing was replayed.
    """
    lines: list[str] = []
    for role in _ROLES:
        made: Counter[str] = Counter()
        for (tallied_role, recorded, _named), count in _TALLY.items():
            if tallied_role == role:
                made[recorded] += count
        if made:
            listed = ", ".join(f"{model} ({count})" for model, count in made.items())
            lines.append(f"replayed {role}: {listed}")
    for (role, recorded, named), count in _TALLY.items():
        if recorded != named:
            message = f"replayed {count} {role} made by {recorded}; this run names {named}"
            logger.warning("%s", message)
            lines.append(f"WARNING {message}")
    return lines


def forget_unit_case_replays(item: Any) -> None:
    """Empty the tally after a case marked ``unit``, and keep it after any other.

    A unit case replays synthetic fixtures under made-up model names, which
    say nothing about the run. Both repositories' conftests call this from
    ``pytest_runtest_teardown``. Design: ``tier2_execution.md`` section 7.16.3.

    Args:
        item (Any): The collected case finishing.

    Returns:
        None
    """
    if item.get_closest_marker("unit") is not None:
        _TALLY.clear()


def reset_replayed_models() -> None:
    """Empty the tally.

    Returns:
        None
    """
    _TALLY.clear()
