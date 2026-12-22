"""Typed ORM reporting repository for authoritative run projections, history, comparison, and UC-13 deletion."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

import sqlalchemy as sa
from sqlalchemy import delete, func, or_, select
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.modules.evaluation.models import AssertionReview, MetricName, MetricRecord
from app.modules.execution.models import Execution
from app.modules.experiments.frozen import derive_experiment_input_mode, target_key_from_row
from app.modules.experiments.models import Experiment, ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.generation.models import GenerationAttempt, GenerationJob, GenerationRun
from app.modules.prompts.models import PromptTemplate, PromptVersion
from app.modules.reporting.models import ReportRunRecord
from app.modules.reporting.schemas import APPENDIX_D_METRICS, METRIC_UNITS, build_condition_key

if TYPE_CHECKING:
    from app.modules.reporting.history import RunFilter

ACTIVE_FILTER_STATUSES = frozenset({"QUEUED", "PENDING", "RUNNING", "PAUSED", "CANCELLING"})

RUNTIME_SCOPED_METRICS: frozenset[str] = frozenset(
    {
        MetricName.PYTEST_COLLECTION.value,
        MetricName.RUNTIME_PASS_RATE.value,
        MetricName.LINE_COVERAGE.value,
        MetricName.BRANCH_COVERAGE.value,
        MetricName.MUTATION_SCORE.value,
        MetricName.EXECUTION_DURATION.value,
    }
)
STATIC_OR_REVIEW_METRICS: frozenset[str] = frozenset(
    {
        MetricName.STRUCTURAL_VALIDITY.value,
        MetricName.SYNTAX_VALIDITY.value,
        MetricName.ASSERTION_QUALITY.value,
    }
)
EXECUTED_TERMINAL_STATUSES: frozenset[str] = frozenset({"COMPLETED", "FAILED", "TIMEOUT"})


def load_optional_table(db: Session, table_name: str) -> sa.Table | None:
    """Backward-compatible reflection helper still used by audit integrity checks."""
    inspector = sa_inspect(db.connection())
    if not inspector.has_table(table_name):
        return None
    return sa.Table(table_name, sa.MetaData(), autoload_with=db.connection())


def _canonical_metric_name(raw_name: str) -> str:
    if raw_name == MetricName.GENERATION_SUCCESS.value:
        return MetricName.GENERATION_SUCCESS_RATE.value
    return raw_name


def _clean_hash(raw: str | None) -> str | None:
    if raw is None:
        return None
    stripped = raw.strip()
    return stripped if stripped else None


@dataclass(frozen=True)
class MetricProjection:
    state: str = "N/A"
    value: float | None = None
    numerator: int | None = None
    denominator: int | None = None
    unit: str = "percent"
    reason: str | None = None
    provenance: dict[str, Any] | None = None
    evaluation_key: str | None = None
    execution_id: uuid.UUID | None = None
    evaluated_at: datetime | None = None
    backed_by_record: bool = False


def _default_metric_projections() -> dict[str, MetricProjection]:
    return {
        name: MetricProjection(state="N/A", value=None, unit=METRIC_UNITS[name])
        for name in APPENDIX_D_METRICS
    }


@dataclass
class UnifiedRunView:
    id: uuid.UUID
    project_id: uuid.UUID
    snapshot_id: uuid.UUID | None
    snapshot_sha256: str | None
    source_id: uuid.UUID | None
    source_name: str | None
    source_sha256: str | None
    dataset_id: uuid.UUID | None
    dataset_name: str | None
    dataset_sha256: str | None
    suite_name: str
    function_name: str | None
    provider: str
    model: str
    strategy: str
    prompt_version: int | None
    prompt_sha256: str | None
    repeat_index: int
    status: str
    duration_ms: int | None
    total_cases: int | None
    completed_cases: int | None
    passed_cases: int | None
    failed_cases: int | None
    timeout_cases: int | None
    syntax_validity_state: str
    syntax_validity_value: float | None
    line_coverage_state: str
    line_coverage_value: float | None
    mutation_score_state: str
    mutation_score_value: float | None
    assertion_quality_state: str
    assertion_quality_value: float | None
    artifact_relpath: str | None
    artifact_sha256: str | None
    error_message: str | None
    created_at: datetime
    generation_run_id: uuid.UUID | None = None
    execution_id: uuid.UUID | None = None
    evaluation_key: str | None = None
    target_source_sha256: str | None = None
    input_mode: str | None = None
    schema_version: str | None = None
    prompt_origin: str | None = None
    generation_latency_ms: int | None = None
    error_cases: int | None = None
    skipped_cases: int | None = None
    oracle_provenance: dict[str, Any] | None = None
    timeout_seconds: int | None = None
    dataset_revision: int | None = None
    frozen_selected_rows: list[int] | None = None
    frozen_parameters: dict[str, Any] | None = None
    condition_key: str | None = None
    experiment_id: uuid.UUID | None = None
    experiment_name: str | None = None
    metric_projections: dict[str, MetricProjection] = field(
        default_factory=_default_metric_projections
    )
    has_missing_metric_provenance: bool = False

    def metric(self, name: str) -> MetricProjection:
        canonical = _canonical_metric_name(name)
        return self.metric_projections.get(
            canonical,
            MetricProjection(
                state="N/A",
                value=None,
                unit=METRIC_UNITS.get(canonical, "percent"),
            ),
        )


@dataclass(frozen=True)
class LockedRunDeletionTarget:
    found: bool
    run_id: uuid.UUID
    snapshot_id: uuid.UUID | None
    execution_ids: list[uuid.UUID]
    statuses: list[str]
    artifact_relpaths: list[str]
    has_generation_run: bool
    has_report_run: bool


@dataclass(frozen=True)
class StrategySummaryQueryResult:
    runs: list[tuple[GenerationRun, ExperimentSnapshot]]
    standalone_report_runs: list[tuple[ReportRunRecord, ExperimentSnapshot | None]]
    snapshot_runs_by_id: dict[uuid.UUID, ExperimentSnapshotRun]
    executions_by_run: dict[uuid.UUID, list[Execution]]
    metrics_for_project: list[MetricRecord]
    prompt_meta: dict[tuple[str, int], tuple[str | None, str | None]]


def _oracle_metadata(oracle: Any) -> dict[str, Any] | None:
    if not isinstance(oracle, dict):
        return None
    rows = [r for r in oracle.get("rows") or [] if isinstance(r, dict)]
    summary = oracle.get("summary")
    result = {k: oracle[k] for k in (
        "source", "usable", "verified", "reason", "dataset_sha256", "is_ground_truth"
    ) if k in oracle}
    for key in ("source", "reason"):
        values = list(dict.fromkeys(str(r[key]) for r in rows if r.get(key)))
        if values:
            result[key] = " | ".join(values)
    if rows:
        for key in ("usable", "verified", "is_ground_truth"):
            result[key] = all(r.get(key) is True for r in rows)
    elif isinstance(summary, dict) and not result.get("source"):
        sources = [k for k, v in summary.items() if isinstance(v, int) and v > 0]
        if sources:
            result["source"] = " | ".join(sources)
    if result:
        result["is_ground_truth"] = (
            result.get("is_ground_truth") is True
            and "REFERENCE_OBSERVED" not in str(result.get("source")).upper().replace("-", "_")
        )
    return result or None


def select_authoritative_execution(executions: list[Execution]) -> Execution | None:
    """Choose the latest measured/terminal execution, or latest execution overall if none finished."""
    if not executions:
        return None
    executed = [e for e in executions if e.status.upper() in EXECUTED_TERMINAL_STATUSES]
    pool = executed if executed else executions
    return max(
        pool,
        key=lambda e: (
            e.completed_at or e.updated_at or e.created_at,
            e.created_at,
            str(e.id),
        ),
    )


def select_authoritative_metrics_for_run(
    *,
    run_id: uuid.UUID,
    snapshot_id: uuid.UUID | None,
    selected_exec: Execution | None,
    run_records: list[MetricRecord],
    snapshot_records: list[MetricRecord],
) -> tuple[dict[str, MetricRecord], str | None, bool]:
    """Select the single authoritative MetricRecord per Appendix D metric without cross-batch mixing."""
    chosen: dict[str, MetricRecord] = {}
    has_missing_prov = False

    exec_batches: dict[str, list[MetricRecord]] = defaultdict(list)
    run_only_batches: dict[str, list[MetricRecord]] = defaultdict(list)

    for rec in run_records:
        if rec.execution_id is not None:
            if selected_exec is not None and rec.execution_id == selected_exec.id:
                exec_batches[rec.evaluation_key or ""].append(rec)
        else:
            run_only_batches[rec.evaluation_key or ""].append(rec)

    winning_exec_records: dict[str, MetricRecord] = {}
    winning_exec_key: str | None = None
    if exec_batches:
        best_exec_key, best_exec_list = max(
            exec_batches.items(),
            key=lambda kv: (
                max(r.evaluated_at for r in kv[1]),
                kv[0],
            ),
        )
        winning_exec_key = best_exec_key or None
        for rec in sorted(best_exec_list, key=lambda r: (r.evaluated_at, str(r.id))):
            cname = _canonical_metric_name(rec.metric_name)
            if (
                cname in winning_exec_records
                and rec.metric_name == MetricName.GENERATION_SUCCESS.value
                and winning_exec_records[cname].metric_name
                == MetricName.GENERATION_SUCCESS_RATE.value
            ):
                continue
            winning_exec_records[cname] = rec

    winning_run_records: dict[str, MetricRecord] = {}
    winning_run_key: str | None = None
    if run_only_batches:
        ordered_run_batches = sorted(
            run_only_batches.items(),
            key=lambda kv: (
                max(r.evaluated_at for r in kv[1]),
                kv[0],
            ),
        )
        winning_run_key = ordered_run_batches[-1][0] or None
        # Latest full batch wins; if a newer run-scoped batch updated only assertion_quality or static validity,
        # overlaying chronologically within (run_id, execution_id=None) preserves static metrics while applying the review.
        for _bkey, blist in ordered_run_batches:
            for rec in sorted(blist, key=lambda r: (r.evaluated_at, str(r.id))):
                cname = _canonical_metric_name(rec.metric_name)
                winning_run_records[cname] = rec

    for mname in STATIC_OR_REVIEW_METRICS:
        r_rec = winning_run_records.get(mname)
        e_rec = winning_exec_records.get(mname)
        if r_rec is not None and e_rec is not None:
            chosen[mname] = (
                e_rec
                if (e_rec.evaluated_at, e_rec.evaluation_key or "")
                >= (r_rec.evaluated_at, r_rec.evaluation_key or "")
                else r_rec
            )
        elif e_rec is not None:
            chosen[mname] = e_rec
        elif r_rec is not None:
            chosen[mname] = r_rec

    for mname in RUNTIME_SCOPED_METRICS:
        if winning_exec_records:
            if mname in winning_exec_records:
                chosen[mname] = winning_exec_records[mname]
        elif selected_exec is None or selected_exec.status.upper() not in EXECUTED_TERMINAL_STATUSES:
            if mname in winning_run_records:
                chosen[mname] = winning_run_records[mname]

    # Run-level or snapshot-level generation_success_rate
    gen_candidates: list[MetricRecord] = []
    if MetricName.GENERATION_SUCCESS_RATE.value in winning_exec_records:
        gen_candidates.append(winning_exec_records[MetricName.GENERATION_SUCCESS_RATE.value])
    if MetricName.GENERATION_SUCCESS_RATE.value in winning_run_records:
        gen_candidates.append(winning_run_records[MetricName.GENERATION_SUCCESS_RATE.value])
    if not gen_candidates and snapshot_id is not None and snapshot_records:
        gen_candidates.extend(snapshot_records)
    if gen_candidates:
        chosen[MetricName.GENERATION_SUCCESS_RATE.value] = max(
            gen_candidates,
            key=lambda r: (
                r.evaluated_at,
                1 if r.metric_name == MetricName.GENERATION_SUCCESS_RATE.value else 0,
                r.evaluation_key or "",
                str(r.id),
            ),
        )

    for rec in chosen.values():
        if rec.provenance is None:
            has_missing_prov = True

    effective_eval_key = winning_exec_key if winning_exec_key is not None else winning_run_key
    return chosen, effective_eval_key, has_missing_prov


def resolve_snapshot_input_mode(snap: ExperimentSnapshot | None) -> str | None:
    if snap is None:
        return None
    try:
        return derive_experiment_input_mode(snap.source_id, snap.dataset_id).value
    except ValueError:
        return None


def resolve_target_source_sha256(
    *,
    snap: ExperimentSnapshot | None,
    snap_run: ExperimentSnapshotRun | None,
    function_name: str | None,
) -> str | None:
    if snap_run is not None and _clean_hash(snap_run.target_source_sha256):
        return _clean_hash(snap_run.target_source_sha256)
    if snap is None:
        return None
    if _clean_hash(snap.source_sha256):
        return _clean_hash(snap.source_sha256)
    if snap.frozen_rows and function_name:
        matching_digests: list[str] = []
        for row in snap.frozen_rows:
            if not isinstance(row, dict):
                continue
            if row.get("function_name") and row.get("function_name") != function_name:
                continue
            try:
                tkey = target_key_from_row(row)
                matching_digests.append(tkey.target_source_sha256)
            except ValueError:
                raw_digest = _clean_hash(
                    row.get("target_source_sha256") or row.get("source_sha256")
                )
                if raw_digest:
                    matching_digests.append(raw_digest)
        distinct = sorted(set(matching_digests))
        if len(distinct) == 1:
            return distinct[0]
    return None


def resolve_prompt_protocol_meta(
    *,
    strategy: str,
    prompt_version: int | None,
    snap: ExperimentSnapshot | None,
    prompt_meta: dict[tuple[str, int], tuple[str | None, str | None]],
) -> tuple[str | None, str | None]:
    schema_ver: str | None = None
    origin: str | None = None
    norm_strat = strategy.strip().upper()
    if snap is not None and isinstance(snap.frozen_prompts, dict):
        entry = snap.frozen_prompts.get(norm_strat) or snap.frozen_prompts.get(strategy)
        if isinstance(entry, dict):
            raw_sv = entry.get("schema_version")
            if isinstance(raw_sv, str) and raw_sv.strip():
                schema_ver = raw_sv.strip()
            raw_or = entry.get("origin")
            if isinstance(raw_or, str) and raw_or.strip():
                origin = raw_or.strip()
    if prompt_version is not None and (schema_ver is None or origin is None):
        db_sv, db_or = prompt_meta.get((norm_strat, prompt_version), (None, None))
        if schema_ver is None:
            schema_ver = db_sv
        if origin is None:
            origin = db_or
    return schema_ver, origin


class ReportingRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add_run(self, record: ReportRunRecord) -> None:
        self.db.add(record)

    def experiment_exists(self, project_id: uuid.UUID, experiment_id: uuid.UUID) -> bool:
        return (
            self.db.scalar(
                select(Experiment.id).where(
                    Experiment.project_id == project_id,
                    Experiment.id == experiment_id,
                )
            )
            is not None
        )

    def get_snapshot(self, project_id: uuid.UUID, snapshot_id: uuid.UUID) -> ExperimentSnapshot | None:
        return self.db.scalar(
            select(ExperimentSnapshot).where(
                ExperimentSnapshot.project_id == project_id,
                ExperimentSnapshot.id == snapshot_id,
            )
        )

    def snapshots_exist(self, project_id: uuid.UUID, snapshot_ids: list[uuid.UUID]) -> bool:
        if not snapshot_ids:
            return True
        unique_ids = list(dict.fromkeys(snapshot_ids))
        found_ids = set(
            self.db.scalars(
                select(ExperimentSnapshot.id).where(
                    ExperimentSnapshot.project_id == project_id,
                    ExperimentSnapshot.id.in_(unique_ids),
                )
            )
        )
        return len(found_ids) == len(unique_ids)

    def get_report_run(self, project_id: uuid.UUID, run_id: uuid.UUID) -> ReportRunRecord | None:
        return self.db.scalar(
            select(ReportRunRecord).where(
                ReportRunRecord.project_id == project_id,
                ReportRunRecord.id == run_id,
            )
        )

    def list_report_runs(self, project_id: uuid.UUID) -> list[ReportRunRecord]:
        stmt = (
            select(ReportRunRecord)
            .where(ReportRunRecord.project_id == project_id)
            .order_by(ReportRunRecord.created_at.desc(), ReportRunRecord.id.desc())
        )
        return list(self.db.scalars(stmt))

    def _load_prompt_meta(
        self, project_id: uuid.UUID
    ) -> dict[tuple[str, int], tuple[str | None, str | None]]:
        rows = self.db.execute(
            select(
                PromptVersion.strategy,
                PromptVersion.version,
                PromptVersion.schema_version,
                PromptVersion.origin,
            )
            .join(PromptTemplate, PromptTemplate.id == PromptVersion.template_id)
            .where(PromptTemplate.project_id == project_id)
        ).all()
        return {
            (str(strat).strip().upper(), int(ver)): (
                str(sver).strip() if isinstance(sver, str) and sver.strip() else None,
                str(orig).strip() if isinstance(orig, str) and orig.strip() else None,
            )
            for strat, ver, sver, orig in rows
        }

    @staticmethod
    def _from_report_record(
        row: ReportRunRecord,
        *,
        snap: ExperimentSnapshot | None = None,
        exp: Experiment | None = None,
    ) -> UnifiedRunView:
        projections = _default_metric_projections()
        projections["syntax_validity"] = MetricProjection(
            state=row.syntax_validity_state,
            value=row.syntax_validity_value,
            unit="percent",
            backed_by_record=row.syntax_validity_state != "N/A" or row.syntax_validity_value is not None,
        )
        projections["line_coverage"] = MetricProjection(
            state=row.line_coverage_state,
            value=row.line_coverage_value,
            unit="percent",
            backed_by_record=row.line_coverage_state != "N/A" or row.line_coverage_value is not None,
        )
        projections["mutation_score"] = MetricProjection(
            state=row.mutation_score_state,
            value=row.mutation_score_value,
            unit="percent",
            backed_by_record=row.mutation_score_state != "N/A" or row.mutation_score_value is not None,
        )
        projections["assertion_quality"] = MetricProjection(
            state=row.assertion_quality_state,
            value=row.assertion_quality_value,
            unit="percent",
            backed_by_record=row.assertion_quality_state != "N/A" or row.assertion_quality_value is not None,
        )

        has_executed_cases = row.total_cases > 0 or row.completed_cases > 0
        if row.completed_cases > 0:
            raw_rate = round((row.passed_cases / row.completed_cases) * 100.0, 2)
            pass_val = 0.0 if raw_rate == 0.0 else raw_rate
            projections["runtime_pass_rate"] = MetricProjection(
                state="MEASURED",
                value=pass_val,
                numerator=row.passed_cases,
                denominator=row.completed_cases,
                unit="percent",
                backed_by_record=True,
            )
        if row.status.upper() in {"FAILED", "TIMEOUT", "BLOCKED"}:
            projections["execution_duration"] = MetricProjection(
                state="N/A" if row.status.upper() == "BLOCKED" else row.status.upper(),
                unit="seconds", reason="Execution did not complete",
            )
        elif row.duration_ms is not None and has_executed_cases:
            dur_sec = 0.0 if row.duration_ms == 0 else round(row.duration_ms / 1000.0, 4)
            projections["execution_duration"] = MetricProjection(
                state="MEASURED",
                value=dur_sec,
                unit="seconds",
                backed_by_record=True,
            )

        input_mode = resolve_snapshot_input_mode(snap)
        cond_key = (
            build_condition_key(
                source_sha256=snap.source_sha256,
                dataset_sha256=snap.dataset_sha256,
                selected_rows=snap.frozen_selected_rows,
                parameters=snap.frozen_parameters,
            )
            if (
                snap is not None
                and snap.source_sha256 == row.source_sha256
                and snap.dataset_sha256 == row.dataset_sha256
            )
            else None
        )
        return UnifiedRunView(
            id=row.id,
            project_id=row.project_id,
            snapshot_id=row.snapshot_id,
            snapshot_sha256=row.snapshot_sha256,
            source_id=row.source_id,
            source_name=row.source_name,
            source_sha256=row.source_sha256,
            dataset_id=row.dataset_id,
            dataset_name=row.dataset_name,
            dataset_sha256=row.dataset_sha256,
            suite_name=row.suite_name,
            function_name=row.function_name,
            provider=row.provider,
            model=row.model,
            strategy=row.strategy,
            prompt_version=row.prompt_version,
            prompt_sha256=row.prompt_sha256,
            repeat_index=row.repeat_index,
            status=row.status,
            duration_ms=row.duration_ms if has_executed_cases else None,
            total_cases=row.total_cases if has_executed_cases else None,
            completed_cases=row.completed_cases if has_executed_cases else None,
            passed_cases=row.passed_cases if has_executed_cases else None,
            failed_cases=row.failed_cases if has_executed_cases else None,
            timeout_cases=row.timeout_cases if has_executed_cases else None,
            syntax_validity_state=row.syntax_validity_state,
            syntax_validity_value=row.syntax_validity_value,
            line_coverage_state=row.line_coverage_state,
            line_coverage_value=row.line_coverage_value,
            mutation_score_state=row.mutation_score_state,
            mutation_score_value=row.mutation_score_value,
            assertion_quality_state=row.assertion_quality_state,
            assertion_quality_value=row.assertion_quality_value,
            artifact_relpath=row.artifact_relpath,
            artifact_sha256=row.artifact_sha256,
            error_message=row.error_message,
            created_at=row.created_at,
            generation_run_id=None,
            execution_id=None,
            evaluation_key=None,
            target_source_sha256=_clean_hash(row.source_sha256),
            input_mode=input_mode,
            dataset_revision=(
                snap.dataset_revision
                if snap is not None and snap.dataset_sha256 == row.dataset_sha256
                else None
            ),
            frozen_selected_rows=(
                list(snap.frozen_selected_rows)
                if snap is not None
                and snap.frozen_selected_rows is not None
                and snap.dataset_sha256 == row.dataset_sha256
                else None
            ),
            frozen_parameters=(
                dict(snap.frozen_parameters)
                if snap is not None and snap.frozen_parameters is not None
                else None
            ),
            condition_key=cond_key,
            experiment_id=snap.experiment_id if snap is not None else None,
            experiment_name=exp.name if exp is not None else None,
            metric_projections=projections,
        )

    def _load_generation_views(self, project_id: uuid.UUID) -> list[UnifiedRunView]:
        gen_rows = list(
            self.db.scalars(
                select(GenerationRun).where(GenerationRun.project_id == project_id)
            )
        )
        if not gen_rows:
            return []

        run_ids = [r.id for r in gen_rows]
        snap_ids = {r.snapshot_id for r in gen_rows if r.snapshot_id is not None}

        snapshots: dict[uuid.UUID, ExperimentSnapshot] = {}
        experiments: dict[uuid.UUID, Experiment] = {}
        snap_runs: dict[uuid.UUID, ExperimentSnapshotRun] = {}

        if snap_ids:
            for snap in self.db.scalars(
                select(ExperimentSnapshot).where(ExperimentSnapshot.id.in_(snap_ids))
            ):
                snapshots[snap.id] = snap
            exp_ids = {s.experiment_id for s in snapshots.values()}
            if exp_ids:
                for exp in self.db.scalars(select(Experiment).where(Experiment.id.in_(exp_ids))):
                    experiments[exp.id] = exp
            for sr in self.db.scalars(
                select(ExperimentSnapshotRun).where(
                    ExperimentSnapshotRun.snapshot_id.in_(snap_ids)
                )
            ):
                snap_runs[sr.id] = sr

        executions_by_run: dict[uuid.UUID, list[Execution]] = defaultdict(list)
        for exe in self.db.scalars(
            select(Execution).where(
                Execution.project_id == project_id,
                Execution.generation_run_id.in_(run_ids),
            )
        ):
            if exe.generation_run_id is not None:
                executions_by_run[exe.generation_run_id].append(exe)

        run_metrics_map: dict[uuid.UUID, list[MetricRecord]] = defaultdict(list)
        snapshot_gen_metrics_map: dict[uuid.UUID, list[MetricRecord]] = defaultdict(list)
        for mrec in self.db.scalars(
            select(MetricRecord).where(MetricRecord.project_id == project_id)
        ):
            cname = _canonical_metric_name(mrec.metric_name)
            is_snap_agg = cname == MetricName.GENERATION_SUCCESS_RATE.value and (
                (mrec.snapshot_id is not None and mrec.run_id is None)
                or (mrec.legacy_run_id is not None and mrec.legacy_run_id in snap_ids)
                or (mrec.run_id is not None and mrec.run_id in snap_ids)
            )
            if is_snap_agg:
                sid = mrec.snapshot_id or mrec.legacy_run_id or mrec.run_id
                if sid is not None:
                    snapshot_gen_metrics_map[sid].append(mrec)
                continue
            if mrec.run_id is not None:
                run_metrics_map[mrec.run_id].append(mrec)

        prompt_meta = self._load_prompt_meta(project_id)

        views: list[UnifiedRunView] = []
        for row in gen_rows:
            matched_snap = snapshots.get(row.snapshot_id)
            matched_exp = (
                experiments.get(matched_snap.experiment_id) if matched_snap is not None else None
            )
            matched_srun = snap_runs.get(row.snapshot_run_id)
            status = str(row.status).upper()

            selected_exec = select_authoritative_execution(executions_by_run.get(row.id, []))
            exec_ran = (
                selected_exec is not None
                and selected_exec.status.upper() in EXECUTED_TERMINAL_STATUSES
            )

            chosen_records, eval_key, has_missing_prov = select_authoritative_metrics_for_run(
                run_id=row.id,
                snapshot_id=row.snapshot_id,
                selected_exec=selected_exec,
                run_records=run_metrics_map.get(row.id, []),
                snapshot_records=snapshot_gen_metrics_map.get(row.snapshot_id, []),
            )

            # Honest execution counts & runner duration: NEVER fabricate from GenerationRun.COMPLETED
            # and NEVER substitute LLM GenerationRun.latency_ms for execution duration!
            total_cases: int | None = None
            completed_cases: int | None = None
            passed_cases: int | None = None
            failed_cases: int | None = None
            error_cases: int | None = None
            skipped_cases: int | None = None
            timeout_cases: int | None = None
            duration_ms: int | None = None
            oracle_prov = _oracle_metadata(selected_exec.oracle) if selected_exec else None

            if exec_ran and selected_exec is not None:
                duration_ms = selected_exec.duration_ms
                recorded_total = (
                    selected_exec.passed_cases
                    + selected_exec.failed_cases
                    + selected_exec.error_cases
                    + selected_exec.skipped_cases
                    + selected_exec.timeout_cases
                )
                if (
                    selected_exec.status.upper() == "COMPLETED"
                    or selected_exec.total_cases > 0
                    or recorded_total > 0
                ):
                    total_cases = selected_exec.total_cases
                    passed_cases = selected_exec.passed_cases
                    failed_cases = selected_exec.failed_cases
                    error_cases = selected_exec.error_cases
                    skipped_cases = selected_exec.skipped_cases
                    timeout_cases = selected_exec.timeout_cases
                    completed_cases = (
                        selected_exec.passed_cases
                        + selected_exec.failed_cases
                        + selected_exec.error_cases
                    )

            projections = _default_metric_projections()
            for mname in APPENDIX_D_METRICS:
                rec = chosen_records.get(mname)
                if rec is not None:
                    projections[mname] = MetricProjection(
                        state=rec.state,
                        value=float(rec.numeric_value) if rec.numeric_value is not None else None,
                        numerator=rec.numerator,
                        denominator=rec.denominator,
                        unit=METRIC_UNITS[mname],
                        reason=rec.reason,
                        provenance=dict(rec.provenance) if isinstance(rec.provenance, dict) else None,
                        evaluation_key=rec.evaluation_key,
                        execution_id=rec.execution_id,
                        evaluated_at=rec.evaluated_at,
                        backed_by_record=True,
                    )

            if (
                not projections["runtime_pass_rate"].backed_by_record
                and exec_ran
                and selected_exec is not None
                and selected_exec.status.upper() == "COMPLETED"
                and completed_cases is not None
            ):
                if completed_cases > 0 and passed_cases is not None:
                    raw_pass = round((passed_cases / completed_cases) * 100.0, 2)
                    projections["runtime_pass_rate"] = MetricProjection(
                        state="MEASURED",
                        value=0.0 if raw_pass == 0.0 else raw_pass,
                        numerator=passed_cases,
                        denominator=completed_cases,
                        unit="percent",
                        execution_id=selected_exec.id,
                        backed_by_record=False,
                    )
                else:
                    projections["runtime_pass_rate"] = MetricProjection(
                        state="N/A",
                        value=None,
                        numerator=0,
                        denominator=0,
                        unit="percent",
                        reason="Denominator (Passed + Failed + Error) is 0",
                        execution_id=selected_exec.id,
                        backed_by_record=False,
                    )
            elif not projections["runtime_pass_rate"].backed_by_record and not exec_ran:
                projections["runtime_pass_rate"] = MetricProjection(
                    state="N/A",
                    value=None,
                    unit="percent",
                    reason="No completed execution recorded",
                    backed_by_record=False,
                )

            if (
                not projections["execution_duration"].backed_by_record
                and selected_exec is not None
                and selected_exec.status.upper() != "COMPLETED"
            ):
                state = selected_exec.status.upper()
                projections["execution_duration"] = MetricProjection(
                    state=state if state in {"FAILED", "TIMEOUT"} else "N/A",
                    unit="seconds", reason="Execution did not complete", execution_id=selected_exec.id,
                )
            elif not projections["execution_duration"].backed_by_record:
                if exec_ran and duration_ms is not None and selected_exec is not None:
                    dur_sec = 0.0 if duration_ms == 0 else round(duration_ms / 1000.0, 4)
                    projections["execution_duration"] = MetricProjection(
                        state="MEASURED",
                        value=dur_sec,
                        unit="seconds",
                        execution_id=selected_exec.id,
                        backed_by_record=False,
                    )
                else:
                    projections["execution_duration"] = MetricProjection(
                        state="N/A",
                        value=None,
                        unit="seconds",
                        reason="No execution duration recorded",
                        backed_by_record=False,
                    )

            target_sha = resolve_target_source_sha256(
                snap=matched_snap,
                snap_run=matched_srun,
                function_name=row.function_name,
            )
            input_mode = resolve_snapshot_input_mode(matched_snap)
            prompt_ver = matched_srun.prompt_version if matched_srun is not None else None
            prompt_sha = matched_srun.prompt_sha256 if matched_srun is not None else None
            schema_ver, prompt_orig = resolve_prompt_protocol_meta(
                strategy=row.strategy,
                prompt_version=prompt_ver,
                snap=matched_snap,
                prompt_meta=prompt_meta,
            )

            err_info = row.error_info
            err_msg = (
                str(err_info.get("message"))
                if isinstance(err_info, dict) and err_info.get("message")
                else None
            )
            suite_name = (
                f"{matched_exp.name} #{matched_snap.snapshot_number}"
                if matched_exp is not None and matched_snap is not None
                else f"Run {row.function_name or row.id}"
            )
            source_name = (
                f"source_rev_{matched_snap.source_revision}.py"
                if matched_snap is not None and matched_snap.source_id is not None
                else None
            )
            source_sha = (
                _clean_hash(matched_snap.source_sha256)
                if matched_snap is not None and matched_snap.source_id is not None
                else target_sha
            )
            cond_key = (
                build_condition_key(
                    source_sha256=matched_snap.source_sha256,
                    dataset_sha256=matched_snap.dataset_sha256,
                    selected_rows=matched_snap.frozen_selected_rows,
                    parameters=matched_snap.frozen_parameters,
                    target_source_sha256=(
                        target_sha
                        if matched_snap.source_id is None and target_sha is not None
                        else None
                    ),
                    schema_version=schema_ver,
                )
                if matched_snap is not None
                else None
            )

            syn_p = projections["syntax_validity"]
            cov_p = projections["line_coverage"]
            mut_p = projections["mutation_score"]
            ast_p = projections["assertion_quality"]

            views.append(
                UnifiedRunView(
                    id=row.id,
                    project_id=project_id,
                    snapshot_id=matched_snap.id if matched_snap is not None else row.snapshot_id,
                    snapshot_sha256=(
                        matched_snap.snapshot_sha256 if matched_snap is not None else None
                    ),
                    source_id=matched_snap.source_id if matched_snap is not None else None,
                    source_name=source_name,
                    source_sha256=source_sha,
                    dataset_id=matched_snap.dataset_id if matched_snap is not None else None,
                    dataset_name=(
                        f"dataset_rev_{matched_snap.dataset_revision}.csv"
                        if matched_snap is not None and matched_snap.dataset_id is not None
                        else None
                    ),
                    dataset_sha256=(
                        _clean_hash(matched_snap.dataset_sha256)
                        if matched_snap is not None
                        else None
                    ),
                    suite_name=suite_name,
                    function_name=row.function_name,
                    provider=str(row.provider or "unknown"),
                    model=str(row.model or "unknown"),
                    strategy=str(row.strategy or "L1"),
                    prompt_version=prompt_ver,
                    prompt_sha256=prompt_sha,
                    repeat_index=int(row.repeat_index),
                    status=status,
                    duration_ms=duration_ms,
                    total_cases=total_cases,
                    completed_cases=completed_cases,
                    passed_cases=passed_cases,
                    failed_cases=failed_cases,
                    timeout_cases=timeout_cases,
                    error_cases=error_cases,
                    skipped_cases=skipped_cases,
                    syntax_validity_state=syn_p.state,
                    syntax_validity_value=syn_p.value,
                    line_coverage_state=cov_p.state,
                    line_coverage_value=cov_p.value,
                    mutation_score_state=mut_p.state,
                    mutation_score_value=mut_p.value,
                    assertion_quality_state=ast_p.state,
                    assertion_quality_value=ast_p.value,
                    artifact_relpath=row.artifact_relpath,
                    artifact_sha256=row.artifact_sha256,
                    error_message=err_msg,
                    created_at=row.created_at,
                    generation_run_id=row.id,
                    execution_id=selected_exec.id if selected_exec is not None else None,
                    evaluation_key=eval_key,
                    target_source_sha256=target_sha,
                    input_mode=input_mode,
                    schema_version=schema_ver,
                    prompt_origin=prompt_orig,
                    generation_latency_ms=row.latency_ms,
                    oracle_provenance=oracle_prov,
                    timeout_seconds=(
                        (selected_exec.sandbox_policy or {}).get("timeout_seconds")
                        if selected_exec is not None else None
                    ),
                    dataset_revision=(
                        matched_snap.dataset_revision if matched_snap is not None else None
                    ),
                    frozen_selected_rows=(
                        list(matched_snap.frozen_selected_rows)
                        if matched_snap is not None and matched_snap.frozen_selected_rows is not None
                        else None
                    ),
                    frozen_parameters=(
                        dict(matched_snap.frozen_parameters)
                        if matched_snap is not None and matched_snap.frozen_parameters is not None
                        else None
                    ),
                    condition_key=cond_key,
                    experiment_id=(
                        matched_exp.id
                        if matched_exp is not None
                        else (matched_snap.experiment_id if matched_snap is not None else None)
                    ),
                    experiment_name=matched_exp.name if matched_exp is not None else None,
                    metric_projections=projections,
                    has_missing_metric_provenance=has_missing_prov,
                )
            )
        return views

    def list_unified_runs(self, project_id: uuid.UUID) -> list[UnifiedRunView]:
        by_id: dict[uuid.UUID, UnifiedRunView] = {}
        for gen_view in self._load_generation_views(project_id):
            by_id[gen_view.id] = gen_view

        rep_rows = self.list_report_runs(project_id)
        standalone_rep_rows = [r for r in rep_rows if r.id not in by_id]
        if standalone_rep_rows:
            snap_ids = {r.snapshot_id for r in standalone_rep_rows if r.snapshot_id is not None}
            snapshots: dict[uuid.UUID, ExperimentSnapshot] = {}
            experiments: dict[uuid.UUID, Experiment] = {}
            if snap_ids:
                snapshots = {
                    s.id: s
                    for s in self.db.scalars(
                        select(ExperimentSnapshot).where(
                            ExperimentSnapshot.project_id == project_id,
                            ExperimentSnapshot.id.in_(snap_ids),
                        )
                    )
                }
                exp_ids = {s.experiment_id for s in snapshots.values()}
                if exp_ids:
                    experiments = {
                        e.id: e
                        for e in self.db.scalars(select(Experiment).where(Experiment.id.in_(exp_ids)))
                    }
            for rep_row in standalone_rep_rows:
                snap = snapshots.get(rep_row.snapshot_id) if rep_row.snapshot_id is not None else None
                exp = experiments.get(snap.experiment_id) if snap is not None else None
                by_id[rep_row.id] = self._from_report_record(rep_row, snap=snap, exp=exp)

        return sorted(by_id.values(), key=lambda r: (r.created_at, str(r.id)), reverse=True)

    def load_progress_records(
        self, project_id: uuid.UUID, snapshot_id: uuid.UUID | None,
        experiment_id: uuid.UUID | None = None,
    ) -> tuple[ExperimentSnapshot | None, list[GenerationRun], list[GenerationJob], dict[uuid.UUID, int]]:
        runs_q = select(GenerationRun).where(GenerationRun.project_id == project_id)
        jobs_q = select(GenerationJob).where(GenerationJob.project_id == project_id)
        snap: ExperimentSnapshot | None = None
        if experiment_id is not None:
            ids = select(ExperimentSnapshot.id).where(
                ExperimentSnapshot.project_id == project_id,
                ExperimentSnapshot.experiment_id == experiment_id,
            )
            runs_q = runs_q.where(GenerationRun.snapshot_id.in_(ids))
            jobs_q = jobs_q.where(GenerationJob.snapshot_id.in_(ids))
        if snapshot_id is not None:
            snap = self.get_snapshot(project_id, snapshot_id)
            if snap is None or (experiment_id is not None and snap.experiment_id != experiment_id):
                return None, [], [], {}
            runs_q = runs_q.where(GenerationRun.snapshot_id == snapshot_id)
            jobs_q = jobs_q.where(GenerationJob.snapshot_id == snapshot_id)
        runs = list(self.db.scalars(runs_q.order_by(GenerationRun.created_at, GenerationRun.ordinal)))
        jobs = list(self.db.scalars(jobs_q))
        snapshot_sizes: dict[uuid.UUID, int] = {}
        if snap is None and jobs:
            snapshot_sizes = {
                s.id: s.run_count
                for s in self.db.scalars(
                    select(ExperimentSnapshot).where(
                        ExperimentSnapshot.id.in_({j.snapshot_id for j in jobs})
                    )
                )
            }
        return snap, runs, jobs, snapshot_sizes

    def _history_query(
        self, project_id: uuid.UUID, filters: RunFilter
    ) -> sa.Select[GenerationRun, ExperimentSnapshot, Experiment]:
        query = (
            select(GenerationRun, ExperimentSnapshot, Experiment)
            .join(ExperimentSnapshot, ExperimentSnapshot.id == GenerationRun.snapshot_id)
            .join(Experiment, Experiment.id == ExperimentSnapshot.experiment_id)
            .where(GenerationRun.project_id == project_id, ExperimentSnapshot.project_id == project_id,
                   Experiment.project_id == project_id)
        )
        if filters.experiment_id is not None:
            query = query.where(Experiment.id == filters.experiment_id)
        if filters.snapshot_id is not None:
            query = query.where(GenerationRun.snapshot_id == filters.snapshot_id)
        if filters.status == "ACTIVE":
            query = query.where(GenerationRun.status.in_(ACTIVE_FILTER_STATUSES))
        elif filters.status is not None:
            query = query.where(GenerationRun.status == filters.status)
        if filters.strategy is not None:
            query = query.where(GenerationRun.strategy == filters.strategy)
        if filters.provider is not None:
            query = query.where(func.lower(func.trim(GenerationRun.provider)) == filters.provider)
        if filters.model is not None:
            query = query.where(func.lower(func.trim(GenerationRun.model)) == filters.model)
        if filters.function_name is not None:
            query = query.where(GenerationRun.function_name == filters.function_name)
        if filters.start is not None:
            query = query.where(GenerationRun.created_at >= filters.start)
        if filters.end is not None:
            query = query.where(GenerationRun.created_at <= filters.end)
        if filters.search is not None:
            run_id: sa.ColumnElement[str] = sa.cast(GenerationRun.id, sa.String)
            if self.db.get_bind().dialect.name == "sqlite":
                run_id = sa.type_coerce(
                    func.substr(run_id, 1, 8) + sa.literal("-") + func.substr(run_id, 9, 4)
                    + "-" + func.substr(run_id, 13, 4) + "-" + func.substr(run_id, 17, 4)
                    + "-" + func.substr(run_id, 21), sa.String
                )
            fields = (
                run_id, Experiment.name,
                Experiment.name + " #" + sa.cast(ExperimentSnapshot.snapshot_number, sa.String),
                GenerationRun.function_name, GenerationRun.model, GenerationRun.provider,
                GenerationRun.strategy,
            )
            query = query.where(or_(*(
                func.lower(field).contains(filters.search.lower(), escape="\\", autoescape=True)
                for field in fields
            )))

        return query

    def matching_generation_ids(self, project_id: uuid.UUID, filters: RunFilter) -> set[uuid.UUID]:
        query = self._history_query(project_id, filters).with_only_columns(GenerationRun.id)
        return set(self.db.scalars(query))

    def query_history_page(
        self, project_id: uuid.UUID, filters: RunFilter, *, limit: int, offset: int,
    ) -> tuple[list[tuple[GenerationRun, ExperimentSnapshot, Experiment]], int]:
        query = self._history_query(project_id, filters)
        total = self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = self.db.execute(
            query.order_by(GenerationRun.created_at.desc(), GenerationRun.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return [(run, snap, exp) for run, snap, exp in rows], int(total)

    def load_strategy_summary_inputs(
        self,
        project_id: uuid.UUID,
        *,
        snapshot_id: uuid.UUID | None = None,
        experiment_id: uuid.UUID | None = None,
        snapshot_ids: list[uuid.UUID] | None = None,
        include_standalone_report_runs: bool = False,
    ) -> StrategySummaryQueryResult:
        query = (
            select(GenerationRun, ExperimentSnapshot)
            .join(ExperimentSnapshot, ExperimentSnapshot.id == GenerationRun.snapshot_id)
            .where(GenerationRun.project_id == project_id)
        )
        if experiment_id is not None:
            query = query.where(ExperimentSnapshot.experiment_id == experiment_id)
        if snapshot_id is not None:
            query = query.where(GenerationRun.snapshot_id == snapshot_id)
        if snapshot_ids is not None:
            if snapshot_ids:
                query = query.where(GenerationRun.snapshot_id.in_(snapshot_ids))
            else:
                return StrategySummaryQueryResult(
                    runs=[],
                    standalone_report_runs=[],
                    snapshot_runs_by_id={},
                    executions_by_run={},
                    metrics_for_project=[],
                    prompt_meta={},
                )

        run_pairs = [(r, s) for r, s in self.db.execute(query).all()]
        gen_ids = {r.id for r, _ in run_pairs}
        snap_ids = {s.id for _, s in run_pairs}

        standalone_pairs: list[tuple[ReportRunRecord, ExperimentSnapshot | None]] = []
        if include_standalone_report_runs:
            rep_q = select(ReportRunRecord).where(ReportRunRecord.project_id == project_id)
            if snapshot_id is not None:
                rep_q = rep_q.where(ReportRunRecord.snapshot_id == snapshot_id)
            if snapshot_ids is not None:
                rep_q = rep_q.where(ReportRunRecord.snapshot_id.in_(snapshot_ids))
            rep_candidates = [r for r in self.db.scalars(rep_q) if r.id not in gen_ids]
            if rep_candidates:
                rep_snap_ids = {r.snapshot_id for r in rep_candidates if r.snapshot_id is not None}
                rep_snaps = (
                    {
                        s.id: s
                        for s in self.db.scalars(
                            select(ExperimentSnapshot).where(
                                ExperimentSnapshot.project_id == project_id,
                                ExperimentSnapshot.id.in_(rep_snap_ids),
                            )
                        )
                    }
                    if rep_snap_ids
                    else {}
                )
                for rep in rep_candidates:
                    snap = rep_snaps.get(rep.snapshot_id) if rep.snapshot_id is not None else None
                    if experiment_id is not None and (
                        snap is None or snap.experiment_id != experiment_id
                    ):
                        continue
                    standalone_pairs.append((rep, snap))
                    if snap is not None:
                        snap_ids.add(snap.id)

        srun_map: dict[uuid.UUID, ExperimentSnapshotRun] = {}
        if snap_ids:
            for sr in self.db.scalars(
                select(ExperimentSnapshotRun).where(
                    ExperimentSnapshotRun.snapshot_id.in_(snap_ids)
                )
            ):
                srun_map[sr.id] = sr

        exec_map: dict[uuid.UUID, list[Execution]] = defaultdict(list)
        if gen_ids:
            for exe in self.db.scalars(
                select(Execution).where(
                    Execution.project_id == project_id,
                    Execution.generation_run_id.in_(gen_ids),
                )
            ):
                if exe.generation_run_id is not None:
                    exec_map[exe.generation_run_id].append(exe)

        all_metrics: list[MetricRecord] = []
        if gen_ids or snap_ids:
            all_metrics = list(
                self.db.scalars(
                    select(MetricRecord).where(MetricRecord.project_id == project_id)
                )
            )

        prompt_meta = self._load_prompt_meta(project_id) if (run_pairs or standalone_pairs) else {}
        return StrategySummaryQueryResult(
            runs=run_pairs,
            standalone_report_runs=standalone_pairs,
            snapshot_runs_by_id=srun_map,
            executions_by_run=exec_map,
            metrics_for_project=all_metrics,
            prompt_meta=prompt_meta,
        )

    def lock_run_for_deletion(
        self, project_id: uuid.UUID, run_id: uuid.UUID
    ) -> LockedRunDeletionTarget:
        """Row-lock GenerationRun, linked Executions, and matching ReportRunRecord for UC-13 delete."""
        relpaths: list[str] = []
        statuses: list[str] = []
        execution_ids: list[uuid.UUID] = []
        snapshot_id: uuid.UUID | None = None

        # Match the worker's job -> run -> execution lock order.
        job_status = self.db.scalar(
            select(GenerationJob.status).join(GenerationRun, GenerationRun.job_id == GenerationJob.id)
            .where(GenerationRun.project_id == project_id, GenerationRun.id == run_id,
                   GenerationJob.project_id == project_id)
            .with_for_update(of=GenerationJob)
        )
        if job_status:
            statuses.append(job_status.upper())
        gen_row = self.db.scalar(
            select(GenerationRun)
            .where(
                GenerationRun.project_id == project_id,
                GenerationRun.id == run_id,
            )
            .with_for_update()
        )
        has_gen = gen_row is not None
        if gen_row is not None:
            snapshot_id = gen_row.snapshot_id
            statuses.append(str(gen_row.status).upper())
            if gen_row.artifact_relpath and gen_row.artifact_relpath not in relpaths:
                relpaths.append(gen_row.artifact_relpath)

        linked_execs = list(
            self.db.scalars(
                select(Execution)
                .where(
                    Execution.project_id == project_id,
                    Execution.generation_run_id == run_id,
                )
                .order_by(Execution.id.asc())
                .with_for_update()
            )
        )
        for exe in linked_execs:
            execution_ids.append(exe.id)
            statuses.append(str(exe.status).upper())
            if isinstance(exe.measurement_evidence, dict):
                ev_rel = exe.measurement_evidence.get("artifact_relpath")
                if isinstance(ev_rel, str) and ev_rel.strip() and ev_rel not in relpaths:
                    relpaths.append(ev_rel.strip())

        rep_row = self.db.scalar(
            select(ReportRunRecord)
            .where(
                ReportRunRecord.project_id == project_id,
                ReportRunRecord.id == run_id,
            )
            .with_for_update()
        )
        has_rep = rep_row is not None
        if rep_row is not None:
            if snapshot_id is None:
                snapshot_id = rep_row.snapshot_id
            if not has_gen:
                statuses.append(str(rep_row.status).upper())
            if rep_row.artifact_relpath and rep_row.artifact_relpath not in relpaths:
                relpaths.append(rep_row.artifact_relpath)

        return LockedRunDeletionTarget(
            found=(has_gen or has_rep),
            run_id=run_id,
            snapshot_id=snapshot_id,
            execution_ids=execution_ids,
            statuses=statuses,
            artifact_relpaths=relpaths,
            has_generation_run=has_gen,
            has_report_run=has_rep,
        )

    def delete_run_cascade(
        self, project_id: uuid.UUID, target: LockedRunDeletionTarget
    ) -> dict[str, int]:
        """Delete derived reviews, metrics, invalidated snapshot aggregates, executions, and run rows in caller's tx."""
        rev_res = self.db.execute(
            delete(AssertionReview).where(
                AssertionReview.project_id == project_id,
                or_(
                    AssertionReview.run_id == target.run_id,
                    AssertionReview.legacy_run_id == target.run_id,
                ),
            )
        )

        metric_predicates = [
            MetricRecord.run_id == target.run_id,
            MetricRecord.legacy_run_id == target.run_id,
        ]
        if target.execution_ids:
            metric_predicates.append(MetricRecord.execution_id.in_(target.execution_ids))
        if target.snapshot_id is not None:
            metric_predicates.append(
                (MetricRecord.snapshot_id == target.snapshot_id) & MetricRecord.run_id.is_(None)
            )
            metric_predicates.append(MetricRecord.legacy_run_id == target.snapshot_id)
            metric_predicates.append(MetricRecord.run_id == target.snapshot_id)

        met_res = self.db.execute(
            delete(MetricRecord).where(
                MetricRecord.project_id == project_id,
                or_(*metric_predicates),
            )
        )

        exec_deleted = 0
        if target.execution_ids:
            exec_res = self.db.execute(
                delete(Execution).where(
                    Execution.project_id == project_id,
                    Execution.id.in_(target.execution_ids),
                )
            )
            exec_deleted = int(cast(CursorResult[Any], exec_res).rowcount or 0)

        if target.has_generation_run:
            self.db.execute(
                delete(GenerationAttempt).where(GenerationAttempt.run_id == target.run_id)
            )
            self.db.execute(
                delete(GenerationRun).where(
                    GenerationRun.project_id == project_id,
                    GenerationRun.id == target.run_id,
                )
            )

        if target.has_report_run:
            self.db.execute(
                delete(ReportRunRecord).where(
                    ReportRunRecord.project_id == project_id,
                    ReportRunRecord.id == target.run_id,
                )
            )

        return {
            "deleted_executions": exec_deleted,
            "deleted_metrics": int(cast(CursorResult[Any], met_res).rowcount or 0),
            "deleted_reviews": int(cast(CursorResult[Any], rev_res).rowcount or 0),
        }
