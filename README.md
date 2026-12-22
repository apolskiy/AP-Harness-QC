<!--
SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
SPDX-License-Identifier: Apache-2.0
-->
# AP-Harness-QC

**The harness.** An automated evaluation harness for foundation models: it
ingests hand-authored evaluation cases, dispatches them to provider endpoints,
judges the responses with deterministic assertions alongside an LLM-as-a-Judge
pass, and produces a verdict with a durable per-test record.

The evaluation cases it runs live in
[AP-Model-QC](https://github.com/apolskiy/AP-Model-QC), which consumes this
repository as a pinned dependency.

## Status

**Phase 3, and iterating.** All four modules implemented, eight CI workflows
written. The design is a specification rather than a description of what
exists: section 12 of `docs/design/tier1_ingestion.md` and the deferral tables
beside it carry what is specified and not yet built.

| Piece | State |
|---|---|
| `ingestion/`, `execution/`, `evaluation/`, `cmn/` | Implemented |
| Instrument suite (`UNI`, `SYS`): tests **of this harness** | **1333 test cases, all passing**, each executed once per run. Nothing here measures a model |
| Mutation audit (`MUT`): the suite's own coverage | **4 audits**, counted apart and run by hand. It measures neither the harness nor a model, so it is an internal tool rather than part of the suite, and it carries no priority band |
| Judge calibration (`CAL`): the judge against authored responses | A registered layer, ungraded and blocking. Each calibration sample is a written response, clean or carrying one or two stated mistakes, evaluated by the graded path unchanged: our checks must fail exactly the constraints it names, and the judge must clear every criterion of a clean sample and drop one below the threshold for a flawed one. A family with a disagreeing sample exits 3 with `QC_HARNESS_JUDGE_UNCALIBRATED`. The samples and cases live in the case repository and run only under `-m calibration` with a live judge. Such a session given `--record-calibration` writes a calibration record of its judge; a live-judged session given `--calibration-record` judges only while that record names the judge's served model and the current samples, and otherwise skips every judged case before calling the judge |
| Gate 1, pylint at `fail-under=10.0` | **10.00/10** |
| CI workflows | Eight, written and linted |
| Requirements traced | 489, none uncovered, none untraced |
| Numbered steps | Seven per observation, each an action and a verification, in the JUnit `<failure>` and `<system-out>` and in Allure |
| Dependents of a failure | **Skipped**, carrying `QC_HARNESS_DEPENDENCY_UNMET`. An **inquest**, opened by a gap-filling live run, dispatches them instead, records the response and returns `unattributed`, counted in no denominator |
| Quarantine | An entry in force holds its case out of the run, so it saves the run's cost and never buys a pass. An entry is made, extended and removed explicitly, and carries a ticket; on expiry, or on a model change unless the entry says otherwise, the case runs again |
| Specified and not yet built | Recorded as deferrals, not as silence |

### Models and judge

**Each engine runs its provider's flagship**, confirmed against the provider's
model list before every live run outside CI, and the judge follows the same
rule. Last confirmed 2026-11-05, when one candidate call and one judgement call
on each new model went through the adapters.

| Engine | Default model, `config/engines.yaml` | Previously |
|---|---|---|
| openai | `gpt-6-astra`, over the Responses API since 2026-11-06 | `gpt-4.1` over Chat Completions, to 2026-11-05 |
| claude | `claude-opus-5-6` | `claude-opus-5-5`, to 2026-12-22 |
| gemini | `gemini-4-carbon` | `gemini-4-argon`, to 2026-12-02; `gemini-3.8-flash`, to 2026-11-05 |
| grok | `grok-4.7` | Unchanged |
| **Judge** | **gemini, `gemini-4-carbon`** | `gemini-4-argon`, to 2026-12-02; `gemini-3.8-flash`, to 2026-11-05 |

Any rostered engine declaring structured output may judge instead, through
`--judge-engine`, and it judges with its own default model above.
`config/pricing.yaml` prices every model in the table.

Every case is inventoried in a design document before it is implemented, traced
in `docs/testing/rtm_harness.csv`, and checked in both directions by
`MQC_CMN_UNI_112303`, `112305`, `112306`, `112226` and `112313`. That order is
enforced mechanically rather than by intention.

## What A Green Suite Here Means, And What It Does Not

**Every test in this repository is a test of the instrument.** A green run says
the harness dispatches, judges, records and reports correctly. What this means is that
the harness is ready for model testing and can be used as the default harness to run regression tests.
**It says nothing whatsoever about any model.**

| Layer | Defined in | Subject | A failure is |
|---|---|---|---|
| `UNI` | here | this harness's own modules, in isolation | **not a model finding** |
| `SYS` | here | this harness end to end, over recorded transcripts | **not a model finding** |
| `EVAL`, `TOOL`, `SEC` | [AP-Model-QC](https://github.com/apolskiy/AP-Model-QC) | a vendor's model against graded cases | **a finding about that model** |

**This repository defines no graded case, and `MQC_CMN_UNI_112327` enforces
that.** It reads which layers are graded from the layer registry rather than
naming them, so the rule covers a graded layer added later. Where a case here
carries `layer="EVAL"`, it is a fabricated observation exercising the machinery
that handles graded results — the plumbing is tested with synthetic data and
never with a provider.

**That separation is the reason there are two repositories.** A finding about a
model is only worth filing if the instrument that produced the finding is known to
be working correctly. Establishing that harness is working correctly is the job
of the tests in this repository. Harness CI jobs being green is a precondition for
execution of regression tests against the models, not a result alongside them.

**The model tests and results live in the other repository**, where four gates are
expected to be red because they found something. Its README states how many
cases run against each model and what each red means.

## Running It

```bash
python -m pip install --editable ".[dev]"
pytest -m unit
```

**No credentials are required.** `--mode` defaults to `replay`, so an
unconfigured clone cannot spend quota or emit an unmarked live result. See
`.env.example` for what each key unlocks; only `GEMINI_API_KEY` is provisioned
in v1, and only the live schedule needs it.

**To dispatch a debug, diagnostic or regression run, read
`docs/harness_running_jobs.md` instead.** It is the whole operating procedure and it
requires no design reading: which of the three workflows, which inputs, what
comes back, and what each exit code means.

## Consuming It From A Case Repository

The harness reference is an **input**, which is the point of the split:

```bash
python -m pip install "ap-harness-qc @ git+https://github.com/apolskiy/AP-Harness-QC@main"
```

Swap `@main` for a tag, a stabilization branch or a commit. A regression is then
attributed by holding one side fixed and moving the other, rather than by
reverting a shared tree.

## What It Does

| Concern | Approach |
|---|---|
| Ingestion | Hand-authored YAML and CSV, validated into frozen typed records with strict referential integrity |
| Execution | One request per case across modular provider adapters. Tool calls are captured, never executed |
| Evaluation | Programmatic assertions gate the outcome; a rubric scores quality within it |
| Security | Candidate output is isolated from judge instructions by construction, and injection resistance is itself graded |
| Verdict | A pure function of observations, recomputable from stored artifacts |
| Cost | Runs on a free tier by design, so harness and cases can be iterated freely |

Results are published as standard CI artifacts, JUnit XML and Allure, for
read-only downstream consumption. This repository depends on no consumer and
names none.

**The report is published, and it is where readiness is read from.** A push to
the default branch renders the Allure report from the results the gates
uploaded and publishes it to this repository's GitHub Pages site, carrying the
trend from the previous one. JUnit answers which case failed; the report
answers whether the instrument is sound, grouped by capability and severity.

**To download a run's raw results and open them yourself**, `docs/harness_running_jobs.md` section 5 has the artifact names, the `gh run download` line and the Allure commands, verified against Allure 2.41.0.

## Repository Layout

`DESIGN.md` section 2.1 holds the full tree with a line per file. In short:

| Path | Holds |
|---|---|
| `ingestion/`, `execution/`, `evaluation/`, `cmn/` | The four modules, one per architectural boundary |
| `tests/` | Mirrors the module tree; test layer is a pytest marker, not a directory |
| `docs/design/`, `docs/testing/` | Specifications, the harness test plan, traceability |
| `config/` | Engine roster, declared capability gaps, quarantine. Never a credential |
| `tools/` | Generators and maintenance scripts, never harness code |
| `.github/workflows/` | Eight workflows, named `<verb>[-<subject>]-<cadence>.yml` |

## Known Constraints

Evaluation is English-only, and the constraint is structural rather than
cosmetic: the sentence, capitalization and word-count checks are parsers with
English assumptions. Recorded as B11.

macOS is not claimed. CI verifies Ubuntu and Windows; the two risk axes are each
covered individually and only their combination is untested. Recorded as A18.

The rubric scale is five points with three anchors. Levels 1, 3 and 5 each
carry an anchor and an exemplar; **2 and 4 are defined to the judge in the
instruction text rather than anchored**, because the anchors are rendered into
that instruction and changing them invalidates every recorded judgement for the
rule. A criterion may carry all five where the distinction earns the re-judge.
A deliberate decision, not an omission: `DESIGN.md` section 5.

Quarantine is implemented and not in use: no engine carries a quarantine
file, so every case runs. Its 21-day window assumes evaluations run weekly.
The case repository evaluates each engine monthly, because weekly live runs
cost more than a demonstration justifies, so an entry quarantined there would
expire before the next scheduled run. Recorded in `cmn_verdict_and_cli.md`
section 4.6.2.

## Where To Start

Read in this order. Each step assumes the one before it.

1. **`README.md`** (this file) states what the repository is.
2. **`DESIGN.md`** gives the architecture, a map of every design document, and
   the decisions that shape the rest.
3. **`docs/design/`** holds the specifications themselves.

`CHANGELOG.md` records release history. `CLAUDE_LOG.md` is the running record of
decisions and the reasoning behind them.

## Licence

Apache 2.0, with a `NOTICE` file. The case repository is MIT: the patent grant
matters for a tool others depend on, and the cases are material people copy and
adapt. Every Python file carries an SPDX header, enforced by
`MQC_CMN_UNI_112502`.
