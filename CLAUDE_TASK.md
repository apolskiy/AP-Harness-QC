<!--
SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
SPDX-License-Identifier: Apache-2.0
-->

# Active Focus

**What is being worked on in this repository right now, and what is waiting.**
Added 2026-11-01. One item per row, each naming what must hold before it is
done, so a session resuming after a reset picks up the work rather than
rediscovering it.

**It is the shortest-lived of the three tracked records, and the division is by
time.**

| Document | Answers |
|---|---|
| `README.md`, `DESIGN.md`, `docs/design/*`, the test plan and `rtm_harness.csv` | The architecture, the requirements and their traces |
| `CLAUDE.md` | The directive router, the core directives, the boundaries |
| `CLAUDE_TASK.md` | **What is active now.** Entries are added, worked and removed |
| `CLAUDE_LOG.md` | The permanent development trail: what was found, what it broke, what the injection showed |

**An entry leaves this file when it is done, and its record goes to
`CLAUDE_LOG.md`.** Nothing is kept here for history, so a reader asking what
happened reads the log and a reader asking what is open reads this.

**`docs/harness_open_questions.md` is not this file.** That holds decisions
waiting on a person and blockers only the account owner can clear; this holds
work in progress. An item moves from here to there when it stops being work and
becomes a question.


## In progress

| Item | Done when |
|---|---|
| A harness live run's request timings reach git | Owner ruling 2026-12-07, which replaced 2026-12-03's commit on every run: timings are committed only when a person asks, and AP-Model-QC's collector takes the rest. The consumer half is proven (AP-Model-QC `consumer_ci.md` section 4.13.5): a dispatched calibration committed its file, and collector run 48632452971 committed five runs and read this repository's `debug-failures-on-demand.yml` and `diagnose-on-demand.yml` without refusal, neither having a run. Both upload live artifacts for 90 days. Done when the collector writes the first live run of either under `records/timings/harness/` in AP-Model-QC, or, if it cannot download that run's artifacts, the read-only token it needs is set |


## Waiting

| Item | Waiting on |
|---|---|
| The quarantine trigger at `cmn/verdict.py` is unreachable | Nothing. The project owner ruled it is not to be fixed, and it is recorded here so it is not rediscovered as a finding |
