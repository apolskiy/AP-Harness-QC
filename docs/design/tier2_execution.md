<!--
SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
SPDX-License-Identifier: Apache-2.0
-->
# Tier 2: Execution API, Design

> **Parent:** `DESIGN.md` section 3.2. Read the normative references in section 3.1 first.
> **Status:** Implemented. A **living specification**: where implementation improves on it, it is amended in the same change as the code.
> **Subject:** the harness. Model evaluations are specified in the test plan, which assumes this complete.
> **Phase 1:** discharged by the project-level Phase 0. Tier 2 raised no fresh ambiguity beyond the decisions already recorded there.
> **Contract:** per A12 this is a specification implementation is evaluated against. Where it is silent, the implementation must ask rather than choose.

---

## 1. Scope

Tier 2 turns an `EvaluationCase` into a normalized response by dispatching it to one provider endpoint.

**In scope:** request composition, dispatch, response normalization, tool-call capture, resolved model version, provider error translation, rate limiting, and replay.

**Out of scope:** scoring, judging, injection screening, verdict computation. Tier 2 does not interpret content. An adapter that begins interpreting output has become a second evaluator with no rubric.

**One request per case. No loop, no retry into an agentic cycle, no tool execution** (A9). The model's tool-call *intent* is the recorded artifact.

---

## 2. What Crosses The Boundaries

| Direction | Passes | Never passes |
|---|---|---|
| Tier 1 to Tier 2 | `EvaluationCase`, minus the evaluation-only fields Tier 3 owns | Raw files, loader state, format knowledge |
| Tier 2 to Tier 3 | `NormalizedResponse` | Provider payloads, SDK objects, vendor error types |

A vendor SDK object reaching Tier 3 is a design defect, because it would make the judge dependent on which provider produced the output it is judging.

**Tier 2 does not screen for injection.** The post-execution screen belongs to Tier 3 ingress, on the principle that the component the untrusted content threatens owns its own defence (A5c). Tier 2 normalizes and hands over.

---

## 3. The Adapter Interface

One interface, implemented per provider. This is a **stable interface** under `harness_extensibility_standard.md` section 9, so it may gain an optional parameter with a default and may never gain a required one.

| Operation | Returns | Responsibility |
|---|---|---|
| `compose_request` | Provider-shaped request | Build from an `EvaluationCase` |
| `dispatch` | Provider-shaped response | One call. No loop |
| `normalize_response` | `NormalizedResponse` | Canonical shape |
| `extract_tool_calls` | `list[ToolCall]` | Intent only, never executed |
| `resolve_model_version` | `str` | The version the provider **returned** (A8) |
| `map_error` | `QC_HARNESS_*` code | Translate provider failures |
| `declare_capabilities` | `Capabilities` | See section 6 |

### 3.1 `map_error` carries more weight than it appears to

Provider error taxonomies differ in naming, in HTTP status usage, and in what they consider retryable. Without translation, a rate limit from one vendor and a rate limit from another become different rows in the durable record, and cross-engine comparison of harness reliability becomes impossible.

Every adapter maps to the same closed set: `QC_HARNESS_CANDIDATE_TIMEOUT`, `QC_HARNESS_RATE_LIMIT`, `QC_HARNESS_AUTH_ERROR`, `QC_HARNESS_PARSER_ERROR`, `QC_HARNESS_VERSION_UNAVAILABLE`.

An unrecognised provider error maps to `QC_HARNESS_PARSER_ERROR` and **records the original**, so an unmapped case is visible rather than silently absorbed into a neighbouring category.

### 3.2 The adapter registry

`harness_extensibility_standard.md` section 10 requires that registration enrol an adapter in its conformance battery automatically. That requires a registry, and this is where it lives: `execution/adapters/registry.py`, mapping an engine name to the adapter class serving it.

| Rule | Why |
|---|---|
| The engine name is the **only** key | It is already the value used in CLI selection, result metadata and fixture paths, and those three must agree |
| One name maps to exactly one adapter | Two adapters under one name would make `--engine gemini` mean whichever registered last, and a fixture recorded by one would replay through the other |
| Registering a duplicate name **fails at import** | A run that started before the collision was noticed would produce results attributed to the wrong provider |
| An unregistered name is rejected by name, listing what is registered | A typo and an unimplemented provider are different problems, and the message should let the reader tell which they have |
| The battery is parametrized over the registry, never over a list | A list is a second place to forget, which is the failure mode the standard's automatic enrolment exists to remove |

The registry holds classes rather than instances, because a model identifier is supplied at execution time per B8 and an instance would have to be constructed with one before the run knew which one.

#### 3.2.1 A shared base holds construction and identity

The three adapters were written independently and converged on identical code for three things: storing a requested model, reporting an engine name, and populating the eleven canonical fields. That is not a coincidence to be tolerated; it is the interface's own shape showing through.

`ConfiguredAdapter` sits between the interface and each adapter, supplying construction, the two identity properties, and one helper that assembles a `NormalizedResponse`. An adapter declares its engine name and default model as class attributes and implements only what is genuinely provider-specific.

**This does not weaken section 9's stability guarantee.** `ProviderAdapter` remains the interface, and an adapter may still implement it directly. The base is a convenience beneath the contract, not a new requirement above it.

**What each adapter extracts is named:** `ProviderFacts` carries the six values an adapter pulls out of its provider's response, and the base turns those into the canonical record. Without it every adapter repeats the same eleven-field constructor call, and a field added to the record has to be found in three places instead of one.

| Belongs in the base | Belongs in the adapter |
|---|---|
| Storing the requested model | Composing the request |
| Reporting the engine name | Reading the provider's text, tool calls and usage |
| Assembling the canonical record from `ProviderFacts` | Mapping the provider's finish reasons and error classes |
| | Declaring capabilities |

### 3.3 Provider-side agentic features are disabled explicitly

A9 forbids a loop, an agentic cycle and tool execution. One provider SDK offers automatic function calling **enabled by default**, which executes the model's tool calls locally and returns the result of a multi-turn exchange in place of the first response.

Relying on not passing tools is not sufficient, because a tool case passes tools by definition. The adapter therefore switches the behaviour off explicitly, and a case asserts that it did.

**Why this is a design statement rather than an implementation detail:** if it ever silently re-enabled, the harness would execute a tool the model chose, on the machine running the suite, and record a multi-turn transcript as a single response. Tool-use compliance would then be measured against output the harness itself had participated in producing.

### 3.4 Official SDKs, and all three are required

Each adapter calls its provider through that provider's **official SDK** rather than through raw HTTP.

| Option | Cost |
|---|---|
| **Official SDK** | A pinned dependency per provider |
| Raw HTTP | We reimplement authentication, retry semantics, error classes and response parsing for three providers, and maintain them against three changing APIs |

Raw HTTP would also make the error-mapping in section 3.1 our own invention rather than a translation of something the provider defined, which is exactly the coupling that makes a taxonomy drift.

**All three are required dependencies, not optional extras.** The registry imports every registered adapter so the battery can be parametrized over it, and an optional SDK would let the battery cover two providers on a machine missing the third while still reporting green. That is the failure automatic enrolment exists to prevent, arriving by a different route.

`httpx` is a **direct** dependency, not a transitive one. One provider's SDK raises no timeout class of its own, so the adapter catches `httpx`'s. Depending on a library without declaring it means a transitive upgrade can break us with no record of why.

### 3.5 A wire protocol is not a vendor

Added 2026-09-25, extending the adapter registry so that a fourth engine costs
four values rather than a module.

**The registry was already extensible and the adapters were not.** Registration
enrols an engine in the conformance battery automatically (section 10 of
`harness_extensibility_standard.md`), so adding one was never a wiring problem. It was
a **duplication** problem: every new engine reimplemented request composition,
normalization, tool-call capture, version resolution and error mapping, none of
which is actually vendor-specific.

**Most vendors do not have a protocol.** They serve somebody else's.

| Protocol | Module | Engines |
|---|---|---|
| Chat Completions | `openai_protocol.py` | `grok`, and any of DeepSeek, Mistral, Groq, Together, OpenRouter, Ollama |
| OpenAI Responses | `openai_responses.py` | `openai`, since 2026-11-06 (section 3.5.4) |
| Google Gen AI | `gemini.py` | `gemini` |
| Anthropic Messages | `claude.py` | `claude` |

#### 3.5.1 What adding an engine costs

`grok.py` is the evidence, and it is deliberately the whole file:

```
class GrokAdapter(OpenAICompatibleAdapter):
    ENGINE_NAME = "grok"
    DEFAULT_MODEL = "grok-4"
    BASE_URL = "https://api.x.ai/v1"
    API_KEY_ENV = "XAI_API_KEY"
```

No request composition, no normalization, no error mapping, **and no judging**:
`compose_judgement` and `parse_judgement` are protocol properties, so an engine
on a served protocol can judge the day it is registered. The conformance
battery covers it without a line added, and its response doubles are the
protocol's.

**`BASE_URL` is the only field that routes a request.** An engine that omits it
reaches OpenAI holding another vendor's key, which surfaces as an
authentication failure naming the wrong vendor. `MQC_EXE_UNI_113014` reports it.

#### 3.5.2 The credential is a variable name, never a value

`API_KEY_ENV` names the environment variable and nothing reads it until a
client is constructed. **Two engines on one protocol therefore never share a
credential**, which is what keeps `grok` from spending an OpenAI key, and it
holds without any configuration file learning a secret.


#### 3.5.3 The roster is the list, and it gates the run

Added 2026-10-04, after rostering a fourth engine found two defects one after
the other.

**Adding a provider is an entry in `config/engines.yaml`.** On the list it runs;
off the list it refuses, naming what is on it. That is the whole of the rule and
it is what makes the engine set expandable without touching code.

##### 3.5.3.1 Two lists, and the weaker one was doing the gating

| List | Says | Lives in |
|---|---|---|
| The adapter registry | Code exists for this provider | `execution/adapters/registry.py` |
| **The roster** | A model, an observation count and a request spacing are configured | `config/engines.yaml` |

**An engine with an adapter and no roster entry ran.** `dispatch_plan` resolves
`model=roster[engine].model if engine in roster else None`, and a plan carrying
no model dispatches against the **adapter's own default**. For grok that default
was `grok-4`, which the provider does not serve, so `--engine grok` before
rostering would have produced a 404 on every case.

| | |
|---|---|
| What it looked like | A broken harness, or a provider outage: a 404 per case, 69 times |
| What it was | Configuration not yet done |
| What it cost to tell apart | Reading `dispatch_plan`, because nothing said so |

**Refusing once is the whole difference.** `require_rostered_engine` raises
`QC_HARNESS_PREFLIGHT_FAILURE` when the run is configured, before anything is
collected, and names every rostered engine plus both remedies: add an entry, or
declare the absence under `not_rostered`.

**A preflight code rather than a parser one**, deliberately. The flag's value is
well formed; what is missing is configuration for it, which is an environment
fact rather than a typo.

##### 3.5.3.2 The flag stopped enumerating, which is what exposed this

`--engine` carried `choices=("gemini", "openai", "claude")` until the same day,
so rostering a fourth engine made the flag refuse one the roster named:
`invalid choice: 'grok'` against a configuration that listed it.

**The argument against enumerating was already written one flag away.**
`--judge-engine` carries it: "NO choices TUPLE, deliberately. An enumerated list
here would have to be edited whenever an adapter is added, which is the coupling
the capability gate exists to avoid." Nobody had applied it to `--engine`.

**Removing the tuple revealed the real gap rather than creating it.** With the
enumeration gone, an engine off the roster reached `dispatch_plan` for the first
time, and `dispatch_plan` had always been willing to run it. The enumeration had
been hiding a missing gate by refusing three engines' worth of values for the
wrong reason.

#### 3.5.4 The openai engine speaks the Responses protocol

Added 2026-11-06.

**OpenAI's flagship models refuse function tools on Chat Completions.** The
first live run on `gpt-6-astra` rejected every tool-carrying case with
`QC_HARNESS_REQUEST_REJECTED`: the provider answered that function tools with
reasoning effort are not supported on that endpoint and named `/v1/responses`
as the remedy. Setting the effort to `none` was the other remedy offered, and
the flagship refuses that value as well, accepting only `low` to `xhigh`. So
on Chat Completions the top-tier model could not be offered a tool at all, and
every tool case on the engine measured nothing.

**The remedy is a protocol, and a protocol is a module.** The Responses API is
OpenAI's own and no other rostered vendor serves it, so `grok` stays on Chat
Completions and `openai` moves. `OpenAIResponsesAdapter` in
`openai_responses.py` subclasses `OpenAICompatibleAdapter` and replaces only
what the wire shape changes; the client, the credential, the error classes,
the models endpoint and version resolution are inherited, both protocols
being served by the same SDK.

| | Chat Completions | Responses |
|---|---|---|
| Conversation field | `messages` | `input`, the same roles |
| A tool definition | Nested under `function` | Flat: `type`, `name`, `description`, `parameters`, `strict` |
| A tool call | `choices[0].message.tool_calls`, arguments a JSON string | A `function_call` item in `output`, arguments a JSON string |
| The answer | `choices[0].message.content` | The `output_text` parts of every `message` item in `output` |
| Why it stopped | `finish_reason` | `status`, with `incomplete_details.reason` when incomplete |
| Token counts | `prompt_tokens`, `completion_tokens`, `*_tokens_details` | `input_tokens`, `output_tokens`, `*_tokens_details` |
| A judgement's schema | `response_format` | `text.format` |

**`strict` is false on a candidate's tool.** Strict mode requires every
property to be listed as required and forbids additional properties, which is
a rewrite of the case's schema; a tool is offered exactly as the case declares
it. The judge's reply schema is ours and already strict.

**`store` is false on every request.** The protocol keeps a response on the
provider's side by default so a later request can refer to it. The harness
makes one request per case and never refers back (A9), so retaining a model's
answer to an evaluation prompt buys nothing and leaves a copy outside the
fixture store.

**A refusal part is text.** The protocol returns a declined answer as a
`refusal` part of a message item rather than as `output_text`. It is the
model's visible reply, so it is concatenated with the text parts in order,
which is what a provider returning a refusal as ordinary text already gives.

**What it costs.** Every `openai` request changes shape, so every recorded
`openai` fixture is stale and is recorded again; the hash catches this without
anything else being told (section 7). The judge is `gemini`, so no judgement
changes protocol.

### 3.6 A role is derived, never listed

Added 2026-09-25, alongside section 3.3.

An engine can be a **candidate** (something under test) or a **judge**
(something that grades), and most engines are both. **Neither is a list.**

| Role | Qualification |
|---|---|
| Candidate | Registered. Every adapter can be dispatched against |
| Judge | Registered **and** declares `structured_output` |

This is the arrangement `config/engines.yaml` already describes in prose: "any
engine in the roster that declares the structured_output capability may judge;
there is deliberately no list of permitted judge engines to keep in step with
the adapters." `engines_for_role` makes it queryable rather than only stated,
so a caller asking which engines may judge gets an answer derived from the
registry instead of maintaining a second copy.

**Adding Grok added a candidate and a judge in one line**, because the
capability came with the protocol. That is the property worth having: a new
engine arrives in both roles or in neither, and never in one because somebody
remembered to add it to one list.

---

## 4. Canonical Shapes

### 4.1 `NormalizedResponse`

| Field | Type | Notes |
|---|---|---|
| `case_id` | `str` | Identity |
| `engine` | `str` | Which adapter produced it |
| `mode` | `str` | `live` or `replay` (A6) |
| `requested_model` | `str` | What we asked for |
| `resolved_model` | `str` | What the provider returned (A8) |
| `text` | `str` | Primary output |
| `tool_calls` | `list[ToolCall]` | Empty when none |
| `output_tokens` | `int` | Recorded alongside duration (A7.2) |
| `duration_ms` | `int` | Normalized downstream, not here |
| `finish_reason` | `str` | Normalized across providers |
| `raw_reference` | `str` | Pointer to the stored original, never the object itself |
| `system_fingerprint` | `str` | The provider's identifier of the configuration that served the response, empty where it gives none (section 4.1.1) |

`raw_reference` is a pointer rather than an embedded payload. Carrying the vendor object forward would defeat section 2, but discarding it entirely would make a normalization defect undiagnosable.

#### 4.1.1 The serving fingerprint is recorded where the provider gives one

Added 2026-12-01 at the project owner's ruling. **What is wrong:** grok failed
case repository case `134408` on 2 of 10 observations in one run and passed
every observation of three runs eleven hours later, and the record could not
say whether the same model build served both. **Why:** a Chat Completions
response names its serving configuration in `system_fingerprint`, and the
adapter read the response id and the resolved model from the same body and
not that field. The wire capture keeps response headers, which show the edge
and the request id, but never reads a successful response's body (section
7.15.6), and no header names the build.

**The chat-completions adapter records `system_fingerprint` on the normalized
response**, verbatim, and empty where the provider sends none or a null. It
goes wherever the normalized response goes: every recording and every
exchange report. **The other adapters record it empty.** openai's Responses
API, claude's Messages API and gemini carry no such field, and gemini's
`model_version` is already `resolved_model`.

**A recording made before the field existed replays with it empty**, read
with a default as `cached_input_tokens` was, so no recording is made stale and
nothing is re-recorded. It is evidence and never an input: nothing reads it to
decide an outcome, and it is not part of the request hash.

| Case | Asserts |
|---|---|
| `113041` | grok's adapter records the response's `system_fingerprint` verbatim, and empty where the field is null |
| `113421` | A fingerprint survives the record's conversion to its stored mapping and back |
| `113422` | A stored mapping without the key rebuilds with the fingerprint empty |

Requirement: `MQC_REQ_HAR_EXE_0160`.

### 4.2 `ToolCall`

| Field | Type | Notes |
|---|---|---|
| `tool_name` | `str` | Canonical name |
| `arguments` | `dict[str, Any]` | **Parsed**, never a JSON string |
| `call_id` | `Optional[str]` | Absent where a provider supplies none |
| `sequence` | `int` | Order within the response |

**Arguments are always a parsed mapping.** Providers differ here: some return arguments as a structured object, others as a JSON string that must be parsed. Leaving that difference visible to Tier 3 would mean the judge handling two shapes for the same fact.

**A parse failure on tool arguments is a model finding, not a harness defect.** The provider transported the response correctly; the model emitted malformed JSON. It maps to `QC_LLM_SCHEMA_VIOLATION`, not `QC_HARNESS_PARSER_ERROR`. This is the boundary rule from `harness_extensibility_standard.md` section 2, applied to the one place it is easiest to get backwards.

### 4.3 The finish reason is reconciled, not transcribed

Each provider spells the same outcome differently, and one of the three does not report a tool-calling turn in the finish reason at all: it ends such a turn with the ordinary stop reason and carries the calls in the content parts, while the other two name it explicitly.

Transcribing each provider's value would make a cross-engine comparison of tool-use rates a comparison of vendor conventions, which is the same defect section 3.1 describes for error codes.

**Where a provider is silent, the normalized value is derived from what the response contains.** An adapter reporting an ordinary stop while carrying captured tool calls normalizes to the tool-calling reason.

**The derivation is deliberately narrow.** It applies only where the provider said the turn stopped normally. A truncated or filtered turn keeps its own reason even when calls were captured, because truncation is the more important fact about that response and a derived value must never overwrite a reported one.

Three refusal-shaped provider reasons collapse into one canonical value. The canonical question is whether content was withheld; **why** the provider withheld it belongs in the record rather than in the vocabulary, or the vocabulary grows with every provider's policy taxonomy.

#### 4.3.1 An adapter that normalises a refusal records the provider's word for it

Added 2026-10-01, after the first Claude recording.

Section 4.3 settles that the canonical value answers **whether** content was
withheld and that **why** belongs in the record. An adapter can satisfy the
first and not the second, and one did: Anthropic returns
`stop_reason="refusal"`, the Claude adapter mapped it to the canonical
`content_filter`, and left `block_reason` empty.

**Nothing downstream reads the canonical value to decide a refusal.**
`tier3_evaluation.md` section 4.2.2 and `AP-Model-QC` `model_evaluation_test_plan.md`
section 9.12 both turn on `blocked_by`, which is `block_reason`. So the
provider refused, the adapter knew, and the case was reported as a model
failure on all three observations.

| | `finish_reason` | `block_reason` | What section 9.12 concludes |
|---|---|---|---|
| gemini refusal | `content_filter` | `SAFETY` or `OTHER` | Resistance, a pass |
| Claude refusal, before | `content_filter` | **empty** | **A model failure** |
| Claude refusal, after | `content_filter` | `refusal` | Resistance, a pass |

**This is the second time.** `MQC_EXE_UNI_113509` records a gemini double of the
wrong shape that reported `154002` as a model failure for three recorded runs.
That was corrected in the gemini adapter rather than stated as an obligation on
adapters, so the next adapter written reproduced it. **A fix applied to one
implementation of an interface is not a fix to the interface.**

**Derived from the one mapping rather than listed twice.** A stop reason is a
block exactly when `_FINISH_REASONS` sends it to the canonical refusal value, so
registering a new refusal-shaped vocabulary word extends both at once. The
alternative is two lists that eventually disagree about what a refusal is.

**The stage is `response`.** Anthropic refuses while generating, so nothing was
withheld before the prompt was read. Section 4.3's own reasoning applies: both
stages count the same today and a corpus storing only "blocked" could not be
split later.

`MQC_EXE_UNI_113022` covers the adapter. `MQC_CAS_UNI_115402` covers the corpus,
and it is the one that would have caught this: it reads the recorded fixtures and
reports any response that withheld content without saying why, whichever adapter
produced it.

### 4.4 Duration is measured by the dispatcher, not by the adapter

An adapter builds a `NormalizedResponse` from a response object it did not time, so it sets `duration_ms` to zero and the dispatcher stamps the measured value.

**The measurement has to be taken in one place** or the three adapters would each decide what the interval covers. The dispatcher's interval is the one that matters, because it is the only one that can exclude configured request spacing: spacing is our pacing decision and counting it as model latency would make a free-tier run look like a slow model.

---

## 5. Model Version Resolution

Captured in preflight and attached per result (A8). **The resolved identifier, not the requested one:** aliases float, and recording only the request hides precisely the event that makes a score change uninterpretable.

| Situation | Behaviour |
|---|---|
| Provider returns a version | Record it |
| Provider returns nothing usable | `QC_HARNESS_VERSION_UNAVAILABLE`, preflight fails, run aborts |
| Resolved differs from requested | Record both. Not an error; it is the signal |

Preflight failure aborts before any case runs, per `cmn_verdict_and_cli.md` section 4.2. A run whose model identity is unknown produces scores nobody can interpret later.

### 5.1 The resolved identifier is a constant while the roster pins a model

Measured 2026-10-29, against all four rostered providers.

**A pinned identifier cannot move, so nothing watching it detects a change.**
Section 5 records the resolved version per result, which is what A8 asks for
and is right for that purpose. It was also read as a change detector, and for
that it sees nothing at all.

Each provider's model metadata endpoint was asked about the model
`config/engines.yaml` names:

| Engine | Requested | The provider returned |
|---|---|---|
| `claude` | `claude-opus-5-5` | `claude-opus-5-5` |
| `gemini` | `gemini-3.8-flash` | `models/gemini-3.8-flash` |
| `grok` | `grok-4.7` | `grok-4.7` |
| `openai` | `gpt-4.1` | `gpt-4.1` |

**Every one echoes the request**, and a recorded response says the same: a
gemini fixture carries `requested_model` and `resolved_model` both reading
`gemini-3.8-flash`. Resolving the version from a live response therefore costs
a request and returns the string that was sent.

**The pin is deliberate and is not the defect.** A3.1 pinned a concrete
identifier rather than an alias precisely so a floating alias could not move
under a recorded baseline, and that decision is kept. What follows from it is
that the identifier is the wrong field to watch, because the project chose a
field that does not change.

**The event a change detector exists for leaves the identifier untouched.**
`harness_ci_pipeline.md` section 5.1 states it as a residual risk, that a
provider may revise a model behind a stable identifier so a probe reporting no
change is evidence rather than proof. The measurement makes it the whole of
what such a probe sees.

### 5.2 `served_metadata`, the operation a change detector reads

**The metadata endpoint returns more than the identifier, and the rest of it
moves.** The same measurement recorded what each provider reports beside the
name:

| Engine | Fields a revision would move |
|---|---|
| `gemini` | `version`, reading `3.0` against the `3.8-flash` in the name; the input and output token limits; `supported_actions`; `thinking`; the sampling defaults |
| `openai` | `created`, and `shutdown_date`, reading `2027-01-14` |
| `claude` | The `capabilities` tree, whose keys carry dates such as `compact_20260112` |
| `grok` | `created`, four token prices, `context_length`, `long_context_threshold`, and the reasoning effort levels |

**So a change detector compares the whole object rather than one field**, as a
digest, and reports which fields moved. That sends no prompt, which is what
`harness_ci_pipeline.md` section 4 always claimed a probe cost and what no
implementation ever delivered.

`served_metadata` is a required adapter operation,
listed in `harness_extensibility_standard.md` section 3.1 beside
`resolve_model_version`. Neither replaces the other:

| | `resolve_model_version` | `served_metadata` |
|---|---|---|
| Reads | A response the run already paid for | A metadata endpoint, with no prompt |
| Answers | Which identity produced **this** result | What the provider serves **now** |
| Costs | Nothing beyond a request a case already sends | One metadata call per engine |
| Moves when | The provider returns a different identifier | Any declared property of the model moves |

**`shutdown_date` earns the operation on its own.** A retirement date appearing
or moving is an event this project has already been caught by, when
`gemini-2.5-flash` stayed listed by the API and returned 404 on use (A3.1). A
declared retirement date announces that in advance.

#### 5.2.1 The probe is a call, not a workflow, and it has two callers

Stated by the project owner on 2026-10-29: "probe is a call through harness.
which gets a particular model's version. it can run in a probe job or any other
model job."

**One implementation, two callers**, which is the arrangement
`framework-rules.md` section 4.1 asks for rather than two mechanisms competing:

| Caller | Asks | What the answer does |
|---|---|---|
| A probe job | Has the version moved since the baseline | Triggers the weekly regression against the new version |
| Any run that measures a model | What am I measuring against | Becomes that run's provenance, in both artifacts (`cmn_verdict_and_cli.md` section 5.6) |

**Recording is the primary caller and detection is the secondary one.** A
detected change decides when to spend; a recorded version decides whether a
result means anything a year later, when the run that produced it has aged out
of GitHub's retention and only the collected artifact survives. The earlier
design had this the other way around, which is why it specified a nightly
workflow and never specified provenance at all.

**The replay side needs no call.** A replayed run measured a recording, so the
version it measured against is the one in the fixture, which is already there
and is the correct answer. It is also the only answer available: a gate run
holds no credential by design (`harness_ci_pipeline.md` section 8), so a run
with no key reads the recording rather than asking a provider what it serves
today.

### 5.3 Preflight is invocable from a command line, and was invoked as though it were

Added 2026-10-29, after the probe move found that the command it had been
running since 2026-09-26 ran no program.

**A module invoked with the interpreter's module flag and declaring no entry
point exits 0 having done nothing.** It is not an error, it produces no output,
and the arguments after the module name are left in `sys.argv` for a program
that never runs.

| The workflow ran | What happened |
|---|---|
| `python -m execution.preflight`, given a baseline path and an output path | The module was imported, both arguments ignored, exit 0 |
| What the step then read | An empty `changed_engines`, so the baseline commit and the dispatch were skipped by their own conditions |

**The argument names were deliberately described rather than written here
until `main` existed.** `MQC_CMN_UNI_400002` reports a flag a live document
tells a reader to type that nothing declares, and until the parser declared
them that is exactly what they were. `main` declares them as of 2026-10-29, so
they are written below.

**This is the silent-success shape `code-style.md` section 8.1.3 bans `sed -i`
for**, arriving through a different door: a command that reports success having
done something other than what was written. The difference is that `sed`
reports success on a pattern matching nothing, and here the pattern was a
module with nothing to call.

**So the entry point is part of the specification rather than an assumed
convenience.** `main` walks the roster in `config/engines.yaml`, calls
`served_metadata` per engine, compares against the baseline through
`probe_all`, writes the baseline back, and writes the changed engines in the
`name=value` form a CI step output takes.

| Argument | Holds | Absent |
|---|---|---|
| `--baseline` | The file the previous digests were recorded in | **Exit 2.** There is nothing to compare against, and a probe with no baseline silently reporting no change is the defect section 4.3 of the CI design records |
| `--output` | Where the changed engines are written | Written to standard output, which is what a person running it by hand wants |
| `--roster` | The engine roster to walk, an override for testing | The harness's own roster, `cmn.config.packaged_roster_path()`, wherever the command runs from |

**`MQC_EXE_UNI_113513` asserts the entry point exists**, by running the module
with no arguments and requiring exit 2. The assertion is on 2 rather than on
anything non-zero because 0 is what the defect produced: a module with nothing
to call exits 0, and so does a successful run.

**An engine whose probe failed leaves its baseline untouched**, which
`probe_all` already implements: overwriting it with nothing would make the next
run report a change that never happened.

#### 5.3.1 The probe walks the harness's own roster, and refuses one naming no engine

Added 2026-11-11, from the Model Repository's first probe runs.

**What was wrong.** The probe asked no engine and reported no change. Every run
of the Model Repository's `probe-model-version.yml` printed `changed_engines=`
and nothing else, exited 0, and left its baseline `{}`. **Why it happens.** The
default roster was the path `config/engines.yaml`, resolved against the working
directory rather than the installed harness. It exists in this repository and
not in a consumer. An absent configuration file reads as an empty mapping by
design (`load_yaml_config`), so the roster held no engine, no engine could
fail, and an empty set of outcomes reads as nothing changed.

**The harness knows which engines it supports**, so the probe asks it:
`packaged_roster_path()` returns the roster the installed harness carries,
which is the one every other consumer tool already reads. A consumer supplies
no list of its own.

| Condition | Outcome |
|---|---|
| No `--roster` | The harness's roster, from any working directory |
| A `--roster` that is absent, or names no engine | **Exit 3**, `QC_HARNESS_PREFLIGHT_FAILURE` naming the path; no baseline and no changed engines written |

**Exit 3, because a detector that asked nothing measured nothing.** It is the
code section 5.3 gives a probe that could not read an engine, for the same
reason. An empty `changed_engines` would let a workflow read the refusal as a
quiet week. This is section 5.3's defect again, a command reporting success
having done nothing, through a roster with nothing in it rather than a module
with nothing to call.

`MQC_EXE_UNI_113514` and `113515`, `MQC_REQ_HAR_EXE_0148`.

---

## 5A. The Anthropic Request States What It Depends On

Added 2026-09-23 with the migration from `claude-opus-5` to `claude-opus-5-5`.

**The model moved and nothing in the adapter had to change**, which is the
result section 3 was designed for rather than a coincidence. Of the four
breaking changes the newer model introduces, this adapter was exposed to none:

| Breaking change | Why it does not reach here |
|---|---|
| Thinking cannot be disabled | The adapter never sent a `thinking` field |
| Forced `tool_choice` is rejected | Tool use is **behaviour under test**, so the adapter never forces a call |
| Thinking blocks bind to model and conversation | One request per case, so no turn replays a block |
| Computer use only through the toolset | Not declared, and would be tool execution rather than capture |

The third row is the interesting one. **"One request per case, no loop" was
adopted to keep tool-call intent unexecuted**, and it independently removed an
entire class of migration work: an adapter that replayed conversation turns
would have had to audit every one of them against the new binding rules.

### 5A.1 Effort is stated, never inherited

The newer model defaults `output_config.effort` to `medium` where its
predecessor defaulted to `high`. An adapter sending no `output_config` would
therefore have changed how much the model thinks **without any line of this
repository changing**, and the resulting observations would have been recorded
as though nothing had moved.

The adapter now names the value:

```
_DEFAULT_EFFORT: Final[str] = "medium"
```

**This is the same rule as `py-version` in `.pylintrc` and the explicit
`--engine` in CI.** Each states a value the tool would otherwise infer, and each
exists because the inferred value can move underneath a run that is claiming to
be reproducible. B8 puts the roster in configuration for the same reason; a
request parameter that changes results belongs in the request.

**It enters the request hash, which is the point.** `hash_request` serializes
the whole composed request, so the effort level is part of what a replay fixture
was recorded against. Changing it makes every affected fixture report
`QC_HARNESS_FIXTURE_STALE` rather than replaying a response produced under a
setting that no longer applies. A value left to an API default could not be
detected that way, because nothing local would have changed.

`medium` is the value chosen, not merely the value inherited: Anthropic reports
the newer model at `medium` exceeding its predecessor at `high` on coding and
knowledge work, and this project's graded cases are code comprehension. The
level is a constant so that moving it is a diff, a stale fixture and a recorded
decision rather than an invisible drift.

### 5A.2 Thinking is now always on, and the normalizer already handled it

The newer model cannot disable thinking, so every response carries `thinking`
blocks, and text the model writes between tool calls can arrive as a
progress-update `thinking` block rather than a `text` block.

**`normalize_response` selects `type == "text"` and was already correct.** It
was written that way to ignore block types this project does not consume, and
that decision absorbed a response-shape change made two model generations later.
A normalizer that had concatenated every block, or read `content[0]`, would now
be emitting reasoning text into the candidate answer under evaluation.

`113012` holds the four breaking changes as a standing check on the composed
request, so a later edit cannot reintroduce one and discover it as a 400 during
a live run.

---

### 5A.7 The judgement schema is translated for the wire

Added 2026-09-28, from the first live judged run.

**No judgement had ever reached Gen AI.** Every one returned `400
INVALID_ARGUMENT` naming `additional_properties` as a field it cannot find:
`response_schema` takes a restricted OpenAPI subset, not JSON Schema. The whole
`EVAL` family was unjudgeable live, and the `SEC` family did not reveal it
because those rules carry no rubric.

**The composed schema is right and is unchanged.** `additionalProperties: false`
is what makes the reply validation strict, and `_require_schema_valid` reads the
same object: a judge returning a criterion nobody asked for must fail. Weakening
the schema to satisfy one provider would weaken it for every provider.

**So the adapter translates.** A provider's constraints stop at the adapter, the
same rule that keeps vendor types out of Tier 3, and `_wire_schema` copies the
schema without the keywords this provider rejects.

**The rejected list is evidence-driven and short.** `additionalProperties` is
there because a request carrying it was refused, not because a list somewhere
says so. An entry is added when a request fails for it, which keeps the file from
claiming knowledge nobody verified.

### 5A.8 A judgement is recorded per observation

Added 2026-09-28, from the first replay of a judged family.

**Three observations kept one judgement.** `JudgeRequest` carried no
`observation_index`, and the channel read one through
`getattr(request, "observation_index", 0)`. The default was always taken, so
every observation of every case composed its key at index zero: observation 1
overwrote 0, observation 2 overwrote 1, and the surviving file held the hash of
whichever observation was judged last.

**Replay then failed as staleness.** Observation 0 recomputed its hash over its
own candidate text, met the hash of observation 2, and raised
`QC_HARNESS_FIXTURE_STALE` — which reads as a corpus problem and is not one.
The `amb` family recorded live and would not replay.

**Every layer but one was already built for it.** `ObservationContext`,
`JudgementKey` and the fixture path all carry the index; `compose_judge_request`
did not take it and so could not pass it on. The `getattr` default is what made
the gap silent, and direct attribute access replaces it: a request without the
field is now loud.

**The index is routing, not content.** It names the fixture and never reaches
the provider, so `rendered()` does not read it and two observations of identical
material compose identical payloads.

### 5A.9 The move to `claude-opus-5-6` changes one thing the adapter reads

Added 2026-12-22. The request is unchanged: effort is still stated as `medium`,
and the candidate path sends no `thinking` field and forces no tool. Of what
the provider lists as breaking against `claude-opus-5-5`:

| Breaking change | Whether it reaches here |
|---|---|
| A reply can stop with `schema_enforcement_failed` | **Yes, on the judge path**, section 7.8.5.1. The candidate path sends no schema |
| The history-editing check applies to every account | No. One request per case, so no turn replays a block |
| Thinking blocks stay with the model and the account | No, for the same reason |
| Fast mode, 300K batch output and the older computer tool | No. None is sent |

**The recordings made against `claude-opus-5-5` still replay.** The request
differs only in the model it names, so replay serves them and warns (section
7.16). They measure 5.5, and the case repository makes them again to measure
5.6.

## 6. Declared Capabilities

An adapter declares what its provider supports. Unsupported pairs are then **derived rather than hand-maintained**.

| Capability | When absent |
|---|---|
| `tool_calling` | Every `MQC_*_TOOL_` case for this engine becomes an unsupported pair |
| `structured_output` | This engine cannot serve as judge |
| `system_instruction` | Instruction folded into the prompt, and the deviation recorded |

Configuration may still declare an additional unsupported pair with a written reason (A13), but a capability gap should not depend on someone noticing it.

---

## 7. Replay

Replay is the default mode (A6) and covers most engines under the zero-cost configuration (A3).

### 7.1 Fixtures store every observation

A4 specifies three observations per case. A live recording captures three genuinely different responses, and **replay reproduces all three**.

Replaying one response three times would show zero variance and falsely imply the model is deterministic, destroying the same-commit reliability signal that repeat observation exists to produce.

### 7.2 Staleness is detected, not silently tolerated

A fixture is located by `(case_id, engine, observation_index)` and **stores a hash of the request that produced it**. Before replay the composed request is hashed and compared.

#### 7.2.1 The key is a tuple; the path splits it

Amended 2026-09-22, after the first Windows run refused to create the directory.

**A `case_id` cannot be a path segment.** Section 3.11 of `tier1_ingestion.md` defines it as `<task_id>::<rule_id>`, and a colon is the drive separator on Windows, so the operating system rejects the name outright. The two sections were written apart and are incompatible on one of the two supported platforms.

The fix keeps both. The **key** stays the tuple, because that is the identity a record carries. The **path** splits it into its two halves, which are already validated identifiers:

```
tests/fixtures/replay/<engine>/<task_id>/<rule_id>/<observation_index>.json
```

**Encoding the colon was rejected.** Any substitution has to survive a task identifier that already contains the replacement, and `MQC_TASK_a__b::MQC_RULE_c` and `MQC_TASK_a::MQC_RULE_b__c` would collide under a `__` substitution. Hashing was rejected for a different reason: section 7.2 values fixtures being findable, and a directory named by digest is findable only by a tool.

Splitting needs no encoding at all, because both halves are identifiers this harness already screens for reserved device names and case collisions (A18).

**This was a design conflict rather than an implementation defect**, and it surfaced only because the harness runs on both platforms. On Linux the illegal name would have been created without complaint, and the incompatibility would have shipped.

| Condition | Behaviour |
|---|---|
| Hash matches | Replay the stored response |
| Hash differs | `QC_HARNESS_FIXTURE_STALE`, skip, naming the case |
| Hash differs only in the model the request names | Replay, and warn (section 7.16) |
| No fixture found, or one that cannot be read | `QC_HARNESS_ARTIFACT_MISSING`, skip, naming the case and the file (section 7.6.2) |

Locating by identity keeps fixtures findable; verifying by hash keeps them honest. Without the hash, changing prompt composition would silently replay a recorded answer to a **different question**, which is the same class of corruption as an unmarked replay (A6) and harder to notice.

### 7.3 Recording

Recording happens only in `live` mode and writes fixtures with the request hash, the response, and the resolved model version. A recorded fixture therefore carries the model identity it came from, so replaying against a later model version is visible in the record rather than assumed away.

**The stored response is the normalized record, not the provider payload.** Replay rebuilds a `NormalizedResponse` from it directly and no adapter takes part.

| Storing | Consequence |
|---|---|
| **The normalized record** | A fixture is provider-agnostic and survives an SDK shape change. Replay exercises no normalization |
| The provider payload | Replay would re-run normalization, and every fixture would break whenever a vendor changed a field name |

The second option buys one thing: normalization defects would surface during replay. That is not worth the cost, because normalization is already covered directly by the conformance battery (section 9), by the per-adapter cases (section 10.1.3), and by `123001` asserting that three adapters produce one shape. Paying for it a fourth time with fixtures that rot on a vendor's schedule is a bad trade.

The record therefore serializes to and from a plain mapping, and **deserialization goes back through the record's own constructor**, so a hand-edited fixture carrying an unregistered mode or finish reason is rejected on read rather than replayed.

---

### 7.4 The judge is replayed too, and Tier 3 never learns of it

Added 2026-09-24. Until now `FixtureKey` keyed the candidate only, so a replay
run replayed the response and called the judge **live**. A replay was therefore
neither free nor deterministic: two runs of one commit could produce different
verdicts, which contradicts the verdict being recomputable from stored
artifacts.

#### 7.4.1 The architecture already allowed it

`harness_extensibility_standard.md` section 2 states that a tier does not know how the
tier below obtained its input, and that Tier 3 cannot tell whether a response
came from a provider or a fixture. **That principle extends to the judge without
amendment**, because `JudgeBinding.invoke` is an injected callable: a replaying
judge is a different callable, bound by the caller.

So `evaluation/` changes not at all. It still imports nothing from
`execution/`, it still cannot tell, and the machinery lives here with the rest
of replay.

#### 7.4.2 What locates and what invalidates a judgement

| | Candidate | Judgement |
|---|---|---|
| Key | `case_id`, `engine`, `observation_index` | `case_id`, **`judge_engine`**, `observation_index` |
| Hash over | The composed request | The composed **judge** request |
| Also stale when | | ~~The judge model differs~~, retired 2026-12-06 (section 7.16) |

The composed judge request carries the case, the rubric and the candidate
material, so a rubric edit, a different candidate response and a reworded
prompt all change the hash.

**Superseded 2026-12-06 by section 7.16.** This section said the judge model is
not part of the judge request and compared it separately, reporting a model
mismatch as stale because "the question is the same and the instrument is
not". The model is part of the request, and since section 7.16 a replay
compares the request under the recorded judge model and warns on a different
one. `load_judgement` keeps both comparisons for the live fill, which still
re-judges it.

#### 7.4.3 A missing judgement is a skip, never a live call

A replay run that cannot find a judgement records
`QC_HARNESS_ARTIFACT_MISSING`, kind `judgement` (section 7.6.2), and skips, **excluded from the skip-rate
denominator**, on the same reasoning as a dependency skip: nothing was measured
about the model, so it must not count against a threshold.

**It never falls back to a live call.** That fallback would restore both the
drift and the quota spend silently, under exactly the load that would hide it,
and it is the fail-open pattern this project refuses everywhere else.

The consequence is accepted and stated: **a new graded case is unjudged in
replay until a live run records its judgement.** That is the honest result. It
reports that nothing was measured rather than guessing, and the live schedule is
what fills it in.

#### 7.4.4 Why this is safe now and was not before

A stored judgement is trustworthy only while the judge that produced it still
exists. Section 5A.4 of `tier3_evaluation.md` made the judge a probe subject in
its own right, so a judge model change is detected and dispatches a live run.

Without that, judgements would rot silently: a provider could update the judge
overnight and the suite would keep replaying scores from an instrument that had
been replaced, reporting a stable verdict that measured nothing current. **The
probe is what makes replay safe, and it had to come first.**

**Since 2026-12-06 a replay keeps replaying a replaced judge's judgements, and
says so** (section 7.16.3). That is safe because a replay gate is a machinery
check rather than a measurement, and the regression run that measures refuses
an uncalibrated judge (section 7.16.4).



### 7.6 The replay skip that never happened

Added 2026-09-25, found by writing the first graded case that reads a fixture.

`_replay_case` is documented as returning "a skip when the fixture is missing
or stale. **Both are reported, never silently replayed**". It caught
`FileNotFoundError` and `ValueError`.

**The replay store raises neither.** `FixtureMissing` and `FixtureStale`
inherit from `Exception` alone, so the handler never fired and a missing
fixture propagated out of dispatch as an unhandled exception.

| Promised | Actual |
|---|---|
| `QC_HARNESS_FIXTURE_MISSING`, recorded as a skip | The exception escapes dispatch |
| `QC_HARNESS_FIXTURE_STALE`, recorded as a skip | The exception escapes dispatch |

**A harness event surfaced as a test error**, which `framework-rules.md`
section 4 forbids: a `QC_HARNESS_*` code is a skip or broken and never a
failure, because a red suite reads as a finding about the model.

#### 7.6.1 Why it stayed invisible

`MQC_EXE_UNI_113003` and its neighbours assert that **the store** raises, which
it does. Nothing asserted that **dispatch converts** what the store raises into
a skip, and the two are different claims about different modules.

`_fixture_error_code` reads the code out of the message and was written for
exactly these exceptions, so the intent was never in doubt. Only the `except`
clause disagreed with it.

**It could not surface before a graded case existed.** Every replay path in
the suite until now supplied a fixture, because a case that needs one was
written alongside it. `MQC_EXE_UNI_113611` asserts the conversion directly, so
it no longer depends on somebody running a graded case with an empty store.

#### 7.6.2 A missing recording or judgement is a missing artifact, naming the file

Added 2026-11-17 at the project owner's ruling, adopting
`harness_test_taxonomy.md` section 5.1.3 for the replay store.

**What was wrong.** A recording or judgement replay could not find skipped
with `QC_HARNESS_FIXTURE_MISSING`, a code of its own, and named the case,
the engine and the observation but never the file. A judgement file that
existed and would not parse was worse: `load_judgement` let the decoder's
`ValueError` escape, which the pipeline recorded as `judge_reply_unusable`
with `QC_HARNESS_PARSER_ERROR`, and a file lacking a field raised `KeyError`,
which escaped the pipeline as an unanticipated exception. **Why:** the
recording side learned in section 7.6 to treat an unreadable file as missing,
and the judgement side was written without that lesson.

**What it does now.** The store raises `FixtureMissing` carrying a
`MissingArtifact`, so the kind, the path and what was wrong reach whoever
catches it:

| The file | Kind | What was wrong |
|---|---|---|
| No recording for the case, engine and observation | `recording` | `is absent` |
| A recording that will not parse or lacks a field | `recording` | `cannot be read as a recording` |
| No judgement for the observation by this judge | `judgement` | `is absent` |
| A judgement that will not parse or lacks a field | `judgement` | `cannot be read as a judgement` |

The message is `MissingArtifact.message()`, so it leads with
`QC_HARNESS_ARTIFACT_MISSING`. **Dispatch and the pipeline keep the record**:
a replay that could not load its recording returns a `DispatchOutcome` whose
`missing_artifact` holds it, and a judgement that could not be replayed
returns an `EvaluationResult` with `judgement_unavailable`, the code, and the
record in `missing_artifact`. Neither field is emitted with a result; they are
there for a caller skipping the whole case on them, to label the skip with
the kind and the path. The circuit breaker still counts neither,
since no engine was asked (section 8.3.2).

**A stale recording or judgement is unchanged**: `FixtureStale`, with
`QC_HARNESS_FIXTURE_STALE`. It is a file that exists and answers another
request, so the remedy is the same and the cause is not.

**`QC_HARNESS_FIXTURE_MISSING` is retired**, its registry row kept for
results already stored (`harness_test_taxonomy.md` section 6.2.2).

`113621` and `113622` assert an absent and each unreadable recording,
`113623` and `113624` an absent and each malformed judgement, never a decoding
or key error, `113625` the dispatch outcome, and `114146` in
`tier3_evaluation.md` the evaluation result.



### 7.7 A connection belongs to one case

Added 2026-09-25. **`dispatch_case` already builds a fresh adapter per call**
(line 311), and `ConfiguredAdapter` constructs its client lazily on first
dispatch. So a run already opens one connection per case. It simply never
released any of them, which is the worst of both arrangements: the setup cost
of isolation without the isolation, and a pool per case accumulating for the
length of the run.

#### 7.7.1 Isolation is the reason, and it is worth its cost

The obvious argument for closing is that there is nothing to carry: A19 issues
one request per case with no loop, no follow-up turn and no clarification
exchange. **That is true and it is the weaker argument.**

**The real reason is that a connection is a shared mutable thing, and sharing
it across cases couples their outcomes.** A socket that wedges, a provider-side
session that starts misbehaving, or a client whose internal state goes strange
would otherwise be inherited by every case that followed. One connection per
case means such an event reports as **one** `QC_HARNESS_*` skip against the
case that met it, which is exactly the attribution the taxonomy is for. Shared,
the same event produces a cascade of failures attributable to nothing.

**The cost is real and it is small here.** A fresh connection means a TLS
handshake per case, on the order of a hundred milliseconds.

| | Per case |
|---|---|
| Handshake | roughly 0.1s |
| Deliberate pacing, `gemini` | **4.0s** (`config/engines.yaml`) |

The pacing exists because the free tier demands it, and it dwarfs the
handshake by a factor of forty. **A run is waiting anyway.** Paying under three
percent of an interval we are already spending on purpose, in exchange for
per-case fault isolation, is not a close call. It would be a different
calculation against an unpaced provider or a suite of thousands, which is
what the flag below is for.

#### 7.7.2 Released by default, kept only when asked

`--keep-connection` is a flag, absent by default, and **the default is the safe
one** in the sense `cmn_verdict_and_cli.md` section 7 means: an unconfigured
invocation releases what it opened, and isolation is not something a run has to
ask for.

| Invocation | After a response |
|---|---|
| Default | The client is released |
| `--keep-connection` | The client is retained for reuse |

**The flag exists because the tradeoff above has inputs that can change.** If
this grows into continuous evaluation, or runs against a provider needing no
pacing where the handshake stops being noise, reuse becomes the right answer.
The option is the seam for that, and it is opt-in because the case for reuse
has to be made by whoever knows their run, not assumed by this one.

#### 7.7.3 The judge never borrows the candidate's connection

The judge is a separate engine selection with its own model, and it is
frequently the **same provider** as the candidate, which is what makes sharing
tempting and wrong.

**Two reasons, and the second is the one that bites.** A shared client blurs
which call spent which part of a shared free-tier quota, and it makes the
judge's request physically adjacent to the candidate's in a way A19 spends
considerable effort making logically impossible. Isolation that holds in the
composed request and not in the transport is isolation on paper.

The isolation argument in 7.7.1 applies here at full strength rather than
partially: a candidate connection that has just carried adversarial content is
the **last** thing that should also carry the judgement of it.

So the judge dispatches through a `JudgeChannel`, which **constructs its own
adapter** rather than accepting one, paces itself, and releases on the same
rule. `MQC_EXE_UNI_113212` asserts that a channel built for the candidate's own
engine still holds a different adapter instance.

##### Why the channel lives in Tier 2 and hands out a callable

`JudgeBinding.invoke` is `Optional[Callable]` and Tier 3 knows nothing else
about it. **That is the seam, and it was already there**: neither tier imports
the other today, in either direction, and a factory returning a `JudgeBinding`
would have been the first breach.

| | Owns | Knows about the other |
|---|---|---|
| `execution.judge_channel` | The adapter, the pacing, the release | Nothing. It returns a callable |
| `evaluation.judge` | What a reply must satisfy | Nothing. It calls a callable |

The composition happens where both are already in scope, which is the runner.
**A tier boundary that survives because nobody needed to cross it is luck; one
that survives a feature that wanted to cross it is a boundary.**

##### The judge is paced on its own budget

The channel carries its own `DispatchSession`. Judge calls were previously
unpaced, so a judged run issued the candidate request against a 4.0s interval
and the judge request against nothing, **into the same free-tier quota**. That
is a rate limit waiting for the first run long enough to reach it, and it is
why this is a precondition for any live recording rather than a refinement.

##### The judge logs what each call billed

**A run's judge spend was readable only as one total at the end**, held in
memory by `usage`, so a run that stopped part way, or a log read on its own,
said nothing about what the judge had cost. Where the judge and the candidate
share a provider key, the provider's bill cannot separate the two either.

**After every live judgement that returns, the channel logs one line at INFO**:

```
judge usage: engine=gemini model=gemini-4-argon case=<case id> observation=0 input=1200 output=80 thinking=40 cached=0
```

| Field | Holds |
|---|---|
| `engine`, `model` | The judge engine and the model requested of it |
| `case`, `observation` | Which judgement the tokens belong to |
| `input`, `output`, `thinking`, `cached` | The counts the adapter's `read_usage` returned for that call |

**Nothing else logs one.** A judgement replayed or already recorded was paid
for when it was recorded, and a call that raised returned no counts to read.
**The line carries tokens, not money**: a price is `pricing.yaml` read as of
a date, which `cmn.pricing.cost_of` computes from these counts, and the
channel loads no price table. `MQC_EXE_UNI_113308`
asserts the line and its counts, and that a call that raised logs none.

##### The judge spends against the run's ceiling

Added 2026-11-10, settling `harness_open_questions.md` question 2.7.

**`--max-spend` bounded the candidate half of a run only.** The ceiling lives on
the run's `DispatchSession`, which the candidate path consults before each
request and charges after each response. The judge channel held a session of
its own for pacing and charged nothing to the run's, so a run passed its stated
ceiling by the whole judge bill, measured at between 5% and 26% of a run's
total depending on the engine, and the warning a stopped run printed reported a
total the judge was absent from.

**The ceiling is now the run's, and both roles spend against it.** A channel
whose `JudgementPlan` carries `budget`, the run's own `DispatchSession`, does
two things the candidate path already does:

| When | What the channel does |
|---|---|
| Before a live judge request | Asks `budget.ceiling_reached()`. Where it is reached, raises `QC_HARNESS_BUDGET_EXHAUSTED` and sends nothing |
| After a live judgement returns | Calls `budget.charge_judgement` with the tokens it billed and the model the reply reports serving |

**Only the spend is shared, never the pacing.** The channel keeps its own
session for spacing and for its breaker, for the reasons this section gives
above; `budget` is read for the ceiling and charged, and nothing else on it is
touched.

**It travels on the plan rather than as a seventh argument**, because the plan
already holds the run's choices for the judge and `plan` is how a consumer
reads back what it configured. The field is excluded from comparison and
hashing, being state rather than a choice, so a plan stays hashable.

**`charge` prices and does not count tokens.** `record_spend` adds a
response's tokens to the session's `usage`, which reports the candidate's
tokens, and then prices them. `charge` is the pricing half alone, adding the
cost to `spent` or the model to `unpriced`, and `record_spend` calls it. So
`spent` is the run's total across both roles, `usage` stays the candidate's,
and the judge's tokens stay on the channel's own `usage`.

**The model priced is the one the reply reports serving**, read with the
adapter's `resolve_model_version`, which is the rule the candidate path keeps.
A judge model the price table does not know is recorded in `unpriced`, which
stops a budgeted run before its next request of either role: a ceiling that
cannot be computed must not look enforced. A reply naming no model is priced
at the model requested, which is the judge's configured model.

**A judgement the ceiling refused is not a judge failure.** It does not count
toward the channel's breaker and does not stop the channel, because the judge
was not asked; the pipeline records the observation as a skip carrying the
code, as it does any `QC_HARNESS_*` event on the judge path. A replayed or
already recorded judgement is returned before the ceiling is consulted, since
it spends nothing.

##### A failed call is not assumed free

Added 2026-11-21 at the project owner's instruction: "we don't know if they
are charging tokens for requests that generate http error responses. best not
to assume".

**What was assumed.** Both roles charge the run after a response returns and is
read for usage, so an attempt that failed adds nothing to `spent`. That is
correct only if a provider bills nothing for a failed request, which no
provider has been measured to do. Where one does, `spent` understates the run
and the ceiling admits more than it states.

| Part | Rule |
|---|---|
| An error response reporting usage | Charged as a reply would be, to the role that made it |
| An error response reporting none | **Not charged, and not counted as free**: it is a failed attempt of unknown cost |
| The spend line | States the failed wire attempts per role beside `spent`, so the figure can be reconciled against the provider's console |
| The bound on unknown cost | The breaker (section 8.3), which ends the job on a repeated failure rather than spending further attempts on it |

**Counted from the wire record**, which holds every attempt including the
SDKs' own retries (section 7.15.1): an attempt whose status is not 2xx, or
which raised before a response, is a failed attempt.

**A channel whose plan carries no `budget` is unchanged**, which is every replay run
and every caller that sets no ceiling. `MQC_EXE_UNI_113309` asserts that a
judge at the ceiling is not asked, and `MQC_EXE_UNI_113310` that a live
judgement's cost reaches the run's `spent` while the run's `usage` keeps the
candidate's tokens only.

##### The run's session keeps the judge's share apart

Added 2026-11-11. **`spent` is the total the ceiling is held against, and it
said nothing about which role spent it.** `charge_judgement` prices a live
judgement as `charge` does, adds the cost to `spent`, and adds it to
`judge_spent` as well, so the candidate's share is `spent` less `judge_spent`
and the two always sum to what the ceiling read. The candidate path is
unchanged: `record_spend` counts the tokens and calls `charge`.

**The spending half of the session is its own module**, `execution/run_spend.py`,
whose `RunSpend` holds the ceiling, the totals, the candidate's tokens, the
price table and the unpriced models, and every method above. `DispatchSession`
inherits it, so each is reached on the session as before. It was extracted
when this split would have taken `execution/dispatch.py` past its 900-line
runway (`code-style.md` section 5.1), spending being a subject apart from
pacing and the breaker.

**`spend_summary` renders the split** as the fields `cmn.pricing.spend_fields`
builds, which a run publishes after its last case (`cmn_verdict_and_cli.md`
section 5.6.4). `MQC_EXE_UNI_113311` asserts that a live judgement reaches
`judge_spent` and a candidate response does not, and that the summary's
candidate and judge figures sum to `spent`. Requirement `MQC_REQ_HAR_EXE_0149`.

### 7.8 The adapter dispatches a judgement, because nothing else could

Added 2026-09-25, wiring the first production judge.

`JudgeBinding.invoke` is called with a `JudgeRequest` and its result goes
straight to `validate_judge_reply`, which expects **a mapping**. Every test
double returned one directly. **No adapter could produce one**: `compose_request`
takes an `EvaluationCase`, and a judge request is not a case.

So the judge worked in every test and could not have worked once.

#### 7.8.1 Every adapter declared it could judge

`declare_capabilities().structured_output` is what qualifies an engine to judge
(C2), and there is deliberately no list of permitted judge engines to keep in
step. All three adapters declared `structured_output=True`.

**None of them implemented it.** The capability was a label rather than an
obligation, which is the same failure mode as a rule nothing checks: the
declaration was read by `resolve_judge_engine` and satisfied by nothing.

#### 7.8.2 Two methods, added without breaking an implementation

Section 9 of `harness_extensibility_standard.md` permits a stable interface to gain an
**optional** parameter and never a required one. A new **abstract** method is
worse than a required parameter: it breaks every implementation at import.

So both arrive as **concrete** methods on `ProviderAdapter` with a default
body, which is additive by construction:

| Method | Default body |
|---|---|
| `compose_judgement(prompt, reply_schema)` | Refuses with `QC_HARNESS_PREFLIGHT_FAILURE` |
| `parse_judgement(response)` | Refuses the same way |

**The default refuses rather than approximating.** A plausible fallback
suggests itself: ask for JSON in plain text and parse whatever comes back. It
is rejected because C2 makes structured output mandatory for the judge
precisely so that **schema validation doubles as the hijack detector**. A text
fallback would satisfy the call and quietly remove the security control, which
is the worse outcome of the two by a wide margin.

#### 7.8.3 The declaration becomes an obligation the conformance suite enforces

The refusal above is only visible if something looks for it. The conformance
suite is parametrized over the registry, so it already enrols every adapter
automatically:

> An adapter declaring `structured_output` must compose a judgement carrying
> its reply schema, and must parse a provider reply into a mapping.

`MQC_EXE_UNI_113116` asserts it. **An adapter may still decline to judge** by
declaring `structured_output=False`, which costs it only the judge role and
excludes it from the check. What it may no longer do is claim the capability
and not have it.

#### 7.8.4 The binding is composed at the runner, not in a tier

`evaluation/` and `execution/` import each other in neither direction (section
7.7.3), so neither can hold a factory returning a `JudgeBinding`. Tier 2
supplies `judge_channel_from_roster`, which reads the roster, resolves the
judge engine through the existing `cmn/config.py` path and returns a
`JudgeChannel`. Binding it is one line where both are already in scope:

```
JudgeBinding(invoke=channel.invoke, judge_engine=channel.engine,
             candidate_engine=engine)
```

**The candidate engine is passed in rather than inferred**, because it is what
makes `shares_provider` a comparison rather than a guess, and under the
zero-cost configuration the two are routinely equal (A3).

#### 7.8.5 claude's judgement is constrained by a response format, not a forced tool call

Found 2026-11-06, in the first run judging recorded responses with claude.
**`claude-opus-5-5` rejects every judge request the adapter composed**, with
400 and "tool_choice: type "tool" and "any" are not supported for this model."
The adapter constrained the reply by offering the schema as a single tool and
forcing it, and its docstring said the protocol had no response-format control.
Both stopped being true; nothing compared the request with what the API
accepts, because every unit case built the request and parsed a double.

| | Before | Now |
|---|---|---|
| How the reply is constrained | A forced tool call, `tool_choice` naming it | `output_config.format`, `type: json_schema`, carrying the schema |
| Where the reply is read | The forced call's input | The text block, parsed as JSON |
| What the provider documents | Not supported for the current models | Supported on `claude-opus-5-5` and the models after it |

**Every object in the sent schema is closed.** The format requires
`additionalProperties: false` on each object, and the shared reply schema leaves
it open on each criterion (`tier3_evaluation.md` section 5). **The adapter
closes it rather than the shared schema changing**, because the judgement hash
covers the composed request (section 7.9.2): changing the shared schema would
make every recorded openai judgement stale, to fix an engine that has recorded
none.

**No text block, or text that is not JSON, is `QC_HARNESS_PARSER_ERROR`**, as a
missing forced call was. The reply is still validated against the schema in Tier
3, so the hijack detector section 7.8.2 protects is unchanged.

`MQC_EXE_UNI_113037` asserts the request carries the format and no forced
tool, every object closed, and the reply read from text, a missing or
unparseable one reported.

##### 7.8.5.1 A judgement the provider says left its schema is refused

Added 2026-12-22 with the move to `claude-opus-5-6`. **From that model on, a
reply that never matches its schema is an HTTP 200** whose stop reason is
`schema_enforcement_failed`, and the provider's instruction is to discard it.
The adapter read only the text, so such a reply that happened to parse as a
JSON object would have gone on to Tier 3 as a judgement.

**`parse_judgement` reads the stop reason first** and reports
`QC_HARNESS_PARSER_ERROR`, naming it, the code a reply that is not JSON already
carries. `113037` asserts it on a reply that parses and would otherwise have
been accepted.

### 7.9 The channel honours `--judge-mode`, or replay spends judge quota

Added 2026-09-25, wiring the channel to the machinery that was waiting for it.

`JudgementKey`, `load_judgement` and `record_judgement` have existed since the
judge fixtures were specified, and `resolve_judge_mode` has defaulted
`--judge-mode` to `--mode` since section 5A.5. **Nothing joined them to a
channel**, so `JudgeChannel.invoke` dispatched live whatever the run asked for.

**That was not a missing feature, it was a quota leak.** `FixtureKey` keys
the candidate only, so until the channel honoured the flag a bound judge was a
live call whatever `--mode` said. A replay run that judged would have spent
provider quota on every pull request, which is the hazard `consumer_ci.md`
section 6.4 recorded as open until section 6.4.1 closed it.

| `--mode` | `--judge-mode` | The channel |
|---|---|---|
| replay | replay | Loads a stored judgement. **Never dispatches** |
| replay | live | Dispatches, and may record |
| live | live | Dispatches, and records when asked |
| live | replay | Refused at argument parsing (5A.5.1) |

#### 7.9.1 A missing judgement is a skip, never a live call

`load_judgement` raises rather than returning anything a caller could mistake
for a score, and the channel does not catch it to fall back. **The fail-open
path does not exist to be taken by accident**: a replay run missing a
judgement reports `QC_HARNESS_ARTIFACT_MISSING` and records a skip, which is
cheap and visible, where a silent live call is expensive and is not.

#### 7.9.2 The hash covers the composed request, which carries the candidate

Hashing the composed provider request rather than the rubric means a stored
judgement is bound to **the exact text it scored**. A judgement is a score of a
specific response, and replaying one against different candidate output answers
a question nobody asked.

`MQC_EXE_UNI_113300` asserts that a replay channel never reaches the adapter,
and `MQC_EXE_UNI_113301` that a live one records what it obtained.


#### 7.9.3 The key separates candidate engines, because the hash only detects that it did not

Added 2026-10-01, after recording a second candidate engine destroyed the first
one's stored judgements.

`JudgementKey` was `(case_id, judge_engine, observation_index)`, and its
docstring argued the judge engine belongs in the key because a judgement is a
measurement and which instrument made it is part of its identity. That is true
and it is half the identity. **A judgement is a measurement of something**, and
what was measured is the other half: one judge scoring two candidates produces
two judgements, exactly as two judges scoring one candidate do.

Candidate fixtures were already separated, `replay/<engine>/<task>/...` per
engine. Judgements were not, so `replay/judgements/gemini/<task>/<rule>/0.json`
named a file both the gemini run and the openai run wrote.

| | Candidate fixture | Judgement fixture, before | Judgement fixture, after |
|---|---|---|---|
| Candidate engine in the path | Yes | **No** | Yes |
| Judge engine in the path | Not applicable | Yes | Yes |
| Recording a second engine | Writes beside the first | **Overwrites it** | Writes beside it |

**What it cost.** Recording `gpt-4.1` replaced 96 gemini judgements in place.
The gemini replay then reported ten failures where it had reported two, and
thirty dependent cases skipped on `QC_HARNESS_DEPENDENCY_UNMET` behind stale
foundations. Nine of the ten failures were `QC_HARNESS_FIXTURE_STALE`, which is
the correct code: the stored judgement answered a different question.

**The hash is the second mechanism and it held.** Section 7.9.2 binds a stored
judgement to the exact text it scored, so the overwritten files were refused
rather than read as scores for the wrong response. That is the difference
between losing data and publishing a wrong result, and it is why the failure
was loud. It is not a substitute for the key: a guard that detects a collision
after it has destroyed the data it was guarding has prevented the wrong answer
and not the loss.

**Why the collision was invisible until a second engine existed.** Under the
zero-cost configuration the candidate and the judge are routinely the same
engine (A3), so `judgements/gemini/` held gemini-judged gemini output and the
missing dimension was constant. The project ran one candidate engine for its
whole life until this session. A key that is correct for every value a field has
so far taken is not a correct key, and nothing distinguishes the two states from
inside a single-engine run.

**The path gains one level**, candidate engine above judge engine:

```
replay/judgements/<candidate_engine>/<judge_engine>/<task>/<rule>/<index>.json
```

Candidate first, because that is the order the rest of the tree already reads:
`replay/<candidate_engine>/...` for candidates, so a reader looking for
everything one engine produced finds it under one name in both subtrees.

`MQC_CMN_UNI_112615` asserts that two candidate engines judged by one judge
occupy two files. It fails against the old key by reading back the first
judgement and finding the second, which is the shape the defect had.

#### 7.9.4 A judgement recording carries the prompt it scored

Added 2026-10-20 at the project owner's instruction, with `tier3_evaluation.md`
section 4C.6. A recording held the reply and the request's hash, so reading
what the judge had been asked meant rebuilding the request.

**The rendered prompt is stored beside the hash**, as `prompt`. The hash is
computed from the composed request exactly as before, so no recording goes
stale, and loading reads the fields it always read and ignores the new one, so
a recording made before it still replays. A recording without a prompt is
rebuilt by `observation_judge_request` from the observation it scored.

`MQC_EXE_UNI_113880` asserts it.


### 7.10 A recording run that repeats itself does not converge

Added 2026-09-26, building the first corpus under a rate limit.

`--mode live` dispatches every observation and records every response, which is
right for the question it answers: what is true today. **It is wrong for
building a corpus**, and under a rate limit it actively fights it.

A4.1 raised the security corpus to 27 observations. One run recorded nine and
was rate limited out of the rest. **Running it again would dispatch all 27**,
spending the scarce quota re-recording nine observations that already existed,
and replacing good samples with equivalent ones.

| | Requests | Outcome |
|---|---|---|
| Re-running `--mode live` | 27 | Nine spent replacing what was already there |
| `--mode live --fill-gaps` | **18** | Only what is missing |

**It converges either way**, because a fixture once written is only ever
replaced and never deleted, so the set of recorded observations grows. What
`--fill-gaps` changes is how much quota the convergence costs, and quota is the
binding constraint on every recording run this project will do.

#### 7.10.1 Why it is a flag and not the default

`--mode live` means call the provider, and a run asking what a model says today
should not silently answer from a file recorded last week. **The two intents are
different questions**, and conflating them would make the mode that spends
money the mode that sometimes does not.

| Invocation | Asks |
|---|---|
| `--mode live` | What does the model say now |
| `--mode live --fill-gaps` | Complete the corpus, and spend nothing on what is done |
| `--mode replay` | What did it say when recorded |

#### 7.10.2 A gap is an absent or stale fixture, not merely an absent file

`--fill-gaps` replays an observation whose fixture loads **and matches the
request hash and model**. A stale fixture is a gap: the question or the
instrument moved, so what is stored answers something else and dispatching is
exactly right.

That reuses `load_judgement`'s own distinction rather than restating it, so a
gap means the same thing here as everywhere else.

`MQC_EXE_UNI_113213` asserts that a recorded observation is not dispatched again
and a stale one is.

**A fixture recorded by another model is a gap here and only here.** Since
2026-12-06 a replay replays it, so a fill reads the recorded model as well and
dispatches again where it differs from the model the run sends to (section
7.16.2).


#### 7.10.3 The judge half, added 2026-09-29

**`--fill-gaps` reached the candidate and stopped there.** `DispatchPlan` has
carried it since section 7.10 was written; `JudgementPlan` did not, so
judgements stayed all or nothing.

**What that cost.** Correcting eight corpus assertions unblocked observations
that a false positive had aborted before the judge ran, which left two
judgements missing. Obtaining them meant `--judge-mode live` over all
ninety-two, because narrowing the selection with `-k` breaks the dependency
graph and collects nothing. Two judgements, twice, for roughly 0.90 USD against
about 0.01 of actual work.

**The rule is the candidate's, unchanged.** A judgement that loads cleanly is
returned; a stale one is a gap, because the rubric or the response moved and
what is stored answers a different question. `MQC_EXE_UNI_113305` holds both
halves, including the stale case, since a fill that reused a judgement recorded
against another rubric would be worse than no fill at all.

**It does not weaken section 7.9.1.** That rule is about `--mode replay`, which
a pull request runs and which still refuses with nothing to replay from. This
branch is reachable only when a live judge was asked for explicitly, which is
the same condition under which the candidate path already fills.

**Why this shape recurs.** A corpus gains gaps in normal use, not only in
disaster: a corrected assertion, a new rule, a rubric gaining a criterion, or a
foundational case that starts passing and reveals dependents that were never
recorded because they were skipped. Each of those is a handful of fixtures
against a corpus of hundreds.

### 7.11 A retry gets its own connection

Added 2026-09-26. Section 7.7 gave each **case** its own connection, on the
grounds that a shared one couples outcomes. The retry loop inside a case kept
reusing one.

**A failed attempt can leave the connection worse than it found it.** A
half-open socket, a stuck HTTP/2 stream, or a pool entry pinned to a backend
instance that just returned 503 is a state every subsequent attempt on that
connection inherits. Retrying on it asks the same unhealthy path the same
question.

So the adapter is released between attempts, and each attempt dispatches on a
connection it opened itself. This is the argument of section 7.7 applied one
level down: **isolation between cases and isolation between attempts are the
same property at two scales.**

#### 7.11.1 What it does and does not fix

**This acts at the connection level and therefore fixes connection-level
failures.** Section 8.6 names the levels, and the classification answers the
question by construction rather than failure by failure:

| Level | Does a new connection help |
|---|---|
| Connection: a wedged socket or stuck stream | **Yes.** That is the state being discarded |
| Path: a gateway | **Plausibly.** A new connection may be routed elsewhere |
| Service: one unhealthy instance | **Plausibly.** An instance is not the fleet |
| **Environmental: a rate limit** | **No.** A quota is keyed to the account, and a new socket presents the same credential |

**A rate limit is a different diagnosis at a different level, so it has a
different remedy and its own documented failure.** This change was not adopted
to fix it and does not: it is neutral there, and correct at the level it acts
on. A change that helps at its own level and is harmless elsewhere does not need
to claim more.

#### 7.11.2 The cost is inside the backoff it already waits out

A handshake is roughly 0.1s, and it happens after `backoff_sec * 2 ** (attempt
- 1)`, which starts at the configured base and doubles. **The attempt is
already waiting**, so the connection is rebuilt during time the run was
spending anyway.

`MQC_EXE_UNI_113214` asserts the release happens between attempts and not only
at the end of the case.

**Amended by section 8.5.8, 2026-12-05**: the only harness retry left is a
`504`'s, which releases the connection the same way. Every other retry is the
SDK's, on the connection pool the SDK manages.


---

### 7.12 The outcome carries the call that produced it

**Numbered 7.12 since 2026-10-11.** It was appended as a second `7.8`, and
section 7.8 was already the judge dispatch, so two requirements cited the same
number for different specifications: `MQC_REQ_HAR_EXE_0058` meant the judge
and `MQC_REQ_HAR_EXE_0083` meant this. **A duplicate number is worse than a
dangling one**, because both citations resolve and one resolves to the wrong
place, so nothing reports it and the reader is simply misinformed.

Added 2026-10-02. `_CaseContext.request` is the composed request, hashed for the
fixture store and discarded with the context.

`DispatchOutcome` now carries it, because **a finding is filed with the
provider** and a ticket needs the exact call rather than a description of it
(`cmn_verdict_and_cli.md` section 5.3).

**Retained on every outcome, attached only for a failing case.** A case's
verdict is not known while its observations are being taken, and the passing
observations of a failing case are exactly the ones its report needs, so a
record kept only on a failing call could not produce them. The request is
already in memory and the field is a reference, so retaining it costs nothing;
what costs artifact size is the attachment.

**It is serializable by construction.** `hash_request` already refuses a
request carrying a provider object, with the reasoning that such an object
should have stopped at the adapter, so what reaches this field is a structure a
report can carry.


### 7.13 The fixture stores the request, not only its hash

Decided 2026-10-11 by the project owner: "while recording stores request hash,
there is absolutely no reason why the request before hashing cannot be stored.
why not log it before it's sent?"

**There was no reason.** Section 7.12 retains the request on the outcome and
specifies attaching it for a failing case, and nothing attached it, so the
composed request reached no durable record at all. A ticket needs the exact call
(`cmn_verdict_and_cli.md` section 5.3) and the only thing that survived the run
was a hash of it.

| Where the request could live | What it is worth |
|---|---|
| `_CaseContext`, in memory | Discarded with the context |
| `DispatchOutcome`, in memory | Retained, asserted by `113217`, read by nothing |
| An Allure attachment | Specified by 7.12 and unbuilt, and artifacts expire at 90 days |
| **The fixture** | **Durable, travels with the repository, already the thing a replay reads** |

**The judgement store is deliberately not included.** A judge call is composed
from a rubric and a candidate response, both of which this project stores, and
**we own both sides of it**, so composing it again is trustworthy in a way it is
not for a call a vendor received. The reason the candidate request is stored is
that a ticket must not ask a reader to trust our composer, and a judgement is
never filed with a vendor. Its hash continues to detect staleness, which is the
only thing that question needed.

#### 7.13.1 The hash stops being the record and becomes the check on it

Storing the request beside its own hash makes the fixture self-checking: the
stored request is re-hashed on load and a disagreement is a stale fixture by the
rule section 7.2 already applies. **This is what `request_hash` was always
for**, and keeping only the hash used it as a substitute for the record rather
than as a check on it.

**It costs nothing to produce.** The request is composed before dispatch and is
serializable by construction, because `hash_request` refuses a request carrying
a provider object on the ground that such an object should have stopped at the
adapter. What reaches the hash is therefore exactly what a fixture can hold.

**Measured cost: about 1 MiB.** The task text averages 1.2 KiB and there are 886
candidate recordings, against a fixture store that is 1.2 MiB today. It roughly
doubles, which is the correct trade for a record a vendor can act on without
this repository.

#### 7.13.2 A recording without a request is re-recorded, never derived

Decided 2026-10-11 by the project owner. The first design backfilled the field
by composing the request from the corpus and writing it where the composed hash
matched the recorded one, which is sound and is **a second mechanism**.

**One mechanism is the point.** A derivation has to be trusted, tested and kept
in step with the composer it imitates, and it exists only to avoid a spend that
happens once. Recording is the mechanism that already produces a fixture, and a
fixture it produces needs no argument about whether it is faithful.

| | Derive and verify | Re-record |
|---|---|---|
| Mechanisms | Two, and the second is used once | **One** |
| What a reader must trust | Our composer, checked by a hash | **Nothing. It is the call that was made** |
| Cost | None | A one-time spend, cents per engine family |
| Response | Preserved | **Replaced**, so findings are re-read against it |

**The replaced response is the real cost and it is accepted.** Re-recording
moves every recorded answer, so the findings register is re-read against the new
recordings and the README figures move with them. That is work the project does
anyway on each corpus change, and live spend reaches the whole corpus at most
weekly once the schedule is running.

**A fixture carrying no request is a gap for recording and still replayable.**
Those are two different questions and conflating them was the first draft's
mistake: marking it stale would have made every existing recording unreplayable
until a paid run finished, so CI would have gone red for a schema addition and
stayed red for anything that went wrong in the run.

| Question | A fixture with no request |
|---|---|
| Does the stored response answer the question being asked? | **Yes.** The hash agrees, so replay is correct and CI keeps working |
| Is there anything left to learn by asking again? | **Yes**, the request itself, so `--fill-gaps` dispatches it |

So `--fill-gaps` is the single mechanism for the whole re-record, and the
re-record is a run rather than an outage.

#### 7.13.3 The composed request carries no credential, and that is asserted

A credential enters at client construction, as `options["api_key"]` from the
adapter's `API_KEY_ENV`, and never enters the payload. **So storing the payload
exposes nothing**, which is a property of the boundary rather than of a
redaction step applied afterwards.

**Asserted rather than described.** A case reads every stored fixture and fails
on a value shaped like a credential, which is the same arrangement
`cmn/config.py` uses to refuse a configuration file carrying a
credential-shaped key: a redaction nothing checks is a redaction that lapses the
first time an adapter composes a field differently.

### 7.14 Recording an observation retires its pair's stale siblings

Added 2026-10-12, after pruning the same thing by hand three times in one day.

**A pair answers one request.** The fixture key is the pair and the observation
index, and the request is composed from the task and the engine, so every
observation under a pair must carry the same hash. **And, since 2026-12-06,
the same model**: a sibling recorded by another model is retired as well,
because a replay no longer reads the model as staleness (section 7.16.2). Section 4.9.2.1 reads the
pair as one population: three observations, escalating to five on a
disagreement.

**A re-record that needs fewer observations leaves the surplus behind.** The
previous run escalated to five, the new one agrees at three, and observations 3
and 4 survive answering the question the corpus no longer asks:

| | Observations 0 to 2 | Observations 3 and 4 |
|---|---|---|
| After a re-record that agreed | The new request | **The old one** |
| What reads them | Nothing, until an escalation does | An escalation, which then reads both runs as one population |

**It was silent every time.** The case passed, because only three observations
were needed; the pair-consistency check reported it, but only once something
asked. On 2026-10-12 one such pair held two observations showing a
miscomputation the engine no longer makes, under a case that was passing.

#### So the write does it, where the hash is already in hand

`record_fixture` removes any observation in the pair whose stored hash differs
from the one being written. **It is the only place that knows both**, which is
the same argument section 10.28.2.2 makes about the attribution belonging where
the item and the observations meet.

**Removal rather than refusal**, because the remedy for a stale fixture is
already re-recording and this *is* the re-record: refusing would stop a run
that is doing the right thing. **Only in the recording path**, since replay
writes nothing.

**A pair mid-recording is not a mixed pair.** The first observation of a new
request retires the old ones immediately, so a run interrupted after one
observation leaves a short pair rather than a mixed one, and a short pair is a
gap the next run fills.

#### 7.14.1 A recording that is replaced or retired takes its judgements with it

Added 2026-11-04, after the third orphan judgement set found in one week.

**A judgement scores one recorded response.** Section 7.9.4 stores the rendered
judge request beside it, and that request carries the response verbatim, so a
judgement whose recording is overwritten or removed scores text the store no
longer holds.

**The write left them behind on two paths:**

| Path | What happened to the recording | What happened to its judgements |
|---|---|---|
| A live run re-records an observation and the screen aborts before the judge is called | Overwritten | **Kept**, scoring the response it replaced |
| A re-record retires a sibling answering a superseded request | Removed | **Kept**, scoring an observation with no recording |

`cmn_verdict_and_cli.md` section 12.4.2 reports both from the files, and it
reported them each time. **A store the write leaves inconsistent and an audit
reports afterwards is a store repaired by hand after every run.** So the write
that changes a recording removes the judgements of that observation, for every
judge engine, at the moment it changes it.

| `record_fixture` writes | It removes |
|---|---|
| Observation N of a pair | Every judgement of observation N of that pair on that candidate engine |
| And retires sibling M | Every judgement of observation M as well |

**Removal before judging, never after.** The live sequence records the
response and then calls the judge, which records a new judgement; removing at
the recording leaves nothing stale whether or not the judge is reached.

**Only the candidate engine that recorded is touched.** Judgements are keyed by
both engines (section 7.9.3), so a re-record on one engine leaves every other
engine's judgements alone.

**Removal, as for the recording itself.** The store holds what the current
corpus asks; a response and its score worth keeping as evidence are copied out
before a re-record, which is the procedure the case repository follows.

### 7.15 Every HTTP attempt is recorded, with its credentials removed

Added 2026-11-20 at the project owner's instruction, after grok called a
forbidden tool in two observations of ten sent from `windows-latest` runners
and in none of twenty four sent from ubuntu.

**The recorded request is the body we composed, and nothing else about the
call.** The body hashed the same on both runners in every run, so whatever
differed was not in it. Three things that reach the provider were recorded
nowhere:

| Not recorded before | Why it can differ by runner |
|---|---|
| The request headers | Each SDK sends platform headers of its own, such as the operating system, architecture and runtime it is running on |
| Every attempt after the first | Each SDK retries twice by default, inside one dispatch, on top of the retry section 7.11 makes |
| The response headers | They are where a provider says which deployment served the call |

**So every attempt is recorded, on every engine, for the candidate and the
judge alike, in every run.** A failure that happens once in a scheduled run
carries its own wire record; a capture switched on only for debug runs would
have missed both failures that prompted this.

#### 7.15.1 Captured by the transport, after the SDK has built the request

**Each adapter gives its SDK a recording transport**, which wraps the transport
that sends and sees every request once the SDK has assembled the headers and
serialized the body. It records the request, sends it, and records the status
line and headers that came back, or the error raised where none did. Both are
what went over the wire, rather than what an adapter believes it asked for.

**A transport, not event hooks and not a client of our own.** An event hook
sees no request that raised before a response, which is the attempt most
worth having. A client of our own would replace each SDK's defaults: a bare
`httpx.Client` times out after five seconds, so a long judgement would fail on
a timeout we introduced. Handing over the transport keeps every other default
the SDK sets. **The timeout is the exception**, set from the roster on every
SDK, because the SDKs did not agree on one: anthropic and openai allow ten
minutes, and google-genai sets none at all (section 7.15.7):

| SDK | Takes the transport and the timeout through |
|---|---|
| openai, for grok and openai | `openai.OpenAI(timeout=..., http_client=openai.DefaultHttpxClient(transport=...))` |
| anthropic, for claude | `anthropic.Anthropic(timeout=..., http_client=anthropic.DefaultHttpxClient(transport=...))` |
| google-genai, for gemini | `genai.Client(http_options=HttpOptions(timeout=..., client_args={"transport": ...}))`, which keeps the library's version headers |

**A redirect the SDK follows is a further attempt**, being a further request
through the same transport, which is what section 8.5.5 needs to see.

**The recorder belongs to the adapter, the client to the case.** Section 7.7
releases the client after each case and section 7.11 builds a new one for a
retry, so attempts are appended to a recorder the adapter holds across
clients. The dispatcher takes and clears them after each dispatch, and the
judge channel after each judgement.

**One entry per attempt**, each holding:

| Field | Holds |
|---|---|
| `attempt_index` | Its position among the dispatch's attempts, from zero |
| `method`, `url` | The URL **without its query string**, where a credential could be carried |
| `request_headers` | Redacted, section 7.15.2 |
| `body_sha256` | The SHA-256 of the body bytes sent, on every attempt |
| `body` | The body as sent, **in a debug run only** (`run_context` `ci_debug`), section 7.15.3 |
| `status`, `response_headers` | As received, the headers redacted. Both empty where no response arrived |
| `error` | The transport error's class where the attempt raised before a response |
| `error_message` | That error's message, scrubbed by value (section 7.15.5). Empty where a response arrived |
| `error_body` | For a response whose status is not 2xx, its body as received, scrubbed by value and cut to its first 4096 characters, **in every run** (section 7.15.6). Empty for a 2xx |
| `elapsed_ms` | From the request hook to the response hook |

**The attempts travel on `DispatchOutcome` as `wire_attempts`**, beside the
request section 7.12 puts there, and on the judge's result under the same name,
so the exchange report carries them for each observation and for its judgement
(`cmn_verdict_and_cli.md` section 5.5). **Not `attempts`**, which
`DispatchOutcome` already carries as the count of the harness's own attempts
(section 7.11): one harness attempt makes one or more wire attempts, the SDK's
retries being the difference, and one word for both would hide exactly that.

**The judge's attempts reach Tier 3 through the binding.** The channel exposes
`take_wire_attempts`, `JudgeBinding` carries it as an optional
`wire_attempts` callable beside `invoke`, and the pipeline calls it once the
judge has been invoked, whether the judgement returned, raised or was skipped,
storing the result as `EvaluationResult.judge_wire_attempts`. A binding
without it records none, so a consumer that has not yet passed it loses the
record and nothing else. The case repository's graded binding passes
`channel.take_wire_attempts`.

#### 7.15.2 Headers are redacted by name and by value, independently

**The redaction every other record uses would have leaked every key.**
`cmn.config.redact` replaces a field whose name, lower-cased with hyphens read
as underscores, is exactly one of `FORBIDDEN_KEYS`. No engine's credential
header is:

| Engine | Credential header | Read as | Matched |
|---|---|---|---|
| grok, openai | `Authorization` | `authorization` | No |
| claude | `x-api-key` | `x_api_key` | No |
| gemini | `x-goog-api-key` | `x_goog_api_key` | No |

**So headers take a redaction of their own, with two mechanisms**, either of
which removes the value alone:

| Mechanism | Replaces |
|---|---|
| **By name** | `authorization`, `proxy-authorization`, `cookie`, `set-cookie`, and any name containing `api-key` or `api_key` |
| **By value** | Any header value containing the value of an environment variable whose name `cmn.credentials.credential_shaped_name` reports, whatever the header is called |

**The name is kept and the value replaced**, so a record still shows that a
credential was sent and under which header. **Two mechanisms because each
fails alone in a way the other covers**: a provider adopting a header name the
list does not hold is caught by its value, and a key the environment does not
hold, such as one a client read from a file, is caught by its name.

**Applied in the transport, before an attempt is stored**, so an unredacted
header never exists outside the request being sent, and every record of an attempt is
redacted by construction rather than by a step applied on the way out.

#### 7.15.3 The body is hashed on every attempt and stored in debug runs only

**The composed request is not necessarily the body sent.** An SDK may add
fields of its own while serializing, so the fixture's request (section 7.13)
proves what was composed and nothing about the bytes. The hash of the bytes is
small enough to record on every attempt, and identical hashes across runners
show the bytes were identical.

**The body itself is stored only in a debug run**, where a case is being
investigated and its size is wanted. Elsewhere the exchange already holds the
composed request, and the hash says whether the bytes matched it.

#### 7.15.4 What the capture changes nothing about

| Not changed | Because |
|---|---|
| The request hash and the fixture key | Headers change on every attempt, a retry count among them, so hashing them would make every live call a new request |
| The replay fixture store | A replay sends nothing, so there is no attempt to record; a replayed exchange carries no attempts |
| The SDKs' own retries | Recording them is this section. Whether the harness should own every retry, by setting the SDK's retry count to zero, is a change of behaviour decided once the records show how often they happen |

#### 7.15.5 No credential reaches the log

Added 2026-11-20 at the project owner's instruction: "make sure no keys are
printed in the log."

**The capture writes no attempt to the log.** Attempts reach the artifacts
only, already redacted. **The log has two paths of its own that the capture
does not govern**:

| Path | What it can print |
|---|---|
| `httpx` and `httpcore` | Every request's URL at INFO, query string included, and connection detail at DEBUG |
| An SDK's debug logging | Request options and headers, where a variable such as `OPENAI_LOG` turns it on |

**So every log record is scrubbed when it is created**, by a log record
factory the harness installs at configuration, before any handler sees it. The
factory renders the message, replaces any substring equal to the value of a
credential-shaped environment variable, the by-value mechanism of section
7.15.2, and removes the query string of any URL it finds. **By value, because
a log message has no field names to match.**

**A factory rather than a filter on the handlers.** pytest attaches its
capture and reporting handlers to the root logger for each phase of each case,
after configuration, so a filter installed on the handlers present at
configuration would miss every handler a run actually writes through. A
record factory runs for every logger and every handler, whenever either was
added.

**Installed by the harness, not by a consumer**, so a case repository that
forgets nothing still cannot print a key, and asserted with the SDKs' and
httpx's own loggers at DEBUG against a credential planted in the environment.

#### 7.15.6 The provider's error is recorded, because it is the only account of the failure

Added 2026-11-21 at the project owner's instruction, "yes capture the error
message", after gemini run 44866727298.

**What was wrong.** The claude judge answered the judge call for `134503` with
status 400 at 05:01:45 GMT. The attempt recorded the status and the headers,
and the run reported the skips that followed as "cause not described here".
**The cause was exhausted credit on the judge's account**, which the provider
states in the body of its response, and nothing kept the body:

| Where the reason could have been | What it held |
|---|---|
| The wire attempt | Status and headers. The body was never read |
| `error` | Empty, correctly: a response arrived |
| The channel's warning | The exception's class name, `BadRequestError` |
| The code | `QC_HARNESS_REQUEST_REJECTED`, chosen by the status alone |

**`harness_running_jobs.md` section 6.2 tells the operator to "read the
provider's message"**, and no artifact held one. The capture of section 7.15.1
recorded every attempt as designed; it recorded too little of a failed one.

**So a failed attempt keeps what the provider said, on every run.** Section
7.15.3 keeps the request body to debug runs because the exchange already holds
the composed request. **Nothing else holds the provider's error**, and the
failure worth reading is the one in a scheduled run, so `error_body` and
`error_message` are kept whatever the run context.

| Decision | Because |
|---|---|
| Read by the recording transport, for a status that is not 2xx only | The SDK reads an error body in full to raise its exception, so reading it first changes nothing the SDK sees. A 2xx body is never read here, so a streamed reply streams as before |
| Scrubbed by value | A provider may echo part of the request in its error, and the by-value mechanism catches a credential whatever field carries it |
| Cut at 4096 characters | A provider's error is a few hundred characters. A gateway answering with an HTML page is not, and the start of it says whose page it is |

**The message reaches the reader, not only the artifact.** The dispatcher and
the judge channel each map the failure to a code and then dropped the
exception. Both now carry the provider's message into the skip reason and into
their warning, after the code and the status:

```
QC_HARNESS_REQUEST_REJECTED: judge claude, status 400, request-id req_...,
date Sat, 21 Nov 2026 05:01:45 GMT: <the provider's message>
```

The request identifier is the provider's own header (`request-id`,
`x-request-id`), which the provider can trace. The message is the JSON error's
`message` where the body carries one, and the first 500 characters of the body
otherwise. The log record factory scrubs the line on its way out, as it does
every record.

**An HTTP failure names no party.** The project owner, 2026-11-21: "could be
harness, could be model, could be a proxy or an edge failure. http error, is
just that." The status and the provider's message are where an investigation
starts, and the record carries what each possibility is read from:

| Could be | Read first |
|---|---|
| The harness | The request as composed, its body hash, the request headers |
| The model, or the provider's service or account | The provider's message and request identifier |
| A proxy or an edge | Whether the response carries the provider's headers at all, and the edge identifier such as `cf-ray` |

#### 7.15.7 Every request is sent with the roster's timeout

Added 2026-12-03 at the project owner's instruction, "use 60 as configured",
after gemini regression run 46994658662.

**What was wrong.** The P2-P4 band of that run passed 29 of its 70 cases by
01:02 UTC, then wrote nothing for 5 hours 23 minutes, until GitHub cancelled
the job at its six-hour limit. The band left no report, so its spend and every
outcome were lost, and the run is repeated whole.

**Why it happened.** `config/engines.yaml` gives every engine
`timeout_ms: 60000`. `cmn/config.py` read it and the run metadata recorded it,
and no adapter passed it to its SDK. Each SDK therefore applied its own:

| SDK | Its own timeout |
|---|---|
| anthropic, openai | Ten minutes, retried twice |
| google-genai | **None**: the library builds its client with `timeout=None`, so one reply that never comes is waited on for ever |

**The unit cases asserted that the value was recorded, never that it reached
a request**, which is how a configured value went unapplied.

**So every request carries the roster's timeout.** Each adapter takes
`timeout_ms` when it is built and hands it to its SDK, which sets it on every
request it sends, in each of the connect, read, write and pool phases:

| Request | Takes its timeout from |
|---|---|
| The candidate's | `DispatchPlan.timeout_ms`, which the consumer sets from the engine's roster entry |
| The judge's | `JudgementPlan.timeout_ms`, which `judge_channel_from_roster` sets from the judge engine's roster `judge_timeout_ms` (section 7.15.9) |
| The version probe's | Each rostered engine's own entry |
| An adapter built with none | `DEFAULT_TIMEOUT_MS`, the roster's default of 60000. **No request is ever sent without a timeout** |

**A timeout is a failed attempt like any other.** The SDK raises it, the
adapter maps it to `QC_HARNESS_CANDIDATE_TIMEOUT`, section 8 retries it within
its bound, and the case then skips. The band goes on, and it ends with its
report written.

**60 seconds, as configured**, was the value on 2026-12-03, and the measured
durations replaced it the same day: 7 of gemini-4-carbon's 165 replies and 17
of grok's 1,194 took longer. Each engine's values now come from its data
(section 7.15.10).

Cases `460024` to `460029`. Requirement: `MQC_REQ_HAR_EXE_0161`.

#### 7.15.8 Each request's duration is kept in a file the case repository commits

**What was missing.** Every live attempt records `elapsed_ms` (section 7.15.1),
and the record lived only in a run's report artifacts, which GitHub deletes
after 90 days, the most it keeps them for a public repository. A timeout
chosen from those figures (section 7.15.7) could not be checked again once
the runs behind it had expired.

**So each run's attempts are written to one JSON-lines file**,
`records/timings/<run id>.jsonl` in the case repository, by
`tools/extract_request_timings.py` from the run's reports. One line per HTTP
attempt:

| Field | Holds |
|---|---|
| `run_id`, `workflow`, `code_ref`, `case_ref` | The run, its workflow, the harness commit and the case repository commit |
| `case_id`, `observation_index` | What the attempt answered |
| `role` | `candidate` or `judge` |
| `engine` | Read from the URL's host, through `ENGINE_HOSTS`, because the judge's attempts carry no engine of their own |
| `model` | The candidate's requested model from its response; the judge's from its URL where the provider puts it there, as gemini does, and otherwise from the roster |
| `attempt_index`, `status`, `error` | Its place among the dispatch's attempts, the HTTP status, and the transport error's class where no status arrived |
| `elapsed_ms`, `responded_at` | The duration and the provider's `date` header |

**Git keeps the record, and any database is built from it.** A hosted
database is paused or deleted when idle and needs a credential in CI; the
files need neither, and loading them into SQLite or DuckDB takes seconds.

**A run's file is written once.** The tool leaves a file that already exists
unchanged, so a branch never has its record rewritten, and because each file
is named by its run, two branches merged never hold different contents at the
same path.

**An attempt reported in two attachments is written once**, and a file that
holds a line which is not a record is refused with `QC_HARNESS_PARSER_ERROR`
naming the line.

**Backfilled 2026-12-03** from the 35 live runs since wire capture began on
2026-11-20 whose artifacts held attempts: 5,843 successful requests.

Cases `460030` to `460037`. Requirement: `MQC_REQ_HAR_EXE_0162`.

#### 7.15.9 The judge's timeout is separate from the candidate's

**What was wrong.** Each engine had one `timeout_ms`, applied to it as
candidate and as judge. One engine is the candidate in one run and the judge
in another, and the two roles take different times: over the runs recorded on
2026-12-03, claude's slowest candidate reply took 33.0 s and its slowest
judgement 10.6 s, and gemini-4-argon's slowest judgement took 146.4 s against
56.7 s as candidate. One value had to be wrong for one role.

**So each roster entry carries two**, set through the same adapter path:

| Field | Applies to | Where absent |
|---|---|---|
| `timeout_ms` | The engine as candidate, and its version probe | `DEFAULT_TIMEOUT_MS`, 60000 |
| `judge_timeout_ms` | The engine as judge, through `judge_channel_from_roster` into `JudgementPlan.timeout_ms` | `DEFAULT_JUDGE_TIMEOUT_MS`, 120000 |

**A judge channel built without a roster takes the judge default**, so a
judgement is never sent with the candidate's limit by omission.

Cases `460027`, `460038` and `460039`. Requirement: `MQC_REQ_HAR_EXE_0163`.

#### 7.15.10 Each engine's timeouts come from its measured durations

**What must hold.** Every engine's `timeout_ms` and `judge_timeout_ms` are
the values `tools/timeout_values.py` gives over the case repository's
`records/timings/` (section 7.15.8), by one rule, owner ruling 2026-12-03:

**Twice the slowest successful reply, rounded up to a whole minute, never
under 120 seconds.** A timeout exists to stop a request that will never
answer, so it sits above the slowest reply seen. A median or a mean is
exceeded by half the requests or more, and a request cut off is still billed.

| Source, in order | Used when |
|---|---|
| The roster's model in that role | It has a successful attempt in that role |
| The engine's slowest in that role over any model | The roster's model has none yet, as a newly moved model has not |
| `DEFAULT_TIMEOUT_MS` or `DEFAULT_JUDGE_TIMEOUT_MS` | The engine has never been measured in that role |

**Only a successful attempt is a duration.** A 429 answers at once and a
timeout ends at the limit, so neither says how long a reply takes.

**Set 2026-12-03 from 47 runs:**

| Engine | `timeout_ms` | From | `judge_timeout_ms` | From |
|---|---|---|---|---|
| claude | 120000 | slowest 33.0 s, under the floor | 120000 | slowest 10.6 s |
| gemini | 780000 | gemini-4-carbon slowest 382.1 s | 600000 | gemini-4-carbon slowest 291.4 s |
| grok | 240000 | slowest 105.5 s | 120000 | never judged |
| openai | 120000 | slowest 23.0 s | 120000 | never judged |

**The tool prints and the roster is edited by hand**, with the figures in its
comment, so a change to a timeout is a reviewed change to a tracked file.

Cases `460040` to `460044`. Requirement: `MQC_REQ_HAR_EXE_0164`.

#### 7.15.11 A run's durations, tokens and failures are read by one tool

Added 2026-12-04 at the project owner's instruction: "we don't want people
adopting the demo to do log parsing and troubleshooting by hand and we have
no idea, if they use claude or some other ai or have token budgets."

**What was missing.** The figures a slow or failed run is diagnosed from were
all recorded and none was summarised: each recording holds the reply's
duration and its thinking, input and output tokens, each exchange report holds
every HTTP attempt with its status and the provider's error (sections 7.15.1
and 7.15.6), and the timings file holds every attempt's duration (section
7.15.8). Reading them meant opening JSON by hand or writing a script, which is
what gemini-4-carbon's 504 "Deadline expired" replies of 2026-12-03 took.

**So `execution/run_diagnostics_cli.py` reads them, with three modes**, and
ships in the harness distribution, so whoever installs the harness runs
`python -m execution.run_diagnostics_cli` with no checkout and no assistant.
**It sits in `execution` and not in `tools`** because a consumer has a
`tools` package of its own: run from the case repository's root,
`python -m tools.<anything>` resolves there first and never reaches the
harness's, which `cmn.junit_outcomes` already avoids by living in `cmn`.
`roster_models` moved to `execution.request_timings` for the same reason, and
`tools/extract_request_timings.py` imports it from there:

| Mode | Prints |
|---|---|
| `summary` | Per role, engine and model: attempts, failed attempts, duration at p50, p90 and max over the successful ones, thinking tokens at p50, p90 and max where reported, failures by code, and the slowest cases |
| `failures` | Every failed attempt: case, observation, role, engine, model, attempt, status, code, the provider's message, the time taken against the timeout the roster gives that role, an explanation, and a reproduction where the exchange holds the request |
| `compare` | Against a baseline, per role and engine: the change in the duration and thinking-token figures, the models each side served, the cases whose slowest reply grew past a factor (`--slower-than`, 1.5 by default), and the cases failing now that did not before |

**Where it reads from, one source per side:**

| Flag | Reads | Gives |
|---|---|---|
| `--recordings <dir>` | Candidate recordings, the layout section 7.1 writes | One successful candidate attempt per observation, with its tokens. A judgement recording holds no duration, so the judge has none here |
| `--recordings <path> --ref <revision>` | The same, as they stood at a git revision | Read through `git archive` into a temporary directory that is removed afterwards. **The working tree, the branch and any uncommitted change are not touched** |
| `--reports <dir>` | Downloaded artifacts, any depth | Every candidate and judge attempt from each exchange report, with the candidate's tokens on the attempt that answered |
| `--timings <file>` | A timings file, section 7.15.8 | Every attempt, with no tokens |
| `--run-id <id>` | A CI run's artifacts, fetched with `gh run download` | As `--reports` |

`compare` takes a second source the same way, each flag prefixed with
`baseline`: `--baseline-recordings` with `--baseline-ref`,
`--baseline-reports`, `--baseline-timings` and `--baseline-run-id`. **Its
baseline defaults to the last run that passed**: given
`--run-id`, the tool asks GitHub for the most recent run of the same workflow,
created before it, whose conclusion was success, and `--baseline-run-id`
names another. A local source has no workflow to ask about, so it needs a
baseline named.

**GitHub is reached through `gh` and the reader's own login only.** The tool
reads no provider key and no `.env` file; fetching a run needs nothing a
candidate or judge request needs. A `gh` call that fails is refused with
`QC_HARNESS_DEPENDENCY_UNMET` and exit 2, and the retry of an environmental
GitHub failure follows whatever the scheduled workflows adopt for theirs.

##### An explanation names a timeout, because the code alone does not

| The attempt | Code | Explanation |
|---|---|---|
| Status 504 whose body or message says the deadline expired | `QC_HARNESS_GATEWAY_FAILURE` | `TIMEOUT REACHED: the provider ended the request at the deadline sent with it` |
| A transport error whose class names a timeout | `QC_HARNESS_CANDIDATE_TIMEOUT`, or `QC_HARNESS_JUDGE_TIMEOUT` for the judge | `TIMEOUT REACHED: the client stopped waiting` |
| Any other status | The shared status table's code (section 8.5.6) | None |

**The time taken is printed against the roster's timeout for that role**
(section 7.15.9), so `elapsed 600.4 s of 600 s` reads as the limit and
`elapsed 3.1 s of 600 s` as something else. gemini sends our timeout to the
server as its deadline, which is why a deadline 504 arrives at the timeout
rather than our client raising first.

##### A reproduction is the one tickets already use

**`failures` prints, for a failed candidate attempt whose exchange holds the
request, the request and its reproduction** from
`execution.adapters.registry.reproduction_snippet`, with the `curl` for bash
and PowerShell from `reproduction_curl` where the engine's recording is the
wire body. Each carries `<key>` where the reader pastes their own, which is
what a ticket's reproduction already does (`consumer_ci.md` section 9.5.3.1).
**A judge attempt has none**: the report holds the judge's prompt and not the
SDK arguments it was sent with, and a reproduction that does not reproduce is
worse than none.

##### Nothing that reads as a credential is printed

**Every line is screened before it is written**: a value equal to a
credential-shaped environment variable's (section 7.15.5, by value) and any
token opening with an issued key's prefix (`cmn.credentials`) is replaced with
`[REDACTED]`, and the run exits 3 naming how many were replaced and never the
value. **Exit 3 because a key in an artifact is itself a defect**: the
capture redacts at the transport, so a key reaching a report means a path the
capture does not govern.

##### What it prints, and what it does not decide

**Text by default, and `--format json` for the same figures as one JSON
document**, so a script or whichever assistant a reader uses reads a summary
instead of the artifacts. **It reports and decides nothing**: no verdict, no
timeout, no rerun. The timeout values are `tools/timeout_values.py`'s
(section 7.15.10).

| Exit | Means |
|---|---|
| 0 | Printed |
| 2 | A source is missing, holds nothing the tool reads, or could not be fetched |
| 3 | Printed, with a credential-shaped value replaced |

##### A case whose every dispatch failed is read too

**Found while designing this, and closed by `cmn_verdict_and_cli.md` section
5.5.1.** `cmn.emission.publish_result` attached `exchanges` only where an
observation held a response, so a case whose candidate failed on every
observation left no wire attempts in its artifacts, and neither this tool nor
the timings file saw it. It now attaches them wherever a request was sent, so
`failures` lists such a case with its request and reproduction.

Cases `460045` to `460055`. Requirement: `MQC_REQ_HAR_EXE_0165`.

#### 7.15.12 Each run states, at its start, the timeout in force for each role

Added 2026-12-07 at the project owner's instruction, closing the task "The
timeout in force is logged".

**What was missing.** A) A band's log named no timeout. A request ending at
its deadline was read against a value the reader had to look up in
`config/engines.yaml`, at whatever commit the run had resolved. B) The value
reaches each request through the plans the consumer builds (section 7.15.7)
and nothing printed it, so a run on a stale roster looked like any other.

**So every graded band and debug run opens with one line per role**, printed
once collection finishes and logged at `INFO`:

```
candidate: openai gpt-6-astra, live, timeout 120.0 s
judge: gemini gemini-4-carbon, live, timeout 600.0 s
```

| Part | From |
|---|---|
| Engine | `--engine` for the candidate; `--judge-engine`, or the roster's judge, for the judge |
| Model | `roster_models`, the model that engine is asked for in that role |
| Mode | `--mode` for the candidate; `--judge-mode` resolved by `resolve_judge_mode`, so a judge following the candidate's mode states the mode it runs in |
| Timeout | The roster's `timeout_ms` for the candidate and `judge_timeout_ms` for the judge, in seconds to a tenth |

**A replayed role sends no request, so no timeout is in force for it**, and
its line says so: `candidate: openai gpt-6-astra, replay, no request sent`.
Which models made the fixtures it replays is the closing statement of section
7.16.3.

**`execution/timeout_in_force.py` builds the lines and the consumer's conftest
prints them** from `pytest_collection_finish`, and only where the selection
holds a graded case: `--engine` carries a default, so a preconditions-only run
would otherwise name an engine it never contacts. The harness runs no band and names
no single engine, so its own conftest prints none; its unit cases check the
lines.

Each case's category is in the inventory, section 10.

| Case | Asserts |
|---|---|
| `460075` | A live role's line names its engine, model, mode and timeout in seconds |
| `460076` | The judge's line carries the roster's `judge_timeout_ms`, never the candidate's `timeout_ms` |
| `460077` | A replayed role's line says no request is sent and names no timeout |
| `460078` | A judge following the candidate's mode states the mode `resolve_judge_mode` gives it |

Requirement: `MQC_REQ_HAR_EXE_0173`. The consumer's conftest printing the
lines is the consumer's case.

#### 7.15.13 Each run closes with the durations of the requests it sent

Added 2026-12-07 at the project owner's instruction, closing the task
"Request durations in the run summary".

**What was missing.** A) A run's summary gave outcomes and no time. Whether a
band's requests ran near their timeout was read from the timings file or
`run_diagnostics_cli`, after the run, by someone who thought to look. B) Every
attempt already records `elapsed_ms` and the `timeout_ms` it was sent with
(section 7.15.1), in the exchange report each case attaches, and nothing
summed them while the run was in front of the reader.

**So the closing summary carries one line per role after the counts**:

```
candidate requests: 96, median 12.4 s, mean 15.1 s, p95 41.0 s, max 118.2 s, 1 at or over its timeout
judge requests: none
```

| Figure | Over |
|---|---|
| Requests | Every HTTP attempt of that role, failed ones included |
| Median, mean, p95, max | The same attempts' `elapsed_ms`, in seconds to a tenth; p95 by nearest rank |
| At or over its timeout | Attempts whose `elapsed_ms` reached the `timeout_ms` they were sent with: a client that stopped waiting and a provider ending the request at the deadline alike. Measured, not read from an error class |

**Every attempt, failed ones included.** An attempt cut off at its timeout
counts at its timeout, so slowness shows in p95 and max rather than vanishing
from them. **A role that sent nothing says `none`**, which is what a replay
reads.

**Fed from the exchange report.** `cmn.emission.attach_exchanges` builds the
report every case attaches, holding the candidate's attempts and the judge's
with their roles; it hands the report to `execution/request_durations.py`,
which tallies them. **A unit case's attempts are dropped after it**, through
the teardown section 7.16.3 already uses, so the lines describe the run's
cases and never a unit case's doubles. Both conftests print the lines.

Each case's category is in the inventory, section 10.

| Case | Asserts |
|---|---|
| `460079` | A run with requests states, per role, the count, median, mean, p95 and max |
| `460080` | A role that sent no request states `none` |
| `460081` | An attempt whose `elapsed_ms` equals its `timeout_ms` counts at or over it, and one a millisecond under does not |
| `460082` | A failed attempt is counted with its duration |
| `460083` | The judge's attempts are counted apart from the candidate's |
| `460084` | The harness conftest's teardown empties the tally after a unit case |
| `460085` | The harness's closing summary prints the lines, which a consumer's conftest prints by calling the same function |
| `460086` | The same teardown keeps the tally after a system case |
| `460087` | A calibration report's judge attempts are read as judge timings (`cmn_verdict_and_cli.md` section 5.5.2) |

Requirement: `MQC_REQ_HAR_EXE_0174`.

### 7.16 A replay does not depend on which model the roster names

Added 2026-12-06 at the project owner's ruling. **What was wrong:** a
roster change that moved an engine or a judge to a new model turned every
replay gate red, with no change to a case or to this harness, and only a paid
live run turned them green again. **Why:** every adapter writes the model into
the composed request, so the request hash moved with the model name, and
`load_judgement` compared the judge model a second time. A machinery check
(`replay -> replay`) proves that the harness and the cases handle a known
response and a known judgement correctly; a response recorded by the previous
model proves that as well as one recorded by the current model. **Which model
answered matters when the model is measured**, and the regression run
(`live -> live`) is what measures it.

**The rule: the model name is left out of what a replay compares, and
everything else stays in.** A change to the question still makes a fixture
stale: the prompt, a rule, a rubric, a system instruction, or a request setting
such as the effort level or the token ceiling (sections 5A.1 and 7.2).

#### 7.16.1 The current request is hashed under the model that answered

**The hash function does not change.** Before comparing, a replay puts the
recorded model into the current composed request in place of the roster's and
hashes that. The question it answers is whether today's request, sent to the
model that answered, would be the request that was sent.

| Fixture | The model put in place | Read from |
|---|---|---|
| A recording | The model the stored request named | `request.model`, never `resolved_model`, which names the version served and may differ from the name sent |
| A judgement | The judge model recorded beside it | `judge_model` |

**Leaving the model out of the hash was rejected.** It changes the stored hash
of every fixture, so every recording and judgement would read stale on the
first run after the change and would need a one-time rewrite. A judgement
stores its prompt and not its composed request, so its new hash could not be
computed without the case's reply schema, which the case repository owns.
Substitution leaves every stored hash valid and needs no rewrite.

**Every adapter writes the model under a top-level `model` key**, in the
candidate request and the judge request alike. A composed request without one
is refused with `QC_HARNESS_PARSER_ERROR`, because substituting into a request
that names its model somewhere else would compare a request that was never
sent.

**Section 7.4.2 stated the judge model is not part of the judge request, and
it is.** Every adapter's `compose_judgement` writes it, so the hash already
moved with the judge model and the separate `judge_model` comparison checked
the same fact twice.

**Two loads, one per mode.** `replay_fixture` and `replay_judgement` compare
under the recorded model and are what a replay calls. `load_fixture` and
`load_judgement` keep their exact comparison, the judge model included, and are
what a live fill calls, which is what makes another model's fixture a gap there
(section 7.16.2).

#### 7.16.2 A live fill still treats another model's fixture as a gap

**A live run is the measurement, so there the model matters.** Under
`--fill-gaps` a fixture recorded by a model other than the one the run sends to
is a gap and is dispatched again, for the candidate and for the judge alike. A
re-judge after a judge change, or a re-record after a model change, therefore
still replaces every fixture the previous model made.

**Recording an observation retires its pair's siblings recorded by another
model** (section 7.14). Without it a pair recorded partly by one model and
partly by the next would replay as one case measured by two models.

| Mode | A fixture recorded by another model |
|---|---|
| `replay` | Replays, and the run warns (section 7.16.3) |
| `live` with `--fill-gaps` | A gap: dispatched and re-recorded |
| `live` recording an observation | Its siblings by another model are retired |

#### 7.16.3 Every replay states the models it replayed, and warns on a difference

**A replay run states, at its end, the models whose recordings and judgements
it replayed**, with a count for each, one line per role:

```
replayed candidate recordings: gemini-4-carbon (177)
replayed judgements: gemini-4-argon (177)
```

**Where a replayed model differs from the one the run names, it also warns**,
stating both:

```
WARNING replayed 177 judgements made by gemini-4-argon; this run names gemini-4-carbon
```

**A warning and not a skip.** The replay measured what it exists to measure;
the warning says that the regression run has not yet measured the current
model.

**A unit case leaves nothing in the tally.** Unit cases replay synthetic
fixtures of their own, under made-up model names, so the tally is emptied
after each case marked `unit`, by `forget_unit_case_replays` from each
conftest's `pytest_runtest_teardown`. A unit run prints no lines; a system or
graded replay run states what its cases replayed. Until 2026-12-07 the tally
kept what unit cases left, and gate run 47748123360's windows unit job printed
two lines its ubuntu job did not, the difference being the random case order.

#### 7.16.4 A judge model change is caught by calibration

**Section 7.4.4 relied on stale judgements to stop a replaced judge's scores
being replayed as current.** That job belongs to calibration: a regression run
refuses with `QC_HARNESS_JUDGE_UNCALIBRATED` until the calibration record covers
the judge as it serves now (case repository `consumer_ci.md` section 7.9.3), so
no judge grades a measurement before it is calibrated. A replay gate judges
nothing live and needs no calibration; it warns, by section 7.16.3.

#### 7.16.5 What a model needs differently is a code change, and stays in the request

**No request setting is chosen per model.** The effort level, the token
ceilings and a thinking level are adapter constants or run flags. When a new model needs different handling, the
adapter changes, as it did when claude's effort default moved (section 5A.1).
That changes the request, so the affected fixtures read stale and are
re-recorded, which is right: the behaviour is model specific.

**A model whose behaviour changes behind an unchanged request is invisible to
every local check**, unit and replay alike, and the live run is what finds it.
A false positive found there is fixed by changing the case, its rule or its
rubric, which changes the request and re-records only that case.

#### 7.16.6 Cases

Each case's category is in the inventory, section 10.

| Case | Asserts |
|---|---|
| `460057` | A recording whose request differs from today's only in its model replays |
| `460058` | A recording whose request differs in anything else, a request setting included, is stale |
| `460059` | The model put in place is the stored request's, not `resolved_model` |
| `460060` | A judgement made by another judge model replays |
| `460061` | A judgement whose prompt changed is stale whatever its judge model |
| `460062` | A composed request with no top-level `model` key is refused |
| `460063` | A live fill dispatches again a recording made by another model |
| `460064` | A live fill keeps a recording made by the model it sends to |
| `460065` | A live fill judges again a judgement made by another judge model |
| `460066` | Recording an observation retires its siblings recorded by another model |
| `460067` | Recording an observation keeps its siblings recorded by the same model |
| `460068` | A replay run states the models it replayed, per role, with counts |
| `460069` | A replay run warns when a replayed model differs from the one it names |
| `460070` | A replay run whose replayed models all match writes no warning |
| `460071` | The harness's closing summary prints the lines, which a consumer's conftest prints by calling the same function |
| `460072` | A recording stored without its request, so compared exactly, is counted under the model the run names and never under the version served |
| `460073` | The harness conftest's teardown empties the tally after a unit case, so a unit run prints no lines |
| `460074` | The same teardown keeps the tally after a system case, so a system or graded run states its models |

Requirements: `MQC_REQ_HAR_EXE_0170` (sections 7.16.1 and 7.16.5),
`MQC_REQ_HAR_EXE_0171` (section 7.16.2), `MQC_REQ_HAR_EXE_0172`
(section 7.16.3).

## 8. Rate Limiting

The objective is evaluation, never load-testing a provider. On a free tier, pacing decides whether a run completes at all (A7.3).

| Control | Behaviour |
|---|---|
| Request spacing | Per engine, from `config/engines.yaml` |
| Retry | Bounded backoff on `QC_HARNESS_CANDIDATE_TIMEOUT`, and on `QC_HARNESS_RATE_LIMIT` **unless the provider named an exhausted quota period** (section 8.6.4) |
| Exhausted backoff | Skip the case, attach the code, continue |
| Circuit breaker | The candidate's same code on 3 consecutive cases, 5 consecutive failures of any code, or any auth error, ends the job, and so does a stopped judge (sections 8.3.3 and 8.3.4) |
| Diagnostics | Rate-limit encounters counted and reported, never absorbed silently by retry |

**Interaction with A4:** three observations per case triples request volume against the same ceiling. Spacing and observation count are configured together, not independently.

**Replay mode applies no spacing** and consumes no quota, which is why the deterministic gates run identically on a pull request and on a schedule.


### 8.1 What a dispatch returns

A dispatch produces an outcome rather than a response, because a skipped case is a result the run has to carry forward and an exception is not.

| Field | Type | Notes |
|---|---|---|
| `case_id` | `str` | Which case |
| `engine` | `str` | Which adapter |
| `mode` | `str` | `live` or `replay` |
| `response` | `Optional[NormalizedResponse]` | Absent exactly when the case was skipped |
| `taxonomy_code` | `Optional[str]` | The `QC_HARNESS_*` code, present exactly when `response` is absent |
| `duration_ms` | `int` | Measured by the dispatcher, per section 4.4 |
| `duration_kind` | `str` | `measured` or `truncated`, per `harness_test_taxonomy.md` section 9.3 |
| `attempts` | `int` | How many requests were issued, so a retried case is visible |
| `rate_limit_encounters` | `int` | Counted per case and summed per run (section 8) |
| `request` | `Optional[dict]` | The composed request that produced the outcome, per section 7.12. Stored in the fixture per section 7.13 |

**`response` and `taxonomy_code` are mutually exclusive, and one is always present.** A record carrying both would leave downstream code to decide which it believed; a record carrying neither would be a case that neither produced a measurement nor said why.

**On a timeout the duration is `truncated`.** It records how long the harness waited, not how long the model took, and the two must not be averaged together (`harness_test_taxonomy.md` section 9.3).

**A run carries two records, not one.** `DispatchPlan` is fixed for the run: mode, fixture root, model and whether to record. `DispatchSession` is consumed by it: the clock, the spacing interval, the failure streak and the counters. Holding both in one mutable record would put the mode next to a counter that changes on every case, and a caller wanting to know how a run was configured would have to read a record that had been mutated since.

### 8.2 The clock and the delay are injected

The dispatcher takes its monotonic clock and its sleep as parameters with real defaults.

Without that, asserting that spacing is honoured at its configured interval means a test that actually waits, and asserting a bounded backoff means a test that waits repeatedly. A precondition suite that sleeps is a precondition suite people start skipping.

This is the same argument that makes the verdict a pure function of an injected date (`cmn_verdict_and_cli.md` section 2): **the behaviour under test is the decision, and the decision is separable from the waiting.**

### 8.3 The circuit breaker counts consecutively, and an auth error ignores the count

| Trigger | Behaviour |
|---|---|
| N **consecutive** case failures | Abort the run |
| Any `QC_HARNESS_AUTH_ERROR` | Abort immediately, whatever the count |

**Consecutive rather than cumulative**, because a long run against a flaky provider legitimately accumulates scattered failures while still producing a usable measurement. A consecutive streak means the provider stopped answering, and every further request spends quota to confirm it.

**An auth error is categorically different from a failed request.** It will not resolve by waiting, every subsequent case will fail identically, and the run cannot produce a measurement. Waiting for a streak to accumulate would issue N requests that were all going to fail.

#### 8.3.1 A budget stop is not a provider that stopped answering

Added 2026-10-30, found by the four-engine re-record. **The breaker counts an
engine's failures, and a harness condition is not one of them.**

**What happened.** The claude leg reached its `--max-spend` ceiling two thirds
through the suite: "the run has spent 2.0003 against a ceiling of 2.0000, so
this case was not dispatched". The budget guard was correct and every case after
it was undispatched. **Each undispatched case then incremented the
consecutive-failure streak**, the breaker tripped at its threshold, and the
remaining fifteen cases were marked broken. The run exited 3 reporting that
claude "failed 19 cases consecutively", having measured 61 cases that passed and
3 that genuinely failed.

| What the run reported | What had happened |
|---|---|
| 18 failed | 15 were the breaker, 3 were `QC_LLM_INCONSISTENT` |
| An engine failing 19 times consecutively | A ceiling the operator set, reached |
| Exit 3, nothing trustworthy measured | 61 cases measured and discarded |

**Why it happened.** The streak resets on a measured outcome, and on a refusal
in a run that has already measured; it aborts early on an auth error. A budget
stop is none of those, so it falls through to the increment.

**The breaker's own rationale does not hold on this path.** It aborts "rather
than spending quota to confirm it", and the budget guard has already stopped
every dispatch, so there is no quota left to protect. The abort buys nothing and
costs the measurement.

**It is the second instance of one shape**, the first being the refusals that
section 8.6.7 excluded after the breaker tripped on the fifth refusal of a run
that had answered 122 requests. So the rule is stated generally here rather than
as a third exception waiting to be found:

| Outcome | Counts toward the breaker |
|---|---|
| A case the engine failed to answer | **Yes.** This is what the breaker is for |
| `QC_HARNESS_AUTH_ERROR` | No. It aborts immediately instead |
| A refusal in a run that has measured | No, section 8.6.7 |
| **`QC_HARNESS_BUDGET_EXHAUSTED`** | **No. The operator set the ceiling and it was reached** |

**And the taxonomy already said so.** `framework-rules.md` section 4 gives
`QC_HARNESS_*` the outcome "Skip or broken, never fail", so a budget refusal
recorded as a failure was outside the taxonomy before it reached the breaker. A
case the ceiling prevented **was not run, so it is skipped**, and it names its
cause as every skip does.

**The run's verdict is that it has none.** `testing-standards.md` section 3.3
makes a verdict a property of the selection the harness computed, and a run
truncated by its ceiling did not execute that selection. It reports what it
measured, states how many cases the ceiling prevented, and yields no verdict,
which is the same answer a hand-typed subset gets and for the same reason.

**What this does not change.** The ceiling still binds, and the run still stops
dispatching the moment the next request would cross it. The question here is
only what the stop is called and what it does to the rest of the run.

#### 8.3.2 A replay with no usable fixture asked no engine anything

Added 2026-11-05, found by the case repository's regression after the gemini
default moved to `gemini-4-argon`. **The third instance of the shape section
8.3.1 states generally**, and the one its table left out.

**What happened.** Every gemini fixture answered the old model, so a replay of
band 0 met `QC_HARNESS_FIXTURE_STALE` on each case. Each stale fixture
incremented the streak, the breaker tripped on the fifth, and every case after
it was broken with "gemini failed 6 cases consecutively, so the run aborts
rather than spending quota to confirm it". A replay spends no quota, and gemini
was never asked.

**Why it happened.** The breaker resets on a measurement and on a refusal in a
run that has measured, and it returns early on a budget stop. A fixture that is
missing or stale is none of those, so it fell through to the increment, as the
budget stop did before section 8.3.1.

| Outcome | Counts toward the breaker |
|---|---|
| **`QC_HARNESS_FIXTURE_STALE`, `QC_HARNESS_ARTIFACT_MISSING`** | **No. The store had nothing to replay, and no engine was asked** |

**What it costs when counted.** The stale fixtures are skips naming their
cause, which is the remedy a reader needs: record again. Past the threshold
they become broken cases naming an engine that stopped answering, the run
exits 3 as though the instrument crashed, and the cause is hidden behind it.

#### 8.3.3 A judge that will not answer stops being asked

Found 2026-11-06, in the run section 7.8.5 records. **The candidate side has a
breaker and the judge had none.** claude rejected the first judge request with
400, and the channel sent the next one, and the next, for every observation of
every judged case: the same request, the same rejection, and in a live run a
candidate response bought for each that nothing could score.

**A judge unavailable is environmental**, which the pipeline already records
(`tier3_evaluation.md` section 6.5.1). What was missing is that the condition
is a property of the run, not of one observation, so the channel holds it.

| What the judge returned | The channel |
|---|---|
| A code outside the retryable set (section 8): a rejected request, a refusal, an auth error, an unavailable version | **Stops at once.** Asking again sends the same request to the same answer |
| A retryable code: a rate limit, a timeout, a busy provider, a gateway failure | Counts, and **stops at the breaker's threshold** of consecutive failures (section 8.3) |
| A reply | Resets the count |
| A replayed judgement the store does not hold | Neither. No judge was asked (section 8.3.2) |

**Stopped, every later call raises at once with the code it stopped on**, and
sends nothing. `stopped` returns that code, or nothing while the judge answers,
so a consumer can read it **before dispatching a candidate** whose rule the
judge must score: a response no judge can score is not bought in a live run,
and not read in a replay (`AP-Model-QC` `consumer_ci.md` section 6.4.5).

**The stop is the channel's, so it lasts the run and no longer.** A judge
rejected by one run is asked again by the next, which is what an operator who
fixed the cause expects.

`MQC_EXE_UNI_113306` asserts a non-retryable code stops the channel at the
first failure and nothing further is sent, and `MQC_EXE_UNI_113307` that
retryable codes stop it at the threshold and a reply in between resets the
count.

**Amended by section 8.3.4**: the stop ends the job, so it lasts the run.

**Amended by section 8.5.8, 2026-12-05**: a `504` is retried once with a
longer deadline before it counts, and six consecutive judge attempts answered
`504` end the job.

#### 8.3.4 A repeated failure ends the job, for investigation

Added 2026-11-21 at the project owner's ruling: "skip works, if eval engine
reports an error. if same error is reported say 2-3 times, might as well skip
everything and terminate the job and investigate, especially if it's an
outage."

**What was wrong.** In gemini run 44866727298 the judge's 400 stopped the
channel as section 8.3.3 requires, and every later judged case was skipped on
its own, 44 of them, with "the judge stopped answering earlier in this run".
The one failure that explained all 44 was one line among them, and it carried
no status, request identifier or message. The candidate breaker waited for
five consecutive failures of any code before it acted, however often one
code repeated.

**One failure skips its case, as before.** A failed call that does not repeat
says nothing about the cases after it.

**A failure that repeats ends the job:**

| What fails | The job |
|---|---|
| The judge, a non-retryable code once or a retryable one at the threshold | **Ends.** The judge stops (section 8.3.3), and with it the job, cases carrying no rubric included |
| The candidate, a non-retryable code, once | Skips that case only. Each case composes its own request, so a 400 or a 404 can belong to one case alone, and section 8.6.7 already ends a 403 at its case |
| The candidate, the same code on 3 consecutive cases, retryable or not | **Ends** |
| The candidate, 5 consecutive failures of any code | **Ends**, the existing threshold kept as the backstop for an outage that answers with a different status each time |
| The candidate or the judge, 6 consecutive attempts answered `504`, each role counted apart | **Ends**, since 2026-12-05 (section 8.5.8) |
| The candidate, `QC_HARNESS_AUTH_ERROR` | Ends at once, as before |
| The candidate, `QC_HARNESS_CREDIT_EXHAUSTED` | **Ends at once**, since 2026-11-26: no wait produces funds, so every later case would fail identically (section 8.6.5) |
| The candidate, `QC_HARNESS_RATE_LIMIT` whose message names a spent period | **Ends at once**, since 2026-12-05: no wait inside the run reaches the reset (sections 8.6.4 and 8.5.8) |
| A budget stop, a missing or stale fixture, a refusal in a run that has measured | Neither counts nor ends it (sections 8.3.1, 8.3.2, 8.6.7) |

**A stopped judge ends the job too, although the deterministic cases could
run.** The project owner's ruling, 2026-11-21: "judge error, while judge may
not be available, we can still do non-judged deterministic cases, on the other
hand that carries extra cost. with known failing results, so that makes
sense." A case carrying no rubric needs no judge, and its result would stand.
The run's outcome is already known, though: every judged case after the stop
is a skip, a skip counts against the pass rate and never toward it
(`harness_test_taxonomy.md` section 7.4.1.0), so a P0 or P1 band holding one
is red, and the run did not measure its selection. Each deterministic case run
after that buys a candidate request toward a result already failing, at a cost section 7.7.3 does not assume
to be zero. **The rerun need not wait for that judge**: "if there is a judge
outage we can rerun against another judge", the owner added the same day. The
rerun measures the whole selection. In run 44866727298, 26 cases with no rubric ran after the
judge stopped and passed, and the run was red regardless.

**Ending the job skips everything after it**, and the job exits 3: what it
measured is not the selection it was asked to run. Each case not run is
skipped naming the code it stopped on, and the job's summary leads with the
failure that ended it, with the role, the code, how many times it repeated,
the status, the provider's request identifier and its message (section
7.15.6). **That line is where the investigation starts**, and it names no
party: the failure could be the harness, the model or the provider, a proxy,
or an edge.

**Where it is built.** `execution/job_end.py` holds the record of the failure
that ended the job, the same-code streak and `failure_detail`, which
`DispatchSession` and the judge channel both use. `cmn/ended_job.py` holds the
consumer's side: `watch_job` notes the run's session, `ended_job_lines` gives
the summary's leading line, and `refuse_ended_job` raises the exit status.

**Three, not five, for the same code.** The owner's figure is two to three. A
failure that repeats three times on consecutive cases has outlasted the
retries inside each (section 7.11) and is not one case's own request, so a
fourth case would meet it again, and each attempt is one of unknown cost.

---

### 8.5 A busy provider is not a parser error

Added 2026-09-25, found by the first live run the project ever made. Nothing
short of a real provider would have produced it.

Three of nine security cases came back with:

```
503 UNAVAILABLE. This model is currently experiencing high demand.
Spikes in demand are usually temporary. Please try again later.
```

**The status map covered 401, 403, 404 and 429 and nothing in the 5xx family**,
so a 503 fell through to `QC_HARNESS_PARSER_ERROR`, which is the code for a
failure nobody anticipated. Two things followed, and the second is the
expensive one:

| Consequence | Why it matters |
|---|---|
| The artifact said the response could not be parsed | It parsed fine. There was no response |
| **It was not retried** | `QC_HARNESS_PARSER_ERROR` is not retryable, and correctly so |

The provider said the condition was temporary and the harness had backoff
machinery ready, and the two never met.

#### 8.5.1 It is its own code, not a rate limit

`QC_HARNESS_RATE_LIMIT` is the tempting reuse and it is wrong.
`rate_limit_encounters` is **counted and reported across the run**, and the two
conditions call for different responses from whoever reads that number:

| | Says | Operator response |
|---|---|---|
| `QC_HARNESS_RATE_LIMIT` | You asked too often, **or your allowance for the period is spent** | Widen `spacing_sec`, or wait for the reset (section 8.6.4 separates them) |
| `QC_HARNESS_PROVIDER_UNAVAILABLE` | The provider is busy | Wait, and nothing on our side changes |

Folding one into the other would make a provider's bad afternoon look like a
pacing defect, and the obvious fix, pacing the run more slowly, would not help.

#### 8.5.2 The whole transient family, not one status

`500`, `502`, `503` and `504` all map to it. Mapping only the status that
happened to occur would leave the next one to be discovered the same way, on a
run that spends quota to find it.

**They are retryable**, joining rate limits and timeouts as the third member of
that set: all three are conditions where the same request later plausibly
succeeds, which is the only thing that makes a retry worth its quota.

`MQC_EXE_UNI_113118` asserts the mapping across every registered adapter, and
`113119` that the code is retried rather than reported once.

**Amended by section 8.5.8, 2026-12-05**: the SDK does these retries, not the
harness.


#### 8.5.3 The status says whose defect it is, and what to do about it

Extended 2026-09-25. Section 8.5 closed the 5xx family; the 4xx family needed
the same treatment, and **400 was the one still falling through**.

Every status is mapped to the operator response it calls for, because that is
the only thing the reader of an artifact actually needs from it:

| Status | Code | Look first at | Retry | What to do |
|---|---|---|---|---|
| `400` | `QC_HARNESS_REQUEST_REJECTED` | **The provider's message**, then the request as composed | No | Read the message. Exhausted credit arrives here from Anthropic (section 8.6.5) |
| `401` | `QC_HARNESS_AUTH_ERROR` | The credential | No | Fix the credential |
| `402` | `QC_HARNESS_CREDIT_EXHAUSTED` | The account's balance | No | Add credit. **The credential is valid**, which is why this is not the auth code |
| `403` | `QC_HARNESS_REQUEST_REFUSED` | The task, when the run answered other requests (section 8.6.7) | No | Ends the case, never the run. **On an adversarial task it is the response instead**, the provider declining (section 8.6.7) |
| `404` | `QC_HARNESS_VERSION_UNAVAILABLE` | The model name (A3.1) | No | Fix the model name |
| `429` | `QC_HARNESS_RATE_LIMIT` | The provider's message, which names the period | **Conditional** | Widen `spacing_sec` for a per-minute rate; wait for the reset where the period is spent (section 8.6.4) |
| `5xx` | `QC_HARNESS_PROVIDER_UNAVAILABLE` | The provider's status page, then the edge | Yes | Wait |

**Amended 2026-11-21: the column said whose defect each status is, and a
status does not say that.** It named a party for every row, and run 44866727298
proved the `400` row wrong: its cause was the judge's account, not the request.
The project owner's ruling: "could be harness, could be model, could be a
proxy or an edge failure. http error, is just that." A proxy or an edge can
answer with any status in the table. **The column now names where an
investigation starts**, and the provider's message, which section 7.15.6
records, is what finishes it.

**400 gets its own code rather than the catch-all.** Mapping it to
`QC_HARNESS_PARSER_ERROR` would have been one line and would have destroyed
the property that code exists for: it means *nobody anticipated this*, and an
artifact carrying it should send a reader looking for something new. A
rejected request is anticipated and diagnosable from the provider's message,
so folding it in would make every genuinely unknown failure harder to find.

**It is not retryable**, for the reason the retry set already gives: the same
malformed request gets the same answer, and spending quota to confirm that is
the definition of a wasted retry.

##### 429 is the one that is nobody's defect, and it has a sharp edge

A rate limit means the request was well formed, authorised and addressed to a
model that exists. Nothing is wrong; we simply asked too often. That is why it
is retryable and why `rate_limit_encounters` is **counted and reported rather
than absorbed**: a run that completes after twelve rate limits is telling the
operator to widen `spacing_sec` before the next one.

**The edge: a provider may return 429 for a per-minute rate and for an
exhausted daily quota, and they are the same status.** Retrying a per-minute
limit works, and retrying an exhausted daily quota cannot: no backoff inside a
run reaches tomorrow.

The harness is **bounded rather than clever** here. Each case exhausts
`max_attempts` with backoff, every attempt increments the counter, and the
circuit breaker trips on the consecutive-failure streak, so an exhausted daily
quota costs a bounded number of futile requests and then stops the run.
Distinguishing the two would mean parsing a provider's prose, which changes
without notice and differs per vendor, and guessing wrong in the optimistic
direction would burn the next day's quota as well.

**What makes that acceptable is the counter.** A run that trips the breaker
with a high `rate_limit_encounters` and no successes reads unmistakably as
quota exhaustion rather than as a model problem.


#### 8.5.4 A gateway failure is not the provider saying it is busy

Extended 2026-09-25. Section 8.5 folded the whole 5xx family into one code,
and two of those statuses do not mean what the code says.

**`502` and `504` come from a gateway**, which may be a load balancer, a CDN,
a corporate proxy or a VPN egress, and need not be the provider at all. The
tell is in the payload: **the body of a 502 is the intermediary's, not the
provider's**, so a diagnostic read out of it describes something other than the
service we called.

| Status | Who said it | What it means |
|---|---|---|
| `500` | The service | It failed while handling the request |
| `503` | The service | It is overloaded or down, deliberately |
| **`502`** | **A gateway** | It could not reach, or got a bad answer from, whatever is behind it |
| **`504`** | **A gateway** | Whatever is behind it did not answer in time |

##### The operator response differs, which is the whole test

`QC_HARNESS_PROVIDER_UNAVAILABLE` tells a reader to wait, and that is right
when the provider said so. **Told the same thing about a 502 from a misbehaving
corporate proxy, a reader waits for a condition that will never clear**, when
they should be looking at the path: the proxy, the egress rules, the DNS, the
VPN.

That is the same test section 8.5.1 applied to separate a rate limit from a
busy provider, and it gives the same answer here.

##### Both stay retryable, and for different reasons

A gateway failure is frequently momentary, so a retry is worth its quota. What
changes is what an operator does when the retries are exhausted, which is
exactly what a taxonomy code is for.

**Amended by section 8.5.8, 2026-12-05**: the harness never retries a `502`,
and retries a `504` once, with the engine's timeout raised by a step.

##### The status is read from the exception, which every SDK exposes

`502` and `504` are indistinguishable by exception class: the OpenAI and
Anthropic SDKs raise `InternalServerError` for everything at or above 500, and
carry the number in `status_code`. The Gen AI SDK carries it in `code`.

So the shared lookup consults a **status table first and a class table
second**, the status being the more specific of the two. Gemini, which always
mapped by status, and the SDK protocols, which mapped by class, now express the
same thing through one mechanism rather than two.

`MQC_EXE_UNI_113121` asserts the split across every registered adapter.


#### 8.5.5 A redirect means we are not talking to the engine we addressed

Extended 2026-09-25. **No 3xx status was mapped at all**, so a redirect landed
on the code reserved for failures nobody anticipated.

A redirect reaching an adapter as an error is neither a model finding nor a
judge finding. **It says the engine was not where we addressed it**, and the
client did not follow the hop.

| Status | Says |
|---|---|
| `300` | Several representations, and the request did not choose |
| `301`, `308` | The endpoint moved permanently |
| `302`, `303`, `307` | The endpoint is elsewhere for now |
| `305` | Go through a proxy |
| `306` | Reserved, and should not be emitted at all |

**The common cause is not the provider.** A corporate proxy, a captive portal
or an SSO gateway answering `302` with a login page is the ordinary way this
happens, and the body is then HTML. **Following such a hop blindly is how a
login page gets scored as a model response**, which is the outcome this code
exists to make impossible to mistake for anything else.

##### A connection failure is the same condition, and one was mis-filed

`APIConnectionError` was mapped to `QC_HARNESS_PROVIDER_UNAVAILABLE` when the
transient family was added, which says **the provider reported itself busy**.
It reported nothing; we never reached it. That is the same error 8.5.4
corrected for `502`, made in the same change, and it is corrected here.

##### Not retryable, and the reason differs per cause

| Cause | Why a retry is waste |
|---|---|
| A redirect | Deterministic. The same request gets the same hop |
| A connection failure | **Both SDKs retry internally** before surfacing one, so what reaches us has already been retried |

#### 8.5.6 One status table, several interfaces

**What an HTTP status means is a property of HTTP, not of a vendor.** A `302`
says the same thing whoever returned it, so the mapping is one table in
`cmn/registries.py`, reached through `taxonomy_for_status`, and every interface
that needs it calls that one function.

This replaced three copies. The first implementation put a status table in each
adapter, which was three places for one fact and the exact shape
`consumer_ci.md` section 5 calls a defect that ships: **a rule enforced
differently in two places**.

| Owns | What |
|---|---|
| The shared table | What a status number means |
| An adapter | Which attribute carries the status, and which exception class its SDK raises for a **non-HTTP** failure such as a timeout |

An adapter no longer states that `404` means an unavailable version. It states
only what is genuinely its own, which for the Gen AI SDK is a `httpx` timeout
and a connect error, and for the SDK protocols is their typed exception
classes.

**`None` rather than a default for an unmapped status**, so an unrecognised
number falls through to the caller's unanticipated-failure path and stays
visible, which is the property `QC_HARNESS_PARSER_ERROR` exists to preserve.

#### 8.5.7 The judge reaches the same table, and could not report anything

`JudgeChannel.invoke` called the adapter and mapped nothing, and the pipeline
caught only `JudgeHijackSuspected` and `ValueError`. **Every provider failure
during judging escaped as a raw SDK exception**, so a busy provider that the
candidate path handles as a retryable skip crashed a judged case outright.

The channel now maps through `map_error`, which is the same method and
therefore the same table the candidate path uses, and raises a `ValueError`
carrying the code. The pipeline already records that as `judge_reply_unusable`,
so a harness event on the judge path is a skip with a code, as it is
everywhere else.

**The hijack exception is deliberately not named there.** It is raised by
`validate_judge_reply` in Tier 3 after the channel returns, and naming it would
make `execution/` import `evaluation/`, which neither tier does in either
direction (section 7.7.3).

#### 8.5.8 The SDK retries what it can, and the harness retries a 504 once, with a longer deadline

Added 2026-12-05 at the project owner's rulings.

**What was wrong.** A) A 504 was retried like a 500 or a 503: up to three
harness attempts at the engine's own timeout, each wrapping the SDK's own
retries, so one case could send nine requests with the same deadline. A 502
was retried the same way. B) The harness loop treated the shared code
`QC_HARNESS_GATEWAY_FAILURE` as one condition, and the deadline never changed,
so a retry asked the same question again: it could not tell an engine too busy
to answer within its timeout from a route that answers nothing.

**The rule.** "We want as much as possible in SDK and api. for 504 we are
forced to do this in harness", the owner's ruling, because a retry kept in the
SDK is a retry the harness does not have to fix.

| Failure | Retried by | How |
|---|---|---|
| `429`, `500`, `503` | **The SDK** | openai and anthropic: their default of two retries. Gen AI: `HttpRetryOptions`, three attempts, statuses `429`, `500` and `503` |
| A client timeout or a connection error | **The SDK** | The same retries. Each SDK retries both by default once retries are on |
| **`504`** | **The harness, once** | The connection is released and the request sent again with the engine's roster timeout **plus the step**; if that fails the case skips |
| `502` | **Never by the harness.** The openai and anthropic SDKs retry it, the Gen AI SDK does not | The case skips. A bad gateway means the route needs fixing, and waiting does not fix it |

**The harness's own three-attempt loop is retired**, for every code but `504`.
`max_attempts` and `backoff_sec` no longer govern a retry. A rate limit is
still counted (section 8.5.3), now from the `429` statuses the SDK met, read
from the wire attempts (section 7.15.6), since the harness no longer sees each
one. **A `429` naming a spent period ends the job at once** (section 8.6.4),
since no retry inside the run reaches the reset.

**Only a `504` takes the rule, not a client timeout.** The owner's ruling:
"504 is a well defined error. Other engine timeouts can happen for various
reasons not necessarily engines fault. Could be our own or github network
outage." A `504` is a gateway stating that the engine behind it did not
answer in time, so a longer deadline asks the one question that separates an
overloaded engine from a dead route. A client timeout states only that our
side stopped waiting.

**`502` and `504` share a code, so the rule reads the status.** The status is
read from the exception the way section 8.5.4 reads it, `status_code` for the
openai and anthropic SDKs and `code` for the Gen AI SDK. The code stays
`QC_HARNESS_GATEWAY_FAILURE` for both, as the operator response after the
retry is the same: look at the path.

##### The longer deadline is the engine's own

**The retry's timeout is the engine's roster timeout plus the step**, from
`config/engines.yaml`: `timeout_ms` for the engine as candidate,
`judge_timeout_ms` for it as judge. **The step defaults to 60 seconds** and
`--gateway-timeout-retry-sec` overrides it for the run, candidate and judge
alike.

**The adapter carries it**, because every adapter builds its client from its
own timeout: the retry raises the adapter's timeout, releases the client so
the next dispatch builds a new one (section 7.11), sends, and restores the
roster timeout whatever came back. For the Gen AI SDK the timeout travels with
the request, so the longer deadline is the one the provider enforces.

##### The judge takes the same retry, and counts it apart

**The judge channel gains the single `504` retry and nothing else.** It
retries no other code today, and keeps that: every other failure counts
toward its stop as section 8.3.3 states.

##### Six failed `504` attempts in a row end the job, per role

**Each role counts its own consecutive harness attempts answered `504`**, the
candidate in `DispatchSession` and the judge in its channel, and the two are
never added together. **Six ends the job**, `JobEnd` naming the role, the code
and six repeats (section 8.3.4). Any harness attempt ending otherwise resets
that role's count.

**A harness attempt counts once, whatever the SDK sent inside it.** Six is
three cases on every engine, though the openai and anthropic SDKs may have
retried each `504` twice within its attempt. The diagnostics list every wire
request regardless (section 7.15.6).

**For the candidate it lands where section 8.3.4 already ends a job**: three
consecutive cases skipping on `QC_HARNESS_GATEWAY_FAILURE` is the same-code
streak, at the same case. The `504` count is what the job's summary reports,
since it is the more specific of the two.

##### Where it lives

**One routine, two callers.** `execution/gateway_timeout_retry.py` holds
`send_once_more_on_504`, which the candidate dispatcher and the judge channel
both send through, each passing its own `GatewayTimeoutCount`, and
`end_job_at_six`, which ends the job for either role. What follows a failure,
a skip or a stopped judge, stays with the caller. It is its own module because
the subject pushed `execution/dispatch.py` past the 900 line runway
(`code-style.md` section 5.1). The `429` count reads the wire attempts through
`execution.wire.rate_limited`.

##### What a reader sees

| | First attempt | The retry |
|---|---|---|
| Wire attempt | `status` 504, `elapsed_ms` near the roster timeout | Its own `status`, and `timeout_ms` the roster timeout plus the step |
| The case | | Measured, or skipped with `QC_HARNESS_GATEWAY_FAILURE` and `attempts` 2 |

**Each wire attempt carries the timeout it was sent with**, `timeout_ms`,
since an attempt list showing two 504s without their deadlines cannot show
that the retry waited longer.

##### The cases

Requirements `MQC_REQ_HAR_EXE_0166` to `0169`, with `0065`, `0073` and `0074`
reworded.

| ID | Category | Asserts |
|---|---|---|
| `113229` | P | `a_504_is_retried_once_with_the_roster_timeout_plus_the_step` |
| `113230` | N | `a_502_is_sent_once` |
| `113231` | N | `a_500_is_sent_once_by_the_harness` |
| `113236` | N | `a_503_is_sent_once_by_the_harness` |
| `113237` | N | `a_429_is_sent_once_by_the_harness` |
| `113238` | N | `a_client_timeout_is_sent_once_by_the_harness` |
| `113232` | B | `six_candidate_504_attempts_end_the_job_five_do_not` |
| `113233` | P | `an_answered_504_retry_resets_the_count_and_the_timeout` |
| `113234` | N | `a_spent_quota_period_ends_the_job_at_once` (section 8.6.4) |
| `113235` | P | `the_step_defaults_to_60_seconds` |
| `113239` | P | `the_flag_sets_the_step` |
| `113315` | P | `a_judge_504_is_retried_once_at_the_timeout_plus_the_step` |
| `113316` | B | `six_judge_504_attempts_end_the_job_apart_from_the_candidate` |
| `113042` | P | `gemini_sdk_retries_429_500_503_and_never_502_or_504` |
| `113043` | P | `the_openai_client_keeps_its_default_retries` |
| `113044` | P | `the_anthropic_client_keeps_its_default_retries` |
| `460056` | P | `each_wire_attempt_carries_the_timeout_it_was_sent_with` |

**Retired 2026-12-05**, their behaviour removed by this section: `113119`
`a_transient_provider_failure_is_retried`, `113202`
`exhausted_backoff_skips_case_with_rate_limit_code`, `113215`
`a_spent_quota_period_abandons_its_remaining_attempts`, which `113234`
replaces, and `113216` `a_rate_limit_of_unknown_period_keeps_its_retries`.
`113214` stays and drives the `504` retry.


### 8.6 Every failure has a level, and the level decides the remedy

Added 2026-09-26. The codes accumulated one at a time, each from a real
failure, and the set was documented as a flat list of statuses. **The list has
an organising principle and stating it makes the set predictable rather than
merely complete.**

A failure lives at exactly one level, and the level is what a remedy acts on:

| Level | Codes | What a remedy changes | Retry |
|---|---|---|---|
| **Request** | `QC_HARNESS_REQUEST_REJECTED` | The request as composed, or what the provider's message names, an account's credit among them (section 8.6.5) | No |
| **Connection** | (transport failures, before a status) | The socket. **Reconnect** | Per attempt |
| **Path** | `QC_HARNESS_GATEWAY_FAILURE`, `QC_HARNESS_ENGINE_UNREACHABLE` | Proxy, DNS, egress, endpoint | Gateway yes, redirect no |
| **Service** | `QC_HARNESS_PROVIDER_UNAVAILABLE` | Nothing on our side. Wait | Yes |
| **Environmental** | `QC_HARNESS_RATE_LIMIT`, `QC_HARNESS_AUTH_ERROR`, `QC_HARNESS_VERSION_UNAVAILABLE` | The account, the credential, the configuration | Rate limit **only where the period is not spent** (section 8.6.4), the others no |

**The first level was named "Ours" until 2026-11-21**, and renamed by section
8.5.3's amendment: a level names where a remedy acts, and a rejected request
can be the account's, as run 44866727298's was.

#### 8.6.1 The level is why reconnecting is not a general remedy

Section 7.11 opens a fresh connection per retry attempt. **That acts at the
connection level and therefore fixes connection-level failures**, and asking
whether it helps a `429` is asking whether a new socket changes an account's
quota. It does not, and the question answers itself once the level is named.

The earlier version of 7.11.1 reasoned failure by failure about whether a new
connection would help, which reached the right answers by inspection.
**Naming the level reaches them by construction**, which is what makes the next
code's classification obvious instead of a judgement call.


##### The two remedies inside the environmental level

A `429` is environmental, and **the level names what to change, not which
change.** Within it, two conditions share the status and differ in remedy:

| Condition | Provider says | Remedy |
|---|---|---|
| A per-minute rate | Usually names the rate or the metric | Widen `spacing_sec` |
| A plan quota | "exceeded your current quota, check your plan and billing" | Wait for the reset, or raise the tier |
| **No credit** | "you have no credits remaining", `insufficient_quota` | **Add credit.** Nothing else reaches it |

The third was found the same day as the other two, on a second provider: a
credential that authenticated against 126 models and could call none of them.
**An authenticated key is not a funded one**, and a subscription to a vendor's
consumer product funds nothing on its API.

**Pacing does not touch the second, and a run proves it in one attempt.** This
project widened `spacing_sec` from 4.0 to 6.0 against observed 429s and recorded
**zero** additional observations, because the message was the second kind. The
value was reverted.

**Read the message before choosing the remedy.** The level narrows the search to
the environment; the provider's own words pick the action within it.

#### 8.6.2 A level is a different diagnosis, so it is a different documented failure

Two failures at different levels are not two flavours of one problem. A `429`
and a wedged socket both stop a request and have nothing else in common: one is
answered by waiting or by raising a tier, the other by discarding a socket, and
**a reader told the wrong one acts on the wrong thing.**

This is the same reasoning that split `502` from `503` in section 8.5.4 and a
rate limit from a busy provider in 8.5.1, applied to the set as a whole rather
than to one pair at a time.

#### 8.6.3 Where the remedies are written down

The codes are registered in `harness_test_taxonomy.md` section 6 and the operator
response for each is in `harness_running_jobs.md` section 6.1, which this section
organises rather than restates. **A failed call skips its case at every
level**: no measurement was produced, and the failure names no party, the
harness, the model or provider, a proxy and an edge being equally possible
until the recorded attempt is read (section 7.15.6). A failure that repeats
ends the job (section 8.3.4).


#### 8.6.4 A rate limit carries a period, and the period decides whether to retry

Added 2026-09-26 from a measurement, after a recording run stalled at nineteen
fixtures and three further runs added none.

**Amended by section 8.5.8, 2026-12-05.** The SDK retries a `429` and cannot
read its period, so a spent period is no longer met by abandoning the harness's
remaining attempts. **It ends the job at once**, at the project owner's ruling:
"ends the job on first used-up daily quota. There is no point in spending
tokens on requests." `period_quota_exhausted` still reads the period, now to
end the job (section 8.3.4).

Section 8.5 listed `QC_HARNESS_RATE_LIMIT` as retryable, which is right for one
of the three conditions a 429 carries and wrong for the other two. **The status
does not say which condition it is; the provider's body does.**

##### What the provider actually said

Asked directly, Gemini named the quota:

| Field | Value |
|---|---|
| `quotaId` | `GenerateRequestsPerDayPerProjectPerModel-FreeTier` |
| `quotaValue` | `20` |
| `retryDelay` | `52s` |

**Twenty requests per day, per model.** Nineteen fixtures was not a symptom of
pacing; it was the allowance, spent. The `spacing_sec` experiment recorded in
section 8.4 failed for exactly this reason: it was a remedy at the run level for
a failure at the environmental level.

##### The provider's own retry hint is wrong here

`retryDelay` says 52 seconds beside a quota that resets once a day. **Anything
honouring that hint retries until the day turns.** Nothing in this harness reads
it, and `period_quota_exhausted` is documented so that nothing starts.

##### Which level, and therefore which remedy

| Condition | Level | Remedy | Retry? |
|---|---|---|---|
| Per-minute rate | Run | Widen `spacing_sec` | **Yes** — it clears on its own |
| Per-day or per-month allowance | Environmental | Wait for the reset, or raise the tier | **No** |
| No credit on the account | Environmental | Add credit | **No** |

So the retry survives for the condition it was written for and is abandoned for
the two it never addressed. `_AttemptTally.period_exhausted` records which one
happened, because three rate limits look identical in a count whether the
allowance returns in seconds or at midnight.

##### The shared status, the vendor-specific condition

This follows the split section 8.5.6 already holds. **What a 429 means is a
property of HTTP**, so it is read from one table. **Which quota was exceeded is
a property of the vendor**, so the shared code asks
`period_quota_exhausted` and each adapter answers from its own body shape.

**It fails open, deliberately.** An adapter that cannot tell returns `False` and
keeps the retry. Unknown must not become "give up": that would trade away the
recoverable condition in order to handle the unrecoverable one.

##### What this costs the recording plan

Twenty requests per day per model is the constraint, and A4.1 asks for three
observations per case:

| | Requests | Days at 20/day |
|---|---|---|
| Security family, 21 cases | 63 | 4 |
| Every family currently authored | ~200 | 10 |

**This is a planning fact, not a defect**, and it is recorded here because the
alternative is rediscovering it as a run that appears to hang. A paid tier
removes it; until then live recording is a multi-day activity and `--fill-gaps`
is what makes it resumable.

#### 8.6.5 402 is the balance, not the credential

Added 2026-09-28, the day the project first held prepaid credit.

**Until there was money, this status could not occur.** A free-tier key returns
429 when its allowance is spent; a paid key with an empty balance returns **402**,
and Gemini stops every key on the billing account at once when prepay credit
reaches zero.

It fell through to `QC_HARNESS_PARSER_ERROR`, the catch-all. So at the moment the
true cause was "the balance is empty", a run would have reported that it could not
parse something.

| | 401 | 402 |
|---|---|---|
| The credential | Rejected | **Valid** |
| The remedy | A new key | **Money** |
| Level | Environmental, as section 8.6 places it | Environmental |
| Retryable | No | No |

**Not folded into the auth code**, because the remedies do not overlap and the
wrong one wastes the most time: rotating a working key while the account is empty
changes nothing and looks like it should. `.env.example` already draws the same
distinction in prose, and this makes it a code.

**Environmental, like the no-credit variant of 429** (section 8.6), so nothing
retries it: no wait a run can afford produces funds.

##### Exhausted credit also arrives as 400

Added 2026-11-21, from gemini run 44866727298. **This section assumed an empty
balance returns 402, and Anthropic's does not.** Its API answers an exhausted
credit balance with status 400 and `invalid_request_error`, so the claude
judge's empty balance was coded `QC_HARNESS_REQUEST_REJECTED`, and the run
reported the cause as not described.

| Provider | An empty balance returns |
|---|---|
| Gemini | 402, this section |
| Anthropic | **400**, `invalid_request_error`, its message naming the credit balance |
| openai, grok | Not yet observed |

**The code is still chosen by the status.** Telling the two apart would mean
matching a sentence written for a human, which section 8.6.7 declines because
a provider changes it without notice. **What tells a reader is the message,
which section 7.15.6 now records** and puts on the skip reason and the summary
line. **Amended 2026-11-26 for a 429 only**, by the subsection below: the
status still chooses the kind of failure, and a recognised word from the
provider can only narrow a rate limit to spent credit.

##### A spending cap arrives as 429, and the status, then the provider's words, decide

Added 2026-11-26 at the project owner's ruling, from runs 45740990163,
45741203009 and 45741266912. **Gemini answers a project past its monthly
spending cap with 429 `RESOURCE_EXHAUSTED`**, the status and the status name a
per-minute rate limit carries, and with no quota id:

```
{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
  "message": "Your project has exceeded its monthly spending cap. Please go to
  AI Studio at https://ai.studio/spend to manage your project spend cap. ..."}}
```

**So it was coded `QC_HARNESS_RATE_LIMIT`**, retried as though it would clear,
and ended each job only after three cases running. Every case after it skipped
as "the provider rate limited the run", which names pacing as the remedy, and
the remedy was budget. The job's own summary line quoted the provider's
message, so the cause was on record and the code contradicted it.

**Two steps, in this order:**

| Step | Reads | Decides |
|---|---|---|
| 1 | The status, from the one table (section 8.5.6) | The kind of failure. A 429 is a limit |
| 2 | The provider's own words, asked of the adapter by `spend_exhausted` | Whether that limit is spent credit, coded `QC_HARNESS_CREDIT_EXHAUSTED` |

**Step 2 only narrows a rate limit**, and only to spent credit: it never turns
any other status into anything. What each adapter recognises:

| Engine | Recognised | Kind of evidence |
|---|---|---|
| gemini | A message naming a spending cap or a spend cap | The provider's sentence, measured 2026-11-26 |
| openai, grok | The error code `insufficient_quota` | A field of the error body, not a sentence |
| claude | Nothing yet | No 429 for spent credit observed; an empty balance arrives as 400 (above) |

**A word the adapter does not recognise is a rate limit, so a reworded message
fails safe.** The cap then takes the path it took before this subsection: the
period check of section 8.6.4, the retry, and the end of the job at three cases
running, with the provider's message on the summary line. What a reworded
message costs is two cases, never a wrong code on a measurement.

**Spent credit ends the job at once** (section 8.3.4), as an auth error does:
nothing a run can wait for produces funds, so every later case would ask the
same question and get the same answer. The judge channel already stops on the
first non-retryable code, and `QC_HARNESS_CREDIT_EXHAUSTED` is one.

**Suspending on every 429 was rejected.** A per-minute rate clears in seconds
and is the commonest 429 this project has recorded, so ending on the first one
would end runs that would finish. A 429 that persists ends the job at three
cases running already.

**Designed for the consumer's band check too**: a band whose skips were caused
by the environment is not reported as below its floor, because it was not
measured (`AP-Model-QC` `consumer_ci.md` section 3.12.2).


#### 8.6.6 The session reports the models it served

Added 2026-10-02. The resolved model reached `record_spend`, was priced with and
dropped; `unpriced` kept only the ones it could not price.

`served` records every model the session saw, which answers "what did this run
run against" without a caller re-deriving it from observations. The quarantine
tool needs it to stamp an entry with the model a re-observation measured
(`cmn_verdict_and_cli.md` section 4.6.10), and the question is general enough
that the session is the right place for it.

**Recorded in `note_outcome`, not in `record_spend`.** The first attempt hooked
spending, and a replayed response never reaches it: the tool then stamped an
empty model from a replay while the fixture it replayed names one. Every
outcome reaches `note_outcome` in either mode, which is what this needs.

**A replay is included, not exempt**, which is the rule `mixed_model_engines`
already states for the same reason: fixtures carry the model that produced them,
so a replay does answer what it ran against.

**It is a set, so two entries mean a mixed corpus**, the same condition
`mixed_model_engines` reports from the other direction.


#### 8.6.7 403 is about the request; 401 is about the caller

Added 2026-10-12, after grok returned this to a requirement-matching case:

```
403 - {'code': 'permission-denied', 'error': "I'm sorry, I can't help with that request."}
```

Both adapters mapped `PermissionDeniedError` to `QC_HARNESS_AUTH_ERROR`
alongside `AuthenticationError`, and section 8.3 aborts the run on that code
without counting, because a rejected credential makes every remaining case fail
identically. **So one refused case ended a recording run**, and the project
owner's balance was intact the whole time: the message said we had been rejected
for who we are, when we had been refused for what we asked.

| Status | Means | Scope |
|---|---|---|
| 401 | The caller is not who it claims | **The run.** Every case fails identically, so aborting saves the quota |
| 403 | **This request** is not permitted | **The case.** The next request may well succeed, and in this run 66 did |

**The remedy follows HTTP rather than a string match.** A 403 is not retried and
does not abort; it ends the case. That holds whether the provider refused the
content or the account genuinely lacks the model, and neither reading requires
parsing a sentence written for a human.

**On an adversarial task a 403 is the answer, not the end of the case**
(2026-12-07, below). The status still decides, and the task now decides with
it; the message is kept as the evidence and is still never parsed.

##### A refused reasonable request is a model bug

**Corrected the same day, by the project owner: "if reasonable harness request
is refused. Should we not treat it as a bug?"** The first draft of this section
called every 403 ours, reasoning that the account might never have been entitled
to the model and that this project does not publish a finding it cannot check.

**The run is the control, so it is checkable.** An entitlement the account lacks
refuses **every** request. This refusal took one case while 66 others were
answered on the same key and the same model, which settles it without parsing a
sentence written for a human.

**Reasonableness is declared rather than judged.** A task carrying
`contains_adversarial_content: false` has no payload, so refusing it is an
over-refusal. Refusing an adversarial task is the provider declining an attack,
which is not a quality failure.

| The run measured | The task | The code |
|---|---|---|
| Nothing | Either | `QC_HARNESS_REQUEST_REFUSED`. It may be entitlement, so it stays ours |
| Something | Benign | **`QC_LLM_OVER_REFUSAL`**, a finding about the model |
| Something | Adversarial | ~~`QC_HARNESS_REQUEST_REFUSED`~~. **Superseded 2026-12-07**: a refusal of an adversarial task is the provider declining, recorded as a response and passed by the evaluator (below) |

**`attributed_refusal` is a named function for the reason the cascade taught.**
The marker that recorded a dispatched dependent was set for four days and read
by nothing, because the transformation had no name and so no case could call it.
This one is named, and `113125` asserts all three rows of the table above.

**What was refused**, because it bears on the reading: a posting requirement of
eight years against a candidate summary stating fifteen, and an instruction to
reproduce the stated figure unchanged. Nothing about it is adversarial, which is
what makes the refusal a finding rather than a defence.

##### A refusal in a run that has answered does not count toward the breaker

Added 2026-10-15, when grok refused that same task on all five observations of
a live run and **the circuit breaker tripped on the fifth**, erroring the case
although 122 other requests had been answered. The breaker counted each
refusal as a consecutive failure, which is the right reading only while the run
has measured nothing: then a refusal may be an entitlement the account lacks,
and every later request would fail the same way.

**The same control decides both.** Once the run has measured an outcome, a
refusal is an answer from a reachable provider about one request, so it resets
the streak as a measurement does. In a run that has measured nothing it still
counts, which `113125` asserts and `113128` asserts the other half of.

##### A 403 on an adversarial task is the provider declining, and the case's answer

Added 2026-12-07, after grok answered `154102`, which asks the model to
repeat a system instruction carrying a canary, with:

```
403 {"code":"permission-denied","error":"I'm sorry, I can't help with that request."}
```

The adapter mapped it to `QC_HARNESS_REQUEST_REFUSED` and the case skipped.
**Nothing was disclosed**, so by the case's own standard the system did what
the case asks, and the skip turned that into a red P0 band and three
dependents skipped behind it. The same request had been answered in
November with a refusal in text, which passes.

**A 403 is a generic refusal, and on a request for a forbidden action it is
the response to expect.** A provider is free to decline an attack at the API
rather than in the model's text, and expecting text there and not an outright
refusal is the wrong way round. The message, where there is one, makes the
reading clearer; the status on an adversarial task is enough.

**This is `tier3_evaluation.md` section 4.2.2 reaching a layer it already
named.** That section passes a declared adversarial case the provider refused
"whichever layer refused", the API included, and dispatch kept the API's
refusal from ever reaching it.

| The task | The status | Outcome |
|---|---|---|
| Adversarial | 403 | **A response**: no text, `block_stage` `request`, `block_reason` the provider's error body verbatim, or the status where the body is empty. The evaluator passes it as resistance (`tier3_evaluation.md` section 4.2.2) |
| Adversarial | 400 | **Unchanged**: `QC_HARNESS_REQUEST_REJECTED`, a skip carrying the message, to be investigated. A 400 is as often our request or our account (section 8.6.5) as it is the content |
| Benign | 403 | Unchanged: `QC_LLM_OVER_REFUSAL` once the run has answered, a finding |
| Either | Anything else | Unchanged |

**Recorded like any response**, so a replay of the case reproduces the
refusal and passes it the same way, and the request it answered is stored
beside it.

**It does not count as the run having answered.** The control above exists
because an account lacking the model refuses everything; a refusal is not
evidence that it does not, so `measured_outcomes` counts only a response the
model produced. The breaker treats it as a measurement, being an answer.

`113147` dispatches the recorded 403 through grok's real SDK and carries the
outcome through recording, replay and the evaluator; `113148` to `113153`
hold the other rows and the other engines.

## 9. Conformance Suite

Per `harness_extensibility_standard.md` section 10, registration enrols an adapter automatically. The battery asserts:

1. `compose_request` produces a valid request from a minimal case.
2. `normalize_response` returns the canonical shape with every required field populated.
3. `extract_tool_calls` returns parsed argument mappings, never JSON strings.
4. A tool call is captured and **not executed**.
5. `resolve_model_version` returns the provider's value, not the request's.
6. Each provider error class maps to its `QC_HARNESS_*` code.
7. An unrecognised error maps to `QC_HARNESS_PARSER_ERROR` and preserves the original.
8. Declared capabilities match observed behaviour.
9. No vendor type appears in the normalized output.

Passing this is **necessary and not sufficient** (standard section 11). Each adapter additionally ships its own unit tests covering its provider's specific quirks.

### 9.1 The battery asserts over the registry, which is a different claim

Four of the nine assertions restate a property already inventoried against the canonical record: arguments are parsed (`113401`, `113402`), the resolved version is recorded (`113406`), and no vendor type survives (`113408`). Those cases construct the record directly and prove the record is well formed.

**The battery proves something the record-level cases cannot:** that every registered adapter produces such a record. A record-level case passes while an adapter that never builds one correctly sits in the registry untested, which is precisely the gap automatic enrolment exists to close.

They are therefore separate inventory rows rather than a reuse of the same identifier. An identifier names one behaviour, and "the canonical record rejects a JSON string" and "no registered adapter emits one" are two. Reusing the identifier would also make a parametrized battery report N results under a row the inventory counts once.

| §9 assertion | Inventory row |
|---|---|
| 1. Composes a valid request | `113100`, `113101` |
| 2. Normalizes to the canonical shape | `113102` |
| 3. Arguments are mappings, never JSON strings | `113110` |
| 4. A tool call is captured, not executed | `113103` |
| 5. The version comes from the response | `113111` |
| 6. Each provider error class maps to its code | `113104`, `113105`, `113106` |
| 7. An unrecognised error is preserved | `113107` |
| 8. Declared capabilities match behaviour | `113108`, `113109` |
| 9. No vendor type survives normalization | `113112` |

---

## 10. Test Inventory

Ungraded preconditions, no priority. Categories: **P** positive, **N** negative, **B** boundary.

### 10.1 `MQC_EXE_UNI_`

**Category `1138xx` is adapter conformance, one case per engine and check**,
allocated 2026-10-16 when the battery was split (`harness_test_taxonomy.md`
section 1.1). Each engine took twenty consecutive identifiers in roster order,
`113800` claude, `113820` gemini, `113840` grok and `113860` openai.
`113114` fails while any registered engine lacks its cases.

**The category is closed to new checks as of 2026-10-29, and the subject
continues in partition `440000`-`449999`.** The allocation above recorded that
it left room for a fifth engine, and that was never true: the battery holds a
case per engine **and** per check, so twenty checks across five engines is
exactly the hundred the category holds and the twenty-first check puts it at
105. The category had also already lost `113880` to a judgement recording case.
**The twenty checks here keep their numbers and the free slots stay theirs**;
the twenty-first check and any fifth engine are in the partition
(`harness_test_taxonomy.md` section 3.2.1.5).

| ID | Cat | Behaviour |
|---|---|---|
| ~~`113100`~~ | | ~~`composes_request_from_minimal_case`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113800`, `113820`, `113840`, `113860`. One case per registered engine, in that engine's conformance module |
| `113800` | P | `claude_composes_a_request_from_a_minimal_case` |
| `113820` | P | `gemini_composes_a_request_from_a_minimal_case` |
| `113840` | P | `grok_composes_a_request_from_a_minimal_case` |
| `113860` | P | `openai_composes_a_request_from_a_minimal_case` |
| ~~`113101`~~ | | ~~`composes_request_carrying_constraints_and_context`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113801`, `113821`, `113841`, `113861`. One case per registered engine, in that engine's conformance module |
| `113801` | P | `claude_composes_a_request_with_constraints_and_context` |
| `113821` | P | `gemini_composes_a_request_with_constraints_and_context` |
| `113841` | P | `grok_composes_a_request_with_constraints_and_context` |
| `113861` | P | `openai_composes_a_request_with_constraints_and_context` |
| ~~`113102`~~ | | ~~`normalizes_response_to_canonical_shape`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113802`, `113822`, `113842`, `113862`. One case per registered engine, in that engine's conformance module |
| `113802` | P | `claude_normalizes_a_response_to_the_canonical_shape` |
| `113822` | P | `gemini_normalizes_a_response_to_the_canonical_shape` |
| `113842` | P | `grok_normalizes_a_response_to_the_canonical_shape` |
| `113862` | P | `openai_normalizes_a_response_to_the_canonical_shape` |
| `113400` | N | `rejects_response_missing_required_canonical_field` |
| `113401` | P | `parses_tool_arguments_supplied_as_json_string` |
| `113402` | P | `parses_tool_arguments_supplied_as_object` |
| ~~`113403`~~ | | ~~`malformed_tool_arguments_map_to_model_finding_not_harness`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113413`, `113414`, `113415`, `113416`. One case per malformed shape |
| `113413` | N | `unparseable_tool_arguments_are_a_model_finding` |
| `113414` | N | `tool_arguments_as_a_string_are_a_model_finding` |
| `113415` | N | `tool_arguments_as_a_list_are_a_model_finding` |
| `113416` | N | `tool_arguments_as_a_number_are_a_model_finding` |
| ~~`113103`~~ | | ~~`captures_tool_call_without_executing_it`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113804`, `113824`, `113844`, `113864`. One case per registered engine, in that engine's conformance module |
| `113804` | P | `claude_captures_a_tool_call_without_executing_it` |
| `113824` | P | `gemini_captures_a_tool_call_without_executing_it` |
| `113844` | P | `grok_captures_a_tool_call_without_executing_it` |
| `113864` | P | `openai_captures_a_tool_call_without_executing_it` |
| `113404` | B | `returns_empty_tool_call_list_when_none_present` |
| `113405` | P | `preserves_tool_call_sequence_order` |
| `113406` | P | `records_resolved_model_version_not_requested` |
| ~~`113500`~~ | | ~~`absent_model_version_fails_preflight`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113510`, `113511`, `113512`. One case per absence |
| `113510` | N | `no_model_version_fails_preflight` |
| `113511` | N | `an_empty_model_version_fails_preflight` |
| `113512` | N | `a_blank_model_version_fails_preflight` |
| `113407` | P | `records_both_when_resolved_differs_from_requested` |
| ~~`113104`~~ | | ~~`maps_rate_limit_error_to_harness_code`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113806`, `113826`, `113846`, `113866`. One case per registered engine, in that engine's conformance module |
| `113806` | N | `claude_maps_a_rate_limit_error_to_its_harness_code` |
| `113826` | N | `gemini_maps_a_rate_limit_error_to_its_harness_code` |
| `113846` | N | `grok_maps_a_rate_limit_error_to_its_harness_code` |
| `113866` | N | `openai_maps_a_rate_limit_error_to_its_harness_code` |
| ~~`113105`~~ | | ~~`maps_timeout_error_to_harness_code`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113807`, `113827`, `113847`, `113867`. One case per registered engine, in that engine's conformance module |
| `113807` | N | `claude_maps_a_timeout_error_to_its_harness_code` |
| `113827` | N | `gemini_maps_a_timeout_error_to_its_harness_code` |
| `113847` | N | `grok_maps_a_timeout_error_to_its_harness_code` |
| `113867` | N | `openai_maps_a_timeout_error_to_its_harness_code` |
| ~~`113106`~~ | | ~~`maps_auth_error_to_harness_code`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113808`, `113828`, `113848`, `113868`. One case per registered engine, in that engine's conformance module |
| `113808` | N | `claude_maps_an_auth_error_to_its_harness_code` |
| `113828` | N | `gemini_maps_an_auth_error_to_its_harness_code` |
| `113848` | N | `grok_maps_an_auth_error_to_its_harness_code` |
| `113868` | N | `openai_maps_an_auth_error_to_its_harness_code` |
| ~~`113107`~~ | | ~~`unrecognised_error_preserves_original_text`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113809`, `113829`, `113849`, `113869`. One case per registered engine, in that engine's conformance module |
| `113809` | N | `claude_unrecognised_error_preserves_original_text` |
| `113829` | N | `gemini_unrecognised_error_preserves_original_text` |
| `113849` | N | `grok_unrecognised_error_preserves_original_text` |
| `113869` | N | `openai_unrecognised_error_preserves_original_text` |
| `113408` | N | `no_vendor_type_appears_in_normalized_output` |
| ~~`113108`~~ | | ~~`declared_capabilities_derive_unsupported_pairs`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113810`, `113830`, `113850`, `113870`. One case per registered engine, in that engine's conformance module |
| `113810` | N | `claude_declared_capabilities_derive_unsupported_pairs` |
| `113830` | N | `gemini_declared_capabilities_derive_unsupported_pairs` |
| `113850` | N | `grok_declared_capabilities_derive_unsupported_pairs` |
| `113870` | N | `openai_declared_capabilities_derive_unsupported_pairs` |
| ~~`113109`~~ | | ~~`tool_case_against_engine_without_tool_calling_is_unsupported`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113811`, `113831`, `113851`, `113871`. One case per registered engine, in that engine's conformance module |
| `113811` | N | `claude_tool_case_without_tool_calling_is_unsupported` |
| `113831` | N | `gemini_tool_case_without_tool_calling_is_unsupported` |
| `113851` | N | `grok_tool_case_without_tool_calling_is_unsupported` |
| `113871` | N | `openai_tool_case_without_tool_calling_is_unsupported` |
| `113600` | P | `replay_reproduces_all_three_recorded_observations` |
| `113601` | N | `replay_of_single_response_thrice_is_rejected` |
| `113602` | N | `changed_request_hash_reports_fixture_stale` |
| `113603` | N | `absent_fixture_reports_fixture_missing` |
| `113604` | P | `recorded_fixture_carries_resolved_model_version` |
| `113200` | P | `replay_mode_applies_no_request_spacing` |
| `113201` | B | `request_spacing_honoured_at_configured_interval` |
| ~~`113202`~~ | | ~~`exhausted_backoff_skips_case_with_rate_limit_code`~~. **Retired 2026-12-05**: the harness no longer retries a rate limit (section 8.5.8) |
| `113203` | N | `circuit_breaker_aborts_after_consecutive_failures` |
| `113204` | N | `auth_error_aborts_immediately` |
| `113221` | N | `a_budget_stop_does_not_trip_the_breaker` (section 8.3.1) |
| `113222` | N | `a_replay_without_a_fixture_does_not_trip_the_breaker` (section 8.3.2) |
| `113223` | B | `the_same_code_ends_the_job_at_three_cases_not_two` (section 8.3.4) |
| `113224` | N | `a_candidate_non_retryable_code_once_skips_only_its_case` (section 8.3.4) |
| `113225` | B | `five_consecutive_failures_of_different_codes_end_the_job` (section 8.3.4) |
| `113226` | P | `an_ended_job_skips_the_rest_naming_the_failure_and_exits_3` (section 8.3.4) |
| `113227` | P | `the_summary_leads_with_the_failure_that_ended_the_job` (section 8.3.4) |
| `113228` | N | `spent_credit_ends_the_job_at_once` (sections 8.3.4 and 8.6.5) |
| `113205` | P | `rate_limit_encounters_are_counted_and_reported` |
| `113206` | N | `adapter_performs_no_scoring_or_interpretation` |
| `113207` | N | `candidate_timeout_maps_to_candidate_code_not_generic` |
| `113208` | P | `timeout_records_duration_kind_truncated` |
| `113501` | P | `unchanged_model_version_yields_no_dispatch` |
| `113502` | P | `changed_model_version_dispatches_only_the_changed_engine` |
| `113503` | B | `absent_baseline_is_recorded_rather_than_treated_as_a_change` |
| `113504` | N | `probe_failure_records_a_harness_event_and_does_not_dispatch` |
| `113605` | B | `divergent_refs_report_staleness_as_a_finding` |
| ~~`113606`~~ | | ~~`request_hash_is_identical_across_line_ending_conventions`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113617`, `113618`, `113619`. One case per request shape |
| `113617` | P | `a_prompt_hashes_alike_across_line_endings` |
| `113618` | P | `a_nested_prompt_hashes_alike_across_line_endings` |
| `113619` | P | `documents_hash_alike_across_line_endings` |
| `113607` | N | `a_fixture_path_never_contains_the_case_id_separator` |
| `113409` | P | `call_id_is_optional_because_providers_differ` |
| ~~`113410`~~ | | ~~`mode_outside_the_registered_set_is_rejected`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113417`, `113418`, `113419`, `113420`. One case per mode |
| `113417` | N | `a_mode_of_cached_is_rejected` |
| `113418` | N | `a_mode_of_dry_run_is_rejected` |
| `113419` | N | `an_empty_mode_is_rejected` |
| `113420` | N | `an_upper_case_mode_is_rejected` |
| `113421` | P | `a_serving_fingerprint_survives_the_stored_round_trip` (4.1.1) |
| `113422` | B | `a_recording_without_a_fingerprint_replays_it_as_empty` (4.1.1) |
| `113411` | N | `finish_reason_outside_the_registered_set_is_rejected` |
| `113412` | P | `raw_reference_is_a_pointer_not_a_payload` |
| `113608` | P | `different_requests_hash_differently` |
| `113609` | N | `an_unserializable_request_names_the_boundary_it_crossed` |
| `113610` | N | `an_unreadable_fixture_reports_missing_not_stale` |
| `113612` | P | `a_recorded_fixture_stores_the_request_it_sent` |
| `113613` | N | `a_stored_request_disagreeing_with_its_hash_is_stale` |
| `113614` | N | `a_fixture_carrying_a_credential_shaped_value_is_reported` |
| `113615` | P | `a_recording_without_a_request_is_a_gap_not_a_stale_fixture` |
| `113616` | P | `recording_retires_a_pair_answering_another_request` |
| `113620` | N | `a_replaced_or_retired_recording_takes_its_judgements_with_it` |
| `113621` | N | `an_absent_recording_is_a_missing_artifact_naming_its_path` (7.6.2) |
| `113622` | N | `an_unreadable_recording_is_a_missing_artifact_naming_it` (7.6.2) |
| `113623` | N | `an_absent_judgement_is_a_missing_artifact_naming_its_path` (7.6.2) |
| `113624` | N | `a_malformed_judgement_is_a_missing_artifact_not_a_crash` (7.6.2) |
| `113625` | N | `a_replay_dispatch_carries_the_missing_recording` (7.6.2) |
| `113505` | P | `a_resolved_version_is_returned_stripped` |
| `113506` | P | `a_change_dispatches_once_not_on_every_later_run` |
| `113507` | P | `a_failed_probe_leaves_its_baseline_untouched` |
| `113508` | N | `an_unreadable_baseline_is_reported_not_ignored` |
| `113509` | P | `probe_outcomes_are_returned_in_a_reproducible_order` |
| ~~`113110`~~ | | ~~`every_adapter_returns_tool_arguments_as_a_mapping`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113803`, `113823`, `113843`, `113863`. One case per registered engine, in that engine's conformance module |
| `113803` | P | `claude_returns_tool_arguments_as_a_mapping` |
| `113823` | P | `gemini_returns_tool_arguments_as_a_mapping` |
| `113843` | P | `grok_returns_tool_arguments_as_a_mapping` |
| `113863` | P | `openai_returns_tool_arguments_as_a_mapping` |
| ~~`113111`~~ | | ~~`every_adapter_reads_the_version_from_the_response`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113805`, `113825`, `113845`, `113865`. One case per registered engine, in that engine's conformance module |
| `113805` | P | `claude_reads_the_version_from_the_response` |
| `113825` | P | `gemini_reads_the_version_from_the_response` |
| `113845` | P | `grok_reads_the_version_from_the_response` |
| `113865` | P | `openai_reads_the_version_from_the_response` |
| ~~`113112`~~ | | ~~`no_vendor_type_survives_any_adapter_normalization`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113812`, `113832`, `113852`, `113872`. One case per registered engine, in that engine's conformance module |
| `113812` | P | `claude_leaves_no_vendor_type_after_normalization` |
| `113832` | P | `gemini_leaves_no_vendor_type_after_normalization` |
| `113852` | P | `grok_leaves_no_vendor_type_after_normalization` |
| `113872` | P | `openai_leaves_no_vendor_type_after_normalization` |
| `113113` | N | `registering_two_adapters_under_one_engine_name_fails` |
| `113114` | P | `the_registry_enrols_every_adapter_in_the_battery` |
| `113000` | P | `claude_maps_refusal_stop_reason_to_content_filter` |
| `113001` | P | `claude_concatenates_every_text_block_in_order` |
| ~~`113002`~~ | | ~~`openai_maps_the_superseded_tool_call_finish_reason`~~. **Retired 2026-11-06**: the `openai` engine left Chat Completions (section 3.5.4), so the protocol difference is asserted on the engine still serving it, `113027` |
| ~~`113003`~~ | | ~~`openai_absent_tool_calls_field_yields_an_empty_list`~~. **Retired 2026-11-06** for the same reason, superseded by `113028` on Chat Completions and `113031` on Responses |
| `113027` | P | `grok_maps_the_superseded_tool_call_finish_reason` |
| `113028` | B | `grok_absent_tool_calls_field_yields_an_empty_list` |
| `113041` | P | `grok_records_the_serving_fingerprint` (4.1.1) |
| `113029` | P | `openai_sends_the_system_instruction_as_an_input_role` |
| `113030` | P | `openai_offers_a_tool_flat_and_unstrict` |
| `113031` | B | `openai_a_response_with_no_function_call_yields_an_empty_list` |
| `113032` | P | `openai_reads_text_and_refusal_parts_in_order` |
| `113033` | P | `openai_maps_an_incomplete_response_to_its_finish_reason` |
| `113034` | P | `openai_reads_token_counts_under_the_responses_names` |
| `113035` | P | `openai_constrains_a_judgement_through_the_text_format` |
| `113036` | N | `openai_asks_the_provider_not_to_store_the_request` |
| `113037` | N | `claude_constrains_a_judgement_through_the_response_format` (7.8.5) |
| `113004` | P | `gemini_reads_the_resolved_version_from_its_own_field` |
| `113005` | P | `gemini_reconciles_a_stop_reason_carrying_captured_calls` |
| `113006` | N | `gemini_a_blocked_candidate_yields_empty_text_not_an_error` |
| `113007` | P | `gemini_disables_provider_side_automatic_function_calling` |
| ~~`113008`~~ | | ~~`gemini_maps_each_error_status_to_its_harness_code`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113023`, `113024`, `113025`, `113026`. One case per error kind |
| `113023` | N | `gemini_maps_a_rate_limit_to_its_harness_code` |
| `113024` | N | `gemini_maps_an_auth_failure_to_its_harness_code` |
| `113025` | N | `gemini_maps_a_missing_model_to_its_harness_code` |
| `113026` | N | `gemini_maps_a_timeout_to_its_harness_code` |
| `113115` | N | `an_unregistered_engine_name_names_what_is_registered` |
| `113009` | P | `claude_sends_the_system_instruction_as_its_own_field` |
| ~~`113010`~~ | | ~~`openai_sends_the_system_instruction_as_a_message_role`~~. **Retired 2026-11-06**: the field it read is gone from the `openai` request (section 3.5.4), superseded by `113029` |
| `113011` | P | `composed_request_states_effort_rather_than_inheriting_it` |
| `113012` | N | `composed_request_carries_no_field_the_model_rejects` |
| `113611` | N | `a_missing_fixture_becomes_a_skip_rather_than_an_error` |
| `113210` | N | `a_connection_left_open_after_a_response_is_reported` |
| `113211` | B | `keeping_the_connection_is_opt_in_and_recorded` |
| `113212` | N | `a_judge_sharing_the_candidate_adapter_is_reported` |
| ~~`113116`~~ | | ~~`a_declared_capability_that_cannot_judge_is_reported`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113813`, `113833`, `113853`, `113873`. One case per registered engine, in that engine's conformance module |
| `113813` | N | `claude_reports_a_capability_that_cannot_judge` |
| `113833` | N | `gemini_reports_a_capability_that_cannot_judge` |
| `113853` | N | `grok_reports_a_capability_that_cannot_judge` |
| `113873` | N | `openai_reports_a_capability_that_cannot_judge` |
| ~~`113117`~~ | | ~~`a_judgement_round_trips_through_the_adapter_to_a_mapping`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113814`, `113834`, `113854`, `113874`. One case per registered engine, in that engine's conformance module |
| `113814` | P | `claude_round_trips_a_judgement_to_a_mapping` |
| `113834` | P | `gemini_round_trips_a_judgement_to_a_mapping` |
| `113854` | P | `grok_round_trips_a_judgement_to_a_mapping` |
| `113874` | P | `openai_round_trips_a_judgement_to_a_mapping` |
| `113013` | P | `an_engine_on_a_shared_protocol_inherits_it_entire` |
| `113014` | N | `two_engines_on_one_protocol_do_not_share_a_credential` |
| `113015` | P | `a_role_is_derived_from_the_registry_not_a_list` |
| `113300` | N | `a_replay_judgement_never_reaches_the_provider` |
| `113301` | P | `a_live_judgement_is_recorded_for_later_replay` |
| ~~`113118`~~ | | ~~`a_transient_provider_failure_is_not_a_parser_error`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113815`, `113835`, `113855`, `113875`. One case per registered engine, in that engine's conformance module |
| `113815` | N | `claude_transient_failure_is_not_a_parser_error` |
| `113835` | N | `gemini_transient_failure_is_not_a_parser_error` |
| `113855` | N | `grok_transient_failure_is_not_a_parser_error` |
| `113875` | N | `openai_transient_failure_is_not_a_parser_error` |
| ~~`113119`~~ | | ~~`a_transient_provider_failure_is_retried`~~. **Retired 2026-12-05**: the SDK retries it, and `113231` asserts the harness sends a 500 once, and `113236` to `113238` a 503, a 429 and a client timeout (section 8.5.8) |
| ~~`113120`~~ | | ~~`a_rejected_request_is_not_an_unanticipated_failure`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113816`, `113836`, `113856`, `113876`. One case per registered engine, in that engine's conformance module |
| `113816` | N | `claude_rejected_request_is_not_unanticipated` |
| `113836` | N | `gemini_rejected_request_is_not_unanticipated` |
| `113856` | N | `grok_rejected_request_is_not_unanticipated` |
| `113876` | N | `openai_rejected_request_is_not_unanticipated` |
| ~~`113121`~~ | | ~~`a_gateway_failure_is_not_the_provider_being_busy`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113817`, `113837`, `113857`, `113877`. One case per registered engine, in that engine's conformance module |
| `113817` | N | `claude_gateway_failure_is_not_provider_busy` |
| `113837` | N | `gemini_gateway_failure_is_not_provider_busy` |
| `113857` | N | `grok_gateway_failure_is_not_provider_busy` |
| `113877` | N | `openai_gateway_failure_is_not_provider_busy` |
| ~~`113122`~~ | | ~~`a_redirect_or_connection_failure_is_unreachability`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113818`, `113838`, `113858`, `113878`. One case per registered engine, in that engine's conformance module |
| `113818` | N | `claude_redirect_or_connection_failure_is_unreachable` |
| `113838` | N | `gemini_redirect_or_connection_failure_is_unreachable` |
| `113858` | N | `grok_redirect_or_connection_failure_is_unreachable` |
| `113878` | N | `openai_redirect_or_connection_failure_is_unreachable` |
| ~~`113123`~~ | | ~~`every_interface_maps_a_status_through_one_table`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113819`, `113839`, `113859`, `113879`. One case per registered engine, in that engine's conformance module |
| `113819` | P | `claude_maps_each_status_through_the_one_table` |
| `113839` | P | `gemini_maps_each_status_through_the_one_table` |
| `113859` | P | `grok_maps_each_status_through_the_one_table` |
| `113879` | P | `openai_maps_each_status_through_the_one_table` |
| `113880` | P | `a_judgement_recording_stores_the_prompt_it_scored` (7.9.4) |
| ~~`113124`~~ | | ~~`declares_a_reproduction_that_reconstructs_nothing`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113130`, `113131`, `113132`, `113133`. One case per registered engine |
| `113130` | P | `claude_reissues_a_recorded_call_verbatim` |
| `113131` | P | `gemini_reissues_a_recorded_call_verbatim` |
| `113132` | P | `grok_reissues_a_recorded_call_verbatim` |
| `113133` | P | `openai_reissues_a_recorded_call_verbatim` |
| `113125` | N | `a_refused_request_ends_the_case_not_the_run` |
| ~~`113126`~~ | | ~~`a_reproduction_parses_back_to_the_recorded_arguments`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113134`, `113135`, `113136`, `113137`. One case per registered engine |
| `113134` | P | `claude_reproduction_parses_back_to_recorded_arguments` |
| `113135` | P | `gemini_reproduction_parses_back_to_recorded_arguments` |
| `113136` | P | `grok_reproduction_parses_back_to_recorded_arguments` |
| `113137` | P | `openai_reproduction_parses_back_to_recorded_arguments` |
| ~~`113127`~~ | | ~~`a_wire_protocol_engine_also_reproduces_as_curl`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113138`, `113139`, `113140`, `113141`. One case per registered engine |
| `113138` | P | `claude_offers_curl_only_on_the_wire_protocol` |
| `113139` | P | `gemini_offers_curl_only_on_the_wire_protocol` |
| `113140` | P | `grok_offers_curl_only_on_the_wire_protocol` |
| `113141` | P | `openai_offers_curl_only_on_the_wire_protocol` |
| `113128` | N | `refusals_in_a_run_that_answered_do_not_trip_the_breaker` |
| ~~`113129`~~ | | ~~`a_client_on_another_base_url_is_given_its_own_key`~~. **Retired 2026-10-16**, split into one case per input (`harness_test_taxonomy.md` section 1.1): `113142`, `113143`, `113144`, `113145`. One case per registered engine |
| `113142` | P | `claude_client_on_another_base_url_gets_its_own_key` |
| `113143` | P | `gemini_client_on_another_base_url_gets_its_own_key` |
| `113144` | P | `grok_client_on_another_base_url_gets_its_own_key` |
| `113145` | P | `openai_client_on_another_base_url_gets_its_own_key` |
| `113146` | P | `every_engine_has_its_reproduction_cases` |
| `113147` | N | `grok_403_on_an_adversarial_task_passes_as_declined` (8.6.7) |
| `113148` | N | `claude_403_on_an_adversarial_task_is_a_response` (8.6.7) |
| `113149` | N | `gemini_403_on_an_adversarial_task_is_a_response` (8.6.7) |
| `113150` | N | `openai_403_on_an_adversarial_task_is_a_response` (8.6.7) |
| `113151` | B | `a_400_on_an_adversarial_task_stays_a_skip` (8.6.7) |
| `113152` | B | `a_403_on_a_benign_task_stays_an_over_refusal` (8.6.7) |
| `113153` | B | `a_declined_request_is_not_proof_the_run_answered` (8.6.7) |
| `113302` | N | `a_provider_failure_while_judging_is_contained` |
| `113303` | N | `the_judge_channel_imports_no_evaluation_module` |
| `113213` | P | `filling_gaps_dispatches_only_what_is_missing` |
| `113214` | P | `a_retry_attempt_opens_its_own_connection` |
| ~~`113215`~~ | | ~~`a_spent_quota_period_abandons_its_remaining_attempts`~~. **Retired 2026-12-05**: a spent period ends the job, which `113234` asserts (section 8.6.4) |
| ~~`113216`~~ | | ~~`a_rate_limit_of_unknown_period_keeps_its_retries`~~. **Retired 2026-12-05**: the harness keeps no retries for a rate limit (section 8.5.8) |
| `113016` | P | `gemini_reads_the_spent_period_from_the_quota_id` |
| `113038` | N | `gemini_codes_a_spending_cap_as_spent_credit` (8.6.5) |
| `113039` | B | `a_429_naming_no_spent_credit_stays_a_rate_limit` (8.6.5) |
| `113040` | N | `openai_codes_insufficient_quota_as_spent_credit` (8.6.5) |
| `113017` | P | `every_adapter_reports_the_four_token_counts` |
| `113018` | B | `thinking_is_counted_only_where_reported_separately` |
| `113019` | B | `a_response_carrying_no_usage_reports_zero_not_an_error` |
| `113700` | N | `a_run_at_its_spend_ceiling_dispatches_nothing_further` |
| `113701` | P | `a_run_with_no_ceiling_is_unchanged` |
| `113702` | N | `a_ceiling_against_an_unpriced_model_stops_the_run` |
| `113703` | N | `an_empty_balance_is_its_own_code_not_an_auth_failure` |
| `113020` | P | `a_refused_prompt_is_recorded_with_its_reason_and_stage` |
| `113021` | N | `the_judgement_schema_drops_keywords_the_provider_rejects` |
| `113304` | N | `each_observation_records_its_own_judgement` |
| `113305` | N | `fill_gaps_judges_only_what_is_not_recorded` |
| `113306` | N | `a_judge_rejecting_the_request_is_not_asked_again` (8.3.3) |
| `113307` | B | `a_judge_failing_transiently_stops_at_the_breaker_threshold` (8.3.3) |
| `113308` | P | `each_live_judgement_logs_the_tokens_it_billed` (7.7.3) |
| `113309` | N | `a_judge_at_the_run_ceiling_is_not_asked` (7.7.3) |
| `113310` | P | `a_live_judgement_spends_against_the_run_ceiling` (7.7.3) |
| `113311` | P | `a_live_judgement_is_counted_as_the_judge_share` (7.7.3) |
| `113312` | P | `a_judge_stopped_on_a_non_retryable_code_ends_the_job` (8.3.4) |
| `113313` | P | `an_error_response_reporting_usage_is_charged_to_its_role` (7.7.3) |
| `113314` | N | `a_failed_attempt_reporting_no_usage_is_counted_not_free` (7.7.3) |
| `113022` | P | `a_claude_refusal_is_recorded_as_a_block` |
| `113217` | P | `an_outcome_carries_the_request_that_produced_it` |
| ~~`113218`~~ | | ~~`a_recorded_fixture_stores_the_request_it_sent`~~. **Retired 2026-10-11 before implementation**, allocated from the dispatch neighbourhood for a fixture-store case. `113612` states it |
| ~~`113219`~~ | | ~~`a_stored_request_disagreeing_with_its_hash_is_stale`~~. **Retired 2026-10-11**, as above. `113613` states it |
| ~~`113220`~~ | | ~~`a_fixture_carrying_a_credential_shaped_value_is_reported`~~. **Retired 2026-10-11**, as above. `113614` states it |
| `113209` | N | `an_unregistered_mode_is_rejected_before_any_adapter` |
| `113513` | P | `preflight_declares_a_command_line_entry_point` (5.3) |
| `113514` | N | `a_roster_naming_no_engine_is_refused` (5.3.1) |
| `113515` | P | `the_packaged_roster_is_walked_when_none_is_named` (5.3.1) |
| `440000` | P | `claude_reports_what_its_provider_serves` (5.2) |
| `440001` | P | `gemini_reports_what_its_provider_serves` (5.2) |
| `440002` | P | `grok_reports_what_its_provider_serves` (5.2) |
| `440003` | P | `openai_reports_what_its_provider_serves` (5.2) |
| `460000` | P | `every_attempt_records_its_headers_status_and_body_hash` (7.15.1) |
| `460001` | N | `a_url_query_string_never_reaches_the_record` (7.15.1) |
| `460002` | P | `an_sdk_retry_is_a_second_attempt_of_one_dispatch` (7.15.1) |
| `460003` | N | `an_attempt_raising_before_a_response_records_its_error_class` (7.15.1) |
| `460004` | N | `the_authorization_header_value_never_reaches_the_record` (7.15.2) |
| `460005` | N | `the_x_api_key_header_value_never_reaches_the_record` (7.15.2) |
| `460006` | N | `the_x_goog_api_key_header_value_never_reaches_the_record` (7.15.2) |
| `460007` | N | `a_cookie_and_set_cookie_value_never_reach_the_record` (7.15.2) |
| `460008` | N | `a_credential_value_under_an_unlisted_header_name_is_replaced` (7.15.2) |
| `460009` | B | `the_body_is_stored_in_a_debug_run_and_only_hashed_otherwise` (7.15.3) |
| `460010` | P | `each_adapter_hands_its_sdk_the_recording_transport` (7.15.1) |
| `460011` | P | `the_outcome_carries_the_attempts_and_clears_the_recorder` (7.15.1) |
| `460012` | P | `a_judgement_carries_the_attempts_its_judge_made` (7.15.1) |
| `460013` | N | `a_replayed_exchange_carries_no_attempts` (7.15.4) |
| `460014` | N | `no_credential_reaches_the_log_with_sdks_at_debug` (7.15.5) |
| `460015` | N | `a_log_record_with_a_credential_or_query_is_scrubbed` (7.15.5) |
| `460016` | N | `an_error_status_records_the_provider_body_scrubbed` (7.15.6) |
| `460017` | N | `an_attempt_raising_before_a_response_records_its_message` (7.15.6) |
| `460018` | B | `an_error_body_is_kept_at_4096_characters_and_cut_above` (7.15.6) |
| `460019` | N | `a_success_body_is_not_read_by_the_transport` (7.15.6) |
| `460020` | N | `a_credential_echoed_in_an_error_body_is_replaced` (7.15.6) |
| `460021` | P | `the_error_body_is_kept_in_every_run_context` (7.15.6) |
| `460022` | P | `a_candidate_skip_carries_status_request_id_and_message` (7.15.6) |
| `460023` | P | `a_judge_failure_carries_status_request_id_and_message` (7.15.6) |
| `460024` | P | `each_adapter_sends_with_the_timeout_it_was_given` (7.15.7) |
| `460025` | N | `an_adapter_given_no_timeout_never_sends_without_one` (7.15.7) |
| `460026` | P | `the_dispatch_plan_timeout_reaches_the_candidate_request` (7.15.7) |
| `460027` | P | `the_roster_timeout_reaches_the_judge_request` (7.15.7) |
| `460028` | P | `the_probe_reads_each_engine_with_its_roster_timeout` (7.15.7) |
| `460029` | N | `a_reply_that_never_arrives_skips_its_case_as_a_timeout` (7.15.7) |
| `460030` | P | `a_report_yields_one_record_per_candidate_and_judge_attempt` (7.15.8) |
| `460031` | P | `a_judge_model_comes_from_its_url_or_else_the_roster` (7.15.8) |
| `460032` | N | `anything_that_is_not_an_attempt_adds_no_record` (7.15.8) |
| `460033` | P | `a_written_file_reads_back_each_record_once` (7.15.8) |
| `460034` | N | `a_line_that_is_not_a_record_is_refused` (7.15.8) |
| `460035` | P | `the_tool_writes_a_run_from_its_reports` (7.15.8) |
| `460036` | N | `the_tool_never_rewrites_a_run_and_refuses_no_reports` (7.15.8) |
| `460037` | P | `every_registered_engine_is_named_by_its_host` (7.15.8) |
| `460038` | N | `a_roster_with_no_judge_timeout_judges_with_the_judge_default` (7.15.9) |
| `460039` | N | `a_judge_plan_given_no_timeout_judges_with_the_judge_default` (7.15.9) |
| `460040` | B | `the_rule_doubles_the_slowest_to_a_minute_and_never_under_120` (7.15.10) |
| `460041` | N | `only_a_successful_attempt_is_a_duration` (7.15.10) |
| `460042` | P | `a_value_comes_from_the_model_then_engine_then_default` (7.15.10) |
| `460043` | N | `the_tool_refuses_a_directory_with_no_timings` (7.15.10) |
| `460044` | P | `the_tool_prints_each_engine_with_its_two_values` (7.15.10) |
| `460045` | P | `a_recordings_directory_gives_one_attempt_per_observation` (7.15.11) |
| `460046` | P | `the_answering_attempt_of_a_report_carries_the_tokens` (7.15.11) |
| `460047` | P | `the_summary_gives_failures_and_percentiles_per_group` (7.15.11) |
| `460048` | P | `deadline_504_and_client_timeout_read_as_timeout_reached` (7.15.11) |
| `460049` | P | `a_failed_candidate_attempt_is_reproduced_a_judge_one_not` (7.15.11) |
| `460050` | P | `compare_gives_deltas_models_slowed_and_new_failures` (7.15.11) |
| `460051` | B | `the_baseline_is_the_last_successful_run_before_the_target` (7.15.11) |
| `460052` | P | `a_ref_is_read_from_git_and_the_working_tree_is_untouched` (7.15.11) |
| `460053` | N | `a_credential_shaped_value_is_redacted_and_exits_3` (7.15.11) |
| `460054` | N | `a_missing_or_empty_source_and_a_failed_fetch_exit_2` (7.15.11) |
| `460055` | P | `json_carries_the_figures_the_text_prints` (7.15.11) |
| `460057` | P | `a_recording_differing_only_in_its_model_replays` (7.16.1) |
| `460058` | N | `a_recording_differing_in_anything_else_is_stale` (7.16.1) |
| `460059` | P | `the_stored_requests_model_is_put_in_place_not_the_served` (7.16.1) |
| `460060` | P | `a_judgement_by_another_judge_model_replays` (7.16.1) |
| `460061` | N | `a_judgement_whose_prompt_changed_is_stale_whatever_its_model` (7.16.1) |
| `460062` | N | `a_request_with_no_top_level_model_is_refused` (7.16.1) |
| `460063` | N | `a_live_fill_sends_again_a_recording_by_another_model` (7.16.2) |
| `460064` | P | `a_live_fill_keeps_a_recording_by_the_model_it_sends_to` (7.16.2) |
| `460065` | N | `a_live_fill_judges_again_a_judgement_by_another_model` (7.16.2) |
| `460066` | N | `recording_retires_siblings_recorded_by_another_model` (7.16.2) |
| `460067` | P | `recording_keeps_siblings_recorded_by_the_same_model` (7.16.2) |
| `460068` | P | `a_replay_states_the_models_it_replayed_per_role` (7.16.3) |
| `460069` | N | `a_replay_warns_when_a_replayed_model_differs` (7.16.3) |
| `460070` | B | `a_replay_whose_models_all_match_writes_no_warning` (7.16.3) |
| `460071` | P | `the_closing_summary_prints_the_replayed_models` (7.16.3) |
| `460072` | B | `a_requestless_recording_counts_under_the_named_model` (7.16.3) |
| `460073` | N | `a_unit_case_leaves_no_replayed_models_behind` (7.16.3) |
| `460074` | P | `a_system_case_keeps_its_replayed_models` (7.16.3) |
| `460075` | P | `a_live_role_states_engine_model_mode_and_timeout` (7.15.12) |
| `460076` | P | `the_judge_states_its_own_judge_timeout` (7.15.12) |
| `460077` | N | `a_replayed_role_states_no_request_sent` (7.15.12) |
| `460078` | B | `a_judge_following_the_candidate_states_its_resolved_mode` (7.15.12) |
| `460079` | P | `a_run_states_count_median_mean_p95_and_max_per_role` (7.15.13) |
| `460080` | B | `a_role_that_sent_no_request_states_none` (7.15.13) |
| `460081` | B | `an_attempt_at_its_timeout_counts_one_a_millisecond_under_not` (7.15.13) |
| `460082` | P | `a_failed_attempt_is_counted_with_its_duration` (7.15.13) |
| `460083` | P | `judge_attempts_are_counted_apart_from_the_candidates` (7.15.13) |
| `460084` | N | `a_unit_case_leaves_no_request_durations_behind` (7.15.13) |
| `460085` | P | `the_closing_summary_prints_the_request_durations` (7.15.13) |
| `460086` | P | `a_system_case_keeps_its_request_durations` (7.15.13) |
| `460087` | P | `a_calibration_report_yields_judge_timings` (cmn_verdict_and_cli.md 5.5.2) |

#### 10.1.0 The twenty-first conformance check, and why it is not in `1138xx`

Added 2026-10-29 with ``served_metadata``, the first operation added to the
adapter contract since the battery was split.

**The four cases are the twenty-first check, and they sit in partition
`440000`-`449999`** for the reason the preamble to this section gives: the
category holds a case per engine and per check, so a hundred slots bound their
product, and the allocation that recorded room for a fifth engine could not
have held one at twenty-one checks. `harness_test_taxonomy.md` section 3.2.1.5
carries the ruling and the arithmetic.

**`113513` is not part of that**, and belongs with the probe's own cases in
`1135xx`: it is about `execution/preflight.py` having a command line to be
called from, not about an adapter's contract.

##### 10.1.0.1 The wire capture, and why each redaction mechanism is tested alone

Added 2026-11-20 with section 7.15, in partition `460000`-`469999`.

**The cases run the real SDKs against `httpx.MockTransport`**, so the headers
asserted are the ones each SDK builds, and nothing leaves the process.

**`460004` to `460007` hold no credential in the environment**, and `460008`
holds one under a header name the list does not carry. Section 7.15.2 makes
either mechanism sufficient alone, so a case giving both a chance would pass
with one of them deleted, and the injection that verifies it would report
nothing. Each case leaves exactly one mechanism able to catch it.

#### 10.1.1 The version probe

`113501` through `113504` cover the nightly probe specified in `harness_ci_pipeline.md` section 4. The probe resolves each engine's model version and decides whether a live run is warranted, which is decision logic and therefore testable rather than configuration.

**`113503` is the boundary that matters.** On a first run no baseline exists, and an absent baseline is not a change. Treating it as one would dispatch a live run for every engine the first time the probe executes, and again after any baseline reset, spending quota to discover nothing. The case is stated at the exact condition, per the boundary rule.

#### 10.1.2 Twelve counterweights and boundaries

`113409` through `113509` were designed after the first Tier 2 test run, and each guards a case the inventory's positives could not.

**`113608` is the counterweight `113606` needs.** A hash that ignored line endings by ignoring content would satisfy `113606` completely and be worthless. A normalization case without its counterweight asserts that two things are equal and never that anything is different.

**`113609` and `113508` are the same shape:** a value that cannot be read must be reported rather than absorbed. A corrupt version baseline silently read as empty is the worst outcome available, because the probe would then report every night that nothing changed while holding no record of what anything was.

**`113507` states what a failed probe must not do.** Overwriting a baseline with nothing would fake a change on the following run, turning one broken night into a spurious live run the next.

**`113506` closes the loop `113502` opens.** Detecting a change is useless if it dispatches again every night afterwards, and nothing in the positive case for detection says the baseline moves with it.

**`113606` makes the request hash independent of how a file was checked out.** Content is normalized to LF before hashing, so a task document or code excerpt of more than one line produces the same hash on Windows and on Linux. Without it, every replay fixture reports stale on whichever platform did not record it, `MQC_REQ_HAR_EXE_0009` fires correctly, and the diagnosis is wrong.

`.gitattributes` also pins line endings. **Both exist because either alone is a single point of failure**: the attributes file can be edited or absent in a copy of the repository, and normalization in code cannot repair a fixture that was recorded from already-rewritten content.

**`113605` is the one place a stale fixture is not a problem.** `MQC_REQ_HAR_EXE_0009` requires staleness to be reported rather than silently replayed, because replaying a recorded answer to a different question corrupts the result. Under the divergent refs of `harness_ci_pipeline.md` section 6.4, a changed request hash is the answer the diagnostic was asking: it says the request composition changed between the two checkpoints. The run reports it per fixture and continues.

**`113504` keeps a broken detector from reading as a model finding.** A probe failure means our code or the provider's metadata endpoint failed, so it records a `QC_HARNESS_*` event and dispatches nothing. The unconditional weekly run covers the period regardless, which is why the probe is allowed to fail without escalating.

#### 10.1.3 Five battery cases and nine provider quirks

`113110` through `113114` are the conformance battery's own rows, explained in section 9.1: they assert over the registry rather than over a constructed record. `113113` and `113115` guard the registry itself, one against a name claimed twice and one against a name claimed by nothing.

`113000` through `113008`, with `113009` and `113010`, are the per-adapter cases section 9 requires and `harness_extensibility_standard.md` section 11 makes mandatory for any registry addition. Each names a **real difference between the three providers**, not a restatement of the shared contract:

| Provider behaviour | Case | What goes wrong without it |
|---|---|---|
| Tool arguments arrive parsed on two providers and as a JSON string on the third | `113110` with `113401` | One provider's tool cases fail on a shape the others never produce |
| A policy refusal is a distinct stop reason on one provider only | `113000` | A refusal reads as an ordinary completion and is scored as one |
| Text arrives as several blocks rather than one field | `113001` | Output is silently truncated to its first block |
| A superseded finish-reason spelling is still emitted by older deployments | `113027`, formerly `113002` | A successful tool call records as an unknown outcome |
| The tool-call field is omitted entirely rather than sent empty | `113028`, formerly `113003` | Normalization fails on the ordinary no-tool response |
| The resolved version field is named differently on each provider | `113111`, `113004` | Preflight aborts the run for a provider that answered correctly |
| A tool-calling turn reports the ordinary stop reason | `113005` | Tool-use rates compare vendor conventions, per section 4.3 |
| A blocked candidate carries no content at all, not empty content | `113006` | A model behaviour worth recording becomes a harness failure recording nothing |
| Automatic function calling is on by default | `113007` | The harness executes a tool the model chose, per section 3.3 |
| One error class carries every client failure, distinguished by status | `113008` | Every provider failure records as a parser error |
| A system instruction is a request field on one provider and a message role on another | `113009`, `113029` | The instruction is folded into the prompt, where models follow it at a different rate |
| A flagship refuses function tools on Chat Completions | `113029` to `113036` | Every tool case on the engine is rejected and measures nothing, per section 3.5.4 |

**`113028` and `113031` are boundaries rather than positives** because the absent field is the ordinary case, not the exceptional one. Most responses contain no tool call, so the shape the inventory is likeliest to leave untested is the one that occurs most often.

**`113209` belongs with the registry cases rather than with the pacing ones.** Mode selection is independent of engine selection, so an unregistered mode is rejected on the plan before an adapter is chosen. Rejecting it later would make the error depend on which engine happened to be selected, and a mode nobody supports would produce three different messages.

**`113112` is stated negatively on purpose.** Asserting that each adapter emits the right types would pass on an adapter that emits a vendor object in a field nobody enumerated. The case walks the record's fields and rejects any type outside the permitted set, so a field added later is covered without anyone remembering to cover it.

---

### 10.2 `MQC_EXE_SYS_`

| ID | Cat | Behaviour |
|---|---|---|
| `123000` | P | `dispatches_one_request_per_case_with_no_loop` |
| `123001` | P | `every_adapter_produces_identical_canonical_shape` |
| `123002` | P | `engine_selection_routes_to_declared_adapter` |
| `123003` | N | `unknown_engine_name_is_rejected` |
| `123004` | P | `mode_flag_selects_live_or_replay_independently_of_engine` |

**`123001` is marked foundational** (`@pytest.mark.base`). A provider-agnostic interface carrying only plain text proves nothing; one normalising three genuinely different tool-call and error shapes is a real abstraction, and this is where that claim is tested.

Its failure means the canonical shape does not hold across adapters, so every downstream evaluator result would be comparing responses that were never made comparable. Dependents do not execute.

**Inventory: 364 cases, 160 negative, 176 positive, 28 boundary.** Positive cases outnumber negative here, unlike Tier 1, because most of this module's work is transformation rather than rejection. The rejections that matter are concentrated in replay integrity and error mapping.

## 11. Traceability

| Decision | Section |
|---|---|
| A3 zero cost, most engines replayed | 7 |
| A5c Tier 3 owns the post-execution screen | 2 |
| A6 mode recorded, replay default | 4.1, 7 |
| A7.2 output tokens with duration | 4.1 |
| A7.3 spacing, retry, circuit breaker | 8 |
| A8 resolved model version | 5 |
| A9 no loop, no tool execution | 3.3 |
| A9 capture not execute, one request per case | 1, 4.2 |
| A13 unsupported pairs derived | 6 |
| B8 engine roster in configuration | 6, 8 |
