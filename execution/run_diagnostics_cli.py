# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Prints what a run's requests took, why the failed ones failed, and how it differs from another.

Created: 2026-12-04
Last updated: 2026-12-04

This file contains ``DiagnosticsError``, a source that cannot be read;
``load_attempts``, which reads one source named by the command line;
``last_successful_run``, which asks GitHub for the run a comparison defaults
to; and ``main``, the command line with three modes::

    python -m execution.run_diagnostics_cli summary --run-id 47345999012
    python -m execution.run_diagnostics_cli failures --reports results/
    python -m execution.run_diagnostics_cli compare --recordings tests/fixtures/replay/gemini
        --baseline-recordings tests/fixtures/replay/gemini --baseline-ref ac38430e

A source is one of ``--recordings`` (with ``--ref`` to read it at a git
revision), ``--reports``, ``--timings`` or ``--run-id``; ``compare`` takes a
second, each flag prefixed ``--baseline-``, and with ``--run-id`` and no
baseline it compares with the last successful run of the same workflow.
GitHub is reached through ``gh`` and the reader's own login, and git through
``git archive``; no provider key and no ``.env`` file is read.

Exit 0 printed, 2 a source missing, empty or not fetched, 3 printed with a
credential-shaped value replaced.

Specified by ``docs/design/tier2_execution.md`` section 7.15.11.
"""

import argparse
import io
import json
import logging
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Final, Optional

from cmn.config import load_engines, packaged_roster_path
from execution.request_timings import JUDGE, roster_models
from execution.run_diagnostics import (
    Attempt, attempts_from_recordings, attempts_from_reports, attempts_from_timings, compare,
    failures, render, screen, summary,
)

__all__ = ("DiagnosticsError", "last_successful_run", "load_attempts", "main")

_LOG = logging.getLogger(__name__)

Runner = Callable[[list[str]], subprocess.CompletedProcess]

_EXIT_PRINTED: Final[int] = 0
_EXIT_REFUSED: Final[int] = 2
_EXIT_REDACTED: Final[int] = 3
_COMMAND_TIMEOUT_SEC: Final[int] = 900
_SOURCES: Final[tuple[str, ...]] = ("recordings", "reports", "timings", "run_id")


class DiagnosticsError(ValueError):
    """A source that is missing, holds nothing the tool reads, or could not be fetched."""


def _run(command: list[str]) -> subprocess.CompletedProcess:
    """Run a command with no shell and return what it wrote, as bytes.

    Args:
        command (list[str]): The program and its arguments.

    Returns:
        subprocess.CompletedProcess: Its exit status and output.
    """
    return subprocess.run(command, capture_output=True, check=False, shell=False,
                          stdin=subprocess.DEVNULL, timeout=_COMMAND_TIMEOUT_SEC)


def _checked(runner: Runner, command: list[str]) -> bytes:
    """Run a command and return its output, refusing a failure.

    Args:
        runner (Runner): How commands are run.
        command (list[str]): The command.

    Returns:
        bytes: Its standard output.

    Raises:
        DiagnosticsError: With ``QC_HARNESS_DEPENDENCY_UNMET``, naming the
            program and what it wrote to standard error.
    """
    try:
        done = runner(command)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise DiagnosticsError(
            f"QC_HARNESS_DEPENDENCY_UNMET: {command[0]} could not run: {error}") from error
    if done.returncode != 0:
        detail = (done.stderr or b"").decode("utf-8", "replace").strip()
        raise DiagnosticsError(
            f"QC_HARNESS_DEPENDENCY_UNMET: {command[0]} exited {done.returncode}: {detail}")
    return done.stdout or b""


def _repo_flags(repo: Optional[str]) -> list[str]:
    """Return the ``--repo`` flag for ``gh``, or nothing.

    Args:
        repo (Optional[str]): ``owner/name``.

    Returns:
        list[str]: The flags.
    """
    return ["--repo", repo] if repo else []


def last_successful_run(run_id: str, repo: Optional[str], runner: Runner = _run) -> str:
    """Return the last run of the same workflow, created before this one, that succeeded.

    Args:
        run_id (str): The run being diagnosed.
        repo (Optional[str]): ``owner/name``, or the repository ``gh`` is in.
        runner (Runner): How commands are run.

    Returns:
        str: That run's identifier.

    Raises:
        DiagnosticsError: When ``gh`` fails or no such run exists.
    """
    target = json.loads(_checked(runner, [
        "gh", "run", "view", run_id, "--json", "workflowDatabaseId,createdAt",
        *_repo_flags(repo)]))
    runs = json.loads(_checked(runner, [
        "gh", "run", "list", "--workflow", str(target["workflowDatabaseId"]),
        "--status", "success", "--limit", "100", "--json", "databaseId,createdAt",
        *_repo_flags(repo)]))
    earlier = [run for run in runs
               if str(run["databaseId"]) != str(run_id) and run["createdAt"] < target["createdAt"]]
    if not earlier:
        raise DiagnosticsError(
            f"QC_HARNESS_ARTIFACT_MISSING: no successful run of the workflow of {run_id} "
            "precedes it; name a baseline")
    return str(max(earlier, key=lambda run: run["createdAt"])["databaseId"])


def _read_at_ref(path: str, ref: str, repo_root: Path, into: Path, runner: Runner) -> Path:
    """Extract a path as it stood at a git revision into a directory.

    Args:
        path (str): The path, relative to the repository root.
        ref (str): The revision.
        repo_root (Path): The repository.
        into (Path): An empty directory to extract into.
        runner (Runner): How commands are run.

    Returns:
        Path: Where the path now is, under ``into``.
    """
    posix = PurePosixPath(Path(path).as_posix())
    archive = _checked(runner, ["git", "-C", str(repo_root), "archive", "--format=tar", ref,
                                "--", str(posix)])
    with tarfile.TarFile(fileobj=io.BytesIO(archive)) as bundle:
        bundle.extractall(into, filter="data")
    return into.joinpath(*posix.parts)


def load_attempts(
    args: argparse.Namespace, prefix: str, workspace: Path, runner: Runner = _run
) -> list[Attempt]:
    """Return the attempts of the one source the arguments name.

    Args:
        args (argparse.Namespace): The parsed command line.
        prefix (str): ``""`` for the target, ``baseline_`` for the baseline.
        workspace (Path): A temporary directory a fetched or extracted source
            is written under.
        runner (Runner): How commands are run.

    Returns:
        list[Attempt]: The attempts.

    Raises:
        DiagnosticsError: When no source is named, it is missing, or it holds
            nothing the tool reads.
    """
    named = [name for name in _SOURCES if getattr(args, prefix + name, None)]
    if len(named) != 1:
        raise DiagnosticsError(
            f"QC_HARNESS_ARTIFACT_MISSING: name one {prefix.rstrip('_') or 'target'} source of "
            + ", ".join(f"--{(prefix + name).replace('_', '-')}" for name in _SOURCES))
    source, value = named[0], getattr(args, prefix + named[0])
    model_for = roster_models(args.roster or packaged_roster_path())
    side = workspace / (prefix or "target")
    side.mkdir(parents=True, exist_ok=True)
    if source == "run_id":
        _checked(runner, ["gh", "run", "download", value, "--dir", str(side),
                          *_repo_flags(args.repo)])
        found = attempts_from_reports(side, model_for)
    elif source == "reports":
        found = attempts_from_reports(_existing(Path(value)), model_for)
    elif source == "timings":
        found = attempts_from_timings(_existing(Path(value)))
    else:
        ref = getattr(args, prefix + "ref", None)
        root = (_read_at_ref(value, ref, Path(args.repo_root), side, runner) if ref
                else Path(value))
        found = attempts_from_recordings(_existing(root))
    if not found:
        raise DiagnosticsError(f"QC_HARNESS_ARTIFACT_MISSING: {value} holds no attempts")
    return found


def _existing(path: Path) -> Path:
    """Return a path that exists, refusing one that does not.

    Args:
        path (Path): The path.

    Returns:
        Path: The same path.

    Raises:
        DiagnosticsError: Naming it.
    """
    if not path.exists():
        raise DiagnosticsError(f"QC_HARNESS_ARTIFACT_MISSING: no such path {path}")
    return path


def _timeouts(roster: Path) -> Callable[[str, str], Optional[int]]:
    """Return each engine's roster timeout for a role.

    Args:
        roster (Path): The engines file.

    Returns:
        Callable: Engine and role to milliseconds, None for an unknown engine.
    """
    engines = load_engines(roster)

    def timeout_for(engine: str, role: str) -> Optional[int]:
        entry = engines.get(engine)
        if entry is None:
            return None
        return entry.judge_timeout_ms if role == JUDGE else entry.timeout_ms

    return timeout_for


def _add_sources(parser: argparse.ArgumentParser, *, baseline: bool) -> None:
    """Add the target's source flags, and the baseline's where asked.

    Each flag is written out whole, so the documents naming it are checked
    against it (``cmn.flag_citations``).

    Args:
        parser (argparse.ArgumentParser): The mode's parser.
        baseline (bool): Whether the ``--baseline-`` flags are added too.

    Returns:
        None
    """
    parser.add_argument("--recordings", help="a replay recordings directory")
    parser.add_argument("--ref", help="read --recordings at this git revision")
    parser.add_argument("--reports", help="a directory of downloaded artifacts")
    parser.add_argument("--timings", help="a records/timings/<run>.jsonl file")
    parser.add_argument("--run-id", help="a CI run, fetched with gh")
    if baseline:
        parser.add_argument("--baseline-recordings", help="the baseline's recordings")
        parser.add_argument("--baseline-ref", help="read --baseline-recordings at this revision")
        parser.add_argument("--baseline-reports", help="the baseline's downloaded artifacts")
        parser.add_argument("--baseline-timings", help="the baseline's timings file")
        parser.add_argument("--baseline-run-id", help="the baseline CI run, fetched with gh")


def _parser() -> argparse.ArgumentParser:
    """Return the command line's parser.

    Returns:
        argparse.ArgumentParser: Three modes sharing the source flags.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("summary", "failures", "compare"):
        sub = modes.add_parser(mode)
        _add_sources(sub, baseline=mode == "compare")
        if mode == "compare":
            sub.add_argument("--slower-than", type=float, default=1.5)
        sub.add_argument("--repo", help="owner/name for gh, else the repository gh is in")
        sub.add_argument("--repo-root", default=".", help="the git repository --ref reads")
        sub.add_argument("--roster", type=Path, default=None)
        sub.add_argument("--engine", default=None)
        sub.add_argument("--role", choices=("candidate", "judge"), default=None)
        sub.add_argument("--top", type=int, default=5)
        sub.add_argument("--format", choices=("text", "json"), default="text")
    return parser


def _filtered(attempts: list[Attempt], args: argparse.Namespace) -> list[Attempt]:
    """Return the attempts of the engine and role asked for.

    Args:
        attempts (list[Attempt]): The attempts.
        args (argparse.Namespace): The command line.

    Returns:
        list[Attempt]: Those matching ``--engine`` and ``--role`` where given.
    """
    return [item for item in attempts
            if (not args.engine or item.engine == args.engine)
            and (not args.role or item.role == args.role)]


def _reading(args: argparse.Namespace, workspace: Path, runner: Runner) -> Any:
    """Return what the chosen mode reads from the named sources.

    Args:
        args (argparse.Namespace): The command line.
        workspace (Path): Where fetched and extracted sources go.
        runner (Runner): How commands are run.

    Returns:
        Any: The mode's reading.
    """
    target = _filtered(load_attempts(args, "", workspace, runner), args)
    if args.mode == "summary":
        return summary(target, top=args.top)
    if args.mode == "failures":
        return failures(target, _timeouts(args.roster or packaged_roster_path()))
    if args.run_id and not any(getattr(args, "baseline_" + name) for name in _SOURCES):
        args.baseline_run_id = last_successful_run(args.run_id, args.repo, runner)
        _LOG.info("baseline: run %s, the last successful run of the workflow before %s",
                  args.baseline_run_id, args.run_id)
    baseline = _filtered(load_attempts(args, "baseline_", workspace, runner), args)
    return compare(baseline, target, slower_than=args.slower_than)


def main(argv: Optional[list[str]] = None, runner: Runner = _run) -> int:
    """Print one reading of one run, or of two compared.

    Args:
        argv (Optional[list[str]]): The arguments, ``sys.argv`` when None.
        runner (Runner): How ``gh`` and ``git`` are run.

    Returns:
        int: 0 printed, 2 a source refused, 3 printed with a credential-shaped
        value replaced.
    """
    args = _parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    with tempfile.TemporaryDirectory(prefix="run_diagnostics_") as workspace:
        try:
            reading = _reading(args, Path(workspace), runner)
        except DiagnosticsError as error:
            _LOG.error("%s", error)
            return _EXIT_REFUSED
    text = (json.dumps(reading, indent=2, sort_keys=True, default=str) if args.format == "json"
            else "\n".join(render(args.mode, reading)))
    text, replaced = screen(text)
    sys.stdout.write(text + "\n")
    if replaced:
        _LOG.error("%d credential-shaped values were replaced with [REDACTED]; a key reached "
                   "an artifact, which is a defect of its own", replaced)
        return _EXIT_REDACTED
    return _EXIT_PRINTED


if __name__ == "__main__":
    sys.exit(main())
