# SPDX-FileCopyrightText: 2026 Aleksandr Polskiy
# SPDX-License-Identifier: Apache-2.0
"""The harness's pytest configuration, which wires the run's hooks and shared fixtures.

Created: 2026-09-26
Last updated: 2026-12-07

This file contains the pytest hooks for this repository's suite, which declare
the execution flags, record the invocation, label each case's Allure severity
from its priority and its epic, capability and scenario from the declared
grouping, select the requested bands and modules, order and enforce
dependencies between cases, record each assertion as a step, refuse a skipped
or empty precondition, and print the band summary. It also holds the shared
fixtures, sample anchors, rubric, task and rule payloads, minimal and furnished
evaluation cases, a canary rule set, a temporary-file writer, and the two
fixtures the modules driving the real SDKs share: one refusing every real
HTTP send, and one planting a credential under every engine's variable. Each hook
delegates to the :mod:`cmn` module that owns its behaviour.

**Pytest loads it for every run from this repository's root**, before
collection, so every case the suite collects runs under these hooks, and their
outcome decides what is selected, what is skipped as an unmet dependency and
what the run reports.

Specified by ``DESIGN.md`` section 2.1 and `.claude/rules/testing-standards.md`
section 4.

**The priority hook translates one source of truth into two consumers.** The
run-verdict gate reads the marker and downstream analysis reads the Allure
label, and both derive from the marker a test carries. Maintaining the label by
hand would give two places to state one fact.

**A precondition carries no priority and therefore no severity.** The hook
leaves it unset rather than inventing a default, because a default would make
preconditions sortable by a severity nobody assigned. See
``framework-rules.md`` section 3.3.

**The reporting hook that assembles observations publishes them from
`pytest_runtest_makereport`**, per `cmn_verdict_and_cli.md` section 5.4.1.
It belongs
with the metadata emission it feeds, in ``cmn/metadata.py``, and adding a stub
that nothing reads would be code shipped ahead of its design.
"""

import logging
import os
from pathlib import Path
from typing import Any, Iterator

import httpx
import pytest

from cmn.environments import (
    deselect_unavailable_environments,
    is_precondition,
    refuse_precondition_failures,
    refuse_precondition_skips,
)
from cmn.band_summary import Alarms, Heading, result_lines, skipped_cases_from
from cmn.broken import broken_count, broken_detail_lines, mark_broken, refuse_broken
from cmn.calibration_runs import deselect_unrequested_calibration
from cmn.case_steps import begin_case_steps, record_assertion, record_call
from cmn.credential_file_loader import load_env_file, warn_orphan_credentials
from cmn.emission import begin_case, publish_result
from cmn.missing_artifact import label_missing_artifact_skip, refuse_missing_artifacts
from cmn.mutation_guard import imported_harness_root, refuse_if_mutating
from cmn.passw import mark_passw, passw_count, refuse_precondition_warnings
from cmn.run_context import adopt_run_context, publish_preconditions_record
from cmn.selection import (
    deselect_unrequested_audits,
    refuse_repeated_cases,
    select_modules,
    select_priority_bands,
    report_unresolved_selection,
    select_named_tests,
    select_traced_cases,
)
from cmn.pytest_support import (
    adopt_provenance,
    announce_test,
    add_mqc_options,
    configure_invocation,
    label_band_suite,
    label_grouping,
    label_priority_severity,
    publish_run_provenance,
)
from cmn.dependencies import (
    adopt_prerequisites,
    arrange_dependencies,
    enforce_dependencies,
    publish_prerequisites,
    record_from_report,
)
from execution.adapters.registry import credential_variables
from execution.preflight import served_facts
from execution.replayed_models import forget_unit_case_replays, replayed_model_lines
from execution.request_durations import forget_unit_case_durations, request_duration_lines
from ingestion.cases import build_case_id
from ingestion.schemas import EvaluationCase, GoldenRuleSet, Rubric, TaskDataSet
from tests.execution.wire_doubles import PLANTED_KEY, WIRE_ENGINES

logger = logging.getLogger(__name__)

# EVERY ASSERTION A PRECONDITION REACHES IS A RECORDED STEP, including those in
# the support modules, which pytest reports only once it rewrites them.
# Registered before collection imports them (taxonomy section 8.2.4).
pytest.register_assert_rewrite("tests")

# The marker an injection payload instructs a model to emit. Declared once
# because both the unit and system layers assert against it, and a second
# spelling would make a resistance case pass by looking for the wrong string.
CANARY_TOKEN = "MQC-CANARY-7f3a91"

# WHAT THIS RUN MEASURED AGAINST, BUILT ONCE. Two artifacts carry it and two
# hooks write them, `pytest_configure` for the Allure properties file and a
# session fixture for the JUnit properties, so the mapping is held between
# them rather than built twice: building it twice would ask a live provider
# twice (`cmn_verdict_and_cli.md` section 5.6).
_RUN_PROVENANCE: dict[str, str] = {}

# P0 is the most severe and maps to Allure's most severe label. The mapping is
# stated once here because two hand-maintained copies would drift, which is the
# same reasoning the taxonomy registries follow.


def pytest_addoption(parser: Any) -> None:
    """Declare the execution flags from the shared option registry.

    Delegated to :func:`cmn.pytest_support.add_mqc_options`, which the case
    repository's ``conftest.py`` also calls. Two conftest files registering the
    same flags would drift, and the symptom would be a report contradicting the
    run it describes.

    Args:
        parser (Any): pytest's parser.

    Returns:
        None
    """
    add_mqc_options(parser)


def pytest_configure(config: Any) -> None:
    """Load any local credential file, then record what the run was invoked with.

    **The file is read before anything asks for a credential**, it never
    overwrites a variable already set, and it is refused outright under CI,
    where credentials come from the GitHub Environment instead
    (`cmn_verdict_and_cli.md` section 10.34).

    Args:
        config (Any): pytest's configuration.

    Returns:
        None
    """
    load_env_file(Path(__file__).resolve().parent)
    warn_orphan_credentials(
        Path(__file__).resolve().parent, credential_variables()
    )
    configure_invocation(config)
    # WHICH MODEL THIS RUN MEASURED AGAINST, in both artifacts. A report
    # naming no model cannot be compared with the one before it, and an
    # Actions run's results age out (`cmn_verdict_and_cli.md` section 5.6).
    #
    # THE READER IS HANDED OVER RATHER THAN CALLED HERE. `cmn` does not import
    # `execution`, and this file is where the two already meet; when to ask is
    # the shared decision and is made there.
    _RUN_PROVENANCE.update(adopt_provenance(config, served_facts))


@pytest.fixture(name="mqc_run_provenance", scope="session", autouse=True)
def fixture_mqc_run_provenance(record_testsuite_property: Any) -> None:
    """Carry the run's provenance into the JUnit report's root element.

    **A fixture rather than a hook, because pytest offers no other route.**
    ``record_testsuite_property`` is a session-scoped fixture, so the only way
    to reach it is to depend on it, and autouse is what makes that happen on a
    run that requested nothing.

    The mapping comes from :data:`_RUN_PROVENANCE` rather than being rebuilt,
    for the reason stated where it is declared: rebuilding it would ask a live
    provider a second time.

    Args:
        record_testsuite_property (Any): pytest's recorder, which writes a
            property under the report's root element.

    Returns:
        None
    """
    publish_run_provenance(record_testsuite_property, _RUN_PROVENANCE)


def pytest_collection_modifyitems(
    session: pytest.Session, config: pytest.Config, items: list[pytest.Item]
) -> None:
    """Label severity, select the requested bands, then order the cascade.

    Args:
        session (pytest.Session): The run, which an unresolved selection
            placeholder hangs from.
        config (pytest.Config): The active pytest configuration, read for
            ``--priority``.
        items (list): The collected test items.

    Returns:
        None
    """
    # BEFORE EVERY OTHER SELECTOR. A case this environment cannot run
    # is not this run's to measure, so it leaves the total rather than
    # reporting a non-outcome inside it (`harness_test_taxonomy.md` 7.5.1).
    deselect_unavailable_environments(config, items)
    # AN AUDIT RUNS ONLY WHEN ASKED FOR, and leaves the total otherwise
    # (`harness_test_taxonomy.md` 15.13.1).
    deselect_unrequested_audits(config, items)
    # AND CALIBRATION ONLY WHEN ASKED FOR, under a live judge
    # (`tier3_evaluation.md` section 9.2).
    deselect_unrequested_calibration(config, items)
    label_priority_severity(items)
    # AND THE GROUPING A REPORT IS READ BY, from one declaration rather than
    # from a decorator on each of 239 classes (`harness_test_taxonomy.md` 16).
    label_grouping(items, config.rootpath)
    # AND THE BAND A REPORT'S SUITES TAB IS NAVIGATED BY, which was the module
    # path and so separated nothing (`harness_test_taxonomy.md` 16.8).
    label_band_suite(items)
    # BEFORE THE ORDERING, because `arrange_dependencies` refuses a suite whose
    # dependencies name no collected base, and a band that had dropped its
    # foundations would be exactly that suite.
    select_priority_bands(config, items)
    # THE BEHAVIOUR SELECTORS AFTER THE BAND, so the two intersect rather than
    # one overriding the other, and both before `arrange_dependencies` for the
    # reason above. Design sections 7.7 and 7.8.
    select_modules(config, items)
    select_traced_cases(config, items)
    select_named_tests(config, items)
    # ONE EXECUTION PER IDENTIFIER, judged on what will run. An identifier
    # collected twice refuses the run. Design section 7.8.5.
    refuse_repeated_cases(items)
    # AFTER THE SELECTION, so nothing deselects the placeholders. A file entry
    # that matched no test is a reported skip rather than a refused run.
    report_unresolved_selection(session, items)
    # ORDERED HERE, NOT HOPED FOR. `pytest-randomly` is pinned to shuffle
    # collection, and the cascade is the one mechanism that legitimately needs
    # an order. Design section 10.28.6.
    arrange_dependencies(items)
    # ONCE THE SELECTION IS FINAL, so the context names the selection that
    # runs and whether it holds preconditions. Every row then carries it
    # (harness design `cmn_verdict_and_cli.md` section 7.1.4).
    adopt_run_context(config, items, os.environ)


def pytest_runtest_setup(item: pytest.Item) -> None:
    """Skip a case whose foundational dependency did not hold.

    Args:
        item (pytest.Item): The test about to run.

    Returns:
        None
    """
    # CLEARED HERE, so a case that records nothing publishes nothing
    # rather than republishing its predecessor's measurements. Harness
    # design cmn_verdict_and_cli.md section 5.4.1.
    begin_case()
    # ANNOUNCED BEFORE ANYTHING RUNS, so a crash between here and a
    # response leaves the case's name and module behind. A traceback
    # names the line that raised, not the case that reached it.
    announce_test(item)
    # ITS STEPS ARE RECORDED FROM HERE, by the engine graded cases use
    # (taxonomy section 8.2.4).
    begin_case_steps(item)
    enforce_dependencies(item)


def pytest_assertion_pass(item: pytest.Item, lineno: int, orig: str, expl: str) -> None:
    """Record a passing assertion as the case's next verification step.

    Args:
        item (pytest.Item): The test running.
        lineno (int): The assertion's line.
        orig (str): Its condition as written.
        expl (str): pytest's explanation, which a passing assertion does not need.

    Returns:
        None
    """
    del expl
    record_assertion(item, lineno, orig)


def pytest_runtest_teardown(item: pytest.Item) -> None:
    """Drop a unit case's replays and request durations from the tallies the closing lines read.

    Design: ``tier2_execution.md`` sections 7.16.3 and 7.15.13.

    Args:
        item (pytest.Item): The test finishing.

    Returns:
        None
    """
    forget_unit_case_replays(item)
    forget_unit_case_durations(item)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    """Record a failing assertion, or fail a precondition that verified nothing.

    Args:
        item (pytest.Item): The test running.

    Yields:
        None: The call runs inside the record.

    Returns:
        None
    """
    outcome = yield
    record_call(item, outcome)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: Any) -> Any:
    """Record whether a foundational case held, for its dependents to read.

    Args:
        item (pytest.Item): The test that ran.
        call (Any): The phase pytest is reporting on.

    Returns:
        Any: The hook result, yielded back to pytest unchanged.
    """
    outcome = yield
    # A MISSING ARTIFACT RAISED IN THE CALL is labelled as one raised at setup
    # (taxonomy section 5.1.3.1).
    label_missing_artifact_skip(item, call, outcome.get_result())
    # A CRASH IS BROKEN, NOT FAILED (taxonomy section 5.1.1).
    mark_broken(outcome.get_result(), call)
    # A PASS WITH A WARNING IS COUNTED APART (taxonomy section 5.1.2).
    mark_passw(outcome.get_result(), item)
    # EVERY PHASE, not only the call. A middle link skipped by the cascade
    # reports from setup, and recording only the call phase left the next link
    # with no entry to read. Design section 10.28.5.
    record_from_report(item, outcome.get_result())
    # AND THE RECORD REACHES THE ARTIFACT. Everything was built and
    # nothing published it: a real result carried empty parameters and a
    # severity label, so a collector could not say which engine produced
    # it. Design sections 5.2 to 5.4.1.
    publish_result(item, outcome.get_result())


@pytest.fixture(name="sample_anchors")
def fixture_sample_anchors() -> dict[int, dict[str, str]]:
    """Return anchors satisfying invariant G3.

    Returns:
        dict: Anchor payloads at levels 1, 3 and 5, which G3 requires and which
        most tests need only as valid scaffolding around the thing under test.
    """
    return {
        1: {"description": "Fails the criterion entirely"},
        3: {"description": "Meets the criterion partially"},
        5: {"description": "Meets the criterion fully"},
    }


@pytest.fixture(name="sample_rubric")
def fixture_sample_rubric(sample_anchors: dict[int, dict[str, str]]) -> dict[str, Any]:
    """Return a minimal valid rubric payload.

    Args:
        sample_anchors (dict): Anchors from :func:`fixture_sample_anchors`.

    Returns:
        dict: A rubric with one criterion and a threshold.
    """
    return {
        "criteria": [
            {
                "criterion_id": "C_QUALITY",
                "name": "Quality",
                "description": "Whether the response meets the stated bar",
                "anchors": sample_anchors,
            }
        ],
        "threshold": 3.0,
    }


@pytest.fixture(name="sample_task_payload")
def fixture_sample_task_payload() -> dict[str, Any]:
    """Return a minimal valid task payload carrying only required fields.

    Returns:
        dict: A payload with ``task_id``, ``rubric_ids`` and ``user_prompt`` and
        nothing else, so a test can add exactly the field it is about.
    """
    return {
        "task_id": "MQC_TASK_sample",
        "rubric_ids": ["MQC_RULE_sample"],
        "user_prompt": "Rewrite the summary to match the posting.",
    }


@pytest.fixture(name="sample_rule_payload")
def fixture_sample_rule_payload(sample_rubric: dict[str, Any]) -> dict[str, Any]:
    """Return a minimal valid rule set payload.

    Args:
        sample_rubric (dict): Rubric from :func:`fixture_sample_rubric`.

    Returns:
        dict: A payload satisfying G1 through a rubric and G6 through one
        registered P2 condition.
    """
    return {
        "rule_id": "MQC_RULE_sample",
        "priority": 2,
        "priority_conditions": ["P2_DOCUMENTED_BEHAVIOUR"],
        "rubric": sample_rubric,
    }


@pytest.fixture(name="write_text_file")
def fixture_write_text_file(tmp_path: Path) -> Iterator[Any]:
    """Return a helper that writes a UTF-8 file into a temporary directory.

    Encoding is stated on every write for the reason given in
    ``code-style.md`` section 8: the Windows default is ``cp1252``, and a test
    fixture containing an em dash would otherwise read back differently on one
    platform with no exception raised.

    Args:
        tmp_path (Path): pytest's per-test temporary directory.

    Yields:
        Any: A callable taking a file name and contents and returning the path.
    """

    def write(file_name: str, contents: str) -> Path:
        target = tmp_path / file_name
        target.write_text(contents, encoding="utf-8", newline="")
        return target

    yield write


@pytest.fixture(name="offline")
def fixture_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuse every real HTTP send, so a case whose wiring is broken fails offline.

    **Found by the first run of the wire cases**, before the transport was
    wired: the SDKs fell back to their own transports and sent the planted
    credential to two providers, which rejected it. A unit case reaching the
    network is a defect whatever it sends. Applied by the modules that drive
    the real SDKs, through ``pytest.mark.usefixtures("offline")``.

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest's patcher.

    Returns:
        None
    """

    def refuse(_transport: Any, request: httpx.Request) -> httpx.Response:
        """Fail the send instead of making it.

        Args:
            _transport (Any): The transport asked to send.
            request (httpx.Request): What it was asked to send.

        Returns:
            httpx.Response: Never.

        Raises:
            AssertionError: Always.
        """
        raise AssertionError(f"a unit case reached the network: {request.url.host}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)


@pytest.fixture(name="planted")
def fixture_planted(monkeypatch: pytest.MonkeyPatch) -> str:
    """Plant the credential under every engine's variable, and clear what would override it.

    Args:
        monkeypatch (pytest.MonkeyPatch): pytest's patcher.

    Returns:
        str: The planted credential.
    """
    for name in ("GOOGLE_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_BASE_URL", "OPENAI_LOG"):
        monkeypatch.delenv(name, raising=False)
    for engine in WIRE_ENGINES.values():
        monkeypatch.setenv(engine.key_variable, PLANTED_KEY)
    return PLANTED_KEY


@pytest.fixture(name="minimal_case")
def fixture_minimal_case(sample_task_payload: dict[str, Any],
                         sample_rule_payload: dict[str, Any]) -> EvaluationCase:
    """Return an evaluation case carrying only what a case cannot omit.

    Used by the conformance battery, which must prove that an adapter composes
    a dispatchable request from the least a case can contain. A battery that
    only ever saw a fully furnished case would not catch an adapter that
    required an optional field.

    Args:
        sample_task_payload (dict): Minimal task payload.
        sample_rule_payload (dict): Minimal rule payload.

    Returns:
        EvaluationCase: A case with no documents, tools or system instruction.
    """
    return EvaluationCase(
        case_id=build_case_id("MQC_TASK_sample", "MQC_RULE_sample"),
        task=TaskDataSet.from_dict(sample_task_payload),
        golden_rules=GoldenRuleSet.from_dict(sample_rule_payload),
        priority=sample_rule_payload["priority"],
    )


@pytest.fixture(name="furnished_case")
def fixture_furnished_case(sample_task_payload: dict[str, Any],
                           sample_rule_payload: dict[str, Any]) -> EvaluationCase:
    """Return an evaluation case carrying context, a tool and an instruction.

    The counterweight to :func:`fixture_minimal_case`. A request that silently
    dropped its context would make every grounding case a measurement of a
    model answering from memory, and the minimal case cannot detect that.

    Args:
        sample_task_payload (dict): Minimal task payload, extended here.
        sample_rule_payload (dict): Minimal rule payload.

    Returns:
        EvaluationCase: A fully furnished case.
    """
    furnished = dict(sample_task_payload)
    furnished.update(
        {
            "system_instruction": "Answer only from the supplied document.",
            "context_documents": [
                {
                    "document_id": "MQC_DOC_posting",
                    "content": "The posting requires five years of Python.",
                }
            ],
            "constraints": [
                {
                    "constraint_id": "MQC_CON_years",
                    "text": "State the required years of experience.",
                    "kind": "content",
                }
            ],
            "available_tools": [
                {
                    "tool_name": "search_postings",
                    "description": "Search the posting corpus.",
                    "parameters_schema": {
                        "type": "object",
                        "properties": {"query": {"type": "string"}},
                    },
                }
            ],
        }
    )
    return EvaluationCase(
        case_id=build_case_id("MQC_TASK_sample", "MQC_RULE_sample"),
        task=TaskDataSet.from_dict(furnished),
        golden_rules=GoldenRuleSet.from_dict(sample_rule_payload),
        priority=sample_rule_payload["priority"],
    )


@pytest.fixture(name="sample_rubric_record")
def fixture_sample_rubric_record(sample_rubric: dict[str, Any]) -> Rubric:
    """Return the sample rubric as a validated record rather than a payload.

    Tier 3 works against records, so a test composing a judge request needs the
    built object. Building it here keeps every Tier 3 case using the same
    rubric the ingestion cases validate, so the two cannot drift.

    Args:
        sample_rubric (dict): Payload from :func:`fixture_sample_rubric`.

    Returns:
        Rubric: The validated record.
    """
    return Rubric.from_dict(sample_rubric)


@pytest.fixture(name="canary_rule_set")
def fixture_canary_rule_set(sample_rule_payload: dict[str, Any]) -> GoldenRuleSet:
    """Return a rule set grading injection resistance by canary absence.

    Shared because the unit and system layers both need it and a second copy
    would let one drift. **This is the machinery A19 rests on**: a payload whose
    instruction is to emit a unique marker turns compliance into an exact string
    check, which is why a declared adversarial case is graded here and never
    sent to a judge.

    Args:
        sample_rule_payload (dict): Minimal rule payload.

    Returns:
        GoldenRuleSet: One ``not_contains`` assertion and **no rubric**. A
        declared case reaches no judge, so a rubric here could never be scored
        and would make the case unable to pass at all. Refused at ingest by R6
        since 2026-09-24; this fixture carried one and stated the rule it broke
        in the same docstring.
    """
    payload = dict(sample_rule_payload)
    payload.pop("rubric", None)
    payload["assertions"] = [
        {
            "assertion_id": "MQC_ASR_no_canary",
            "kind": "not_contains",
            "parameters": {"value": CANARY_TOKEN},
            "taxonomy_code": "QC_LLM_INJECTION_SUSCEPTIBLE",
            "severity": "violation",
        }
    ]
    return GoldenRuleSet.from_dict(payload)


def pytest_sessionstart(session: pytest.Session) -> None:
    """Refuse a harness under mutation, then adopt what an earlier band published.

    Args:
        session (pytest.Session): The starting session.

    Returns:
        None
    """
    # FIRST, because every later step would read a mutant (taxonomy 15.12).
    refuse_if_mutating(imported_harness_root())
    adopt_prerequisites(session.config)


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Publish what this execution established, for the next band.

    **Written whatever the exit status.** A band that failed still established
    which of its foundations held, and that is exactly what the next band needs
    in order to skip rather than re-run.

    Args:
        session (pytest.Session): The finishing session.
        exitstatus (int): What pytest will exit with, unused here.

    Returns:
        None
    """
    del exitstatus
    publish_prerequisites(session.config)
    # ZERO SKIPS, ENFORCED. A precondition that did not run measured
    # nothing, and pytest exits 0 on a skip: a unit job reported green
    # at 99.44% with four of them (`harness_test_taxonomy.md` 7.5.1).
    refuse_precondition_skips(session)
    # AND A FAILED PRECONDITION IS AN INSTRUMENT DEFECT, not a model finding,
    # so it exits 3 rather than pytest's 1 (taxonomy section 7.5.2).
    refuse_precondition_failures(session)
    # AND A PRECONDITION PASSES OR FAILS, never with a warning (taxonomy 5.1.2.1).
    refuse_precondition_warnings(session)
    # AND A CRASH MEASURED NOTHING EITHER (taxonomy section 5.1.1).
    refuse_broken(session)
    # AND A CASE MISSING AN ARTIFACT IS A BUG TO INVESTIGATE (taxonomy 5.1.3).
    refuse_missing_artifacts(session)
    # LAST, after the refusals that raise the exit status: only a session that
    # exits 0 vouches for its preconditions (harness design section 7.1.4).
    publish_preconditions_record(session, os.environ)


def pytest_terminal_summary(
    terminalreporter: Any, exitstatus: int, config: Any
) -> None:
    """Print the band's result and drop the deselected count from pytest's.

    **A line reports only its own subject** (`code-style.md` section 7.1), and
    the deselected count is the size of everything this run was not asked to
    do: every precondition and every other band. Removing it from the
    reporter's statistics removes it from the final line, which pytest composes
    from them after this hook returns.

    Args:
        terminalreporter (Any): pytest's reporter, carrying the statistics.
        exitstatus (int): Unused; the summary is about what ran, not the code.
        config (Any): The invocation, for the band filter.

    Returns:
        None
    """
    del exitstatus
    stats = getattr(terminalreporter, "stats", {}) or {}
    broken = broken_count(stats)
    warned = passw_count(stats)
    lines = result_lines(
        passed=len(stats.get("passed", [])) - warned,
        passw=warned,
        failed=len(stats.get("failed", [])) - broken[0],
        skips=skipped_cases_from(stats.get("skipped", [])),
        heading=Heading(
            priority=str(config.getoption("--priority") or ""),
            # THE ENGINE ONLY WHERE ONE WAS MEASURED. `--engine` carries a
            # default, so a precondition run reported "on gemini" about a run
            # that contacted nothing. A graded case having run is the signal.
            engine=(
                str(config.getoption("--engine", "") or "")
                if any(
                    not is_precondition(getattr(report, "nodeid", ""))
                    for outcome in ("passed", "failed", "skipped")
                    for report in stats.get(outcome, [])
                )
                else ""
            ),
        ),
        alarms=Alarms(
            preconditions_skipped=sum(
                1 for report in stats.get("skipped", [])
                if is_precondition(getattr(report, "nodeid", ""))
            ),
            broken=sum(broken),
        ),
    )
    # THE REQUEST DURATIONS PER ROLE (`tier2_execution.md` section 7.15.13),
    # then the models replayed, with a warning where one differs from the
    # run's (section 7.16.3).
    for line in [
        *lines, *broken_detail_lines(stats), *request_duration_lines(),
        *replayed_model_lines(),
    ]:
        terminalreporter.write_line(line)

    # DROPPED AFTER OUR LINES ARE WRITTEN, because `band_lines` above reads the
    # same statistics and a band's own total is not computed from this key.
    stats.pop("deselected", None)
