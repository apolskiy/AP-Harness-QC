<!--
SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
SPDX-License-Identifier: Apache-2.0
-->

# Running Jobs: Debug, Diagnose And Stabilization

**You do not need to read a design document to start a run.** This page is the
whole operating procedure for the three on-demand workflows. Every command
works unchanged in `bash` and in PowerShell.

If you want to know *why*, `docs/design/harness_ci_pipeline.md` covers the workflows
and section 3C covers branch topology. Nothing here requires reading them.

---
---

## 0. Before Anything: Cutting A Branch

**`main` is the master branch.** Everything is cut from it, merged back into
it, and deleted. `main` is never merged into a branch.

```
<kind>-<referent>-<MM-DD-YYYY>
```

```
git checkout main
git pull
git checkout -b expand-115005-09-24-2026
```

The date is **the day you cut it**, and it is not decoration: it is the last
moment your branch and `main` agreed, and the gate reads it.

### 0.1 The four kinds

| Kind | For |
|---|---|
| `expand` | New cases needing no harness change |
| `extend` | Cases that cannot exist until the harness grows a capability |
| `stabilization` | Integrating finished branches before they reach `main` |
| `debug` | Chasing one problem |

### 0.2 The referent says what the work is

A date says when. It does not say what, so the last part is a **referent** from
a registered kind rather than free text.

| Kind | Looks like | Use when |
|---|---|---|
| Ticket | `MQC-1234` | Anything tracked, and anything spanning several cases |
| Case identifier | `115005` | The branch fixes exactly that case |
| Release | `v1.2.0` | Cutting or stabilizing a release |

**`expand-fix-the-thing-09-24-2026` is refused**, because free text is not a
referent. A case identifier is checked for existence, so a typo is reported on
your first push rather than at review.

**One referent per working branch.** Work spanning three cases takes a ticket,
because a branch naming three things is a branch doing three things.

#### 0.2.1 A stabilization branch may leave the referent out

```
stabilization-09-24-2026
stabilization-v1.2.0-09-24-2026
```

**Collecting several tickets is what that branch is for**, so naming one of
them would assert something untrue about the rest. For a cycle the date is the
identity, not a timestamp on it.

Give a referent when there genuinely is one, such as a release being
stabilized. **A bare date is refused for `expand`, `extend` and `debug`**,
because each of those holds exactly one unit of work and should say which.

### 0.3 Everything reaches main through a stabilization branch

| From | To | |
|---|---|---|
| `expand`, `extend`, `debug` | `stabilization-*` | Yes |
| `stabilization-*` | `main` | Yes |
| `expand`, `extend`, `debug` | `main` | **Refused** |
| `main` | anything | **Refused** |

A pull request taking a forbidden route is reported by the gate with
`QC_HARNESS_BRANCH_ROUTE`.

### 0.4 When your branch goes stale

| Age | What happens |
|---|---|
| Under 14 days | Nothing |
| 14 to 29 days | The gate reports the age in its summary and stays green |
| 30 days or more | **The gate fails** until you succeed the branch |

**You cannot merge `main` into your branch to fix this.** Succeed it instead:

```
git checkout main
git pull
git checkout -b stabilization-10-24-2026
git merge stabilization-09-24-2026
git branch -d stabilization-09-24-2026
```

The work moves onto a fresh base. The base is never dragged to the work, which
is why this is allowed and a back-merge is not. **Editing the date instead is
the one repair that makes the name lie**, and the two-week warning band exists
so nobody is tempted to.


## 1. Which One

Three on-demand workflows, and picking between them is the only hard part.

| You want to | Use | Key input |
|---|---|---|
| Rerun named tests, possibly several times | `debug-failures-on-demand` | `tests`, `repeat` |
| Find out whether **code** or **fixtures** changed a result | `diagnose-on-demand` | `code_ref`, `fixture_ref` |
| Run the whole suite against one ref | `regress-harness-on-branch` | `ref` |

**None of the three reports a status check, and none yields a verdict.**
Nothing they do can contribute to, cancel or colour a gate run on the same
commit.

---

## 2. Rerunning Named Tests

```
gh workflow run debug-failures-on-demand.yml --ref stabilization-10-14-2026 --field tests=112611
```

| Input | Answers | Default |
|---|---|---|
| `tests` | Which tests. Identifiers or nodeids, one per line or comma separated | Required |
| `repeat` | How many times to run them | `1` |
| `ref` | Branch, tag or commit | The dispatching ref |
| `engine` | Any engine on the roster, `config/engines.yaml` | `gemini` |
| `mode` | `replay` or `live` | `replay` |

### 2.1 `repeat` is how you tell a flake from a failure

A test that fails once and passes four times is not the same object as one that
fails five times out of five, and the fix is different in each case.

```
gh workflow run debug-failures-on-demand.yml --field tests=112611 --field repeat=5
```

**Set it above 1 whenever you are not sure**, which is most of the time when a
test failed in CI and passes on your machine.

---

## 3. Telling Code From Fixtures

`diagnose-on-demand` takes two refs and holds one fixed, which is the same
one-variable-at-a-time principle the gates are built on.

| `code_ref` | `fixture_ref` | A change in the result means |
|---|---|---|
| Your branch | `main` | **Your code** changed it |
| `main` | Your branch | **Your fixtures** changed it |
| Your branch | Your branch | Something did. This tells you nothing |

```
gh workflow run diagnose-on-demand.yml --field code_ref=extend-MQC-1234-09-24-2026 --field fixture_ref=main
```

`fixture_ref` defaults to whatever `code_ref` is, which is the third row and
the one that answers nothing. **Fill both in when you are diagnosing**, or you
have run an ordinary suite with extra steps.

`selection` takes a pytest marker expression and runs the full suite when
empty.

```
gh workflow run diagnose-on-demand.yml --field code_ref=stabilization-10-14-2026 --field fixture_ref=main --field selection="unit or system"
```

---

## 4. Regressing A Branch

```
gh workflow run regress-harness-on-branch.yml --ref stabilization-10-14-2026
gh workflow run regress-harness-on-branch.yml --field ref=a1b2c3d
```

**This does not cancel a run already in progress.** A regression is asked for
deliberately, and cancelling one because a second was requested discards the
answer somebody was waiting for. Two runs may be deliberately comparing two
refs.

The gate cancels superseded runs because a newer commit makes an older gate
result irrelevant. That reasoning does not carry here.

---

## 5. Watching, Collecting, And Reading What Came Back

```
gh run list --workflow debug-failures-on-demand.yml --limit 5
gh run watch
gh run download <run-id>
```

Every on-demand run names itself for what it is, so the Actions list is
readable without opening anything:

```
DEBUG (no verdict) on stabilization-10-14-2026
DIAGNOSTIC (no verdict) on extend-MQC-1234-09-24-2026
Full regression on a1b2c3d
```

### 5.1 Which artifact a run leaves

| Artifact | Left by | Kept |
|---|---|---|
| `mqc-reports-unit-none-replay-<os>` | Gate 2, per platform | 90 days |
| `mqc-reports-system-none-replay-<os>` | Gate 3, per platform | 90 days |
| `mqc-reports-regress-<engine>-replay-<os>` | `regress-harness-on-branch` | 90 days |
| `mqc-reports-consumer-<name>-none-replay` | The consumer fan-out | 90 days |
| `scratch-debug-<run id>`, `scratch-diagnose-<run id>` | The on-demand workflows | 90 days live, 14 days replay (`harness_ci_pipeline.md` section 7.3.1) |

**`mqc-reports-` is the durable prefix and `scratch-` is not.** Artifacts from a
debug or diagnostic run are excluded from the record, and **those runs yield no
verdict**, because a hand-typed selection is arbitrary and has no backstop. What
a subset costs is the verdict, never the ability to run.

### 5.2 Viewing it with Allure

**The published report needs none of this.** Every push to the default branch
renders the report and publishes it to this repository's GitHub Pages site, so
the quickest answer to "is the instrument sound" is to open that page: the
behaviours view groups every case by capability and the trend shows the runs
before it. What follows is for a run that was never published, which is every
pull request and every local run.

Allure's command line is a separate tool from the pytest plugin that writes the
results, so the plugin alone cannot show you anything.

```
scoop install allure            # Windows
brew install allure             # macOS
npm install -g allure-commandline   # either, if you have node
```

From an unpacked artifact:

```
allure serve mqc-reports-unit-none-replay-ubuntu-26.04/allure-results
```

For a report you intend to keep:

```
allure generate <results dir> -o allure-report --clean
allure open allure-report
```

**Verified 2026-10-04 against Allure 2.41.0.**

### 5.3 What this repository's artifacts carry, and what they do not

**These are precondition results.** Every case here tests the harness, so a
failure is an instrument defect rather than a finding about a model, and there is no
engine, no model and no reproduction to publish: a precondition performs no task
and records no observation.

| In a report from this repository | In one from the case repository |
|---|---|
| The case, its layer, its outcome and its duration | All of that, plus `engine`, `mode`, `resolved_model`, `taxonomy_code`, `families` and the observation population |
| No severity label, because a precondition carries no priority | A severity label from the priority marker |
| No attachment | A `vendor-report` attachment on a failing case, holding every call it made |

**A precondition carrying no severity is deliberate** and not a gap. Marking one
would make preconditions sortable by a severity nobody assigned, and they sit
above the scale rather than inside it: a precondition failure means the graded
layers never execute and nothing is measured, which is a stronger consequence
than any level within the scale can express.

`AP-Model-QC` `docs/model_running_jobs.md` section 4 covers reading a graded report,
including the reproduction attachment a provider ticket is written from.

### 5.4 When you only want to know what failed

Skip Allure. The JUnit XML answers that, and every CI tool and IDE reads it:

```
python -m cmn.junit_outcomes reports/junit_mqc_unit.xml
```

It takes several reports, so a whole gate sequence reads in one command:

```
python -m cmn.junit_outcomes reports/junit_mqc_unit.xml reports/junit_mqc_system.xml
```

**A failure and an error are listed apart**, because they implicate different
code: a failing graded case is a finding about the model, and a case that
errored measured nothing and implicates the harness or the corpus. That is the
division section 7.3 of `cmn_verdict_and_cli.md` rests the exit codes on. An
absent report refuses with exit 4 rather than printing no failures, since a leg
that wrote nothing is not a clean leg.

**The lister used to be an inline program in this section**, which nothing
linted and no case could reach, and it read only `failure` elements, so a gate
whose cases broke printed nothing and read as clean.

**Use Allure when the question is why**, and JUnit when the question is which.

---

### 5.5 Before you push a workflow change

```
actionlint
```

No arguments, from the repository root, under a second. **It runs `shellcheck`
over every `run:` block**, which is the half the precondition suite cannot
reach: those cases read what a step names and have no opinion on the shell it
writes.

The `lint` job runs the same tool on Ubuntu and **blocks every job behind it**,
so a finding there costs a full cycle: the unit, system and publish jobs skip,
and the push measures nothing. Design `harness_ci_pipeline.md` section 10.1.

---

## 6. When Something Refuses

| Exit | Means | Do |
|---|---|---|
| 0 | Ran, and passed | Nothing |
| 1 | Ran, and a test failed | Read the artifact |
| 2 | An argument was wrong | Fix the dispatch inputs |
| **3** | **A precondition failed** | Below |
| 4 | Refused, no verdict computable | Check the ref exists |

**Exit 3 is the one worth understanding.** Preconditions sit above the priority
scale rather than at the top of it. A precondition failure means the graded
layers never executed, the run measured nothing, and no result it produced says
anything about any model.

That is a stronger consequence than a P0 failure, which fails a run that did
measure something.


### 6.1 A skip is not a failure, and the code says where to look first

Every `QC_HARNESS_*` code is a **skip**, never a red case. That is the rule and
it is load-bearing: no measurement was produced, so recording it as a failure
would assert something about a model nobody asked.

**A failed HTTP call names no party.** It could be the harness, the model or
its provider, a proxy or an edge, and the status alone does not say which.
**Read the provider's message**, which the skip reason and the wire record
carry (`tier2_execution.md` section 7.15.6), and the request identifier, which
the provider can trace.

**A candidate failure that repeats ends the job**: the same code on three
consecutive cases, or five consecutive failures of any code. Every case after
it skips naming that failure, the job exits 3, and the job's summary leads with
the failure, which is where you start (`tier2_execution.md` section 8.3.4).

**A stopped judge ends the job too.** The cases with no rubric could still
run, but the judged ones are already skips, so the run is a known failure and
each further case only costs. Everything after the stop skips, the job exits 3,
and the summary leads with the judge's failure. Rerun against another judge,
or once this one answers again.

**This table is where an investigation starts**, not its conclusion:

| Code | Look first at | Retried | What to do |
|---|---|---|---|
| `QC_HARNESS_REQUEST_REJECTED` | The provider's message, then the request as composed | No | The provider rejected the request. **Anthropic sends an empty credit balance as this**, so read the message before the corpus or the adapter |
| `QC_HARNESS_AUTH_ERROR` | The credential | No | The credential is missing, wrong or lacks the grant |
| `QC_HARNESS_VERSION_UNAVAILABLE` | The model name | No | The configured model is not callable. **See below** |
| `QC_HARNESS_RATE_LIMIT` | The provider's message | Yes | You asked too often, or the quota is spent. **See below** |
| `QC_HARNESS_PROVIDER_UNAVAILABLE` | The provider's status page, then the edge | Yes | The service said it is busy. Wait |
| `QC_HARNESS_GATEWAY_FAILURE` | **The path** | Yes | A proxy, CDN or egress rule failed, which may not be the provider |
| `QC_HARNESS_ENGINE_UNREACHABLE` | **The path** | No | A redirect or connection failure. Check proxy, DNS, VPN |
| `QC_HARNESS_ARTIFACT_MISSING` | Ours | No | A file the case reads is absent or unreadable; the message names its kind and path. A `recording` or `judgement`: record it, or run live. `QC_HARNESS_FIXTURE_MISSING` until 2026-11-17 |
| `QC_HARNESS_FIXTURE_STALE` | Ours | No | The question or a setting moved. Re-record. A model change alone replays and warns, section 6.6 |
| `QC_HARNESS_DEPENDENCY_UNMET` | The model's, one layer up | No | A prerequisite at the same or a higher priority failed or was skipped. Fix that one first |

**The last three rows of the path group are worth separating in your head.** A
gateway failure and an unreachable engine both mean you are not talking to the
engine you addressed, and neither is the provider having a bad day. A corporate
proxy answering with a login page produces one of them, and waiting will not
help.

#### 6.1.1 The level tells you what to act on

Added 2026-09-26. The table above lists codes; **the levels below are why it is
shaped that way**, and a remedy always acts at one level:

| Level | What you change | Codes |
|---|---|---|
| Request | The request as composed, or what the provider's message names, an empty credit balance among them | `QC_HARNESS_REQUEST_REJECTED` |
| Connection | The socket. The harness already reconnects per retry | (transport, before a status) |
| Path | Proxy, DNS, egress, endpoint | `QC_HARNESS_GATEWAY_FAILURE`, `QC_HARNESS_ENGINE_UNREACHABLE` |
| Service | Nothing. Wait | `QC_HARNESS_PROVIDER_UNAVAILABLE` |
| Environmental | The account, the credential, the configuration | `QC_HARNESS_RATE_LIMIT`, `QC_HARNESS_AUTH_ERROR`, `QC_HARNESS_VERSION_UNAVAILABLE` |

**Reading the level first saves acting on the wrong thing.** A rate limit and a
wedged socket both stop a request and share nothing else: one is answered by
waiting or raising a tier, the other by discarding a socket. The harness already
opens a fresh connection for every retry attempt, so **if you are still seeing
failures after retries, the level is not the connection.**

### 6.2 Reading a rate limit, which has three meanings

`QC_HARNESS_RATE_LIMIT` is a `429`, and a provider uses that one status for a
per-minute rate, an exhausted allowance for the day or month, and an account with
no credit. **They read identically at the status, and only the first clears while
you wait.**

| What you see | Likely | Remedy |
|---|---|---|
| Some pass, others skip, spread through the run | A per-minute rate | Widen `spacing_sec` |
| Early cases pass, then everything skips | The plan quota is spent | Wait for the reset |
| **Nothing has ever passed on this engine** | **No credit on the account** | Add credit |

**Read the provider's message; it distinguishes them and the remedies do not
overlap.** Widening the pace against a spent quota achieves nothing, and this
project proved that in one run: 4.0s to 6.0s produced zero additional
observations.

**An authenticated key is not a funded one.** A credential can list every model
a vendor offers and call none of them, and a subscription to the vendor's
consumer product funds nothing on its API.

#### The harness now reads the message, because the message is structured

**An earlier version of this section said distinguishing the two would mean
parsing a provider's prose, and declined to.** That was wrong about the shape of
the data. The period is not in prose; it is in the quota identifier, which names
it:

```
quotaId    : GenerateRequestsPerDayPerProjectPerModel-FreeTier
quotaValue : 20
retryDelay : 52s
```

So the adapter reads it, and **a spent quota period ends the job at the first
case that meets it**, since every later request would be refused until the
reset. The skip carries `QC_HARNESS_RATE_LIMIT`, the job's summary names it,
and the run exits 3 (`tier2_execution.md` sections 8.3.4 and 8.6.4).

**Ignore `retryDelay` when the period is a day.** The 52 seconds above sits
beside a quota that resets once daily. Nothing in the harness reads that field,
and nothing should: honouring it would retry until the day turned.

**The SDK retries a per-minute rate, and the harness does not.** The openai and
anthropic clients retry a `429` twice by default and the Gen AI client is built
to make three attempts, so a case skipping on `QC_HARNESS_RATE_LIMIT` already
went three times. The count each case reports is read from the wire attempts,
so the SDK's retries are in it (`tier2_execution.md` section 8.5.8). An adapter
that cannot name the period leaves the job running.

#### What the free tier actually allows

Measured 2026-09-26 against Gemini:

| | |
|---|---|
| Allowance | **20 requests per day, per model** |
| Three observations per case (A4.1) | ~6 cases per day |
| The security family, 21 cases | 63 requests, so **four days** |

**A recording run that stops making progress is usually this and not a bug.**
`--fill-gaps` is what makes it resumable: each day's run adds what is missing and
leaves what is already recorded alone.

**An authenticated key is not a funded one, and a paid tier removes all of
this.**

### 6.3 A model that is listed and not callable

`QC_HARNESS_VERSION_UNAVAILABLE` is a `404`, and the most confusing cause is a
model the provider **still lists** and no longer serves. `models.list()`
returning a name is not a promise that `generateContent` will accept it: a
model retired for new users appears in one and fails in the other.

The provider's 404 body usually names the replacement. Re-pointing the roster
is a **version change**, so pin the replacement rather than reaching for a
`-latest` alias: the resolved identifier is recorded so a later score change
stays interpretable, and an alias moving under a recorded baseline defeats
that.

### 6.4 A slow or failed run, read with one command

`execution/run_diagnostics_cli.py` reads what a run recorded and prints it, so nobody
opens report JSON by hand. It ships with the harness, so it runs wherever the
harness is installed, and it needs no provider key and no assistant. Design:
`tier2_execution.md` section 7.15.11.

| You want to know | Run |
|---|---|
| How a CI run went, per engine and role | `python -m execution.run_diagnostics_cli summary --run-id 47345999012` |
| Why each failed request failed | `python -m execution.run_diagnostics_cli failures --run-id 47345999012` |
| What changed since the last run that passed | `python -m execution.run_diagnostics_cli compare --run-id 47345999012` |
| The same, on artifacts you already downloaded | `--reports results/` in place of `--run-id` |
| How long recorded replies took, and how much they thought | `summary --recordings <replay directory>` |
| The same, as the recordings stood at a commit | `summary --recordings <replay directory> --ref <commit>` |

**Fetching a run uses `gh` and your own GitHub login.** `--repo owner/name`
names the repository when you are not inside a checkout of it. A `gh`
failure exits 2 with `QC_HARNESS_DEPENDENCY_UNMET` and what GitHub said; it
is GitHub's answer and says nothing about the run.

**`compare` with `--run-id` and no baseline compares with the last run of the
same workflow that passed** and says which run it picked. Name another with
`--baseline-run-id`, or a local one with `--baseline-reports`,
`--baseline-timings` or `--baseline-recordings` with `--baseline-ref`. A
case whose slowest reply grew past 1.5 times is listed as slowed;
`--slower-than` changes the factor.

**`--ref` reads a commit without checking it out.** The recordings are
extracted to a temporary directory and removed, so your branch and any
uncommitted change are untouched.

#### Reading `failures`

Each failed attempt prints its case, observation, role, engine, model,
attempt, code and status, the provider's message, and the time it took
against the timeout the roster gives that role:

```
MQC_EVL_EVAL_134500_case observation 0 judge gemini gemini-4-carbon attempt 0: QC_HARNESS_GATEWAY_FAILURE, status 504
  elapsed 600.4 s of 600.0 s timeout
  TIMEOUT REACHED: the provider ended the request at the deadline sent with it
  provider: {"error": {"code": 504, "message": "Deadline expired before operation could complete."}}
```

| You see | It means | Look at |
|---|---|---|
| `TIMEOUT REACHED: the provider ended the request at the deadline sent with it` | gemini stopped at the deadline the harness sent, which is the roster's timeout. The model was still working | `summary` for that model's thinking tokens and durations; the slowest cases are where the time went |
| `TIMEOUT REACHED: the client stopped waiting` | The harness's own client gave up at the roster's timeout | The same; `compare` says whether the model got slower |
| Elapsed far below the timeout, with a 5xx | The provider or a gateway failed fast | Section 6.1; the provider's message and request identifier |
| A `429` | Section 6.2 | The provider's message |

**A failed candidate request is printed with a reproduction**: the request,
a Python call through the vendor's SDK, and a `curl` for bash and PowerShell
where the engine's recording is the wire body. Each carries `<key>` where you
paste your own. A judge request has none, the report holding only its prompt.

**`--format json` prints the same figures as one JSON document**, for a
script or whichever assistant you use. `--engine` and `--role` narrow any
mode to one engine or role.

**A key is never printed.** A value matching a credential variable in your
environment or shaped as an issued key is replaced with `[REDACTED]`, and the
command exits 3: a key in an artifact is a defect to report, whatever else
the output says.

**A case whose every request failed is listed too**, with the request as it
was sent, redacted, so it can be compared against the provider's current API
reference.

### 6.5 A 504 is sent once more, with a longer deadline

**The harness retries one status, and the SDK every other.** A `504` is sent
once more on a new connection, with the engine's roster timeout plus a step of
60 seconds, for the candidate and for the judge. A `502`, a client timeout and
everything else are sent once by the harness and retried by the SDK only
(`tier2_execution.md` section 8.5.8).

| You see | It means |
|---|---|
| `attempts` 2 and a measured case | The first attempt was answered `504`, and the retry at the longer deadline answered |
| `attempts` 2 and a `QC_HARNESS_GATEWAY_FAILURE` skip | Both were answered `504`. The second wire attempt's `timeout_ms` shows the longer deadline |
| `attempts` 1 and a `QC_HARNESS_GATEWAY_FAILURE` skip | A `502`, which is never retried by the harness |
| The job ended on `QC_HARNESS_GATEWAY_FAILURE`, six repeats | Six harness attempts in a row answered `504`, three cases, for one role. The candidate and the judge count apart |

**The step is a run flag.** A model that needs longer than its roster timeout
on most cases wants its `timeout_ms` raised in `config/engines.yaml`; the step
is for the occasional slow answer.

```
pytest -m "evaluator or tool or sec" --engine gemini --mode live --gateway-timeout-retry-sec 120
```

The line runs unchanged in bash and PowerShell.

### 6.6 A replay names the models it replayed, and warns when one differs

**A replay ignores which model the roster names.** A recording or judgement
whose request differs from today's only in its model replays, so a roster
change no longer turns the gates red. Anything else that moved, a prompt, a
rubric, a setting, still reads `QC_HARNESS_FIXTURE_STALE`
(`tier2_execution.md` section 7.16).

**Every replay run closes with the models it replayed**, one line per role,
and a warning for each model that differs from the one the run names:

```
replayed candidate recordings: gemini-4-carbon (177)
replayed judgements: gemini-4-argon (177)
WARNING replayed 177 judgements made by gemini-4-argon; this run names gemini-4-carbon
```

| You see | It means | What to do |
|---|---|---|
| Lines and no warning | Everything replayed was made by the models the run names | Nothing |
| A warning on candidate recordings | The gate checked the harness and the cases against the previous model's answers. **The current model is not measured** | A regression run measures it, live |
| A warning on judgements | The judge model changed and the judgements are the previous judge's | Calibrate the new judge first; a regression run is refused until its calibration record covers it |

**A warning never changes the outcome.** The replay measured what it exists to
measure; the warning says what it did not.

**A unit run prints none of these lines.** Unit cases replay synthetic
fixtures of their own, and those are dropped after each case, so the lines
appear on system and graded replay runs only.

**A live run still treats another model's recording as a gap.** `--fill-gaps`
sends it again, and recording an observation retires its siblings recorded by
another model, so a regression run never mixes two models' answers.

### 6.7 A run states the timeout in force at its start and its request durations at its close

**A consumer's graded run opens with one line per role**, printed once
collection finishes (`tier2_execution.md` section 7.15.12):

```
candidate: openai gpt-6-astra, live, timeout 120.0 s
judge: gemini gemini-4-carbon, live, timeout 600.0 s
```

A replayed role reads `replay, no request sent`. A preconditions-only run
prints neither line, and nor do the harness's own runs, which name no engine.

**Every run closes with the durations of the requests it sent**, after the
counts (section 7.15.13):

```
candidate requests: 96, median 12.4 s, mean 15.1 s, p95 41.0 s, max 118.2 s, 1 at or over its timeout
judge requests: none
```

| You see | It means | What to do |
|---|---|---|
| `none` on both | Nothing was sent: a replay, or a unit run | Nothing |
| `0 at or over its timeout` | Every attempt finished inside its deadline | Nothing |
| A count at or over the timeout | That many attempts ran to their deadline, failed or not | Read them with `run_diagnostics_cli`; if the role keeps reaching it, re-derive its timeout (section 7.15.10) |
| A p95 close to the timeout | The role's requests run near the deadline | The same, before attempts start failing |

Failed attempts are counted at the time they took, so a cut-off attempt shows
in p95 and max. A unit case's attempts are dropped after it.

---

## 7. Running It Locally

```
pytest -m unit
pytest -m system --mode replay
pytest --tests 112399
pylint ingestion/ execution/ evaluation/ cmn/ tests/ tools/ conftest.py --rcfile=.pylintrc
```

Preconditions need no credentials and no network, so they run anywhere. **Gate
1 is blocking for every later gate**, so run pylint before you push rather than
after CI tells you.

A local run yields no verdict, for the same reason a dispatched debug run does
not. Run whatever subset you like.

### 7.1 Selecting what to run

**`-k` is not the way to run one case here, and it was what this section
said.** It is pytest's own substring filter, so it has two properties the
harness selectors were built to remove.

| | `pytest -k 115005` | `pytest --tests 115005` |
|---|---|---|
| A name no case carries | Selects nothing, **exits 0** | Refuses the run, naming the entry |
| The run's verdict | **None.** A selector pytest owns makes the selection mode `manual` (`cmn_verdict_and_cli.md` section 7.1.4) | Kept |
| Several cases | A substring expression | `--tests 115005,115006`, or `--tests-file` for a list in a file |

**The silent-success half is the one that costs.** A mistyped identifier
reports a green run of nothing, which is the class V6 exists to catch, and the
reader has no way to tell it from a case that passed.

**This section demonstrated it.** The command it gave was `pytest -k 11141`,
and no identifier beginning `1114` exists in either repository. Run today it
reports `965 deselected, 0 selected` and exits 0, so the runbook's own
example for running one case ran none and said nothing was wrong. Found
2026-10-22 by reading the selectors against the documents that name them.

**`-k` is still right for a sweep**, where a substring across many names is
what you mean. It is wrong for naming a case you already know.

#### 7.1.1 The selectors this repository can use

**The harness owns no corpus**, so it has no graded cases and no bands. These
are the selectors that mean something against its own suite.

| Selector | Selects | Resolves through |
|---|---|---|
| `--tests <ID>[,<ID>]` | Cases by identifier or name. An entry naming no collected test **refuses the run** | The collected suite |
| `--tests-file <PATH>` | The same, one per line. An entry naming no collected test is **a skip** and the rest run | The collected suite |
| `--module <TOKEN>[,<TOKEN>]` | Cases whose identifier carries the module token, from `ING`, `EXE`, `EVL`, `CMN` and `CAS` | The collected suite |
| `-m <EXPRESSION>` | A marker expression, which is how the layers are selected | pytest |

**`--tests` refuses and `--tests-file` skips, and the difference is
deliberate.** A flag typed by hand is a short list somebody just wrote, so a
bad entry is a typo worth stopping for. A file is usually generated, often by
a previous run, and one stale entry in two hundred should not refuse the other
hundred and ninety-nine (`cmn_verdict_and_cli.md` section 7.8.3).

**The remaining selectors need a corpus**, so they belong to a consumer and
are documented in `AP-Model-QC` `docs/model_running_jobs.md` section 8.1.1:
`--priority`, `--family`, `--requirement` and `--tag`.

### 7.2 Where the keys come from: in CI, and on your own machine

**Most of this runbook needs no key.** pylint, `pytest -m unit`, a replay run
and `execution.run_diagnostics_cli` read no provider key. A key is needed only
for a live run, one dispatching to an engine or a judge. The keys arrive from
one of two places, depending on where the run happens, and **`.env` is never
in a repository**: both `.gitignore` files exclude it and git tracks none.

| | A run in GitHub Actions | A run on your own machine |
|---|---|---|
| Where the keys live | The GitHub Environment named `live`, set under Settings, Environments | A `.env` file you create in the repository root, or variables exported in your shell |
| Who can read them | Only a job naming that environment | Your shell and the processes it starts |
| `.env` | **Never read.** `CI` or `GITHUB_ACTIONS` being set turns the loader off | Read once, at configuration, before any case |
| A key set in both places | Not possible | **The exported variable wins.** The file never overwrites one |
| Committed | Never | Never |

Design: `cmn_verdict_and_cli.md` section 10.34.

#### 7.2.1 From the repository, in GitHub Actions

Keys go in the `live` environment, one secret per variable named in
`.env.example`: `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
`XAI_API_KEY`. In this repository `debug-failures-on-demand.yml` and
`diagnose-on-demand.yml` name it; `gate-on-change.yml` names no credential
environment and references no secret, being the workflow a pull request
triggers.

```
gh secret set GEMINI_API_KEY --env live
gh workflow run diagnose-on-demand.yml --ref main --field mode=replay
gh run watch
```

**`gh secret set` reads the value from its prompt**, so it never sits in
your shell history or in a file. Run it inside the checkout, where `gh` knows
the repository. The run diagnostics command needs no key at
all, only your GitHub login:

```
python -m execution.run_diagnostics_cli summary --run-id 47345999012
```

#### 7.2.2 From the command line, on your own machine

Copy `.env.example` to `.env` in the repository root and fill in the keys for
the engines you will run live.

```
cp .env.example .env                 # bash
Copy-Item .env.example .env          # PowerShell
```

Then run as you would anywhere else; the file is read at configuration:

```
pytest --tests 112399
pytest -m system --mode replay
python -m execution.run_diagnostics_cli failures --reports results/
```

**Or export the variable for the session instead**, which leaves no file at
all:

```
export GEMINI_API_KEY=<key>          # bash
$env:GEMINI_API_KEY = "<key>"        # PowerShell
```

**What the log says, and what it never says.** A loaded file logs the names it
supplied, never a value. A line that is not `NAME=VALUE` is skipped with its
line number and a warning, never its text. A credential-shaped name no engine
reads, a typo such as `GEMNI_API_KEY`, is reported by name so a key that did
not load is found before an authentication failure far away.

**Never copy `.env` anywhere tracked**, into a fixture, a design document or
`CLAUDE_LOG.md`. A key in a published artifact makes
`execution.run_diagnostics_cli` exit 3 (section 6.4).


## 8. Connections, And When To Hold One Open

**You almost certainly do not need this flag.** It is documented so that a run
which needs it can find it, not because a normal run should think about it.

By default each case opens its provider connection and releases it once the
response is captured, so a wedged socket or a provider session gone strange is
scoped to the one case that met it and reports as a single
`QC_HARNESS_*` skip. Shared, the same event would be inherited by every case
that followed.

```
pytest -m sec --engine gemini                      # released per case, the default
pytest -m sec --engine gemini --keep-connection    # held open for reuse
```

**The cost of the default is small because the run is already waiting.** A
handshake is roughly 0.1s against the 4.0s spacing `config/engines.yaml`
configures for `gemini`, which exists because the free tier requires it.

**Reach for `--keep-connection` when that stops being true**, which today means
a provider needing no pacing, or a suite large enough that handshakes stop
being noise. Measure before assuming: the flag trades away per-case isolation,
and a run that keeps a connection and then reports a cluster of unexplained
failures has bought a harder debugging problem than it saved.

It changes no measurement, so it does not cost the run its verdict the way a
selection flag does.

**The judge never shares the candidate's connection, whatever this flag says.**
It dispatches through its own adapter with its own pacing, which is not
configurable and is not meant to be: the two would otherwise spend one
free-tier quota from two uncounted directions.


## 9. Adding An Engine, Or A Second Judge

### 9.1 An engine on a protocol somebody already serves

xAI (Grok), DeepSeek, Mistral, Groq, Together, OpenRouter and Ollama all serve
the **Chat Completions** shape. For any of them, the whole engine is four
values:

```
# execution/adapters/deepseek.py
class DeepSeekAdapter(OpenAICompatibleAdapter):
    ENGINE_NAME = "deepseek"
    DEFAULT_MODEL = "deepseek-chat"
    BASE_URL = "https://api.deepseek.com/v1"
    API_KEY_ENV = "DEEPSEEK_API_KEY"
```

Then three one-line edits:

| File | Add |
|---|---|
| `execution/adapters/registry.py` | the import and `register_adapter(DeepSeekAdapter)` |
| `tests/execution/provider_doubles.py` | a `ADAPTER_DOUBLES` entry reusing the OpenAI builders |
| `config/engines.yaml` | a roster entry with its `spacing_sec` |

**That is all.** No request composition, no normalization, no error mapping and
no judging: those belong to the protocol. The conformance battery enrols the
engine automatically and will fail loudly if anything is missing, which is how
you find out rather than by reading this list carefully.

**`BASE_URL` is the only field that routes a request.** Omit it and the engine
reaches OpenAI holding your key for somebody else, which surfaces as an
authentication error naming the wrong vendor and sends you to the wrong
dashboard. `MQC_EXE_UNI_113014` guards it.

**The credential is a variable name, never a value.** `API_KEY_ENV` says where
to look; nothing reads it until a client is constructed, and no configuration
file ever holds a secret.

### 9.2 An engine on a protocol nobody serves yet

Write a full adapter against `ProviderAdapter`, as `gemini.py` and `claude.py`
do. You owe the seven interface methods plus `compose_judgement` and
`parse_judgement` **if you declare `structured_output`**. Declaring it and not
implementing it is refused by `MQC_EXE_UNI_113116`; declaring it false is
allowed and costs the engine only the judge role.

If a second engine ever arrives on your new protocol, lift the shared part out
the way `openai_protocol.py` was lifted, rather than copying the module.

### 9.3 Which engines can judge

```
python -m execution.adapters.registry --role judge
```

Derived from the registry and the declared capability, never from a list. An
engine you add arrives in both roles or in neither. Without `--role` it lists
the candidates, and an unregistered role refuses with exit 4 rather than
printing an empty list, which would read as no engine being able to judge.

### 9.4 There is one judge

**A judge panel was designed and withdrawn on 2026-09-26.** Several judges
scoring one observation needs a rule for which of them is right, and that rule
is a judge over the judges: the regress the harness
`harness_phase0_project_ambiguities.md` A3.2 records. One judge grades a run,
named by `--judge-engine` or the configured default, and nothing here scores
the same observation twice.

**To compare judges, run twice.** The same recordings replayed with a live
judge on each engine in turn give two sets of judgements against identical
responses, which is the comparison a panel would have made, made deliberately.

