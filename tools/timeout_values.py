# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""Computes each engine's candidate and judge timeouts from a case repository's request timings.

Created: 2026-12-03
Last updated: 2026-12-03

This file contains ``RoleStats``, the measured durations of one engine and
model in one role; ``stats_by_role``, which groups successful attempts by
engine, model and role; ``timeout_from_slowest``, the rule that turns the
slowest successful attempt into a timeout; ``proposed_timeouts``, which gives
every roster engine its two values and where each came from; and ``main``,
the command line, which prints both as tables.

Run from the case repository's root::

    python <harness>/tools/timeout_values.py --timings records/timings

**The rule, owner ruling 2026-12-03**: twice the slowest successful attempt,
rounded up to a whole minute, and never under 120 seconds. A timeout is there
to stop a request that will never answer, so it sits above the slowest reply
seen rather than at a median or mean, which half the requests exceed.

**Where the roster's model has no attempts in a role**, the engine's slowest
in that role over any model answers, because a new model has no history yet;
where the engine has none either, the role's default does.

Specified by ``docs/design/tier2_execution.md`` section 7.15.10.
"""

import argparse
import logging
import math
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from cmn.config import (
    DEFAULT_JUDGE_TIMEOUT_MS, DEFAULT_TIMEOUT_MS, load_engines, load_judge_engine,
    load_judge_model, packaged_roster_path,
)
from execution.request_timings import CANDIDATE, JUDGE, RequestTiming, read_timings

__all__ = (
    "FLOOR_MS", "RoleStats", "main", "proposed_timeouts", "stats_by_role",
    "timeout_from_slowest",
)

_LOG = logging.getLogger(__name__)

FLOOR_MS = 120000
_SUCCESS = 200


@dataclass(frozen=True)
class RoleStats:
    """The successful attempts of one engine and model in one role.

    Attributes:
        engine (str): The engine.
        model (str): The model requested.
        role (str): ``candidate`` or ``judge``.
        elapsed_ms (tuple[int, ...]): Every successful attempt's duration, sorted.
    """

    engine: str
    model: str
    role: str
    elapsed_ms: tuple[int, ...]

    def percentile(self, share: float) -> int:
        """Return the nearest-rank percentile.

        Args:
            share (float): Between 0 and 1.

        Returns:
            int: The duration in milliseconds.
        """
        rank = max(1, math.ceil(share * len(self.elapsed_ms)))
        return self.elapsed_ms[rank - 1]


def stats_by_role(records: Iterable[RequestTiming]) -> dict[tuple[str, str, str], RoleStats]:
    """Group the successful attempts by engine, model and role.

    Args:
        records (Iterable[RequestTiming]): The attempts.

    Returns:
        dict: (engine, model, role) to its statistics; an attempt that did not
        return 200 is not a duration of a reply and is left out.
    """
    grouped: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    for record in records:
        if record.status == _SUCCESS:
            grouped[(record.engine, record.model, record.role)].append(record.elapsed_ms)
    return {key: RoleStats(*key, tuple(sorted(values))) for key, values in grouped.items()}


def timeout_from_slowest(slowest_ms: int) -> int:
    """Apply the rule: twice the slowest, up to a whole minute, at least 120 seconds.

    Args:
        slowest_ms (int): The slowest successful attempt.

    Returns:
        int: The timeout in milliseconds.
    """
    return max(FLOOR_MS, math.ceil(2 * slowest_ms / 60000) * 60000)


def _value(stats: dict[tuple[str, str, str], RoleStats], engine: str, model: str,
           role: str, default_ms: int) -> tuple[int, str]:
    """Return one role's timeout and where it came from.

    Args:
        stats (dict): The grouped attempts.
        engine (str): The engine.
        model (str): The model the roster gives it in this role.
        role (str): The role.
        default_ms (int): The role's default.

    Returns:
        tuple[int, str]: The timeout and its source.
    """
    exact = stats.get((engine, model, role))
    if exact is not None:
        slowest = exact.elapsed_ms[-1]
        return timeout_from_slowest(slowest), f"{model} slowest {slowest} ms"
    others = [entry for (named, _, measured_as), entry in stats.items()
              if named == engine and measured_as == role]
    if others:
        slowest_of = max(others, key=lambda entry: entry.elapsed_ms[-1])
        slowest = slowest_of.elapsed_ms[-1]
        return (timeout_from_slowest(slowest),
                f"no {model} attempts; {slowest_of.model} slowest {slowest} ms")
    return default_ms, "no attempts; the default"


def proposed_timeouts(
    stats: dict[tuple[str, str, str], RoleStats], roster: Path
) -> dict[str, tuple[tuple[int, str], tuple[int, str]]]:
    """Give every roster engine its candidate and judge timeouts.

    Args:
        stats (dict): The grouped attempts.
        roster (Path): The engines file, which names each engine's model and
            the judge's.

    Returns:
        dict: Engine to its (timeout_ms, source) and (judge_timeout_ms, source).
    """
    engines = load_engines(roster)
    judge_engine = load_judge_engine(roster)
    judge_model = load_judge_model(roster, engines)
    proposed = {}
    for name, entry in sorted(engines.items()):
        as_judge = judge_model if name == judge_engine else entry.model
        proposed[name] = (
            _value(stats, name, entry.model, CANDIDATE, DEFAULT_TIMEOUT_MS),
            _value(stats, name, as_judge, JUDGE, DEFAULT_JUDGE_TIMEOUT_MS),
        )
    return proposed


def main(argv: Optional[list[str]] = None) -> int:
    """Print the measured durations and the timeouts the rule gives.

    Args:
        argv (Optional[list[str]]): The arguments, ``sys.argv`` when None.

    Returns:
        int: 0 when printed, 2 when the timings directory holds no file.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--timings", type=Path, required=True)
    parser.add_argument("--roster", type=Path, default=None)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    files = sorted(args.timings.glob("*.jsonl")) if args.timings.is_dir() else []
    if not files:
        _LOG.error("QC_HARNESS_ARTIFACT_MISSING: no request timings under %s", args.timings)
        return 2
    stats = stats_by_role(record for path in files for record in read_timings(path))
    _LOG.info("%d runs", len(files))
    _LOG.info("| Engine | Model | Role | Requests | Median s | p95 s | p99 s | Max s |")
    _LOG.info("|---|---|---|---|---|---|---|---|")
    for (engine, model, role), entry in sorted(stats.items()):
        _LOG.info("| %s | %s | %s | %d | %.1f | %.1f | %.1f | %.1f |", engine, model, role,
                  len(entry.elapsed_ms), statistics.median(entry.elapsed_ms) / 1000,
                  entry.percentile(0.95) / 1000, entry.percentile(0.99) / 1000,
                  entry.elapsed_ms[-1] / 1000)
    _LOG.info("")
    _LOG.info("| Engine | timeout_ms | From | judge_timeout_ms | From |")
    _LOG.info("|---|---|---|---|---|")
    for name, ((candidate, c_from), (judge, j_from)) in proposed_timeouts(
            stats, args.roster or packaged_roster_path()).items():
        _LOG.info("| %s | %d | %s | %d | %s |", name, candidate, c_from, judge, j_from)
    return 0


if __name__ == "__main__":
    sys.exit(main())
