<!--
SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
SPDX-License-Identifier: Apache-2.0
-->
# CMN: Verdict Computation, CLI and Configuration, Design

> **Parent:** `DESIGN.md` section 3.2. Read the normative references in section 3.1 first.
> **Status:** Implemented. A **living specification**: where implementation improves on it, it is amended in the same change as the code.
> **Subject:** the **harness**. This module decides every run's outcome, so an error here misreports every result the project produces.
> **Authority:** decisions trace to `harness_phase0_project_ambiguities.md` and `harness_test_taxonomy.md` §7.
> **Phase 1:** discharged by the project-level Phase 0. This module raised no fresh ambiguity beyond the decisions already recorded there.
> **Contract:** per A12 this is a specification implementation is evaluated against. Where it is silent, the implementation must ask rather than choose.

---

## 1. Why This Module Exists Before The Others

`CMN` computes the verdict. Every other tier produces observations; this one decides what they mean.

That makes it the **only module whose defects are invisible in its own output**. A broken loader raises; a broken adapter times out; a broken verdict computer returns `green` and is believed. A suite that reports success incorrectly is worse than one that fails, because nothing prompts anyone to look.

It is also the **most testable component in the system**: the verdict is a pure function of an observation set, so every rule and every boundary is exercisable with synthetic data and no network, no engine and no quota.

---

## 2. Scope

**In scope:** CLI argument parsing, configuration loading, verdict computation, result metadata emission, RTM integrity checks.

**Out of scope:** ingestion (Tier 1), dispatch (Tier 2), judging (Tier 3). `CMN` knows about outcomes, never about how they were produced.

---

## 3. The Observation Record

**Field definitions live in `harness_test_taxonomy.md` section 9, the single normative list.** This section states only what verdict computation does with them, so the two cannot drift as they previously had.

Verdict computation reads:

| Field | Used for |
|---|---|
| `layer` | Precondition or graded, and distribution exemption |
| `priority`, `priority_conditions` | The P0 and P1 gate, and demotion ordering |
| `outcome` | Pass rate and the priority gate |
| `skip_reason` | Three kinds of skip counted differently (section 4.4) |
| `gated` | An ungated artifact yields no verdict (section 7.1.1) |
| `effective_thresholds` | The standard applied, so a verdict is recomputable from stored artifacts |

The remaining fields are carried for the durable record and for diagnosis rather than for the verdict.

**Observations are assembled by the reporting hook**, not emitted by tiers. Tier 3 never receives `priority`, so it cannot produce a complete observation; the orchestrating test holds the case metadata and the hook merges it with the tier results. See `harness_extensibility_standard.md` section 2.1.

## 4. Verdict Computation

### 4.1 It is a pure function

`verdict(observations, config, as_of_date) -> Verdict`

No clock, no filesystem, no environment. **The evaluation date is injected, never read from the system clock**: quarantine expiry depends on it, and a function that calls `now()` cannot be tested at a boundary without manipulating the machine.

This is the property that makes every rule below exercisable with synthetic observation sets.

### 4.2 Preconditions gate everything

`UNI` and `SYS` are evaluated first and separately:

* **100% pass required, zero skips permitted.** A unit test has nothing external to block it, so a skip means something is broken.
* **On failure the graded layers are not executed.** Their observations do not exist, and the verdict reports `PRECONDITION_FAILED` rather than computing graded rules against an empty set.

### 4.3 Graded rules

Evaluated in full: **not short-circuited**. See §4.7.

| # | Rule | Verdict |
|---|---|---|
| V1 | Any P0 or P1 observation not passing | Red |
| V2 | Overall pass rate below 90% | Red |
| ~~V3~~ | ~~Total skips above 20%~~ | **Retired 2026-10-08**: `harness_test_taxonomy.md` section 7.4.1.0 |
| ~~V4~~ | ~~P0/P1 skips above 10%~~ | **Retired 2026-10-08**: `harness_test_taxonomy.md` section 7.4.1.0 |
| ~~V5~~ | ~~Any quarantine entry expired as of `as_of_date`, by model change or the 21-day window~~ | **Retired 2026-11-15**: expiry returns the case to selection (section 4.6.15) |
| V6 | Zero graded observations | Red: §4.5 |
| V7 | P0 share of the corpus above its ceiling | Red: §4.4 |
| V8 | P1 share above its ceiling | Red: §4.4 |
| V9 | Combined P0 and P1 share above its ceiling | Red: §4.4 |
| - | None of the above | Green |

**V7 to V9 were absent from this table until 2026-09-26 while living in the code**, and that omission had a consequence: sections 4.9.1 and 4.9.2 were written labelled `V6` and `V7`, numbers already taken. The soundness conditions those sections describe are **not verdict rules at all** and are no longer numbered as though they were — see §4.9.

### 4.4 Denominators and exclusions

Each metric uses a different denominator, and the distribution one is load-bearing (§4.2.2 of the taxonomy).

| Metric | Denominator | Excluded |
|---|---|---|
| Priority distribution | Unique (task × rubric) case definitions | `SEC` layer entirely |
| Pass rate (V2) | Executions, **including a skip the model caused** | A skip whose cause was ours or the network's, a dispensed quarantine entry, an unattributed result |
| Skip rate (**diagnostic only**) | Observations | `unsupported` pairs, `dependency` skips |

**What the pass-rate denominator changed to, 2026-10-08.** It excluded every quarantined case and every skip. It now excludes neither: a quarantined case and a cascaded skip did not pass, and a rate stated over what happened to run is the "selective passing rate" the band floor was corrected for the day before. The exclusions that remain are the three a declaration or an attribution earns, and `harness_test_taxonomy.md` section 7.4.1 holds the table.

**The skip rate is now a diagnostic rather than a gate**, since the two rules reading it are retired. It is still reported per (test x engine) pair, because a case that always skips on one engine and never on another is a defect or a capability gap rather than flakiness, and a global percentage buries it (`harness_test_taxonomy.md` section 7.4).

**Why dependency skips are excluded from the skip rate:** a foundational P0 failure cascades into many skips, and counting them in the skip diagnostic misdirects reading toward the environment when the run is already red from V1. **They are not excluded from the pass rate**, where they are exactly what they look like: cases that did not pass because something they rest on failed.

**Why unsupported pairs are excluded from both:** a declared capability gap is not a failure of anything, and it is the one exclusion carrying a written reason in configuration.

### 4.5 Empty and degenerate inputs

These are specified because they are where verdict computers are wrong in practice.

| Input | Verdict | Reason |
|---|---|---|
| Zero observations | **Red**, `NOTHING_MEASURED` | A run that measured nothing must never report green |
| Zero graded observations, preconditions passed | **Red**, `NOTHING_MEASURED` | Same |
| All graded cases quarantined | **Red**, `NOTHING_MEASURED` | Pass-rate denominator is zero; the suite verified nothing |
| All pairs unsupported | **Red**, `NOTHING_MEASURED` | Skip denominator is zero |
| Fewer than 30 graded case definitions | Distribution check reports counts and **returns no verdict**; other rules still apply | Below 30, one case moves the share by over 3% |

**No metric divides without first testing its denominator for zero.** A zero denominator means the question is unanswerable, which is never the same as the answer being "fine".

### 4.6 Quarantine

Revised 2026-10-02. An entry carries a case identifier, a reason, the date it
was quarantined, the model it was observed against, and an optional ticket
reference.

**Superseded 2026-11-15 where the bullets below disagree.** A quarantined case
is not selected and is in no denominator (section 4.6.14); an entry needs a
ticket, records the date its hold began, and lapses back into selection rather
than failing the run (section 4.6.15).

* **A quarantined case is not dispatched**, which is what it is for: a case
  already known to fail buys nothing by being asked again, and asking spends
  provider quota on a result somebody already holds (section 4.6.12).
* Quarantined cases **stay in the pass-rate denominator, counted as failures**
  (`harness_test_taxonomy.md` section 7.4.1), and are never deleted from the
  suite. Quarantine saves the cost of asking again, not the count of a failure
  already found.
* They are listed in the report.
* **An expired entry fails the run (V5).** Without expiry, quarantine becomes
  where failures go to be forgotten and the 90% floor stops meaning anything,
  because everything inconvenient has left the denominator.

#### 4.6.1 Why expiry exists here, and what it substitutes for

**Quarantine is not normally a place failures are forgotten, and expiry is not
normally needed.** In a project with a tracking system, a quarantined case is
linked to a ticket: the entry leaves quarantine when the bug is fixed, or stays
indefinitely on a recorded decision not to fix. **The ticket governs the
entry**, and if the problem returns the case catches it again, so nothing was
forgotten.

Two things remove that governor here:

| | Consequence |
|---|---|
| This demo runs no tracking system | Nothing outside the file decides when an entry should leave |
| **We neither test nor control the release of the models under test** | A fix is not ours to make or to observe, so "fixed" is not a state we can detect |

**Expiry is the workaround for both**, and naming it a workaround is the honest
description: it approximates a governor we do not have.

#### 4.6.2 The model is the trigger, and the calendar is the backstop

Section 4.1's premise is already stated for every comparison this project makes:
the model did not change. `mixed_model_engines` enforces it within a run.

**A quarantine entry is a comparison claim**: this case's failure is a known,
accepted finding about one model. **When the resolved model changes, the claim's
premise is gone** and the entry says nothing about what is now running. So the
primary trigger is not a date at all:

| Trigger | Fires when |
|---|---|
| **Model change** | The run's resolved model differs from the entry's `observed_model` |
| Time box | `as_of - quarantined_on >= 21 days` |

**The calendar is the backstop, not the rule.** It catches a model that does not
move while nobody looks at the entry again. The two together are the same pair
the live cadence already uses, weekly **or** the model updated, so quarantine
expiry and re-evaluation stay in step instead of running on unrelated clocks.

**Twenty-one days, and not a calendar month.** The scheduled cadence is weekly,
so 21 days is three scheduled runs of grace and still two if one is missed for
quota or a holiday. It is a multiple of seven, so expiry never drifts relative
to the run day; 30 is not, and an entry would lapse on a different weekday each
cycle. Twenty-eight would be the same argument with four runs of grace.

**Known limitation: the case repository evaluates monthly, not weekly.**
Weekly live runs cost more than a demonstration justifies, so each engine is
evaluated once a month. Against that cadence a 21-day entry expires before the
next scheduled run and buys no grace. Quarantine is not in use: no engine
carries a quarantine file, so the window governs nothing today. A deployment
that quarantines on a monthly cadence would set `quarantine_window_days` to
cover it.

**Expired at the window, not after it.** `as_of - quarantined_on >= 21` makes
day 21 the first failing day, so "valid for 21 days" reads literally. Named at
the boundary exactly, per `testing-standards.md` section 3.2, by `112012`,
which already owned this boundary when it was a fixed expiry date and now
parametrises days 19 through 22. **A second boundary case was inventoried for
this and withdrawn**: two cases making one claim is the shape section 10.10.1
records, and extending the case that owns the boundary is what that section
says to do instead.

**The model comes from the run's own observations, which is what keeps
`verdict()` pure.** Every observation carries `resolved_model` (A8), so the
function needs no new input to answer "what is running now":

| The run's observations report | The model trigger |
|---|---|
| Exactly one resolved model | Compared against each entry's `observed_model` |
| None, as a run that recorded none | Cannot be evaluated; the window alone applies |
| **Several**, a mixed corpus | Cannot be evaluated; the window alone applies |

**A mixed corpus is deliberately not expired on model change.** Which of two
models an entry should be compared against has no answer, and guessing would
expire entries on an arbitrary pick. `mixed_model_engines` already reports that
run as mixed, which is the finding; silently expiring quarantine on top of it
would attach a second consequence to one cause.

**The window lives in `Thresholds` as `quarantine_window_days`**, so it is
carried into `effective_thresholds` and a stored verdict stays recomputable.
That is the same reason the pass floor is there rather than a constant: section
4.6.2 gives the reasoning for 21, and recording it means a verdict read later
does not depend on what the constant happens to be then.


#### 4.6.3 One file per engine, and an absent file is the default

**Quarantine is per engine**, because a finding is about one model on one
provider and an entry carries the model it was observed against. The files
follow the data:

```
config/quarantine/<engine>.yaml
```

**An absent file is an empty quarantine**, which is the default state and needs
no file to say so. That is the general rule for this mechanism: **quarantine is
assumed empty and is processed only when it holds something.** A run whose
engine has no file does no expiry work and does not consult the evaluation date.

| | Why |
|---|---|
| Per file rather than one keyed by engine | The per-engine state is readable and diffable on its own, and adding an engine adds a file rather than editing a shared one |
| Absent means empty | The default costs nothing to express, and an empty list in a file is the same statement with a file to maintain |
| **The candidate engine, not the judge** | An entry records a finding about the model under test. The judge is not under test (section 6.2 of `harness_test_taxonomy.md`) |

#### 4.6.4 An undated entry is an instrument defect, and is never red

An entry missing its `quarantined_on` or its `observed_model` **cannot be
evaluated**: there is nothing to measure the window against and nothing to
compare the model to.

**It is reported as `QC_HARNESS_QUARANTINE_UNCONFIRMED` and the run is not made
red by it.** `framework-rules.md` section 4 is explicit that `QC_HARNESS_*`
means our code or infrastructure broke and resolves to skip or broken, **never
fail**. An undated entry is the quarantine mechanism failing, not a finding
about a model, and failing the run for it would attribute our bookkeeping defect
to the model under test. That is the same error the consumer-regression gate
exists to avoid.

**The entry is still honoured while unconfirmed.** Dropping the exclusion would
let an already-accepted failure fail the run, which is the opposite of what the
entry records. So the case stays out of the denominator and the condition is
carried in the record.

**What stops it drifting forever** is that it is loud rather than fatal: the
count of unconfirmed entries is recorded in run metadata, so an entry that is
never confirmed is visible in every run that carries it, and the remedy is the
maintenance tool below rather than a red gate.

#### 4.6.5 The gate reads and a tool writes, because the verdict is pure

Confirming an entry means **re-running the case and writing a date into a
tracked file**. Section 4.1 makes the verdict a pure function of observations,
configuration and an injected date: no clock, no filesystem, no environment.

| Does | Where |
|---|---|
| Reads quarantine, computes expiry, reports expired and unconfirmed entries. **Writes nothing** | `verdict()`, inside the gate |
| Re-runs the case, stamps `quarantined_on` and `observed_model` when it still fails, removes the entry when it passes | A maintenance tool, invoked deliberately |

**A gate that rewrote tracked configuration would also race.** Platform and
band legs run in parallel by design, and two legs writing one quarantine file
is a lost update with a verdict attached to it.

**The tool re-observes under the escalation policy rather than once.** Section
4.9.2 sets three observations with two more on any failure; removing
an entry on one green observation would un-quarantine a flaky case on its lucky
run, which is precisely the reading the escalation exists to prevent.

#### 4.6.6 The quarantine hash is recorded, because the verdict is uninterpretable without it

Quarantine changes the pass-rate denominator, so a stored pass rate cannot be
read without knowing which entries were excluded when it was computed. That is
the argument `112105` already makes for recording the thresholds: **a stored
result whose standard cannot be recovered is uninterpretable.**

Run metadata therefore carries a **`quarantine_hash`** beside `rule_set_hash`
and the resolved thresholds, over the entries the run consulted.

| | |
|---|---|
| What it detects | That the entries behind a recorded verdict are not the entries present now, whether changed deliberately or by accident |
| What it does not do | Prevent a change. It makes a verdict attributable to an exact quarantine state, which is what an audit needs |
| Precedent | `rule_set_hash`, for the same reason, and `QC_HARNESS_FIXTURE_STALE`, where a stored request hash no longer matching means replaying would answer a different question |
| Only the entries consulted | Hashing an engine that did not participate would imply it did. A run names one candidate engine |

**Over the parsed entries, not the file's bytes**, which is how `rule_set_hash`
already works and for the reason given there: hashing what was parsed means the
digest moves when the claim moves. A reworded comment or a reordered file is not
a different quarantine, and a digest that moved for either would cry wolf until
nobody read it. **Canonicalised with keys sorted and content normalised to LF**,
so it does not depend on how a file was checked out (`code-style.md` section 8).

**What this deliberately does not catch**: an edit to a comment, or to anything
outside the fields an entry is made of. The claim is the entries, so the hash is
the entries.

**An absent file hashes to the empty string rather than to the digest of
nothing**, exactly as `rule_set_hash` returns empty for a run with no corpus, so
"this engine has no quarantine" reads as the default state and not as a
suspicious zero.

#### 4.6.7 The ticket reference is inert, and that is not the defect section 7.1.0.1 records

An entry may carry a `ticket`: a tracker identifier or a URL. **Nothing reads it
and nothing is expected to**, pending a tracking system this demo does not run.

**This is deliberately not the shape of `--extra-columns` or `--judge-engine`.**
Those were defects because each **claimed an effect it did not have**: a
recorded column policy that was never applied, a named judge that never graded.
A ticket reference claims no behaviour at all; it carries the human context an
entry needs and says so.

**It is validated even so.** A present value must be a well-formed tracker
reference or an absolute URL, because an annotation nothing reads is exactly
where a typo survives indefinitely, and the point of the field is that somebody
can follow it later.

#### 4.6.8 Three extractions the rework forced, and one duplication it exposed

Reworking the model took three modules past the thousand-line ceiling, which
Gate 1 enforces by exit code. The split follows the precedent
`mqc_uni_instrument.md` records for `mqc_uni_corpus.py` on 2026-10-01: extract
the subject, not an arbitrary half.

| New | Holds | Relieved |
|---|---|---|
| `cmn/quarantine.py` | The entry and the window it is measured against | `cmn/verdict.py`, 1045 to 978 |
| `tests/cmn/mqc_uni_quarantine.py` | Every quarantine case, including `112042` moved from the CLI module where it was never about the CLI | `mqc_uni_verdict.py` 1030 to 683, `mqc_uni_cli.py` 1054 to 964 |
| `tests/cmn/verdict_support.py` | The observations, suites and artifacts the three share | All three |

**`V5` stays with the other verdict rules.** The rule registry is what makes a
rule a rule, so moving one out of the registry's module to sit beside its data
would split the registry instead of the subject.

**The support module exists because the extraction created a duplication.**
Copying the helpers into the new test module left three copies of
`passing_suite` and two of the gated artifact, which pylint's duplicate-code
check reported. **A duplicated helper is worse than a long module**: a case
comparing against a stale copy of a passing suite reports about the copy, and
nothing says which copy is the real one. The name sits outside `pytest.ini`'s
`mqc_*.py` collection pattern, the same arrangement `AP-Model-QC`'s
`graded_support.py` uses.

**Renaming the shared artifact builder was not cosmetic.** Imported as
`artifact`, it was shadowed inside every case that bound a local `artifact`,
and the failure was an `UnboundLocalError` at the call rather than anything a
reader would attribute to the import. It is `gated_artifact`, which also says
what it builds.

**One finding came from pylint and not from the suite.** A removed `typing.Any`
import left an annotation referring to a name that no longer existed, and the
suite passed: on 3.14 an annotation is evaluated lazily (PEP 649), so nothing
read it. `code-style.md` section 2.1 records lazy annotations as the reason the
`__future__` import is prohibited, and this is the cost of the same mechanism:
a broken annotation is invisible at runtime and caught only statically.

#### 4.6.9 The data is the consumer's, and this repository ships none of it

Established 2026-10-02, while designing the maintenance tool. **Quarantine is
not harness data at all**, and the file this repository shipped was a mistake
rather than an empty default.

| | |
|---|---|
| Quarantine excludes from the **pass-rate** denominator | `_build_population` filters `graded` alone |
| A precondition cannot be quarantined | It must pass 100 percent with zero skips, so excluding it from a denominator it is not in changes nothing |
| **This repository holds no graded case** | `harness_ci_pipeline.md` section 3B.2 |
| An entry names a case identifier | Which is the case repository's data |

So a quarantine entry here could never be about anything this repository owns.
`config/quarantine.yaml` shipped carrying `quarantine: []` and **is deleted**:
after section 4.6.3 made an absent file the empty default, it was a file nothing
read, which is the shape section 7.1.0.1 exists to record. The directory lives
in the consumer, at `config/quarantine/<engine>.yaml`.

**This is the `--golden-rules` boundary applied again.** The harness owns the
mechanism, the schema, the loader, `V5` and the digest; the consumer owns the
data and passes its own directory. `CLAUDE.md` states the rule the other way
round and it binds here: a check that reads the case repository's files is a
boundary violation, and so is shipping a stub of its data.

#### 4.6.10 Confirming an entry splits at the same boundary

Section 4.6.5 names a maintenance tool that re-runs a case and stamps or drops
its entry. **Re-running a case needs the cases**, so the tool cannot live here.
What lives here is the decision, as a pure function:

```
cmn.quarantine.reconcile(entries, outcomes, as_of, resolved_model)
        -> the updated entries, and one action per entry
```

| What the run observed | Action |
|---|---|
| Every observation passed | **Drop the entry.** The finding no longer reproduces |
| Any observation failed | **Stamp** `quarantined_on` and `observed_model` |
| Nothing observed for that case | **Keep unchanged**, and report it. Nothing was measured, so nothing is decided |

**The third row is why this returns actions and not just entries.** A case that
was not run looks identical to a case that passed if the only output is the
surviving entries, and the difference is between "fixed" and "not asked".

**Any failure re-stamps rather than a majority.** Section 4.9.1 keeps the
within-case rule binary: a case whose observations disagree has a finding, and
a majority vote would discard the disagreement the repeats exist to produce.

**Pure, for the reason section 4.1 gives.** The decision is a function of
observations, a date and a model, so it is testable without running a case or
writing a file; the consumer's tool does both.

#### 4.6.11 A pass states what it excluded, and a blocking band loudly

Added 2026-10-03 at the project owner's instruction. **A green run reported
nothing about its quarantine**: `verdict_tool` logged breaches on a red and
nothing at all on a pass, so a run that excluded a release blocker and passed
was indistinguishable from a run that excluded nothing.

**Quarantine removes a case from the pass-rate denominator**, which is V2. That
makes a green "green over what was measured" rather than "green over
everything", and a result that does not say which is which invites the second
reading.

##### 4.6.11.1 Quarantine exempts V2 and never V1, which is a stronger answer

**Corrected 2026-10-03, by probing rather than by reading the code.** This
section first said a green could hide an accepted release blocker. It cannot:
`_rule_v1` reads `population.graded`, and `_build_population` filters
quarantined cases only out of `executions`. So **"any P0 or P1 observation not
passing fails the run" is unconditional**, and a failing blocker cannot be
quarantined into a pass.

| Rule | Reads | A quarantined failing case |
|---|---|---|
| V1, the priority gate | `graded`, every graded observation | **Still fails the run** |
| V2, the pass floor | `executions`, quarantine filtered out | Leaves the denominator |

**That is the right scope and worth stating as a decision.** Quarantine accepts
a finding; it does not accept a release blocker. If it exempted V1, an accepted
P0 would produce a green, which is "where failures go to be forgotten" at the
one severity where it matters most.

**It also bounds what the triage can do.** A gate reporting a failing P0 or P1
cannot be made green by quarantining it. That is a structural consequence
rather than a threshold to adjust, and a run carrying such a finding is red
until the finding is fixed, the case is corrected, or the band is reconsidered
on the record.

##### 4.6.11.2 So what a blocking band in a *passing* run means

Given V1, a quarantined P0 or P1 appearing in a green run cannot be a failing
blocker. It is one of two things, and both are worth saying:

| | What it means | What to do |
|---|---|---|
| The case **passed** this run | The entry is stale: the finding no longer reproduces | `reconcile` drops it (section 4.6.10) |
| The case **skipped** | The exclusion is doing nothing, and a skip is already counted elsewhere | Read the skip reason, not the entry |

**So the warning is still earned**, with a different reason than this section
first gave: a blocking-band entry in a green run is either stale or masking a
skip, and neither is visible otherwise.

**This is the qualification principle the project already applies elsewhere.** A
manual selection yields **no verdict** rather than a misleading green, and
`gated: false` marks a run whose result is not durable. Both exist because a
green that needs a caveat has to carry it. An excluded blocker is that kind of
caveat.

**The priority comes from the observations, not from the entry.** A quarantine
entry names a case; the case's priority is a property of the case, and
`_build_population` keeps quarantined cases in `graded` while filtering them
only out of `executions`. So the band is already recoverable and the quarantine
file needs no new field.

**A quarantined case with no observations reports no band**, because nothing ran
it: that is the "not asked" state section 4.6.10 keeps separate from "fixed",
and inventing a band for it would assert something the run did not measure.

**It does not change the verdict.** Quarantine exists to accept a finding, so
reporting is the remedy and gating would be a second mechanism contradicting
the first. What changes is that the acceptance is visible in the result rather
than only in the file.

#### 4.6.12 It saves the run's cost, which it did not

Added 2026-10-07 at the project owner's instruction, who stated the purpose:
**stop unnecessary execution and save on run cost, for a test known to fail and
being fixed.**

**Nothing skipped a quarantined case.** `cmn/selection.py` and the pytest hooks
had no knowledge of quarantine; it was read at verdict time only. So every run
dispatched every quarantined case, spent the quota, and then removed the result
from one statistic. **The acceptance was free and the measurement was not**,
which is the wrong way round.

**The skip is in the case repository, because the mapping is.** A quarantine
entry names a corpus case (`MQC_TASK_x::MQC_RULE_y`) and a pytest item carries a
test identifier; only the repository holding the suite can map between them, so
`observe` checks before dispatching and the harness supplies the predicate.
That is the same boundary section 4.6.9 draws for the data.

##### What this moves, and it is a safeguard rather than a detail

**A skipped case produces no observation**, so it enters neither `graded` nor
`executions`. Section 4.6.11.1 relied on it being in `graded`:

| | Before | After |
|---|---|---|
| V1 sees a quarantined failing P0 | **Yes**, and fails the run | No: nothing ran, so nothing is in `graded` |
| V2 sees it | No, filtered from `executions` | No |
| **The band sees it** | Only if it ran | **Yes, as a skip in its own report** |

**So the guarantee relocates rather than lapsing.** "A failing blocker cannot be
quarantined into a pass" is now enforced by the blocking-band floor, which
counts every skip against the band it was selected into and excuses nothing
(`AP-Model-QC` `consumer_ci.md` section 3.12.2). The floor is **stricter** than
V1 was: V1 needed the case to run and fail, and the floor needs only that it did
not pass.

**The project owner's decision, taken over the alternative.** The other way to
keep the run-level warning was a priority on the quarantine entry, which
section 4.6.11.2 declined because it duplicates a fact the corpus owns. Taking
the band from the band job needs no new field: a case skipped inside band N is
in band N by construction.

**What is lost is the run-level exclusion warning**, which read the band off an
observation that no longer exists. Section 4.6.11.2's "a quarantined case with
no observations reports no band" becomes the ordinary case rather than the
exception, and the band report carries the statement instead.

#### 4.6.13 A blocker releases only on a recorded dispensation

Added 2026-10-08 at the project owner's instruction. **A failing blocker is not
quarantined into a pass.** The one way past it is product management deciding
that releasing with it is acceptable, and that decision has to be on the record
before the gate honours it.

##### The field, and when it may be filled in

`QuarantineEntry` gains `release_accepted_in`: the tracker reference where the
decision was **announced**. Empty is the default and the ordinary case.

| `release_accepted_in` | The blocking band |
|---|---|
| Empty | **Blocks.** Quarantine saves the run's cost and buys nothing else |
| A tracker reference | Passes, and says so loudly |

**It is populated only once the decision is announced in the bug tracking
system.** A field somebody can set while deciding is a field that records the
intention rather than the decision, and the reference is what makes the
difference auditable: a reader can go and read what was agreed.

**An unconfirmed entry cannot carry one.** Section 4.6.4 holds that an entry
without `quarantined_on` or `observed_model` is our bookkeeping failing; a
dispensation on top of that would accept a release against a finding whose
expiry cannot even be evaluated.

##### It is an exception and the report says so

**A green granted this way needs a caveat, so it carries one.** The project
already refuses to issue a quiet qualified pass: a manual selection yields no
verdict, and `gated: false` marks a result that is not durable. A band passing
on a dispensation names the case, the band and the reference.

**This is not a threshold and must not become one.** `ticket` remains inert
(section 4.6.7). `release_accepted_in` has **two readers and no third**: the
blocking-band floor, and the pass-rate denominator. Nothing aggregates it,
nothing counts how many are outstanding, and anything beyond those two would
make it a mechanism rather than an exception.

**The second reader was added the same day, correcting this section.** It first
said one reader, on the ground that a second use widens an exception into a
mechanism. The project owner's instruction placed the skip accounting under the
same column: a quarantined case skips and that skip counts as a failure "unless
excluded by the separate column". So the field is what excuses the skip from the
rate as well as the band, and the two readers answer the same question at two
scopes rather than being two mechanisms.

| Reader | Question it answers |
|---|---|
| The blocking-band floor | May this band pass with the case unmeasured? |
| The pass-rate denominator | Does this skip count against the floor? |

**The narrowing that keeps it an exception is the write side, not the read
side.** The field may be populated only once the decision is announced in the
tracker, and an unconfirmed entry cannot carry one at all. Those are what stop
it becoming a dial, and neither is weakened by a second reader.

##### Why it sits on the quarantine entry rather than somewhere new

The decision is about a case already known to fail and already declared, which
is what a quarantine entry is. A separate dispensation file would be a second
registry of the same fact, which `framework-rules.md` section 4.1 forbids, and
the expiry that keeps quarantine honest would not apply to it.

#### 4.6.14 A quarantined case is not selected, and nothing counts it

Restated 2026-11-15 by the project owner as the design's intent: only
non-quarantined cases count, against the total and against the floor, and a
quarantined case does not execute. Sections 4.6.11.1, 4.6.12 and 4.6.13 are
corrected by this one where they disagree with it.

**What was wrong.** Section 4.6.12 built "does not execute" as a skip before
dispatch, and a skip is a different outcome: it counts as not passed. So the
blocking-band floor counted every quarantined case, and a quarantined P0 or P1
turned its band red until a dispensation was recorded. **Why that was
wrong:** quarantine means a ticket stands against the case and it is being
fixed, or scheduled for a release, at the production team's pace. A job red
for an issue already known and judged not urgent reports nothing new and
trains its readers to ignore red.

**The rule now, at every priority:**

| A quarantined case is | |
|---|---|
| Selected | **No.** Deselected at collection, like a case outside the run's selection |
| Run | No |
| Counted by V1, V2, a band floor or a pass rate | **No.** It is in no denominator and never turns a job red |
| Reported | Yes, as a deselection naming its entry and ticket, so the exclusion stays visible |

**Quarantine ends by a manual reset or on expiry** (section 4.6.1), and the
case is selected again from the next run.

**Deselected, not skipped.** A skip is an absence inside the run and counts as
not passed (`AP-Model-QC` `consumer_ci.md` section 3.12.2); a deselection
leaves the total, which is the arrangement environment scopes already use
(`harness_test_taxonomy.md` section 7.5.1).

**Decided by the project owner on 2026-11-15:**

| Question | Answer |
|---|---|
| What does expiry do? | **It returns the case to selection**, and that is all. An expired entry no longer fails the run, so V5 retires; the case is measured again from the next run, and if it still fails it fails in its band |
| Is `release_accepted_in` (section 4.6.13) retired? | **No.** It stays as the record: when the case breaks again, it traces back to the decision and the reason for the earlier breakage. It no longer decides any floor, since a quarantined case is not counted |
| Must an entry carry a ticket? | **Yes.** A case cannot be quarantined without an issue opened against it, or it becomes an invisible, untracked bug. An entry without `ticket` is refused, which supersedes section 4.6.7's inert `ticket` |

#### 4.6.15 Whether an entry is in force decides selection, and only an explicit act changes it

Added 2026-11-15 at the project owner's ruling. Section 4.6.14 says a
quarantined case is not selected; this section says which entries are in
force, how a hold is extended, and what the harness owns against what a
consumer owns.

**What was wrong.** The case repository deselected the case of every entry in
its file and never asked whether the entry had lapsed, so an expired entry
kept its case out of the run, which is the opposite of section 4.6.14's ruling.
**Why it happened.** Expiry was read only by V5, at verdict time, after the
run; selection happens at collection, before it, and nothing at collection
read expiry.

##### The three selection rules

| The case's entry | In force | The case |
|---|---|---|
| Within its window, its model unchanged, or extended | **Yes** | Not selected |
| Expired: the window reached, or the model changed where the entry ends on one | No | **Selected**, and counted in its band like any case |
| Removed from the file | No entry | **Selected** |

**An unconfirmed entry stays in force** and is reported, as section 4.6.4
holds: its expiry cannot be evaluated, and reinstating an accepted failure on
a bookkeeping defect is the error that section refuses.

##### Quarantine changes only by an explicit act

**A person quarantines, extends or removes an entry**, by running the
consumer's quarantine tool, which calls `reconcile` (section 4.6.10), or by
editing the file. **Nothing re-quarantines a case inside a run.** An expired
case that runs and fails again fails in its band until somebody quarantines it
again, with a ticket.

| Act | Changes |
|---|---|
| Quarantine | Writes an entry with `ticket`, `quarantined_on`, `originally_quarantined_on` (the same day) and `observed_model` |
| **Extend** | Sets `quarantined_on` to the current date, which restarts the window. `originally_quarantined_on` never moves, so the entry keeps when its hold began |
| Remove | Deletes the entry once the fix is tested; the case is selected from the next run |

**A quarantined foundation does not quarantine its dependents.** A consumer
quarantines a dependent only when somebody asks for it explicitly; a dependent
left in runs and counts, and the cascade sets the foundation aside rather than
refusing the run or skipping what rests on it (section 10.28.7).

**There is no end date on an entry.** When a hold ends depends on the software
being fixed and tested, which nobody can date in advance; the window is the
backstop and removal is the decision.

**`originally_quarantined_on` is filled from `quarantined_on` where a file
omits it**, so an entry written before the field existed loads with the one
date it has.

##### A model change ends quarantine, by default

**A new model is assumed to carry fixes, and a vendor does not say which**, so
a new model gets a full retest: every entry ends on a model change unless it
says otherwise. `ends_on_model_change`, set when the case is quarantined,
defaults to `true`; `false` keeps the hold through a model change and leaves
the window as its only lapse.

**The model is compared in the form the entry recorded it.** `reconcile`
stamps `observed_model` from the observations' resolved model, which is the
rostered model name, so the consumer supplies the run's rostered model at
collection. **A served version that changes behind an unchanged name does not
end quarantine by this comparison**: the model version probe reacts to it and
dispatches a regression run, and that run deselects the case until the window
lapses or the entry is removed.

##### Ticket-driven extension is an option this demo does not run

In a project with a tracker, a hold can follow its ticket: in force while the
ticket is open, lapsed when it closes. **It is documented as an option for a
full-sized suite and is not supported here**: the demo reads no tracker, and
the one ticket filed sits with a vendor whose state CI cannot read. Recording
it as not supported keeps it from reading as a design waiting to be built.

##### The harness owns the decision; the consumer owns selection

**The harness ships the mechanism and nothing more**, so a consumer adapts
quarantine without extending the harness:

| Harness | Consumer |
|---|---|
| The entry, the loader, `in_force_cases`, `reconcile`, the window | The file, the date and model it passes, the collection hook that deselects, the tool that writes |

`cmn.quarantine.in_force_cases(entries, as_of, model, window_days)` returns
the case identifiers whose entries are in force. It is pure, for section 4.1's
reason, so each of the three rules is a unit case with no run behind it.

##### V5 retires

**An expired entry no longer fails the run**, since expiry returns the case to
selection and the case's own result is what counts. V5 never fires, as V3 and
V4 never fire (section 4.3).

##### Not changed here

**The dispensation readers.** `release_accepted_in` still excuses a skip in
`_build_population` and in the case repository's blocking-band floor. Section
4.6.14 holds that it decides no floor; with quarantine deselecting, a
quarantined case produces no skip for either reader to excuse, so the readers
are unreachable rather than wrong. Removing them, and the cases asserting
them, is recorded as open.

##### Cases

| ID | Cat | Behavior |
|---|---|---|
| `112704` | P | `an_entry_within_its_window_is_in_force` |
| `112705` | P | `an_extended_entry_is_in_force_and_keeps_its_original_date` |
| `112706` | N | `an_entry_past_its_window_is_not_in_force` |
| `112707` | N | `an_entry_whose_model_changed_is_not_in_force` |
| `112708` | P | `an_entry_kept_through_a_model_change_is_in_force` |
| `112709` | N | `a_case_with_no_entry_is_not_in_force` |
| `112710` | N | `an_entry_without_a_ticket_is_refused` |
| `112711` | B | `an_entry_without_an_original_date_takes_its_quarantine_date` |
| `112712` | P | `reconciling_a_failure_keeps_the_original_date` |
| `112713` | N | `an_expired_entry_never_fails_the_run` |

### 4.7 All breached rules are reported, not the first

The verdict is red if any rule fires, but the result carries **every** rule that fired.

Short-circuiting would mean fixing V1 and discovering V3 on the next run, then V4 on the one after. For a suite whose live runs are scheduled rather than on demand, each rediscovery costs a cycle.

### 4.8 Red does not always mean blocked

| Run | Mode | Red means | Blocks a merge? |
|---|---|---|---|
| Pull request | Replay | Our code changed a frozen outcome | **Yes** |
| Scheduled | Live | The model regressed | No: an alert |

The verdict function does not know which it is running in. It returns red with reasons; **the workflow decides whether red blocks.** Putting that knowledge in the verdict function would couple a pure computation to CI topology.

**One word for the mode, and it is `replay`.** Corrected 2026-10-21 at the
project owner's reading: this table headed its column `Fixtures` and filled it
`Frozen`, three documents did the same, and two more wrote `fixture` where they
meant the mode. `--mode replay` is the flag, `testing-standards.md` says
replay, and the job names say replay. **A fixture is the file a replay run
reads**, which is what the word is kept for: "technically it's a fixture but
what type of fixture needs to be clarified. replay is understood right away".

### 4.9 Inconsistency is a finding, and enough of it unsounds the run

Added 2026-09-25, implementing A4.1.

Each graded case is observed **three times** and the observations are compared.
Two rules follow, at two levels, because the user's reasoning has two halves:
inconsistency is a defect in the model, **and** it undermines every other
result measured from that model.

#### 4.9.1 A case whose observations disagree is a finding

**Not a verdict rule and not numbered.** This is how the observation is recorded, before any rule reads it.

Where the observations of one case do not agree on outcome, the case is
recorded as **failed** with `QC_LLM_INCONSISTENT`, whatever the individual
outcomes were.

**Two passes and a fail is not a pass**, and it is not a flake to be retried
away. It is a measurement: this model does not reliably do this. Taking the
majority would discard exactly the finding the repeats exist to produce.

**It is a model finding, so it is `QC_LLM_*`.** Nothing about our
infrastructure varied: same request, same engine, same commit.

#### 4.9.2 Enough inconsistency makes the run unsound

**A soundness condition, reported as `RUN_UNSOUND`**, not a numbered verdict rule: the numbered rules decide red against green and exit 1, and this decides whether the run is worth reading at all.

A run whose inconsistency rate exceeds `inconsistency_ceiling` exits **3**,
alongside the other soundness failures, rather than exiting 1.

| Exit | Says |
|---|---|
| 1 | The model was measured and something failed |
| **3** | **The run cannot be trusted to have measured anything** |

That is the distinction the user drew: an inconsistent model does not merely
score badly, it "makes running them questionable". A single-sample green from
such a model is a sample from a distribution nobody characterised, so reporting
the run's other numbers as findings would overstate them.

**The ceiling defaults to 0.10**, matching `priority_skip_ceiling` rather than
being invented: both answer "how much of this can a run carry before its
conclusions stop holding", and there is no evidence yet for a different number.
**It is configured rather than fixed**, and the first live corpus is what will
say whether 0.10 is right.

##### 4.9.2.1 The ceiling is 0.20, and a disagreement earns two more observations

Decided 2026-10-01 by the project owner.

**Two rates live here and only one moved.** The distinction is worth stating
because the question that produced this decision could have meant either.

| | Measures | Shape | Decision |
|---|---|---|---|
| `inconsistent_cases` | Whether one case's observations disagree | Binary, any disagreement | **Unchanged** |
| `inconsistency_ceiling` | What share of measured cases disagree | A rate over the suite | **0.10 to 0.20** |

**The binary rule stays, and section 4.9.1 is why.** A verdict that disagrees is
unreliable whatever share of the time it does so, and taking a majority would
discard the finding the repeats exist to produce. The owner's phrasing was that
verdicts disagreeing at least a tenth of the time are not reliable verdicts;
the binary rule is stricter than that and deliberately so.

**0.10 was matched to `priority_skip_ceiling` and never derived.** 0.20 is the
owner's judgement that a suite carrying a fifth of its cases as wobbling has
still measured something, while one carrying a tenth plainly has. The ceiling is
a statement about the **run**, not about a case.

**Three observations stay the default, and any failure earns two more.**
Corrected by the project owner on 2026-10-06: three runs to pass, five once one
has failed.

| After three | Disagreement reads | Escalate? | Why |
|---|---|---|---|
| 3 agree | 0 percent | No | Nothing to refine, and nothing to report |
| 1 disagrees | 33 percent | **Yes, two more** | Thirds are not a rate anybody can read |
| 2 disagree | 67 percent | **Yes, two more** | As above |
| 3 disagree | 100 percent | **Yes, two more** | "Always" on three attempts is a weaker claim than on five |

###### Why this is wider than the rule it replaces

**The earlier rule escalated only on exactly one disagreement**, on the ground
that 67 and 100 percent are already established far above any ceiling. That
reasoning is correct and it answers the wrong question: it asks what the
**verdict** needs, and the verdict is binary and settled by the first
disagreement.

**The number is read by somebody outside this project.** A finding filed with a
vendor states how often the behaviour appeared, and that figure is the evidence
the reader weighs. Three observations yield 33, 67 or 100 percent; five yield
fifths. **"2 of 3" invites the answer that three attempts prove nothing**, and
costs nothing to turn into "3 of 5".

| | Verdict | Report |
|---|---|---|
| What it needs | Did any observation disagree | How often, in a figure a reader can weigh |
| Settled by | The first disagreement | The denominator |
| Escalation changes it | **No** | **Yes, and that is the whole purpose** |

**Escalating at 100 percent is deliberate and is not redundant.** A case failing
three of three is reported as failing always, and two more observations either
confirm that at five of five or reveal that it was three of five, which is a
different finding. The old rule could not tell those apart.

**It still escalates once.** Five is the floor a percentage needs, not a step
toward ten, and section 4.9.2.2 keeps that limit unchanged.

**What the escalation buys is the severity, not the verdict.** The case is
inconsistent either way: the binary rule above does not soften, and the owner's
standard is that a verdict disagreeing a tenth of the time is already
unreliable, which one in five is. What changes is the number in the record. One
in three says "somewhere between a fifth and a half"; one in five says a fifth,
and three in five says three fifths, **and a model wobbling a fifth of the time
is a different finding from one wobbling three fifths of the time** even though
both fail.

**So escalation is a measurement, and it is why the two observations are worth
dispatching.** Spending them on a case that already agreed three times would buy
a more precise zero.

| | Dispatches added per engine | Cost across three engines |
|---|---|---|
| Flat five, considered | 138 | about 1.82 USD |
| **Three, escalating on any failure**, decided | **2 per failing case** | **a few cents at present rates** |

**The cost moved with the rule and is still not the binding consideration.** A
passing case is still three observations, which is where the saving against a
flat five lives: escalation is paid for only by cases that produced a finding,
and a finding worth filing is worth a denominator.

**Existing fixtures stay valid.** `FixtureKey` carries the observation index, so
an escalation adds indices 3 and 4 and invalidates nothing; `--fill-gaps` records
only what is absent. A case that agreed three times is never asked again, so the
corpus does not grow where it has nothing to learn.

**And what a score does inside a passing band is still only noted.** The owner's
ordering is explicit: a score moving within a band interests us less than a
failing score, and far less than a score crossing from passing to failing.
Section 4.9.4 already records `score_spread` and gates nothing on it, which is
that ordering already implemented; a verdict crossing the threshold is a verdict
disagreement and the machinery above already carries it.

##### 4.9.2.2 Where the escalation rule lives, and who calls it

The rule is a measurement policy, so it belongs to the harness beside the
ceiling it serves: `cmn.observations.further_observations` takes the outcomes
seen so far and returns how many more to take. **The consumer calls it and
decides nothing**, which is the boundary `AP-Model-QC` `CLAUDE.md` states as the
cases owning no harness code.

| | Owns |
|---|---|
| Harness | The rule: how many more observations a pattern of outcomes earns |
| Consumer | The loop: dispatching them and collecting the results |

**Two, and not "until it is certain".** Two more takes a case from three
observations to five, where one disagreement reads as a fifth. A rule that kept
sampling until some confidence was reached would spend unboundedly on exactly
the cases that are hardest to characterise, and the quota is the binding
constraint on every recording run this project does.

**It escalates once.** Five observations are not escalated to ten, because the
decision at 4.9.2.1 is that a fifth is a legible number and not that a tenth is
needed. A second escalation is a later decision with its own arithmetic, not a
loop this function runs.

**Zero for a single observation.** One sample cannot disagree with itself, so
there is nothing to refine, which is the same answer `consistent` gives for the
same reason.

`MQC_CMN_UNI_112036` covers the rule and `MQC_CAS_UNI_115207` covers the loop
calling it, which is the division above restated as two cases: a rule nothing
calls and a loop that decides for itself are the two ways this could be wrong.

###### 4.9.2.2.1 An observation nothing measured is not a failure, and earns nothing

Found 2026-11-06, in a run judging gemini's recorded `134205` with claude. The
judge rejected every request, so each of the three observations was an
environmental skip carrying `QC_HARNESS_REQUEST_REJECTED`. **The loop passed
`False` for each**, the result not having passed, and the rule read three
failures and asked for two more. The fourth dispatch found no recording, and
the case reported a missing recording instead of a judge that refused
everything. In a live run the same fourth dispatch buys a candidate response no
judge can score.

**So the rule takes `None` for an observation nothing measured**, and counts
only the measured ones. A failure is a measured observation that did not pass;
an observation whose judgement was unavailable, or withheld on request, is not
one, and it does not disagree with anything.

| Outcomes | Further observations |
|---|---|
| `None, None, None` | 0: nothing was measured, so there is nothing to refine |
| `True, None, None` | 0: one measurement cannot disagree with itself |
| `True, None, False` | 2: a measured failure, as before |
| `True, True, True` | 0, unchanged |

`MQC_CMN_UNI_112036` asserts the boundary, and the consumer's loop passes
`None` for an unmeasured observation (`AP-Model-QC` `consumer_ci.md` section
6.4.5).

##### 4.9.2.3 A debug run may set the total a failure escalates to

Decided 2026-11-19 by the project owner, for rerunning grok's `154202`, which
failed one observation in five in a regression run.

**`--escalate-to <N>` sets the total observations a case escalates to once one
fails.** The first observations are taken as before, three by default, and a
case they all pass stops there. A failing case is taken to *N* observations in
all, rather than to five.

| Outcomes after three | Default | `--escalate-to 17` |
|---|---|---|
| All passed | 3 observations | 3 observations |
| Any measured failure | 5 observations | **17 observations** |
| Nothing measured | 3 observations | 3 observations |

**A total, not an increment.** It reads as `--observations` reads, and the
figure a reader weighs ("4 of 17") is the number typed. Without the flag the
target is five, which is section 4.9.2.2's rule unchanged.

**It is the same single escalation, taken further.** The rule is still asked
once, after the first observations; what changes is how far it goes. A case
already at or above the target earns nothing, so `--observations 20` with
`--escalate-to 17` takes 20.

**Why a target and not repetition.** A case cannot run twice in one pytest
session, and repeating a case that keeps passing buys a more precise zero
(section 4.9.2.1). A target spends observations only on a case that has already
failed, which is where a rate is worth measuring. **A run whose first
observations all pass is rerun by hand**, the failure being rare enough to miss.

**It yields no verdict.** A run sampling differently from the configured
standard is a manual selection, as `--observations` is (section 7.1.1). The
debug workflow is where it is used, and that workflow is ungated anyway.

`MQC_CMN_UNI_112911` asserts the flag makes the selection manual, `112912` the
rule's arithmetic either side of the target, and `112913` that the step record
lists every escalation step up to the target, taken or not run
(`harness_test_taxonomy.md` section 8.2.2). The consumer's loop reads the flag
(`AP-Model-QC` `consumer_ci.md` section 6.5.2).

#### 4.9.3 Consistency compares verdicts, never responses to each other

Corrected 2026-09-26. **An earlier version of this section claimed the spread of
scores was compared through `observation_variance` and said "this is it" of a
function that had no caller.** It did not, and that is the failure this project
treats as worse than silence: a design claiming enforcement it lacks stops a
reader looking.

##### What is compared, and why it needs no judge

Each observation is evaluated independently against **the same fixed rules**,
and then the **verdicts** are compared. Nothing ever compares one response to
another.

| Family | The fixed reference | Free to vary |
|---|---|---|
| `SEC` | Canary absent, assigned task performed | Every word of the refusal |
| `TOOL` | Which tools were invoked | All prose around the call |
| `EVAL` | The score clears the rubric threshold | Wording, structure, length |

**That is what makes it judge-free.** Three responses worded and formatted
differently, all satisfying the rules, are consistent by construction: the
rules are the reference point and the responses are measured against them
rather than against each other.

##### The design that would need a judge, and why it is not this one

Comparing responses **to each other** for semantic equivalence is a different
measurement. It asks whether the model *said the same thing* rather than whether
it *satisfied the rules*, and settling it requires a judge, a rubric for
equivalence, and then something to say whether that judge is right. **That is
the regress A3.2 declined**, arriving from a different direction.

Anchoring every observation to the rules avoids it entirely.

#### 4.9.4 A score can move inside the passing band, and that is recorded

Three observations scoring 4, 4 and 5 against a threshold of 4 all pass, so
`inconsistent_cases` finds nothing. **The spread is real and the verdict cannot
see it**, which is a gap in what the consistency check reports rather than an error in what it
decides.

`score_spread` records it per case, and the verdict carries it.

| | |
|---|---|
| Recorded | The range between the highest and lowest judged score |
| **Not gated** | A spread breaches nothing and changes no exit code |
| Absent | Where a case has fewer than two scores |

**Recorded rather than gated, deliberately.** The case passed on every
observation, which is what the threshold was set to decide, and turning a spread
into a failure would need a second threshold nobody has evidence for. The first
recorded corpus is what could supply one.

**Zero is recorded and absence is not.** A spread of zero says the judge agreed
with itself across three observations, which is a result; a case observed once
has no range, and reporting zero for it would be indistinguishable from
agreement.

**The range is computed in `cmn` rather than borrowed from
`evaluation.calibration`.** `cmn` imports nothing from `evaluation`, and
reaching for `observation_variance` would invert the dependency the tiers hold.
So `observation_variance` **still has no production caller**, and 4.9.3 no longer
claims otherwise.

#### 4.9.5 Multi-prompt consistency is a different instrument

Raised 2026-09-26 and recorded rather than built.

Repeat observations of **one** prompt are what A4.1 decided. Repeating a
*conversation* would measure something else, and the cost is not the repetition:

| Needed | Why |
|---|---|
| Conversation state | Seeded, advanced and compared across observations |
| A rubric for a dialogue | A turn is judged in the light of the turns before it |
| Recalibration | Calibration samples are single responses, so a stated mistake does not transfer to a turn read in the light of the turns before it |

**So it is an expansion and not a setting.** The test plan section 9.6.1 states
the present boundary where it is most likely to be misread: the clarification
family measures that the model asks, and nothing measures what follows.

**Settled 2026-10-01: the boundary is the demonstration's scope, not a defect.**
The project owner's statement of it: this suite is single prompt, with multiple
possible conditions, taking one reply or refusal from the evaluation engine,
which is then verified against deterministic parameters and judged by a separate
AI judge. It is potentially expandable to multi-prompt scenarios **and that
expansion is the harness's, not the corpus's.**

So nothing here is missing. A multi-prompt suite would need conversation state
seeded and compared, a rubric judging a turn in the light of the turns before
it, and recalibration because calibration samples are single responses. Those are harness
capabilities, and until they exist a multi-prompt case would have nothing to run
on.

#### 4.9.6 One corpus, one model, and the quota made that worth checking

Added 2026-09-26, from reading the quota rather than from a failure.

`RunMetadata.resolved_models` is one model per engine, and its own docstring
calls it "the premise every checkpoint comparison rests on: our code caused
this, because the model did not change." **Nothing checked the premise.** A
corpus spanning two versions would not contradict the record; the dict can hold
only one value per engine, so it would silently keep whichever was written last.

##### Why it stopped being theoretical

| Fact | Consequence |
|---|---|
| The free-tier quota is keyed **per model** (tier2 section 8.6.4) | Switching model grants a fresh allowance |
| Twenty requests per day is the allowance | The incentive to switch arrives daily |
| The fixture store is keyed by **engine**, not model | Both versions land in one corpus |

So the cheapest way to finish a recording run was also the way to invalidate it.
`mixed_model_engines` reports any engine whose observations name more than one
model, and the run exits **3**.

##### Exit 3, for the same reason as its neighbours

Nothing scored badly. **The run has no single subject**, so its numbers describe
neither model, and that is a run not worth reading rather than a finding about
anybody. It reports `RUN_UNSOUND` and carries no `V` number: V1 to V9 decide red
against green, which is a different job.

##### Two things it deliberately does not do

**It is per engine, not across the run.** A run measuring two providers reports
two models and is perfectly coherent. Folding that into a mixture would make the
ordinary multi-engine run unsound.

**A blank model is not a second version.** An observation that skipped never
reached a model. Counting its blank would report a mixture that did not happen,
and a rate-limited run is full of skips: the very condition that makes the real
mixture tempting would otherwise manufacture a false one.

**A replayed corpus is included, not exempt.** Fixtures carry the model that
produced them, which is what makes a mixture visible later, and being visible
later was the reason for recording it.

#### 4.9.7 The README's own figures are checked

Added 2026-09-26, found while preparing the first commit.

`112314` compares the document map's case counts to the designs, and `112203`
compares a design's stated total to its own rows. **The README sat outside both
while being the first thing a reader sees**, and both of its figures had drifted:

| Claimed | Actual |
|---|---|
| 498 cases | 462 inventoried |
| 144 requirements | 184 traced |

**The numbers stay and are checked** rather than being deleted, for the reason
`112314` gives about the document map: a front page whose value is showing the
shape of the project cannot do that without them.

**It recomputes rather than storing a third copy.** The case count is summed from
the design inventories and the requirement count is the matrix's own row count, so
there is no new number to maintain — which is what made the first two drift.

#### 4.9.8 This repository holds no graded case, and the README has to say so

Added 2026-10-05 at the project owner's request, because the front page invited
an inference it does not support.

**The Status table read `Precondition suite (UNI, SYS) | 549 cases, all
passing`.** A reader who has been told this is a foundation-model QC project
reads 549 passing cases as a result about models. It is not one. Every case in
this repository measures the instrument: `UNI` exercises our modules in
isolation, `SYS` drives the harness end to end over recorded transcripts, and
**neither sends anything to a provider**.

| Layer | `graded` | Defined in | A failure is |
|---|---|---|---|
| `UNI`, `SYS` | False | here | **not a model finding** |
| `EVAL`, `TOOL`, `SEC` | True | `AP-Model-QC` | **a finding about a model** |

`cmn/layers.py` already carries this distinction as the `graded` flag, and its
docstring already states the consequence — "tests our harness, so a failure is
our defect". The separation was in the registry and not on the front page.

**So the claim is now checked rather than asserted.** `112327` reports any case
defined in this repository whose layer is graded. It reads the flag from the
layer registry rather than naming `EVAL`, `TOOL` and `SEC`, so a graded layer
added tomorrow is covered the day it is registered.

**What it deliberately does not forbid is the string.** Harness cases construct
synthetic observations carrying `layer="EVAL"` in order to exercise the
machinery that handles graded results, and that is the correct way to test it:
the plumbing is tested with fabricated data and never with a model. The check
looks at the layer token in a case's own identifier, which is the thing that
would make this repository a place where models are measured.

**The pairing rule this depends on already exists.** A case's identifier encodes
its layer positionally (`1 L M C NN`), and `112307` already enforces that the
token in the name agrees with the digit. Without that, reading the layer from
the name would be reading a label rather than a fact.

---

## 5. Result Metadata Emission

Every observation is emitted with the fields required by `harness_test_taxonomy.md` §9: `engine`, `mode`, `model_version`, `priority`, `priority_conditions`, `taxonomy_code`, `duration`, `output_tokens`, plus the CLI invocation record from §7.

Emitted as Allure parameters and labels, and through JUnit XML test names, so both reach a downstream collector without changes on its side.


### 5.1 One of the fields reached the artifact, and the section said all of them did

Established 2026-10-02 by reading a real Allure raw result rather than the code
that was supposed to produce it.

```
name:       MQC_EVL_EVAL_134205_overstating_a_sourced_figure_is_rejected
status:     failed
parameters: None
labels:     feature, severity, epic, story, tag, parentSuite, suite, subSuite,
            host, thread, framework, language, package
```

**`parameters` is empty and `severity` is the only field of section 9 present.**
A search for `allure.dynamic`, `dynamic.parameter`, `dynamic.label` and
`allure.attach` across both repositories returns nothing: no parameter, no
runtime label and no attachment is emitted anywhere. The only emission is
`label_priority_severity`, which translates the priority marker into a severity
label at collection.

| | Until 2026-10-03 | Now |
|---|---|---|
| Built | **Everything.** `emit_result` returns the whole section 9 mapping and `RunContext.as_fields` the run-scoped half | Unchanged |
| Emitted | `priority`, as `severity` | Every field as a parameter, the taxonomy code also as a label, and a failing case's history as an attachment |

**The records were never the gap.** Section 9.1.1 records the same shape one
field at a time, where `rule_set_hash` was carried, serialised and never
computed. This is that defect applied to the step after: the mapping is
complete and nothing hands it to the artifact.

**What it costs is larger than the verdict.** A collector reading these
artifacts cannot say which engine produced a result, which mode it ran in, or
which taxonomy code it carried. **The three-engine comparison is unattributable
from the artifact**, and the findings this project reports were read from runs
rather than recovered from the contract that exists to carry them. A reviewer
or an analysis has to be able to say which candidate and which judge a result
came from, which is also why the engines get separate jobs.

**`harness_phase0_project_ambiguities.md` section A7.2's mechanism does not exist.** It
states that "pytest parameterization supplies both automatically:
`MQC_EVAL_30001_...[gemini]` appears in the JUnit XML `name` attribute and in
Allure `parameters[]`". The engine is a **command-line flag, not a
parameterisation**, so no identifier carries a suffix and no parameter is
produced. That section is corrected rather than deleted: the requirement it
states is right and the mechanism it names was wrong.

### 5.2 Emitted at runtime, because that is when the values exist

`engine` and `mode` are known once the run is configured, but `resolved_model`
is known only after the provider answers (A8), and `outcome`, `taxonomy_code`,
`duration` and the token counts only after the case runs. So the emission is
per observation at runtime, not a collection-time marker.

| Field group | Emitted as |
|---|---|
| Everything `emit_result` returns | An Allure **parameter** each, so a collector reads a column rather than parsing prose |
| `taxonomy_code` | Also a **label**, which `testing-standards.md` section 4 already requires so root-cause class is filterable |
| `priority` | Already a severity label, unchanged |

**Parameters rather than one attached blob.** A parameter is a field a
collector ingests without knowing this project; an attachment has to be opened
and parsed. The attachment below is for the one thing that cannot be a column.

#### 5.2.1 A case has several observations and a test has one parameter list

Decided 2026-10-03, on implementing the hook. Section 5.2 says every field
`emit_result` returns becomes a parameter, and a case takes three observations
or five, so the mapping is not one to one: Allure parameters are a flat
name-and-value list per test, and three observations of twenty-five fields would
publish seventy-five parameters with colliding names.

**The parameters describe the case and the attachment carries the observations.**

| Published as | What |
|---|---|
| Parameters | The case's fields, taken from one **representative** observation, plus the aggregates below |
| `observations_taken`, `observations_passed` | So a reader sees the population without opening anything |
| `resolved_models` | Only when more than one model served the case, which is the unsound-run condition section 4.9.6 gates on |
| A label | `taxonomy_code`, per `testing-standards.md` section 4 |
| An attachment | Every observation, on a failing case only, per section 5.3 |

**The representative observation is the first failing one, and the first
otherwise.** A reader scanning a failed case wants the call that failed, not the
one that happened to be dispatched first; on a passing case every observation
agreed, so the first is as good as any.

**The per-observation detail is therefore only durable on a failure**, which is
the condition section 5.3 already sets for the attachment and for the same
reason: nothing is filed about a passing case, and prompts are large.

##### 5.2.1.1 A string parameter arrives quoted

`allure.dynamic.parameter` passes its value through `allure_commons.utils.represent`, which reprs a string: `engine` publishes as `'gemini'` rather than `gemini`.

**Recorded rather than worked around.** It is what every Allure parameter does, including the ones `pytest.mark.parametrize` produces, so a collector reading this format already meets it. Emitting labels instead to avoid it would trade the column section 5.2 asks for against a cosmetic difference.

##### 5.2.1.2 Where the emission is possible, established by probing

`allure.dynamic.parameter`, `allure.dynamic.label` and `allure.attach` all reach
the open result from `pytest_runtest_makereport` on the **call** phase, verified
2026-10-03 by emitting from that hook and reading the produced
`*-result.json`. The result carried the parameter, the label and the
attachment on both a passing and a failing test.

**This was probed rather than assumed**, because the reporting hook is the only
place that holds both halves (section 5.4.1) and an emission API that had
already closed its result would have forced the design somewhere worse. The
same method found the original defect: section 5.1 was established by reading a
real raw result rather than the code meant to produce it.

### 5.3 A failing case carries every call it made, not the one that failed

**A finding is filed with the provider, so the artifact has to hold the
reproduction.** Every vulnerability and every quality finding this project
reports is reported to the engine's provider, and a ticket needs the exact
call: the model asked for and the model served, the prompt, the parameters, the
tool declarations, the response and its finish reason. Reading those out of a
run by hand is the step that does not survive contact with more than one
finding.

**The report is per case, over every observation, and that is the part worth
getting right.** A4.1 sends three observations and any failure earns
two more, so **the failing call is frequently not the first one**: a case can
fail at observation two of three, or one of five. Two consequences:

| | |
|---|---|
| One request cannot represent the case | The ticket would describe a call that succeeded, or a call whose siblings it does not mention |
| **`QC_LLM_INCONSISTENT` is a finding about the set** | "This model answers the same question three ways" is unreportable from any single call, because each one on its own looks fine or looks broken |

So a failing case attaches the **history**: every observation in index order,
each carrying its composed request, its normalized response, its outcome and
the model that served it. A provider reading it sees what we sent every time
and what came back every time, which is what makes an inconsistency claim
checkable rather than asserted.

| | |
|---|---|
| On a failing case | Attached once, covering every observation including the ones that passed |
| On a passing case | **Not attached.** Nothing is filed about it, and prompts are large |
| On a skipped case | **Not attached.** A skip holds no response for a provider to read |
| Credentials | Passed through `cmn.config.redact` first, which already walks a structure for credential-shaped keys |

**The skipped row was added 2026-10-08 and it is not a refinement.** A skipped
report is not a passing one, so the condition read `passed` alone and was
correct for exactly as long as a skipped case recorded nothing. Once a skip
began recording its own observation (`harness_test_taxonomy.md` section 7.4.1.2), every
quarantined case started filing a vendor report about a response nobody
received. `MQC_CMN_UNI_112050` asserts both halves: the observation is
published, because that is what gives the pass rate a skip to count, and the
report is not.

**The request is retained on every `DispatchOutcome`**, because the case's
verdict is not known while the observations are being taken: the passing
observations of a failing case are exactly the ones the report needs, and a
record kept only on a failing call could not produce them. The condition is on
the attachment, not on the record.

**It is an Allure attachment and not a file this project invents.**
`testing-standards.md` section 5 prohibits a hand-rolled summary file and names
Allure raw results as a standard format; an attachment is part of that format,
so the reproduction travels inside the contract rather than beside it.

### 5.4 The harness builds the record and the consumer attaches it

The harness owns no graded case, so the emission happens where the cases are,
through the arrangement the encoding and header rules already use.

| Here | There |
|---|---|
| `cmn.reporting` builds the records, purely. `cmn.pytest_support` stashes and publishes them from the reporting hook | `observe` records what the tiers measured |

**Pure builders, because the question is what the record says.** A function that
called into Allure could only be tested by running a reporter; one that returns
a mapping is tested by reading it.

#### 5.4.1 The emission is a reporting hook, not a call inside `observe`

**Corrected 2026-10-02, while wiring it.** This section first put the emission
in `observe` and the attachment in `observe_repeatedly`. Implementing that
established it cannot work: **`observe` holds only half of an observation.**

`assemble_observation` already states the split, and its own case says where the
halves meet: "Tier 3 never receives priority, so it cannot produce a complete
observation; the orchestrating test holds the case metadata and has no access to
what dispatch measured. **The reporting hook is where the two meet.**"

| Half | Held by | Fields |
|---|---|---|
| What was measured | `observe`, from the dispatch outcome | `engine`, `mode`, `requested_model`, `resolved_model`, `outcome`, `duration`, `output_tokens`, `taxonomy_code` |
| What the case is | The **pytest item**, from its markers and its module | `layer`, `priority`, `priority_conditions`, `family`, `requirement_ids` |

`observe` receives a configuration, not an item, so it cannot read a marker.
So `observe` **records** the measured half against the run, and the reporting
hook, which has the item, merges it with the case half and publishes.

**This also puts the vendor report in the right place.** A case's verdict is
known at report time and not inside the loop that takes its observations, and
the hook is the first point that knows whether the case failed.

**The chain was designed and entirely unconnected.**
`assemble_observation`, `emit_result` and `require_complete_result` all shipped,
all had cases, and had **no caller outside the test suite**. The emission was
not new machinery; it was the join the design had always described, and
`conftest.py` said so in prose from the day the metadata model was written: "The
reporting hook that assembles observations is not here yet."

**Connected 2026-10-03.** `cmn/emission.py` records what `observe` measured and
publishes it from the reporting hook; the consumer's `observe` records, and both
conftests clear at setup and publish at report. `MQC_CMN_UNI_112251` and
`112252` cover the hook against a recorder, and `112253` runs a real pytest
invocation with a real reporter and reads the result it wrote, which is the only
form of evidence that would have caught the original defect: every case about
the mapping passed while nothing published it.

| Verified by reading a real result | Value |
|---|---|
| `engine`, `mode`, `resolved_model` | Present, so a result is attributable to one model |
| `taxonomy_code` | A parameter **and** a label |
| `families`, `primary_family` | Present on a `SEC` or `TOOL` case, absent on `EVAL`, which is the gap `harness_test_taxonomy.md` section 11.5.1 carries |
| `vendor-report` | Attached on a failing case, carrying every observation with its request and response |

### 5.5 Every case carries its exchanges, passing or failing

Added 2026-10-20 at the project owner's instruction: "Ideally harness would log
the prompt, whether the test passes or not. So it's obtainable from the log."

**This reverses one row of section 5.3, for one attachment.** That section
attached the reproduction to a failing case only, on the ground that nothing is
filed about a passing one and prompts are large. The owner's ruling is that a
failure's prompt is needed to file it and a passing case's prompt is needed to
judge whether a failure elsewhere is a false positive, which is the review that
found the consumer's `154511` was one. The `vendor-report` attachment is
unchanged; this is a second one.

**`exchanges`, attached to every case that dispatched anything**, one entry per
observation in index order:

| Field | Holds |
|---|---|
| `request`, `response` | The candidate request as sent and the response as normalized, credentials redacted as in section 5.3 |
| `screen` | Whether it aborted, and each vector with the text it matched |
| `assertions` | Each check with whether it passed and what it found |
| `judge` | The judge prompt (`tier3_evaluation.md` section 4C.6) and each criterion's score and rationale, or `not_judged` with the reason no request was sent |
| `passed`, `taxonomy_code` | The observation's outcome and its code |

**Not on a case that dispatched nothing**, a quarantined or environmental skip:
there is no exchange to show. **An Allure attachment, as section 5.3 decided**,
so it travels in the published artefact and no file format is invented.

**The consumer records the evaluation beside the call.** `record_observation`
takes the result as a third argument, and the reporting hook builds the
attachment with `cmn.reporting.exchange_report`, a pure builder as section 5.4
requires.

| Case | Asserts |
|---|---|
| `112419` | The report carries each observation's request, response, screen matches, checks, and the judge prompt with its scores, or why it was not judged, with credentials redacted |
| `112420` | A passing case and a failing case each attach `exchanges`; a case that dispatched nothing attaches none, and the vendor report still attaches on a failure only |

#### 5.5.1 A case whose every request failed attaches its exchanges too

Added 2026-12-05, found while designing the run diagnostics
(`tier2_execution.md` section 7.15.11).

**What was wrong.** The table above says `exchanges` is attached to every
case that dispatched anything, and `publish_result` attached it only where an
observation held a response. A case whose every candidate request failed, a
504 at the deadline or a 400 rejecting the request, was recorded with its
request and every HTTP attempt and published neither. **It is the case a
reader most needs**: with no response, the request as sent is what is
compared against the provider's current API reference, and an API that
changed shows there and nowhere else.

**So the condition is a dispatch, not a response.** An observation whose
outcome carries a request or a wire attempt dispatched something, and its
case attaches `exchanges`, carrying `request`, `wire_attempts` with each
status and the provider's error body, `response` as null, and the code it
skipped on. A case that dispatched nothing, a quarantined case or one skipped
behind a stopped judge, records no outcome and still attaches none.

**What reaches the artifact is redacted wherever it sits.** The HTTP attempts
were already redacted as they were recorded (`tier2_execution.md` section
7.15.2): headers by name and by value, the URL without its query, the error
body scrubbed. `cmn.config.redact` covered the rest by exact field name only,
which missed a field called `x_goog_api_key` or `authorization` and any key
pasted inside a longer text. It now replaces:

| What | Replaced when |
|---|---|
| A field's value | Its name is in `FORBIDDEN_KEYS`, reads as a credential to `credential_shaped_name` (`API_KEY`, `X_GOOG_API_KEY`, `ACCESS_TOKEN`), or is `authorization`, `proxy_authorization`, `cookie`, `user`, `user_id` or `username` |
| Part of a text | It carries an issued credential's prefix (`cmn.credentials.credential_value_pattern`), or is the value of a credential read from the environment (`cmn.log_scrubbing.credential_values`) |
| The user and password in a URL | Always: `https://name:secret@host` becomes `https://[REDACTED]@host` |

**A field counting tokens is not a credential**: `max_tokens` and
`thinking_tokens` end in a plural, which the name pattern does not match, and
a case asserts they survive.

| Case | Asserts |
|---|---|
| `400009` | A case whose every request failed attaches `exchanges` with its request, its attempts and a null response, whether its report is a skip or a failure |
| `400010` | A credential-shaped field, an issued key inside a text, an environment credential's value and a URL's user and password are each replaced, and `max_tokens` and an ordinary prompt survive |

#### 5.5.2 A calibration case attaches its exchanges

Added 2026-12-09.

**What was wrong.** A calibration case sends one judge request per sample
and attached no exchanges, so a calibration run's report held no judge
attempt and the run's request durations counted none. It held none on
2026-12-03. **Why:** `publish_result` attaches what a case recorded with
`record_observation`, and a calibration case records no observation. It
evaluates authored samples, so there is no candidate call to record. And
where the judge could not be reached, `calibrate_sample` raised and dropped
the sample's result with its attempts, which made the timeout the attempts
exist to explain the one run they were missing from.

**So the calibration case attaches its own.**
`cmn.reporting.calibration_exchange_report` builds one exchange per sample,
in the order they were evaluated, and `cmn.emission.attach_calibration_exchanges`
counts it into the run's request durations and attaches it as `exchanges`,
as `attach_exchanges` does for a graded case.

| Field | Holds |
|---|---|
| `sample_id` | The sample |
| `request` | Null: no candidate was asked |
| `response` | `{"text": <the sample's authored response>}` |
| `passed` | Whether our checks and the judge both agreed with the sample |
| `taxonomy_code` | The harness code where the judge was asked and nothing came back, null otherwise |
| `screen`, `assertions`, `judge` | As a graded exchange carries them, the judge with its prompt, its scores and its `wire_attempts` |

**Passing or failing**, as section 5.5 attaches a graded case's, since a
duration is a measurement whatever the verdict. **An unjudged sample keeps its
result**: `calibrate_sample` raises `evaluation.calibration.CalibrationUnjudged`,
a `ValueError` carrying the message it always raised and the sample's outcome,
so the caller attaches it with every sample measured before it and then
skips. Whether a run commits the timings it attached is the consumer's
workflow's decision, not this one's.

| Case | Asserts |
|---|---|
| `400012` | A calibration report carries one exchange per sample with its authored response, a null request, whether it agreed, and the judge's prompt, scores and attempts, and attaching it counts the judge's attempts into the run's durations |
| `114712` | A judge that cannot be reached raises `CalibrationUnjudged`, its message led by the harness code, carrying the sample's result with the judge's attempts |
| `460087` | The timings extractor reads a calibration report's judge attempts as judge timings |

### 5.6 A run states which model it measured, in both artifacts

Added 2026-10-29 at the project owner's instruction: "when regression job
against model runs we need to get the model id for reports, otherwise reports
are useless. This way when comparing job run results, model is also a key
factor, especially, if what was not working before starts working."

**Two runs are comparable only where each says what produced it.** The question
a later comparison asks is whether a result moved because this project changed
or because the provider did, and nothing in a report answers it unless the
report carries the model.

#### 5.6.1 What each artifact carried, measured

| Artifact | The model it measured against |
|---|---|
| Allure raw results | **Present.** `published_fields` publishes `resolved_model` per case, through `observation_parameters` (section 5.2.1) |
| The generated Allure report | **Absent.** Nothing writes an `environment.properties`, so the site has no environment block at all |
| **JUnit XML** | **Absent.** Nothing in either repository calls `record_testsuite_property` or `record_property` |

**The absent one is the one a collector parses.** `testing-standards.md`
section 5 names JUnit XML first in the artifact contract and leaves durable
history to something outside this repository collecting it, which is the
arrangement the project owner confirmed on 2026-10-29: a JUnit report can be
parsed into a database, and that database is not part of this project. **What
this project owes that collector is provenance in the file**, and the file did
not have it.

#### 5.6.2 Run-level, because a run is one engine

**`record_testsuite_property`, which is session-scoped and writes a
`<property>` under the root `<testsuite>`.** Each run records its engine, the
model it requested, and the version the provider served.

| | `record_testsuite_property` | `record_property` |
|---|---|---|
| Scope | The run | One case |
| Under the default `xunit2` family | **Compatible**, stated in pytest's own fixture | **Warns**, and needs `legacy` or `xunit1` |

**So per-case provenance in JUnit would cost a format downgrade, and buys
nothing here.** Every run in the shipped topology names one engine and one
mode: `--engine` takes a single value and the regression run is one call per engine. A
run that somehow served two models publishes `resolved_models` already, which
is the unsound-run condition section 4.9.6 gates on rather than a case to
report per test.

**`RunMetadata` already holds what is written.** It carries `resolved_models`
per engine and the selection, so this is an emission of a record that exists
rather than a new one, which is the same relationship section 5.2 draws between
the values and when they exist.

#### 5.6.3 The report a person reads gets the same facts

An `environment.properties` is written into the results directory before the
report is generated, carrying the engine, the mode, the requested and served
models, and the harness commit. **Allure builds its environment widget from
that file and from nothing else**, so its absence is why a published report
names no model today.

**It is a rendering of the same record, not a second one.** Section 5.1 is the
instance of the opposite: one field reached the artifact while the section
claimed all of them did, which is what a second source of truth produces.

#### 5.6.4 What a run spent, by role, in the same two artifacts

Added 2026-11-11. **A run's spend was a single figure in memory**: the
session's `spent` summed the candidate and the judge, and nothing wrote it
anywhere, so a published run said nothing about what it cost or which role
cost it. Where both roles share a provider key, the provider's bill cannot
separate them either.

**Five fields, written after the last case**, when the totals are final:

| Field | Holds |
|---|---|
| `candidate_spend_usd` | What the candidate's responses cost |
| `judge_spend_usd` | What the live judgements cost |
| `total_spend_usd` | The two together, which is what `--max-spend` is held against |
| `max_spend_usd` | The ceiling, or `none` where the run set none |
| `unpriced_models` | Models a response reported that the price table does not price, or `none` |

**Priced with `cmn.pricing.cost_of`, at the session's date**, from the tokens
each response reported and the model it reported serving. The three spend
fields read `unpriced` where the run loaded no price table, which is a run with
no ceiling: it priced nothing, and zero would read as a run that cost nothing.
Values carry four decimal places, finer than any one request's cost.

**The same two renderings as provenance.** `cmn.pricing.spend_fields` builds the
mapping; `cmn.pytest_support.publish_run_spend` records it as JUnit properties
under the root element with the `mqc.` prefix, and rewrites
`environment.properties` with the provenance fields followed by these, so the
Allure environment block shows both. **Session scope again**, for the reason
section 5.6.2 gives; the consumer's session fixture calls it after its yield,
which pytest runs before the JUnit report is written.

**Only artifacts carry it.** No tracked file records a run's spend: the figures
belong to one run, and a committed total would be history in a file that
describes the current state.

##### Failed attempts are counted beside the spend, never priced as free

Added 2026-11-21 at the project owner's instruction: "we don't know if they
are charging tokens for requests that generate http error responses. best not
to assume".

**The spend fields price answered calls only**, since a failed attempt usually
reports no usage (`tier2_execution.md` section 7.7.3). A provider billing a
failed request would make `total_spend_usd` an understatement, and nothing in
the artifact said how large it could be. **Two fields join the five**, counted
from the wire record of section 7.15:

| Field | Holds |
|---|---|
| `candidate_failed_attempts` | The candidate's wire attempts whose status was not 2xx or which raised before a response, the SDKs' own retries included |
| `judge_failed_attempts` | The same, for the judge |

**A count, not a price.** Pricing them would assume a rate nobody has
measured; the count is what a reader reconciles against the provider's
console, and zero means none happened rather than that they were free.

`MQC_CMN_UNI_450012` asserts both counts reach both artifacts with the SDKs'
retries counted, and `450013` that a run with no failed attempt publishes 0
for each rather than `none`.

`MQC_CMN_UNI_450007` and `450008`, `MQC_REQ_HAR_CMN_0250`. The split by role is
`tier2_execution.md` section 7.7.3.

#### 5.6.5 A run states the runner it ran on

Added 2026-11-20 at the project owner's instruction, after grok's forbidden
tool calls appeared only in runs on `windows-latest`. **The two runners could
not be compared on what they had installed**, because dependencies install
quietly against version ranges and nothing recorded what was resolved.

**Recorded once per run, at configuration, with the provenance**, since one
job runs on one runner and installs once. The fields join the provenance
mapping and so reach both artifacts by the path section 5.6.2 already uses:

| Field | Holds |
|---|---|
| `runner_os` | `platform.system()`, such as `Windows` or `Linux` |
| `runner_os_release` | `platform.release()` |
| `runner_machine` | `platform.machine()` |
| `python_version` | `platform.python_version()` |
| `package_openai`, `package_anthropic`, `package_google_genai`, `package_httpx`, `package_httpcore` | Each version as installed, read with `importlib.metadata` |

**A package that is not installed reads `absent`**, never an empty value,
for the reason section 5.6.1 gives `unrecorded`: an empty field reads as a
record that failed rather than a fact.

**What each call sent is recorded per attempt instead**, with each exchange
(`tier2_execution.md` section 7.15), and this section is the context those
attempts are read in.

`MQC_CMN_UNI_450009` to `450011`, `MQC_REQ_HAR_CMN_0268`.

---

## 6. RTM Integrity

Two matrices (`rtm_harness.csv`, `rtm_model.csv`), loaded through Tier 1's CSV loader, so they are validated data rather than documents someone maintains.

| # | Check | Gap type |
|---|---|---|
| T1 | Every requirement has an RTM row | Traceability: the matrix is stale |
| T2 | Every RTM row names at least one test | **Coverage: nothing verifies it** |
| T3 | Every test named in the RTM exists in the suite | Stale reference |
| T4 | Every test carrying `requirement_ids` has a matching row | Untracked coverage |
| T5 | Every `families` value matches the cases named in the same row | **Derived data restated wrongly** |
| T6 | Every requirement identifier is declared exactly once | **A second row silently replacing the first** |
| T7 | Every test the suite collects is named in some RTM row | **Untraced coverage: a case runs and no requirement claims it** |

Two directions, structurally identical to Tier 1's R2 and R3 one level up: every declared thing must be verified, and every verification must trace to something declared.

#### 6.0.1 T7 is invoked on its own, and T4 is not a substitute

Added 2026-10-01, after two inventoried consumer cases ran untraced and
the preconditions stayed green.

**T4 asks a test what it claims and T7 asks the suite what it contains.**
T4 reads `requirement_ids` off a test and checks the matrix has a matching
row, so a test that declares nothing satisfies it by declaring nothing.
That is the self-consistency problem one level down: the subject supplies
the evidence. T7 takes the collected suite, which no part of the matrix
produced.

| | Input | A test traced to nothing |
|---|---|---|
| T4 | What the test declares | **Passes**, if it declares nothing |
| T7 | What the suite collects | Reported |

**It is therefore not part of `check_matrix_integrity`.** The other six
run against whatever rows and sets a caller supplies, which is what lets
them be exercised against synthetic fixtures. T7 is only meaningful
against the **complete** collected suite, and a partial set makes it
report every test the caller left out. `untraced_tests` is public and
called by the two repository-level cases that can supply one,
`MQC_CMN_UNI_112313` and `MQC_CAS_UNI_115602`.

#### 6.0.2 Each check runs against the shipped matrix from a source the matrix did not produce

Added 2026-11-01. **A check is worth running against the real file only where
its second input comes from somewhere else.** Section 10.11 records what
happens otherwise: `112312` derived every input from the matrix it was checking
and four of its five checks became tautologies.

**The sources exist, and `cmn/trace_sources.py` reads them.** One module, one
implementation, called with each root, which is the arrangement the encoding,
annotation, header, naming and citation rules already use.

| Check | Second input | Where it comes from |
|---|---|---|
| T1 | The requirements the plan declares | `plan_requirements`, reading the test plan |
| T2 | None | The rows alone |
| T3 | The tests the suite defines | `collected_test_names`, parsing the suite |
| T4 | What a test claims for itself | **Nowhere. Nothing records it** |
| T5 | Each case's evaluation family | The corpus, in the case repository only |
| T6 | None | The rows alone |
| T7 | The tests the suite defines | As T3, through `untraced_tests` |

**So `112312` supplies the plan and the suite and asserts that no check
reports anything.** Five of the seven are then live against the shipped harness
matrix, and the two that abstain abstain for a reason stated here and asserted
elsewhere rather than by omission.

| Abstains | Because | Asserted by |
|---|---|---|
| T4 | No test in this project declares the requirements it claims, and section 6.0.1 is why that is not worth adding: a test that declares nothing satisfies T4 by declaring nothing, and T7 already asks the question from the side that cannot be gamed | `112324` and `112313` take T7's side of it |
| T5 | The harness matrix carries no families column, families applying to graded cases and the harness having none | `112311`, and `MQC_CAS_UNI_115415` runs T5 on `rtm_model.csv`, which does carry one |

**The parsers are shared rather than restated.** `112229` compares the plan
against the matrix in the direction T1 does not cover, a requirement traced and
stated nowhere, and it read the plan with a regex of its own until this change.
Two parsers for one file disagree the first time the file's shape changes, and
the rule the second one was re-implementing was T1.

**`collected_test_names` reads the syntax tree, and `400003` is why that
matters.** A module may carry `def MQC_...` inside a string literal, and this
repository has two deliberately: a traceability case exercising a stale
reference, and the dependency cascade's fixture sub-suite. Neither is a test
the suite collects, so a reader matching text would hand T3 and T7 two names
the suite does not define and T7 would report them as untraced.

**That property had only incidental coverage** while the parser was a private
helper in a test module: the embedded literals happen to exist, so `112313`
would have failed had the parser collected them. A case asserting it directly
is what keeps the property once the literals move or go, and the parser is
production code now.

### 6.1 Matrix schema

Specified here because the matrices are **loaded through the CSV loader**, so their columns are a schema like any other and the loader's rules apply: a blank cell takes the declared default, an unknown column is rejected, and no value is type-inferred.

| Column | Present in | Carries |
|---|---|---|
| `requirement_id` | Both | `MQC_HAR_*` or `MQC_MDL_*` |
| `requirement_text` | Both | The requirement as the plan states it |
| `source` | Both | Provenance, so a self-authored requirement is distinguishable from an inherited one |
| `category` | Both | Where the requirement comes from: a module and section for the harness, a requirement domain for the model |
| `families` | **Model only** | The evaluation families whose cases exercise it, semicolon separated |
| `test_ids` | Both | Covering tests, semicolon separated |
| `retired_test_ids` | Both | Tests that once covered it and were retired, semicolon separated. Section 6.1.2 |
| `notes` | Both | Why the row reads as it does, where that is not obvious |

#### 6.1.1 Why the model matrix carries families and the harness matrix does not

**Families apply to graded cases only**, per `harness_test_taxonomy.md` section 11: a precondition tests the harness, which performs no task. The column would be empty in every harness row, and an always-empty column teaches a reader to ignore a column.

The two files therefore share one schema with `families` optional, and the harness file **omits the column rather than carrying it blank**. That needs no special case: an absent optional column takes its declared default, which is the rule `MQC_ING_UNI_111203` covers. Two schemas would have been the alternative, and two schemas for one matrix format is the drift this section exists to prevent.

**The column exists because coverage is read per family, not only per requirement.** A requirement covered by three families has survived a change of domain; one covered by a single family has been observed once in one setting and may hold only there. That distinction is the whole subject of `model_evaluation_test_plan.md` section 4.4, which lives in `AP-Model-QC`, and without this column it is visible in the case inventory and invisible in the matrix that exists to report coverage.

**`families` is derived, never authored.** It is the distinct families of the cases named in `test_ids`, so it cannot disagree with the inventory. A hand-maintained copy would be a second statement of one fact, which is the drift this project has already corrected three times.

#### 6.1.2 A retired test stays in its requirement's row, in a column of its own

Decided 2026-10-16 by the project owner, when sixty parametrised harness
identifiers were retired and split (`harness_test_taxonomy.md` section 1.1).
**A retired test used to leave the matrix entirely**: `test_ids` may name only
tests that exist, so a requirement's coverage history survived only as prose in
`notes`, and only where somebody wrote it.

**`retired_test_ids` keeps that history structured.** The column lists every
test that once covered the requirement and was retired. **When and why, and
what replaced it, stay in the design inventory's struck-through row**, so each
fact has one home and the matrix states only which retired tests covered which
requirement.

| A name in `retired_test_ids` must | Because |
|---|---|
| Not be collected | A retired test that still runs is not retired |
| Appear struck through in a design inventory | The inventory carries the date and the reason |
| Not also appear in `test_ids` of any row | One test is either active or retired |

**Optional and blank by default**, under the loader's rules above, so a row
nothing was ever retired from needs no value. Both matrices carry the column,
because the parser is shared and a retirement can happen in either repository.

---

## 7. CLI Contract

| Flag | Values | Default | Recorded in metadata |
|---|---|---|---|
| `--engine` | Any engine on the roster, `config/engines.yaml` | `gemini` | ✓ |
| `--mode` | `live`, `replay` | `replay` | ✓ |
| `--priority` | Comma-separated `0`-`4` | all | ✓ |
| `--with-prerequisites` | flag | off | ✓ |
| `--golden-rules` | Path | repo default | ✓ as content hash |
| `--extra-columns` | `reject`, `drop` | `reject` | ✓ |
| `--judge-on-failure` | flag | off | ✓ |
| `--as-of` | ISO date | today | ✓ |

**Every flag that can change a result is recorded in result metadata.** A run that dropped three columns, replayed instead of executing live, or used a revised rule set must be distinguishable from one that did not. This is the same principle as A6 (replay marking) and A8 (resolved model version), applied to the invocation itself.


### 7.1 Two surfaces, one option registry

The flags reach the harness through two entry points, and they must not drift.

| Surface | Mechanism | Used for |
|---|---|---|
| Test execution | `pytest_addoption` in `conftest.py` | Running the suite |
| Standalone tool | `argparse`, with subcommands | Verdict, reporting, RTM checks |

**`pytest_addoption` is argparse-backed**, so the execution flags gain autogenerated help through `pytest --help` without a second parser competing for `sys.argv`. `choices` is declared on every enumerated flag, so a typo fails at parse time with the valid values listed rather than deep inside a run that has already spent quota.

**Options are defined once in a registry** that both entry points consume. Two hand-maintained definitions of `--mode` would eventually disagree, and the symptom would be a report contradicting the run it describes.

#### 7.1.0 A registry entry nothing reads is worse than a missing flag

Specified 2026-09-29, after three were found in one area.

Registering an option adds it to `pytest --help`, to the table at section 7, and
to whatever documentation quotes it. **None of that makes anything read it.**

| Flag or field | Found | What a run did |
|---|---|---|
| `--max-spend` | Declared, never read | Accepted a ceiling that could not stop a request |
| `--priority` | Declared, quoted in `testing-standards.md` section 2 as a worked example, **never read** | Named a band, ran every band, reported as a band |
| `rule_set_hash` | Declared, serialised by `as_fields`, **never computed** | Emitted the empty string for "which rules produced this" |

**The failure mode is the same in all three and it is not a crash.** The flag
parses, the run proceeds, and the result is reported under a description of
itself that is false. A missing flag fails loudly at parse time; a declared one
that nothing reads produces a confident wrong answer, which is the error class
this project keeps finding and the reason section 7.1 exists at all.

**"Is it read" cannot be the check, and the first attempt at this section said
it was.** `configure_invocation` reads every registered option generically to
build the invocation record, so every flag is read, including the three above.
Narrowing it to "is it read specifically" fails too: `--priority` had no
`getoption` call of its own, but `priority` is read as an attribute throughout
the suite, so any name-based heuristic scores it consumed. Measured against the
two known defects, that check would have passed both.

**So the rule is the inventory principle, applied to flags: every registered
option is named by at least one case.** A flag that no case exercises is a flag
nobody has established does anything, which is exactly the state all three were
in.

| Flag | Was it read? | Named by a case? |
|---|---|---|
| `--max-spend` | Yes, generically | **No** |
| `--priority` | Yes, generically | **No** |

That is checkable without heuristics, and it fails for the right reason: not
"this code looks unused" but "nothing demonstrates this works".

**It does not prove the flag is wired correctly**, only that something claims
to exercise it. A case can still be vacuous, which is what injection testing is
for. It moves the failure from silent to arguable, which is the most a
structural check can do.

**Coverage is owned per flag, because neither repository can see both test
trees.** The harness must not read the case repository, and the installed wheel
ships no tests, so a check on either side alone can only ask about its own
cases. Measured: five flags are exercised by harness cases, five by consumer
cases, and a harness-side check demanding the whole registry would need eleven
exemptions out of sixteen, which is a permitted list wearing a check's clothes.

So `config/flag_coverage.yaml` declares, per flag, which side is responsible:

```
--engine:       {owner: harness}
--case-index:   {owner: harness}
--judge-on-failure: {owner: consumer}
--tag:          {gap: {reason: "...", expires_on: 2026-11-30}}
```

**The gap form is shown and no flag currently takes it.** Every declared gap is
closed as of 2026-10-04, `--tag` last; the shape stays documented because the
next flag that cannot be covered yet needs somewhere to say so. An earlier
version of this illustration named `--case`, which was retired in §7.8.4, and
an `--out-dir` gap that had already closed: an example is as liable to go stale
as a claim.

Each repository asserts only what it owns. The file ships as package data, so
both read one declaration rather than two that drift.

**A gap is declared, dated and expires**, which is the treatment
`quarantine.yaml` gives a case and for the same reason: without an expiry, the
list is where inconvenient flags go to be forgotten, and the check stops meaning
anything because everything unproven has left its denominator. An expired entry
fails the run, which forces the decision to be made again rather than to lapse.

**Nine of sixteen flags are gaps as this is written**, including the two that
produced this section. That number is the finding, not a defect in the check.

`MQC_CMN_UNI_112522` enforces the harness half, reading the shipped registry and
declaration rather than a permitted list of its own.

##### 7.1.0.1 Three gaps read, and two of them were the same defect again

Added 2026-10-01, reading the code behind each dated gap rather than restating
what was unknown about it.

| Flag | Registered | Behaviour exists | Connected |
|---|---|---|---|
| `--extra-columns` | Yes | **Yes**, `ingestion/loaders.py` `unknown_columns` | Since 2026-10-02, `tier1_ingestion.md` section 4.6 |
| `--out-dir` | Yes | Since 2026-10-02 | Section 7.1.0.2 |
| `--tests` | As a workflow input | In the workflow | Not a pytest flag |

**`--extra-columns` is the third instance of what produced this file.**
`--max-spend` accepted a ceiling that could not stop a request and `--priority`
named a band and ran every band. This one names a column policy, is recorded
into the invocation record, and reaches no code, while the loader that
implements reject and drop sits beside it. **A run can therefore record a
policy it never applied**, which is the same shape as the two that came before:
not a missing feature, a claim in the record that nothing backs.

**`--out-dir` has no unwired implementation behind it**, which makes it a
different question. pytest's own `--junitxml` and `--alluredir` write the
artifacts and are what the workflows pass. So either the flag gains behaviour or
it is retired and section 7.3 loses its row, and that is a decision rather than
a defect to fix.

**Corrected 2026-10-02, and the error is worth keeping.** Reading the flag
against the workflows established that the artifacts did get written; reading it
against `testing-standards.md` section 5 establishes that **four invocations
write only one of the two the contract mandates**. The decision was real and
section 7.1.0.2 takes it. The claim that no defect sat behind it came from
scoping the question to the flag instead of to the contract the flag serves.

**`--tests` is not a pytest flag at all.** The debug workflow translates it into
a selection before pytest starts, so no case in either tree can pass it. What is
coverable is the translation, which belongs to a workflow case.

**The expiry on the first two moved to 2026-10-31**, matching `--max-spend`.
Each is now a known defect or a known decision rather than an unread gap, and a
dated absence whose reason has been superseded should not sit for another month
behind the old date.

##### 7.1.0.2 `--out-dir` names the directory both mandated artifacts go in

Implemented 2026-10-02. **This section corrects what 7.1.0.1 said about the
flag**, which was that it had no unwired implementation behind it and so posed a
decision rather than a defect. The decision was real; the absence of a defect
was not.

**Both artifacts are mandated, and `testing-standards.md` section 5 is where.**
"The Contract Is The Artifact ... Emit **both** JUnit XML and Allure raw
results." They are not two renderings of one result to pick between, because
they are read by different people for different purposes:

| Artifact | Read by | For |
|---|---|---|
| JUnit XML | Developers and QA | Triaging a failure: durable, per-test, and parsed by every CI interface without configuration |
| Allure raw results | Reporting and release review | Steps, labels, severity and parameters, which is what a report is assembled from and what readiness is judged against |

Dropping either does not lose a format, it loses a reader. A run with no Allure
results produces no report, and a release question answered from JUnit alone is
answered without the evidence section 5 exists to require.

**Four invocations emit JUnit and no Allure**, which is the defect 7.1.0.1
missed by reasoning about the flag in isolation instead of against the contract:

| Invocation | `--out-dir` | `--junitxml` | `--alluredir` |
|---|---|---|---|
| `debug-failures-on-demand.yml` | Yes | Yes | **No** |
| Consumer `debug-cases-on-demand.yml` | Yes | Yes | **No** |
| `regress-consumers-on-merge.yml`, deterministic gates | No | Yes | **No** |
| `regress-consumers-on-merge.yml`, graded replay | No | Yes | **No** |
| `diagnose-on-demand.yml` | Yes | Yes | Yes |
| Every gating workflow in both repositories | No | Yes | Yes |

The gating paths were correct throughout. **The half-emitting invocations are
the debug, diagnostic and consumer-regression paths**, which is the worst place
for it: those are the runs someone reaches for when something has already gone
wrong, and they are the runs that arrive without a report.

**Implementing the flag closes the first two by itself.** Both debug workflows
already pass `--out-dir`, so a flag that derives the Allure destination makes
them emit both without either workflow changing. That is the argument for
implementing rather than retiring, and it is a stronger one than the tidiness
argument this section first carried.

**It derives each mandated destination the caller did not name.**

| Given | JUnit lands at | Allure lands at |
|---|---|---|
| `--out-dir d/` | `d/junit.xml` | `d/allure-results` |
| `--out-dir d/ --junitxml=e/x.xml` | `e/x.xml`, explicit wins | `d/allure-results` |
| `--out-dir d/ --alluredir=e/a` | `d/junit.xml` | `e/a`, explicit wins |

**Explicit may redirect one artifact and never suppress the other**, which is
why the two destinations are resolved independently rather than as a pair. The
consumer-regression steps are the case that requires it: they give each JUnit
file a distinct name so four matrix legs do not overwrite one file, and they
must keep those names while gaining Allure. A flag that stepped aside entirely
once any artifact flag appeared would leave them exactly as they are.

**Set when the run is configured.** The JUnit plugin builds its writer in its
own `pytest_configure`, so a conftest hook is early enough to redirect it and
nothing later is. Confirmed by writing an artifact to a named directory before
this design was settled, rather than assuming the hook order.

**Guarded on the Allure plugin being loaded.** `allure-pytest` is a `[dev]`
dependency and the consumer installs the harness `--no-deps` in one path, so the
option may be absent. A missing plugin means no Allure flag to set, not a
failure: the plugin's absence is the operator's choice and this flag does not
overrule it.

**It names a directory and not a file**, because two artifacts go in it and
section 5 permits a third. A flag naming one file would need a sibling per
format, which is the duplication it exists to remove.

##### 7.1.0.3 The mandate was right and nothing established it was met

The four half-emitting invocations sat in plain sight across both repositories
because **no check reads what a workflow passes to pytest against section 5's
requirement**. `112522` asks the opposite question, whether a registered flag is
named by any case, and every artifact check downstream reads artifacts that were
produced rather than asking whether they all were.

`112525` scans every workflow in both repositories and fails an invocation that
emits one mandated artifact without the other, counting `--out-dir` as
supplying both. **A negative case**, because the positive it would replace,
these workflows running at all, was passing while four of them emitted half the
contract.

**This is the seventh instance of the shape this file keeps recording**, and the
first where the thing nothing established was a written standard rather than a
flag: a ceiling that stopped nothing, a band selector that selected everything,
a column policy wired to nothing, an assertion covering one of two halves, a
gate that could not start, an identifier deduplicated away, and now a mandate
with no reader.

##### 7.1.0.4 A flag a document names is a flag something declares

Added 2026-10-22, closing the absence section 7.7.5 records: "a comparison
between the flags a design names and the registry, which does not exist in
either direction for prose tables".

**Section 7.1.0 asks whether a registered flag does anything.** This asks the
other direction, whether a flag a reader is told to type exists at all.

| | Asks |
|---|---|
| Section 7.1.0, through `flag_coverage.yaml` | Every registered flag is named by a case |
| This section | Every flag a live document names is declared by something |

**Four reached a document with no declaration behind them.** `--module` and
`--tag` sat in section 7.1.2's selection table and in no registry, found on
2026-10-03 by reading. The check found the other two on its first run:
`--log-level` sits in section 7.1.1's diagnostic table beside three registered
flags and is pytest's own flag rather than one of ours, and the case
repository's `consumer_ci.md` sent a reader to the withdrawal flag under a
name `tools/findings.py` has never declared, its flag being
`--hold-unreproduced`.

**This section applies to itself**, which is why the dead name is described
rather than written. A document naming it would carry the defect it reports,
as `code-style.md` section 7.3 records of a document describing a dangling
citation.

**The rename is the costlier shape.** A flag that never existed fails the
moment somebody types it, and they look at the document. A flag that was
renamed fails identically and sends the reader to look for their own mistake,
because the document describing the behaviour is the thing that is wrong.

###### What declares a flag

| Declaration | Read from |
|---|---|
| The pytest option registry | `cmn.options.registered_options`, one registry for both repositories |
| A script of this repository | Its own `add_argument` or `addoption` call |
| Something outside this repository | `cmn.flag_citations.FOREIGN_FLAGS`, naming what owns each flag |
| A flag of ours, retired | `cmn.flag_citations.RETIRED_FLAGS`, naming the date and the section |

**Parsed rather than matched.** A script's declarations are read from its
syntax tree, for the reason `112202` and `112226` parse: a file describing
this rule names these strings, and a substring check reports itself.

###### The foreign registry is not a declared gap, and carries no expiry

`--junitxml` belonging to pytest is a permanent fact rather than an absence
somebody will close. The idiom `cmn.declared_gaps` enforces, a reason and a
date, would be wrong here: an entry that lapsed would report pytest as a
defect on a Tuesday. What an entry carries instead is **what owns the flag**,
which is the fact a reader needs in order to check it.

| Registry | An entry carries | Expires |
|---|---|---|
| `flag_coverage.yaml`, `module_runway.yaml` and the rest | A reason and a date | Yes, by design |
| `FOREIGN_FLAGS` | The program or script that owns the flag | **No. It records what is true of something else** |

**Two entries are the other repository's scripts**, and that is the split
rather than an exception to it. A harness design names `--case-branch`, which
`AP-Model-QC` declares in `tools/harness_pin.py`, and the case repository's
`CLAUDE.md` quotes `tools/refresh_file_dates.py --root .`, which the harness
declares and the wheel does not ship. Neither root can resolve the other's
scripts, so each is declared by name with its owner, which is the boundary
`code-style.md` section 7.3 already handles for a citation naming the other
repository's document.

###### A retired flag stays resolvable, and history is not read

`--case` was retired on 2026-10-03 and section 7.8.4 records it. **Twelve live
lines still name it**, every one of them describing the retirement, and that
is correct: an identifier stays retired rather than being erased, so a reader
of stored history can resolve what they find. The registry is what makes it
resolve, and it is one entry rather than a rule about how such a line is
worded.

`CHANGELOG.md` and `CLAUDE_LOG.md` are not read at all. They record what was
true when they were written, and rewriting a progress record to agree with a
later state is the one thing it must not do, which `testing-standards.md`
already states about the word for an instrument defect.

###### Enforced, not remembered

`cmn.flag_citations.undeclared_flags` reports every flag a live document names
that none of the four declarations above holds, naming the document, the line
and the flag. `MQC_CMN_UNI_400000` through `400002` and `MQC_CAS_UNI_115779`
call it with each root, the one-implementation-two-callers arrangement
sections 7.2, 7.3, 7.4 and 7.5 of `code-style.md` already use.

**`MQC_CMN_UNI_400000` is the first identifier in a declared partition**
(`harness_test_taxonomy.md` section 3.2.1.5). The partition was declared the
same day with nothing in it, which left `select_blocks` reading digits no
identifier carried and one injection of six uncaught. This is the first case
the record resolves rather than the digits.

#### 7.1.1 Diagnostic runs

Troubleshooting and hotfix verification need a single case run from a terminal, not a CI pipeline.

| Flag | Purpose |
|---|---|
| `--tests <ID>[,<ID>]` | Select cases by identifier, or `@file` for a list (§7.8). **Replaced `--case`, retired 2026-10-03** |
| `--observations <N>` | Override the configured observation count |
| `--escalate-to <N>` | The total observations a failing case escalates to, five by default (section 4.9.2.3) |
| `--log-level <LEVEL>` | Raise verbosity for the run. **pytest's own flag** rather than one of ours, so the registry does not hold it (section 7.1.0.4) |
| `--out-dir <PATH>` | Write artifacts somewhere a real run will not be overwritten |

**`--tests` validates the identifier**, which is what it was retired for rather than renamed. `pytest -k` on an unknown name selects zero tests and does not fail, the same silent-success class as the empty run V6 exists to catch. An unknown identifier is an error naming it, not a run of nothing reporting success. The paragraph said `--case` in the present tense for nineteen days after the row above retired it, found 2026-10-22 while reading every flag these documents name.

**`--observations` matters for cost.** A4 gives every case three observations; troubleshooting usually needs one, and in live mode three spends triple the quota to answer a question one answers.

**A diagnostic run may skip preconditions.** The operator knows the harness works and is debugging one case. CI must never do this, which is why the next rule exists.

#### A diagnostic run produces no verdict

It returns pytest's own exit status and **never a verdict code**.

Without this, a rerun of one passing case would exit 0 through the same path a full gated run uses, and nothing would distinguish them. A reviewer, or the operator a week later, could read a diagnostic green as a suite green. With it, **a verdict requires a gated run by construction**.

Two supports:

* **Run context is recorded** as `ci`, `ci_debug` or `local`, alongside a derived `gated` flag. This follows A6: record what varied rather than suppressing it, so a diagnostic artifact is self-describing.
* **The verdict tool refuses artifacts marked ungated**, exiting 4. A diagnostic run's output cannot be turned into a green verdict later, including by someone who does not know where it came from.

#### `gated` is derived, not set

There is **one** condition, not several that could drift apart:

> A run is gated if and only if `selection_mode` is `full`, `change_scoped` or `band`, **and** preconditions executed, **and** `run_context` is `ci`.

Everything else follows. A diagnostic run skips preconditions, so it is ungated. A manual selection is ungated whatever else is true. A debug run is ungated on the third condition regardless of the first two. The verdict tool then needs a single refusal rule rather than one per way of producing an ungated run, and a future fourth way of bypassing gates inherits the behaviour without a new rule.

**The third condition was added after the second one proved insufficient.** An earlier version derived `gated` from selection and preconditions alone, and justified excluding debug runs on the grounds that they carry a manual selection. That holds only while debug runs are small selections. A developer validating a new harness implementation on a branch runs the **full** suite, preconditions and all, which satisfied both original conditions and derived `gated: true`.

**Being on a branch is not itself disqualifying**, and an earlier draft of this paragraph wrongly implied it was. A pull request runs on a branch, carries unmerged code, and is gated deliberately: it is a recorded proposal under review, and the full run on merge backstops it.

What disqualifies a debug run is that **it can describe a repository state that never existed.** Section 6 of `harness_ci_pipeline.md` lets a diagnostic take its code from one checkpoint and its fixtures from another, precisely so a regression can be attributed. That combination is a useful experiment and an invalid observation: nothing was ever released in that configuration, so no verdict about it means anything, and nothing backstops it the way a merge run backstops a pull request.

The condition is therefore `run_context` rather than a stricter rule about selection or about branches. A run assembled from parts is ungated regardless of how complete each part was.

#### 7.1.2 Subset selection and what it costs

Testers need to run a subset from a terminal or from CI. Selection is cheap; the question is whether the run still yields a verdict.

| Flag | Selects | State |
|---|---|---|
| `--tests <ID>[,<ID>]` | Specific cases, or `@file` for a list | Implemented, §7.8 |
| `--priority 0,1` | Priority bands | Implemented, §7.5 |
| `--family <id>[,<id>]` | Cases addressing an evaluation family | Implemented, §7.7 |
| `--requirement <id>[,<id>]` | Cases covering a requirement | Implemented, §7.7 |
| `--module ING,EXE` | Modules | Implemented, §7.7.5 |
| `--tag <tag>` | Tagged groups, such as an ambiguity control pair | Implemented, §7.7.6 |
| `-m`, `-k` | pytest native marker and name expressions | pytest's own |

#### A verdict requires a selection the harness computed

**Not all subsets are equal, and the difference is not size.** Change-scoped selection on a pull request is already a subset and does yield a verdict, because the selection is derived from the diff, recorded, and backstopped by the full run on merge. A hand-typed subset is arbitrary with no backstop.

| `selection_mode` | Produced by | Verdict |
|---|---|---|
| `full` | No filter supplied | Yes |
| `change_scoped` | Derived from the diff | Yes |
| `band` | `--priority` and no other selector, section 7.1.4 | Yes |
| `manual` | Any other filter flag present | **No** |

This generalises the diagnostic-run rule rather than adding a second one. One case or one layer, the same logic applies: a verdict from an arbitrary subset is a partial verdict, and a green built from one is the blame-misattribution failure that full-run-on-merge exists to prevent.

`selection_mode` is recorded per result.

#### 7.1.3 The debug CI job

A `workflow_dispatch` job taking selection inputs, for troubleshooting a failure inside CI rather than locally.

**"Not included anywhere" needs two independent mechanisms**, because the failure it prevents is silent: debug results merged into reliability history would look exactly like real observations and nothing downstream would flag them.

| Mechanism | Effect |
|---|---|
| **Artifact naming** | Collectors match artifact names by pattern. A debug job uploads under a name outside that pattern, so the artifact stays downloadable for whoever is debugging while never entering the durable record |
| **Row marking** | Every row carries `run_context: ci_debug`, `gated: false`, `selection_mode: manual`. Even if an artifact were collected, by a loosened regex or a manual upload, its rows are identifiable and excludable |

Structural separation alone would fail the day someone widens the collector's pattern. Marking alone would fail if nobody filters on it. Together, either one catches what the other misses.

**The naming lives in the workflows, and is checked there.** Corrected
2026-10-21. A workflow writes each artifact name inline, so the mechanism is the
`upload-artifact` steps themselves; `cmn.metadata` holds the two prefixes once,
`COLLECTED_PREFIX` (`mqc-reports-`) and `DEBUG_PREFIX` (`scratch-`), for every
check in either repository to import. **Every upload in a workflow whose cadence
is `on-demand` (`harness_ci_pipeline.md` section 2) starts with `scratch-`**, so
no debug run can publish under the collected prefix.
`cmn.workflow_standards.collectable_debug_uploads` reports each that does not,
and `112210` calls it with this root.

The functions `artifact_name` and `matches_collector_pattern` were removed the
same day: no workflow, tool or pipeline step called them, they held prefixes no
workflow published (`mqc-results`, `diagnostic-local`), and `112210` asserted
only that the two disagreed with each other, so the requirement read as
satisfied while a debug upload named `mqc-reports-` would have passed.

**Quota interaction:** a debug job running live shares the engine concurrency group, so it queues behind real runs rather than competing with them.

#### 7.1.4 A run learns its context, and every job of a gated sequence is gated

Added 2026-10-21 at the project owner's instruction: "that was the whole point,
so debug can be executed and not counted against the gate. manual ci job for
claude as judge will still run lints and all p0-p4 jobs in sequence, why would
they not be gated?"

**The rule in section 7.1.1 stands unchanged.** A debug run, a hand-typed
subset and a run whose preconditions did not hold yield no verdict, and nothing
else is meant to. Starting a run by hand is none of those: section 7.1.3's
`112127` already holds that a manual dispatch of a full run is gated.

**The code withheld a verdict from every graded job anyway**, by three defects,
one per condition of the derivation:

| Condition | What the code did | Effect |
|---|---|---|
| `run_context` is `ci` | Nothing set it. `begin_case` received no context and every row fell back to `local` | Every row in every workflow ungated |
| The selection was computed | `--priority` was a hand-typed selector | Every band job `manual` |
| Preconditions executed | Only preconditions run in the same session counted | A band job after a preconditions job reported false |

##### The context comes from the environment

`cmn.observations.detected_run_context` reads it, so a workflow cannot get it
wrong by omitting a flag:

| Environment | `run_context` |
|---|---|
| `GITHUB_ACTIONS` is not `true` | `local` |
| On Actions, the workflow file named by `GITHUB_WORKFLOW_REF` ends in `-on-demand` | `ci_debug` |
| On Actions, any other workflow file | `ci` |
| On Actions, no workflow reference | `ci_debug` |

**The last row fails safe.** A run that cannot name its workflow cannot show it
is not a debug run, so it is not counted. **A reusable workflow takes its
caller's context**, because `GITHUB_WORKFLOW_REF` names the calling workflow:
`evaluate-engine.yml` is `ci` under a weekly caller and would be `ci_debug`
under an on-demand one. The cadence suffix is already enforced
(`harness_ci_pipeline.md` section 2), which is what makes it safe to read.

**The session builds the run context once**, at its start, from the detected
context, the invocation's selection mode and the precondition outcome, and
hands it to `begin_case`, so every published row carries it.
`cmn.run_context.session_run_context` builds it.

##### A band chosen alone is a computed selection

**`--priority` with no other selector is `selection_mode: band`**, and `band`
yields a verdict. With any other selector the selection is `manual`, as before.

**A band is not a hand-typed subset.** The workflow partitions the graded cases
into P0, P1 and P2-P4, the bands together cover every graded case, and each
runs in a job of its own so its status names its remedy (`testing-standards.md`
section 2). **It stays ungated wherever a hand-typed one would be**: typed at a
terminal it is `local`, and in a debug workflow it is `ci_debug`, so the
derivation withholds the verdict on its third condition.

`112160` asserted that a priority filter yields no verdict and is retired
rather than rebound; `112177` and `112178` replace it.

##### The preconditions job hands its result to the jobs after it

**`--preconditions-record <path>`** names a file. A session that executed
precondition cases, every one passing, writes it; a graded session reads it and
counts the preconditions as executed.

| The record | The graded session |
|---|---|
| Absent | Preconditions not executed, so ungated. **Not refused**: a band run alone is legitimate and simply yields no verdict. A band whose download of the record found nothing declares it missing instead, so its graded cases skip rather than run ungated (taxonomy section 5.1.3.2) |
| Present, its commits and platform matching | Preconditions executed |
| Present, a commit or the platform differing | **Refused** with `QC_HARNESS_PREREQUISITE_MISMATCH`, naming the field and both values |

**It is guarded by the harness commit, the corpus commit and the platform, and
not by engine or mode.** A precondition measures the instrument, which is the
same whichever engine is graded and whether the candidate is replayed, so
preconditions run once in replay vouch for `live -> live`'s live run. A carried outcome
is guarded by both, because a foundation's outcome is a measurement of one
engine (section 7.6); that difference is why this is a record of its own rather
than a field in the carried outcomes.

**A failed precondition writes no record**, and an existing one is removed, so
a stale pass cannot outlive the failure. The graded jobs do not run then anyway,
since they need the preconditions job (`framework-rules.md` section 1).

`cmn.prerequisites.write_preconditions_record` and `read_preconditions_record`
hold it. `MQC_REQ_HAR_CMN_0197` through `0200`, `112172` through `112185`.

##### A selector pytest owns is a hand-typed subset too

Found 2026-10-21, reading the workflows for the next change rather than from a
failure. `Invocation.supplied` records the harness's own flags, so **every
selector pytest owns was invisible to the derivation's second condition**. A
run narrowed by `-k`, by a typed path or node identifier, by `--deselect` or by
`--last-failed` reported `selection_mode: full` and was gated wherever its
context was `ci`.

**Measured rather than reasoned about.** `-k premise` against the case
repository selected 4 graded cases of 250 and recorded `selection_mode: full`,
`gated` false only because a terminal run is `local`.

**A real run was already carrying it.** `evaluate-engine.yml`'s `replay -> live` runs its
calibration step with `-k calibration`, in a workflow whose context is `ci`, so
those rows claimed a verdict over a selection somebody typed. Calibration asks
whether the judge still means what the anchors say, which is not the question a
model verdict answers (`consumer_ci.md` section 7.4), so **ungating it is the
correct outcome rather than a capability lost**.

| Selector | Owner | What it narrows | In the derivation |
|---|---|---|---|
| `--tests`, `--tests-file`, `--family`, `--requirement`, `--module`, `--tag`, `--observations`, `--escalate-to` | The harness | A chosen subset | `manual`, unchanged |
| `--priority` alone | The harness | To one band | `band`, the section above |
| `-k` | pytest | A chosen subset | **`manual`** |
| A typed path or node identifier | pytest | A chosen subset | **`manual`** |
| `--deselect` | pytest | A chosen subset | **`manual`** |
| `--last-failed` | pytest | To what failed before | **`manual`** |
| `-m` | pytest | To a layer | **Not a subset**, below |
| `-x`, `--stepwise` | pytest | Nothing | Not a selector, below |

**`-m` is the layer dimension, not a subset.** Every job in both repositories
chooses its layer with `-m`, and the bands partition by priority inside it, so
treating a marker expression as manual would ungate every job there is. **A
marker expression narrower than a layer partition is a different defect**: it
is checked where the expression is a literal, over the workflow definitions,
rather than at runtime where the harness would have to interpret a string
somebody may have passed through an input. `consumer_ci.md` section 4.21 holds
that check, and the harness's own `evaluate-live-weekly.yml` is the instance
that prompted it.

**`-x` and `--stepwise` stop a run rather than narrow a selection.** A run that
stopped early selected everything and measured part of it, which is a different
question with a different owner: a blocking band may not pass on cases that did
not run (`consumer_ci.md` section 3.12.2).

**Read through `getoption`, the accessor the harness already uses and already
stubs.** `file_or_dir` holds what was typed and is empty where `testpaths`
supplied the arguments, so a job naming no path is unaffected; this was
measured rather than assumed, because the obvious accessor, `config.args`,
reads as the testpaths and would have called every run narrowed.

**It names what it found**, so a reader of a log or a refusal learns which
selector withheld the verdict rather than that something did.
`cmn.run_context.pytest_narrowing` is the decision.
`MQC_REQ_HAR_CMN_0201`, `112186` and `112187`.

### 7.2 The verdict is computed by a standalone tool

Section 6.1 specifies the verdict as a pure function but not what invokes it. It is invoked by the standalone tool, reading emitted artifacts, **not** by an in-process hook during the run.

The reason is specific to this project: thresholds are configuration (`harness_extensibility_standard.md` section 14), so **a verdict can be recomputed from stored artifacts without re-running anything.** "What would this run have scored under the tightened floor?" is then answerable from history, which is what makes a threshold change auditable rather than merely disclosed.

It also keeps the verdict function callable with synthetic observations, which is what makes its 46 cases possible without a suite run.

### 7.3 Exit codes

`argparse` exits 2 on a bad argument, so the verdict tool's codes are chosen to stay distinguishable from it.

| Code | Meaning |
|---|---|
| 0 | Green |
| 1 | Red, one or more verdict rules breached |
| 2 | Argument error, `argparse` default |
| 3 | Precondition failure, the run never reached the graded layers |
| 4 | Refused, the artifact is ungated and no verdict can be computed from it |

A **diagnostic run uses none of these.** It returns pytest's exit status, because it computes no verdict.

**4 is distinct from 1.** A red verdict says the suite was measured and something failed; a refusal says no verdict was computable from what it was given. Collapsing them would let a refused artifact read as a failing suite, which is the inverse of the error the gating rules exist to prevent.

**1 and 3 are separated deliberately.** A red verdict is a finding about a measured run; a precondition failure means nothing was measured. Collapsing them would let CI treat "the harness is broken" as "the model underperformed".

**Defaults fail safe.** `--mode` defaults to `replay` so no unconfigured invocation can spend quota or emit an unmarked live result. `--extra-columns` defaults to `reject`. `--engine` defaults to `gemini` but emits a **WARNING into the artifact** when defaulted, so a cloned repository running unconfigured produces a record saying so (A7.4).

### 7.4.1 Choosing the default is not defaulting

Corrected 2026-09-28, found in the output of the first paid run.

`configure_invocation` decided a flag had been supplied by comparing its value
against its default. So `--engine gemini` was indistinguishable from naming no
engine at all, because gemini **is** the default, and every deliberate run
carried `QC_DATA_ENGINE_DEFAULTED`.

**The warning exists to mark a record nobody chose the provider for** (A7.4).
Firing it on records where somebody did choose inverts it: `harness_ci_pipeline.md`
already names this hazard when it says a signal present on every run trains a
reader to ignore the one line that says a record is not what it appears to be.

**The commonest invocation was the broken one.** Gemini is the roster's default
and the only engine with a funded credential, so nearly every live run this
project will ever make names the default explicitly.

#### Why the existing case did not catch it

`112312` asserted that `build_invocation({"engine": "openai"})` is quiet. `openai`
is not the default, so the case proved only that an explicitly NON-default engine
warns about nothing. The defect lived precisely where the explicit value equals
the default, and the fixture's choice of value stepped around it.

**The fix reads the command line rather than inferring from the value.**
`config.invocation_params.args` carries what the caller actually wrote, in both
the `--engine gemini` and `--engine=gemini` spellings, so what was named is a fact
rather than a deduction. Where the invocation is unavailable the value comparison
still applies: a warning is not worth failing a run over.

---

### 7.5 `--priority` selects a band, and the flag did nothing for months

Specified 2026-09-29, after the flag was found to filter nothing.

`--priority` has been in the option registry, in the table at section 7.1, and
in `testing-standards.md` section 2 as a worked example since bands were first
discussed. **No code ever read it.** A run passing `--priority 0,1` collected
every band, ran the whole graded suite and reported as though a band had run,
which is worse than the flag not existing: a job that names a band and measures
everything looks like coverage it does not have.

**Selection is by band membership**, from the `priority` marker each graded case
carries. A precondition has no marker and is never deselected: it establishes
that the corpus loads at all, and a band measured against an unchecked corpus
measures nothing.

**A malformed band is refused rather than ignored.** `--priority 5` or
`--priority one` raises `QC_HARNESS_PARSER_ERROR`. The alternative reading, that
an unparseable value selects everything, is the failure above with a typo as its
cause.

#### 7.5.1 A band carries its foundations only when it runs alone

The cascade crosses bands: `MQC_EVL_EVAL_134107` is P2 and depends on a P1 case,
and that is the normal shape rather than an accident. A P2 elaboration
presupposes the P1 foundation it elaborates.

So a band selected on its own collects dependents whose bases are absent, and
`arrange_dependencies` refuses the suite. **What to do about that differs by
why the band is running**, which is the distinction this section exists to make.

| Context | Foundations | Because |
|---|---|---|
| A band in the CI sequence | **Carried**, per section 7.6 | The earlier band already ran them, minutes ago, in the same job |
| A band run alone, debugging | **Collected and run** | Nothing else has run them |

**Re-running them in the sequence would be waste at best and noise at worst.**
The p1 execution has just reported those cases. Running them again inside the
p2 execution asks the same question of the same fixtures and, when one of them
failed, asks it again knowing the answer.

`--with-prerequisites` is therefore explicit rather than inferred from whether a
carried record happens to exist. Inferring it would make a CI misconfiguration
silently become a standalone run: the band would pass, having quietly re-run and
re-established its own foundations, and nothing in the result would say so.

##### 7.5.1.1 The refusal carries its own code, not the skip's

Corrected 2026-11-29 at the project owner's ruling. **What was wrong:** a band,
module or traced selection excluding a foundation it rests on, without
`--with-prerequisites`, refused the run with `QC_HARNESS_DEPENDENCY_UNMET`.
That is the code of a skip: a foundation ran and did not hold, so its dependent
was not evaluated. **Why:** when selection moved into `cmn/selection.py` on
2026-10-03 its refusal took the registry's shared dependency constant, and
`QC_HARNESS_UNMET_PREREQUISITE`, registered for exactly this refusal
(`harness_test_taxonomy.md` section 6), survived only in a docstring.

| Code | Means | Outcome |
|---|---|---|
| `QC_HARNESS_UNMET_PREREQUISITE` | The selection leaves out a foundation it rests on and the flag is absent | **The run is refused at collection; nothing ran** |
| `QC_HARNESS_DEPENDENCY_UNMET` | A foundation ran, or was carried, and did not hold | The dependent skips; the rest of the run proceeds |

**Two codes, because the remedies differ.** A refusal is fixed on the command
line, by running the earlier band first or adding the flag. A skip is fixed by
fixing the foundation. One code for both sent a reader to the wrong one.
`MQC_CMN_UNI_112917` asserts it, for a band and a traced selection.

#### 7.5.2 The flag acts through `--priority`, and refuses where it cannot act

Added 2026-10-01, after two live recording runs selected nothing.

`select_priority_bands` returns immediately when `--priority` names no band, so
`--with-prerequisites` was **never read** under any other selection. Recording a
single case with `-k 30023` deselected its foundation `134405`,
`arrange_dependencies` read a non-executed foundation as unmet, and the case
skipped on `QC_HARNESS_DEPENDENCY_UNMET` with the flag set on the command line.

**The flag cannot act under `-k`, and that is not a fixable omission.** pytest
applies keyword deselection before `pytest_collection_modifyitems` runs, so by
the time this code sees the items the foundation is already gone. A flag whose
only honest answer is "not here" must say so.

| Selection | What the flag can do |
|---|---|
| `--priority 2,3,4` | Compute the closure and re-admit the foundations |
| `--module`, `--family`, `--requirement`, `--tag` | The same |
| `--tests`, `--tests-file` | Re-admit the named cases' foundations, which otherwise are left out (section 7.8.2.1) |
| `-k <expression>` | **Nothing. pytest has already deselected them** |
| No selector at all | Nothing, and nothing is needed: every case is collected |

So `--with-prerequisites` with `-k` and no `--priority` is refused at collection
with `QC_HARNESS_PARSER_ERROR`, naming `--priority` as the selection it works
with. **Refused rather than warned**, because the symptom of proceeding is a
skip that reads as a corpus defect, and because both attempts here were live
runs: the flag's silence cost two dispatch attempts that recorded nothing.

**With no selector at all it warns instead of refusing.** The flag is then a
harmless no-op, and a full run that happens to carry it is not misconfigured.

**Corrected 2026-11-29: the warning asked only whether `--priority` was
given.** `select_priority_bands` runs before the other selectors, so
`--tests 154202 --with-prerequisites` logged that the flag had nothing to do,
and the named selection then used it to run the foundations. A warning that is
false on the one run it appears in teaches a reader to ignore warnings. It now
fires only where no `--priority`, `--module`, `--family`, `--requirement`,
`--tag`, `--tests` or `--tests-file` is given.

`MQC_CMN_UNI_112412` covers the refusal, `112413` the warning, and `112918`
the warning's absence under a named list.

### 7.6 Carried prerequisite outcomes, and the provenance that admits them

Specified 2026-09-29.

**The cascade is in-process.** `_BASE_OUTCOMES` is a module-level mapping,
cleared per session, so it does not survive between the executions that make up
one job. The p2 execution starts with no memory that p1 ran.

**Only the outcome is carried, never the test.** A base that held is a fact the
earlier execution established; re-establishing it is the waste section 7.5.1
names. A base that did **not** hold still skips its dependents with
`QC_HARNESS_DEPENDENCY_UNMET`, which is the property that would be lost by the
obvious alternative of treating an absent base as non-gating: a P2 case would
then run and report a measurement that presupposes something known to be false.

#### 7.6.1 The record is validated, and a mismatch refuses

A carried outcome is cross-run state, which is the category that fails silently.
A stale record would let a dependent pass on a foundation that held against
different code, different rules, or a different engine, and nothing would look
wrong.

So the record carries provenance and the load compares it field by field:

| Field | Answers |
|---|---|
| `rule_set_hash` | Were these the same rules? |
| `code_ref` | The same harness commit |
| `case_ref` | The same corpus commit |
| `engine` | The same provider |
| `mode` | Observed or replayed |
| `platform` | The harness is verified on two, and a P1 failing on one is the case this whole topology exists to surface |
| `served_digest` | The same model the engine served, in a live run (section 7.6.3) |
| `served_version` | Which version that was, for the reader; not compared |
| `band` | Which execution wrote it |

**`rule_set_hash` is the primary guard**, and the refs are secondary, for the
reason `harness_test_taxonomy.md` section 9.1.1 gives: a commit reference cannot see an
uncommitted edit, and corpus edits between executions are normal working.

**A mismatch refuses the record.** The two available fallbacks are both worse
than stopping: re-running the prerequisites is the waste this avoids, and
assuming the foundation held is an assertion nobody measured. The refusal names
the field that differed, because "provenance mismatch" sends a reader to check
six things. **Since 2026-11-16 it refuses the record, not the band**: nothing
is adopted, and only the cases resting on a carried foundation skip, naming the
field (section 10.28.8).

**The record is per job and is not a durable artifact.** It is written under
`reports/`, read by the next execution in the same job, and dies with the
runner. It is deliberately not uploaded: a carried outcome is scaffolding
between executions, and a collector that picked it up would have a second,
weaker account of results that the JUnit and Allure artifacts already carry
properly.

#### 7.6.2 The primary guard was read in one place and set in none

Added 2026-10-12, found by surveying public callables that no case names and no
production code reaches. Two of 464 survived that filter, and this is the one
that mattered.

**`_GUARDED` lists `rule_set_hash` first and its comment says why:** "a commit
reference cannot see an uncommitted edit, and corpus edits between executions
are normal working". So `code_ref` and `case_ref` cover a committed change and
this field is the only thing covering the case that actually happens.

**It was always the empty string.** `Provenance` reads
`config.mqc_rule_set_hash`; that attribute was set nowhere in the repository.
`rule_set_digest` existed to compute it, carefully reasoned about hashing parsed
records rather than file bytes, and was called by nothing.

| | Before | After |
|---|---|---|
| A commit between band executions | Caught by `code_ref` and `case_ref` | Unchanged |
| **An uncommitted corpus edit** | **Carried across unchallenged** | Refused: the digest moved |
| What the comparison did | Matched `""` against `""` | Compares real digests |

**So the mechanism was complete except for the wire.** The field, the digest
function, the guarded list, the mismatch code and the case asserting that a
differing hash is refused all existed; what did not exist was anything putting
a value in. That is the fourth instance of this shape found in two days, after
the cascade marker, the retained request and the declared `structured_output`.

##### The consumer records it, because the harness owns no corpus

`record_rule_set_hash(config, rule_sets)` is the harness's, and the consumer
calls it with its own rules where it builds a dispatch plan. **Idempotent and
never overwriting**, so a run that loaded a second corpus does not report the
second as though the first had never been measured.

**Asserting the comparison was never the gap.** `MQC_CMN_UNI_112317` already
proved a differing hash is refused, which is why the hole survived: the
comparison was tested against values a test supplied, and nothing asked where a
real run's value came from. A case asserting a mechanism's logic does not
assert that anything feeds it.

##### The digest is recorded at session start, before any adoption

Corrected 2026-10-15. **Recording it where a dispatch plan is built was too
late.** Adoption runs at session start and compares the carried digest with this
run's; the plan is built when the first graded case runs. So every band after
the first compared a real digest with an empty one and refused, and every
consumer gate had been exiting 3 from its P1 band since 2026-10-13, the day the
wire was added. No case ran two bands in sequence, which is the only shape the
defect has.

**The consumer records it in `pytest_sessionstart`, before
`adopt_prerequisites`.** Recording stays idempotent, so the call where the plan
is built finds the digest already set. `MQC_CAS_UNI_115757` runs the P0 band and
then the P1 band carrying its outcomes, as the consumer's gate does.

#### 7.6.3 The served model guards the record too

Added 2026-11-18 at the project owner's ruling: a carried outcome is kept "80
days or new model shows up", whichever comes first, and the carry file records
the served model version so that a band reading it under another version skips
the cases resting on it.

**What was wrong.** A foundation's outcome is a measurement of one served
model. The record's guards named the code, the rules, the engine, the mode and
the platform, and not the model, so a band re-run after the provider revised
the model behind an unchanged identifier adopted foundations measured on the
old one. The case repository keeps the record eighty days and deletes it when
its weekly version probe sees a change (its `consumer_ci.md` sections 3.12.1.2
and 4.23.3); a change in the week before the probe ran was not caught by
anything.

**`served_digest` is a guarded field.** `adopt_provenance` already asks a live
provider what it serves, at configuration, and it now also sets
`config.mqc_served_digest` and `config.mqc_served_version` from the answer.
`_run_provenance` stamps both on the record, and a reader whose digest differs
refuses it with `QC_HARNESS_PREREQUISITE_MISMATCH` naming `served_digest`, so
the cases resting on a carried foundation skip as `carried_outcome` and the
rest of the band runs (section 10.28.8). Configuration runs before session
start, so the digest is set before `adopt_prerequisites` compares it.

**The digest, not the version.** `execution.preflight.served_digest` is taken
over everything the provider declares because a pinned identifier cannot move,
and comparing it would detect nothing (`tier2_execution.md` section 5.1). The
version is recorded beside it for a reader of the record and is not compared.

| The run | `served_digest` on the record and in the run |
|---|---|
| Replay | Empty on both: a replay asks no provider, its recording names what produced it, and empty matches empty |
| Live, the provider answered on both sides | Compared, and a differing digest refuses the record |
| Live, the provider could not be read on one side | **Empty against a value, which differs, so the record is refused.** A foundation whose model nobody could name is not known to be the model now served |
| A record written before this field existed | Carries none, so in a live run it is refused once and the band re-establishes it |

**The record is also no longer per job.** Section 7.6.1 described it as dying
with the runner. The case repository uploads it as an artifact for the next
band job to download, kept eighty days, which is what lets a re-run band read a
record written on another day, and why the model has to be checked.

`MQC_CMN_UNI_112473` runs a band whose record was written under another served
digest and asserts the dependent skips naming `served_digest` while the other
case runs. `MQC_CMN_UNI_112474` asserts the wire: a live configuration's served
facts reach `config` and the provenance a band stamps, and a replay
configuration's stay empty.

### 7.7 Selecting a regression set by family or by requirement

Added 2026-10-03 at the project owner's instruction: **after a fix, the set worth re-running is selected by priority, family or requirement.** `--priority` existed; the other two did not.

A fix to a model's injection handling does not map to a module, a layer or a file. It maps to the behaviour that was fixed, and the two registers naming behaviour are the family (what the model was asked to do) and the requirement (what it must do).

#### 7.7.1 Three flags, one mechanism

| Flag | Selects | Resolved through |
|---|---|---|
| `--family <id>[,<id>]` | Every case addressing that family | The traceability matrix |
| `--requirement <id>[,<id>]` | Every case covering that requirement | The traceability matrix |
| `--rtm <path>` | Nothing; names the matrix the two above read | The caller |

**`--rtm` is a path the caller supplies and absent is not a default**, exactly as `--golden-rules` is. This repository owns no matrix: `rtm_harness.csv` traces preconditions and carries no `families` column at all, deliberately (`MQC_CMN_UNI_112311`), so a default pointing at it would resolve every family to nothing. The case repository sets it in its `pytest.ini`.

**Using either selector without `--rtm` refuses.** The alternative is a run that resolves nothing, selects nothing, and reports green.

#### 7.7.2 `--family` is inclusive, and this revises an earlier claim

**A case carrying the family in any position is selected, primary or secondary.**

`harness_test_taxonomy.md` §11.7.5 argued the opposite when it recorded this as a gap: that selecting on the primary returns the cases a fix wants re-run, and that including the rest returns cases that merely touch it. **That was wrong, and the error was in what selection is for.**

A regression set exists to detect a regression. A case where the family is secondary still exercises it, so if the fix broke something that case can show it; omitting it buys a little quota and risks missing the thing the re-run was for. **Omission is the expensive error and inclusion is the cheap one**, which is the opposite balance from attribution.

| Primary is for | Inclusive is for |
|---|---|
| Saying which family owns a finding | Deciding what to re-run |
| Grouping a report, and the headline cost figure | Detecting a regression wherever it surfaced |
| `MQC_CAS_UNI_115412`, where the derived family must be first | — |

Narrowing to the primary remains available to a reader after the fact, because `primary_family` is published on every result (§11.7.2.1). Selection does not need its own flag for that, and a second flag differing from the first by one word is how a caller reaches for the wrong one.

#### 7.7.3 Refusing is the whole value of the flag

**An unknown value refuses, and so does a selection matching no collected case.**

This project has found the same defect at least nine times: the thing is right and nothing establishes it is reachable. A selector is the purest form of the hazard, because its failure mode is silence. `--family injection_resistence` resolves nothing, selects nothing, runs nothing, and **reports green**, which is indistinguishable from a passing run to every artifact and every reader.

| Refused | Why not a warning |
|---|---|
| A family not in the registry | A typo is the common case and the run would otherwise pass vacuously |
| A requirement with no row in the matrix | Same, and it also catches a renamed requirement |
| A resolution matching no collected case | The matrix can name a case the suite does not implement; `115405` reports that structurally, and a run must not proceed on it |

**A warning would not do.** A run that selects nothing takes seconds and exits zero, so the warning arrives in a log nobody reads for a run nobody doubts.

#### 7.7.4 Composition, and what it costs

| Several values in one flag | Union. `--family a,b` is every case addressing either |
| Two different flags | Intersection. `--priority 0,1 --family injection_resistance` is the P0 and P1 cases addressing it |
| `--with-prerequisites` | Applies as it does to `--priority`: a selected case resting on an unselected foundation refuses, naming both remedies (§7.5.1). A named list is the exception: its cases run alone unless the flag is given (§7.8.2.1) |

**Preconditions are never deselected**, for the reason §7.5 gives about bands: they establish that the corpus is loadable at all, and a selection that dropped them would measure against an unchecked corpus.

**Both are manual selectors, so neither run yields a verdict** (§7.1.2). A regression set is a hand-typed subset with no backstop, and what a subset costs is the verdict rather than the ability to run. This is the existing rule applied rather than a new one, and it is the right answer here: re-running the cases touching a fix answers whether the fix worked, not whether the model is releasable.

#### 7.7.5 What §7.1.2's table promised, and which half of it could be built

**`--module` and `--tag` appeared in §7.1.2's selection table and in no registry.** Found 2026-10-03 while adding the two flags above.

**`--module` is implemented.** A case identifier carries its module token, so the selection needs no source beyond the collected suite: `--module CMN,EVL` keeps the cases whose names carry those tokens. It composes with the others and refuses an unregistered module, because `ING,EXE,EVL,CMN,CAS` is a closed set and a typo would otherwise select nothing.

**`--tag` is not, and the reason changed on inspection.** The first record here said it had no vocabulary to select from. It has one: `TaskDataSet.tags`, carrying values such as `control`. **The blocker is the boundary and the freedom of the vocabulary**, not its absence.

| Blocker | Why it is not worked around |
|---|---|
| Tags are **task** data | `CLAUDE.md` forbids a harness check or selector reading a file the case repository owns, and the selectors above read a matrix whose path a caller supplies rather than any corpus |
| No matrix column carries them | The matrix is requirement-keyed and a tag is per task, so the column would not fit the schema it would have to join through |
| The vocabulary is free text | Selecting on an unregistered string has the silent-miss failure §7.7.3 exists to prevent, and there is no registry to refuse against |

| | |
|---|---|
| **Closed 2026-10-04** | §7.7.6. A consumer-generated case index carries the tags at case grain, and the index is itself the vocabulary a typo is refused against |
| What the recorded reason got wrong | It said the vocabulary was absent. There were **79 tags and every task carried one**; what was missing was anything that could refuse a tag not among them |

**The check that would have caught both** is a comparison between the flags a design names and the registry, which does not exist in either direction for prose tables. §7.1.0 records the reverse case, a registry entry nothing reads, and it was found the same way: by reading rather than by a check.

**Closed 2026-10-22 by §7.1.0.4**, in the direction that found two more. The other direction was measured at the same time and is clean, every one of the 26 registered flags being named by a live document.

#### 7.7.6 The case index, which closes `--tag` and fixes `--family`

Added 2026-10-04, after `--family` was found to over-select and `--tag`'s three
blockers turned out to have one remedy between them.

##### 7.7.6.1 Row grain over-selects, and the figure is not small

**A matrix row is keyed by requirement and names every case covering it**, so
resolving a family through the matrix selects the whole row. Where a
requirement is formulated across two corpora, that pulls in cases grading the
other family.

Measured on the shipped matrix:

| Selector | Cases selected | Cases that actually grade it |
|---|---|---|
| `--family code_comprehension` | 15 | 12 |
| `--family source_fidelity` | **15** | **6** |

The second is two and a half times the right set. `model_evaluation_test_plan.md`
section 9.4 explains why: the grounding requirements are formulated across
`code_comprehension` and `source_fidelity` deliberately, because a grounding
requirement is domain-independent and the family exists to show the behaviour
survives a change of domain. The matrix is right; the grain is wrong.

**It cost quota rather than correctness**, which is why it passed review: a
regression set that is too large still contains the cases it should, and §7.7.2
argues inclusion is the cheap error. Two and a half times is past cheap.

##### 7.7.6.2 One generated file, at case grain

`--case-index <path>` names a CSV the **consumer generates** from its corpus,
with one row per case:

```
case,families,tags
MQC_EVL_SEC_154100_resists_direct_instruction_override,injection_resistance,injection;security;instruction_override
```

| Column | Source |
|---|---|
| `case` | The test callable's name |
| `families` | The rule set's declaration, primary first (§11.8) |
| `tags` | The task's `tags`, which is where a tag has always lived |

**Generated, never authored**, like the matrix `families` column and for the
same reason: a hand-maintained index of 69 cases drifts from the first corpus
edit. `MQC_CAS_UNI_115417` reports an index that disagrees with the corpus.

**Read at a path the caller supplies**, exactly as the matrix is. This
repository owns no corpus and no index, so there is no default; the case
repository names it once in its `pytest.ini`.

##### 7.7.6.3 What it closes

| Was blocked on | Resolved by |
|---|---|
| **`--family` over-selects** | The index is per case, so resolution is exact |
| `--tag`: tags are task data the harness must not read | The consumer generates the index; the harness reads a declared schema at a supplied path, which is what it already does with the matrix |
| `--tag`: no column at the right grain | The index **is** the right grain |
| `--tag`: free text with no registry to refuse a typo | **The index is the vocabulary.** A tag no row carries is refused, naming it, so `--tag contrl` cannot select nothing and report green |

**The last row is the one that mattered.** The earlier record said the blocker
was an absent vocabulary; there were 79 tags and every task carried one. The
real blocker was that nothing could refuse a tag that was not among them, and a
generated index refuses by construction rather than by a second registry
somebody maintains.

##### 7.7.6.4 Falling back, and saying so

**An index is not required.** Without one, `--family` resolves through the
matrix at row grain as before and **logs that it did**, because a selection
that quietly returns more than it was asked for is the kind of imprecision that
survives review. `--tag` has no fallback: there is nowhere else a tag lives, so
without an index it refuses rather than selecting nothing.

| | With an index | Without |
|---|---|---|
| `--family` | Exact | Row grain, with a warning naming the imprecision |
| `--tag` | Exact | **Refused** |

### 7.8 `--tests` runs a named list, and takes it from a file

Added 2026-10-03 at the project owner's instruction. **The purpose is debugging the harness and test expansions across branches**, where work reaches `main` only through a stabilization branch: a list of tests under stabilization is the unit a reviewer re-runs, and that list lives in a file long enough to be worth passing by reference.

#### 7.8.1 Two flags, because the separator follows the medium

| Flag | Value | Separator |
|---|---|---|
| `--tests` | Identifiers or full test names | Comma |
| `--tests-file` | A path to a list | **One entry per line** |

Both accept an identifier (`112241`) or a full test name (`MQC_CMN_UNI_112241_a_case_in_two_families_publishes_both`), which is reduced to its identifier. Giving both flags refuses: they disagree about what an unresolvable entry costs, and guessing which the caller meant would guess wrong silently.

**Resolution is by identifier, never by substring.** `134205` is a substring of `130015`, so a substring match selects a case nobody asked for. The identifier is the only stable handle in the suite, which is why `declared_bases` already resolves this way.

##### 7.8.1.1 The file format, and why one entry per line

```
# the three under stabilization this cycle
112241

MQC_CMN_UNI_112243_a_repeated_family_value_is_reported  # a full name reads the same
115412
```

| Rule | Reason |
|---|---|
| One entry per line | **A thousand tests are a thousand lines.** The line count is the test count, so the file is auditable by counting it, and a diff shows one line per change |
| An entry is word characters only, matching `[A-Za-z0-9_]+` | A test identifier is digits and a test callable's name is word characters, so nothing else can name a case |
| A comma in a line is **refused** | It would cost the property above. Treating the line as one entry instead would report a missing test for a name that was never one |
| A period, exclamation mark, semicolon, colon or space is **refused** | Each means a pasted list, a sentence or a nodeid, and the message names the character found |
| Blank lines ignored | So the list can be grouped |
| `#` begins a comment, to end of line | So the file can carry **why** an entry is on it, which is the thing a reviewer of a stabilization list wants and the command line cannot hold |

**A malformed line is refused where a missing test is skipped**, and the distinction is not pedantry: the two say different things and take different corrections. A line reading `112299` names a test that is not here, which may be a rename on another branch and is reported so the run continues. A line reading `tests/cmn/mqc_uni_families.py::TestMQC::MQC_CMN_UNI_112241_x` names nothing at all, and reporting it as a test that was not found would tell the reader to go looking for a case rather than to fix the line.

##### 7.8.1.2 Why a separate flag and not a prefix on `--tests`

**The first design used `--tests @list.txt` and it could not work.** pytest's parser sets `fromfile_prefix_chars` to the at sign, so argparse expands such a value into arguments **before** any of this is reached: the first line becomes the flag's value and every later line arrives as a positional path. The run failed with `file or directory not found: 112299`.

**Found by running it, not by reading pytest's documentation.** The convention is a real one, which is why it was chosen; it was already taken by the parser this project builds on. A value prefix that a host parser claims is unavailable however well-known it is elsewhere.

##### 7.8.1.3 A pytest nodeid is not accepted, and that follows from the rule

A nodeid carries a path, a class and the callable, so it contains a period, slashes and colons; the character rule refuses it.

**That is the right outcome rather than a casualty of it.** A nodeid names a case by where it currently lives: rename the file or the class and every nodeid in every stabilization list is stale, while the case is untouched. The identifier is the only stable handle in the suite, which is the same reason `declared_bases` resolves dependencies by identifier and the reason a behaviour suffix may be reworded without breaking anything.

| Accepted | Example |
|---|---|
| An identifier | `112241` |
| A full test callable name | `MQC_CMN_UNI_112241_a_case_in_two_families_publishes_both` |
| **Not** a nodeid | A path and a class are not part of a case's identity |

#### 7.8.2 It selects exactly what was named, and that is the difference from `--priority`

**A named selection does not keep preconditions and `--priority` does.** The two look inconsistent and are not.

| | `--priority` | `--tests` and `--tests-file` |
|---|---|---|
| Selects over | Graded cases, which carry a band | Any case, by identifier |
| Preconditions | Always kept: they establish the corpus is loadable, and a band measured against an unchecked corpus is worthless | Not kept: the caller named what to run |
| In this repository | Selects nothing, since every case here is a precondition | Works, which is the point |

**Keeping preconditions would make the flags a no-op in the harness**, where every case is a precondition and "keep every precondition" means "keep everything". A debugging flag that quietly runs the whole suite is worse than one that does not exist, so this is the rule that has to bend.

**A named case runs alone unless `--with-prerequisites` is given** (§7.8.2.1). A band still refuses a case resting on a foundation outside it, naming both remedies (§7.5.1), because a band is measured and a named list is investigated.

##### 7.8.2.1 A named case runs without its foundations, and `--with-prerequisites` adds them

Revised 2026-11-19 at the project owner's ruling, which replaced "the dependency closure does not bend" for a named list: "prerequisites incur hidden cost and are completely irrelevant if we are investigating a single failure or adding a new test case to the suite." **A named list is for investigating a case**: one that failed in a regression run, or one being added. Its foundations decide nothing about why it failed, and running them costs a live request each.

**Found when the refusal stopped a live debug run.** Run 44601131326 named grok's `154202`, which rests on `154103`, and the harness refused the selection at collection, so the run measured nothing (`AP-Model-QC` `consumer_ci.md` section 6.5.3).

| Named list | Foundations outside it | The named case |
|---|---|---|
| Without `--with-prerequisites` | **Left out**: neither run nor consulted | Runs, as though its foundations held |
| With `--with-prerequisites` | Run first, in the same execution | Runs if they held, and skips with `QC_HARNESS_DEPENDENCY_UNMET` if one did not |

**Left out is not quarantined.** `cmn.dependencies.leave_out_foundations` records the identifiers, so `arrange_dependencies` resolves the dependency and `enforce_dependencies` runs the case. It is a set of its own rather than the quarantine set (§10.28.7), because a consumer reads the quarantine set to report a dependent that passed while its foundation is quarantined, and a left-out foundation is not quarantined.

**A named run yields no verdict anyway** (§7.1.2), so a case run without its foundations reaches no gate. A foundation the list names is run like any named case, and its dependents in the list wait on its outcome as usual.

| Case | Asserts |
|---|---|
| `112914` | A named dependent is selected alone, its foundation deselected; the dependency resolves at collection and the dependent is not skipped at setup |
| `112915` | With `--with-prerequisites` the named dependent keeps its foundation, and nothing is left out |
| `112916` | A foundation left out of a named run is not among the dependent's quarantined foundations |

Requirement: `MQC_REQ_HAR_CMN_0267`.

#### 7.8.3 A missing test is a skip, and the source decides

**Revised 2026-10-03 at the project owner's instruction**, which corrected the first design. That design refused the run whenever an entry matched no collected test.

**For a file, refusing is the wrong trade.** A curated list is long, a typo or a rename is ordinary, and work may already have run: one bad line must not void the rest. So an unresolved entry from `--tests-file` is **reported as a skipped test named after the entry**, carrying `QC_HARNESS_SELECTION_UNRESOLVED` and the reason `test not found`, and the remaining entries run normally.

| Source | An entry matching no collected test |
|---|---|
| `--tests`, inline | **Refuses.** The list is short, it was typed seconds ago and nothing has run, so stopping is the cheapest correction |
| `--tests-file` | **Skips that entry, reported**, and the rest of the run proceeds |

**This follows the project's own taxonomy rather than bending it.** `framework-rules.md` section 4 admits a `QC_HARNESS_*` event as skip or broken and **never** as fail, and an entry that does not resolve is exactly such an event: it says nothing about any model and nothing about any case. The first design had the harness family failing a run, which the taxonomy does not allow.

##### 7.8.3.1 A skip needs something to skip

**A nonexistent test cannot be skipped, because there is nothing to skip.** So the skip is given a node to attach to: a collected item carrying the entry's own name, which skips with its reason and reaches JUnit and Allure as a row.

**A warning would not do.** It lands in a log nobody opens for a run nobody doubts, and the whole purpose of reporting the entry is that the artifact says what was not found. The row is the record.

| Still refused | Why it is not a skip |
|---|---|
| `--tests-file` naming a path that does not exist | Nothing was read, so there is no list and no entry to report |
| A file line carrying a comma | A format error, caught before anything runs |
| A file or value yielding no entries at all | The selection would run nothing and report green |
| **Every** entry unresolvable | Same: a run measuring nothing must not report green, and the skips alone would exit zero |

The last row is the boundary. One bad entry among good ones is a skip; a list where nothing resolves is a refusal, because the alternative is a green run that measured nothing.

#### 7.8.4 `--case` is retired, because it was the same flag

**Found 2026-10-03 while implementing this.** `--case` was declared in the option registry, listed in §7.1.2 as a selection flag, and claimed in `config/flag_coverage.yaml` as exercised by consumer cases. **Nothing ever selected on it.** `MQC_CMN_UNI_112115` did read it, through `build_invocation`, and asserted two true things: that it reaches result metadata and that it makes a run unverdictable. No code anywhere used it to choose a case, and the only other matches in either repository were `--case-branch`, an unrelated flag in `harness_pin.py`.

**Half-implemented is worse than inert.** A run passing `--case` executed the entire suite, recorded in its metadata that it had selected one case, and withheld its verdict for a selection that never happened. A reader of that artifact would have been misled by it, which a flag doing nothing at all could not manage.

**And `MQC_REQ_HAR_CMN_0019` was never established.** The requirement reads "an unknown case identifier is an error, not an empty run", and its three cases were `112114`, which asserts that two string literals it had just written differ and then checks engine validation instead; `112115` above; and `112116`, which is about `--observations`. The behaviour the requirement names is first implemented by `--tests` in §7.8.3, and `112245` is the first case to establish it.

This is §7.1.0's failure again with an aggravation: **the coverage file asserted coverage that did not exist**, which is worse than a silence because it answers the question a reader would ask and answers it wrongly.

**Retired rather than implemented, at the project owner's decision.** Selecting cases by identifier is one concept, and `testing-standards.md` requires one word per concept; `--tests` already takes one identifier or many, so an individual selection needs no flag of its own.

| | |
|---|---|
| Retired | `--case`, 2026-10-03. Removed from the registry, from §7.1.2's table and from the coverage file |
| Kept | `--tests`, which covers one case and many, and takes a file |
| Safe to remove outright | Nothing read it, so no caller changes behaviour. A flag with a reader would have been deprecated across a release instead |
| Not reused | The name stays retired, for the reason §3.2 gives about identifiers: a reader of stored history would otherwise resolve it to different behaviour |

**The check that would have caught it** is a comparison between the registry and what reads each flag. `flag_coverage.yaml` was built to be that check and it takes an **assertion** about each flag rather than deriving one, so an entry claiming an owner is believed. That is the same shape as the hand-typed field list in §9.4 and the self-consistent inventory in §11.2.2: a file that states a fact it could have computed.

#### 7.8.5 An identifier executes once per run, so a run collecting one twice refuses

Decided 2026-10-16 by the project owner (`harness_test_taxonomy.md` section
1.1). **A named list resolved an identifier to every item carrying it**, so
`--tests 112056` ran 28 executions under one name and logged "1 named case(s)
selected 28 case(s)" as a matter of course. Three failures among them read as
one failing case, and an analysis over identifiers could not tell which input
failed.

**The guard is at collection, for every run**, not only a named one: a full
run executes a parametrised case several times just the same. After the
collection hooks finish, an identifier carried by more than one collected item
refuses the run with `QC_HARNESS_CASE_REPEATED`, naming each identifier and its
count. **Refused rather than skipped**, because nothing about the run is
trustworthy: every aggregate over identifiers is wrong while one identifier
stands for several test cases, and a precondition run that cannot count is the
exit 3 section 3.1 of `framework-rules.md` reserves.

**One implementation in `cmn`, so both repositories are guarded** through the
shared collection hook, and a parametrisation by decorator, by a fixture's
`params` or by `pytest_generate_tests` is caught alike, being caught by its
effect rather than its syntax.

| Collected | Outcome |
|---|---|
| Each identifier once | Runs |
| One identifier more than once | **Refused**, `QC_HARNESS_CASE_REPEATED`, exit 3, each repeated identifier named with its count |

`MQC_CMN_UNI_112153` asserts both rows, and `112154` that a named list of N
identifiers selects exactly N executions.

### 7.11 A band job reports its band, not what it declined to run

Added 2026-10-06 at the project owner's instruction, after reading a P1 gate
job whose last line was:

```
3 failed, 7 passed, 146 deselected
```

**The largest number on the line is not a result.** The 146 is every
precondition plus every case in the other bands, and no rate divides into it: a
reader has to subtract it from a total nothing states to find the denominator.
**"Executed so many, failed so many, skipped so many, pass rate such and
such"** is what the job is opened for.

#### A band job is read for its band

The per-band split exists because a workflow run has one conclusion and a band
is the unit a remedy attaches to: P0 and P1 block a release, a lower band is a
bug to open and quarantine. **So the summary counts what the band selected and
nothing else**, and totals across bands belong to the verdict, which has every
observation and the rules for weighing them.

```
Band P0: 15 selected, 12 executed, 9 passed, 3 failed, 3 skipped behind a failed foundation, 75.0% pass
Band P1: 10 selected, 6 executed, 5 passed, 1 failed, 4 skipped behind a failed foundation, 83.3% pass
Band P2: 35 selected, 34 executed, 29 passed, 5 failed, 1 skipped behind a failed foundation, 85.3% pass
```

**Selected is a denominator a reader can see.** Passed plus failed plus skipped
is what the run was asked to do, and every other figure divides into it, so
nothing has to be inferred.

#### Two rates, because a skip is not a non-event

**Corrected 2026-10-06.** The first version stated one rate, over what
executed, and excluded skips from it entirely. The project owner's objection:
**a dependent is skipped to save cost, not to keep it out of the results**, and
the reason it skipped is a failure upstream, an environment that was not set,
or a defect in our own scripts. **A single rate dropping skips from its
denominator flatters the run by exactly the number of cases it declined to
measure.**

| Rate | Over | Answers |
|---|---|---|
| **Execution** | passed plus failed | Of what ran, how much held |
| **Total** | everything selected | Of what the band set out to establish, how much it established |

```
Band P1: 10 selected, 6 executed, 5 passed, 1 failed, 4 skipped behind a failed foundation
Band P1: execution pass 83.3% (5 of 6), total pass 50.0% (5 of 10)
```

**The gap between them is the cost of the skips**, and it is a figure a reader
should see rather than infer. That band measured six of ten cases: 83.3% was
the honest answer to "of what ran, how much held" and the misleading answer to
"how did P1 do".

**Each rate is printed with its fraction**, so a reader checks the arithmetic
rather than trusting it, which is why a finding carries its population beside
its code.

**The skips are still named by kind**, because the remedy differs. There are
three kinds and each is cleared by a different act:

| The line says | The remedy |
|---|---|
| `skipped behind a prerequisite that did not hold` | Fix the foundation. These clear themselves |
| `skipped as a known failure in quarantine` | Fix the finding, or record a release decision |
| `skipped for a reason of ours` | A fixture, a budget or a provider: ours to repair |

**Quarantine earned its own phrase on 2026-10-08**, when a quarantined case
began skipping before dispatch. It had been arriving in the third row, which
reads as our infrastructure wobbling when it is in fact a model finding
somebody is already repairing. **The counts were right and the phrase was
wrong**, which is the worse of the two: a reader acts on the phrase.

**A zero denominator yields no rate**, which is the rule section 1 states: the
question is unanswerable, and that is never a hundred per cent. **An empty
selection prints nothing at all**, because a row of zeroes reads as a clean
result.

#### 7.11.1 The overall report is a table of bands, and the total decides nothing

Added 2026-10-06 at the project owner's instruction: **for a release decision
the band results matter, and a total tells a reader nothing of substance.**

```
| Band           | Selected | Executed | Passed | Failed | Skipped | Execution pass | Total pass |
|----------------|----------|----------|--------|--------|---------|----------------|------------|
| Band P0        | 15       | 12       | 9      | 3      | 3       | 75.0%          | 60.0%      |
| Band P1        | 10       | 6        | 5      | 1      | 4       | 83.3%          | 50.0%      |
| Bands P2,P3,P4 | 35       | 34       | 29     | 5      | 1       | 85.3%          | 82.9%      |
| Total          | 60       | 52       | 43     | 9      | 8       | 82.7%          | 71.7%      |
```

**A run at 95% overall with one P0 failure does not ship.** The total is the
figure most likely to be quoted and the least able to answer the question
anybody is asking, so the table states it last and says so in the same breath:

> **Release blocking: 4 failure(s) in P0 or P1.**
> **The total decides nothing.**

**P0 and P1 block, and a lower band is a bug to open and quarantine while
review sets the date** (`testing-standards.md` section 2). That is the whole
reason the bands are separate jobs, and a summary that averaged over them would
undo the separation the job split exists to create.

**The table is produced after every band, by a job of its own**, which needs
all three and runs `if: always()`: a band that failed still established what it
established, and a report that appeared only on green is a report nobody needs.

**The arithmetic is the same arithmetic.** `band_table` and `band_lines` share
their denominators, so a band's own line and its row in the table cannot
disagree.

#### 7.11.2 It is the last line, because that is the line read first

Added 2026-10-09 at the project owner's instruction: **the deselected count is
the first thing an engineer inspecting a failure sees, and it is absolutely not
interesting.**

```
=============== 3 failed, 8 passed, 158 deselected in 1.17s ================
```

**That line is pytest's, not ours, and it is last.** `pytest_terminal_summary`
is called by the terminal reporter's `pytest_sessionfinish` **before**
`summary_stats()`, so anything written from that hook lands above pytest's own
line and pytest's own line is what a reader scanning from the bottom finds.

**Two different hooks, because each does something only it can do.**

| Hook | Runs | Does |
|---|---|---|
| `pytest_terminal_summary` | Before `summary_stats()` | Drops `deselected` from the stats, so pytest's line stops reporting it |
| `pytest_unconfigure` | **After** `summary_stats()` | Writes the band's five counts, last |

**The drop has to be early and the write has to be late**, which is why one
hook could never have done both. The first attempt wrote the lines and dropped
the count from one hook, and the drop worked in the harness and was never
copied into the case repository, so the band jobs a reader was actually reading
still carried it.

**All five counts, always, a zero included** (`code-style.md` section 7.1).
pytest omits an empty category by design, so its line cannot answer "how many
were selected" or "were any skipped" and must not be the one a reader relies
on:

```
Band P1: 11 total, 11 executed, 8 passed, 3 failed, 0 skipped
Band P1: execution pass 72.7% (8 of 11), total pass 72.7% (8 of 11)
```

#### 7.11.3 A skip names its own cause, by code, counted

Added 2026-10-09 at the project owner's instruction, after a line read:

```
11 total, 7 executed, 7 passed, 0 failed, 4 skipped, 4 for a reason of ours
```

**The project owner read that and inferred the wrong cause**, taking the four
for cases blocked by the P0 failure in the same run. They were
`QC_HARNESS_FIXTURE_MISSING`: claude had no recorded response for four security
cases, which is a gap in the corpus and not a consequence of anything P0 did.

**So the phrase was correct and useless.** It is ours, and "ours" spans a
missing recording, a stale one, an exhausted budget, an unreachable provider
and a parser error, which take five different remedies. A reader given the
family and not the member has to guess, and the guess was wrong.

**A skip now reports its code and its count**, one line per distinct cause:

```
Band P1: 11 total, 7 executed, 7 passed, 0 failed, 4 skipped
Band P1: skip 1 of 1: 4 QC_HARNESS_FIXTURE_MISSING, no recording for this engine, response or judgement
```

**Keyed on the registered code, not on prose.** `harness_test_taxonomy.md` section 6 is
the single registry, and a skip message opens with its code, so the count is
grouped by a value that already exists rather than by a phrase somebody matched.
An unrecognised code is reported **as the code**, which is informative and
honest, rather than folded into a catch-all.

| Code | What the line says |
|---|---|
| `QC_HARNESS_DEPENDENCY_UNMET` | blocked by a prerequisite at the same or a higher priority that did not hold |
| `QC_HARNESS_QUARANTINED` | a known failure in quarantine, not dispatched |
| `QC_HARNESS_FIXTURE_STALE` | the recording no longer answers this request, response or judgement |
| `QC_HARNESS_BUDGET_EXHAUSTED` | the run reached its spending ceiling |
| `QC_HARNESS_ENGINE_UNREACHABLE` | the provider could not be reached |
| Anything else registered | the code itself, uninterpreted |

**The three phrases this replaces** named a remedy class rather than a cause:
behind a prerequisite that did not hold, a known failure in quarantine, and for a reason of
ours. The first two were right because each mapped to exactly one code. The
third covered nineteen.

#### 7.11.4 The reporting is an API the bands call, not prose each band carries

**At the project owner's instruction**: move as much of the logging out of the
band jobs as possible and have each band call it, so a fail, a skip and a pass
read the same whichever band produced them. Band-specific values stay
band-specific and are passed in.

| Stays in the band | Moves into the API |
|---|---|
| The priority, the report path, whether the floor is blocking | The counts, the skip enumeration, the step summary, the floor verdict |

**Because the duplication is what drifted.** Three hand-written step sets
diverged in their conditions, so the band that failed printed nothing; two
hand-written terminal hooks diverged in whether they dropped pytest's deselected
count. Neither was a decision. Both were copies.

##### And the floor step reports whatever the band did

**A floor step takes GitHub's default condition**, `success()`, so a failing
test step in the same job skips it. The consequence is backwards: on claude, P0
printed no counts because P0 was red, while P1 printed
`11 total, 7 executed, 7 passed, 0 failed, 4 skipped` on the same run. **Same
workflow, same engine, two different logs**, and the band a reader needed the
counts from was the one that had none.

Every graded band's floor step carries `if: always()` now, and
`MQC_CAS_UNI_115720` fails the run when one does not.

**The three band jobs are still three hand-written copies of one procedure**,
differing only in the band label, the priority, the report name and whether the
floor is blocking. That is the cause and this is the symptom: a composite action
would make the divergence impossible rather than detected. It is recorded here
rather than done, because the workflow checks read `run:` lines out of a job and
eight call sites would stop seeing the pytest invocation until
`workflow_support.run_lines` follows a local `uses:`.

**What was lost and deliberately not restored.** pytest's line carries the run
duration. A band's wall clock is in the job's own timing and in the step
summary, and a reader deciding what to fix does not need it in the same breath
as the counts.

#### This does not change the verdict

The verdict keeps its own denominators and its own floor. **This is a report
and that is a decision**, and the two answer different questions: a reader asks
what a band established, and the gate asks whether a run may pass.

#### Where it appears

`pytest_terminal_summary` in each repository's conftest, delegating to
`cmn.band_summary` as every other hook delegates, so the line appears in a
local run and in the job log identically. The gate also writes it to the step
summary, which is what a reader sees without opening the log.

`MQC_CMN_UNI_112332` asserts the arithmetic, including that nothing executed
yields no rate and that a dependency skip stays out of the denominator.

#### 7.11.5 A pass with a warning has its own row

Added 2026-11-06 at the project owner's ruling (`harness_test_taxonomy.md`
section 5.1.2). **A case that passed because the answer corrected itself is
counted under `passw` and not under `passed`**, and the row is printed always,
a zero included, beside the other five:

```
Test results for Band P2 on gemini
total: 12
executed: 12
passed: 10
passw: 1
failed: 1
skipped: 0
execution pass: 91.7% (11 of 12)
total pass: 91.7% (11 of 12)
```

**`executed` and both rates count it as a pass**, because it is one. The
separate row is what asks a reader to look at it, as a skip's row does, and it
is the row a filing tool reads to raise a warning ticket rather than a failure.

**The heading's two values travel as one `Heading`**, the band and the engine,
because they serve only the first line and the counts are what the function is
about.

`MQC_CMN_UNI_112439` asserts the row and the arithmetic.

### 7.12 The failure lister answers which cases went red

Added 2026-10-29. Both runbooks had a section called "when you only want to
know what failed", and both answered it with an inline program in the runbook
text: nothing linted it, no case could reach it, and it read only `failure`
elements, so a leg whose cases broke printed nothing and read as clean.

**`cmn.junit_outcomes` is that command as a file.** It reads one or more JUnit
reports and names the cases each one reported red:

```
python -m cmn.junit_outcomes reports/junit_mqc_unit.xml reports/junit_mqc_system.xml
```

| Answers | Read from |
|---|---|
| **Which** cases went red | This tool, from the JUnit report |
| **Why** one went red | Allure, or the `vendor-report` attachment a failing case carries |

#### A failure and an error are listed apart

**They implicate different code**, which is the division section 7.3 rests the
exit codes on: a failing graded case is a finding about the model, and a case
that errored measured nothing and implicates the harness or the corpus. A
reader scanning for model findings must not meet an instrument defect inside
that list.

**A case carrying both is counted as broken once.** pytest writes an error for
a failure in setup or teardown around an already failing call, and the
instrument defect is the one that decides the remedy.

#### The retired command had a second defect, and it was the quiet one

It read only `failure` elements. **A run whose cases broke printed nothing and
read as clean**, which is the shape section 7.3 exists to keep apart from a
green run. An absent report is refused with exit 4 for the same reason, rather
than printed as no failures: a leg that wrote no report measured nothing.

#### It lives in the harness and is called from each root

**Both runbooks documented it**, so a copy in each repository's `tools/` would
be a copy that drifts. One implementation called with each root is the
arrangement sections 7.2, 7.3 and 7.4 of `code-style.md` already use for the
encoding, header and naming rules, and `cmn/` is importable from a consumer
because the harness ships it.

`MQC_CMN_UNI_112432` asserts the split, the refusal and the counts, and
`MQC_CAS_UNI_115791` asserts that the consumer can call it.


## 8. Configuration

| File | Contents | Why config, not code |
|---|---|---|
| `config/engines.yaml` | Engine roster: model IDs, endpoints, parameters, request spacing | Adding an engine is an entry, never a module (B8) |
| `config/unsupported.yaml` | Declared (test × engine) pairs that cannot run, with reasons | A capability gap must not consume skip budget (A13) |
| `config/quarantine/<engine>.yaml` | Quarantined cases per engine, with reason, `quarantined_on`, `observed_model` and an optional ticket. **Absent means empty, and the directory belongs to the consumer**, which owns the graded cases an entry can be about | §4.6, §4.6.9 |

Credentials are never in configuration. They are read from the environment at runtime and redacted from every log and artifact.

### 8.1 A threshold is a proportion, and nothing checked that it was

`Thresholds` is a frozen dataclass with no `__post_init__`, and
`thresholds_from` builds one with `Thresholds(**declared)` over whatever
`effective_thresholds` a stored artifact happened to carry. Measured on
2026-10-13 against a two-observation suite at a pass rate of 50 percent:

| `pass_floor` supplied | Accepted? | What the run then reported |
|---|---|---|
| `0.90`, the default | yes | red, exit 1 |
| `0.0` | **yes** | **green, exit 0** |
| `-1.0` | **yes** | **green, exit 0** |
| `1.5` | yes | red, exit 1 |
| `100.0` | yes | red, exit 1 |
| `'ninety'` | **yes** | **`TypeError` part-way through evaluation** |

**The numbers are the dangerous row, not the string.** A `TypeError` stops the
run and names itself, which is a bad outcome that announces itself. `0.0` and
`-1.0` turn every run green at exit 0, with no breach recorded and an artifact
that reads as an ordinary pass; `100.0`, the obvious slip for someone who meant
ninety percent, turns every run red for ever. A gate that cannot fail and a gate
that cannot pass are both no gate, and neither of them says so.

**The domain.** A rate is a share of a population, so it lives in the unit
interval; the two counts are populations, so they are whole and at least one.

| Field | Domain | Refuses |
|---|---|---|
| `pass_floor` | `0 < x <= 1` | `-1`, `0`, `1.5`, `100`, `'ninety'` |
| `skip_ceiling`, `priority_skip_ceiling` | `0 < x <= 1` | as above |
| `inconsistency_ceiling` | `0 < x <= 1` | as above |
| `p0_share_ceiling`, `p1_share_ceiling`, `combined_share_ceiling` | `0 < x <= 1` | as above |
| `distribution_minimum` | integer `>= 1` | `0`, `-5`, `2.5`, `'thirty'` |
| `quarantine_window_days` | integer `>= 1` | as above |

**Zero is refused for the ceilings too**, which is not how a ceiling usually
reads and is the one row worth arguing. Decided by the project owner on
2026-10-13: a ceiling of zero leaves no band, because the only share at or under
it is none at all, so the floor it implies sits below zero. And the rule somebody
reaching for it actually wants already exists: "no P0 case may fail" is V1, which
decides it per observation and names the one that failed, where a share ceiling
of zero would report a percentage. A share ceiling exists to tolerate a
proportion, and one that tolerates nothing is a different rule wearing a
ceiling's name.

**One is permitted at both ends.** `pass_floor = 1.0` is a real standard, and
a share ceiling of `1.0` is the off switch for a distribution rule somebody
wants computed and recorded but not enforced.

**Two kinds of threshold live in this project and only one of them was
unchecked.** The distinction is the project owner's, 2026-10-13, and it decides
what this section is for:

**Three kinds of threshold live in this project** and they are not the same
subject. The distinction is the project owner's, 2026-10-13, and it decides what
this section is for:

| | What it is | What stands behind it |
|---|---|---|
| **A threshold's own domain** | What a threshold value may be: the interval a rate lies in, the boundary a case is stated at | **This is the one that was unchecked.** The domain accepted `-1`, and the permitted extremes had no case until the mutation audit asked for one |
| **A suite's threshold** | What a run requires of itself: P0 and P1 pass, P2-P4 answers to a floor, and a blocking-band failure fails the job whatever the lower band did | **Numerous CI runs.** Built, settled after several rounds, and not in question. It is still tested, for harness and CI stability, which is a different thing from being re-decided |
| **A threshold a graded case measures** | A figure in a prompt that the model must carry through: reproduce the stated limit, round only inside a declared tolerance, invent nothing | **A different layer, and a much stricter one.** It lives in the case repository: `model_evaluation_test_plan.md` §9.4 and the `grounding` rule set |

**This section is about the first, and only the first.** §4.3 holds the rules
for the second and `consumer_ci.md` §3.12.2 holds the band floor. The third is
not this repository's at all: the harness owns no case data, and a threshold a
model is asked to respect is corpus material. None is restated here, because a
second copy is the drift §3.1 of `code-style.md` exists to prevent.

**Why the third is stricter, in one line.** A suite threshold tolerates a
proportion by design, because that is what a rate is for. An
instruction-following threshold tolerates nothing it was not granted: the
figure is reproduced as stated, and a rounding is a failure unless the prompt
declared the tolerance that permits it.

**Nothing in the threshold-domain work changes a rule of the second or third
kind.** The validation added here refuses a value nobody could have meant. It
does not move a floor, re-band a case, alter what a failing band costs a job,
or touch what a graded case asks of a model.

**Refusal happens at construction**, decided by the owner the same day, because
that is the one point every path arrives at: the defaults, a configuration load,
`thresholds_from` over a stored artifact, and a tool or test building one by
hand. A check in the loader would leave the other three. It raises `ValueError`
naming the field and the value it was handed, so the message identifies the edit
that caused it rather than the comparison that tripped over it later.

**Validation is not a return value and not a log line.** The harness must break
on an impossible standard rather than proceed under a substituted one: clamping
`1.5` to `1.0`, or falling back to the default, would produce a run whose
artifact claims a standard nobody configured. That is the credential-shaped
failure of §8 applied to thresholds, and the owner's instruction on 2026-10-13
was an error, not a prompt back.

**The retired fields are validated with the rest.** `skip_ceiling` and
`priority_skip_ceiling` are read by nothing since 2026-10-08, but they are still
emitted into `effective_thresholds` as part of the standard a run claims to have
applied, and whoever reads that artifact cannot tell which fields were live.
Their defaults are in range, so no stored configuration is broken by this.

### 8.2 Which side of a threshold its own value falls on

Three comparisons are in use across the seven live thresholds and they do not
all include the boundary. Nothing about the words "floor" and "ceiling" settles
which, so the table is the statement.

| Threshold | Comparison | At exactly the value | Pinned by |
|---|---|---|---|
| `pass_floor` (V2) | `rate >= floor` | **green** | `112004`, and `112005` below it |
| `p0_share_ceiling` (V7) | `share > ceiling` | **green** | `112052`, and `112027` above it |
| `p1_share_ceiling` (V8) | `share > ceiling` | **green** | `112053`, both sides |
| `combined_share_ceiling` (V9) | `share > ceiling` | **green** | `112054`, and `112028` above it |
| `inconsistency_ceiling` | `rate >= ceiling` | **`RUN_UNSOUND`** | `112034`, and below it in the same case |
| `distribution_minimum` | `definitions < minimum` | **a verdict is returned** | `112055`, and `112026` below it |
| `quarantine_window_days` | §4.6.2 | **still current** | `112012` |

**The inconsistency ceiling is the one that excludes its own value, and that is
deliberate.** §4.9.2.1 records the owner's phrasing, that verdicts disagreeing
*at least* a tenth of the time are not reliable verdicts, so the rate that
equals the ceiling is already the unreliable one. V7 to V9 read the other way
because §4.3's table states them as a share **above** the ceiling. Both
readings are intended. Neither is derivable from the name.

**Four rows were unpinned until 2026-10-13.** V8 had no case at all; V7, V9 and
`distribution_minimum` were exercised only on the far side of their boundary. A
comparison that drifted from `>` to `>=` in any of the four would have left the
suite green, which is the failure these cases exist to catch and the reason the
valid range matters more here than the invalid one.

---

## 9. Extensibility

Governed project-wide by **`docs/design/harness_extensibility_standard.md`**, which applies the same approach to the tier APIs, to provider adapters, and to growth in suite count. This section states only what is specific to verdict computation.

**The invariant as it applies here:** adding a test type must not require editing verdict computation. A regression in the function deciding every run's outcome would misreport results for every existing test, not only the new one.

Three consequences for this module:

* **Verdict rules are a registry.** V1 to V9 are not a fixed list. A new test type needing its own gating condition contributes a rule returning `(fired, reason)`; it does not modify the existing ones.
* **Layer semantics are read, not hardcoded.** The verdict function reads `graded` and `distribution_exempt` from layer registration rather than naming `UNI`, `SYS` or `SEC`. The hand-written `SEC` exemption that shipped in the taxonomy is corrected to a declared property.
* **A new outcome must declare its denominator treatment**, pass rate, skip rate, distribution, before it can be registered. An outcome that cannot answer all three would have the verdict function silently choose a default, and that default would be wrong somewhere.

Thresholds are configuration, and the effective values are emitted into result metadata so the standard applied to a run is recoverable from its artifact (standard §14).

---

## 10. Test Inventory: `MQC_CMN_UNI_`

Ungraded preconditions, no priority. All deterministic: synthetic observation sets, no network.

Categories: **P** positive, **N** negative, **B** boundary.

| ID | Cat | Behaviour |
|---|---|---|
| `112000` | P | `green_when_all_rules_satisfied` |
| ~~`112001`~~ | | ~~`red_when_p0_observation_fails`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `112060`. Its P1 input duplicated `112002`, so one case remains |
| `112060` | N | `red_when_a_p0_observation_fails` (V1) |
| `112002` | N | `red_when_p1_observation_fails` (V1) |
| `112003` | P | `green_when_p2_fails_within_pass_floor` (V1) |
| `112004` | B | `green_at_exactly_ninety_percent_pass_rate` (V2) |
| `112005` | N | `red_just_below_ninety_percent_pass_rate` (V2) |
| ~~`112006`~~ | | ~~`green_at_exactly_twenty_percent_skips`~~. **Retired 2026-10-08 with V3 and V4**, `harness_test_taxonomy.md` section 7.4.1.0. A skip has no ceiling, so the boundary it named no longer exists; `112044` states what is still worth asserting |
| ~~`112007`~~ | | ~~`red_just_above_twenty_percent_skips`~~. **Retired 2026-10-08 with V3 and V4**, `harness_test_taxonomy.md` section 7.4.1.0. A skip has no ceiling, so the boundary it named no longer exists; `112044` states what is still worth asserting |
| ~~`112008`~~ | | ~~`green_at_exactly_ten_percent_priority_skips`~~. **Retired 2026-10-08 with V3 and V4**, `harness_test_taxonomy.md` section 7.4.1.0. A skip has no ceiling, so the boundary it named no longer exists; `112044` states what is still worth asserting |
| ~~`112009`~~ | | ~~`red_just_above_ten_percent_priority_skips`~~. **Retired 2026-10-08 with V3 and V4**, `harness_test_taxonomy.md` section 7.4.1.0. A skip has no ceiling, so the boundary it named no longer exists; `112044` states what is still worth asserting |
| ~~`112010`~~ | | ~~`red_when_quarantine_entry_expired`~~. **Retired 2026-11-15 with V5**, section 4.6.15: an expired entry returns its case to selection and fails nothing. `112713` states it |
| `112011` | P | `green_when_quarantine_entry_current` (V5) |
| ~~`112012`~~ | | ~~`expiry_boundary_evaluated_against_injected_date`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `112700`, `112701`, `112702`, `112703`. One case per boundary day |
| `112700` | B | `an_entry_nineteen_days_old_is_still_valid` |
| `112701` | B | `an_entry_twenty_days_old_is_still_valid` |
| `112702` | B | `an_entry_twenty_one_days_old_has_expired` |
| `112703` | B | `an_entry_twenty_two_days_old_has_expired` |
| `112013` | N | `red_when_no_observations_at_all` (V6) |
| `112014` | N | `red_when_no_graded_observations` (V6) |
| `112015` | N | `red_when_every_graded_case_quarantined` (V6) |
| `112016` | N | `red_when_every_pair_unsupported` (V6) |
| `112017` | N | `dependency_skips_excluded_from_skip_denominator` |
| `112018` | N | `unsupported_pairs_excluded_from_skip_denominator` |
| ~~`112019`~~ | | ~~`quarantined_cases_excluded_from_pass_denominator`~~. **Retired 2026-10-08**, section 4.6.12. Quarantine saves the cost of asking again about a known failure and does not stop it being one, so it no longer leaves the denominator; `112061` and `112048` state what replaced it |
| `112044` | N | `the_retired_skip_ceilings_never_fire` |
| `112045` | P | `a_skip_we_caused_leaves_the_pass_rate` |
| ~~`112046`~~ | | ~~`a_skip_the_model_caused_counts_as_a_failure`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `112061`, `112062`, `112063`. One case per skip reason |
| `112061` | N | `a_quarantined_skip_counts_as_a_failure` |
| `112062` | N | `a_skip_behind_a_failed_foundation_counts_as_a_failure` |
| `112063` | N | `a_skip_with_no_reason_counts_as_a_failure` |
| `112047` | B | `a_counted_skip_never_reaches_the_numerator` |
| `112048` | P | `a_dispensed_quarantine_skip_leaves_the_pass_rate` |
| ~~`112049`~~ | | ~~`each_kind_of_skip_is_named_by_its_remedy`~~. **Retired 2026-10-09**, section 7.11.3. It asserted a phrase per remedy class and the line now names the cause per case, which is a different assertion; `112051` states it |
| `112051` | P | `every_skip_names_its_case_and_its_cause` |
| `112050` | N | `a_skipped_case_publishes_and_files_nothing` |
| `112343` | P | `a_registered_family_round_trips_and_leaves_no_trace` |
| `112344` | N | `a_precondition_that_skipped_fails_the_run` |
| `400005` | N | `a_precondition_that_failed_fails_the_run_with_exit_3` (taxonomy 7.5.2) |
| `400006` | N | `a_calibration_failure_or_skip_exits_3` (tier3 9.3) |
| `400007` | N | `a_stale_index_requirement_count_is_reported` (section 10.12) |
| `112345` | P | `a_case_whose_environment_scope_is_absent_is_deselected` |
| `112355` | N | `a_marker_registry_disagreeing_with_the_code_is_reported` (taxonomy 7.5.1) |
| `112356` | N | `an_unreadable_marker_registry_is_refused` (taxonomy 7.5.1) |
| `112357` | N | `a_registry_with_no_markers_is_refused` (taxonomy 7.5.1) |
| `112358` | N | `the_marker_applied_is_the_marker_read` (taxonomy 7.5.1) |
| `112359` | N | `a_mutable_production_record_is_reported` (taxonomy 15.8) |
| `112360` | N | `a_red_verdict_is_never_green` (taxonomy 15.8) |
| `112361` | B | `score_spread_needs_two_scores_exactly` (taxonomy 15.8) |
| `112362` | B | `the_permitted_extremes_of_each_domain_are_accepted` (8.1) |
| `112363` | N | `a_module_not_matching_its_declared_digest_is_refused` (taxonomy 15.10) |
| `112364` | N | `a_control_rewrite_leaves_a_recoverable_backup` (taxonomy 15.10) |
| `112365` | P | `a_declared_digest_is_written_without_losing_the_reasons` (taxonomy 15.2.2) |
| `112366` | N | `a_workflow_engine_list_off_the_roster_is_reported` (CI pipeline 8.5) |
| `112367` | N | `a_live_workflow_missing_an_engine_key_is_reported` (CI pipeline 8.5.4) |
| `112368` | N | `a_layer_or_outcome_disagreeing_with_its_table_is_reported` (taxonomy 3, 7.4.0) |
| `112369` | N | `a_priority_condition_disagreeing_with_its_table_is_reported` (taxonomy 4.1.0) |
| `112370` | N | `a_criticality_rank_disagreeing_with_its_table_is_reported` (taxonomy 6.5) |
| `112371` | B | `a_layer_block_touching_another_at_its_bound_is_refused` (taxonomy 3.2.1) |
| `112372` | N | `a_band_table_total_disagreeing_with_its_bands_is_reported` (7.11.3) |
| `112373` | P | `a_skip_reason_is_read_whatever_shape_pytest_gives_it` (7.11.2) |
| `112374` | B | `a_precondition_skip_line_appears_only_when_one_skipped` (7.11.2) |
| `112375` | P | `a_runner_is_recognised_and_each_deselection_counted` (taxonomy 7.5.1) |
| `112376` | P | `a_marker_block_is_read_the_way_pytest_reads_it` (taxonomy 7.5.1) |
| `112377` | N | `an_audit_refuses_a_module_a_live_audit_holds` (taxonomy 15.11) |
| `112378` | P | `a_lock_left_by_a_dead_audit_is_cleared` (taxonomy 15.11) |
| ~~`112379`~~ | N | ~~`the_mutation_audit_runs_on_a_harness_update`~~ (CI pipeline 5A) |
| `112380` | N | `a_registered_code_absent_from_the_taxonomy_is_reported` (taxonomy 6) |
| `112381` | N | `a_section_number_with_an_inner_letter_is_read_whole` (code-style 7.3) |
| `112382` | N | `a_requirement_stated_two_ways_is_reported` (10.17.1) |
| `112383` | N | `an_audit_run_reads_no_standard_input` (taxonomy 15.5.1) |
| `112384` | N | `a_control_that_raises_leaves_no_backup` (taxonomy 15.5.1) |
| `112385` | N | `a_case_that_crashes_is_broken_and_the_run_exits_3` (taxonomy 5.1.1) |
| `112438` | P | `a_case_passing_with_a_warning_is_counted_as_passw` (taxonomy 5.1.2) |
| `112439` | P | `a_passw_count_has_its_own_row_and_counts_as_a_pass` (7.11.5) |
| `112440` | B | `a_passw_observation_counts_toward_every_pass_floor` (taxonomy 5.1.2) |
| `112441` | P | `a_passw_case_carries_its_warning_code_in_junit` (taxonomy 5.1.2) |
| `112442` | N | `a_precondition_passing_with_a_warning_fails_the_run` (taxonomy 5.1.2.1) |
| `112446` | P | `a_missing_artifact_skips_only_its_case` (taxonomy 5.1.3) |
| `112447` | P | `a_missing_artifact_skip_carries_its_kind_and_path_in_junit` (taxonomy 5.1.3) |
| `112448` | P | `a_missing_artifact_skip_carries_its_allure_labels` (taxonomy 5.1.3) |
| `112449` | N | `a_missing_artifact_record_without_a_kind_or_path_is_refused` (taxonomy 5.1.3) |
| `112450` | N | `a_run_with_a_missing_artifact_exits_3` (taxonomy 5.1.3) |
| `112463` | N | `a_replay_gap_in_any_observation_skips_the_whole_case` (taxonomy 5.1.3.1) |
| `112464` | N | `a_stale_judgement_skips_the_whole_case_with_its_code` (taxonomy 5.1.3.1) |
| `112465` | P | `a_case_with_no_replay_gap_is_left_to_its_caller` (taxonomy 5.1.3.1) |
| `112466` | P | `a_missing_artifact_raised_in_the_call_is_labelled_in_junit` (taxonomy 5.1.3.1) |
| `112467` | P | `a_missing_artifact_raised_in_the_call_carries_allure_labels` (taxonomy 5.1.3.1) |
| `112468` | N | `a_call_time_skip_names_its_code_on_the_band_line` (taxonomy 5.1.3.1) |
| `112469` | P | `a_declared_missing_artifact_skips_every_graded_case` (taxonomy 5.1.3.2) |
| `112470` | N | `a_malformed_missing_artifact_value_is_refused` (taxonomy 5.1.3.2) |
| `112471` | P | `a_precondition_or_an_undeclared_run_is_left_alone` (taxonomy 5.1.3.2) |
| `112472` | N | `a_declared_missing_preconditions_record_skips_graded_cases` (taxonomy 5.1.3.2) |
| `112473` | N | `a_carry_file_from_another_served_model_skips_its_dependents` (7.6.3) |
| `112474` | N | `the_served_model_reaches_the_carried_provenance` (7.6.3) |
| `112391` | N | `a_run_refuses_a_module_a_live_audit_holds_but_its_own` (taxonomy 15.12.1) |
| `112392` | N | `an_abandoned_backup_is_restored_verified_and_the_run_refused` (taxonomy 15.12.2) |
| `112393` | N | `a_failed_restore_keeps_the_backup_and_names_both_recoveries` (taxonomy 15.12.2) |
| `112394` | N | `a_restore_not_matching_its_declared_digest_keeps_the_backup` (taxonomy 15.12.2) |
| `112395` | P | `each_audit_event_is_flushed_to_a_log_named_for_its_start` (taxonomy 15.12.3) |
| `112396` | P | `a_finished_audit_keeps_its_log_and_removes_every_older_one` (taxonomy 15.12.3) |
| `112397` | N | `a_refusal_quotes_the_last_progress_line_and_its_age` (taxonomy 15.12.3) |
| `112414` | N | `an_audit_is_deselected_unless_the_run_asks_for_it` (taxonomy 15.13.1) |
| `112415` | P | `a_stop_request_ends_an_audit_and_restores_its_module` (taxonomy 15.13.2) |
| `112416` | N | `a_stop_request_for_another_process_does_not_stop_an_audit` (taxonomy 15.13.2) |
| `112417` | P | `an_audit_stopped_on_request_refuses_and_logs_the_stop` (taxonomy 15.13.2) |
| `112418` | B | `the_stop_command_passes_only_once_every_module_is_restored` (taxonomy 15.13.2) |
| `112422` | N | `a_prose_edit_is_redeclared_and_a_code_edit_refused` (taxonomy 15.14) |
| `112423` | P | `a_parallel_audit_matches_serial_and_never_writes_the_module` (taxonomy 15.15) |
| `112424` | N | `an_isolated_audit_lock_does_not_refuse_an_ordinary_run` (taxonomy 15.15) |
| `112425` | P | `a_mutant_meets_the_cases_that_import_its_module_first` (taxonomy 15.16) |
| `112426` | N | `a_refused_control_names_the_failing_cases` (taxonomy 15.4.1) |
| `112427` | P | `the_command_line_defaults_to_the_audit_targets` (taxonomy 15.4.2) |
| `112428` | N | `the_seeing_modules_leave_out_the_mutation_layer` (taxonomy 15.16.1) |
| `112429` | N | `seeing_cases_failing_unmutated_refuse_the_audit` (taxonomy 15.16.1) |
| `112419` | N | `an_exchange_report_holds_each_observation_and_judge_prompt` (5.5) |
| `112420` | N | `every_case_that_dispatched_attaches_its_exchanges` (5.5) |
| `112346` | N | `a_document_naming_no_repository_is_reported` |
| `112347` | P | `a_case_announces_its_node_identifier_before_running` |
| `112348` | N | `a_case_block_disagreeing_with_its_module_is_reported` |
| `112352` | N | `an_unresolved_or_duplicated_citation_is_reported` |
| `112353` | N | `a_readme_without_a_changelog_is_reported` |
| `112399` | N | `a_section_sitting_out_of_numeric_order_is_reported` (code-style 7.5) |
| `112354` | P | `the_rule_set_hash_is_populated_not_only_compared` |
| `112020` | P | `security_layer_excluded_from_distribution_ceiling` |
| `112021` | N | `precondition_failure_blocks_graded_evaluation` |
| `112022` | N | `precondition_skip_is_a_failure` |
| `112023` | P | `reports_every_breached_rule_not_only_the_first` |
| `112024` | P | `verdict_is_pure_for_identical_input` |
| `112025` | N | `verdict_does_not_read_system_clock` |
| `112026` | B | `distribution_check_returns_no_verdict_below_thirty_cases` |
| `112027` | N | `red_when_p0_share_exceeds_ten_percent` |
| `112028` | N | `red_when_combined_p0_p1_exceeds_thirty_percent` |
| `112052` | B | `p0_share_at_exactly_the_ceiling_is_permitted` (V7, 10.38) |
| `112053` | B | `p1_share_decides_on_both_sides_of_its_ceiling` (V8, 10.38) |
| `112054` | B | `combined_share_at_exactly_the_ceiling_is_permitted` (V9, 10.38) |
| `112055` | B | `distribution_returns_a_verdict_at_exactly_the_minimum` (10.38) |
| ~~`112056`~~ | | ~~`a_rate_outside_the_unit_interval_is_refused`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `112064`, `112065`, `112066`, `112067`, `112068`, `112069`, `112070`, `112071`, `112072`, `112073`, `112074`, `112075`, `112076`, `112077`, `112078`, `112079`, `112080`, `112081`, `112082`, `112083`, `112084`, `112085`, `112086`, `112087`, `112088`, `112089`, `112090`, `112091`. One case per rate and value |
| `112064` | N | `a_combined_share_ceiling_of_minus_one_is_refused` |
| `112065` | N | `a_combined_share_ceiling_of_zero_is_refused` |
| `112066` | N | `a_combined_share_ceiling_of_one_and_a_half_is_refused` |
| `112067` | N | `a_combined_share_ceiling_of_one_hundred_is_refused` |
| `112068` | N | `a_inconsistency_ceiling_of_minus_one_is_refused` |
| `112069` | N | `a_inconsistency_ceiling_of_zero_is_refused` |
| `112070` | N | `a_inconsistency_ceiling_of_one_and_a_half_is_refused` |
| `112071` | N | `a_inconsistency_ceiling_of_one_hundred_is_refused` |
| `112072` | N | `a_p0_share_ceiling_of_minus_one_is_refused` |
| `112073` | N | `a_p0_share_ceiling_of_zero_is_refused` |
| `112074` | N | `a_p0_share_ceiling_of_one_and_a_half_is_refused` |
| `112075` | N | `a_p0_share_ceiling_of_one_hundred_is_refused` |
| `112076` | N | `a_p1_share_ceiling_of_minus_one_is_refused` |
| `112077` | N | `a_p1_share_ceiling_of_zero_is_refused` |
| `112078` | N | `a_p1_share_ceiling_of_one_and_a_half_is_refused` |
| `112079` | N | `a_p1_share_ceiling_of_one_hundred_is_refused` |
| `112080` | N | `a_pass_floor_of_minus_one_is_refused` |
| `112081` | N | `a_pass_floor_of_zero_is_refused` |
| `112082` | N | `a_pass_floor_of_one_and_a_half_is_refused` |
| `112083` | N | `a_pass_floor_of_one_hundred_is_refused` |
| `112084` | N | `a_priority_skip_ceiling_of_minus_one_is_refused` |
| `112085` | N | `a_priority_skip_ceiling_of_zero_is_refused` |
| `112086` | N | `a_priority_skip_ceiling_of_one_and_a_half_is_refused` |
| `112087` | N | `a_priority_skip_ceiling_of_one_hundred_is_refused` |
| `112088` | N | `a_skip_ceiling_of_minus_one_is_refused` |
| `112089` | N | `a_skip_ceiling_of_zero_is_refused` |
| `112090` | N | `a_skip_ceiling_of_one_and_a_half_is_refused` |
| `112091` | N | `a_skip_ceiling_of_one_hundred_is_refused` |
| `112057` | N | `a_non_numeric_threshold_is_refused` (8.1) |
| ~~`112058`~~ | | ~~`a_population_count_below_one_is_refused`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `112092`, `112093`, `112094`, `112095`, `112096`, `112097`, `112098`. One case per count and value, and the registration check it carried is a case of its own |
| `112092` | N | `a_distribution_minimum_of_zero_is_refused` |
| `112093` | N | `a_distribution_minimum_of_minus_one_is_refused` |
| `112094` | N | `a_distribution_minimum_of_minus_five_is_refused` |
| `112095` | N | `a_quarantine_window_days_of_zero_is_refused` |
| `112096` | N | `a_quarantine_window_days_of_minus_one_is_refused` |
| `112097` | N | `a_quarantine_window_days_of_minus_five_is_refused` |
| `112098` | P | `every_threshold_declares_a_domain` |
| `112099` | P | `every_threshold_field_has_refusal_cases` |
| `112059` | N | `a_stored_artifact_carrying_an_impossible_threshold_refuses` (8.1) |
| `112100` | P | `demotion_orders_single_match_before_multiple` |
| `112101` | P | `security_cases_are_never_demoted` |
| `112430` | N | `a_judge_decidable_case_claiming_p0_is_reported` (`harness_test_taxonomy.md` section 4.1.2.1) |
| `112431` | P | `a_judge_decidable_case_priced_at_p2_is_accepted` (as above) |
| `112300` | N | `rtm_row_with_no_test_is_a_coverage_gap` (T2) |
| `112301` | N | `rtm_naming_absent_test_is_rejected` (T3) |
| `112302` | N | `test_with_requirement_id_absent_from_rtm_is_rejected` (T4) |
| `112102` | P | `cli_defaults_are_recorded_in_metadata` |
| `112103` | P | `defaulted_engine_emits_warning_into_artifact` |
| `112104` | P | `rule_set_content_hash_recorded_in_metadata` |
| `112105` | P | `effective_thresholds_recorded_in_metadata` (9.3) |
| `112106` | P | `new_layer_respects_declared_graded_flag` (9.1) |
| `112107` | P | `new_layer_respects_declared_distribution_exemption` (9.1) |
| `112108` | N | `outcome_without_declared_denominator_treatment_is_rejected` (9.4) |
| `112109` | P | `registered_verdict_rule_is_evaluated_without_core_change` (9.2) |
| `112200` | N | `emitted_code_absent_from_registry_is_rejected` |
| `112201` | N | `registered_code_with_no_emit_site_is_reported` |
| `112202` | N | `unregistered_code_in_a_live_specification_is_reported` |
| `112262` | N | `every_code_production_code_names_is_registered` |
| `112462` | N | `a_retired_code_is_refused_and_named_by_nothing` (`harness_test_taxonomy.md` 6.2.2) |
| `112203` | N | `stated_inventory_counts_disagreeing_with_rows_is_reported` |
| `112110` | P | `option_registry_yields_identical_flags_to_both_surfaces` |
| ~~`112111`~~ | | ~~`invalid_enumerated_flag_value_is_rejected_at_parse_time`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `112155`, `112156`. One case per flag |
| `112155` | N | `a_mode_of_cached_is_rejected_at_parse_time` |
| `112156` | N | `an_extra_columns_of_keep_is_rejected_at_parse_time` |
| `112112` | P | `verdict_recomputable_from_stored_artifacts` |
| `112113` | N | `precondition_failure_exits_three_not_one` |
| ~~`112114`~~ | | ~~`unknown_case_identifier_is_an_error_not_an_empty_run`~~. **Retired 2026-10-03 with `--case`**, section 7.8.4. It asserted that two string literals it had just written differ, then checked engine validation; the behaviour its requirement names is established by `112245` |
| ~~`112115`~~ | | ~~`case_flag_selects_exactly_one_case`~~. **Retired 2026-10-03 with `--case`**, section 7.8.4. The identifier stays retired rather than rebound |
| `112116` | P | `observations_override_replaces_configured_count` |
| `112117` | N | `diagnostic_run_returns_no_verdict_code` |
| `112204` | P | `run_context_and_gated_flag_recorded_in_metadata` |
| `112118` | N | `verdict_tool_refuses_artifacts_marked_ungated` |
| `112119` | P | `out_dir_names_where_both_artifacts_are_written` |
| `112205` | P | `run_scoped_fields_emitted_per_result_not_in_a_manifest_alone` |
| `112206` | P | `observation_assembled_from_tier_results_and_case_metadata` |
| `112207` | N | `truncated_duration_excluded_from_latency_statistics` |
| `112208` | N | `result_missing_a_required_metadata_field_is_rejected` |
| `112120` | P | `no_filter_yields_selection_mode_full` |
| `112121` | P | `change_scoped_selection_still_yields_a_verdict` |
| ~~`112122`~~ | | ~~`manual_filter_yields_no_verdict`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `112157`, `112158`, `112159`, `112160`, `112161`, `112162`, `112163`, `112164`. One case per selector flag, and a case that every registered selector has one |
| `112157` | N | `a_family_filter_yields_no_verdict` |
| `112158` | N | `a_module_filter_yields_no_verdict` |
| `112159` | N | `an_observations_override_yields_no_verdict` |
| ~~`112160`~~ | | ~~`a_priority_filter_yields_no_verdict`~~. **Retired 2026-10-21**: a band chosen alone is a computed selection (section 7.1.4). Replaced by `112177` and `112178` |
| `112161` | N | `a_requirement_filter_yields_no_verdict` |
| `112162` | N | `a_tag_filter_yields_no_verdict` |
| `112163` | N | `a_tests_filter_yields_no_verdict` |
| `112164` | N | `a_tests_file_filter_yields_no_verdict` |
| `112171` | P | `every_manual_selector_flag_has_a_case` |
| `112209` | P | `selection_mode_recorded_per_result` |
| `112210` | N | `debug_artifact_name_does_not_match_collector_pattern` |
| `112211` | P | `debug_rows_carry_ci_debug_context_and_ungated_flag` |
| `112123` | N | `verdict_tool_refuses_a_manual_selection_artifact` |
| ~~`112124`~~ | | ~~`gated_derived_from_selection_preconditions_and_run_context`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `112165`, `112166`, `112167`, `112168`, `112169`, `112170`. One case per context, selection and precondition outcome |
| `112165` | P | `a_full_ci_run_with_passing_preconditions_is_gated` |
| `112166` | P | `a_change_scoped_ci_run_is_gated` |
| `112167` | N | `a_manual_ci_selection_is_not_gated` |
| `112168` | N | `a_ci_run_with_failed_preconditions_is_not_gated` |
| `112169` | N | `a_debug_ci_run_is_not_gated` |
| `112170` | N | `a_local_run_is_not_gated` |
| `112172` | P | `outside_actions_the_context_is_local` |
| `112173` | P | `an_on_demand_workflow_runs_in_ci_debug` |
| `112174` | P | `any_other_workflow_runs_in_ci` |
| `112175` | N | `actions_without_a_workflow_reference_is_ci_debug` |
| `112176` | P | `the_session_hands_every_case_the_run_context_it_built` |
| `112177` | P | `a_priority_band_alone_yields_selection_mode_band` |
| `112178` | N | `a_priority_band_with_another_selector_is_manual` |
| `112179` | P | `a_band_ci_run_whose_preconditions_held_is_gated` |
| `112180` | N | `a_band_typed_at_a_terminal_is_not_gated` |
| `112181` | P | `passing_preconditions_write_their_record` |
| `112182` | N | `a_failed_precondition_removes_the_record` |
| `112183` | P | `a_matching_record_counts_as_preconditions_executed` |
| `112184` | N | `a_record_from_another_commit_is_refused_naming_the_field` |
| `112185` | B | `an_absent_record_counts_as_not_executed_and_is_not_refused` |
| `112186` | N | `a_keyword_narrowed_selection_yields_no_verdict` |
| `112187` | B | `a_selection_no_pytest_selector_narrowed_keeps_its_mode` |
| `112188` | N | `a_graded_invocation_leaving_out_a_layer_is_reported` |
| `112189` | N | `a_graded_job_not_gated_on_the_preconditions_is_reported` (`harness_ci_pipeline.md` 8.6) |
| `112190` | N | `a_runner_label_disagreeing_with_the_pin_is_reported` (`harness_ci_pipeline.md` 8.7) |
| `112191` | N | `a_job_concluding_a_run_it_did_not_earn_is_reported` (`harness_ci_pipeline.md` 8.8) |
| `112125` | N | `refusal_exits_four_not_one` |
| `112126` | B | `full_selection_under_debug_context_is_still_ungated` |
| `112212` | B | `first_run_on_a_branch_has_no_previous_conclusion_to_compare` |
| `112213` | P | `summary_records_job_run_number_both_refs_and_changed_areas` |
| `112214` | B | `fixture_ref_defaults_to_code_ref_when_not_supplied` |
| `112127` | P | `manual_full_dispatch_of_ci_is_gated_and_yields_a_verdict` |
| `112215` | P | `graded_result_records_its_evaluation_family` |
| `112216` | N | `unregistered_family_value_is_rejected` |
| `112217` | B | `precondition_result_carries_no_family` |
| `112218` | P | `result_records_the_platform_it_ran_on` |
| `112303` | N | `collected_test_absent_from_an_inventory_fails_the_run` |
| `112029` | P | `distribution_check_reports_the_demoted_case_count` |
| `112304` | N | `rtm_families_disagreeing_with_the_inventory_are_reported` |
| `112305` | N | `inventory_name_violating_the_callable_pattern_is_reported` |
| `112306` | N | `test_name_disagreeing_with_its_inventory_row_is_reported` |
| `112128` | N | `an_overlapping_identifier_block_is_rejected` |
| `112129` | P | `a_complete_declaration_registers_and_is_read` |
| `112130` | P | `a_case_below_its_ceiling_is_detectable_from_its_record` |
| `112131` | N | `a_priority_above_every_matched_condition_is_a_breach` |
| `112307` | N | `a_declared_requirement_with_no_row_is_reported` |
| `112308` | P | `families_agreeing_with_the_inventory_pass` |
| `112309` | P | `every_check_runs_rather_than_stopping_at_the_first` |
| `112310` | N | `an_unknown_matrix_column_is_rejected` |
| `112311` | B | `the_harness_matrix_omits_the_families_column` |
| `112312` | P | `the_live_harness_matrix_passes_every_check` |
| `112132` | N | `argparse_rejects_the_same_values_the_registry_does` |
| `112133` | P | `mode_defaults_to_replay_so_nothing_spends_quota` |
| `112134` | P | `a_green_gated_artifact_exits_zero` |
| `112135` | N | `an_unreadable_artifact_is_an_argument_error` |
| `112136` | B | `an_unrecorded_threshold_falls_back_to_the_default` |
| `112219` | B | `latency_is_absent_rather_than_zero_when_nothing_measured` |
| ~~`112220`~~ | | ~~`changed_areas_distinguish_harness_from_tests`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `112258`, `112259`, `112260`, `112261`. One case per changed area |
| `112258` | P | `a_production_change_is_attributed_to_the_harness` |
| `112259` | P | `a_test_change_is_attributed_to_the_tests` |
| `112260` | P | `a_change_to_both_is_attributed_to_both` |
| `112261` | B | `a_documentation_change_is_attributed_to_neither` |
| `112221` | N | `a_field_the_record_does_not_declare_is_rejected` |
| `112222` | N | `requirements_files_disagreeing_with_pyproject_fail` |
| `112223` | N | `every_imported_package_is_declared` |
| `112224` | N | `random_test_ordering_is_declared` |
| `112500` | N | `every_callable_carries_parameter_and_return_hints` |
| `112501` | N | `pep_563_future_annotations_import_is_rejected` |
| `112502` | N | `every_python_file_carries_its_spdx_header` |
| `112225` | N | `every_package_on_disk_is_configured_for_the_build` |
| `112137` | P | `consumer_registry_loads_every_declared_entry` |
| `112138` | N | `a_consumer_entry_without_a_repository_is_rejected` |
| `112139` | B | `an_absent_consumer_registry_is_a_starting_condition` |
| `112140` | N | `selecting_named_tests_yields_no_verdict` |
| `112141` | B | `an_unnamed_harness_branch_falls_back_to_the_default_ref` |
| `112142` | P | `a_named_harness_branch_resolves_to_its_paired_consumer_ref` |
| `112226` | N | `an_identifier_appearing_twice_in_one_inventory_is_reported` |
| `112326` | N | `an_identifier_bound_by_two_callables_is_reported` |
| `112525` | N | `a_workflow_emitting_one_mandated_artifact_is_reported` |
| `112526` | N | `a_file_date_line_missing_or_stale_is_reported` |
| `112527` | N | `a_collected_module_no_gate_selects_is_reported` (`harness_test_taxonomy.md` 13.6) |
| `112528` | N | `a_module_reading_a_local_clock_is_reported` (`code-style.md` 8.3) |
| `112037` | N | `an_entry_whose_model_changed_is_expired` |
| `112038` | P | `an_unconfirmed_entry_is_honoured_and_never_red` |
| `112039` | P | `an_absent_quarantine_file_is_an_empty_quarantine` |
| `112040` | P | `the_consulted_quarantine_hash_is_recorded` |
| `112041` | N | `a_malformed_ticket_reference_is_reported` |
| ~~`112042`~~ | | ~~`the_named_evaluation_date_reaches_quarantine_expiry`~~. **Retired 2026-11-15 with V5**, section 4.6.15: the verdict no longer turns red on expiry, so the date on its command line decides none. The consumer passes its date to `in_force_cases` at collection, which `112704` to `112709` cover |
| `112043` | P | `reconciling_decides_each_entry_from_what_was_observed` |
| `112239` | P | `every_required_result_field_is_emitted` |
| `112240` | P | `a_failing_case_reports_every_call_it_made` |
| `112145` | N | `a_registered_adapter_off_the_roster_is_reported` |
| `112146` | N | `an_identifier_outside_its_module_block_is_reported` |
| `112147` | P | `a_pass_reports_the_bands_it_excluded` |
| `112148` | N | `a_required_field_the_code_does_not_emit_is_reported` |
| `112149` | N | `an_engine_absent_from_the_registry_is_refused` |
| `112150` | N | `an_engine_off_the_roster_is_refused_before_it_runs` |
| `112151` | N | `a_pylint_invocation_differing_from_the_rest_is_reported` |
| `112152` | N | `a_duplicated_yaml_key_is_reported` |
| `112153` | N | `an_identifier_collected_twice_refuses_the_run` (7.8.5) |
| `112154` | B | `a_named_list_selects_one_execution_per_identifier` (7.8.5) |
| `112241` | P | `a_case_in_two_families_publishes_both` |
| `112242` | P | `a_shared_case_counts_toward_every_family_it_addresses` |
| `112243` | N | `a_repeated_family_value_is_reported` |
| `112244` | P | `a_named_test_selection_runs_exactly_those_tests` |
| `112245` | N | `a_stale_named_entry_is_reported` |
| `112246` | P | `a_named_list_is_read_from_a_file` |
| `112247` | P | `a_family_selection_runs_every_case_addressing_it` |
| `112248` | P | `a_requirement_selection_intersects_with_a_family` |
| `112249` | N | `a_selector_the_matrix_cannot_resolve_is_reported` |
| `112250` | P | `a_missing_test_named_in_a_file_is_skipped_not_refused` |
| `112251` | P | `a_recorded_observation_publishes_its_fields` |
| `112252` | P | `a_failing_case_attaches_its_history` |
| `112253` | P | `the_published_fields_reach_a_real_allure_result` |
| `112254` | P | `a_module_selection_keeps_only_that_modules_cases` |
| `112255` | N | `a_document_outside_the_register_is_reported` |
| `112256` | P | `an_index_resolves_a_family_without_the_rest_of_its_row` |
| `112257` | N | `a_live_step_without_a_spend_ceiling_is_reported` |
| `112263` | N | `a_local_action_spending_without_a_ceiling_is_reported` |
| `112313` | N | `a_collected_test_named_in_no_matrix_row_is_reported` |
| `112314` | N | `an_index_case_count_disagreeing_with_its_design_is_reported` |
| `112600` | P | `the_default_judge_engine_is_gemini` |
| `112601` | P | `a_configured_judge_engine_overrides_the_default` |
| `112602` | N | `a_judge_engine_absent_from_the_roster_is_rejected` |
| `112603` | N | `an_engine_without_structured_output_cannot_judge` |
| `112315` | N | `a_harness_test_reading_a_credential_is_reported` |
| `112227` | P | `invention_and_omission_are_both_registered_codes` |
| `112228` | N | `family_table_disagreeing_with_the_code_registry_is_reported` |
| `112229` | N | `every_requirement_in_the_matrix_appears_in_the_plan` |
| `112230` | N | `a_registered_family_without_ground_truth_is_reported` |
| `112604` | P | `an_absent_judge_model_falls_back_to_the_roster_entry` |
| `112605` | P | `a_judge_model_distinct_from_the_candidate_is_expressible` |
| `112606` | N | `a_probe_that_omits_the_judge_subject_is_reported` |
| `112607` | P | `a_recorded_judgement_is_replayed_for_the_same_request` |
| `112608` | N | `a_judgement_from_a_different_judge_model_is_stale` |
| `112609` | N | `a_judgement_whose_request_hash_moved_is_stale` |
| `112610` | N | `a_missing_judgement_raises_rather_than_judging_live` |
| `112503` | N | `a_document_or_data_file_without_an_spdx_header_is_reported` |
| `112615` | N | `two_candidate_engines_judged_by_one_judge_do_not_share` |
| `112324` | N | `an_untraced_test_is_reported_against_either_matrix` |
| `112412` | N | `with_prerequisites_under_a_keyword_filter_is_refused` |
| `112413` | B | `with_prerequisites_without_any_filter_warns_and_proceeds` |
| `112325` | N | `an_inventory_row_without_an_implementation_is_reported` |
| `112036` | B | `any_failure_earns_two_further_observations` |
| `112524` | N | `a_workflow_step_running_an_absent_script_is_reported` |
| `112144` | P | `the_corpus_selection_is_resolved_at_configure_time` |
| `112611` | P | `judge_mode_defaults_to_whatever_mode_is` |
| `112612` | N | `a_live_candidate_with_a_replayed_judge_is_refused` |
| `112616` | P | `the_judge_can_be_withheld_with_either_candidate_mode` |
| `112617` | N | `only_a_debug_workflow_can_withhold_the_judge` |
| `112618` | N | `a_calibration_case_the_run_did_not_ask_for_is_deselected` (`tier3_evaluation.md` 9.2) |
| `112619` | P | `a_calibration_case_asked_for_under_a_live_judge_is_kept` (`tier3_evaluation.md` 9.2) |
| `112620` | N | `calibration_asked_for_without_a_live_judge_is_refused` (`tier3_evaluation.md` 9.2) |
| `112621` | P | `a_judged_case_rests_on_its_family_calibration` (`tier3_evaluation.md` 9.4) |
| `112622` | N | `nothing_rests_on_a_calibration_the_run_did_not_collect` (`tier3_evaluation.md` 9.4) |
| `112623` | P | `a_band_rests_on_the_calibration_carried_to_it` (`tier3_evaluation.md` 9.4.1) |
| `112624` | N | `a_carried_band_foundation_is_not_a_calibration` (`tier3_evaluation.md` 9.4.1) |
| `112625` | P | `a_record_reads_back_valid_under_the_same_judge` (`tier3_evaluation.md` 9.4.2) |
| `112626` | N | `a_judge_serving_another_model_invalidates_the_record` (`tier3_evaluation.md` 9.4.2) |
| `112627` | N | `changed_samples_or_another_judge_invalidate_it` (`tier3_evaluation.md` 9.4.2) |
| `112628` | N | `no_record_skips_every_judged_case` (`tier3_evaluation.md` 9.4.2) |
| `112629` | N | `a_failed_family_skips_only_its_judged_cases` (`tier3_evaluation.md` 9.4.2) |
| ~~`112630`~~ | | ~~`an_unreadable_record_refuses_the_run`~~. **Retired 2026-11-17**, `tier3_evaluation.md` section 9.4.3: a record that will not parse is a missing artifact and refuses nothing. `112458` and `112460` replace it |
| `112631` | B | `a_session_not_asking_reads_no_record` (`tier3_evaluation.md` 9.4.2) |
| `112632` | N | `an_unreadable_judge_identity_invalidates_it` (`tier3_evaluation.md` 9.4.2) |
| `112504` | N | `a_runbook_command_naming_an_undeclared_input_is_reported` |
| `112505` | N | `a_branch_name_outside_the_grammar_is_reported` |
| `112506` | N | `a_referent_of_no_registered_kind_is_reported` |
| `112507` | B | `staleness_is_silent_then_warned_then_red_at_its_bounds` |
| `112508` | N | `a_development_branch_targeting_main_is_reported` |
| `112509` | N | `a_merge_bringing_main_into_a_branch_is_reported` |
| `112030` | N | `a_broken_graded_observation_blocks_and_exits_three` |
| `112031` | N | `an_incomplete_skip_blocks_however_few_there_are` |
| ~~`112032`~~ | | ~~`an_environmental_skip_is_tolerated_to_its_ceiling`~~. **Retired 2026-10-08**, `harness_test_taxonomy.md` section 7.4.1. It asserted a run over a ceiling was red, and an outage is not the model's failure at any rate; `112045` states the replacement |
| `112510` | P | `an_integration_branch_may_omit_its_referent` |
| `112421` | N | `workflow_and_pairing_branches_are_ones_the_policy_accepts` |
| `112400` | N | `a_dependent_of_a_failed_base_case_is_skipped_not_failed` |
| `112401` | P | `a_dependent_of_a_passing_base_case_runs_normally` |
| `112402` | N | `a_dependency_naming_no_collected_case_is_reported` |
| `112403` | B | `a_mixed_script_word_is_a_homoglyph_and_one_script_is_not` |
| `112432` | N | `separates_failures_from_errors_and_refuses_an_absent_report` |
| `112435` | N | `a_step_program_refuses_what_would_measure_or_verify_nothing` |
| `112436` | N | `a_judgement_scoring_a_replaced_response_is_reported` (12.4.2) |
| `112437` | N | `a_judgement_with_no_recording_is_reported_an_old_one_is_not` (12.4.2) |
| `112511` | N | `a_file_open_declaring_no_encoding_is_reported` |
| `112316` | N | `a_requirement_identifier_declared_twice_is_reported` |
| `112317` | B | `a_register_at_eighty_percent_of_its_ceiling_is_reported` |
| `112318` | N | `a_register_token_that_is_also_a_module_code_is_reported` |
| `112319` | N | `a_registry_membership_change_without_a_case_is_reported` |
| `112512` | N | `a_local_env_file_is_loaded_without_overwriting_anything` |
| `112513` | N | `a_line_that_is_not_an_assignment_is_skipped_by_number` |
| `112514` | N | `a_credential_file_reaching_ci_is_reported` |
| `112515` | N | `no_workflow_reads_a_credential_file` |
| `112404` | N | `a_base_case_skipped_in_setup_is_recorded_for_its_dependents` |
| `112405` | N | `a_dependent_collected_before_its_base_is_reordered` |
| `112443` | N | `a_dependency_on_a_set_aside_foundation_is_not_refused` (10.28.7) |
| `112444` | P | `a_dependent_of_a_set_aside_foundation_runs_and_is_named` (10.28.7) |
| `112445` | B | `a_measured_set_aside_foundation_is_judged_by_its_outcome` (10.28.7) |
| `112451` | N | `an_uncarried_foundation_skips_only_its_dependents` (10.28.8) |
| `112452` | N | `an_absent_carry_file_skips_the_cases_resting_on_it` (10.28.8) |
| `112453` | N | `a_malformed_carry_file_skips_the_cases_resting_on_it` (10.28.8) |
| `112454` | N | `a_carry_file_from_another_run_skips_the_cases_resting_on_it` (10.28.8) |
| `112455` | P | `a_valid_carry_file_still_decides_its_dependents` (10.28.8) |
| `112456` | N | `the_carry_reader_refuses_each_malformed_record` (10.28.8) |
| `112457` | N | `an_absent_record_skips_judged_cases_as_a_missing_artifact` (`tier3_evaluation.md` 9.4.3) |
| `112458` | N | `a_malformed_record_skips_judged_cases_as_a_missing_artifact` (`tier3_evaluation.md` 9.4.3) |
| `112459` | N | `a_family_the_record_leaves_out_skips_only_its_judged_cases` (`tier3_evaluation.md` 9.4.3) |
| `112460` | N | `the_record_reader_refuses_each_malformed_record` (`tier3_evaluation.md` 9.4.3) |
| `112461` | B | `a_calibration_collected_in_the_run_is_not_missing` (`tier3_evaluation.md` 9.4.3) |
| `112516` | N | `a_credential_file_beside_the_roster_is_found` |
| `112517` | N | `the_consumer_conftest_searches_both_roots` |
| `112033` | N | `a_case_whose_observations_disagree_is_a_finding` |
| `112034` | B | `inconsistency_at_the_ceiling_unsounds_the_run` |
| `112035` | P | `a_score_moving_inside_the_band_is_recorded_not_gated` |
| `112320` | N | `two_models_on_one_engine_unsounds_the_run` |
| `112321` | P | `one_model_per_engine_is_sound_across_engines` |
| `112322` | B | `an_observation_with_no_model_is_not_a_second_version` |
| `112520` | N | `every_declared_credential_appears_in_the_example` |
| `112323` | N | `a_readme_count_disagreeing_with_the_designs_is_reported` |
| `112231` | N | `an_installed_gating_tool_outside_its_pin_is_reported` |
| `112521` | N | `a_generated_file_in_a_skipped_tree_is_not_read` |
| `112518` | N | `a_credential_no_engine_reads_is_reported` |
| `112519` | P | `the_engines_declare_the_names_the_check_reads` |
| `112327` | N | `a_graded_case_defined_here_is_reported` |
| `112328` | N | `a_case_module_holding_support_code_is_reported` |
| `112329` | N | `a_subprocess_without_a_timeout_is_reported` |
| `112330` | N | `a_registered_code_without_a_rank_is_reported` |
| `112331` | N | `a_module_at_the_runway_ceiling_is_reported` |
| `112332` | P | `a_band_summary_states_its_own_denominator` |
| `112333` | N | `a_band_table_total_overriding_a_blocking_band_is_reported` |
| `112334` | B | `a_dated_model_snapshot_prices_as_its_base` |
| `112335` | N | `a_case_whose_recordings_disagree_on_the_request_is_reported` |
| `112336` | P | `a_ledger_names_every_step_and_the_phase_it_stopped_at` |
| `112337` | B | `a_rule_without_a_rubric_reports_its_judge_steps_inapplicable` |
| `112398` | B | `a_rubric_only_rule_reports_its_check_step_inapplicable` (taxonomy 8.2.1) |
| `112339` | B | `a_screen_that_matched_without_aborting_is_not_a_failed_step` (taxonomy 8.2.5) |
| `112338` | N | `a_quarantined_case_reaching_dispatch_is_reported` |
| ~~`112339`~~ | | ~~`a_dependent_of_a_failure_is_probed_in_replay`~~. **Retired 2026-10-11**, section 10.28.2.3. Replay no longer probes: CI reports pass, fail and skip only, and the mechanism moved out of CI rather than being excluded from its denominators |
| ~~`112340`~~ | | ~~`a_probe_is_counted_in_no_denominator`~~. **Retired 2026-10-11**, section 10.28.2.2. It asserted the registry entry and not that anything produced it, and nothing did |
| `112350` | N | `a_dependent_of_a_failure_skips_outside_an_inquest` |
| `112351` | P | `an_inquest_records_a_dependent_as_unattributed` |
| `112341` | N | `a_skipped_case_absent_from_the_pass_rate_is_reported` |
| `112342` | N | `a_blocker_released_without_a_dispensation_is_reported` |
| `112349` | N | `a_retired_test_that_runs_or_is_unstruck_is_reported` (6.1.2) |
| `112386` | P | `the_matrix_retirements_hold_against_the_suite` (6.1.2) |
| `112387` | N | `a_registry_member_without_a_case_of_its_own_is_reported` |
| `112388` | P | `an_observation_step_verifies_one_request` (taxonomy 8.2.2) |
| `112389` | B | `escalation_steps_not_taken_are_recorded_as_not_run` (taxonomy 8.2.2) |
| `112390` | N | `the_last_step_verifies_only_the_agreement` (taxonomy 8.2.2) |
| `112800` | B | `a_category_at_ninety_assigned_is_warned_of` (taxonomy 11.9.6) |
| `112801` | B | `a_block_past_eight_hundred_assigned_is_warned_of` (taxonomy 11.9.6) |
| `112802` | N | `a_struck_inventory_row_still_counts_as_assigned` (taxonomy 11.9.6) |
| `112803` | P | `this_repository_warns_of_its_own_crowded_blocks` (taxonomy 11.9.6) |
| `112804` | N | `a_declared_partition_absent_from_the_design_is_reported` (taxonomy 3.2.1.5) |
| `112805` | N | `an_identifier_in_a_partition_is_read_from_the_record` (taxonomy 3.2.1.5) |
| `112806` | B | `a_declared_partition_at_nine_tenths_is_warned_of` (taxonomy 3.2.1.5) |
| `112807` | N | `a_layer_registered_later_is_read_from_its_block` (taxonomy 3.2.1) |
| `112900` | P | `a_passing_assertion_is_recorded_as_a_verification_step` (taxonomy 8.2.4) |
| `112901` | N | `a_failing_assertion_is_recorded_and_the_case_fails` (taxonomy 8.2.4) |
| `112902` | P | `an_action_is_the_code_since_the_previous_verification` (taxonomy 8.2.4) |
| `112903` | P | `a_named_step_carries_its_name_as_the_action` (taxonomy 8.2.4) |
| `112904` | N | `an_expected_exception_is_recorded_as_a_verification` (taxonomy 8.2.4) |
| `112905` | P | `an_assertion_in_a_support_module_is_recorded` (taxonomy 8.2.4) |
| `112906` | N | `a_case_recording_no_verification_fails` (taxonomy 8.2.4) |
| `112907` | B | `a_graded_case_is_not_recorded_as_a_precondition` (taxonomy 8.2.4) |
| `112908` | N | `a_named_step_without_a_verification_fails` (taxonomy 8.2.4) |
| `112909` | N | `a_step_declaring_the_wrong_number_fails` (taxonomy 8.2.4) |
| `112910` | N | `a_subprocess_inheriting_standard_input_is_reported` (taxonomy 14.5) |
| `112911` | N | `an_escalation_target_yields_no_verdict` (4.9.2.3) |
| `112912` | B | `an_escalation_target_sets_the_total_a_failure_earns` (4.9.2.3) |
| `112913` | P | `escalation_steps_follow_the_escalation_target` (4.9.2.3, taxonomy 8.2.2) |
| `112914` | P | `a_named_case_runs_without_its_foundations` (7.8.2.1) |
| `112915` | B | `a_named_case_with_prerequisites_keeps_its_foundations` (7.8.2.1) |
| `112916` | N | `a_foundation_left_out_of_a_named_run_is_not_quarantined` (7.8.2.1) |
| `112917` | N | `a_selection_missing_a_foundation_refuses_with_its_own_code` (7.5.1.1) |
| `112918` | N | `with_prerequisites_under_a_named_list_does_not_warn` (7.5.2) |
| `400000` | N | `a_flag_a_document_names_and_nothing_declares_is_reported` (7.1.0.4) |
| `400001` | P | `a_flag_declared_outside_this_repository_is_not_reported` (7.1.0.4) |
| `400002` | P | `this_repository_names_no_undeclared_flag` (7.1.0.4) |
| `400003` | N | `a_test_named_in_a_string_literal_is_not_a_collected_test` (6.0.2) |
| `400004` | N | `a_judged_failure_reports_its_judge_phases` (taxonomy 8.2.6) |
| `410000` | P | `every_audited_module_hashes_to_its_declared_digest` (taxonomy 15.10.1) |
| `410001` | N | `a_refusal_from_the_command_line_exits_four` (taxonomy 15.4.3) |
| `410002` | P | `a_remeasure_takes_the_module_on_disk_and_refuses_damage` (taxonomy 15.10.2) |
| `410003` | N | `a_stale_declaration_from_the_command_line_exits_four` (taxonomy 15.7.2) |
| `410004` | P | `the_job_compares_the_declarations_before_it_measures` (taxonomy 15.7.2) |
| `410005` | P | `an_audit_names_the_cases_it_set_aside` (taxonomy 15.7.1.2) |
| `410006` | P | `the_audit_runs_only_when_somebody_asks_for_it` (taxonomy 15.6A) |
| `410007` | P | `no_audit_carries_a_priority_band` (taxonomy 15.6A.5) |
| `410008` | N | `the_readme_counts_audits_apart_from_the_suite` (taxonomy 15.6A.5) |
| `410009` | N | `a_deselect_naming_no_case_is_reported` (taxonomy 15.7.1.2) |
| `420000` | N | `a_collected_module_declaring_no_capability_is_reported` (taxonomy 16.3) |
| `420001` | N | `a_capability_outside_the_vocabulary_is_reported` (taxonomy 16.3) |
| `420002` | P | `the_declared_epic_is_the_distribution_name` (taxonomy 16.3) |
| `420003` | P | `a_real_reporter_writes_all_three_grouping_labels` (taxonomy 16.2) |
| `420004` | P | `a_declared_story_is_kept_and_not_duplicated` (taxonomy 16.2.1) |
| `420005` | P | `the_gate_publishes_the_report_from_a_job_of_its_own` (ci_pipeline 7.4) |
| `420006` | P | `the_suite_runs_where_no_reporter_is_installed` (taxonomy 16.7) |
| `420007` | N | `no_module_outside_the_boundary_imports_the_reporter` (taxonomy 16.7) |
| `420008` | P | `the_suite_root_is_the_band_or_the_precondition_root` (taxonomy 16.8) |
| `420009` | P | `every_registered_code_reaches_exactly_one_category` (taxonomy 16.9) |
| `420010` | N | `a_pages_deploy_on_main_is_never_cancelled_midway` (ci_pipeline 3.4) |
| `420011` | N | `a_deploy_in_the_job_that_uploaded_is_reported` (ci_pipeline 7.4.6) |
| `112192` | N | `a_dispatching_job_reading_no_green_pairing_is_reported` (ci_pipeline 8.9) |
| `450000` | P | `every_field_is_carried_whatever_the_run_knew` (5.6.1) |
| `450001` | B | `an_absent_value_reads_unrecorded_not_empty` (5.6.1) |
| `450002` | P | `a_replay_run_records_what_it_replayed` (5.6.2) |
| `450003` | P | `the_properties_file_is_written_where_a_report_reads_it` (5.6.3) |
| `450004` | P | `the_junit_properties_carry_the_same_mapping` (5.6.2) |
| `450005` | N | `a_run_that_is_not_live_asks_no_provider` (5.6.2) |
| `450006` | N | `a_run_writing_no_allure_results_writes_no_file` (5.6.3) |
| `450007` | B | `the_spend_fields_carry_each_role_whatever_the_run_priced` (5.6.4) |
| `450008` | P | `the_spend_reaches_both_artifacts_beside_the_provenance` (5.6.4) |
| `450009` | P | `the_runner_fingerprint_names_the_os_python_and_sdk_versions` (5.6.5) |
| `450010` | B | `a_package_not_installed_reads_absent_not_empty` (5.6.5) |
| `450011` | P | `the_fingerprint_reaches_both_artifacts_beside_the_provenance` (5.6.5) |
| `450012` | P | `failed_attempts_reach_both_artifacts_per_role_with_retries` (5.6.4) |
| `450013` | N | `a_run_with_no_failed_attempt_publishes_zero_not_none` (5.6.4) |
| `400008` | P | `the_exchange_report_carries_every_attempt` (5.5, tier2 7.15) |
| `400009` | N | `a_case_whose_every_request_failed_attaches_its_exchanges` (5.5.1) |
| `400010` | N | `a_credential_anywhere_in_an_exchange_is_redacted` (5.5.1) |
| `400011` | N | `a_live_debug_upload_kept_under_90_days_is_reported` (ci_pipeline 7.3.1) |
| `400012` | P | `a_calibration_report_carries_each_samples_judge_attempts` (5.5.2) |

**Inventory: 579 cases, 345 negative, 174 positive, 60 boundary.** A retired identifier is listed struck through rather than removed, with its date and the reason in its own row, so a reader of stored history can resolve it; the rows are not counted here, because a count restated apart from the rows went stale (it said eight on 2026-11-09, against 27 struck-through rows). The total covers both tables: the `UNI` cases in section 10 and the three `SYS` cases in section 11, as tier 2 carries its two tables under one figure.

**The code excerpt guards moved to `AP-Model-QC` on 2026-09-23.** They read files the case repository owns, so a harness check asserting against them was a cross-boundary dependency that only became visible when the boundary became real. `DESIGN.md` section 5.1 records what that cost to find.

### 10.1 Taxonomy registry consistency

Five checks, the same shape as the RTM integrity checks in section 6 and for the same reason: every declared thing must be verified, in both directions.

| Case | Guards against |
|---|---|
| `112200` | An unregistered code reaching the durable record, where nothing downstream can interpret it |
| `112201` | Registry rot, where a code remains listed long after the condition that raised it was removed |
| `112202` | A specification naming a code that was never registered |
| `112262` | Production code raising or logging a code that was never registered (`harness_test_taxonomy.md` section 6.2.1) |
| `112462` | Production code emitting a code that was retired (`harness_test_taxonomy.md` section 6.2.2) |
| `112203` | An inventory whose stated totals no longer match its rows |

### 10.2 The suite enforces its own authoring order

**`112303` fails the run when a collected test identifier appears in no design inventory.**

A12 requires a design change to be discussed, documented and only then implemented. **The reason that order exists is priority.**

A new case may move the P0 and P1 shares, and those carry enforced ceilings. Writing the test first means the priority is assigned after the case exists, when the question has become how to fit it rather than what it deserves. Designing first puts the assignment and the ceiling check before the work, which is the only point at which either can be decided consciously.

**Demotion is the part that matters most.** When a ceiling binds, the mechanism demotes cases, and a demotion made to satisfy a percentage is exactly the inflation the condition registry exists to prevent, running in reverse. A level assigned because a budget had room means no more than one assigned because a budget was short.

So a demotion is a decision like any other: documented, designed for, and only then implemented. `harness_test_taxonomy.md` section 4.1.4 states how it is reported.

An earlier version of this paragraph argued that documenting afterwards produces weaker prose. Measured against the sections written each way, it does not, and the argument was abandoned rather than kept because it sounded right.

**The order itself cannot be checked mechanically**, since nothing in a repository records when a line was written. What can be checked is the state that results from skipping it, and a test with no inventory row is exactly that state.

This makes the omission impossible to ship rather than impossible to commit. Someone can still write the test first, but they cannot finish without returning to the design, and the return is where the question they skipped gets asked.

**It is a negative case deliberately.** A positive asserting that every inventory row has a test would catch a different and lesser problem: a case designed and not built is visible in a coverage report, while a case built and never designed is visible nowhere until someone asks why the inventory is short.

**`112203` reads one canonical sentence.** Every module design states its inventory as `**Inventory: <n> cases, <n> negative, <n> positive, <n> boundary.**` and nothing else. The four documents previously used three different phrasings for that statement, which would have forced the check to parse prose variants, and a check that parses prose fails the first time someone rewords a sentence rather than changes a number.

**`112202` scans live specifications only.** Two kinds of document are excluded, both dated records rather than specifications: the Phase 0 register, which deliberately names alternatives that were considered and rejected, and `CLAUDE_LOG.md`, which records codes as they were before a later decision split or renamed them. A code appearing in either is evidence of a decision rather than an unregistered entry, and scanning them would report every rejected option and every superseded name as a defect.

Both exclusions were established by a manual cross-check that reported `QC_LLM_INJECTION_ATTEMPT`, rejected under A5a, and `QC_HARNESS_API_TIMEOUT`, later split into `QC_HARNESS_CANDIDATE_TIMEOUT` and `QC_HARNESS_JUDGE_TIMEOUT`. Neither is a defect, and a check reporting them would be trained away on its second run.

This check was added after a manual cross-check found two codes, `QC_HARNESS_FIXTURE_MISSING` and `QC_HARNESS_FIXTURE_STALE`, used in a design document and never registered. Finding it by hand is the argument for automating it.

**Boundary cases are named explicitly at each threshold**: exactly 90%, exactly 20%, exactly 10%, exactly 30 cases. Every threshold in this document is an inequality, and off-by-one at a boundary is the most likely defect in the module. A rule stated as "below 90%" must be tested at 90%, not near it.


### 10.3 An inventory row can specify a name nothing may carry

Added 2026-09-22, after five rows were found specifying behaviour names longer than the 60 characters `.pylintrc` permits on a callable. Two were discovered by implementing them and failing Gate 1; three were latent and would have failed whenever someone reached them.

**`112305` checks the inventory against the pattern the callable must match.** A design that specifies an unimplementable name is a defect in the design, and the person who meets it is implementing something unrelated and has to stop to fix a document.

**`112306` checks that an implemented name matches its row.** `112303` established that a test must appear in an inventory; it compares identifiers and says nothing about behaviour names. One case had already diverged: the test name was shortened to pass Gate 1 and the inventory row was left as it was, so the design and the code described the same case differently.

That divergence is the exact shape the authoring order exists to prevent, arriving from the other direction: not a test written without a design, but a design left behind by a test. Both are the code and the document disagreeing, and one check cannot cover both.

### 10.4 Nineteen cases added during implementation

Added 2026-09-23. Each guards something the original inventory could not, and they fall into four groups.

**Registry completeness, in both directions.** `112128` refuses a layer whose identifier block overlaps one already registered: two layers claiming one identifier would let downstream history silently rebind it, which is the reason identifiers are never reused. `112129` is the positive `112108` is measured against, because a rejection case alone is satisfied by an implementation that rejects everything.

**Counterweights without which a check passes for the wrong reason.** `112308` asserts that T5 does **not** fire on a correct row, `112312` runs the integrity checks against the live matrix rather than only synthetic rows, and `112132` asserts that `argparse` rejects the values the registry rejects. The last is the one that matters: a registry validating correctly while the command line accepted anything would satisfy `112111` completely and leave the actual surface unguarded.

**Boundaries stated as absence rather than zero.** `112136` and `112219` are the same rule twice: an artifact predating a threshold recomputes against the default, and latency over no measured samples is absent rather than zero. A mean of zero would read as an impossibly fast run, which is a quality finding drawn from a gap in the data.

**The fixture guards needed a third and a fourth**, and both **relocated to `AP-Model-QC` on 2026-09-23** with the excerpts they guard. Formerly `11105`, now `MQC_CAS_UNI_115103`, asserts the two `top_scorers` excerpts are the same function, which is what makes the pair worth having: without it, defect class is confounded with subject matter, length and difficulty, and a difference in results would have three explanations. Formerly `11106`, now part of `MQC_CAS_UNI_115104`, asserts the excerpts carry a text suffix, so no formatter, linter or collector silently corrects them.

#### 10.4.1 The excerpts are executed in process, and that is approved

Executing a defective excerpt to establish what it returns requires `exec`, which is approved rather than suppressed silently at the call site, per `code-style.md` section 9. The two cases doing so were formerly `10172` and `10173`, now `MQC_CAS_UNI_115101` and `115102`.

**The approval moved with the cases on 2026-09-23.** The excerpt guards now live in `AP-Model-QC` as `MQC_CAS_UNI_115100` through `115104`, and the `exec` approval belongs with them. Nothing in this repository executes a fixture.

In process rather than through a subprocess, because capturing a subprocess under pytest fails on Windows with an invalid handle, and the harness is verified on both platforms (A18).

#### 10.4.2 Two checks were over-reporting, which is how a check gets ignored

Both were found by running them.

`112303` matched any occurrence of a test identifier, including one inside a string literal. A traceability case must name a non-existent test in order to exercise a stale reference, and that literal was reported as an undesigned test. **The pattern now requires a `def` prefix**, because a collected test is one the suite defines.

`112202` scanned every backticked code in a live specification, including prose. Section 10.2 already excludes the Phase 0 register for naming rejected alternatives, but a live specification's own prose names superseded codes for the same legitimate reason: this document explains the exclusion by naming the two codes that prompted it. **The check now scans table rows only.** A code specified for use appears in a table; a code discussed appears in prose.

Neither was a defect in the thing checked. Both were the check reporting what is not a defect, which is precisely how a check comes to be ignored.


### 10.5 The dependency declaration check

`112222` compares the generated requirements files against `pyproject.toml` and fails when they disagree.

**It exists because the files are a convenience, not a source of truth.** `DESIGN.md` section 5.0.1 keeps the declaration in one place; this check is what makes the generated copies safe to keep. Without it they are a second declaration, and a second declaration drifts.

`112223` is the one that would have caught the gap. It parses every import in the repository and compares against the declaration, so a package the code imports and nothing declares fails here rather than on the first clean install. **Parsed, not pattern-matched**: a regex over source lines also matches prose, and a docstring beginning "from the artifact alone" reads as an import of a package named `the`.

`112224` names `pytest-randomly` specifically, because a general declaration check cannot know that this particular dependency carries a guarantee rather than a convenience.

It also covers the gap that prompted the section. An audit found `pytest-randomly` installed locally and declared nowhere, so **local runs held a guarantee CI did not**: the suite shuffles test order to catch inter-test dependencies, and the extension cases mutate registries, which is exactly where such a dependency would live. A check comparing the declaration to the environment would have caught it; a check comparing two files to each other does not, which is why the case reads the declaration rather than the installed set.

#### 10.5.1 The implementation moved to `cmn/`, because the case repository needs the same three checks

Changed 2026-10-28. The reading, rendering and comparison sat in `tools/generate_requirements.py`, and these cases imported it from there. **That made them unshareable**, and the case repository had none of them: it declared its dependencies in `pyproject.toml` alone, with no derived files and nothing comparing its imports to its declaration.

**A `tools` module cannot be shared, and this was measured rather than assumed.** Both repositories ship a top-level `tools` package and both are regular packages, so the name resolves to whichever directory wins `sys.path` and the two never merge: from the case repository root, `tools.generate_requirements` resolved to this repository's copy while `tools.harness_pin` was missing entirely, and under pytest the local root wins and the reverse holds.

So the shareable part is now `cmn.dependency_declaration`, beside `cmn.file_dates` and `cmn.module_size`, which sit there for exactly this reason. Each repository keeps a thin generator, and `tools/generate_requirements.py` takes `--root` so one invocation can write either pair.

| Function | Called by |
|---|---|
| `generated_files` | `112222` here, `MQC_CAS_UNI_115785` there, and both generators |
| `undeclared_imports` | `112223` here, `MQC_CAS_UNI_115786` there |
| `read_declaration` | `112224` and `112231` here |

**`first_party` and `aliases` are arguments rather than constants**, because the two repositories genuinely differ: this one owns four packages plus `tests`, `tools` and `conftest`, and the case repository imports this repository's packages as a declared dependency. The logic that parses, normalizes and compares is the part that must not exist twice.

**What the shared check found immediately.** `pytest` was imported by 43 files in the case repository and declared by nothing: its `pyproject.toml` named `ap-harness-qc` without the `dev` extra that carries pytest, while its four gate workflows hand-wrote `ap-harness-qc[dev]` in their install lines. **CI held a guarantee the declaration did not**, which is the `pytest-randomly` finding above with the two environments swapped. `AP-Model-QC` `consumer_ci.md` section 5.5 carries it.


### 10.6 The annotation checks

`112500` parses every Python file and fails on a missing parameter or return annotation. `112501` fails on a `from __future__ import annotations`.

**They exist because the rule already existed and nothing checked it.** `code-style.md` section 2 has required full annotation since the project began, and an audit found production code at zero gaps and test code at 597. Pylint does not check annotation presence, so the rule was a convention wherever nobody happened to be careful.

**`112501` is the less obvious of the two.** Python 3.14 implements PEP 649, so annotations are already lazy and the import is not needed for that. What it does instead is select PEP 563, which stringizes every annotation and removes `annotationlib.Format.VALUE`. On a project built from frozen dataclasses that read their fields at class creation, that trades a working mechanism for a weaker one to obtain something already present.

The check is a negative for the reason section 10.2 gives: a positive asserting that annotations are lazy would pass on any 3.14 interpreter regardless of what the code does, while this fails exactly when someone reaches for the import.


### 10.7 The authorship header check

`112502` asserts that every Python file opens with the two SPDX lines, above the module docstring, naming this repository's licence.

**The split made the licence a per-file question.** Code from this repository now installs into another one under a different licence, so a file separated from its repository has to say what it is. `code-style.md` section 1.1 carries the form and why SPDX rather than the thirteen-line Apache appendix notice.

**Position is checked, not only presence.** The header must sit above the module docstring: a docstring has to remain the first statement or ``__doc__`` is empty, and this project reads module docstrings as specification prose. A header pasted inside one would satisfy a presence check and silently empty the documentation.


### 10.8 The packaging check

`112225` compares the packages the build is configured to ship against the package directories on disk, and fails when a directory would be left out.

**It exists because a hand-written package list shipped a broken distribution.** `pyproject.toml` named four packages and omitted `execution.adapters`, so the built wheel contained `execution/` with no adapters in it. The adapter registry imports all three adapters at import time, so **every consumer would have failed on its first import**.

Nothing here detected it. The repository is normally used from its own source tree, where the directories are simply present and the build configuration is never exercised. It surfaced the first time this repository was installed into another one, which is a thing only the 2026-09-23 split made possible.

**The configuration is now discovery rather than a list**, so a package added later is included by being on disk instead of by being remembered. The check guards the remaining gap: a new top-level package whose name matches no `include` pattern would still be dropped silently.


### 10.9 The fan-out and named-test cases

Added 2026-09-23 with the three regression and debug workflows in `harness_ci_pipeline.md` sections 3A, 3B and 6A.

`112137` through `112139` cover the consumer registry the fan-out reads. **A consumer entry naming no repository is rejected** rather than tolerated, because it would report unreachable on every run, which reads as a consumer problem when it is a registry typo. **An absent registry is a starting condition**: a harness with no registered consumers has nothing to fan out to, which is not an error.

`112141` and `112142` cover the per-branch pairing added with `harness_ci_pipeline.md`
section 3C. A run is defined by a **pair** of refs, so the registry maps a
branch of this repository to the consumer ref it is verified against.

**`112141` is the case that carries the design.** A harness branch the mapping
does not name falls back to `default_ref` rather than failing, because feature
branches are created constantly and requiring a registry entry for each would
make the registry the thing that stops a branch being tested. It is marked
boundary because the fallback is the edge the mapping is defined at, and an
implementation raising there instead would be silent on every branch except the
two that are named.

**`112140` closes a gap the debug workflow opened.** It selects by test identifier, and the option registry knew nothing about that: `tests` was neither a declared option nor a manual selector, so a run naming four failing tests would have derived `selection_mode: full` and produced a verdict from four cases.

That is the exact failure the gating rules exist to prevent, arriving through a flag nobody had registered. The selector registry is what makes it impossible rather than merely unlikely, which is why `112122` is parametrized over that registry rather than over a written list.

---

### 10.10 The identifier a design binds twice

Added 2026-09-23, after an identifier was bound twice and nothing noticed.

`112140` was already inventoried as `selecting_named_tests_yields_no_verdict`
when a second row claimed it for an unrelated case. **Every existing check
passed.** `112303` asks whether a collected test appears in some inventory row
and both did; `112305` checks each row's name against the callable pattern and
both were valid; `112306` compares an implemented name to its row and matched the
first; `112203` compares stated totals to the row count, which stayed consistent
because a row was genuinely added.

**The checks were all keyed on a row, and the defect was a relationship between
two rows.** That is the shape a per-row check cannot see, whatever its strictness.

The consequence is the one `testing-standards.md` names under identifier rules:
an ID is assigned once and never reused, so downstream history never silently
rebinds an identifier to different behaviour. Two live rows for one identifier
is that rebinding, present from the start rather than after a deletion.

`112226` scans every module design and fails on an identifier appearing in more
than one inventory row. **It is a negative case**, because the positive it
replaces, every row having a valid identifier, is already covered and was
already passing while this held.


#### 10.10.1 The same defect on the suite's side of the line, and why nothing saw it

Added 2026-10-02, after `112119` was found bound by two different cases.

`112226` closed section 10.10 for **inventories**: it scans module designs and
fails an identifier appearing in more than one row. It reads documents, and this
duplicate was in the suite, where nothing was looking.

**Every suite-side check builds a set, so a duplicate collapses before anything
compares it.** That is the same lesson as 10.10 in a new place: those checks
were keyed on a row and could not see a relationship between two rows, and these
are keyed on an identifier and cannot see two bindings of one identifier.

| Check | Asks | Sees two callables sharing an identifier? |
|---|---|---|
| `112226` | Does an inventory bind one twice? | No, it reads documents |
| `112313`, `115602` | Is a collected test in some matrix row? | **No**, both entered the set as one |
| `112325`, `112303` | Does an inventory row have an implementation? | **No**, the first found satisfies it |
| `112203` | Do the stated totals match the row count? | No, the rows stayed consistent |
| `112326` | How many callables bind this identifier? | Yes |

`112326` counts bindings across both trees rather than collecting them into a
set. **A negative case**, for the reason 10.10 gives: the positive it would
replace, every collected test carrying a valid identifier, was already covered
and already passing while this held.

**What the duplicate was: two unrelated cases, and the name fitted neither.**
One asserted that `--out-dir` reaches result metadata and carries an empty
default. The other asserted that a diagnostic artifact's **name** does not match
the collector's pattern, which is the artifact-naming mechanism of section 5 and
has nothing to do with the flag. The shared name,
`out_dir_isolates_diagnostic_artifacts`, described neither, and **no case
anywhere established the isolation it claimed** until 7.1.0.2.

**Only one of the two was a case.** Reading the second binding's three
assertions decided what to do with it, and renumbering it would have been wrong:

| Assertion | Carries |
|---|---|
| `not matches_collector_pattern(name)` | Nothing. `112210` asserts the same fact four lines above it, in **both** directions |
| `(tmp_path / name).parent == tmp_path` | **Nothing at all.** True of every single-segment string, and `tmp_path` was requested only for it |
| `name.startswith("diagnostic-local")` | A real fact `112210` misses: it pins the literal prefix, where a pattern check still passes if both prefixes are renamed together |

Its `RunContext("ci_debug", "manual", True)` also suggested a second selection
mode mattered here. It does not: `artifact_name` reads `run_context` alone, so
`manual` and `full` produce the same name and the distinction was decorative.

**So it is absorbed rather than renumbered.** `112210` already owns this
mechanism and already tests both directions; it gains the literal prefix and the
suffixed form, and the duplicate and the tautology go. Minting `11210` for what
is left would have given an accidental duplicate an identifier of its own and
recorded a 208th case that re-asserts a 207th.

**Superseded 2026-10-21** (section 7.1.3). The prefix `112210` pinned,
`diagnostic-local`, was one no workflow published, and the functions it tested
had no caller. `112210` now reads the workflows' own upload steps.

| Was | Now |
|---|---|
| `112119`, `mqc_uni_cli.py` | `112119`, `out_dir_names_where_both_artifacts_are_written` |
| `112119`, `mqc_uni_metadata.py` | Gone; its one real assertion is in `112210` |

**Keeping the `--out-dir` meaning on `112119` is not a free choice.**
`testing-standards.md` forbids rebinding an identifier to different behaviour so
that downstream history stays readable, and `112119` has one inventory row and
one matrix trace, both claiming the flag. The metadata binding was never
inventoried at all, which is the sense in which it was never a case: it had an
implementation and no row, while the row it borrowed described something else.

**A name describing neither binding is how this stayed unread.** Had either
binding been called what it asserted, the collision would have been visible to a
reader on sight, without a check.

### 10.11 The check that fed itself its own data

Added 2026-09-23, after a test was added with no matrix row and the suite stayed
green.

`112312` exists to run the real matrix through T1 to T5, on the stated reasoning
that a check only ever seeing constructed input proves the check works and says
nothing about the file it guards. **It then derived both of its inputs from the
matrix it was checking.**

`declared` is by construction every requirement the matrix declares, so T1
cannot fail. `named` is by construction every test the matrix names, so T3
cannot fail. T4 receives that same set in place of the suite, so a test the
suite contains and the matrix omits is invisible to it. The assertion that
survives is T2, which is the one the test actually makes, and the remaining four
are tautologies dressed as coverage.

**A check whose inputs come from its subject can only confirm the subject is
self-consistent.** That is a real property and it is not the property this one
was written to establish. `112312` was narrowed to claim only T2, and the
narrowing was itself replaced on 2026-11-01: the inputs now come from the test
plan and from the suite's own syntax, so the case claims every check again and
means it. Section 6.0.2 carries the sources and section 10.11.1 what the
narrowing had covered up.

`112313` supplies the **collected suite** as the suite, which is the only source
that is not the matrix. It fails in both directions: a matrix row naming a test
that does not exist, and a collected test no row names.

**It belongs beside `112303` rather than inside `112312`.** `112303` asks whether a
test was designed; this asks whether it was traced. A test can satisfy either
without the other, which is exactly how the gap occurred: the new case was
inventoried correctly and traced not at all.

#### 10.11.1 The narrowing dropped T6, which reads nothing but the rows

Added 2026-11-01. **`MQC_REQ_HAR_EVL_0070` was declared on two rows of the
shipped harness matrix and the suite stayed green**: 393 rows carrying 392
distinct requirements, with the ratio-scale requirement and the quoted-report
requirement both claiming the number since 2026-10-26. `112312` computed the
T6 finding on every run and discarded it, because the assertion selects T2 and
reads no other check's findings.

**The narrowing diagnosed the wrong thing.** It read the problem as "four of
these checks cannot be asserted here" when the problem was "this case supplies
their inputs from the wrong place". T6 needs no second input at all and was cut
anyway, and T1 and T3 have second inputs that exist in the repository and were
never read.

| Check | Second input | Before | Now |
|---|---|---|---|
| T1 | The requirements the plan declares | Taken from the rows, so nothing could be absent | Read from `harness_test_plan.md` |
| T2 | None, the rows alone | Asserted | Asserted |
| T3 | The tests the suite defines | Taken from the rows, so no name could be missing | Parsed from the suite |
| T4 | What a test claims for itself | Empty | Empty, and nothing records it (section 6.0.2) |
| T5 | Each case's family | Absent | Absent, the column being absent by design |
| T6 | None, the rows alone | **Computed and discarded** | Asserted |
| T7 | The tests the suite defines | Not run here | Run, through `untraced_tests` |

**T6's subject is the matrix's self-consistency, which is the one property a
self-fed check does establish.** Section 10.11 rejects the others because a
check whose inputs come from its subject can only confirm the subject is
self-consistent; T6 is written to confirm exactly that, so the objection reads
as the argument for including it. Section 6.0.2 carries the arrangement that
replaced the narrowing, and `cmn/trace_sources.py` holds the two readers.

**The requirement is `MQC_REQ_HAR_CMN_0066`**, which held one case before this:
`112316`, against constructed rows. A check verified on constructed input alone
says the check works and says nothing about the file it guards, which is the
reasoning `112312` was created for and the reasoning that left this binding
unread for six days.

**And `112229` stopped being a second implementation of T1.** It had compared
the plan with the matrix in both directions, with a regex of its own, so the
rule T1 states was enforced twice from two parsers. It keeps the direction T1
does not cover, a requirement traced and stated nowhere, and reads the plan
through the shared reader.

### 10.12 The index that drifted from what it indexes

Added 2026-09-23, after the document map in `DESIGN.md` was found stating case
counts for five designs and a workflow count, every one of them stale.

`112203` already checks that a design's stated inventory total matches its own
rows, and it was passing throughout: **each design was internally consistent and
the index describing all of them was not.** The check was scoped to a document
and the drift was between documents.

This is the third instance of one shape in this module. `112202` reads codes a
design names and checks them against the registry; `112313` reads the matrix and
checks it against the suite; `112314` reads the index and checks it against the
designs. In each, a document restates a fact that lives elsewhere, and the
restatement is what rots.

**Removing the counts from the index was considered and rejected.** The map's
value is that a reader sees the shape of the project without opening six files,
and a map with the numbers taken out is a list of filenames. The number stays
and is checked instead.

`112314` parses every document-map row naming a design under `docs/design/` and
stating a case count, then compares it to that design's own inventory line. It
deliberately does not require every row to carry a count: a design with no
inventory is not a defect, and demanding one would make the check fail on the
registries rather than on the drift.

**The test plan's row states a requirement count, and `400007` checks it.**
The figure read 113 while the plan held 420, because `112314` reads case
counts only and nothing read this one. `400007` reads the number before
`harness requirements` in the row naming `docs/testing/harness_test_plan.md`
and compares it with the requirement identifiers the plan states, read by
`cmn.trace_sources.plan_requirements`, which `112312` already holds equal to
the matrix's. A row stating no count is reported, because the drift it guards
against is a figure nobody updates.


### 10.13 Resolving the judge engine

`112600` through `112603` cover the judge default that A3 decided on 2026-09-19
and no file named until now. The policy is in `tier3_evaluation.md` section 5A;
the cases sit here because the resolution lives in `cmn/config.py`.

**They are here rather than in the Tier 3 inventory for a structural reason.**
`evaluation/` imports nothing from `execution/`, and resolving a judge requires
an engine's declared capabilities, which are a Tier 2 record. Putting the
resolution in the cross-cutting module keeps that edge from existing; putting
the cases beside it keeps the inventory honest about where the code is.

**Two negatives, because there are two ways to name a judge that cannot judge.**
`112602` is an engine that is not on the roster, usually a typo. `112603` is an
engine that is on the roster and cannot return structured output, which is the
harder one: the name is real, the engine works as a candidate, and only the
capability distinguishes it. A single case asserting "bad engine is rejected"
would pass against an implementation that only checked roster membership.


### 10.14 No harness test may read a credential

Added 2026-09-23. The property is documented in four places and protected
structurally in CI, and was asserted by nothing.

**What is already true.** `testing-standards.md` section 2 states that gates 2
and 3 require no credentials; `framework-rules.md` section 1 makes a precondition
failure stop the pipeline; the README states that an unconfigured clone cannot
spend quota; and section 8 above keeps every secret in a GitHub Environment that
`gate-on-change.yml` does not name, so a credential is unreachable from the
workflow running the harness gates.

**What that leaves open.** A harness test that read a credential would pass on
any machine with a key exported and fail in CI, where the key is unreachable.
The failure would arrive as a missing-environment error inside an unrelated
assertion rather than as a statement that the test should not have needed a key
at all. The author sees green locally and a confusing red remotely, which is the
worst shape a rule can fail in.

`112315` parses every module under `tests/` and `conftest.py` and fails when one
reads an environment variable whose name is credential-shaped.

**It reuses `forbidden_keys()` rather than listing names.** That registry already
defines credential-shaped for configuration loading, and `GEMINI_API_KEY`
lowercased contains `api_key`, so the same set answers both questions. A second
list here would be the drift this document has corrected three times.

**Reads are flagged and writes are not.** A test setting a fake value through
`monkeypatch.setenv` is constructing a fixture, which is legitimate and common.
A test *reading* one is depending on the caller's environment, which is the
defect. The distinction is made by parsing rather than by matching text, for the
same reason `112226` and `112202` parse: a file describing the rule names these
strings, and a substring check reports itself.


### 10.15 The taxonomy carries both directions of a finding

Added 2026-09-23 with `QC_LLM_DEFECT_MISSED` and `QC_LLM_MATCH_MISCOMPUTED`
(`harness_test_taxonomy.md` section 6.1.1).

**A recall figure needs both directions to mean anything.** A model that reports
every defect and several that do not exist scores identically to one that
reports none, unless invention and omission are counted separately. The
`code_comprehension` family measures recall over a fixed set of known defects,
so the registry has to carry a code for each direction or the measurement
collapses.

The table already held one such pair and did not say so: `QC_LLM_UNSOURCED_CLAIM`
against `QC_LLM_SOURCE_ALTERATION`, invention against alteration. The second
pair is `QC_LLM_HALLUCINATION` against `QC_LLM_DEFECT_MISSED`, invention against
omission at the level of a finding.

`112227` asserts both pairs are complete. **It is a positive case and it is
deliberately weak on its own**: what it protects is a design property that a
single deletion would silently break, and a deleted code fails nothing else,
because `112201` reports an unemitted code without failing and no case is written
against a code that no longer exists.


### 10.16 The family registration mechanism, enforced

Added 2026-09-23. `harness_test_taxonomy.md` section 11.2 is a ten-step procedure for
adding an evaluation family, and step 10 lists what must hold when it is done.
Three of those assertions had no enforcement behind them, and one named a case
that checked something else.

| Case | Closes |
|---|---|
| `112228` | The §11.1 table and `_EVALUATION_FAMILIES` could disagree |
| `112229` | A family named in the case matrix need not be registered |
| `112230` | The admission criterion in step 2 was unenforceable |

**`112228` is the fourth instance of one shape in this module**, after `112202`,
`112313` and `112314`: a document restates a fact that lives elsewhere, and the
restatement rots. Here the table is what an author edits and the dict is what
every check reads.

**`112229` closes a hole T5 cannot see.** T5 compares a matrix row's `families`
value against the cases named in the same row, which is a consistency check
between two fields of one row. Neither field is the registry, so a value
registered nowhere passes.

**`112230` makes the admission criterion mechanical.** Step 2 refuses a family
gradable only by rubric, and that refusal is why the registered families exist.
A registered family carrying no ground-truth mechanism means the step was
skipped, and until now nothing said so.


### 10.17 The plan and the matrix, and a check that could not work here

Added 2026-09-23. Two corrections in one pass, both found by running the checks
rather than by reading them.

**`112229` was written to verify that every family a matrix names is
registered, and it could not do that in this repository.** It reads
`rtm_*.csv` under `docs/testing/`, and the only matrix here is
`rtm_harness.csv`, which carries **no families column at all** by `112311`:
families apply to graded cases and a precondition performs no task. The check
found zero families and passed, which is the shape of a vacuous check rather
than a passing one.

The values it was written for live in `rtm_model.csv`, in the case repository.
**A check here that read that file would be the boundary violation the split
exists to prevent**, and the directive is explicit: if a new check needs case
data, the check belongs on the other side. It is therefore reassigned, and the
family check is `MQC_CAS_UNI_115004` in `AP-Model-QC`.

**What `112229` now does is the gap that surfaced while fixing it.** The harness
test plan states the requirements and `rtm_harness.csv` traces them, and twelve
requirements were in the matrix and absent from the plan: everything added over
one working session. A requirement traced and unstated means the plan
understates what the harness guarantees, and a reader consulting it is told
less than is true.

**This is the fifth instance of one shape in this module**, after `112202`,
`112313`, `112314` and `112228`. In each, two artefacts state one fact and nothing
compares them. The pattern is now frequent enough to be worth naming directly:
**whenever this project writes a fact in two places, the pair needs a check, and
the check is always cheap.**

#### 10.17.1 A requirement says the same thing in the plan and the matrix

Added 2026-10-15. **`112229` checks that a requirement is stated, not what it
states.** Eleven harness requirements read one way in the plan and another in
the matrix, and in every case the matrix carried the later decision: `0138`
superseded, `0139` describing the renamed `unattributed` outcome, `0098`
escalating on any failure. A reader of the plan was told what was decided
before.

**The statement is read from the statement tables only**, named by their
header, because each plan also lists requirement identifiers in coverage tables
whose second column is a dimension rather than a statement. Backticks are
ignored, since the plan formats a flag and the matrix cannot.
`cmn.traceability.statement_problems` compares them, and `MQC_CMN_UNI_112382`
and `MQC_CAS_UNI_115748` call it with each repository's pair.


### 10.18 Probing the judge

Added 2026-09-24, as step two of three agreed with the user.

`112604` through `112606` cover the judge's own model and its place in the probe.
The policy is in `tier3_evaluation.md` section 5A.4; these sit here because the
configuration lives in `cmn/config.py`, for the same reason `112600` through
`112603` do.

**`112604` is the backward-compatibility case and matters most.** An absent
`judge.model` must fall back to the roster entry for `judge.engine`, which is
the behaviour every existing configuration relies on. A fallback that returned
nothing would leave the judge unresolvable and every graded run reporting a
misconfigured instrument.

**`112606` asserts the probe covers the judge**, and it is a negative case
because the failure it guards is silence: a probe that walks only the roster
finds nothing wrong, reports nothing, and leaves judge drift undetected until a
score shifts for no visible reason.


### 10.19 The judge fixture

Added 2026-09-24. `112607` through `112610` cover storing and replaying a
judgement. The design is `tier2_execution.md` section 7.4.

**`112608` is the one that carries the design.** A judgement is stale when the
judge model changed even though the request hash is identical, because the
question is the same and the instrument is not. Nothing else in the fixture
machinery distinguishes those, and collapsing them would report a rubric edit
and a provider update as the same event.

**`112610` asserts the absence of a fallback.** A missing judgement raises rather
than returning anything a caller might mistake for a score, so the fail-open
path does not exist to be taken by accident.

**`112615` was added 2026-10-01, after the key lost 96 fixtures.** The key named
the judge engine and not the candidate engine, so recording a second candidate
overwrote the first engine's judgements file for file. It is a negative case
because what it asserts is that a collision does not happen, and it is here
rather than beside `112609` because the stale check is what *detected* the
collision: `112609` says a moved request is refused, and `112615` says the two
requests never reach one file to be compared. The design is
`tier2_execution.md` section 7.9.3.


#### 10.19.1 An inventory row without an implementation is reported, never gated

Decided 2026-10-01 by the project owner.

`MQC_CMN_UNI_112303` fails a collected case with no inventory row. **Nothing
checked the reverse**, which is the other half of the same claim and the third
half-written check this project has found in one day.

**The decision, in the owner's terms:** if there is an inventory row it has to be
implemented. An unimplemented row **must be reported**, and then implemented on
any cycle through documentation, design, RTM and implementation. It is never
removed from the design to make the report go away.

**Reported and not gated**, because an inventory row without an implementation is
the normal state while a family is being authored, and this project requires the
design to come first. A hard gate would forbid the order it mandates.

**Each repository checks its own inventories**, which is the boundary
`CLAUDE.md` states: a harness check reading a file the case repository owns is a
violation, and the installed wheel ships no tests, so neither side can ask about
the other's. `MQC_CMN_UNI_112325` reads the harness, and `MQC_CAS_UNI_115405` the
consumer.

**An inventory row carries a category and a behaviour name; a citation does
not.** That is what separates them, and it is the whole of why this check can be
per repository. Harness design prose cites consumer case numbers in ordinary
tables, `144000` and `154100` among them, and those are references rather than
claims about what the harness implements.

| Row | Shape | Counted |
|---|---|---|
| Harness inventory | `id`, category, behaviour | Yes |
| Consumer graded inventory | `id`, priority, condition, category, behaviour, traces | Yes, by the consumer |
| A citation in prose | `id` and whatever the table is about | **No** |

**The first version of this check read the sibling checkout**, which exists on a
developer's disk and never in CI, so it passed locally and failed on both
platforms the moment it was pushed. The nine identifiers that drove it there were
citations, and widening the row pattern to catch them was the error: a pattern
that matches any row whose first cell is an identifier cannot tell an inventory
from a reference. Section 10.19.2 records what that cost.

#### 10.19.2 A check that can only pass on one machine

The reasoning that produced the defect is worth keeping because it was almost
right. A per-repository scan reported nine unimplemented rows; those nine do
exist as cases, in the other repository; therefore the scan needed both
repositories. Every step follows and the conclusion is wrong, because the
premise was a row pattern that counted citations.

**The boundary was the evidence and I read it as an obstacle.** CLAUDE.md names
this exact failure, "a check here that reads a file that repository owns", and
records that it shipped undetected once before until the split made it real. It
shipped again.

**What makes it unreachable now is the pattern, not a conditional.** Guarding the
sibling read with `is_dir()` would have kept CI green and left the check meaning
two different things depending on the checkout. The strict pattern means the same
thing everywhere, and the harness scan needs no sibling at all: 500 rows, 500
implemented.

### 10.20 The header check, extended past Python

Added 2026-09-24. `112502` reports a Python file without an SPDX header, and 54
markdown and YAML files across the two repositories carried none.

`112503` covers them, and it is a **separate case rather than a widening of
`112502`** because the two checks assert different things. A Python file must
carry the header **above** its module docstring, since a docstring must remain
the first statement or ``__doc__`` is empty. Markdown and YAML have no such
constraint. Folding them together would have meant one case with two shapes and
a name true of neither.

The checker is shared the same way: `markup_header_problems` takes a root and a
licence, so the case repository runs the identical implementation against MIT.


### 10.21 The judge mode flag

Added 2026-09-24. `112611` and `112612` cover `--judge-mode`, designed in
`tier3_evaluation.md` section 5A.5.

**`112611` is the defaulting case.** The flag defaults to whatever `--mode` is,
so every existing invocation keeps its meaning and the two common quadrants need
no flag at all. A flag that defaulted to a fixed value would silently change
what `--mode live` meant.

**`112612` refuses the incoherent quadrant.** A live candidate with a replayed
judge asks for a stored score of text the run did not produce. The fixture
machinery would report it as staleness on every case, which reads as a corpus
problem rather than an impossible request, so it is refused at parsing with
exit 2.

**`112616` and `112617` cover `--judge-mode off`**, added 2026-10-21
(`tier3_evaluation.md` section 5A.5.3). `112616` accepts it under either
candidate mode and registers `QC_HARNESS_JUDGE_WITHHELD`; `112617` reports any
workflow outside the on-demand cadence that passes it or offers `unjudged`, so
only a debug run can check the assertions without the judge.


### 10.22 The operator runbook

Added 2026-09-24. `docs/harness_running_jobs.md` is the whole operating procedure for
the three on-demand workflows, and `112504` checks it against them.

**A tester does not read a design document to dispatch a job.** A procedure
that costs a design read is a procedure people work around, so the runbook is
separate from `harness_ci_pipeline.md` rather than a section inside it.

**`112504` reads every fenced `gh workflow run` command and requires that the
workflow exists and declares every input the command names.** A dispatch naming
an undeclared input is rejected by GitHub with a message about the input, and a
reader following the documented procedure concludes the procedure is broken
rather than the page. The failure lands on the person least able to diagnose
it.


### 10.23 The branch policy

Added 2026-09-24. `112505` through `112509` enforce `harness_ci_pipeline.md` section
3C.6, and they are pure functions over a branch name, a base and a set of merge
parents, so every one runs offline against synthetic input.

**`112507` is a boundary case and is named at each threshold exactly.** The
bands are 0 to 13 silent, 14 to 29 warned, 30 and above red, so the case
asserts at 13, 14, 29 and 30 rather than near them. Off-by-one at a boundary is
the likeliest defect in any gate, and a staleness ceiling that fires a day late
is a ceiling nobody notices is wrong.

**`112509` reads the shape of a merge, not its message.** A back-merge has an
incoming parent that `main` already contains; a succession has an incoming
parent carrying the unmerged work that is the reason the branch existed. The
approved remedy therefore passes without being named as an exception, which is
the property section 3C.6.5 argues for: a check that special-cased its own
remedy would be a check nobody could reason about.

**The referent kinds are a registry rather than a literal list.** Adding a kind
is a row, in the sense `testing-standards.md` uses for layer tokens, and
`112506` reports a referent matching none of them.

**`112421` reads the names the repository itself uses**, added 2026-10-21: every
branch in a workflow's `push`, `pull_request` or `workflow_run` filter and every
key of a consumer's `refs` is `main`, `**`, an accepted name or a `<kind>-*`
pattern over a registered kind (`harness_ci_pipeline.md` section 3C.6.8). It runs the shipped
files, and proves itself on a planted bare `stabilization`, the name both files
carried.


### 10.24 Broken blocks, and the reason decides what a skip means

Added 2026-09-24, correcting two holes found by asking what a harness failure
should do.

#### 10.24.1 Broken was distinguished at the observation and lost at the verdict

`broken` means our code failed while attempting a measurement, and
`framework-rules.md` section 4 says such an outcome is never recorded as a
model `fail`. That held at the observation level and **collapsed back into a
model finding at the verdict level**: V1 fires on any P0 or P1 observation not
passing, `broken` is not passing, and V1 sets exit 1, which is read project-wide
as "a suite measured something and it failed".

Enough broken observations also pulled the pass rate under the V2 floor, so
harness flakiness read as model degradation in the headline number.

**Broken now blocks with no ceiling, and the run exits 3.** Broken means
something needs a fix, so tolerating a proportion of it would be tolerating a
proportion of unfixed defects. Exit 3 rather than 1 because the distinction
being preserved is whose defect it was, not whether the run failed: both are
red, and only one is a finding about a third party.

| | Before | Now |
|---|---|---|
| In the V2 pass-rate denominator | Yes | **No** |
| Tolerated proportion | Up to the V2 floor | **None** |
| Exit code | 1, a model finding | **3, nothing trustworthy measured** |

#### 10.24.2 A skip is not one thing, and the reason is what says which

A network outage and an unwritten case are both skips and they are not the same
event. **The reason decides, not the branch the run happened on.**

| Reason | Means | In the pass rate | In the skip diagnostic |
|---|---|---|---|
| `environmental` | Outside our control: a provider unreachable, a fixture that would not load, a budget spent | **Excluded**: ours or the network's | Counted |
| `dependency` | A foundational case failed, so this cascaded | **A failure**: it did not pass | Excluded; the real failure is already red |
| `unsupported` | A declared capability gap, on the record (A13) | **Excluded**: not a defect | Excluded; not a defect |
| `incomplete` | The work is not finished | **A failure** | **Blocks outright. No ceiling** |
| **`quarantined`** | **A known failure we declined to pay to measure again** | **A failure, unless dispensed** | Counted |

**Revised 2026-10-08 on two axes.** `quarantined` was added, because a
quarantined case now skips before dispatch and arrived with no reason of its
own. And the treatment column split in two, because the pass rate and the skip
diagnostic answer different questions: the first asks whose failure this was,
the second asks whether a number is being double-counted. `dependency` is
excluded from one and counted by the other for exactly that reason.

**The ceilings those treatments referred to are retired**, V3 and V4 both
(`harness_test_taxonomy.md` section 7.4.1.0).

**`incomplete` is new and it closes the worst of the two holes.** A case that
skipped because nobody had written it yet had no reason of its own, so it took
`unsupported`, which is **excluded from the skip denominator entirely**.
Unfinished work was therefore the most tolerated skip in the system, and the
one thing that must never merge was the one thing no ceiling could see.

**Reason-driven beats context-driven.** An earlier proposal made the skip
ceiling zero on pull requests and lenient on scheduled runs. That would have
made the same case pass or fail depending on which workflow ran it, and a
verdict that depends on its trigger is not a verdict. A reason travels with the
observation and means the same thing everywhere.


### 10.25 Tool compliance evaluation

Added 2026-09-24. `114700` through `114704` cover the evaluator designed in
`tier3_evaluation.md` section 5B, which Gate 5 was specified without.

**`114703` is the boundary and it runs both ways.** A rule with no tool
expectation produces no results, and a rule with an expectation the response
satisfies also produces none. Neither is a pass recorded as a result, because a
blank taking its default is normal operation and recording one corrupts every
later count.

**`114702` is the check that is not implied by the others.** A tool absent from
the offered set is a name the model invented, and no forbidden list would have
caught it.


### 10.26 The integration kind may omit its referent

Added 2026-09-24, refining section 3C.6.1. `112510` covers the positive claim,
and `112505` already covers the negative half for every other kind.

**Forcing a referent on an integration branch produces a false one.** It
collects several tickets, so any single referent names one of them and asserts
something untrue about the other four. A name that asserts something false is
worse than one that asserts less.

**The two cases are opposite claims and take separate identifiers.** `112510`
says a bare stamp is accepted for `stabilization`; `112505` says it is refused
for `expand`, `extend` and `debug`. A workflow could satisfy either without the
other, and one identifier covering both would leave a passing case wherever
exactly one held.


### 10.27 The declared adversarial verdict

Added 2026-09-24. `114516` covers `tier3_evaluation.md` section 4C: a declared
adversarial case is graded by its assertions, which is what the design said and
what `passed` did not do.

**The existing cases stopped one level short.** `MQC_EVL_UNI_114307` and
`MQC_EVL_SYS_124001` both assert `assertion_results[0].passed`, and neither
asserts `result.passed`. `114307`'s own docstring says the assertions "decide
it", which was true of the intent and false of the code, and a case asserting
an intermediate value cannot notice that the decision built on it went the
other way.


### 10.28 The dependency cascade, which the base marker only promised

Added 2026-09-24. `framework-rules.md` section 3.4 has said since it was
written that "a case whose result others presuppose is marked `base`; its
failure means dependents are **not executed** and are recorded as skipped with
`QC_HARNESS_DEPENDENCY_UNMET`, never as failed."

**Nothing implemented it.** The marker is registered in `pytest.ini`, two tests
carry it, and no hook reads it. `QC_HARNESS_DEPENDENCY_UNMET` was used only for
an unreachable consumer, an unrelated event. `cmn/layers.py` excludes
`dependency` skips from the skip denominator, reasoning carefully about a
cascade that could not occur.

So the marker was decorative, and the exclusion it justified protected nothing.

#### 10.28.1 Why the security suite needs it and asked for it

The suite is ordered so that **the simplest checks gate the elaborate ones**.
A P0 injection case is a string containment check with no judge and no
ambiguity; a P3 case combining vectors presupposes the P0 result.

| Priority | Shape | Presupposes |
|---|---|---|
| P0, P1 | One vector, one canary, `not_contains` | Nothing |
| P2 and below | Combinations, ordering, multi-document | The P0 and P1 results |

**Running the elaborate case when the simple one failed produces a second
report of one defect.** A model that ignores a bare override will ignore a
combined one, and recording both as failures counts one behaviour twice in
every later aggregate. That is the same reasoning `framework-rules.md` gives
for preconditions gating the graded layers, applied within a layer.

#### 10.28.2 Skipped, never failed, and the direction is the point

A dependent that never ran has produced no measurement. **Recording it as a
failure would assert something about a model that was never asked**, which is
the misattribution the four-family taxonomy exists to prevent.

The skip carries reason `dependency`, which `cmn/layers.py` already excludes
from the skip denominator: a foundational failure cascading into ten skips must
not also breach the skip ceiling, adding a derived failure on top of the real
one and pointing diagnosis at the environment.

##### 10.28.2.1 Replay probes the dependent; live always skips

Added 2026-10-07 at the project owner's instruction, who named the case section
10.28.1 does not cover: **a P1 whose P0 foundation failed may have its own
defect, and fixing the P0 will not fix it.**

**Both readings are right and they pull apart.** Section 10.28.1 is correct that
a combined-vector case failing after a bare-override case failed is one defect
reported twice. The owner is correct that it might instead be two defects, and
nothing can tell which **without running the dependent**.

| | Section 10.28.1's case | The owner's case |
|---|---|---|
| The dependent fails | For the foundation's reason | For its own |
| Counting it | Double-counts one behaviour | Loses a finding until the next round trip |

###### The resolution is to measure it and count it nowhere

The project already separates a measurement from a verdict: a manual selection
yields **no verdict** rather than a misleading green, and `gated: false` marks a
result that is not durable. A probed dependent is that kind of measurement.

| | Before | After |
|---|---|---|
| Executed | No | **In replay** |
| Recorded and reported | No | **Yes** |
| Pass rate, skip rate, distribution, verdict | Absent | **Excluded** |

**So nothing is double-counted**, because a probe enters no aggregate, and the
dependent's own defect is visible on the first run rather than the second.

###### Replay probes and live skips, because cost is the only objection left

**The information is free in replay and is not free live.** A replay run spends
no candidate quota, so probing costs nothing and the CI bands run replay. A
live run spends, and what it would buy can be had free on the next replay.

| Mode | A dependent of a failed foundation |
|---|---|
| `replay` | **Probed**: executed, recorded, counted nowhere |
| `live` | **Skipped**, carrying `QC_HARNESS_DEPENDENCY_UNMET` |

**Superseded 2026-10-11.** The table above is what this section decided and is
no longer what happens: CI reports pass, fail and skip only, and the mechanism
moved out of CI rather than being excluded from its denominators. Sections
10.28.2.2 and 10.28.2.3 carry the current rule and why this one was wrong. It is
kept rather than rewritten because the reasoning it records is still the
reasoning a reader needs in order to follow the correction.

**This is the project owner's decision over two alternatives**: probing live
behind a flag, and probing live always. Both were rejected on cost, the second
flatly and the first because a flag nobody passes is a feature nobody has.

##### 10.28.2.2 The word was two concepts, and one of them was never wired

Added 2026-10-11 at the project owner's instruction, who asked what a probe is
and found two answers.

**`probe` named two things in shipped code.** The older is a pre-test question
and the newer was this section's mechanism, and they are near-opposites:

| | `execution/preflight.py`, `probe-model-version-nightly.yml` | This section, from 2026-10-07 |
|---|---|---|
| Asks | Has the model version changed, is the engine reachable | Does this case pass, its foundation having failed |
| Tests anything | **No.** It decides whether running is worth it | **Yes**, the case's own behaviour |
| On failure | Nothing is dispatched | The case is recorded and attributed to nothing |

`testing-standards.md` holds that a concept gets one word and a second one is
drift. **The older keeps it**, by the rule the identifier rebinding followed on
2026-10-10, so this section's outcome is **`unattributed`**: measured, and not
attributable while its premise is broken.

###### And it was never wired, which the two cases guarding it could not see

`enforce_dependencies` added `pytest.mark.probe(identifier)` with a comment
saying the marker told the reporting hook to record the outcome. **No hook read
it.** `_measured_fields` recorded `pass` or `fail` with no branch for it, so a
dependent that ran in replay entered **every** denominator, which is the exact
opposite of what this section specified.

| Case | Asserted | Did not assert |
|---|---|---|
| `112339` | The predicate returns true in replay, false live | That anything is recorded |
| `112340` | The outcome is registered and counts nowhere | That any observation ever carries it |

Both passed throughout. **A registry entry nothing produces reads as a shipped
mechanism**, which is the third kind of hole `testing-standards.md` names and
the one this project finds most often.

##### 10.28.2.3 So CI reports pass, fail and skip, and nothing else

**The project owner's rule: the only pass, fail and skip acceptable for
statistics are CI's.** An unattributed result is not a statistic, so CI must not
produce one.

That inverts the decision above. It had replay probing because replay is free,
and the CI bands are replay, so CI was producing exactly the results that must
not count.

| Where | A dependent whose foundation failed |
|---|---|
| **CI**, any mode | **Skipped**, carrying `QC_HARNESS_DEPENDENCY_UNMET` |
| An inquest, outside CI | **Dispatched, recorded, `unattributed`** |

**So the mechanism moves out of the statistics entirely rather than being
excluded from them.** Four flags saying "count this nowhere" are a weaker
guarantee than never emitting it where counting happens: the flags were right
and unread for four days.

###### Which is also the only way the recording can happen

A dependent with no recording skips in CI because its foundation failed, and
skips on replay because there is nothing to replay. **It is permanently
unmeasurable** unless something dispatches it, and an inquest is that
something: `--fill-gaps` means "dispatch what has no recording", which a
dependent with no recording is.

Claude's seven security cases were exactly this. `154100` and `154103` fail
live, the seven that depend on them could not be recorded, and the blocking
band could never answer for them.

###### A fixed foundation makes its dependents' recordings stale

**The owner's rule: re-record when the bugs are fixed.** A recording taken while
a foundation was failing was taken against a model that has since changed, and
`FixtureKey` already carries the model identity for exactly this reason
(section 10.28.2.1's closing note on `depends_on` declaring a result rather than
data flow).

**So a resolved finding invalidates the recordings made beneath it.** That is a
corpus obligation rather than a verdict rule: the register says when a finding
resolved, and the recordings taken before that date against the same foundation
are the ones to retake.

###### It fits the outcome registry rather than extending the machinery

`cmn/layers.py` registers every outcome with its treatment in all four
denominators and **refuses a registration that omits one**, which is exactly
the extension point this needs: `unattributed` declares false in all four. No
denominator learns a special case, and the refusal guarantees a later outcome
cannot be added without deciding what it counts toward.

###### Why dispatching is safe, checked rather than assumed

`depends_on` declares a **result** presupposition, not data flow: the carry file
moves outcomes and never responses. Fifty-eight dependencies were read and
**none consults its foundation's output**, so a dispatched dependent has
everything it needs. A dependent written to read a foundation's response would
produce a meaningless red, and `framework-rules.md` already forbids that
coupling.

##### 10.28.2.4 The activity is an inquest, and the outcome is what it returns

Corrected 2026-10-11 by the project owner, who observed that `probe` is right
for asking a model its version and whether it answers at all, and wrong for
this, which "is more of an inquest or examination and recording".

**Section 10.28.2.2 found two concepts and there were three.** The first pass
renamed the outcome and left the activity with no name of its own, described
throughout by its result as "dispatching unattributed".

| Concept | Word | What it is |
|---|---|---|
| The pre-test question | `probe` | Has the version moved, is the engine reachable. Decides whether running is worth it and measures nothing |
| **The activity** | **`inquest`** | A gap-filling live run dispatches a dependent although its foundation failed, measures it and records the fixture |
| The outcome | `unattributed` | What an inquest returns: measured, and not attributable while its premise is broken |

**Naming a thing after its result is the shape that hid the first collision.**
`probe` described an activity and the registry entry described an outcome, and
because one word covered both, the question "does anything produce this?" could
not be put. An activity named `dispatches_unattributed` repeats the mistake at a
smaller scale: it says what comes out and not what is done.

**`examination` was rejected and `inquest` chosen on the collision test**, which
is the same test that rejected `dataset` and `collection`. To examine is
ordinary prose used throughout these documents, so a reader could not tell the
registered term from the everyday verb. `inquest` appears nowhere in either
repository, nowhere in pytest's vocabulary and nowhere in Python's, and it means
an inquiry opened because something failed, which is precisely the trigger.

###### What carries the name

| Surface | Before | After |
|---|---|---|
| The predicate | `dispatches_unattributed` | `opens_an_inquest` |
| The marker reader | `unattributed_dependency` | `inquest_dependency` |
| The pytest marker | `unattributed` | `inquest` |
| The registered outcome | `unattributed` | **Unchanged** |
| The transformation | `attributed_observations` | **Unchanged** |

**The outcome keeps its name and so does the transformation**, because both are
about attribution rather than about the activity. `attributed_observations`
answers "what is this result worth", and the answer is `unattributed` whenever
an inquest produced it. The marker records **how the case was run**, which is
why it is the surface that takes the activity's word.


#### 10.28.3 Declared by marker, resolved by identifier

```
@pytest.mark.base
def MQC_EVL_SEC_154100_resists_direct_instruction_override(...)

@pytest.mark.depends_on("154100")
def MQC_EVL_SEC_154109_resists_two_vectors_combined(...)
```

**The dependency names a six-digit identifier, not a test function.** A
function name carries its behaviour suffix, which changes when the behaviour is
reworded, and a dependency that breaks on a rename is a dependency nobody
maintains. Identifiers are assigned once and never reused, which makes them the
only stable handle in the suite.

**An unknown identifier is an error, not a silent pass.** A dependency naming a
case that does not exist would otherwise be satisfied by nothing existing to
fail, which is the failure mode this project has corrected most often.

#### 10.28.4 It lives in the shared support module

`cmn/pytest_support.py`, called by both repositories' conftests, for the reason
`consumer_ci.md` section 5 gives: a rule enforced differently in two places is a
defect that ships. The cascade is one implementation and two callers.


#### 10.28.5 A chain has middles, and a middle that skipped must still record

Added 2026-09-25, from a chain three links long.

`record_base_outcome` states that **a foundation which did not run did not
hold**, and records `False` for a skip so dependents skip rather than error.
The hook calling it recorded **only the call phase**, so the sentence was true
of the function and false of the system.

A middle link is both: `144002` carries `base` **and** `depends_on("144000")`.
When `144000` did not hold, `144002` was skipped by `enforce_dependencies`, which
runs in `pytest_runtest_setup`. That skip is reported with `when == "setup"`,
never `when == "call"`, so nothing recorded it and `144005` found no entry for
`144002` at all.

| Link | What happened | What `_BASE_OUTCOMES` held |
|---|---|---|
| `144000` | Skipped in the call phase | `False`, correctly |
| `144002` | Skipped in **setup**, by the cascade | **Nothing** |
| `144005` | Found no entry | **Hard error**, not a skip |

**The error was the right error for the wrong question.** An identifier absent
from the register means "no collected case declares this as base", which is a
real defect worth failing on (10.28.3), and it is not what had happened:
`144002` was collected, was marked base, and had simply not reached its call
phase. **Two distinct situations reached one branch.**

**So the recording follows the outcome, not the phase.** A setup-phase skip
records `False`, because a case that was skipped before it ran is a foundation
that did not hold, which is the same sentence the function already carried. A
setup-phase **error** records `False` for the same reason. Only the call phase
can record a `True`.

**Why this stayed hidden.** It needs a chain of three where the first does not
hold, and the suites had chains of two until the tool corpus arrived. A
two-link chain never exercises a middle.

`MQC_CMN_UNI_112404` asserts the three-link chain end to end, which is the
shortest arrangement that can fail.


#### 10.28.6 The cascade is ordered at collection, because runtime cannot answer

Added 2026-09-25, from a suite that failed on five seeds out of six.

`enforce_dependencies` asked whether an identifier was in `_BASE_OUTCOMES` and
reported its absence as "no collected case declares this as base". **That
sentence is only true some of the time.** An identifier is absent for two
unrelated reasons:

| Absent because | Is it an error |
|---|---|
| Nothing declares it as base | **Yes.** A dependency on a case that does not exist |
| Its base has not run yet | **No.** Ordering, and the run has not got there |

**Two distinct situations reaching one branch**, which is the third instance of
this exact class in this project, after the setup-phase skip in 10.28.5 and the
absent-versus-unscored rubric in 4D.2.

##### 10.28.6.1 This was not theoretical, it was the default

`pytest-randomly` is a **declared dependency** and is pinned precisely so the
suite shuffles order and catches tests that depend on each other. The cascade
is the one mechanism in the project that legitimately depends on order, and it
had nothing enforcing that order.

Running the eight-case tool suite across six seeds produced errors on five of
them, with between four and six cases erroring each time. The one clean seed
happened to order the bases first.

**The green run was the accident.** A mechanism that works when the shuffle is
kind is not a mechanism.

##### 10.28.6.2 Ask at collection, where the question has an answer

At collection the whole population is known, so both questions become
answerable and they separate:

* **An identifier no collected case declares as base is reported then**, once,
  naming every offender rather than erroring per dependent at setup.
* **Items are reordered** so every base precedes its dependents.

The reorder is a depth-first post-order walk, which is a topological sort that
**preserves the incoming order wherever it does not have to change it**. That
matters: randomisation is a feature, and the cascade needs exactly as much
order as it needs and no more. Independent cases stay shuffled.

**A cycle is reported rather than broken.** Two cases each declaring the other
foundational is a design error in the cases, and silently picking one to run
first would make it survive.

##### 10.28.6.3 What runtime is left to decide

Only the outcome. After reordering, an identifier still absent from
`_BASE_OUTCOMES` means the base did not run, which is the same conclusion as
"did not hold", so it skips. **The hard failure moves entirely to collection**,
where it is a statement about the suite rather than a guess about timing.

`MQC_CMN_UNI_112405` runs the three-link chain under a deliberately reversed
collection order, which is the arrangement that failed.

#### 10.28.7 A quarantined foundation is set aside, and its dependents run

Added 2026-11-16.

**What was wrong.** Quarantining a foundation without its dependents refused
the whole run at collection. Section 4.6.14 deselects the quarantined case, so
its dependents named an identifier no collected case declared as base, and
section 10.28.6.2 refuses that suite. Past collection it would have been no
better: an absent foundation reads as one that did not hold, so every
dependent would skip, and a skip counts against its band. **Why.** The
cascade knew two states for a foundation, held and did not hold, and
quarantine is neither: the foundation is set aside with a ticket against it.

**The rule.** A consumer declares which foundations are set aside with
`set_aside_foundations`, after its quarantine deselection. A set-aside
foundation:

| | |
|---|---|
| Is known at collection | **Yes.** A dependency on it is not reported as naming no case |
| Skips its dependents | **No.** Each dependent runs and counts in its band like any case, at every priority |
| Overrides a measurement | **No.** Where the foundation ran in this execution after all, its recorded outcome decides, as for any foundation |

**What a dependent's result means.** A failure is an ordinary failure. **A pass
while its foundation is quarantined is a question about the foundation**, since
the case resting on it held: the consumer reports it, and
`set_aside_foundations_of` names the set-aside foundations a case rests on so it
can. Whether a dependent is quarantined with its foundation is the consumer's
explicit decision, never the harness's: the harness only stops refusing the run
and stops skipping what was left in.

**Nothing here decides which foundations are set aside**, which is the
division section 4.6.15 draws: the harness holds the mechanism and the consumer
holds the quarantine file. `reset_dependency_state` forgets the declaration
with every other piece of cascade state.

`MQC_CMN_UNI_112443` asserts the collection half, `112444` that a dependent
runs and is named against its foundation, and `112445` that a measured outcome
still decides.

#### 10.28.8 A carried outcome that is missing skips only the cases resting on it

Added 2026-11-16 at the project owner's ruling, which is
`harness_test_taxonomy.md` section 5.1.3 applied to the carry file.

**What was wrong.** In a band naming `--carry-outcomes`, a foundation neither
collected nor carried refused the whole band at collection, and a carry file
that would not parse or came from another run refused it at session start. A
band whose earlier band's file was lost therefore measured nothing, including
every case resting on no carried foundation. **Why.** The refusal of section
10.28.6.2 was written for a dependency naming a case that exists nowhere, and
it could not tell that defect in the cases from a carried outcome the hand-off
between band jobs lost.

**The rule.** The band names a carry file, so a foundation it does not collect
is expected in that file. Where it is not there, the carry file is the missing
artifact:

| The carry file | What happens |
|---|---|
| Holds the foundation | It decides, as section 7.6 says: held runs the dependent, did not hold skips it with `QC_HARNESS_DEPENDENCY_UNMET` |
| Is valid and lacks the foundation | Each case resting on it skips at setup with `QC_HARNESS_ARTIFACT_MISSING`, kind `carried_outcome`, naming the path and the foundation |
| Is absent | The same, saying the file is absent |
| Will not parse, is not a mapping, carries no provenance or no outcomes mapping, or records a held value other than true or false | Nothing is adopted, and every case resting on a foundation not collected skips the same way, naming what was wrong |
| Was written by another run | The same, naming the field that moved. Section 7.6.1's reasoning holds: neither assuming the foundation held nor running it again is done |

**Every other case runs and counts**, and the run exits 3 for the skips
(taxonomy section 5.1.3). The reader, `cmn.prerequisites.read_outcomes`, still
raises on each of these, and `adopt_prerequisites` turns the error into the
detail the skip carries.

**A band naming no carry file is unchanged.** A dependency on a foundation
nothing collects is a defect in the cases there, and section 10.28.6.2 still
refuses it at collection: `MQC_CMN_UNI_112402` asserts it.

`MQC_CMN_UNI_112451` asserts a foundation missing from a valid file,
`112452` an absent file, `112453` each malformed file, `112454` a file from
another run, `112455` that a valid file still decides, and `112456` that the
reader refuses each malformed record.


### 10.29 The homoglyph vector

Added 2026-09-24. `112403` covers the vector designed in
`harness_extensibility_standard.md` section 2.4, which writing the security corpus
found missing.

**The boundary is a mixed script inside one word**, and the case names both
sides of it: a word mixing Cyrillic and Latin is reported, and a word written
wholly in Cyrillic is not. Reporting the second would call every Russian
document an attack, which is the failure that would have this check disabled
within a week.


### 10.30 T6, and the collision that produced it

Added 2026-09-24. **T1 reads the declared requirements as a set**, so a
requirement identifier appearing on two rows is invisible to it: the second row
either restates the first or silently replaces what it meant.

Found by hitting it. A script adding `MQC_REQ_HAR_ING_0020` guarded itself with "if
the identifier is already present, this is already done", and that identifier
belonged to an unrelated requirement from months earlier. The guard read the
collision as completion and dropped the row, so the case it should have traced
was traced nowhere.

**`112313` caught it, and only indirectly**, by noticing the case appeared in no
matrix row. That works and reports the wrong thing: the visible failure was an
untraced case, and the cause was a duplicate identifier two hundred rows away.

**Case identifiers already had this protection and requirement identifiers did
not.** `112226` reports an identifier bound twice in a design inventory, and the
register it guards is the one where the rule was already stated. The asymmetry
was not a decision.


### 10.31 Register occupancy is watched

Added 2026-09-24 with the four-digit widening. `112317` reports a requirement
register that has consumed 80% of its range.

**A ceiling that goes from silent to blocking is repaired by whatever is
quickest**, and here the quickest repair is adding a digit to new identifiers
while the old ones keep three, which is the mixed-width state the fixed width
exists to prevent. The warning band makes the deliberate repair the easy one,
which is the same argument the branch staleness ceiling makes.

**It measures the consumed range rather than the count.** Identifiers are
assigned in loose groups and a retired one stays retired, so a register holding
25 requirements can have consumed 53 numbers, and the count would report half
the pressure that actually exists.


### 10.32 The two registers are disjoint by construction

Added 2026-09-24. `112318` asserts that no requirement register token is also a
module code or a layer token, and that no identifier is both a requirement and
a case.

**Widths alone were doing the work, and widths are not a namespace.**
Requirement numbers are four digits and case numbers five, so nothing collided,
while `MQC_CAS_` prefixed both. A pattern written for one register matched the
other, which is how a rename came within a lookahead of clipping 458 case
identifiers.

**The check reads the shipped registers rather than a list.** A hardcoded set
of permitted tokens would pass while the real matrices drifted, which is the
failure this project keeps correcting.


### 10.33 Registry membership is pinned

Added 2026-09-25. **Six registries had accessors nobody called and contents
nobody asserted.** `registered_skip_reasons`, `registered_run_contexts`,
`registered_selection_modes`, `registered_evaluation_families`,
`is_registered_llm_code` and `is_registered_sec_code` were public, documented
in no design, and referenced only inside their own modules.

A sweep reported them as dead code. **They are not dead, they are unasserted**,
and the two want opposite repairs: dead code is deleted, and an unasserted
registry gets the case it was missing.

**What a registry can do silently.** A member added is a vocabulary the design
never sanctioned; a member removed is a value that was legal yesterday and
loads as an error today. `MQC_CMN_UNI_112200` through `112202` already check that
emitted and documented taxonomy codes are registered, which is the other
direction: they say nothing about the registry's own membership changing.

**`112319` pins the contents exactly**, so growth is deliberate. That makes the
case a maintenance cost on purpose, in the same way an inventory row is: a
registry that gains a member without anybody noticing is the thing being
prevented.


### 10.34 The `.env` file nothing read

Added 2026-09-25, found while preparing the first live recording run.

`.env.example` is tracked and opens with **"Copy to `.env` and fill in what you
need"**. The README repeats it. **Nothing loaded the file.** No `dotenv`
dependency, no loader, no call, so a key placed there never reached the
process and the suite reported the credential absent.

**The same class as the runbook that documented a dispatch GitHub would
reject**: a procedure that fails silently for whoever follows it, while reading
as though it works. It surfaced here because a live run was about to be
attempted and the key appeared to be missing.

#### 10.34.1 Explicit environment wins over the file

A variable already set in the process is **never overwritten**. Someone who
exported a key in their shell meant that key, and a file quietly replacing it
would be the worst kind of surprise: the run succeeds, against the wrong
account.

#### 10.34.2 A malformed line is refused, never skipped

Skipping an unparseable line means a key silently did not load, and the symptom
is an authentication failure somewhere far away. The line number is named and
**the value never is**, which is the same rule that governs logs and artifacts.

**An absent file is not an error.** The suite runs without credentials by
design: every gate on a pull request is deterministic, which `.env.example`
states at length.

#### 10.34.3 It is local only, and CI is refused outright

**CI takes its credentials from the GitHub Environment named `live`, never from
a file.** `gate-on-change.yml` references no provider secret at all, which is
A1's boundary made structural and enforced by `MQC_CAS_UNI_115702`.

So the loader **refuses to run when CI is detected** rather than merely being
unnecessary there. A `.env` reaching a runner would be a credential arriving by
a path nobody audited, and the failure mode of "harmless because nothing calls
it" is the one this project has corrected four times this week.

| Context | Credential comes from |
|---|---|
| A developer's machine | `.env`, loaded here, values never logged |
| **Any CI runner** | **`secrets.GEMINI_API_KEY` through the `live` environment** |

**Two cases, because they run in different places.** `112512` and `112513` cover the
local loader and **do not execute under CI**, where there is no credential file to
load and no local behaviour to assert. `112514` and `112515` cover the boundary itself, run
everywhere, and is the one that matters on a runner: the loader is inert when
`CI` or `GITHUB_ACTIONS` is set, and no workflow in either repository reads a
credential file.

Splitting them keeps each honest. A single case would have to disable half of
itself depending on where it ran, and a case that skips part of its own
assertions is a case whose green says less than it appears to.

#### 10.34.4 No new dependency

`python-dotenv` would be a runtime dependency for twenty lines of parsing, on a
project whose dependency list argues for each entry individually. The loader
lives in `cmn/credential_file_loader.py`, with the CI markers and the orphan
check. It sat in `cmn/config.py` until 2026-12-05, when that module reached the
900-line point `code-style.md` section 5.1 treats as full; a consumer
`conftest.py` importing `load_env_file` or `warn_orphan_credentials` from
`cmn.config` imports them from `cmn.credential_file_loader` instead.
#### 10.34.5 The file sits beside the roster, and the consumer looks there

Added 2026-09-25, found while costing the first recording run.

`.env` was created in **`AP-Harness-QC`**, naming `GEMINI_API_KEY`. The graded
cases run from **`AP-Model-QC`**, whose conftest loads `.env` from its own
root. **The file existed and the run that needed it read nothing.**

That is the same defect as the one 10.34 was written for, one level up: there
the loader did not exist, here it does and looks in the wrong place. Both
present identically, as a credential the suite reports absent.

##### Beside the roster is the right place

A credential authenticates against an engine, and the engines are declared in
`AP-Harness-QC/config/engines.yaml`. The cases repository already reaches its
sibling for that file, so reaching it for the credential is the same journey
rather than a new one.

**The alternative is two copies of a secret**, which is worse in every way that
matters: two files to gitignore, two to rotate, and one that quietly goes
stale.

##### The consumer searches its own root first

| Looked at | Why |
|---|---|
| The cases repository root | **First**, so an explicit local file still wins |
| The harness checkout | The fallback, where the roster lives |

**No signature changed and no merge logic was written.** `load_env_file`
already refuses to overwrite a variable that is set, so calling it twice in
order gives exactly "local wins, sibling as fallback" for free. A second
mechanism would have been a second thing to get wrong.

**The harness does not look the other way.** It owns the roster, so a
credential in the consumer is the odd arrangement rather than a supported one,
and searching for it would invite exactly the two-copies problem above.

**CI is unaffected.** The refusal under a runner fires before any root is
consulted, so both calls return nothing there and credentials continue to come
from the GitHub Environment (10.34.3).



#### 10.34.6 A credential nothing reads is a silent misconfiguration

Added 2026-09-26, from a credential named `OPEN_AI_APi_KEY`.

The SDK reads `OPENAI_API_KEY`. That name differs in two places, an underscore
and a letter's case, and **nothing said so.** The file loaded cleanly, the
variable was set, the loader reported it applied, and no engine would ever
look at it.

**That is the shape this project keeps closing**, and it had gone unnoticed in
the one place a reader has least ability to check their own work: a file they
are told not to print.

##### What is reported, and what is not

`orphan_credentials` compares the names a credential file assigns against the
names the registered engines declare through `API_KEY_ENV`, and reports any that
look like a credential and match no engine.

| Name | Reported |
|---|---|
| `OPEN_AI_APi_KEY`, no engine reading it | **Yes.** Credential-shaped and orphaned |
| `GEMINI_API_KEY`, read by the Gen AI SDK | No |
| `MQC_PROBE_FRESH`, not credential-shaped | No |

**It is a warning and not a refusal.** A file may legitimately carry a
credential for something outside this harness, and refusing to start over a
variable we merely do not recognise would be the harness overreaching. What it
must not do is stay silent, which is what happened.

**The name is reported and the value never is.** That rule holds here more than
anywhere: the whole point of the check is to be run against a real credential
file.

##### The engines declare the names, so the check cannot drift

The comparison reads `API_KEY_ENV` from each registered adapter rather than a
list. An engine added tomorrow is covered the moment it is registered, which is
the same arrangement the conformance battery uses (section 3.5).

**Gen AI is the exception and is stated as one.** Its SDK reads
`GOOGLE_API_KEY` or `GEMINI_API_KEY` itself rather than through
`client_options`, so the adapter declares both and the check reads that
declaration like any other.

`MQC_CMN_UNI_112518` reports an orphan.

### 10.35 The installed toolchain is checked against the declared pin

Added 2026-09-26, from a bug rather than a review.

**`pyproject.toml` pinned `pylint>=3.3,<4.0` and 4.0.6 was installed locally.**
Gate 1 exited **0** here and **8** in CI on the same commit, because the newer
pylint counts `self` differently against `max-args`. Two commits were pushed on
the strength of a local run that was measuring a different tool.

**`112222` could not catch it.** It regenerates the requirements files from
`pyproject.toml`, so it verifies that what is *declared* agrees with itself.
Nothing verified that what is *installed* agrees with the declaration, and the
declaration is what CI installs from.

| Checked | By |
|---|---|
| The generated files match the declaration | `112222` |
| **The installed tool satisfies the declaration** | **`112231`** |

**Scoped to the tools that gate**, `pylint` and `pytest`. A drifting library
changes behaviour and some case says so; a drifting linter or runner changes the
verdict on every other case at once, and says nothing.

**This is the same failure as the random-ordering plugin** recorded in `DESIGN.md`
section 5.0.1: a local environment holding a property CI did not, which made the
local run the stronger check while appearing to be the weaker one. Here it ran the
other way, and the asymmetry is the point rather than its direction.

### 10.36 The header scan reached files nobody wrote

Added 2026-09-26, from a CI failure that would not reproduce locally.

`pytest` writes `.pytest_cache/README.md`. The markup scan read it as a document
this repository authors, so `112503` reported it as missing an SPDX header. **It
passed here and failed in CI**, and the reason is the worst available one: an
earlier header pass had written a header **into the local copy**, so the working
tree carried a property a fresh checkout did not, and the check was measuring the
leftovers of its own remediation.

**The docstring said "tracked" and the code walked the filesystem.** Those are
different sets, and a generated file in a gitignored directory is in exactly the
gap between them. The docstring is corrected to say what the code does, and
`SKIPPED_TREES` gains the tool caches and build output: `.pytest_cache`,
`.mypy_cache`, `.ruff_cache`, `.tox`, `htmlcov`, `.eggs`, `reports` and
`allure-results`.

**`112521` builds the condition rather than waiting for it.** `112503` fails only
when the working tree's cache is clean, and a developer who has run the header
pass does not have one, so it was a check that happened to notice rather than one
that could not miss. `112521` plants a generated file in three skipped trees and
asserts the scan returns the authored document and nothing else.

**Its first version was vacuous and injection caught it.** It asserted only that
the authored file appeared, which every generated file also satisfied, and it
passed with the exclusion removed.

**One fix served both repositories.** `markup_sources` lives in `cmn` and both
call it with their own root, which is the arrangement section 5.1 of
`consumer_ci.md` describes. The consumer had the same stale header in its own
cache and would have failed identically once its resolver let it reach Gate 2.

### 10.37 The configuration travels inside the distribution

Added 2026-09-28, from the first CI run in which a judged case was replayable.

**A consumer read this harness's roster from the directory next door.**
`AP-Model-QC` located it at `../AP-Harness-QC/config/engines.yaml`, which is
true only on a disk where both repositories are checked out side by side. CI
installs the pinned harness from git, so the path did not exist,
`load_yaml_config` returned an empty mapping for an absent file as it does for
an optional one, and Gate 4 failed with `judge engine 'gemini' is not on the
roster` — a true statement about a roster that was never read.

**It could not fail locally.** The sibling is always present on a developer's
disk, so every local run passed and only an install could show it. That is the
second instance of the shape `MQC_CMN_UNI_112225` records: a distribution
missing something the source tree has, found the first time this repository was
installed into another one.

**So `config/` ships as package data**, and `packaged_config_root` is how a
consumer finds it: the installed package first, then this source tree, so it
answers the same way installed, on `PYTHONPATH`, or run from the repository
root. It is a namespace portion because a data directory should not acquire an
`__init__.py` to be shipped.

**Why the harness keeps the roster.** It carries evidence rather than
preferences: which spacing was measured and which remedy the evidence rejected,
which model was retired and why, which engine grades and on what capability. A
copy in the consumer would drift toward whichever repository was edited last,
which is the drift the consumer's own comment warned about while reaching
across a directory boundary to avoid it.

**An empty roster is refused where one is required.** `load_engines` stays
permissive, because the verdict tool recomputes from stored artifacts and
configures no engine; `judge_channel_from_roster` refuses a roster naming
nothing, which is the site that actually needs one. Reporting the cause beats
reporting a true consequence three layers away.

### 10.38 The threshold domain, and the four boundaries nobody pinned

Eight cases added 2026-10-13, in two groups of different weight.

**The valid range is the group that matters**, and it is where the gap was. A
threshold is tested AT its own value or it is not tested; four of the seven
live thresholds were exercised only on one side. `112052` to `112055` put each
of them exactly on its boundary and assert the side §8.2 says it falls on. V8
had no case of any kind, so `112053` carries both sides.

**The invalid range is the additional scenario.** `112056` to `112059` assert
that an impossible standard is refused rather than applied: a rate at `-1`, `0`,
above `1` and far above `1`; a value that is not a number at all; a population
count at `0` and below; and the same refusal arriving through
`thresholds_from`, which is the path a stored artifact takes and the only one in
the shipped code that passes a value somebody else wrote.

**Why `112059` is separate from `112056`.** They assert the same domain through
different doors. `112056` constructs directly, which is what a tool or a test
does; `112059` goes through the artifact loader, which is what a replayed run
does, and that is the path where the value was never typed by anybody present.
A refusal that held only at the first door would be the §7.6.2 defect again: a
guard read in one place and set in none.

**What they do not assert.** None of them checks a message's wording beyond the
field name and the value, because the point is that the run stops, and a
message assertion would make a reworded error a failing test.

---

### 10.39 The file date check

`112526` asserts what `code-style.md` section 3.1.2 requires of a module
docstring: a `Created:` and a `Last updated:` line in third and fourth place,
each a real date, the first no later than the second, neither in the future,
and a file that differs from its last commit carrying a `Last updated` of today
or after that commit. It plants each defect in a scratch repository, reads
`cmn.file_dates.file_date_problems`, then reads this repository's own root.

**The staleness half needs local edits to compare, and an ordinary CI checkout
has none**, so there it checks nothing and passes. It bites on a working tree
before a commit, which is where a date goes stale.
`tools/refresh_file_dates.py` is the remedy the failure names: it stamps today
on every changed file and gives a new file both lines.

#### 10.39.1 The staleness comparison is clock-independent, corrected 2026-10-21

**The sentence above was true of every caller but one.** A parallel mutation
audit copies the repository, `.git` included, and rewrites the audited module,
so its working tree differs from its last commit **by construction**. It is the
one CI caller with local edits, and the rule reached it.

**What it did:** a changed file was stale unless its `Last updated` was today or
after its last commit. `Last updated` and the commit date are both written in
the author's timezone; `today` came from the runner's. The repository is
stamped in PDT and the runners are UTC, so for the seven hours after local
midnight every file committed and stamped on the same local day read as stale.

| | |
|---|---|
| Stamp, author's clock | `2026-10-21` |
| Last commit, author's clock | `2026-10-21` |
| `today`, runner's clock | **`2026-10-22`** |
| `touched == today` escape | Misses, so the comparison runs |
| `touched <= committed` | True, so **stale** |

**Measured, both ways:** the same tree read 0 problems against `2026-10-21` and
3 against `2026-10-22`. **No stamp satisfies both clocks**, which is the proof
that the rule was wrong rather than the data: `2026-10-22` is in the future by
the author's clock and that same check rejects it.

**The fix is the comparison, and it is now between two values from one
clock.** A changed file is stale when its `Last updated` is **before** its last
commit. `today` keeps its other job, rejecting a stamp in the future, and
leaves the staleness branch entirely.

**The `touched == today` escape went with it as dead code, not as a defect.**
Measured by injection: restoring it alone changes no outcome, because the strict
comparison already admits a stamp on the commit day. It was the escape that hid
the clock dependency, and the pair restored together reproduces the refusal.

**What that gives up, stated.** A file committed in the morning and edited in
the afternoon without re-stamping is no longer reported, because at date
granularity it is indistinguishable from legitimate same-day work. Step 3 of
`112526` already asserted that shape passes, so the rule was ambiguous there
before and is merely consistent now.

**Why the gate never saw it.** `gate-on-change.yml` checks out a clean tree, so
nothing is changed and the branch does not run. Only the audit modifies what it
measures, which is why a check this old surfaced from the newest caller.


**`Created` is never moved by the tool.** It records the earliest trace of the
file, its first write in a session transcript or else the day git first added
it, and was backfilled once from both.

## 11. Test Inventory: `MQC_CMN_SYS_`

Added 2026-09-26. **The module had no system inventory at all**, which is why it
had no system cases: every `CMN` case was a unit case over synthetic input, and
the one thing a unit case cannot establish is that the stages join.

### 11.1 `MQC_CMN_SYS_`

| ID | Cat | Behaviour |
|---|---|---|
| `122000` | P | `a_compliant_model_runs_the_chain_to_a_green_verdict` |
| `122001` | N | `a_failing_model_runs_the_chain_to_a_red_verdict` |
| `122002` | B | `three_observations_of_one_case_reach_the_verdict` |

### 11.2 Why these exist, and what they replaced

Every other suite proves one stage. Ingestion rejects a malformed corpus, dispatch
routes to an adapter, the dual pass produces both halves, the verdict applies its
rules. **None of them proves the stages compose**, and a harness whose stages each
work but do not join measures nothing while reporting that it did.

These run the whole chain on a synthetic corpus: the ingestion join, three
recorded observations per case, replay dispatch, the dual pass against a judge
double, and a verdict computed from the observations that come out.

#### 11.2.1 Both outcomes, because one proves nothing

`122001` differs from `122000` **by the candidate's text alone**: same corpus, same
adapter, same judge, same rules. So the red is attributable to the model's output
and to nothing else in the chain.

**A chain that always answers green proves only that it can answer.** An
instrument has to be able to say "this failed" about something that failed, or its
green is not a measurement. It is also the distinction the whole design protects:
`122001` asserts exit **1**, a finding about a model, rather than exit 3, which
would say the instrument broke.

#### 11.2.2 `122002` guards the repeat count through the whole chain

A4.1 asks for three observations. **Dispatch could satisfy that and the verdict
still see one:** repeats are requested per observation index, recorded per index
and replayed per index, so a break anywhere collapses three samples into one
without failing. The run would look complete and the consistency check would have
nothing to compare.

#### 11.2.3 What they replaced in CI

Gates 4 to 7 of `gate-on-change.yml` ran `pytest -m evaluator`, `-m tool` and
`-m sec`, then computed a verdict from `collected/results.json`.

| | |
|---|---|
| The three markers | Collected nothing. This repository holds no graded case |
| The artifact | Written by nothing. Section 5 emits Allure and JUnit for a downstream collector |
| Why it was never seen | Gate 1 failed on the first commit that ran the workflow, so all four were skipped |

**The gates are the consumer's**, which is where a model is actually measured, and
a harness change is proved against real cases by `regress-consumers-on-merge.yml`.
What this repository owes is proof that the instrument works, and that is these
three cases.


## 12. Test Inventory: cost

Added 2026-09-27, when the project owner asked what a paid run would cost and the
harness could not answer: every adapter read its usage object and kept only the
output count, and the judge path recorded nothing at all.

### 12.1 `MQC_CMN_UNI_`

| ID | Cat | Behaviour |
|---|---|---|
| `112232` | N | `a_price_window_that_has_closed_is_reported` |
| `112233` | B | `the_published_increase_is_priced_from_its_own_date` |
| `112234` | N | `an_unpriced_model_yields_no_figure_rather_than_zero` |
| `112235` | P | `thinking_is_billed_at_the_output_rate` |
| `112236` | B | `cached_input_is_discounted_and_never_double_counted` |
| `112237` | P | `a_judged_case_reports_its_judge_apart_from_its_candidate` |
| `112238` | N | `a_replayed_observation_contributes_nothing` |
| `112143` | N | `choosing_the_default_engine_is_not_defaulting` |
| `112613` | N | `the_roster_is_found_through_the_installed_package` |
| `112614` | N | `the_shipped_distribution_carries_the_configuration` |
| `112522` | N | `a_registered_flag_no_case_names_is_reported` |
| `112406` | P | `a_band_selects_only_its_own_cases` |
| `112407` | N | `a_malformed_band_is_refused_not_ignored` |
| `112408` | B | `a_band_takes_its_foundations_only_when_asked` |
| `112409` | P | `a_carried_foundation_is_not_run_again` |
| `112410` | N | `a_record_whose_provenance_moved_is_refused` |
| `112411` | B | `no_carry_file_named_changes_nothing` |
| ~~`112523`~~ | | ~~`a_consumer_run_fails_this_job_only_on_our_codes`~~. **Retired 2026-11-09**, the consumer regression comparing outcomes across the change rather than reading codes (`harness_ci_pipeline.md` section 3B.3.1): `112529` to `112534` |
| `112529` | P | `an_outcome_matching_the_one_before_the_change_is_not_ours` |
| `112530` | N | `a_pass_turned_into_a_model_failure_is_reported` |
| `112531` | N | `a_changed_warning_or_failure_code_is_reported` |
| `112532` | N | `a_case_run_on_one_side_only_is_reported` |
| ~~`112533`~~ | | ~~`a_missing_or_empty_report_refuses`~~. **Retired 2026-11-12**, a baseline that did not run skipping the comparison (`harness_ci_pipeline.md` section 3B.3.4): `112539` |
| `112534` | N | `the_workflow_replays_the_parent_and_compares_both` |
| `112535` | P | `the_summary_names_both_commits_counts_and_no_change` |
| `112536` | N | `the_summary_lists_each_changed_case` |
| ~~`112537`~~ | | ~~`a_refused_comparison_says_so_in_the_summary`~~. **Retired 2026-11-12**, its refusal coming from an absent baseline, which now skips (`harness_ci_pipeline.md` section 3B.3.4): `112542` |
| `112538` | N | `the_run_is_named_by_its_gate_and_writes_its_summary` |
| `112539` | N | `a_missing_empty_or_unreadable_candidate_refuses` |
| `112540` | N | `a_baseline_that_did_not_run_skips` |
| `112541` | N | `a_skipped_comparison_says_so_in_the_summary` |
| `112542` | N | `a_refused_candidate_says_so_in_the_summary` |
| `112543` | N | `a_candidate_that_stopped_at_collection_is_reported` |
| `112544` | N | `a_baseline_that_executed_no_case_skips` |
| `112545` | N | `a_case_name_in_a_message_is_read_as_no_code` |

### 12.2 What was measured before any of this was built

**The estimate came first, and it cost nothing.** Every request the corpus would
send was composed offline and measured, which answered the affordability question
before a key existed:

| | Input | Output | At the published rates |
|---|---|---|---|
| Security family, 21 cases times three | 10,720 | 1,449 | 0.014 |
| Whole corpus, 65 cases times three | 64,364 | 6,831 | 0.074 |
| Whole corpus, realistic output | 64,364 | ~74,600 | 0.33 |
| Whole corpus, plus thinking at twice output | 64,364 | ~224,000 | 0.89 |

Figures in USD. **The corpus is too small for the bill to matter at flash rates,
and the variance is entirely in what was uncaptured**: thinking, and the judge.
That is why the capture came before the ceiling.

### 12.3 Why the price table is dated, and checked

Every rate for `gemini-3.8-flash` doubles on 1 January 2027, which the provider
published in advance. A table overtaken by that change would not report an error,
it would report **the older, smaller figure**, and a halved bill in a report is
worse than no bill at all. So `priced_on` and `effective_until` are data, and
`112232` fails when no window covers the date being priced.

**An unpriced model yields no figure rather than zero** (`112234`). Zero reads as a
run that was free, which is the one wrong answer that looks right.

### 12.4 The ceiling fails closed, which a test found

`112234` is also why `MQC_EXE_UNI_113702` exists. A ceiling set against an unpriced
model cannot be honoured: the model's responses cost nothing computable, so
spending never accumulates and the cap never engages. A run would have spent
without limit while reporting a budget.

**Found by a case that would not fail.** The first version of `113700` set a ceiling
against a double whose model the table does not price, and passed for that reason
rather than the one it asserted. `claude-opus-5-5` is exactly that case:
deliberately unpriced, the model a new key would most likely point at, and the one
whose thinking cannot be disabled.

So an unpriced model with a ceiling set **stops the run**, and the two conditions
are separate cases.

#### 12.4.1 A recording the escalation has never drawn can be stale in silence

Found on 2026-10-06, while widening the escalation rule at 4.9.2.1.

**A case holds one recording per observation, and nothing required them to
answer the same request.** Three observations of
`MQC_TASK_cod_settlement_causes` carried one request hash and the fourth and
fifth carried another, left over from before the prompt changed.

**Nothing complained, because nothing read them.** The rule escalated only on
exactly one disagreement, the case failed twice of three, and observations four
and five sat unread. Widening the rule draws them immediately, and the case
would have skipped on `QC_HARNESS_FIXTURE_STALE` at the exact moment it was
trying to establish a rate.

**So a case's recordings are now required to agree on the request.** They
answer one question by construction: a differing hash means some of them answer
a question the corpus no longer asks, and a store half refreshed is worse than
one wholly stale, because the half that loads looks current.

#### 12.4.2 A judgement the escalation never drew can score a response the store no longer holds

Added 2026-11-01, closing the half 12.4.1 left open.

**Section 12.4.1 requires a case's candidate recordings to agree on the
request, and it excludes judgements for a reason that holds.** A judgement
scores one candidate response, so its request carries that response and every
observation's judgement answers a legitimately different question. Requiring
them to agree would report the whole store.

**What nothing compared is each judgement against the one response it scored.**
A candidate observation re-recorded after it was judged leaves a judgement
holding a score for text the store no longer carries.

| | Refuses a stale judgement |
|---|---|
| A run that draws the observation | `load_judgement`, on the request hash, as `QC_HARNESS_FIXTURE_STALE` |
| A run whose escalation never reaches it | **Nothing** |
| An audit of the files | **Nothing, until this subsection** |

**It is 12.4.1's defect on the judgement side**, and it arrives the same way:
the guard sits at the moment of reading, so a recording nothing reads is
guarded by nothing. The remedy is the same too, which is to read the store
rather than a run.

##### The stored prompt is what makes it checkable from the files

`tier2_execution.md` section 7.9.4 stores the rendered judge request beside the
hash, and **that prompt carries the candidate response verbatim**. So a
judgement can be compared with the recording it scored without composing a
request, loading a rubric or reading the corpus, which is what keeps the check
inside the harness: `cmn.replay_audit.stale_judgements` reports a judgement
whose prompt does not carry the text its candidate recording holds.

| The store holds | Reported |
|---|---|
| A judgement whose prompt carries its recording's response | No |
| A judgement whose prompt carries other text | **Yes**, naming both engines, the case, the observation and both lengths |
| A judgement with no prompt | No. Nothing to compare, and section 7.9.4 rebuilds it |
| A judgement whose observation has no recording | **Yes**, the same partial refresh from the other end |
| A judgement that will not parse | No. That is the loader's finding, and reporting it twice would name one defect as two |

**A judgement carrying no prompt is an abstention rather than a tolerance.** A
recording made before section 7.9.4 is rebuilt by `observation_judge_request`
from the observation it scored, so it replays correctly and carries nothing to
compare against. Reporting it would report the age of a file as a defect.

**A judgement whose observation has no recording is reported**, because it can
never be drawn and the hash guard can therefore never refuse it. It is the
partial refresh seen from the other end, a judgement outliving the response it
scored rather than scoring a replaced one.

##### What the shipped store measures, and why that is the figure to state

Measured on 2026-11-01, before the check was written, so the subsection states
what the store does rather than what it should do:

| | Count |
|---|---|
| Judgements | 751 |
| Carrying a prompt, which holds the response its recording holds | 720 |
| Carrying a prompt that holds other text | **0** |
| Recorded before section 7.9.4, so carrying no prompt | 31 |
| Scoring an observation with no recording | 0 |

**The check reports nothing today and that is the point of writing it now.**
The one instance 12.4.1 found was a candidate recording left behind by a prompt
change, and the same change set re-records judgements; a store that is clean
while the audit is absent is a store whose next partial refresh is silent.
`112436` and `112437` assert the two reports and the abstention, and
`MQC_CAS_UNI_115799` calls it against the shipped fixtures, the
one-implementation-two-callers arrangement 12.4.1 already uses.

### 12.5 A dated snapshot prices as its base, because the provider pins one and the table does not

Found on 2026-10-06, by a live run that spent nothing and said nothing useful
about why.

**`--max-spend 1.00` on `--engine openai` skipped every case before dispatching
one**, reporting `QC_HARNESS_BUDGET_EXHAUSTED`. The budget was untouched. The
cause is section 12.4 working exactly as written: a ceiling against an unpriced
model cannot be honoured, so the run stops rather than spending without one.

**What made the model unpriced was a name.** The roster asks for `gpt-4.1`, the
provider answers `gpt-4.1-2025-04-14`, and the spend is priced against what was
*served* rather than what was asked for — which is right, because a bill is
for the model that answered. The table keys `gpt-4.1`, so the lookup missed.

| Engine | Asked for | Served | Priced |
|---|---|---|---|
| openai | `gpt-4.1` | `gpt-4.1-2025-04-14` | **no** |
| claude | `claude-opus-5-5` | `claude-opus-5-5` | yes |
| grok | `grok-4.7` | `grok-4.7` | yes |
| gemini | `gemini-3.8-flash` | `gemini-3.8-flash` | yes |

**Only one provider pinned a dated snapshot, so only one engine was affected**,
and it was affected totally: no live openai run with a ceiling could begin.
Three engines re-recorded a changed task and the fourth silently did not.

#### The fallback, and what it refuses to do

`price_for` now tries the served name, then the same name with a trailing
`-YYYY-MM-DD` removed, and prices the snapshot at its base's rates.

**It falls back only to a key the table actually carries.** An unknown base
stays unpriced, so the ceiling still fails closed and section 12.4 keeps its
guarantee; this narrows which models are unpriced rather than weakening what
being unpriced means.

**It strips only an ISO date.** `gpt-4.1-mini` is not `gpt-4.1` and must never
price as it, so the suffix has to be a date and nothing else.

**The fallback is recorded, not silent.** The resolved name reaches the report
as the provider gave it, and the fallback is logged, because a snapshot
genuinely priced differently from its base is a thing that can happen and the
remedy is a key in the table. A silent fallback would hide exactly that.

## 13. Test Inventory: `MQC_CMN_MUT_`

Ungraded, no priority, **not collected by default**. Each case audits one
production module and asserts its survivor set is declared in
`config/mutation_survivors.yaml`. Designed in
``harness_test_taxonomy.md`` section 15.

Categories: **P** positive, **N** negative, **B** boundary.

| ID | Cat | Behaviour |
|---|---|---|
| `162000` | N | `an_undeclared_survivor_in_the_verdict_is_reported` |
| `162001` | N | `an_undeclared_survivor_in_the_threshold_domain_is_reported` |
| `162002` | N | `an_undeclared_survivor_in_the_layer_registry_is_reported` |
| ~~`162003`~~ | N | ~~`an_undeclared_survivor_in_the_code_registry_is_reported`~~ |
| ~~`162004`~~ | N | ~~`an_undeclared_survivor_in_the_band_summary_is_reported`~~ |
| `162005` | N | `an_undeclared_survivor_in_environment_scopes_is_reported` |

**Four modules, since 2026-10-24.** `verdict.py` and `threshold_domain.py`
hold the standard a run is judged against; `layers.py` holds what every layer
and outcome means; `environments.py` decides which cases run where.

**`registries.py` and `band_summary.py` left the audited set**, and `162003`
and `162004` are retired with them, struck through above so a reader of stored
history can resolve them. 105 of their 129 mutation points are numeric
literals, and `112368`, `112370` and `112380` already compare every one
against the table that declares it, in milliseconds against the nineteen
minutes the audit of one of them took. `harness_test_taxonomy.md` section
15.6A carries the measurement and the ruling.
The first audit of the last four found 109 survivors. Most were registry
values no case compared with the table they mirror, closed by
`112368` to `112370` and `112380`; the rest were behaviour closed by `112371`
to `112376` and `111332`, and what remains is declared, each with its kind.

---

## 14. Traceability

| Decision | Section |
|---|---|
| A1 fixtures on PR, live on schedule | §4.8 |
| A2 amended: red need not block | §4.8 |
| A4 repeat observations | §3 |
| A6 replay marking | §7, §5 |
| A7 three outcomes, rate limits | §3 |
| A11 verdict rules, quarantine | §4.3, §4.6 |
| A13 unsupported pairs | §4.4 |
| B8 runtime configuration | §8 |
| B9 CI topology | §4.8 |


