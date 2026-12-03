# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Writes one run's request timings, read out of its report artifacts, to a committed file.

Created: 2026-12-03
Last updated: 2026-12-03

This file contains ``roster_models``, which answers the model an engine was
asked for in a role from the roster; ``extract``, which reads every exchange
report under a directory into ``execution.request_timings`` records; and
``main``, the command line, which writes them to one JSON-lines file.

Run from the case repository's root, over a run's downloaded artifacts::

    python <harness>/tools/extract_request_timings.py --reports <dir>
        --run-id 46994658662 --workflow evaluate-gemini-scheduled.yml
        --code-ref <sha> --case-ref <sha>
        --out records/timings/46994658662.jsonl

**A file that already exists is left alone**, and the run exits 0 saying so:
a run's timings are written once, so a later extraction never rewrites the
record a branch already holds.

Specified by ``docs/design/tier2_execution.md`` section 7.15.8.
"""

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Callable, Optional

from cmn.config import load_engines, load_judge_engine, load_judge_model, packaged_roster_path
from execution.request_timings import (
    JUDGE, RequestTiming, RunContext, timings_from_report, write_timings,
)

__all__ = ("extract", "main", "roster_models")

_LOG = logging.getLogger(__name__)


def roster_models(roster: Path) -> Callable[[str, str], str]:
    """Return the model each engine was asked for in each role, per the roster.

    Args:
        roster (Path): The engines file.

    Returns:
        Callable[[str, str], str]: Engine and role to the model; the judge
        engine's judge model in the judge role, the engine's own otherwise,
        and empty for an engine the roster does not name.
    """
    engines = load_engines(roster)
    judge_engine = load_judge_engine(roster)
    judge_model = load_judge_model(roster, engines)

    def model_for(engine: str, role: str) -> str:
        if role == JUDGE and engine == judge_engine:
            return judge_model
        entry = engines.get(engine)
        return entry.model if entry is not None else ""

    return model_for


def extract(
    reports: Path, run: RunContext, model_for: Callable[[str, str], str]
) -> list[RequestTiming]:
    """Return the records of every exchange report under a directory.

    Args:
        reports (Path): The downloaded artifacts.
        run (RunContext): The run they came from.
        model_for (Callable): Engine and role to the model requested.

    Returns:
        list[RequestTiming]: Every attempt; a file that is not JSON, or not
        an exchange report, adds none.
    """
    records: list[RequestTiming] = []
    for path in sorted(reports.rglob("*.json")):
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        records += timings_from_report(report, run, model_for)
    return records


def main(argv: Optional[list[str]] = None) -> int:
    """Write one run's request timings.

    Args:
        argv (Optional[list[str]]): The arguments, ``sys.argv`` when None.

    Returns:
        int: 0 when written or already present, 2 when the reports directory
        is missing.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--code-ref", default="")
    parser.add_argument("--case-ref", default="")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--roster", type=Path, default=None)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.out.exists():
        _LOG.info("timings for run %s already recorded at %s; left unchanged",
                  args.run_id, args.out)
        return 0
    if not args.reports.is_dir():
        _LOG.error("QC_HARNESS_ARTIFACT_MISSING: no reports directory at %s", args.reports)
        return 2
    run = RunContext(args.run_id, args.workflow, args.code_ref, args.case_ref)
    records = extract(args.reports, run, roster_models(args.roster or packaged_roster_path()))
    written = write_timings(args.out, records)
    _LOG.info("run %s: %d request timings written to %s", args.run_id, written, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
