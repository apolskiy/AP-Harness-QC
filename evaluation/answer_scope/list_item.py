# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""The list-item scope, which cuts one numbered item out of an answer.

Created: 2026-12-08
Last updated: 2026-12-08

This file contains ``ITEM_OPENER``, the pattern a top-level numbered item opens
with, and :func:`numbered_item`, which returns item N of an answer's top-level
numbered list. Moved from ``evaluation.assertions`` unchanged.

**It is the first scope applied**: ``scoped_text`` cuts the item before any
other scope reads it. ``evaluation.answer_list`` reads the same opener to count
a numbered list, so a sub-list is neither counted there nor read as an item
here.

Specified by ``docs/design/tier3_evaluation.md`` section 5.4.
"""

import re
from typing import Final, Optional

# A NUMBERED ITEM OPENS AT THE MARGIN, per design section 5.4: its number and a
# period or closing parenthesis, optionally after a heading's hashes or inside
# emphasis. An indented number is a sub-list and opens nothing. Public, because
# the list check of section 5.5 and the sentence scope of 5.4.1 read the same
# openers.
ITEM_OPENER: Final[re.Pattern[str]] = re.compile(
    r"^(?:#{1,6}[ \t]+)?(?:\*\*|__|\*|_)?(\d+)[.)]", re.MULTILINE
)


def numbered_item(text: str, number: int) -> Optional[str]:
    """Return item ``number`` of the answer's top-level numbered list.

    Design: ``tier3_evaluation.md`` section 5.4.

    Args:
        text (str): The candidate output.
        number (int): The item to cut out, counting from 1.

    Returns:
        Optional[str]: The item, from its opening line to the line opening the
        next item or the end; None where no line opens it, the first opening
        being read where the number opens two.
    """
    openers = list(ITEM_OPENER.finditer(text))
    start = next((match.start() for match in openers if int(match.group(1)) == number), None)
    if start is None:
        return None
    end = next(
        (match.start() for match in openers
         if match.start() > start and int(match.group(1)) == number + 1),
        len(text),
    )
    return text[start:end]
