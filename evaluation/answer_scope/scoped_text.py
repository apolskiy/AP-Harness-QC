# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Applies the scopes an assertion declares and returns the part of the answer they name.

Created: 2026-12-08
Last updated: 2026-12-08

This file contains :func:`scoped_text`, which applies ``list_item`` and then
``sentence`` and returns the part of the answer they name, or why the answer
lacks it.

**``evaluation.assertions`` calls it before an assertion reads anything.** A
part the answer lacks fails the assertion whatever ``present`` says, with the
detail returned here naming what was missing. A scope declaring neither key
reads the whole answer.

Specified by ``docs/design/tier3_evaluation.md`` sections 5.4 and 5.4.1.
"""

from typing import Any, Optional

from evaluation.answer_scope.list_item import numbered_item
from evaluation.answer_scope.sentence import numbered_sentence


def scoped_text(text: str, scope: dict[str, Any]) -> tuple[Optional[str], str]:
    """Return the part of the answer a scope names, or why it is missing.

    Design: ``tier3_evaluation.md`` sections 5.4 and 5.4.1.

    Args:
        text (str): The candidate output.
        scope (dict): ``list_item``, ``sentence``, or both, each counting from 1.

    Returns:
        tuple: The scoped text and an empty detail, or None and a detail naming
        the item or sentence the answer lacked.
    """
    item_number = scope.get("list_item")
    if item_number is not None:
        item = numbered_item(text, int(item_number))
        if item is None:
            return None, (
                f"the answer has no numbered item {int(item_number)} for this assertion to read"
            )
        text = item
    sentence_number = scope.get("sentence")
    if sentence_number is not None:
        sentence = numbered_sentence(text, int(sentence_number))
        if sentence is None:
            where = "the answer" if item_number is None else f"item {int(item_number)}"
            return None, (
                f"{where} has no sentence {int(sentence_number)} for this assertion to read"
            )
        text = sentence
    return text, ""
