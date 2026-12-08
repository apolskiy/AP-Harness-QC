# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""The scopes an assertion may read an answer through, one module per scope.

Created: 2026-12-08
Last updated: 2026-12-08

This package contains ``list_item``, which cuts one numbered item out of an
answer; ``sentence``, which cuts one sentence out of a text; and
``scoped_text``, which applies the scopes an assertion declares, in order, and
returns the part they name.

**A scope runs before the assertion reads anything.** ``evaluation.assertions``
calls ``scoped_text`` first, the assertion then runs on the part it returns
exactly as it would on a whole answer, and a part the answer lacks fails the
assertion whatever ``present`` says. A new scope is a new module here and one
step in ``scoped_text``.

Specified by ``docs/design/tier3_evaluation.md`` sections 5.4 and 5.4.1.
"""
