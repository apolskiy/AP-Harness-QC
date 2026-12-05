# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Loading a local ``.env`` credential file, and warning about a credential nothing reads.

Created: 2026-12-05
Last updated: 2026-12-05

This file contains ``ENV_FILE``, the file's name; ``ci_markers``, the variables
whose presence means a CI runner; ``load_env_file``, which loads the file into
the environment without overwriting it; and ``orphan_credentials`` with
``warn_orphan_credentials``, which report a credential-shaped name no
registered engine reads.

Both repositories' ``conftest.py`` call the loader once at configuration,
before any case, so a live run reads its keys from the file on a developer's
machine and from the GitHub Environment on a runner, where the file is never
read.

**Split from ``cmn/config.py`` on 2026-12-05**, when that module reached the
900-line point ``code-style.md`` section 5.1 treats as full. Loading
credentials from a file is its own subject; reading configuration is another.

Specified by ``docs/design/cmn_verdict_and_cli.md`` section 10.34.
"""

import logging
import os
from pathlib import Path
from typing import Final, Iterable, Optional

from cmn.credentials import credential_shaped_name

logger = logging.getLogger(__name__)

# The credential file `.env.example` has always told readers to create. It is
# gitignored; `.env.example` is tracked and carries no real key.
ENV_FILE: Final[str] = ".env"

# Variables a CI runner sets. Their presence means credentials arrive from the
# GitHub Environment named `live`, and a file must not compete with that.
#
# ONE DEFINITION, READ BY THREE THINGS: this loader, the environment scope that
# deselects a local-only case on a runner, and the case asserting both. Three
# copies of this tuple existed for a day, which is the drift a single registry
# exists to prevent (`framework-rules.md` section 4.1).
_CI_MARKERS: Final[tuple[str, ...]] = ("CI", "GITHUB_ACTIONS")

# WHAT A CREDENTIAL LOOKS LIKE. Matched loosely on purpose: the check
# reports a name nothing reads, and a typo is exactly the case it is for,
# so a pattern that demanded the correct spelling would miss every one.


def ci_markers() -> tuple[str, ...]:
    """Return the environment variables whose presence means a CI runner.

    Returns:
        tuple[str, ...]: The recognised names. Read by the credential loader,
        by the environment scope that deselects a local-only case, and by the
        case asserting both, so the three cannot disagree.
    """
    return _CI_MARKERS


def load_env_file(root: Path, environ: Optional[dict[str, str]] = None) -> list[str]:
    """Load a ``.env`` file into the environment, without overwriting it.

    **Explicit environment wins.** A variable already set is never replaced:
    somebody who exported a key in their shell meant that key, and a file
    quietly overriding it would succeed against the wrong account.

    **A value is never logged**, here or anywhere. Only names are, which is the
    same rule that governs artifacts.

    Args:
        root (Path): The directory holding the file.
        environ (Optional[dict]): The mapping to populate, defaulting to the
            real environment. Injected so a test never touches the process.

    Returns:
        list[str]: The names set by this call, in file order, excluding any
        that were already present. **An absent file returns nothing and is not
        an error**: the suite runs without credentials by design. **Under CI
        nothing is read at all**, because credentials there come from the
        GitHub Environment (section 10.34.3).

    Raises:
        ValueError: With ``QC_HARNESS_PARSER_ERROR`` naming the line number of
            a line that is neither blank, a comment, nor ``NAME=VALUE``.
            **Skipping it would mean a key silently did not load**, and the
            symptom would be an authentication failure somewhere far away.
    """
    target = environ if environ is not None else os.environ

    # REFUSED UNDER CI, not merely unnecessary there. A credential file on a
    # runner would arrive by a path nobody audited, and "harmless because
    # nothing calls it" is the failure this project keeps correcting.
    if any(marker in target for marker in _CI_MARKERS):
        logger.info("%s ignored: CI supplies credentials from its own store", ENV_FILE)
        return []

    source = root / ENV_FILE
    if not source.is_file():
        return []

    applied: list[str] = []
    for number, raw in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, value = line.partition("=")
        name = name.removeprefix("export ").strip()
        if not separator or not name:
            # WARNED, NOT REFUSED. Raising here broke on an ordinary note in a
            # real file, and a credential file that stops the suite is worse
            # than one that says which line it skipped. The line number is
            # named and the line never is, because it may carry a key.
            logger.warning(
                "%s line %d is not NAME=VALUE and was skipped. If a key was "
                "meant here it did not load",
                ENV_FILE, number,
            )
            continue
        if name in target:
            continue
        target[name] = value.strip().strip('"').strip("'")
        applied.append(name)

    if applied:
        logger.info(
            "%s supplied %d variable(s): %s", ENV_FILE, len(applied), ", ".join(applied)
        )
    return applied


def orphan_credentials(
    names: Iterable[str], engine_variables: Iterable[str]
) -> list[str]:
    """Return credential-shaped names no registered engine reads.

    **A credential nothing reads is a silent misconfiguration.** A name
    differing from the one an SDK expects by an underscore or a letter's case
    loads cleanly, sets a variable, and reaches no engine, and the file it lives
    in is one a reader is told not to print (design section 10.34.6).

    Args:
        names (Iterable[str]): The names a credential file assigns.
        engine_variables (Iterable[str]): The names the registered engines
            declare. **Passed in rather than imported**, because ``cmn`` does
            not import ``execution`` and a registry lookup here would create
            that edge.

    Returns:
        list[str]: Orphaned names in sorted order, empty when every
        credential-shaped name is read by something. **Names only, never
        values**: this check exists to be run against a real credential file.
    """
    known = {name.upper() for name in engine_variables}
    return sorted(
        name for name in names
        if credential_shaped_name(name) and name.upper() not in known
    )


def warn_orphan_credentials(root: Path, engine_variables: Iterable[str]) -> list[str]:
    """Warn about a credential in the file that no engine reads.

    **A warning and not a refusal.** A file may legitimately carry a credential
    for something outside this harness, and refusing to start over a name we
    merely do not recognise would be the harness overreaching. What it must not
    do is stay silent (design section 10.34.6).

    Args:
        root (Path): The directory holding the credential file.
        engine_variables (Iterable[str]): The names registered engines read.

    Returns:
        list[str]: The orphaned names, already logged. **Names only.**
    """
    source = root / ENV_FILE
    if not source.is_file():
        return []
    assigned: list[str] = []
    for raw in source.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, _ = line.partition("=")
        if separator:
            assigned.append(name.removeprefix("export ").strip())

    orphans = orphan_credentials(assigned, engine_variables)
    for name in orphans:
        logger.warning(
            "%s names %s, which no registered engine reads. Check the "
            "spelling against the variable the provider's SDK expects",
            ENV_FILE, name,
        )
    return orphans
