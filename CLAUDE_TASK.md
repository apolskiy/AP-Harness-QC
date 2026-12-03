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
| gemini's judge timeout from carbon's own judgements | `config/engines.yaml` gives gemini 300 s as judge from argon's slowest judgement, because carbon had not judged on 2026-12-03. Done when carbon's judgements are in `records/timings/` and `tools/timeout_values.py` is rerun and the roster reset from it |
| The timeout in force is logged | Each band and each debug run logs, at its start, the candidate's and the judge's engine, model and timeout; a unit case asserts the line |
| Request durations in the run summary | After passed, failed and skipped, one line for the candidate and one for the judge: requests, median, mean, p95, max and the count over the timeout; unit cases cover a run with requests, one with none, and one with a timeout |
| Calibration reports carry their wire attempts | A calibration run's report holds each judge request's attempts, so a judge's durations are measured; it held none on 2026-12-03 |
| Every live run commits its request timings | Owner ruling 2026-12-03: kept in git, on the branch the run is on, main's kept on a merge. `tools/extract_request_timings.py` writes `records/timings/<run id>.jsonl` and 35 runs are backfilled; done when each live regression, calibration and debug workflow runs it after its bands and commits the file to the branch it ran on |


## Waiting

| Item | Waiting on |
|---|---|
| The quarantine trigger at `cmn/verdict.py` is unreachable | Nothing. The project owner ruled it is not to be fixed, and it is recorded here so it is not rediscovered as a finding |
