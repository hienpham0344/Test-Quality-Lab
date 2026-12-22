from __future__ import annotations

import ast
import json
import math
from pathlib import Path

import pytest

from app.modules.evaluation.assertions import (
    AssertionStrength,
    AssertionType,
    analyze_assertions,
    score_assertion_quality,
)
from app.modules.evaluation.eligibility import (
    SANDBOX_DISABLE_REASON,
    CollectionTracePayload,
    CoverageTracePayload,
    MetricOutcome,
    MetricState,
    RunLifecycleStatus,
    RunnerDurationPayload,
    RuntimeExecutionPayload,
    check_metric_eligibility,
    score_execution_duration,
    score_line_coverage,
    score_pytest_collection,
    score_runtime_pass_rate,
)
from app.modules.evaluation.models import MetricName, RubricLabel
from app.modules.evaluation.mutation import (
    MutantStatus,
    MutationOperator,
    infer_mutation_operator,
    parse_mutmut_report,
    score_mutation_results,
)
from app.modules.evaluation.service import EvaluationService
from app.modules.evaluation.validity import (
    extract_python_code,
    is_response_structurally_valid,
    score_generation_success,
    score_generation_success_rate,
    score_structural_validity,
    score_syntax_validity,
    validate_generated_test_code,
)
from app.modules.generation.artifacts import check_generated_output
from app.modules.generation.models import GenerationAttempt, GenerationRun
from app.modules.prompts.protocol import DEFAULT_PYTEST_MODULE_SCHEMA


@pytest.mark.parametrize("module", ["", " \t\n", "\u2003"])
@pytest.mark.parametrize("recorded_attempt", [False, True])
def test_no_module_has_no_syntax_denominator(db, module, recorded_attempt):
    raw = json.dumps({"test_module": module})
    schema = DEFAULT_PYTEST_MODULE_SCHEMA
    check = check_generated_output(raw, "f", schema)
    assert check.failed_stage == "parsed" and check.parsed_code is None
    run = GenerationRun(generated_code=raw, validation=check.to_json())
    attempts = [GenerationAttempt(attempt_no=1, validation=check.to_json())] if recorded_attempt else []
    received, valid, ok, code, _ = EvaluationService(db)._evaluate_attempts_structural(
        run, attempts, output_schema=schema
    )
    assert (received, valid, ok, code) == (1, 0, False, None)
    for candidate in (raw, code):
        score = score_syntax_validity("FAILED", candidate)
        assert score.state == MetricState.NOT_APPLICABLE
        assert score.denominator == 0 and score.numeric_value is None


def test_schema_valid_non_python_payload_does_not_become_a_python_dict_artifact(db):
    schema = {"type": "object", "required": ["cases"], "properties": {"cases": {"type": "array"}}}
    run = GenerationRun(generated_code='{"cases":[]}')
    attempt = GenerationAttempt(attempt_no=1, validation={"schema_valid": True})
    received, valid, ok, code, _ = EvaluationService(db)._evaluate_attempts_structural(
        run, [attempt], output_schema=schema
    )
    assert (received, valid, ok, code) == (1, 1, True, None)
    score = score_syntax_validity("FAILED", code, schema_valid=ok)
    assert score.state == MetricState.NOT_APPLICABLE
    assert score.denominator == 0 and score.numeric_value is None


class TestMetricOutcomeAndEligibility:
    def test_measured_zero_is_preserved_as_exact_float(self) -> None:
        outcome = MetricOutcome(
            metric_name=MetricName.MUTATION_SCORE,
            state=MetricState.MEASURED,
            numeric_value=0,
            numerator=0,
            denominator=5,
        )
        assert outcome.state == MetricState.MEASURED
        assert outcome.numeric_value == 0.0
        assert isinstance(outcome.numeric_value, float)
        assert outcome.numeric_value is not None

    @pytest.mark.parametrize("bad_value", [None, True, False, math.nan, math.inf, -math.inf])
    def test_measured_rejects_missing_boolean_or_non_finite_values(self, bad_value: object) -> None:
        with pytest.raises(ValueError):
            MetricOutcome(
                metric_name=MetricName.SYNTAX_VALIDITY,
                state=MetricState.MEASURED,
                numeric_value=bad_value,  # type: ignore[arg-type]
            )

    @pytest.mark.parametrize(
        "non_measured_state",
        [MetricState.NOT_APPLICABLE, MetricState.FAILED, MetricState.TIMEOUT],
    )
    def test_non_measured_states_require_none_numeric_value_and_reason(
        self, non_measured_state: MetricState
    ) -> None:
        with pytest.raises(ValueError):
            MetricOutcome(
                metric_name=MetricName.LINE_COVERAGE,
                state=non_measured_state,
                numeric_value=0.0,
                reason="Has reason",
            )
        with pytest.raises(ValueError):
            MetricOutcome(
                metric_name=MetricName.LINE_COVERAGE,
                state=non_measured_state,
                numeric_value=None,
                reason="   ",
            )

    @pytest.mark.parametrize(
        "status",
        [
            RunLifecycleStatus.QUEUED,
            RunLifecycleStatus.PENDING,
            RunLifecycleStatus.RUNNING,
            RunLifecycleStatus.CANCELLING,
            RunLifecycleStatus.CANCELLED,
        ],
    )
    def test_non_completed_active_or_cancelled_runs_return_not_applicable(
        self, status: RunLifecycleStatus
    ) -> None:
        gated = check_metric_eligibility(MetricName.SYNTAX_VALIDITY, status)
        assert gated is not None
        assert gated.state == MetricState.NOT_APPLICABLE
        assert gated.numeric_value is None
        assert gated.reason

    def test_timeout_and_failed_runs_propagate_terminal_states(self) -> None:
        timeout_gate = check_metric_eligibility(
            MetricName.ASSERTION_QUALITY, RunLifecycleStatus.TIMEOUT
        )
        assert timeout_gate is not None
        assert timeout_gate.state == MetricState.TIMEOUT
        assert timeout_gate.numeric_value is None

        failed_gate = check_metric_eligibility(
            MetricName.SYNTAX_VALIDITY,
            RunLifecycleStatus.FAILED,
            failure_reason="Upstream 401 gsk_secret_token_1234567890abcdef",
        )
        assert failed_gate is not None
        assert failed_gate.state == MetricState.FAILED
        assert failed_gate.numeric_value is None
        assert "gsk_secret_token" not in (failed_gate.reason or "")

    def test_completed_run_gates_dynamic_metrics_fail_closed_by_default(self) -> None:
        assert (
            check_metric_eligibility(MetricName.SYNTAX_VALIDITY, RunLifecycleStatus.COMPLETED)
            is None
        )
        assert (
            check_metric_eligibility(MetricName.ASSERTION_QUALITY, RunLifecycleStatus.COMPLETED)
            is None
        )

        for dynamic_metric in (MetricName.LINE_COVERAGE, MetricName.MUTATION_SCORE):
            blocked = check_metric_eligibility(dynamic_metric, RunLifecycleStatus.COMPLETED)
            assert blocked is not None
            assert blocked.state == MetricState.NOT_APPLICABLE
            assert blocked.numeric_value is None
            assert blocked.reason == SANDBOX_DISABLE_REASON

            allowed_with_trace = check_metric_eligibility(
                dynamic_metric,
                RunLifecycleStatus.COMPLETED,
                has_verified_runtime_trace=True,
            )
            assert allowed_with_trace is None

    def test_line_coverage_trace_scoring_distinguishes_zero_na_failed_timeout(self) -> None:
        default_na = score_line_coverage(RunLifecycleStatus.COMPLETED, None)
        assert default_na.state == MetricState.NOT_APPLICABLE
        assert default_na.reason == SANDBOX_DISABLE_REASON

        zero_cov = score_line_coverage(
            RunLifecycleStatus.COMPLETED,
            CoverageTracePayload(
                covered_lines=0,
                total_lines=12,
                covered_ranges=[],
                missed_ranges=["L1-L12"],
            ),
        )
        assert zero_cov.state == MetricState.MEASURED
        assert zero_cov.numeric_value == 0.0
        assert zero_cov.numerator == 0
        assert zero_cov.denominator == 12

        measured_cov = score_line_coverage(
            RunLifecycleStatus.COMPLETED,
            CoverageTracePayload(
                covered_lines=14,
                total_lines=20,
                covered_ranges=["L1-L8", "L11-L16"],
                missed_ranges=["L9-L10", "L17-L20"],
            ),
        )
        assert measured_cov.state == MetricState.MEASURED
        assert measured_cov.numeric_value == 70.0

        empty_src = score_line_coverage(
            RunLifecycleStatus.COMPLETED,
            CoverageTracePayload(covered_lines=0, total_lines=0),
        )
        assert empty_src.state == MetricState.NOT_APPLICABLE
        assert empty_src.numeric_value is None


class TestStaticPythonValidityAndGenerationSuccess:
    def test_extracts_fenced_python_with_surrounding_prose(self) -> None:
        fenced = (
            "Here is the pytest suite:\n"
            "```python\n"
            "import pytest\n\n"
            "async def test_add_async():\n"
            "    assert add(2, 3) == 5\n"
            "```\n"
            "Explanation follows."
        )
        extracted = extract_python_code(fenced)
        assert extracted.extracted_from_fence is True
        assert "async def test_add_async" in extracted.code

        outcome = score_syntax_validity(
            RunLifecycleStatus.COMPLETED, fenced, target_function="add"
        )
        assert outcome.state == MetricState.MEASURED
        assert outcome.numeric_value == 100.0
        assert outcome.numerator == 1
        assert outcome.denominator == 1

    def test_raw_python_with_embedded_backticks_in_string_is_preserved(self) -> None:
        raw = (
            'def test_markdown_string():\n'
            '    sample = "```python\\nnot valid syntax ???\\n```"\n'
            '    assert format_md(sample).startswith("```")\n'
        )
        analysis = validate_generated_test_code(raw, target_function="format_md")
        assert analysis.is_valid is True
        assert analysis.extracted_from_fence is False

    def test_syntax_validity_separates_pure_ast_parse_from_structure_and_target_linkage(
        self,
    ) -> None:
        # Empty / missing artifact -> N/A (denominator = 0)
        empty_outcome = score_syntax_validity(RunLifecycleStatus.COMPLETED, "")
        assert empty_outcome.state == MetricState.NOT_APPLICABLE
        assert empty_outcome.numeric_value is None

        # Invalid Python syntax -> MEASURED 0.0%
        broken_outcome = score_syntax_validity(
            RunLifecycleStatus.COMPLETED, "def test_broken(:\n    assert 1 == 1\n"
        )
        assert broken_outcome.state == MetricState.MEASURED
        assert broken_outcome.numeric_value == 0.0
        assert broken_outcome.numerator == 0
        assert broken_outcome.denominator == 1
        assert broken_outcome.reason

        # Valid Python syntax that fails structure_valid checks still scores 100.0% on pure syntax_validity
        for valid_syntax_non_eligible in (
            "def helper_only(x):\n    return x + 1\n",
            "def test_pass_stub():\n    pass\n",
            "def test_ellipsis_stub():\n    '''Docstring only plus ellipsis.'''\n    ...\n",
            "def test_ok():\n    assert add(1, 2) == 3\n\ndef test_todo():\n    pass\n",
        ):
            outcome = score_syntax_validity(RunLifecycleStatus.COMPLETED, valid_syntax_non_eligible)
            assert outcome.state == MetricState.MEASURED
            assert outcome.numeric_value == 100.0
            assert outcome.details["syntax_valid"] is True
            assert outcome.details["structure_valid"] is False

    def test_target_function_call_verification(self) -> None:
        import_only = (
            "from target_module import calculate_tax\n\n"
            "def test_unrelated():\n"
            "    assert 2 + 2 == 4\n"
        )
        # validate_generated_test_code tracks target_referenced=False for static eligibility,
        # while Appendix D syntax_validity stays 100.0% for pure ast.parse-valid Python!
        analysis_missing = validate_generated_test_code(import_only, target_function="calculate_tax")
        assert analysis_missing.is_valid is False
        assert analysis_missing.syntax_valid is True
        assert analysis_missing.target_referenced is False

        outcome_missing = score_syntax_validity(
            RunLifecycleStatus.COMPLETED, import_only, target_function="calculate_tax"
        )
        assert outcome_missing.state == MetricState.MEASURED
        assert outcome_missing.numeric_value == 100.0
        assert outcome_missing.details["target_referenced"] is False

        attr_call = (
            "import target_module\n\n"
            "def test_tax():\n"
            "    assert target_module.calculate_tax(100) == 10\n"
        )
        outcome_valid = score_syntax_validity(
            RunLifecycleStatus.COMPLETED, attr_call, target_function="calculate_tax"
        )
        assert outcome_valid.state == MetricState.MEASURED
        assert outcome_valid.numeric_value == 100.0
        assert outcome_valid.details["target_referenced"] is True

    def test_generation_success_batch_metric_preserves_zero_and_na(self) -> None:
        na_none_dispatched = score_generation_success(
            valid_runs=0, evaluated_runs=0, total_planned_runs=10
        )
        assert na_none_dispatched.state == MetricState.NOT_APPLICABLE
        assert na_none_dispatched.numeric_value is None

        # 10 planned, 6 dispatched, 0 valid -> 0 / 6 = 0.0%
        zero_pct = score_generation_success(
            valid_runs=0, evaluated_runs=6, total_planned_runs=10
        )
        assert zero_pct.state == MetricState.MEASURED
        assert zero_pct.numeric_value == 0.0
        assert zero_pct.numerator == 0
        assert zero_pct.denominator == 6

        # 10 planned, 6 dispatched, 3 passing syntax + verified collection -> 3 / 6 = 50.0% (NOT 30%!)
        partial_pct = score_generation_success_rate(
            dispatched_calls=6, successful_calls=3, total_planned_runs=10
        )
        assert partial_pct.state == MetricState.MEASURED
        assert partial_pct.numeric_value == 50.0
        assert partial_pct.numerator == 3
        assert partial_pct.denominator == 6

        # Unverified collection under SANDBOX_DISABLED -> N/A (never inferred from syntax!)
        unverified = score_generation_success_rate(
            dispatched_calls=6,
            successful_calls=0,
            unverified_syntax_valid_calls=3,
            total_planned_runs=10,
        )
        assert unverified.state == MetricState.NOT_APPLICABLE
        assert unverified.numeric_value is None
        assert "collection" in (unverified.reason or "").lower()

    def test_appendix_d_structural_collection_runtime_and_duration_scorers(self) -> None:
        # 1. Structural validity
        assert score_structural_validity(
            received_responses=0, schema_valid_responses=0
        ).state == MetricState.NOT_APPLICABLE
        s_half = score_structural_validity(
            received_responses=2, schema_valid_responses=1, schema_version="pytest-module/v1"
        )
        assert s_half.state == MetricState.MEASURED and s_half.numeric_value == 50.0
        ok_prose, _, _ = is_response_structurally_valid("Sorry, I cannot write tests right now.")
        assert ok_prose is False
        ok_json, code_json, _ = is_response_structurally_valid(
            '{"test_code": "def test_ok():\\n    assert 1 == 1\\n"}',
            output_schema={
                "type": "object",
                "properties": {"test_code": {"type": "string"}},
                "required": ["test_code"],
            },
        )
        assert ok_json is True and code_json is not None

        # 3. Pytest collection (fail-closed N/A without verified runner trace)
        assert score_pytest_collection(syntax_valid_artifacts=1, trace=None).state == MetricState.NOT_APPLICABLE
        assert score_pytest_collection(syntax_valid_artifacts=0, trace=None).state == MetricState.NOT_APPLICABLE
        c_zero = score_pytest_collection(
            syntax_valid_artifacts=1,
            trace=CollectionTracePayload(collected_count=0, collection_passed=False),
        )
        assert c_zero.state == MetricState.MEASURED and c_zero.numeric_value == 0.0
        c_ok = score_pytest_collection(
            syntax_valid_artifacts=1,
            trace=CollectionTracePayload(collected_count=3, collection_passed=True),
        )
        assert c_ok.state == MetricState.MEASURED and c_ok.numeric_value == 100.0
        assert score_pytest_collection(
            syntax_valid_artifacts=1,
            trace=CollectionTracePayload(collected_count=0, runner_status="TIMEOUT"),
        ).state == MetricState.TIMEOUT

        # 4. Runtime pass rate: 1 Passed, 1 Failed, 1 Error, 1 Skipped, 1 Timeout -> 33.33%
        r_33 = score_runtime_pass_rate(
            RuntimeExecutionPayload(passed=1, failed=1, error=1, skipped=1, timeout=1)
        )
        assert r_33.state == MetricState.MEASURED and r_33.numeric_value == 33.33
        assert (r_33.numerator, r_33.denominator) == (1, 3)

        # Suite with only Skipped & Timeout -> N/A
        r_only_timeout = score_runtime_pass_rate(
            RuntimeExecutionPayload(passed=0, failed=0, error=0, skipped=1, timeout=2)
        )
        assert r_only_timeout.state == MetricState.NOT_APPLICABLE
        assert score_runtime_pass_rate(
            RuntimeExecutionPayload(passed=0, failed=0, error=0, timeout=2, runner_status="TIMEOUT")
        ).state == MetricState.NOT_APPLICABLE
        assert score_runtime_pass_rate(
            RuntimeExecutionPayload(passed=0, failed=2, error=0)
        ).numeric_value == 0.0

        # 7. Mutation score separates ERROR from INVALID (2 Killed, 2 Survived, 1 Timeout, 1 Error, 1 Invalid, 1 Equivalent -> 50.0%)
        mut = score_mutation_results(
            RunLifecycleStatus.COMPLETED,
            {
                "runner_status": "COMPLETED",
                "baseline_passed": True,
                "mutants": [
                    {"line": 1, "original": "a+b", "mutated": "a-b", "status": "KILLED"},
                    {"line": 2, "original": "a+b", "mutated": "a*b", "status": "KILLED"},
                    {"line": 3, "original": "a+b", "mutated": "a/b", "status": "SURVIVED"},
                    {"line": 4, "original": "a+b", "mutated": "a%b", "status": "SURVIVED"},
                    {"line": 5, "original": "a+b", "mutated": "a**b", "status": "TIMEOUT"},
                    {"line": 6, "original": "a+b", "mutated": "a//b", "status": "ERROR"},
                    {"line": 7, "original": "a+b", "mutated": "?", "status": "INVALID"},
                    {"line": 8, "original": "a+b", "mutated": "a+b", "status": "EQUIVALENT"},
                ],
            },
        )
        assert mut.state == MetricState.MEASURED and mut.numeric_value == 50.0
        assert mut.details["summary"]["error"] == 1
        assert mut.details["summary"]["invalid"] == 1
        assert (mut.numerator, mut.denominator) == (2, 4)

        mut_bad_baseline = score_mutation_results(
            RunLifecycleStatus.COMPLETED,
            {"runner_status": "COMPLETED", "baseline_passed": False, "mutants": []},
        )
        assert mut_bad_baseline.state == MetricState.NOT_APPLICABLE

        # 9. Execution duration in seconds
        dur = score_execution_duration(RunnerDurationPayload(duration_ms=1254))
        assert dur.state == MetricState.MEASURED and dur.numeric_value == 1.254
        assert score_execution_duration(RunnerDurationPayload(duration_ms=4)).numeric_value == 0.004
        assert score_execution_duration(None).state == MetricState.NOT_APPLICABLE
        assert score_execution_duration(
            RunnerDurationPayload(duration_ms=60000, runner_status="TIMEOUT")
        ).state == MetricState.TIMEOUT


class TestMutmutParserAndScorer:
    def test_operator_inference_covers_taxonomy(self) -> None:
        assert infer_mutation_operator("a + b", "a - b") == MutationOperator.AOR
        assert infer_mutation_operator("x >= 0", "x > 0") == MutationOperator.ROR
        assert infer_mutation_operator("ok and ready", "ok or ready") == MutationOperator.LCR
        assert infer_mutation_operator("return total", "return None") == MutationOperator.SDL
        assert infer_mutation_operator("not flag", "flag") == MutationOperator.UOI

    def test_parses_all_mutmut_statuses_and_excludes_non_eligible_from_denominator(self) -> None:
        raw_payload = {
            "runner_status": "COMPLETED",
            "verified": True,
            "mutants": [
                {
                    "id": "MUT-01",
                    "operator": "AOR",
                    "line": 4,
                    "original": "a + b",
                    "mutated": "a - b",
                    "status": "killed",
                    "killed_by": "test_add",
                },
                {
                    "id": "MUT-02",
                    "operator": "ROR",
                    "line": 6,
                    "original": "a > 0",
                    "mutated": "a >= 0",
                    "status": "KILLED",
                    "killed_by": "test_boundary",
                },
                {
                    "id": "MUT-03",
                    "operator": "LCR",
                    "line": 9,
                    "original": "x and y",
                    "mutated": "x or y",
                    "status": "survived",
                    "killed_by": None,
                },
                {
                    "operator": "SDL",
                    "line": 11,
                    "original": "cache[k] = v",
                    "mutated": "pass",
                    "status": "TIMEOUT",
                },
                {
                    "operator": "UOI",
                    "line": 12,
                    "original": "-val",
                    "mutated": "val",
                    "status": "SUSPICIOUS",
                },
                {
                    "operator": "AOR",
                    "line": 14,
                    "original": "i * 1",
                    "mutated": "i / 1",
                    "status": "EQUIVALENT",
                },
                {
                    "operator": "SDL",
                    "line": 16,
                    "original": "log(msg)",
                    "mutated": "pass",
                    "status": "SKIPPED",
                },
                {
                    "operator": "ROR",
                    "line": 18,
                    "original": "a == b",
                    "mutated": "a === b",
                    "status": "INVALID",
                },
            ],
        }
        parsed = parse_mutmut_report(raw_payload)
        assert len(parsed.mutants) == 8
        assert parsed.mutants[3].id == "MUT-04"
        assert parsed.mutants[0].status == MutantStatus.KILLED

        # Denominator = killed (2) + survived (1) = 3 -> 2 / 3 * 100 = 66.67
        outcome = score_mutation_results(RunLifecycleStatus.COMPLETED, parsed)
        assert outcome.state == MetricState.MEASURED
        assert outcome.numeric_value == 66.67
        assert outcome.numerator == 2
        assert outcome.denominator == 3
        summary = outcome.details["summary"]
        assert summary["killed"] == 2
        assert summary["survived"] == 1
        assert summary["timeout"] == 1
        assert summary["suspicious"] == 1
        assert summary["equivalent"] == 1
        assert summary["skipped"] == 1
        assert summary["invalid"] == 1

    def test_zero_killed_with_survivors_preserves_zero_float(self) -> None:
        outcome = score_mutation_results(
            RunLifecycleStatus.COMPLETED,
            {
                "verified": True,
                "mutants": [
                    {
                        "id": "MUT-01",
                        "operator": "AOR",
                        "line": 2,
                        "original": "a + b",
                        "mutated": "a - b",
                        "status": "SURVIVED",
                    }
                ],
            },
        )
        assert outcome.state == MetricState.MEASURED
        assert outcome.numeric_value == 0.0
        assert outcome.numerator == 0
        assert outcome.denominator == 1

    def test_zero_denominator_and_disabled_execution_and_runner_errors(self) -> None:
        disabled = score_mutation_results(RunLifecycleStatus.COMPLETED, None, execution_enabled=False)
        assert disabled.state == MetricState.NOT_APPLICABLE
        assert disabled.reason == SANDBOX_DISABLE_REASON

        unverified = score_mutation_results(
            RunLifecycleStatus.COMPLETED,
            {"verified": False, "mutants": []},
            execution_enabled=False,
        )
        assert unverified.state == MetricState.NOT_APPLICABLE
        assert unverified.reason == SANDBOX_DISABLE_REASON

        only_equiv = score_mutation_results(
            RunLifecycleStatus.COMPLETED,
            {
                "verified": True,
                "mutants": [
                    {
                        "operator": "AOR",
                        "line": 2,
                        "original": "x + 0",
                        "mutated": "x - 0",
                        "status": "EQUIVALENT",
                    },
                    {
                        "operator": "SDL",
                        "line": 3,
                        "original": "loop()",
                        "mutated": "while True: pass",
                        "status": "TIMEOUT",
                    },
                ],
            },
        )
        assert only_equiv.state == MetricState.NOT_APPLICABLE
        assert only_equiv.numeric_value is None

        runner_timeout = score_mutation_results(
            RunLifecycleStatus.COMPLETED,
            {"verified": True, "runner_status": "TIMEOUT", "mutants": []},
        )
        assert runner_timeout.state == MetricState.TIMEOUT
        assert runner_timeout.numeric_value is None

        runner_failed = score_mutation_results(
            RunLifecycleStatus.COMPLETED,
            {
                "verified": True,
                "runner_status": "FAILED",
                "error_message": "mutmut internal error",
                "mutants": [],
            },
        )
        assert runner_failed.state == MetricState.FAILED
        assert runner_failed.numeric_value is None


class TestStaticAssertionQualityAnalyzer:
    def test_classifies_all_seven_assertion_categories_and_scores_density(self) -> None:
        code = (
            "import pytest\n\n"
            "def test_comprehensive():\n"
            "    res = compute(4)\n"
            "    assert res == 16\n"
            "    assert res > 0\n"
            "    assert isinstance(res, int)\n"
            "    assert res is not None\n"
            "    assert res in {16, 32}\n"
            "    with pytest.raises(ValueError):\n"
            "        compute(-1)\n\n"
            "def test_trivial_and_tautologies():\n"
            "    x = compute(2)\n"
            "    assert True\n"
            "    assert 1 == 1\n"
            "    assert x == x\n\n"
            "def test_no_assertions():\n"
            "    compute(0)\n"
        )
        analysis = analyze_assertions(code)
        types = [item.type for item in analysis.assertions]
        assert types == [
            AssertionType.EQUALITY,
            AssertionType.RELATIONAL,
            AssertionType.TYPE,
            AssertionType.IDENTITY,
            AssertionType.INVARIANT,
            AssertionType.EXCEPTION,
            AssertionType.TRIVIAL,
            AssertionType.TRIVIAL,
            AssertionType.TRIVIAL,
        ]
        assert [a.id for a in analysis.assertions] == [f"AST-0{i}" for i in range(1, 10)]
        assert analysis.assertions[0].strength == AssertionStrength.HIGH
        assert analysis.assertions[-1].strength == AssertionStrength.LOW

        # 9 total assertions across 3 test cases -> density = 3.0; AST evidence preserved for reviewer
        assert analysis.summary["total"] == 9
        assert analysis.summary["effective"] == 6
        assert analysis.summary["ineffective"] == 3
        assert analysis.summary["density"] == 3.0
        assert analysis.summary["assertion_less_cases"] == 1
        assert analysis.score is None  # Unreviewed -> score is None / N/A per Appendix D!

        unreviewed = score_assertion_quality(RunLifecycleStatus.COMPLETED, code)
        assert unreviewed.state == MetricState.NOT_APPLICABLE
        assert unreviewed.numeric_value is None
        assert len(unreviewed.details["assertions"]) == 9

        # Human rubric reviews drive MEASURED score: 2 EFFECTIVE, 1 TRIVIAL, 1 N/A -> 2 / 3 * 100 = 66.67%
        reviewed = score_assertion_quality(
            RunLifecycleStatus.COMPLETED,
            code,
            reviews=[
                {"assertion_id": "AST-01", "rubric_label": RubricLabel.EFFECTIVE},
                {"assertion_id": "AST-02", "rubric_label": RubricLabel.EFFECTIVE},
                {"assertion_id": "AST-07", "rubric_label": RubricLabel.TRIVIAL},
                {"assertion_id": "AST-08", "rubric_label": RubricLabel.NOT_APPLICABLE},
            ],
        )
        assert reviewed.state == MetricState.MEASURED
        assert reviewed.numeric_value == 66.67
        assert reviewed.numerator == 2
        assert reviewed.denominator == 3

        # Reviewed assertions where 0 are EFFECTIVE -> MEASURED 0.0%
        reviewed_zero = score_assertion_quality(
            RunLifecycleStatus.COMPLETED,
            code,
            reviews=[
                {"assertion_id": "AST-07", "rubric_label": RubricLabel.TRIVIAL},
                {"assertion_id": "AST-08", "rubric_label": RubricLabel.INCORRECT},
            ],
        )
        assert reviewed_zero.state == MetricState.MEASURED
        assert reviewed_zero.numeric_value == 0.0
        assert reviewed_zero.numerator == 0
        assert reviewed_zero.denominator == 2

    def test_valid_test_file_with_zero_assertions_returns_not_applicable(self) -> None:
        code = "def test_smoke_only():\n    result = add(1, 2)\n    return result\n"
        outcome = score_assertion_quality(RunLifecycleStatus.COMPLETED, code)
        assert outcome.state == MetricState.NOT_APPLICABLE
        assert outcome.numeric_value is None
        assert outcome.details["summary"]["assertion_less_cases"] == 1
        assert "zero assertions" in (outcome.reason or "").lower()

    def test_syntax_invalid_file_returns_not_applicable(self) -> None:
        outcome = score_assertion_quality(RunLifecycleStatus.COMPLETED, "def test_broken(:\n")
        assert outcome.state == MetricState.NOT_APPLICABLE
        assert outcome.numeric_value is None
        assert outcome.details["unavailable_reason"]


def test_evaluation_module_contains_zero_untrusted_execution_primitives() -> None:
    eval_dir = Path(__file__).resolve().parents[2] / "app" / "modules" / "evaluation"
    forbidden_modules = {"subprocess", "pty", "shlex", "pytest", "mutmut"}
    forbidden_calls = {"eval", "exec", "compile", "system", "popen", "Popen", "run"}

    py_files = sorted(eval_dir.glob("*.py"))
    assert len(py_files) >= 6

    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden_modules, py_file.name
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden_modules, py_file.name
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    assert node.func.id not in {"eval", "exec", "compile"}, py_file.name
                elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                    if node.func.value.id in {"os", "subprocess"}:
                        assert node.func.attr not in forbidden_calls, py_file.name
