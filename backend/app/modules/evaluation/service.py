from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.exceptions import AppError, ErrorCode
from app.core.logging import redact_secrets
from app.core.python_syntax import parse_artifact
from app.core.srs_contracts import DispatchState
from app.modules.audit.service import AuditAction, AuditService
from app.modules.evaluation.assertions import analyze_assertions, score_assertion_quality
from app.modules.evaluation.coverage import (
    BranchCoverage,
    CoverageMeasurement,
    parse_coverage_report,
    score_branch_coverage,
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
    score_execution_duration,
    score_line_coverage,
    score_pytest_collection,
    score_runtime_pass_rate,
)
from app.modules.evaluation.models import AssertionReview, MetricName, MetricRecord, RubricLabel
from app.modules.evaluation.mutation import (
    MutationReport,
    parse_mutmut_report,
    score_mutation_results,
)
from app.modules.evaluation.provenance import EVALUATOR_VERSION, build_provenance, sha256_text
from app.modules.evaluation.repository import EvaluationRepository
from app.modules.evaluation.schemas import (
    AssertionDetailsOutput,
    AssertionReviewBatchInput,
    AssertionReviewListOutput,
    AssertionReviewOutput,
    CoverageDetailsOutput,
    EvaluateRunInput,
    MetricRecordOutput,
    MutationDetailsOutput,
    RunEvaluationOutput,
    SnapshotGenerationSuccessInput,
    SnapshotGenerationSuccessOutput,
)
from app.modules.evaluation.validity import (
    extract_python_code,
    is_response_structurally_valid,
    score_generation_success_rate,
    score_structural_validity,
    score_syntax_validity,
)
from app.modules.execution.models import Execution, ExecutionStatus
from app.modules.experiments.models import ExperimentSnapshot
from app.modules.generation.models import GenerationAttempt, GenerationRun
from app.modules.projects.repository import ProjectRepository
from app.modules.sources.repository import SourceRepository

_PER_RUN_METRIC_ORDER: tuple[MetricName, ...] = (
    MetricName.STRUCTURAL_VALIDITY,
    MetricName.SYNTAX_VALIDITY,
    MetricName.PYTEST_COLLECTION,
    MetricName.RUNTIME_PASS_RATE,
    MetricName.LINE_COVERAGE,
    MetricName.BRANCH_COVERAGE,
    MetricName.MUTATION_SCORE,
    MetricName.ASSERTION_QUALITY,
    MetricName.EXECUTION_DURATION,
    MetricName.GENERATION_SUCCESS_RATE,
)

_PRE_DISPATCH_STAGES: frozenset[str] = frozenset(
    {"queue", "pre_dispatch", "quota", "config", "credential", "validation_input"}
)


def _compute_evaluation_key(payload: dict[str, Any]) -> str:
    """Deterministic SHA-256 over canonical JSON of every evaluation input (BR-03 batch identity)."""
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class EvaluationService:
    """Owner-scoped SRS v1.2 Appendix D evaluation service with anti-spoofing and immutable batches."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = EvaluationRepository(db)
        self.projects = ProjectRepository(db)
        self.sources = SourceRepository(db)
        self.audit = AuditService(db)

    def _require_project(self, owner_id: uuid.UUID, project_id: uuid.UUID) -> None:
        if self.projects.get(owner_id, project_id) is None:
            raise AppError(ErrorCode.NOT_FOUND, "Project not found")

    def _require_owned_run(self, project_id: uuid.UUID, run_id: uuid.UUID) -> GenerationRun:
        existing_metric = self.repo.find_any_metric_for_run(run_id)
        if existing_metric is not None and existing_metric.project_id != project_id:
            raise AppError(ErrorCode.NOT_FOUND, "Evaluation run not found")
        existing_review = self.repo.find_any_review_for_run(run_id)
        if existing_review is not None and existing_review.project_id != project_id:
            raise AppError(ErrorCode.NOT_FOUND, "Evaluation run not found")
        gen_run = self.repo.get_generation_run(run_id)
        if gen_run is None or gen_run.project_id != project_id:
            raise AppError(ErrorCode.NOT_FOUND, "Evaluation run not found")
        return gen_run

    def _resolve_frozen_run_context(
        self, project_id: uuid.UUID, gen_run: GenerationRun
    ) -> tuple[ExperimentSnapshot, str | None, dict[str, Any] | None, str | None]:
        """Return (snapshot, target_source_sha256, prompt_output_schema, prompt_schema_version)."""
        snapshot = self.repo.get_snapshot_by_project(project_id, gen_run.snapshot_id)
        if snapshot is None:
            raise AppError(ErrorCode.NOT_FOUND, "Experiment snapshot not found")

        snapshot_run = (
            self.repo.get_snapshot_run(gen_run.snapshot_run_id)
            if gen_run.snapshot_run_id is not None
            else None
        )
        source_sha = (
            getattr(snapshot_run, "target_source_sha256", None)
            if snapshot_run is not None
            else None
        ) or snapshot.source_sha256

        if source_sha is None and snapshot.frozen_rows:
            for row in snapshot.frozen_rows:
                if row.get("function_name") != gen_run.function_name:
                    continue
                code = row.get("python_source")
                if isinstance(code, str) and code.strip():
                    source_sha = (
                        row.get("target_source_sha256")
                        or row.get("source_sha256")
                        or hashlib.sha256(code.encode("utf-8")).hexdigest()
                    )
                    break

        prompt_entry = (snapshot.frozen_prompts or {}).get(gen_run.strategy)
        output_schema: dict[str, Any] | None = None
        schema_version: str | None = None
        if isinstance(prompt_entry, Mapping):
            raw_schema = prompt_entry.get("output_schema")
            if isinstance(raw_schema, Mapping):
                output_schema = dict(raw_schema)
            raw_ver = prompt_entry.get("schema_version")
            if isinstance(raw_ver, str) and raw_ver.strip():
                schema_version = raw_ver.strip()
        if schema_version is None and isinstance(gen_run.validation, Mapping):
            raw_ver = gen_run.validation.get("schema_version")
            if isinstance(raw_ver, str) and raw_ver.strip():
                schema_version = raw_ver.strip()

        return snapshot, source_sha, output_schema, schema_version

    @staticmethod
    def _to_metric_output(record: MetricRecord) -> MetricRecordOutput:
        return MetricRecordOutput(
            id=record.id,
            project_id=record.project_id,
            snapshot_id=record.snapshot_id,
            run_id=record.run_id,
            execution_id=record.execution_id,
            evaluation_key=record.evaluation_key,
            legacy_run_id=record.legacy_run_id,
            metric_name=MetricName(record.metric_name),
            state=MetricState(record.state),
            numeric_value=record.numeric_value,
            numerator=record.numerator,
            denominator=record.denominator,
            reason=record.reason,
            source_sha256=record.source_sha256,
            details=dict(record.details),
            provenance=record.provenance,
            evaluated_at=record.evaluated_at,
        )

    @staticmethod
    def _to_review_output(review: AssertionReview) -> AssertionReviewOutput:
        return AssertionReviewOutput(
            id=review.id,
            project_id=review.project_id,
            run_id=review.run_id,
            legacy_run_id=review.legacy_run_id,
            assertion_id=review.assertion_id,
            rubric_label=RubricLabel(review.rubric_label),
            notes=review.notes,
            reviewer_id=review.reviewer_id,
            created_at=review.created_at,
            updated_at=review.updated_at,
        )

    @staticmethod
    def _extract_execution_id(records: list[MetricRecord]) -> uuid.UUID | None:
        for rec in records:
            if rec.execution_id is not None:
                return rec.execution_id
            prov = rec.provenance
            if isinstance(prov, Mapping):
                inputs = prov.get("inputs")
                if isinstance(inputs, Mapping) and inputs.get("execution_id"):
                    try:
                        return uuid.UUID(str(inputs["execution_id"]))
                    except (ValueError, TypeError):
                        continue
        return None

    def _build_run_output(
        self,
        project_id: uuid.UUID,
        run_id: uuid.UUID,
        records: list[MetricRecord],
    ) -> RunEvaluationOutput:
        by_name: dict[str, MetricRecord] = {r.metric_name: r for r in records}
        ordered_records = [
            by_name[m.value] for m in _PER_RUN_METRIC_ORDER if m.value in by_name
        ]
        for extra in records:
            if extra not in ordered_records:
                ordered_records.append(extra)

        first = ordered_records[0]
        evaluated_at = max(r.evaluated_at for r in ordered_records)
        stored_execution_id = self._extract_execution_id(ordered_records)
        evaluation_key = next((r.evaluation_key for r in ordered_records if r.evaluation_key), None)

        ast_rec = by_name.get(MetricName.ASSERTION_QUALITY.value)
        if ast_rec is not None and ast_rec.details and "assertions" in ast_rec.details:
            assertion_details = AssertionDetailsOutput.model_validate(
                {k: v for k, v in ast_rec.details.items() if k != "unit"}
            )
        else:
            assertion_details = AssertionDetailsOutput(
                score=None,
                summary={
                    "total": 0,
                    "verified": 0,
                    "failed": 0,
                    "ineffective": 0,
                    "unchecked": 0,
                    "reviewed": 0,
                    "meaningful_reviewed": 0,
                    "pass_rate": None,
                    "density": None,
                    "assertion_less_cases": 0,
                    "coverage_factor": None,
                },
                assertions=[],
                unavailable_reason="Assertion analysis has not been recorded",
            )

        mut_rec = by_name.get(MetricName.MUTATION_SCORE.value)
        mutation_details: MutationDetailsOutput | None = None
        if mut_rec is not None and mut_rec.details and "mutants" in mut_rec.details:
            mutation_details = MutationDetailsOutput.model_validate(
                {
                    "mutants": mut_rec.details["mutants"],
                    "summary": mut_rec.details["summary"],
                }
            )

        cov_rec = by_name.get(MetricName.LINE_COVERAGE.value)
        coverage_details: CoverageDetailsOutput | None = None
        if cov_rec is not None and cov_rec.details and "total_lines" in cov_rec.details:
            branch_rec = by_name.get(MetricName.BRANCH_COVERAGE.value)
            branch = branch_rec.details if branch_rec is not None and branch_rec.details else {}
            coverage_details = CoverageDetailsOutput.model_validate(
                {
                    "covered_lines": cov_rec.details["covered_lines"],
                    "total_lines": cov_rec.details["total_lines"],
                    "covered_ranges": cov_rec.details.get("covered_ranges", []),
                    "missed_ranges": cov_rec.details.get("missed_ranges", []),
                    "covered_branches": branch.get("covered_branches"),
                    "total_branches": branch.get("total_branches"),
                    "missing_arcs": branch.get("missing_arcs", []),
                }
            )

        return RunEvaluationOutput(
            project_id=project_id,
            run_id=run_id,
            execution_id=stored_execution_id,
            evaluation_key=evaluation_key,
            evaluation_scope="execution" if stored_execution_id is not None else "run",
            snapshot_id=first.snapshot_id,
            source_sha256=first.source_sha256,
            evaluated_at=evaluated_at,
            metric_records=[self._to_metric_output(r) for r in ordered_records],
            assertion_details=assertion_details,
            mutation_details=mutation_details,
            coverage_details=coverage_details,
        )

    @staticmethod
    def _artifact_code_for_run(gen_run: GenerationRun) -> str | None:
        if gen_run.parsed_code and gen_run.parsed_code.strip():
            return gen_run.parsed_code
        return gen_run.generated_code

    @staticmethod
    def _artifact_sha_for_run(gen_run: GenerationRun, artifact_code: str | None) -> str | None:
        if gen_run.artifact_sha256:
            return gen_run.artifact_sha256
        if artifact_code and artifact_code.strip():
            return sha256_text(artifact_code)
        return None

    def _evaluate_attempts_structural(
        self,
        gen_run: GenerationRun,
        attempts: Sequence[GenerationAttempt],
        *,
        output_schema: Mapping[str, Any] | None,
    ) -> tuple[int, int, bool, str | None, str | None]:
        """Return (received_count, schema_valid_count, latest_schema_valid, latest_artifact_code, structural_reason)."""
        if attempts:
            received = 0
            valid_count = 0
            latest_valid = False
            artifact_code = None
            latest_reason: str | None = None
            for att in attempts:
                has_response = (
                    att.validation is not None
                    or (att.response_metadata or {}).get("response_chars") is not None
                    or (att.attempt_no == attempts[-1].attempt_no
                        and gen_run.generated_code is not None)
                )
                if not has_response:
                    continue
                received += 1
                is_final_attempt = att.attempt_no == attempts[-1].attempt_no
                raw_for_attempt = (
                    (gen_run.generated_code or gen_run.parsed_code) if is_final_attempt else None
                )
                ok, extracted_code, reason = is_response_structurally_valid(
                    raw_for_attempt,
                    output_schema=output_schema,
                    validation=att.validation if isinstance(att.validation, Mapping) else None,
                )
                if ok:
                    valid_count += 1
                else:
                    latest_reason = reason
                if is_final_attempt:
                    latest_valid = ok
                    if ok and extracted_code:
                        artifact_code = gen_run.parsed_code or extracted_code
            return received, valid_count, latest_valid, artifact_code, latest_reason

        # Legacy fallback when no GenerationAttempt rows exist for this run.
        raw_text = gen_run.generated_code if gen_run.generated_code is not None else gen_run.parsed_code
        has_response = (
            raw_text is not None
            or (
                isinstance(gen_run.validation, Mapping)
                and (gen_run.validation.get("stages") or {}).get("generated") == "PASSED"
            )
        )
        if not has_response:
            return 0, 0, False, None, "No LLM response was received"

        ok, extracted_code, reason = is_response_structurally_valid(
            raw_text,
            output_schema=output_schema,
            validation=gen_run.validation if isinstance(gen_run.validation, Mapping) else None,
        )
        artifact_code = (gen_run.parsed_code or extracted_code) if ok and extracted_code else None
        return 1, (1 if ok else 0), ok, artifact_code, reason

    def _unpack_execution_evidence(
        self,
        execution: Execution | None,
        *,
        expected_source_sha256: str | None,
        expected_artifact_sha256: str | None,
    ) -> dict[str, Any]:
        """Validate cryptographic hash bindings and parse trusted internal measurement_evidence."""
        out: dict[str, Any] = {
            "hash_mismatch_reason": None,
            "collection": None,
            "runtime": None,
            "coverage_trace": None,
            "coverage_measurement": None,
            "coverage_error": None,
            "mutation_report": None,
            "mutation_error": None,
            "duration": None,
            "tool_versions": {},
        }
        if execution is None:
            return out

        status = execution.status
        if status in {
            ExecutionStatus.BLOCKED.value,
            ExecutionStatus.QUEUED.value,
            ExecutionStatus.PENDING.value,
            ExecutionStatus.RUNNING.value,
            ExecutionStatus.CANCELLING.value,
            ExecutionStatus.CANCELLED.value,
        }:
            return out

        ev = execution.measurement_evidence
        if isinstance(ev, Mapping):
            ev_source = ev.get("source_sha256") or execution.source_sha256
            ev_artifact = ev.get("artifact_sha256") or execution.artifact_sha256
            if (
                expected_source_sha256 is not None
                and ev_source is not None
                and str(ev_source).lower() != expected_source_sha256.lower()
            ):
                out["hash_mismatch_reason"] = (
                    "Execution measurement_evidence source_sha256 does not match frozen target source"
                )
                return out
            if (
                expected_artifact_sha256 is not None
                and ev_artifact is not None
                and str(ev_artifact).lower() != expected_artifact_sha256.lower()
            ):
                out["hash_mismatch_reason"] = (
                    "Execution measurement_evidence artifact_sha256 does not match generated test artifact"
                )
                return out
            if ev.get("verified") is not True:
                return out

            raw_tools = ev.get("tool_versions")
            if isinstance(raw_tools, Mapping):
                out["tool_versions"] = {str(k): str(v) for k, v in raw_tools.items() if v is not None}

            col = ev.get("collection")
            if isinstance(col, Mapping):
                col_status = str(col.get("status", "COMPLETED")).strip().upper()
                col_count = int(col.get("collected_count", 0))
                col_passed = bool(col.get("collection_passed", col_count > 0))
                nodeids = [str(x) for x in (col.get("collected_nodeids") or []) if isinstance(x, str)]
                col_ver = str(col["tool_version"]) if col.get("tool_version") else out["tool_versions"].get("pytest")
                if col_ver:
                    out["tool_versions"]["pytest"] = col_ver
                out["collection"] = CollectionTracePayload(
                    collected_count=col_count,
                    collection_passed=col_passed,
                    collected_nodeids=nodeids,
                    runner_status=col_status,
                    error_message=str(col["error_message"]) if col.get("error_message") else None,
                    tool_version=col_ver,
                    verified=True,
                )

            rt = ev.get("runtime")
            if isinstance(rt, Mapping):
                rt_status = str(rt.get("status", "COMPLETED")).strip().upper()
                out["runtime"] = RuntimeExecutionPayload(
                    passed=int(rt.get("passed", execution.passed_cases)),
                    failed=int(rt.get("failed", execution.failed_cases)),
                    error=int(rt.get("error", execution.error_cases)),
                    skipped=int(rt.get("skipped", execution.skipped_cases)),
                    timeout=int(rt.get("timeout", execution.timeout_cases)),
                    runner_status=rt_status,
                    error_message=str(rt["error_message"]) if rt.get("error_message") else None,
                    tool_version=out["tool_versions"].get("pytest"),
                    verified=True,
                )

            runner_ev = ev.get("runner")
            if isinstance(runner_ev, Mapping):
                r_status = str(runner_ev.get("status", status)).strip().upper()
                if status in {"FAILED", "TIMEOUT"}:
                    r_status = status
                dur_ms = runner_ev.get("duration_ms", execution.duration_ms)
                out["duration"] = RunnerDurationPayload(
                    duration_ms=int(dur_ms) if dur_ms is not None else None,
                    runner_status=r_status,
                    error_message=str(runner_ev["error_message"]) if runner_ev.get("error_message") else None,
                    verified=True,
                )

            cov = ev.get("coverage")
            if isinstance(cov, Mapping):
                cov_status = str(cov.get("runner_status", "COMPLETED")).strip().upper()
                cov_err = str(cov["error_message"]) if cov.get("error_message") else None
                cov_ver = str(cov["tool_version"]) if cov.get("tool_version") else out["tool_versions"].get("coverage.py")
                if "report" in cov and cov["report"] is not None:
                    try:
                        parsed_cov = parse_coverage_report(
                            cov["report"],
                            runner_status=cov_status,
                            error_message=cov_err,
                        )
                        if parsed_cov.tool_version:
                            out["tool_versions"]["coverage.py"] = parsed_cov.tool_version
                        elif cov_ver:
                            out["tool_versions"]["coverage.py"] = cov_ver
                        out["coverage_measurement"] = parsed_cov
                    except (ValueError, TypeError) as exc:
                        out["coverage_error"] = f"Invalid runner coverage report: {exc}"
                elif "trace" in cov and isinstance(cov["trace"], Mapping):
                    tr = cov["trace"]
                    if cov_ver:
                        out["tool_versions"]["coverage.py"] = cov_ver
                    out["coverage_trace"] = CoverageTracePayload(
                        covered_lines=int(tr.get("covered_lines", 0)),
                        total_lines=int(tr.get("total_lines", 0)),
                        covered_ranges=[str(x) for x in (tr.get("covered_ranges") or [])],
                        missed_ranges=[str(x) for x in (tr.get("missed_ranges") or [])],
                        runner_status=cov_status,
                        error_message=cov_err,
                        verified=True,
                    )
                    if "covered_branches" in tr and "total_branches" in tr and tr["total_branches"] is not None:
                        out["coverage_measurement"] = CoverageMeasurement(
                            statements=out["coverage_trace"],
                            branches=BranchCoverage(
                                covered=int(tr["covered_branches"]),
                                total=int(tr["total_branches"]),
                                missing_arcs=[str(x) for x in (tr.get("missing_arcs") or [])],
                            ),
                            tool_version=cov_ver,
                            target_file="target.py",
                            runner_status=cov_status,
                            error_message=cov_err,
                        )
                elif cov_status in {"TIMEOUT", "FAILED", "ERROR"}:
                    out["coverage_trace"] = CoverageTracePayload(
                        covered_lines=0,
                        total_lines=0,
                        runner_status=cov_status,
                        error_message=cov_err,
                        verified=True,
                    )
                    out["coverage_measurement"] = CoverageMeasurement(
                        statements=out["coverage_trace"],
                        branches=None,
                        tool_version=cov_ver,
                        target_file="target.py",
                        runner_status=cov_status,
                        error_message=cov_err,
                    )

            mut = ev.get("mutation")
            if isinstance(mut, Mapping):
                try:
                    parsed_mut = parse_mutmut_report(mut)
                    if parsed_mut.tool_version:
                        out["tool_versions"]["mutmut"] = parsed_mut.tool_version
                    out["mutation_report"] = parsed_mut
                except (ValueError, TypeError) as exc:
                    out["mutation_error"] = f"Invalid runner mutation report: {exc}"

            return out

        # No measurement_evidence JSON present, but execution reached TIMEOUT or runner FAILED.
        err_info = execution.error_info if isinstance(execution.error_info, Mapping) else {}
        err_stage = str(err_info.get("stage") or "")
        err_msg = str(err_info.get("message") or "") or None
        if status == ExecutionStatus.TIMEOUT.value:
            out["runtime"] = RuntimeExecutionPayload(
                passed=execution.passed_cases,
                failed=execution.failed_cases,
                error=execution.error_cases,
                skipped=execution.skipped_cases,
                timeout=execution.timeout_cases,
                runner_status="TIMEOUT",
                error_message=err_msg or "Execution runner timed out",
                verified=True,
            )
            out["duration"] = RunnerDurationPayload(
                duration_ms=execution.duration_ms,
                runner_status="TIMEOUT",
                error_message=err_msg or "Execution runner timed out",
                verified=True,
            )
        elif status == ExecutionStatus.FAILED.value and err_stage == "runner":
            out["runtime"] = RuntimeExecutionPayload(
                passed=0,
                failed=0,
                error=0,
                runner_status="FAILED",
                error_message=err_msg or "Execution runner failed",
                verified=True,
            )
            out["duration"] = RunnerDurationPayload(
                duration_ms=execution.duration_ms,
                runner_status="FAILED",
                error_message=err_msg or "Execution runner failed",
                verified=True,
            )
        return out

    def _compute_dispatched_generation_counts(
        self,
        runs: Sequence[GenerationRun],
        attempts_by_run: Mapping[uuid.UUID, Sequence[GenerationAttempt]],
        executions_by_run: Mapping[uuid.UUID, Sequence[Execution]],
        *,
        snapshot: ExperimentSnapshot,
    ) -> tuple[int, int, int]:
        """Return (dispatched_calls, successful_calls, unverified_syntax_valid_calls) across runs."""
        dispatched = 0
        successful = 0
        unverified_syntax = 0

        for gr in runs:
            _, expected_source_sha, output_schema, _ = self._resolve_frozen_run_context(
                gr.project_id, gr
            )
            run_execs = list(executions_by_run.get(gr.id, ()))
            attempts = list(attempts_by_run.get(gr.id, ()))

            if attempts:
                sent_attempts = [
                    a for a in attempts if a.dispatch_state in (DispatchState.SENT.value, DispatchState.UNKNOWN.value)
                ]
                for att in sent_attempts:
                    dispatched += 1
                    is_final = att.attempt_no == attempts[-1].attempt_no
                    att_syntax_ok = False
                    att_sha = att.artifact_sha256
                    if isinstance(att.validation, Mapping):
                        stages = att.validation.get("stages")
                        if isinstance(stages, Mapping):
                            att_syntax_ok = stages.get("syntax_valid") == "PASSED"
                        elif "syntax_valid" in att.validation:
                            att_syntax_ok = bool(att.validation.get("syntax_valid"))
                    elif is_final:
                        raw = gr.generated_code if gr.generated_code is not None else gr.parsed_code
                        ok, code, _ = is_response_structurally_valid(raw, output_schema=output_schema)
                        if ok and code:
                            try:
                                parse_artifact(code)
                                att_syntax_ok = True
                                att_sha = att_sha or self._artifact_sha_for_run(gr, code)
                            except SyntaxError:
                                att_syntax_ok = False

                    if not att_syntax_ok:
                        continue

                    collection_state = self._verified_collection_for_artifact(
                        run_execs,
                        expected_source_sha256=expected_source_sha,
                        expected_artifact_sha256=att_sha or (gr.artifact_sha256 if is_final else None),
                    )
                    if collection_state is True:
                        successful += 1
                    elif collection_state is None:
                        unverified_syntax += 1
                continue

            # Legacy fallback when no GenerationAttempt rows exist for this GenerationRun.
            if not self._legacy_run_was_dispatched(gr):
                continue
            dispatched += 1

            raw = gr.generated_code if gr.generated_code is not None else gr.parsed_code
            ok, extracted_code, _ = is_response_structurally_valid(
                raw,
                output_schema=output_schema,
                validation=gr.validation if isinstance(gr.validation, Mapping) else None,
            )
            code_to_parse = (gr.parsed_code or extracted_code) if ok else None
            syntax_ok = False
            if code_to_parse and code_to_parse.strip():
                try:
                    parse_artifact(code_to_parse)
                    syntax_ok = True
                except SyntaxError:
                    syntax_ok = False

            if not syntax_ok:
                continue

            art_sha = self._artifact_sha_for_run(gr, code_to_parse)
            collection_state = self._verified_collection_for_artifact(
                run_execs,
                expected_source_sha256=expected_source_sha,
                expected_artifact_sha256=art_sha,
            )
            if collection_state is True:
                successful += 1
            elif collection_state is None:
                unverified_syntax += 1

        return dispatched, successful, unverified_syntax

    @staticmethod
    def _legacy_run_was_dispatched(gr: GenerationRun) -> bool:
        status_upper = str(gr.status or "").strip().upper()
        if status_upper in {"QUEUED", "PENDING", "PAUSED"}:
            return False
        if status_upper == "CANCELLED":
            return bool(
                gr.generated_code is not None
                or gr.response_metadata is not None
                or gr.attempt_count > 0
            )
        if status_upper in {"FAILED", "TIMEOUT"} and isinstance(gr.error_info, Mapping):
            stage = str(gr.error_info.get("stage") or "").strip().lower()
            dispatch_flag = str(gr.error_info.get("dispatch_state") or "").strip().upper()
            if stage in _PRE_DISPATCH_STAGES or dispatch_flag == DispatchState.NOT_SENT.value:
                return False
        return status_upper in {"COMPLETED", "FAILED", "TIMEOUT"} or gr.attempt_count > 0

    def _verified_collection_for_artifact(
        self,
        executions: Sequence[Execution],
        *,
        expected_source_sha256: str | None,
        expected_artifact_sha256: str | None,
    ) -> bool | None:
        """Return True if verified collection passed, False if verified collection failed (0 collected), None if unverified."""
        for ex in executions:
            unpacked = self._unpack_execution_evidence(
                ex,
                expected_source_sha256=expected_source_sha256,
                expected_artifact_sha256=expected_artifact_sha256,
            )
            if unpacked["hash_mismatch_reason"]:
                continue
            col: CollectionTracePayload | None = unpacked["collection"]
            if col is not None and col.verified and col.runner_status.strip().upper() == "COMPLETED":
                return bool(col.collection_passed and col.collected_count > 0)
        return None

    def evaluate_run(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        run_id: uuid.UUID,
        payload: EvaluateRunInput | None = None,
    ) -> RunEvaluationOutput:
        self._require_project(owner_id, project_id)
        self.repo.lock_run(project_id, run_id)
        gen_run = self._require_owned_run(project_id, run_id)
        snapshot, source_sha256, output_schema, schema_version = self._resolve_frozen_run_context(
            project_id, gen_run
        )

        req = payload or EvaluateRunInput()
        execution: Execution | None = None
        if req.execution_id is not None:
            execution = self.repo.get_execution(req.execution_id)
            if execution is None or execution.project_id != project_id:
                raise AppError(ErrorCode.NOT_FOUND, "Execution not found")
            if execution.generation_run_id != run_id:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "Execution does not belong to the specified generation run",
                    {"execution_id": "Execution must belong to this generation run"},
                )
            if (
                execution.source_sha256 is not None
                and source_sha256 is not None
                and execution.source_sha256.lower() != source_sha256.lower()
            ):
                raise AppError(
                    ErrorCode.SNAPSHOT_IMMUTABLE,
                    "Execution source_sha256 diverges from the frozen experiment snapshot",
                    {"execution_id": "Execution source does not match frozen snapshot"},
                )

        attempts = self.repo.list_attempts_for_run(run_id)
        reviews = self.repo.list_assertion_reviews(project_id, run_id)

        run_status = RunLifecycleStatus(str(gen_run.status).strip().upper())
        failure_reason: str | None = None
        if isinstance(gen_run.error_info, Mapping) and gen_run.error_info.get("message"):
            failure_reason = str(gen_run.error_info["message"])

        received_count, schema_valid_count, latest_schema_valid, artifact_code, struct_reason = (
            self._evaluate_attempts_structural(gen_run, attempts, output_schema=output_schema)
        )
        artifact_sha = self._artifact_sha_for_run(gen_run, artifact_code)

        evidence = self._unpack_execution_evidence(
            execution,
            expected_source_sha256=source_sha256,
            expected_artifact_sha256=artifact_sha,
        )
        mismatch_reason: str | None = evidence["hash_mismatch_reason"]

        try:
            structural_outcome = score_structural_validity(
                received_responses=received_count,
                schema_valid_responses=schema_valid_count,
                schema_version=schema_version,
                reason=struct_reason,
            )
            syntax_outcome = score_syntax_validity(
                run_status,
                artifact_code,
                target_function=gen_run.function_name,
                failure_reason=struct_reason or failure_reason,
                schema_valid=latest_schema_valid,
            )
            syntax_valid_artifacts = (
                1
                if (
                    syntax_outcome.state == MetricState.MEASURED
                    and syntax_outcome.numeric_value == 100.0
                )
                else 0
            )
            collection_outcome = score_pytest_collection(
                syntax_valid_artifacts=syntax_valid_artifacts,
                trace=evidence["collection"],
                execution_enabled=False,
                hash_mismatch_reason=mismatch_reason,
            )
            runtime_pass_outcome = score_runtime_pass_rate(
                evidence["runtime"],
                execution_enabled=False,
                hash_mismatch_reason=mismatch_reason,
            )

            cov_measurement: CoverageMeasurement | None = evidence["coverage_measurement"]
            cov_trace: CoverageTracePayload | None = (
                cov_measurement.statements
                if cov_measurement is not None
                else evidence["coverage_trace"]
            )
            if mismatch_reason:
                line_cov_outcome = MetricOutcome(
                    MetricName.LINE_COVERAGE,
                    MetricState.FAILED,
                    reason=mismatch_reason,
                    details={"unit": "percent"},
                )
                branch_cov_outcome = MetricOutcome(
                    MetricName.BRANCH_COVERAGE,
                    MetricState.FAILED,
                    reason=mismatch_reason,
                    details={"unit": "percent"},
                )
            elif evidence["coverage_error"]:
                line_cov_outcome = MetricOutcome(
                    MetricName.LINE_COVERAGE,
                    MetricState.FAILED,
                    reason=evidence["coverage_error"],
                    details={"unit": "percent"},
                )
                branch_cov_outcome = MetricOutcome(
                    MetricName.BRANCH_COVERAGE,
                    MetricState.FAILED,
                    reason=evidence["coverage_error"],
                    details={"unit": "percent"},
                )
            elif cov_trace is None and cov_measurement is None:
                line_cov_outcome = MetricOutcome(
                    MetricName.LINE_COVERAGE,
                    MetricState.NOT_APPLICABLE,
                    reason=SANDBOX_DISABLE_REASON,
                    details={"unit": "percent"},
                )
                branch_cov_outcome = MetricOutcome(
                    MetricName.BRANCH_COVERAGE,
                    MetricState.NOT_APPLICABLE,
                    reason=SANDBOX_DISABLE_REASON,
                    details={"unit": "percent"},
                )
            else:
                line_cov_outcome = score_line_coverage(
                    RunLifecycleStatus.COMPLETED,
                    cov_trace,
                    execution_enabled=True,
                )
                branch_cov_outcome = score_branch_coverage(
                    RunLifecycleStatus.COMPLETED,
                    cov_measurement,
                    execution_enabled=True,
                )

            mut_report: MutationReport | None = evidence["mutation_report"]
            if mismatch_reason:
                mutation_outcome = MetricOutcome(
                    MetricName.MUTATION_SCORE,
                    MetricState.FAILED,
                    reason=mismatch_reason,
                    details={"unit": "percent"},
                )
            elif evidence["mutation_error"]:
                mutation_outcome = MetricOutcome(
                    MetricName.MUTATION_SCORE,
                    MetricState.FAILED,
                    reason=evidence["mutation_error"],
                    details={"unit": "percent"},
                )
            elif mut_report is None:
                mutation_outcome = MetricOutcome(
                    MetricName.MUTATION_SCORE,
                    MetricState.NOT_APPLICABLE,
                    reason=SANDBOX_DISABLE_REASON,
                    details={"unit": "percent"},
                )
            else:
                mutation_outcome = score_mutation_results(
                    RunLifecycleStatus.COMPLETED,
                    mut_report,
                    execution_enabled=True,
                )

            assertion_outcome = score_assertion_quality(
                run_status,
                artifact_code if syntax_valid_artifacts == 1 else None,
                reviews=reviews,
                failure_reason=failure_reason,
            )
            duration_outcome = score_execution_duration(
                evidence["duration"],
                execution_enabled=False,
                hash_mismatch_reason=mismatch_reason,
            )

            exec_candidates = (
                [execution]
                if execution is not None
                else self.repo.list_executions_for_runs(project_id, [run_id]).get(run_id, [])
            )
            dispatched, successful, unverified_syntax = self._compute_dispatched_generation_counts(
                [gen_run],
                {run_id: attempts},
                {run_id: exec_candidates},
                snapshot=snapshot,
            )
            gen_success_outcome = score_generation_success_rate(
                dispatched_calls=dispatched,
                successful_calls=successful,
                unverified_syntax_valid_calls=unverified_syntax,
                total_planned_runs=1,
            )
        except ValueError as exc:
            raise AppError(ErrorCode.INPUT_INVALID, str(exc)) from exc

        evaluation_key = _compute_evaluation_key(
            {
                "evaluator_version": EVALUATOR_VERSION,
                "scope": "execution" if req.execution_id is not None else "run",
                "project_id": str(project_id),
                "snapshot_id": str(snapshot.id),
                "run_id": str(run_id),
                "execution_id": str(req.execution_id) if req.execution_id is not None else None,
                "source_sha256": source_sha256,
                "artifact_sha256": artifact_sha,
                "run_status": run_status.value,
                "run_validation": gen_run.validation,
                "attempts": [
                    {
                        "no": a.attempt_no,
                        "dispatch": a.dispatch_state,
                        "received": a.response_received_at is not None,
                        "artifact_sha256": a.artifact_sha256,
                        "validation": a.validation,
                    }
                    for a in attempts
                ],
                "execution": (
                    {
                        "status": execution.status,
                        "duration_ms": execution.duration_ms,
                        "source_sha256": execution.source_sha256,
                        "artifact_sha256": execution.artifact_sha256,
                        "evidence": execution.measurement_evidence,
                        "error_info": execution.error_info,
                    }
                    if execution is not None
                    else None
                ),
                "reviews": [
                    {"id": r.assertion_id, "label": r.rubric_label, "updated_at": r.updated_at.isoformat()}
                    for r in reviews
                ],
                "gen_success_counts": [dispatched, successful, unverified_syntax],
            }
        )

        now = utcnow()
        outcomes: tuple[MetricOutcome, ...] = (
            structural_outcome,
            syntax_outcome,
            collection_outcome,
            runtime_pass_outcome,
            line_cov_outcome,
            branch_cov_outcome,
            mutation_outcome,
            assertion_outcome,
            duration_outcome,
            gen_success_outcome,
        )
        tool_versions = evidence["tool_versions"]
        runtime_versions: dict[MetricName, str | None] = {
            MetricName.PYTEST_COLLECTION: tool_versions.get("pytest"),
            MetricName.RUNTIME_PASS_RATE: tool_versions.get("pytest"),
            MetricName.LINE_COVERAGE: tool_versions.get("coverage.py"),
            MetricName.BRANCH_COVERAGE: tool_versions.get("coverage.py"),
            MetricName.MUTATION_SCORE: tool_versions.get("mutmut"),
            MetricName.EXECUTION_DURATION: tool_versions.get("sandbox-runner"),
        }
        parameters: dict[MetricName, dict[str, Any]] = {
            MetricName.STRUCTURAL_VALIDITY: {"schema_version": schema_version},
            MetricName.SYNTAX_VALIDITY: {"target_function": gen_run.function_name},
            MetricName.PYTEST_COLLECTION: {"mode": "sandbox-runner"},
            MetricName.RUNTIME_PASS_RATE: {"exclude": ["SKIPPED", "TIMEOUT"]},
            MetricName.LINE_COVERAGE: {
                "report": (
                    "coverage-json"
                    if cov_measurement is not None and cov_measurement.branches is not None
                    else ("coverage-json" if cov_measurement is not None else ("coverage-trace" if cov_trace is not None else None))
                ),
                "target_file": cov_measurement.target_file if cov_measurement is not None else None,
            },
            MetricName.BRANCH_COVERAGE: {
                "report": "coverage-json" if cov_measurement is not None else None,
                "branch": bool(cov_measurement and cov_measurement.branches is not None),
            },
            MetricName.MUTATION_SCORE: {
                "report": "mutmut" if mut_report is not None else None,
                "exclude": ["TIMEOUT", "ERROR", "INVALID", "EQUIVALENT"],
            },
            MetricName.ASSERTION_QUALITY: {"reviewed_assertions": len(reviews)},
            MetricName.EXECUTION_DURATION: {"unit": "seconds"},
            MetricName.GENERATION_SUCCESS_RATE: {"scope": "run"},
        }

        batch_items = [
            (
                outcome,
                build_provenance(
                    outcome.metric_name,
                    run_id=run_id,
                    snapshot_id=snapshot.id,
                    source_sha256=source_sha256,
                    generated_code=artifact_code,
                    artifact_sha256=artifact_sha,
                    evaluated_at=now,
                    runtime_tool_version=runtime_versions.get(outcome.metric_name),
                    parameters=parameters.get(outcome.metric_name),
                    execution_id=req.execution_id,
                    evaluation_key=evaluation_key,
                ),
            )
            for outcome in outcomes
        ]

        records = self.repo.insert_metric_batch(
            project_id=project_id,
            snapshot_id=snapshot.id,
            run_id=run_id,
            execution_id=req.execution_id,
            evaluation_key=evaluation_key,
            source_sha256=source_sha256,
            evaluated_at=now,
            items=batch_items,
        )
        self.db.commit()
        return self._build_run_output(project_id, run_id, records)

    def get_run_evaluation(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        run_id: uuid.UUID,
        *,
        execution_id: uuid.UUID | None = None,
    ) -> RunEvaluationOutput:
        self._require_project(owner_id, project_id)
        self._require_owned_run(project_id, run_id)

        if execution_id is not None:
            execution = self.repo.get_execution(execution_id)
            if (
                execution is None
                or execution.project_id != project_id
                or execution.generation_run_id != run_id
            ):
                raise AppError(ErrorCode.NOT_FOUND, "Run evaluation not found")
            records = self.repo.get_latest_metrics_for_run(
                project_id,
                run_id,
                execution_id=execution_id,
                strict_execution_filter=True,
            )
        else:
            records = self.repo.get_latest_metrics_for_run(
                project_id,
                run_id,
                strict_execution_filter=False,
            )

        if not records:
            raise AppError(ErrorCode.NOT_FOUND, "Run evaluation not found")
        return self._build_run_output(project_id, run_id, records)

    def evaluate_snapshot_generation_success(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        snapshot_id: uuid.UUID,
        payload: SnapshotGenerationSuccessInput | None = None,
    ) -> SnapshotGenerationSuccessOutput:
        _ = payload  # Public schema forbids extra/client-supplied run fields (H02).
        self._require_project(owner_id, project_id)
        snapshot = self.repo.get_snapshot_by_project(project_id, snapshot_id)
        if snapshot is None:
            raise AppError(ErrorCode.NOT_FOUND, "Experiment snapshot not found")

        gen_runs = self.repo.list_generation_runs_for_snapshot(project_id, snapshot.id)
        run_ids = [gr.id for gr in gen_runs]
        attempts_by_run = self.repo.list_attempts_for_runs(run_ids)
        executions_by_run = self.repo.list_executions_for_runs(project_id, run_ids)

        # Ensure every terminal generation run in the snapshot has a current run-level evaluation batch.
        for gr in gen_runs:
            status_upper = str(gr.status or "").strip().upper()
            if status_upper in {
                RunLifecycleStatus.COMPLETED.value,
                RunLifecycleStatus.FAILED.value,
                RunLifecycleStatus.TIMEOUT.value,
            }:
                if not self.repo.get_latest_metrics_for_run(
                    project_id, gr.id, strict_execution_filter=False
                ):
                    self.evaluate_run(owner_id, project_id, gr.id, EvaluateRunInput())

        dispatched_calls, successful_calls, unverified_syntax = (
            self._compute_dispatched_generation_counts(
                gen_runs,
                attempts_by_run,
                executions_by_run,
                snapshot=snapshot,
            )
        )
        total_planned_runs = snapshot.run_count

        outcome = score_generation_success_rate(
            dispatched_calls=dispatched_calls,
            successful_calls=successful_calls,
            unverified_syntax_valid_calls=unverified_syntax,
            total_planned_runs=total_planned_runs,
            metric_name=MetricName.GENERATION_SUCCESS_RATE,
        )

        evaluation_key = _compute_evaluation_key(
            {
                "evaluator_version": EVALUATOR_VERSION,
                "scope": "snapshot",
                "project_id": str(project_id),
                "snapshot_id": str(snapshot.id),
                "snapshot_sha256": snapshot.snapshot_sha256,
                "dispatched_calls": dispatched_calls,
                "successful_calls": successful_calls,
                "unverified_syntax": unverified_syntax,
                "runs": [
                    {
                        "id": str(gr.id),
                        "status": gr.status,
                        "artifact_sha256": gr.artifact_sha256,
                        "attempts": [
                            (a.attempt_no, a.dispatch_state, a.artifact_sha256)
                            for a in attempts_by_run.get(gr.id, ())
                        ],
                        "executions": [
                            (str(ex.id), ex.status, ex.measurement_evidence)
                            for ex in executions_by_run.get(gr.id, ())
                        ],
                    }
                    for gr in gen_runs
                ],
            }
        )

        now = utcnow()
        provenance = build_provenance(
            MetricName.GENERATION_SUCCESS_RATE,
            run_id=None,
            snapshot_id=snapshot.id,
            source_sha256=snapshot.source_sha256,
            generated_code=None,
            evaluated_at=now,
            parameters={
                "scope": "snapshot",
                "snapshot_sha256": snapshot.snapshot_sha256,
                "planned_runs": total_planned_runs,
                "dispatched_calls": dispatched_calls,
            },
            evaluation_key=evaluation_key,
        )
        [persisted] = self.repo.insert_metric_batch(
            project_id=project_id,
            snapshot_id=snapshot.id,
            run_id=None,
            execution_id=None,
            evaluation_key=evaluation_key,
            source_sha256=snapshot.source_sha256,
            evaluated_at=now,
            items=[(outcome, provenance)],
        )
        self.db.commit()

        return SnapshotGenerationSuccessOutput(
            project_id=project_id,
            snapshot_id=snapshot.id,
            source_sha256=snapshot.source_sha256,
            total_planned_runs=total_planned_runs,
            dispatched_runs=dispatched_calls,
            evaluated_runs=dispatched_calls,
            valid_runs=successful_calls,
            metric=self._to_metric_output(persisted),
        )

    def upsert_assertion_reviews(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        run_id: uuid.UUID,
        payload: AssertionReviewBatchInput,
    ) -> AssertionReviewListOutput:
        self._require_project(owner_id, project_id)
        self.repo.lock_run(project_id, run_id)
        gen_run = self._require_owned_run(project_id, run_id)

        known_assertion_ids: set[str] = set()
        artifact_code = self._artifact_code_for_run(gen_run)
        if artifact_code:
            extracted_code = extract_python_code(artifact_code).code
            analysis = analyze_assertions(extracted_code or artifact_code)
            known_assertion_ids = {item.id for item in analysis.assertions}
        else:
            records = self.repo.get_latest_metrics_for_run(
                project_id, run_id, strict_execution_filter=False
            )
            for rec in records:
                if rec.metric_name == MetricName.ASSERTION_QUALITY.value:
                    raw_assertions = rec.details.get("assertions")
                    if isinstance(raw_assertions, list):
                        known_assertion_ids = {
                            str(item["id"])
                            for item in raw_assertions
                            if isinstance(item, Mapping) and "id" in item
                        }
                    break

        now = utcnow()
        for item in payload.reviews:
            clean_id = item.assertion_id.strip()
            if not clean_id:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    "assertion_id must not be empty",
                    {"assertion_id": "Must be a non-empty assertion identifier"},
                )
            if clean_id not in known_assertion_ids:
                raise AppError(
                    ErrorCode.INPUT_INVALID,
                    f"Assertion '{clean_id}' does not exist in evaluated run",
                    {"assertion_id": f"Unknown assertion '{clean_id}'"},
                )
            scrubbed_notes = (
                redact_secrets(item.notes.strip())
                if item.notes is not None and item.notes.strip()
                else None
            )
            self.repo.upsert_assertion_review(
                project_id=project_id,
                run_id=run_id,
                assertion_id=clean_id,
                rubric_label=item.rubric_label,
                notes=scrubbed_notes,
                reviewer_id=owner_id,
                now=now,
            )

        self.audit.record(AuditAction.EVALUATION_ASSERTION_REVIEWED, owner_id)
        self.db.commit()
        reviews = self.repo.list_assertion_reviews(project_id, run_id)
        return AssertionReviewListOutput(
            project_id=project_id,
            run_id=run_id,
            reviews=[self._to_review_output(r) for r in reviews],
        )

    def list_assertion_reviews(
        self, owner_id: uuid.UUID, project_id: uuid.UUID, run_id: uuid.UUID
    ) -> AssertionReviewListOutput:
        self._require_project(owner_id, project_id)
        self._require_owned_run(project_id, run_id)
        reviews = self.repo.list_assertion_reviews(project_id, run_id)
        return AssertionReviewListOutput(
            project_id=project_id,
            run_id=run_id,
            reviews=[self._to_review_output(r) for r in reviews],
        )
