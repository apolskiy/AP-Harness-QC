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
| Separate candidate and judge timeouts | Each roster engine carries `timeout_ms` and `judge_timeout_ms`, set through the same adapter path; the judge channel takes the judge value and the candidate plan the candidate value; unit cases assert both reach a sent request, and the default where a value is absent (`tier2_execution.md` section 7.15.7) |
| Each engine's timeout values from measured durations | The values in `config/engines.yaml` follow the rule the owner confirms. Measured 2026-12-03 over 21 live runs: slowest successful reply claude 33 s, grok 95 s, openai 23 s, gemini-4-carbon 220 s as candidate; claude 10 s and gemini-4-argon 146 s as judge, carbon unmeasured as judge |
| The timeout in force is logged | Each band and each debug run logs, at its start, the candidate's and the judge's engine, model and timeout; a unit case asserts the line |
| Request durations in the run summary | After passed, failed and skipped, one line for the candidate and one for the judge: requests, median, mean, p95, max and the count over the timeout; unit cases cover a run with requests, one with none, and one with a timeout |
| Calibration reports carry their wire attempts | A calibration run's report holds each judge request's attempts, so a judge's durations are measured; it held none on 2026-12-03 |
| Every live run commits its request timings | Owner ruling 2026-12-03: kept in git, on the branch the run is on, main's kept on a merge. `tools/extract_request_timings.py` writes `records/timings/<run id>.jsonl` and 35 runs are backfilled; done when each live regression, calibration and debug workflow runs it after its bands and commits the file to the branch it ran on |


## Waiting

| Item | Waiting on |
|---|---|
| The quarantine trigger at `cmn/verdict.py` is unreachable | Nothing. The project owner ruled it is not to be fixed, and it is recorded here so it is not rediscovered as a finding |
