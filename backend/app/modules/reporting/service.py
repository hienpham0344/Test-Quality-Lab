"""Reporting service: honest summaries, unified L1-L5 comparison, 10-metric CSV exports, and transactional UC-13 deletion."""

from __future__ import annotations

import json
import logging
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import get_settings
from app.core.exceptions import AppError, ErrorCode
from app.core.logging import redact_secrets, redact_value
from app.infrastructure.queue import artifact_cleanup as artifact_cleanup_queue
from app.infrastructure.sandbox.policy import SandboxPolicy
from app.modules.audit.cleanup import ArtifactCleanupRepository
from app.modules.audit.service import AuditAction, AuditService
from app.modules.projects.repository import ProjectRepository
from app.modules.reporting.csv_export import (
    format_metric_csv_cell,
    resolve_safe_artifact_path,
    serialize_csv_rows,
)
from app.modules.reporting.history import HistoryFilters, normalize_run_filters
from app.modules.reporting.models import ReportRunRecord
from app.modules.reporting.repository import MetricProjection, ReportingRepository, UnifiedRunView
from app.modules.reporting.schemas import (
    APPENDIX_D_METRICS,
    ComparabilityChecksOutput,
    ComparabilityOutput,
    ComparabilityStatus,
    MetricDisplayValue,
    ReportResultsOutput,
    ReportRunCreateInput,
    ReportRunItemOutput,
    ReportSummaryOutput,
    RunMetricsOutput,
    ValidityLabel,
)
from app.modules.reporting.strategy_summary import (
    StrategySummaryService,
    normalize_strategy_code,
)

_METRIC_DETAIL_CSV_COLUMNS: tuple[str, ...] = tuple(
    col
    for m in APPENDIX_D_METRICS
    for col in (
        f"{m}_state",
        f"{m}_numerator",
        f"{m}_denominator",
        f"{m}_unit",
        f"{m}_reason",
        f"{m}_evaluator_version",
        f"{m}_formula_version",
        f"{m}_tool_version",
    )
)

RUNS_CSV_HEADERS: tuple[str, ...] = (
    "run_id",
    "project_id",
    "experiment_id",
    "snapshot_id",
    "snapshot_sha256",
    "input_mode",
    "source_id",
    "source_name",
    "source_sha256",
    "target_source_sha256",
    "dataset_id",
    "dataset_name",
    "dataset_sha256",
    "execution_id",
    "evaluation_key",
    "suite_name",
    "function_name",
    "strategy",
    "prompt_origin",
    "prompt_version",
    "prompt_sha256",
    "schema_version",
    "provider",
    "model",
    "temperature",
    "top_p",
    "max_tokens",
    "seed",
    "seed_omission_reason",
    "timeout_seconds",
    "repeat_index",
    "status",
    "generation_latency_ms",
    "duration_ms",
    "total_cases",
    "completed_cases",
    "passed_cases",
    "failed_cases",
    "error_cases",
    "skipped_cases",
    "timeout_cases",
    "oracle_source",
    "oracle_usable",
    "oracle_reason",
    "oracle_is_ground_truth",
    "structural_validity",
    "syntax_validity",
    "pytest_collection",
    "runtime_pass_rate",
    "line_coverage",
    "branch_coverage",
    "mutation_score",
    "assertion_quality",
    "execution_duration",
    "generation_success_rate",
    *_METRIC_DETAIL_CSV_COLUMNS,
    "error_message",
    "created_at",
)

_COMPARISON_METRIC_CSV_COLUMNS: tuple[str, ...] = tuple(
    col
    for m in APPENDIX_D_METRICS
    for col in (
        f"{m}_mean",
        f"{m}_min",
        f"{m}_max",
        f"{m}_pooled",
        f"{m}_pooled_numerator",
        f"{m}_pooled_denominator",
        f"{m}_valid_samples",
        f"{m}_excluded",
        f"{m}_unit",
    )
)

STRATEGY_COMPARISON_CSV_HEADERS: tuple[str, ...] = (
    "project_id",
    "snapshot_id",
    "snapshot_sha256",
    "source_sha256",
    "target_source_sha256",
    "dataset_sha256",
    "function_name",
    "schema_version",
    "strategy",
    "prompt_version",
    "prompt_sha256",
    "provider",
    "model",
    "total_runs",
    "completed_runs",
    "total_cases",
    "completed_cases",
    "passed_cases",
    "pass_rate",
    "avg_structural_validity",
    "avg_syntax_validity",
    "avg_pytest_collection",
    "avg_coverage",
    "avg_branch_coverage",
    "avg_mutation_score",
    "avg_assertion_quality",
    "avg_execution_duration",
    "avg_generation_success_rate",
    *_COMPARISON_METRIC_CSV_COLUMNS,
    "baseline_coverage_delta",
    "baseline_mutation_delta",
    "condition_keys",
    "missing_provenance_fields",
    "comparability_status",
    "comparability_reasons",
)

ACTIVE_RUN_STATUSES: frozenset[str] = frozenset(
    {"QUEUED", "PENDING", "RUNNING", "PAUSED", "CANCELLING"}
)
_ALLOWED_QUALITY_FILTERS: frozenset[str] = frozenset(
    {"ALL", "ONLY_PASSING", "HAS_FAILURES", "HIGH_COVERAGE"}
)
_ALLOWED_SORT_KEYS: frozenset[str] = frozenset(
    {"date", "pass_rate", "coverage", "mutation", "duration", "suite_name"}
)


def _metric_display(state: str, value: float | None, *, digits: int = 2) -> MetricDisplayValue:
    norm = state.strip().upper()
    if norm == "MEASURED" and value is not None:
        return 0.0 if value == 0.0 else round(float(value), digits)
    if norm == "TIMEOUT":
        return "TIMEOUT"
    if norm == "FAILED":
        return "FAILED"
    return "N/A"


def _aggregate_metric(pairs: list[tuple[str, float | None]], *, digits: int = 2) -> MetricDisplayValue:
    """Aggregate metric values while preserving 0.0 and never collapsing FAILED/TIMEOUT-only sets into N/A."""
    measured = [float(val) for st, val in pairs if st.strip().upper() == "MEASURED" and val is not None]
    if measured:
        avg = sum(measured) / len(measured)
        return 0.0 if avg == 0.0 else round(avg, digits)
    non_na_states = {st.strip().upper() for st, _ in pairs if st.strip().upper() != "N/A"}
    if not non_na_states:
        return "N/A"
    if non_na_states == {"TIMEOUT"}:
        return "TIMEOUT"
    if "FAILED" in non_na_states:
        return "FAILED"
    if "TIMEOUT" in non_na_states:
        return "TIMEOUT"
    return "N/A"


def _validity_label(run: UnifiedRunView) -> ValidityLabel:
    """Honest validity badge: never report PASSED solely from GenerationRun.COMPLETED without measured validity."""
    if run.syntax_validity_state == "MEASURED" and run.syntax_validity_value is not None:
        return "PASSED" if run.syntax_validity_value > 0.0 else "FAILED"
    struct_proj = run.metric("structural_validity")
    if struct_proj.state == "MEASURED" and struct_proj.value is not None and struct_proj.value == 0.0:
        return "FAILED"
    if run.syntax_validity_state == "TIMEOUT" or struct_proj.state == "TIMEOUT":
        return "TIMEOUT"
    if run.syntax_validity_state == "FAILED" or struct_proj.state == "FAILED":
        return "FAILED"
    return "N/A"


def _provenance_versions(proj: MetricProjection) -> tuple[str, str, str]:
    prov = proj.provenance if isinstance(proj.provenance, dict) else {}
    ev = prov.get("evaluator_version")
    fv = prov.get("formula_version") or prov.get("formula")
    tv = prov.get("tool_version") or prov.get("tool")
    return (
        str(ev) if ev is not None else "",
        str(fv) if fv is not None else "",
        str(tv) if tv is not None else "",
    )


_logger = logging.getLogger(__name__)
_UNSET = object()


class ReportingService:
    def __init__(
        self,
        db: Session,
        *,
        artifact_dir: str | None = None,
        enqueue_cleanup_fn: Callable[[list[uuid.UUID]], Any] | None | object = _UNSET,
    ) -> None:
        self.db = db
        self.repo = ReportingRepository(db)
        self.projects = ProjectRepository(db)
        self.audit = AuditService(db)
        self.strategy_summary = StrategySummaryService(db)
        self.artifact_dir = (
            artifact_dir if artifact_dir is not None else get_settings().artifact_dir
        )
        self._enqueue_cleanup_fn = enqueue_cleanup_fn

    def _require_project(self, owner_id: uuid.UUID, project_id: uuid.UUID) -> None:
        if self.projects.get(owner_id, project_id) is None:
            raise AppError(ErrorCode.NOT_FOUND, "Project not found")

    def record_run_result(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        payload: ReportRunCreateInput,
    ) -> ReportRunRecord:
        self._require_project(owner_id, project_id)
        now = utcnow()
        record = ReportRunRecord(
            id=payload.id or uuid.uuid4(),
            project_id=project_id,
            snapshot_id=payload.snapshot_id,
            snapshot_sha256=payload.snapshot_sha256,
            source_id=payload.source_id,
            source_name=redact_secrets(payload.source_name) if payload.source_name else None,
            source_sha256=payload.source_sha256,
            dataset_id=payload.dataset_id,
            dataset_name=redact_secrets(payload.dataset_name) if payload.dataset_name else None,
            dataset_sha256=payload.dataset_sha256,
            suite_name=redact_secrets(payload.suite_name),
            function_name=payload.function_name,
            provider=payload.provider.strip().lower(),
            model=payload.model.strip(),
            strategy=normalize_strategy_code(payload.strategy),
            prompt_version=payload.prompt_version,
            prompt_sha256=payload.prompt_sha256,
            repeat_index=payload.repeat_index,
            status=payload.status,
            duration_ms=payload.duration_ms,
            total_cases=payload.total_cases,
            completed_cases=payload.completed_cases,
            passed_cases=payload.passed_cases,
            failed_cases=payload.failed_cases,
            timeout_cases=payload.timeout_cases,
            syntax_validity_state=payload.syntax_validity_state,
            syntax_validity_value=payload.syntax_validity_value,
            line_coverage_state=payload.line_coverage_state,
            line_coverage_value=payload.line_coverage_value,
            mutation_score_state=payload.mutation_score_state,
            mutation_score_value=payload.mutation_score_value,
            assertion_quality_state=payload.assertion_quality_state,
            assertion_quality_value=payload.assertion_quality_value,
            artifact_relpath=payload.artifact_relpath,
            artifact_sha256=payload.artifact_sha256,
            error_message=redact_secrets(payload.error_message) if payload.error_message else None,
            created_at=now,
            updated_at=now,
        )
        self.repo.add_run(record)
        self.db.commit()
        self.db.refresh(record)
        return record

    @staticmethod
    def _to_run_item(
        run: UnifiedRunView,
        *,
        comparability_status: ComparabilityStatus | None = None,
    ) -> ReportRunItemOutput:
        struct_v = _metric_display(*ReportingService._proj_pair(run, "structural_validity"))
        syn = _metric_display(run.syntax_validity_state, run.syntax_validity_value)
        py_coll = _metric_display(*ReportingService._proj_pair(run, "pytest_collection"))
        rt_pass = _metric_display(*ReportingService._proj_pair(run, "runtime_pass_rate"))
        cov = _metric_display(run.line_coverage_state, run.line_coverage_value)
        br_cov = _metric_display(*ReportingService._proj_pair(run, "branch_coverage"))
        mut = _metric_display(run.mutation_score_state, run.mutation_score_value)
        ast_q = _metric_display(run.assertion_quality_state, run.assertion_quality_value)
        exec_dur = _metric_display(*ReportingService._proj_pair(run, "execution_duration"), digits=4)
        gen_succ = _metric_display(*ReportingService._proj_pair(run, "generation_success_rate"))

        return ReportRunItemOutput(
            id=run.id,
            generation_run_id=run.generation_run_id,
            execution_id=run.execution_id,
            evaluation_key=run.evaluation_key,
            target_source_sha256=run.target_source_sha256,
            input_mode=run.input_mode,
            schema_version=run.schema_version,
            prompt_origin=run.prompt_origin,
            generation_latency_ms=run.generation_latency_ms,
            oracle_provenance=(
                dict(run.oracle_provenance) if run.oracle_provenance is not None else None
            ),
            metric_reasons={
                name: redact_secrets(reason)
                for name in APPENDIX_D_METRICS
                if (reason := run.metric(name).reason) is not None
            },
            metric_provenance={
                name: redact_value(provenance)
                for name in APPENDIX_D_METRICS
                if (provenance := run.metric(name).provenance) is not None
            },
            comparability_status=comparability_status,
            project_id=run.project_id,
            snapshot_id=run.snapshot_id,
            snapshot_sha256=run.snapshot_sha256,
            source_id=run.source_id,
            source_name=redact_secrets(run.source_name) if run.source_name else None,
            source_sha256=run.source_sha256,
            dataset_id=run.dataset_id,
            dataset_name=redact_secrets(run.dataset_name) if run.dataset_name else None,
            dataset_sha256=run.dataset_sha256,
            dataset_revision=run.dataset_revision,
            frozen_selected_rows=(
                list(run.frozen_selected_rows) if run.frozen_selected_rows is not None else None
            ),
            frozen_parameters=(
                dict(run.frozen_parameters) if run.frozen_parameters is not None else None
            ),
            condition_key=run.condition_key,
            suite_name=redact_secrets(run.suite_name),
            function_name=run.function_name,
            provider=run.provider,
            model=run.model,
            strategy=normalize_strategy_code(run.strategy),
            prompt_version=run.prompt_version,
            prompt_sha256=run.prompt_sha256,
            repeat_index=run.repeat_index,
            status=run.status,
            duration_ms=run.duration_ms,
            total_cases=run.total_cases,
            completed_cases=run.completed_cases,
            passed_cases=run.passed_cases,
            failed_cases=run.failed_cases,
            timeout_cases=run.timeout_cases,
            error_cases=run.error_cases,
            skipped_cases=run.skipped_cases,
            metrics=RunMetricsOutput(
                coverage=cov,
                line_coverage=cov,
                branch_coverage=br_cov,
                mutation_score=mut,
                assertion_quality=ast_q,
                assertion_score=ast_q,
                syntax_validity=syn,
                structural_validity=struct_v,
                pytest_collection=py_coll,
                runtime_pass_rate=rt_pass,
                execution_duration=exec_dur,
                generation_success_rate=gen_succ,
                validity=_validity_label(run),
            ),
            error_message=redact_secrets(run.error_message) if run.error_message else None,
            created_at=run.created_at,
        )

    @staticmethod
    def _proj_pair(run: UnifiedRunView, metric_name: str) -> tuple[str, float | None]:
        proj = run.metric(metric_name)
        return (proj.state, proj.value)

    @staticmethod
    def _compute_comparability(runs: list[UnifiedRunView]) -> ComparabilityOutput:
        if not runs:
            return ComparabilityOutput(
                status="COMPATIBLE",
                reasons=[],
                checks=ComparabilityChecksOutput(
                    source_consistent=True,
                    dataset_consistent=True,
                    single_model=True,
                    balanced_samples=True,
                    all_completed=True,
                    schema_consistent=True,
                    prompt_version_consistent=True,
                    evaluator_consistent=True,
                ),
                distinct_source_sha256=[],
                distinct_dataset_sha256=[],
                distinct_models=[],
            )

        target_hashes = sorted(
            {
                (r.target_source_sha256 or r.source_sha256 or "<MISSING>")
                for r in runs
            }
        )
        target_keys = {
            (r.target_source_sha256 or r.source_sha256 or "<MISSING>", r.function_name or "")
            for r in runs
        }
        dataset_tokens = sorted(
            {
                f"{r.input_mode or ''}:{r.dataset_sha256 or '<NONE>'}:{sorted(r.frozen_selected_rows) if r.frozen_selected_rows is not None else 'ALL'}"
                for r in runs
            }
        )
        distinct_dataset_hashes = sorted(
            {r.dataset_sha256 for r in runs if r.dataset_sha256}
        )
        models = sorted({f"{r.provider}/{r.model}" for r in runs})

        schema_versions = {r.schema_version for r in runs}
        schema_consistent = not (
            any(sv is not None for sv in schema_versions) and len(schema_versions) > 1
        )

        prompts_by_strat: dict[str, set[tuple[int | None, str | None]]] = defaultdict(set)
        for r in runs:
            if r.prompt_version is not None or r.prompt_sha256 is not None:
                prompts_by_strat[normalize_strategy_code(r.strategy)].add(
                    (r.prompt_version, r.prompt_sha256)
                )
        prompt_version_consistent = all(
            len(versions) <= 1 for versions in prompts_by_strat.values()
        )

        eval_versions: set[str] = set()
        formula_by_metric: dict[str, set[tuple[str, str]]] = defaultdict(set)
        for r in runs:
            for mname, proj in r.metric_projections.items():
                if proj.backed_by_record and isinstance(proj.provenance, dict):
                    ev, fv, tv = _provenance_versions(proj)
                    if ev:
                        eval_versions.add(ev)
                    if fv or tv:
                        formula_by_metric[mname].add((fv, tv))
        evaluator_consistent = len(eval_versions) <= 1 and all(
            len(sigs) <= 1 for sigs in formula_by_metric.values()
        )

        source_consistent = len(target_hashes) <= 1 and len(target_keys) <= 1
        dataset_consistent = len(dataset_tokens) <= 1
        single_model = len(models) <= 1
        all_completed = all(r.status.upper() == "COMPLETED" for r in runs)

        counts_by_strategy: dict[str, int] = {}
        for r in runs:
            key = normalize_strategy_code(r.strategy)
            sample_weight = r.total_cases if (r.total_cases is not None and r.total_cases > 0) else 1
            counts_by_strategy[key] = counts_by_strategy.get(key, 0) + sample_weight
        counts = list(counts_by_strategy.values())
        min_c = min(counts) if counts else 1
        max_c = max(counts) if counts else 1
        balanced_samples = (max_c / min_c) <= 2.5 if min_c > 0 else False

        reasons: list[str] = []
        if not source_consistent:
            reasons.append(
                f"Divergent target (target_source_sha256, function_name) detected ({len(target_keys)} targets)"
            )
        if not dataset_consistent:
            reasons.append(
                f"Divergent dataset selection or dataset_sha256 values detected ({len(dataset_tokens)} conditions)"
            )
        if not schema_consistent:
            reasons.append("Divergent prompt output schema_version values detected across runs")
        if not prompt_version_consistent:
            reasons.append("Mixed prompt_version revisions detected within one or more strategies")
        if not evaluator_consistent:
            reasons.append("Divergent evaluator, tool, or formula versions detected across runs")
        if not single_model:
            reasons.append(f"Multiple LLM models mixed across runs ({', '.join(models)})")
        if not balanced_samples:
            reasons.append("Sample volume imbalance exceeds 2.5x across strategies")
        if not all_completed:
            reasons.append("One or more runs are incomplete, failed, cancelled, or timed out")

        status: ComparabilityStatus
        if (
            not source_consistent
            or not dataset_consistent
            or not schema_consistent
            or not prompt_version_consistent
            or not evaluator_consistent
        ):
            status = "INCOMPARABLE"
        elif not single_model or not balanced_samples or not all_completed:
            status = "CAUTION"
        else:
            status = "COMPATIBLE"

        return ComparabilityOutput(
            status=status,
            reasons=reasons,
            checks=ComparabilityChecksOutput(
                source_consistent=source_consistent,
                dataset_consistent=dataset_consistent,
                single_model=single_model,
                balanced_samples=balanced_samples,
                all_completed=all_completed,
                schema_consistent=schema_consistent,
                prompt_version_consistent=prompt_version_consistent,
                evaluator_consistent=evaluator_consistent,
            ),
            distinct_source_sha256=[h for h in target_hashes if h != "<MISSING>"],
            distinct_dataset_sha256=distinct_dataset_hashes,
            distinct_models=models,
        )

    def _compute_summary_from_runs(
        self, project_id: uuid.UUID, runs: list[UnifiedRunView]
    ) -> ReportSummaryOutput:
        total_runs = len(runs)
        completed_runs = sum(1 for r in runs if r.status.upper() == "COMPLETED")
        failed_runs = sum(1 for r in runs if r.status.upper() == "FAILED")
        timeout_runs = sum(1 for r in runs if r.status.upper() == "TIMEOUT")
        cancelled_runs = sum(1 for r in runs if r.status.upper() == "CANCELLED")
        queued_runs = sum(1 for r in runs if r.status.upper() in {"QUEUED", "PAUSED"})
        running_runs = sum(
            1 for r in runs if r.status.upper() in {"PENDING", "RUNNING", "CANCELLING"}
        )

        terminal_runs = completed_runs + failed_runs + timeout_runs + cancelled_runs
        progress_pct = (
            round((terminal_runs / total_runs) * 100.0, 2) if total_runs > 0 else 0.0
        )
        if progress_pct == 0.0:
            progress_pct = 0.0

        executed_runs = [
            r
            for r in runs
            if r.completed_cases is not None
            and r.completed_cases > 0
            and r.passed_cases is not None
        ]
        pass_rate: MetricDisplayValue
        if executed_runs:
            tot_completed_cases = sum(r.completed_cases for r in executed_runs if r.completed_cases is not None)
            tot_passed_cases = sum(r.passed_cases for r in executed_runs if r.passed_cases is not None)
            raw_pass = round((tot_passed_cases / tot_completed_cases) * 100.0, 2)
            pass_rate = 0.0 if raw_pass == 0.0 else raw_pass
        else:
            recorded_pass_pairs = [
                (r.metric("runtime_pass_rate").state, r.metric("runtime_pass_rate").value)
                for r in runs
                if r.metric("runtime_pass_rate").backed_by_record
            ]
            pass_rate = _aggregate_metric(recorded_pass_pairs) if recorded_pass_pairs else "N/A"

        def agg_for(mname: str) -> MetricDisplayValue:
            return _aggregate_metric([self._proj_pair(r, mname) for r in runs],
                                     digits=4 if mname == "execution_duration" else 2)

        comparability = self._compute_comparability(runs)
        comparison_exports = StrategySummaryService.build_comparison_rows_from_views(runs)
        matrix = [erow.summary_row for erow in comparison_exports]

        return ReportSummaryOutput(
            project_id=project_id,
            total_runs=total_runs,
            completed_runs=completed_runs,
            failed_runs=failed_runs,
            timeout_runs=timeout_runs,
            cancelled_runs=cancelled_runs,
            queued_runs=queued_runs,
            running_runs=running_runs,
            progress_pct=progress_pct,
            pass_rate=pass_rate,
            avg_coverage=agg_for("line_coverage"),
            avg_mutation_score=agg_for("mutation_score"),
            avg_assertion_quality=agg_for("assertion_quality"),
            avg_structural_validity=agg_for("structural_validity"),
            avg_syntax_validity=agg_for("syntax_validity"),
            avg_pytest_collection=agg_for("pytest_collection"),
            avg_branch_coverage=agg_for("branch_coverage"),
            avg_execution_duration=agg_for("execution_duration"),
            avg_generation_success_rate=agg_for("generation_success_rate"),
            comparability=comparability,
            strategy_comparison=matrix,
        )

    def _apply_normalized_filters_and_sort(
        self,
        runs: list[UnifiedRunView],
        *,
        filters: HistoryFilters,
        allow_ui_sentinels: bool = True,
        quality: str | None = None,
        sort_by: str = "date",
        sort_dir: str = "desc",
    ) -> list[UnifiedRunView]:
        run_filter = normalize_run_filters(
            filters, allow_ui_sentinels=allow_ui_sentinels
        )

        norm_quality = quality.strip().upper() if quality and quality.strip() else "ALL"
        if norm_quality not in _ALLOWED_QUALITY_FILTERS:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                f"Unsupported quality filter: {quality!r}",
                {"quality": f"Allowed: {', '.join(sorted(_ALLOWED_QUALITY_FILTERS))}"},
            )

        norm_sort = sort_by.strip().lower() if sort_by else "date"
        if norm_sort not in _ALLOWED_SORT_KEYS:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                f"Unsupported sort_by key: {sort_by!r}",
                {"sort_by": f"Allowed: {', '.join(sorted(_ALLOWED_SORT_KEYS))}"},
            )

        reverse = sort_dir.strip().lower() != "asc"
        filtered: list[UnifiedRunView] = []
        # The same SQL predicate drives history and every projection of a generation run.
        matching = (
            self.repo.matching_generation_ids(runs[0].project_id, run_filter)
            if runs and any(vars(run_filter).values()) else None
        )
        for r in runs:
            if r.generation_run_id is not None:
                if matching is not None and r.id not in matching:
                    continue
            elif not run_filter.matches(replace(r, strategy=normalize_strategy_code(r.strategy))):
                continue

            r_status = r.status.upper()
            if norm_quality != "ALL":
                if norm_quality == "ONLY_PASSING":
                    if (
                        r_status != "COMPLETED"
                        or r.passed_cases is None
                        or r.passed_cases == 0
                        or (r.failed_cases or 0) > 0
                        or (r.error_cases or 0) > 0
                    ):
                        continue
                elif norm_quality == "HAS_FAILURES":
                    if (
                        (r.failed_cases or 0) == 0
                        and (r.error_cases or 0) == 0
                        and r_status not in {"FAILED", "TIMEOUT"}
                    ):
                        continue
                elif norm_quality == "HIGH_COVERAGE":
                    if (
                        r.line_coverage_state != "MEASURED"
                        or (r.line_coverage_value or 0.0) < 80.0
                    ):
                        continue

            filtered.append(r)

        def sort_key(item: UnifiedRunView) -> tuple[float | str, str]:
            if norm_sort == "pass_rate":
                rate = (
                    (item.passed_cases / item.completed_cases) * 100.0
                    if (
                        item.completed_cases is not None
                        and item.completed_cases > 0
                        and item.passed_cases is not None
                    )
                    else -1.0
                )
                return (rate, str(item.id))
            if norm_sort == "coverage":
                cov = (
                    item.line_coverage_value
                    if item.line_coverage_state == "MEASURED"
                    and item.line_coverage_value is not None
                    else -1.0
                )
                return (cov, str(item.id))
            if norm_sort == "mutation":
                mut = (
                    item.mutation_score_value
                    if item.mutation_score_state == "MEASURED"
                    and item.mutation_score_value is not None
                    else -1.0
                )
                return (mut, str(item.id))
            if norm_sort == "duration":
                dur_proj = item.metric("execution_duration")
                dur_val = (
                    dur_proj.value
                    if dur_proj.state == "MEASURED" and dur_proj.value is not None
                    else (
                        float(item.duration_ms) / 1000.0
                        if item.duration_ms is not None
                        else -1.0
                    )
                )
                return (dur_val, str(item.id))
            if norm_sort == "suite_name":
                return (item.suite_name.lower(), str(item.id))
            return (item.created_at.isoformat(), str(item.id))

        return sorted(filtered, key=sort_key, reverse=reverse)

    def get_summary(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        filters: HistoryFilters | None = None,
    ) -> ReportSummaryOutput:
        self._require_project(owner_id, project_id)
        runs = self.repo.list_unified_runs(project_id)
        if filters is not None:
            runs = self._apply_normalized_filters_and_sort(
                runs, filters=filters, allow_ui_sentinels=True
            )
        return self._compute_summary_from_runs(project_id, runs)

    def get_results(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        *,
        filters: HistoryFilters | None = None,
        status: str | None = None,
        strategy: str | None = None,
        model: str | None = None,
        quality: str | None = None,
        search: str | None = None,
        sort_by: str = "date",
        sort_dir: str = "desc",
    ) -> ReportResultsOutput:
        self._require_project(owner_id, project_id)
        base_filters = filters or HistoryFilters()
        merged_filters = HistoryFilters(
            experiment_id=base_filters.experiment_id,
            snapshot_id=base_filters.snapshot_id,
            status=status if status is not None else base_filters.status,
            strategy=strategy if strategy is not None else base_filters.strategy,
            provider=base_filters.provider,
            model=model if model is not None else base_filters.model,
            function_name=base_filters.function_name,
            created_from=base_filters.created_from,
            created_to=base_filters.created_to,
            search=search if search is not None else base_filters.search,
        )
        all_runs = self.repo.list_unified_runs(project_id)
        filtered = self._apply_normalized_filters_and_sort(
            all_runs,
            filters=merged_filters,
            allow_ui_sentinels=True,
            quality=quality,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
        # Filter-scoped KPIs (FR-RPT-001/003, M21): summary reflects the exact filtered run set!
        summary = self._compute_summary_from_runs(project_id, filtered)
        return ReportResultsOutput(
            project_id=project_id,
            total_runs=len(all_runs),
            filtered_runs=len(filtered),
            summary=summary,
            comparability=summary.comparability,
            strategy_comparison=summary.strategy_comparison,
            runs=[
                self._to_run_item(r, comparability_status=summary.comparability.status)
                for r in filtered
            ],
        )

    def export_runs_csv(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        filters: HistoryFilters | None = None,
        *,
        search: str | None = None,
    ) -> str:
        """FR-RPT-005: formula-safe RFC 4180 CSV with all 10 Appendix D metrics, states, reasons, and provenance."""
        self._require_project(owner_id, project_id)
        base = filters or HistoryFilters()
        effective_filters = (
            replace(base, search=search)
            if search is not None and base.search is None
            else base
        )
        filtered = self._apply_normalized_filters_and_sort(
            self.repo.list_unified_runs(project_id),
            filters=effective_filters,
            allow_ui_sentinels=False,
        )

        rows: list[list[Any]] = []
        for r in filtered:
            params = r.frozen_parameters if isinstance(r.frozen_parameters, dict) else {}
            oracle = r.oracle_provenance if isinstance(r.oracle_provenance, dict) else {}

            metric_cells = [
                format_metric_csv_cell(r.metric(m).state, r.metric(m).value)
                for m in APPENDIX_D_METRICS
            ]
            detail_cells: list[Any] = []
            for m in APPENDIX_D_METRICS:
                proj = r.metric(m)
                ev, fv, tv = _provenance_versions(proj)
                detail_cells.extend(
                    [
                        proj.state,
                        proj.numerator,
                        proj.denominator,
                        proj.unit,
                        proj.reason or "",
                        ev,
                        fv,
                        tv,
                    ]
                )

            rows.append(
                [
                    str(r.id),
                    str(r.project_id),
                    str(r.experiment_id) if r.experiment_id else "",
                    str(r.snapshot_id) if r.snapshot_id else "",
                    r.snapshot_sha256 or "",
                    r.input_mode or "",
                    str(r.source_id) if r.source_id else "",
                    r.source_name or "",
                    r.source_sha256 or "",
                    r.target_source_sha256 or "",
                    str(r.dataset_id) if r.dataset_id else "",
                    r.dataset_name or "",
                    r.dataset_sha256 or "",
                    str(r.execution_id) if r.execution_id else "",
                    r.evaluation_key or "",
                    r.suite_name,
                    r.function_name or "",
                    normalize_strategy_code(r.strategy),
                    r.prompt_origin or "",
                    r.prompt_version,
                    r.prompt_sha256 or "",
                    r.schema_version or "",
                    r.provider,
                    r.model,
                    params.get("temperature"),
                    params.get("top_p"),
                    params.get("max_tokens"),
                    params.get("seed"),
                    "" if params.get("seed") is not None else (
                        params.get("seed_omission_reason") or "not_supported_or_not_configured"
                    ),
                    r.timeout_seconds or params.get("timeout_seconds") or SandboxPolicy().timeout_seconds,
                    r.repeat_index,
                    r.status,
                    r.generation_latency_ms,
                    r.duration_ms,
                    r.total_cases,
                    r.completed_cases,
                    r.passed_cases,
                    r.failed_cases,
                    r.error_cases,
                    r.skipped_cases,
                    r.timeout_cases,
                    oracle.get("source") or "",
                    oracle.get("usable"),
                    oracle.get("reason") or "",
                    oracle.get("is_ground_truth"),
                    *metric_cells,
                    *detail_cells,
                    r.error_message or "",
                    r.created_at.isoformat() + "Z",
                ]
            )
        if not rows:
            raise AppError(ErrorCode.INPUT_INVALID, "No matching report rows available to export",
                           {"export": "No matching rows"})
        return serialize_csv_rows(RUNS_CSV_HEADERS, rows)

    def export_strategy_comparison_csv(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        *,
        snapshot_id: uuid.UUID | None = None,
        experiment_id: uuid.UUID | None = None,
        snapshot_ids: list[uuid.UUID] | None = None,
        model: str | None = None,
        baseline_strategy: str | None = None,
        strategies: list[str] | None = None,
    ) -> str:
        """FR-RPT-004/005: export L1-L5 comparison CSV from the single authoritative `StrategySummaryService`."""
        valid_strategies = {"L1", "L2", "L3", "L4", "L5"}
        norm_baseline = (
            normalize_strategy_code(baseline_strategy)
            if baseline_strategy and baseline_strategy.strip()
            else "L1"
        )
        if norm_baseline not in valid_strategies:
            raise AppError(
                ErrorCode.INPUT_INVALID,
                f"Unsupported baseline_strategy: {baseline_strategy!r}",
                {"baseline_strategy": "Must be one of L1, L2, L3, L4, L5"},
            )

        allowed_strategies: set[str] | None = None
        if strategies is not None:
            tokens = [
                normalize_strategy_code(part)
                for raw in strategies
                for part in raw.split(",")
                if part.strip()
            ]
            if not tokens and len(strategies) == 0:
                allowed_strategies = set()
            elif tokens and "ALL" not in tokens:
                invalid = [t for t in tokens if t not in valid_strategies]
                if invalid:
                    raise AppError(
                        ErrorCode.INPUT_INVALID,
                        f"Unsupported strategies filter: {invalid[0]!r}",
                        {"strategies": "Must contain only L1, L2, L3, L4, L5"},
                    )
                allowed_strategies = set(tokens)

        export_items = self.strategy_summary.export_rows(
            owner_id,
            project_id,
            snapshot_id=snapshot_id,
            experiment_id=experiment_id,
            snapshot_ids=snapshot_ids,
            model=model,
            baseline_strategy=norm_baseline,
        )
        if allowed_strategies is not None:
            export_items = [
                item for item in export_items if item.summary_row.strategy in allowed_strategies
            ]

        def csv_display(val: MetricDisplayValue, *, pool_allowed: bool) -> float | str:
            if not pool_allowed:
                return ""
            return val

        rows: list[list[Any]] = []
        for erow in export_items:
            item = erow.summary_row
            pool_ok = erow.pool_allowed
            per_metric_cells: list[Any] = []
            for m in APPENDIX_D_METRICS:
                cell = erow.cells_by_metric[m]
                per_metric_cells.extend(
                    [
                        cell.mean if pool_ok else None,
                        cell.min if pool_ok else None,
                        cell.max if pool_ok else None,
                        cell.pooled_value if pool_ok else None,
                        cell.pooled_numerator if pool_ok else None,
                        cell.pooled_denominator if pool_ok else None,
                        cell.valid_samples,
                        json.dumps(cell.excluded, sort_keys=True) if cell.excluded else "",
                        cell.unit,
                    ]
                )

            rows.append(
                [
                    str(project_id),
                    item.snapshot_id or "",
                    item.snapshot_sha256 or "",
                    item.source_sha256 or "",
                    item.target_source_sha256 or "",
                    item.dataset_sha256 or "",
                    item.function_name or "",
                    item.schema_version or "",
                    item.strategy,
                    item.prompt_version,
                    item.prompt_sha256 or "",
                    item.provider,
                    item.model,
                    item.total_runs,
                    item.completed_runs,
                    item.total_cases,
                    item.completed_cases,
                    item.passed_cases,
                    csv_display(item.pass_rate, pool_allowed=pool_ok),
                    csv_display(item.avg_structural_validity, pool_allowed=pool_ok),
                    csv_display(item.avg_syntax_validity, pool_allowed=pool_ok),
                    csv_display(item.avg_pytest_collection, pool_allowed=pool_ok),
                    csv_display(item.avg_coverage, pool_allowed=pool_ok),
                    csv_display(item.avg_branch_coverage, pool_allowed=pool_ok),
                    csv_display(item.avg_mutation_score, pool_allowed=pool_ok),
                    csv_display(item.avg_assertion_quality, pool_allowed=pool_ok),
                    csv_display(item.avg_execution_duration, pool_allowed=pool_ok),
                    csv_display(item.avg_generation_success_rate, pool_allowed=pool_ok),
                    *per_metric_cells,
                    item.baseline_coverage_delta if pool_ok else "N/A",
                    item.baseline_mutation_delta if pool_ok else "N/A",
                    ";".join(erow.condition_keys),
                    ";".join(erow.missing_provenance_fields),
                    item.comparability_status,
                    "; ".join(item.comparability_reasons),
                ]
            )
        if not rows:
            raise AppError(ErrorCode.INPUT_INVALID, "No matching report rows available to export",
                           {"export": "No matching rows"})
        return serialize_csv_rows(STRATEGY_COMPARISON_CSV_HEADERS, rows)

    def delete_run_result(
        self, owner_id: uuid.UUID, project_id: uuid.UUID, run_id: uuid.UUID
    ) -> ReportSummaryOutput:
        """UC-13 (FR-RPT-006): atomic row-locked cascade deletion with outbox enqueue and audit event."""
        self._require_project(owner_id, project_id)
        target = self.repo.lock_run_for_deletion(project_id, run_id)
        if not target.found:
            self.db.rollback()
            raise AppError(ErrorCode.NOT_FOUND, "Run result not found")

        active = sorted(ACTIVE_RUN_STATUSES.intersection(target.statuses))
        if active:
            self.db.rollback()
            raise AppError(
                ErrorCode.RUN_INVALID_STATE,
                f"Run or linked execution is still {active[0]}; cancel it or wait until it ends before deleting",
                {"status": active[0]},
            )

        effective_dir = Path(str(self.artifact_dir))
        if effective_dir.is_symlink():
            self.db.rollback()
            raise AppError(ErrorCode.ACCESS_DENIED, "Symlinked artifact_dir root is forbidden")
        artifact_root = effective_dir.resolve()
        project_prefix = f"{project_id}/"
        for rel in target.artifact_relpaths:
            try:
                resolved = resolve_safe_artifact_path(artifact_root, rel)
            except Exception:
                self.db.rollback()
                raise
            raw_parts = Path(rel).parts
            if (
                not rel.startswith(project_prefix)
                or not raw_parts
                or raw_parts[0] != str(project_id)
                or not resolved.is_relative_to(artifact_root / str(project_id))
            ):
                self.db.rollback()
                raise AppError(ErrorCode.ACCESS_DENIED, "Artifact path escapes project root")

        try:
            enqueue_result = ArtifactCleanupRepository(self.db).enqueue_paths(
                project_id,
                target.artifact_relpaths,
                reason="run_deleted",
                run_id=run_id,
            )
            self.repo.delete_run_cascade(project_id, target)
            self.audit.record(AuditAction.REPORT_RESULT_DELETED, owner_id, resource_id=run_id)
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

        if enqueue_result.dispatch_ids and self._enqueue_cleanup_fn is not None:
            dispatch_fn = (
                artifact_cleanup_queue.enqueue_artifact_cleanup
                if self._enqueue_cleanup_fn is _UNSET
                else self._enqueue_cleanup_fn
            )
            try:
                dispatch_fn(enqueue_result.dispatch_ids)  # type: ignore[operator]
            except Exception as exc:  # noqa: BLE001 — durable outbox already committed; Beat sweep recovers
                _logger.warning(
                    "Post-commit artifact cleanup dispatch failed for project %s: %s",
                    project_id,
                    redact_secrets(f"{type(exc).__name__}: {exc}"),
                )

        remaining = self.repo.list_unified_runs(project_id)
        return self._compute_summary_from_runs(project_id, remaining)
