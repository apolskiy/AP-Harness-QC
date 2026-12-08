# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""The sentence scope, which cuts one sentence out of an answer or an item.

Created: 2026-12-08
Last updated: 2026-12-08

This file contains :func:`numbered_sentence`, which returns sentence N of a
text after any item opener the text begins with.

**It is applied after the list-item scope**, so ``{list_item: 1, sentence: 1}``
reads the first sentence of item 1. A sentence ends at a full stop, question
mark or exclamation mark followed by whitespace. A stop inside a number, a
semicolon and a line break end nothing, so a heading line joins the sentence
below it.

Specified by ``docs/design/tier3_evaluation.md`` section 5.4.1.
"""

import re
from typing import Final, Optional

from evaluation.answer_scope.list_item import ITEM_OPENER

# WHAT ENDS A SENTENCE, per design section 5.4.1.
_SENTENCE_END: Final[re.Pattern[str]] = re.compile(r"(?<=[.!?])\s+")


def numbered_sentence(text: str, number: int) -> Optional[str]:
    """Return sentence ``number`` of a text, after any item opener it begins with.

    Design: ``tier3_evaluation.md`` section 5.4.1.

    Args:
        text (str): The item or answer to read.
        number (int): The sentence to cut out, counting from 1.

    Returns:
        Optional[str]: The sentence, or None where the text holds fewer. The
        opener of a numbered item is not a sentence of its own.
    """
    body = text.strip()
    opener = ITEM_OPENER.match(body)
    if opener is not None:
        body = body[opener.end():]
    sentences = [part for part in _SENTENCE_END.split(body.strip()) if part.strip()]
    return sentences[number - 1] if 0 < number <= len(sentences) else None
