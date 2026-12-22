"""Single authoritative L1-L5 strategy comparison engine (SRS FR-EVL-006, FR-RPT-004, FR-RPT-005, BR-04, BR-11).

Used by BOTH `GET /reports/strategy-summary` AND `GET /exports/strategy-comparison.csv` (as well as
filtered report summaries). Pools metric values ONLY when all runs in the `(provider, model, function_name)`
group share identical measurement conditions:
  - target `(target_source_sha256, function_name)` (Python source and independent `CSV_ONLY` targets)
  - provider & model
  - dataset selection (`input_mode`, `dataset_sha256`, `dataset_revision`, `frozen_selected_rows`)
  - generation parameters (`frozen_parameters`)
  - output protocol `schema_version`
  - per-strategy `prompt_version` / `prompt_sha256`
  - evaluator / tool / formula version across measured `MetricRecord` provenance.
When any condition diverges, the group is marked `INCOMPARABLE` with explicit reasons and all pooled/mean
values are withheld (`None` / `"N/A"`).
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, ErrorCode
from app.modules.evaluation.models import MetricName, MetricRecord
from app.modules.experiments.models import ExperimentSnapshot
from app.modules.projects.repository import ProjectRepository
from app.modules.reporting.repository import (
    EXECUTED_TERMINAL_STATUSES,
    MetricProjection,
    ReportingRepository,
    UnifiedRunView,
    resolve_prompt_protocol_meta,
    resolve_snapshot_input_mode,
    resolve_target_source_sha256,
    select_authoritative_execution,
    select_authoritative_metrics_for_run,
)
from app.modules.reporting.schemas import (
    METRIC_UNITS,
    ComparabilityStatus,
    MetricDisplayValue,
    StrategyComparisonRowOutput,
    build_condition_key,
)

STRATEGIES = ("L1", "L2", "L3", "L4", "L5")
SUMMARY_METRICS: tuple[MetricName, ...] = (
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
METHODOLOGY = (
    "Per-run metric values are pooled only within one model, one target (target_source_sha256, function_name), "
    "and identical measurement conditions (source/target digest, dataset selection, generation parameters, "
    "output schema_version, per-strategy prompt_version, and evaluator/formula version). "
    "mean = average of MEASURED run values; pooled = sum(numerators) / sum(denominators) x 100 for ratio metrics. "
    "N/A, FAILED, TIMEOUT and unevaluated runs are excluded and counted; no strategy is declared better."
)

GroupStatus = Literal["COMPARABLE", "INCOMPARABLE", "INSUFFICIENT_EVIDENCE"]
_PROVENANCE_FIELD_ORDER: tuple[str, ...] = (
    "source_sha256",
    "dataset_sha256",
    "frozen_parameters",
    "metric_records.provenance",
)


def normalize_strategy_code(raw: str) -> str:
    upper = raw.strip().upper()
    for code in STRATEGIES:
        if upper == code or upper.startswith(f"{code}:") or upper.startswith(f"{code} "):
            return code
    return upper


class ProvenanceConditionOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    condition_key: str
    snapshot_id: uuid.UUID
    source_sha256: str | None = None
    dataset_sha256: str | None = None
    dataset_revision: int | None = None
    frozen_selected_rows: list[int] | None = None
    frozen_parameters: dict[str, Any] | None = None


class MetricCellOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    metric: str
    unit: str
    valid_samples: int
    excluded: dict[str, int]
    mean: float | None
    min: float | None
    max: float | None
    pooled_numerator: int | None
    pooled_denominator: int | None
    pooled_value: float | None


class StrategyRowOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    strategy: str
    runs: int
    completed_runs: int
    metrics: list[MetricCellOutput]


class StrategyGroupOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str
    model: str
    function_name: str
    status: GroupStatus
    reasons: list[str]
    condition_keys: list[str]
    provenance_conditions: list[ProvenanceConditionOutput]
    missing_provenance_fields: list[str]
    strategies_with_valid_samples: list[str]
    strategies: list[StrategyRowOutput]


class StrategySummaryOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_id: uuid.UUID
    snapshot_id: uuid.UUID | None
    experiment_id: uuid.UUID | None = None
    snapshot_ids: list[uuid.UUID] | None = None
    methodology: str
    total_runs: int
    provenance_conditions: list[ProvenanceConditionOutput]
    missing_provenance_fields: list[str]
    groups: list[StrategyGroupOutput]


@dataclass(frozen=True)
class _ComparableRunEntry:
    run_id: uuid.UUID
    provider: str
    model: str
    function_name: str
    strategy: str
    status: str
    snapshot_id: uuid.UUID | None
    snapshot_sha256: str | None
    snapshot: ExperimentSnapshot | None
    source_sha256: str | None
    target_source_sha256: str | None
    dataset_sha256: str | None
    dataset_revision: int | None
    frozen_selected_rows: list[int] | None
    frozen_parameters: dict[str, Any] | None
    input_mode: str | None
    schema_version: str | None
    prompt_version: int | None
    prompt_sha256: str | None
    condition_key: str
    total_cases: int | None
    completed_cases: int | None
    passed_cases: int | None
    metrics: dict[str, MetricProjection]
    missing_snapshot_fields: set[str]
    has_missing_metric_provenance: bool


def condition_key(
    snapshot: ExperimentSnapshot,
    *,
    target_source_sha256: str | None = None,
    schema_version: str | None = None,
) -> str:
    """Measurement conditions that must match before values may be pooled."""
    return build_condition_key(
        source_sha256=snapshot.source_sha256,
        dataset_sha256=snapshot.dataset_sha256,
        selected_rows=snapshot.frozen_selected_rows,
        parameters=snapshot.frozen_parameters,
        target_source_sha256=(
            target_source_sha256
            if snapshot.source_id is None and target_source_sha256 is not None
            else None
        ),
        schema_version=schema_version,
    )


def _missing_snapshot_provenance(
    snapshot: ExperimentSnapshot,
    *,
    target_source_sha256: str | None = None,
) -> set[str]:
    missing: set[str] = set()
    is_csv_only = snapshot.source_id is None and snapshot.dataset_id is not None
    if is_csv_only:
        if not (target_source_sha256 and target_source_sha256.strip()):
            missing.add("source_sha256")
    elif not (snapshot.source_sha256 and snapshot.source_sha256.strip()):
        missing.add("source_sha256")
    if not (snapshot.dataset_sha256 and snapshot.dataset_sha256.strip()):
        missing.add("dataset_sha256")
    if snapshot.frozen_parameters is None:
        missing.add("frozen_parameters")
    return missing


def _build_provenance_condition(
    cond_key: str,
    snapshot: ExperimentSnapshot,
    *,
    effective_source_sha: str | None = None,
) -> ProvenanceConditionOutput:
    src_sha = (
        snapshot.source_sha256
        if (snapshot.source_sha256 and snapshot.source_sha256.strip())
        else (effective_source_sha if effective_source_sha and effective_source_sha.strip() else None)
    )
    return ProvenanceConditionOutput(
        condition_key=cond_key,
        snapshot_id=snapshot.id,
        source_sha256=src_sha,
        dataset_sha256=(
            snapshot.dataset_sha256
            if (snapshot.dataset_sha256 and snapshot.dataset_sha256.strip())
            else None
        ),
        dataset_revision=snapshot.dataset_revision,
        frozen_selected_rows=(
            list(snapshot.frozen_selected_rows)
            if snapshot.frozen_selected_rows is not None
            else None
        ),
        frozen_parameters=(
            dict(snapshot.frozen_parameters)
            if snapshot.frozen_parameters is not None
            else None
        ),
    )


def _evaluator_signature(provenance: dict[str, Any] | None) -> tuple[str | None, str | None, str | None]:
    if not isinstance(provenance, dict):
        return (None, None, None)
    ev = provenance.get("evaluator_version")
    fv = provenance.get("formula_version") or provenance.get("formula")
    tv = provenance.get("tool_version") or provenance.get("tool")
    return (
        str(ev).strip() if ev is not None and str(ev).strip() else None,
        str(fv).strip() if fv is not None and str(fv).strip() else None,
        str(tv).strip() if tv is not None and str(tv).strip() else None,
    )


def _cell(
    metric: MetricName,
    projections: list[MetricProjection | None],
    *,
    pool: bool,
) -> MetricCellOutput:
    unit = METRIC_UNITS[metric.value]
    excluded: dict[str, int] = defaultdict(int)
    values: list[float] = []
    numerators: list[int] = []
    denominators: list[int] = []
    for proj in projections:
        if proj is None or not proj.backed_by_record:
            excluded["NOT_EVALUATED"] += 1
        elif proj.state != "MEASURED" or proj.value is None:
            excluded[proj.state] += 1
        else:
            val = 0.0 if float(proj.value) == 0.0 else float(proj.value)
            values.append(val)
            if proj.numerator is not None and proj.denominator is not None:
                numerators.append(proj.numerator)
                denominators.append(proj.denominator)

    is_ratio = unit == "percent"
    complete_ratio = bool(pool and is_ratio and values and len(numerators) == len(values))
    pooled_den = sum(denominators) if complete_ratio else None
    mean_val: float | None = None
    pooled_val: float | None = None
    if pool and values:
        raw_mean = round(sum(values) / len(values), 4 if unit == "seconds" else 2)
        mean_val = 0.0 if raw_mean == 0.0 else raw_mean
    if complete_ratio and pooled_den:
        raw_pooled = round((sum(numerators) / pooled_den) * 100.0, 2)
        pooled_val = 0.0 if raw_pooled == 0.0 else raw_pooled

    return MetricCellOutput(
        metric=metric.value,
        unit=unit,
        valid_samples=len(values),
        excluded=dict(excluded),
        mean=mean_val,
        min=(0.0 if min(values) == 0.0 else min(values)) if pool and values else None,
        max=(0.0 if max(values) == 0.0 else max(values)) if pool and values else None,
        pooled_numerator=sum(numerators) if complete_ratio else None,
        pooled_denominator=pooled_den,
        pooled_value=pooled_val,
    )


def _display_from_cell(cell: MetricCellOutput, *, pool: bool) -> MetricDisplayValue:
    """Convert a StrategySummary MetricCellOutput into a MetricDisplayValue without collapsing FAILED/TIMEOUT into N/A."""
    if not pool:
        return "N/A"
    if cell.mean is not None:
        return 0.0 if cell.mean == 0.0 else cell.mean
    excl_states = {k.upper() for k, count in cell.excluded.items() if count > 0} - {"NOT_EVALUATED"}
    if not excl_states:
        return "N/A"
    if excl_states <= {"TIMEOUT", "N/A"} and "TIMEOUT" in excl_states:
        return "TIMEOUT"
    if excl_states <= {"FAILED", "TIMEOUT", "N/A"} and "FAILED" in excl_states:
        return "FAILED"
    return "N/A"


def _collapse_str(values: list[str | None]) -> str | None:
    distinct = sorted({v for v in values if v is not None and v != ""})
    if not distinct:
        return None
    return distinct[0] if len(distinct) == 1 else "MIXED"


def _collapse_int_or_str(values: list[int | None]) -> int | str | None:
    distinct = sorted({v for v in values if v is not None})
    if not distinct:
        return None
    return distinct[0] if len(distinct) == 1 else "MIXED"


@dataclass(frozen=True)
class StrategyComparisonExportRow:
    summary_row: StrategyComparisonRowOutput
    cells_by_metric: dict[str, MetricCellOutput]
    condition_keys: list[str]
    missing_provenance_fields: list[str]
    pool_allowed: bool


class StrategySummaryService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.repo = ReportingRepository(db)
        self.projects = ProjectRepository(db)

    def _validate_scope(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        *,
        snapshot_id: uuid.UUID | None,
        experiment_id: uuid.UUID | None,
        snapshot_ids: list[uuid.UUID] | None,
    ) -> list[uuid.UUID] | None:
        if self.projects.get(owner_id, project_id) is None:
            raise AppError(ErrorCode.NOT_FOUND, "Project not found")
        if experiment_id is not None and not self.repo.experiment_exists(project_id, experiment_id):
            raise AppError(ErrorCode.NOT_FOUND, "Experiment not found")
        if snapshot_id is not None and self.repo.get_snapshot(project_id, snapshot_id) is None:
            raise AppError(ErrorCode.NOT_FOUND, "Snapshot not found")
        unique_snapshot_ids: list[uuid.UUID] | None = None
        if snapshot_ids is not None:
            unique_snapshot_ids = list(dict.fromkeys(snapshot_ids))
            if unique_snapshot_ids and not self.repo.snapshots_exist(
                project_id, unique_snapshot_ids
            ):
                raise AppError(ErrorCode.NOT_FOUND, "Snapshot not found")
        return unique_snapshot_ids

    def _build_entries_from_db(
        self,
        project_id: uuid.UUID,
        *,
        snapshot_id: uuid.UUID | None,
        experiment_id: uuid.UUID | None,
        unique_snapshot_ids: list[uuid.UUID] | None,
        include_standalone_report_runs: bool = False,
    ) -> list[_ComparableRunEntry]:
        qres = self.repo.load_strategy_summary_inputs(
            project_id,
            snapshot_id=snapshot_id,
            experiment_id=experiment_id,
            snapshot_ids=unique_snapshot_ids,
            include_standalone_report_runs=include_standalone_report_runs,
        )
        snap_ids = {s.id for _, s in qres.runs} | {
            s.id for _, s in qres.standalone_report_runs if s is not None
        }
        run_metrics_map: dict[uuid.UUID, list[MetricRecord]] = defaultdict(list)
        snap_gen_metrics_map: dict[uuid.UUID, list[MetricRecord]] = defaultdict(list)
        for mrec in qres.metrics_for_project:
            is_snap_agg = mrec.metric_name in (
                MetricName.GENERATION_SUCCESS_RATE.value,
                MetricName.GENERATION_SUCCESS.value,
            ) and (
                (mrec.snapshot_id is not None and mrec.run_id is None)
                or (mrec.legacy_run_id is not None and mrec.legacy_run_id in snap_ids)
                or (mrec.run_id is not None and mrec.run_id in snap_ids)
            )
            if is_snap_agg:
                sid = mrec.snapshot_id or mrec.legacy_run_id or mrec.run_id
                if sid is not None:
                    snap_gen_metrics_map[sid].append(mrec)
                continue
            if mrec.run_id is not None:
                run_metrics_map[mrec.run_id].append(mrec)

        entries: list[_ComparableRunEntry] = []
        for run, snap in qres.runs:
            srun = qres.snapshot_runs_by_id.get(run.snapshot_run_id)
            selected_exec = select_authoritative_execution(
                qres.executions_by_run.get(run.id, [])
            )
            exec_ran = (
                selected_exec is not None
                and selected_exec.status.upper() in EXECUTED_TERMINAL_STATUSES
            )
            chosen, _eval_key, has_missing_prov = select_authoritative_metrics_for_run(
                run_id=run.id,
                snapshot_id=snap.id,
                selected_exec=selected_exec,
                run_records=run_metrics_map.get(run.id, []),
                snapshot_records=snap_gen_metrics_map.get(snap.id, []),
            )
            projections: dict[str, MetricProjection] = {}
            for m_enum in SUMMARY_METRICS:
                rec = chosen.get(m_enum.value)
                if rec is not None:
                    projections[m_enum.value] = MetricProjection(
                        state=rec.state,
                        value=float(rec.numeric_value) if rec.numeric_value is not None else None,
                        numerator=rec.numerator,
                        denominator=rec.denominator,
                        unit=METRIC_UNITS[m_enum.value],
                        reason=rec.reason,
                        provenance=dict(rec.provenance) if isinstance(rec.provenance, dict) else None,
                        evaluation_key=rec.evaluation_key,
                        execution_id=rec.execution_id,
                        evaluated_at=rec.evaluated_at,
                        backed_by_record=True,
                    )

            if selected_exec is not None and selected_exec.status.upper() != "COMPLETED":
                state = selected_exec.status.upper()
                projections["execution_duration"] = MetricProjection(
                    state=state if state in {"FAILED", "TIMEOUT"} else "N/A",
                    unit="seconds", reason="Execution did not complete", execution_id=selected_exec.id,
                    backed_by_record="execution_duration" in projections,
                )

            total_cases: int | None = None
            completed_cases: int | None = None
            passed_cases: int | None = None
            if exec_ran and selected_exec is not None:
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
                    completed_cases = (
                        selected_exec.passed_cases
                        + selected_exec.failed_cases
                        + selected_exec.error_cases
                    )

            target_sha = resolve_target_source_sha256(
                snap=snap,
                snap_run=srun,
                function_name=run.function_name,
            )
            prompt_ver = srun.prompt_version if srun is not None else None
            prompt_sha = srun.prompt_sha256 if srun is not None else None
            schema_ver, _origin = resolve_prompt_protocol_meta(
                strategy=run.strategy,
                prompt_version=prompt_ver,
                snap=snap,
                prompt_meta=qres.prompt_meta,
            )
            ckey = condition_key(
                snap,
                target_source_sha256=target_sha,
                schema_version=schema_ver,
            )
            missing_snap = _missing_snapshot_provenance(
                snap, target_source_sha256=target_sha
            )
            entries.append(
                _ComparableRunEntry(
                    run_id=run.id,
                    provider=run.provider,
                    model=run.model,
                    function_name=run.function_name,
                    strategy=normalize_strategy_code(run.strategy),
                    status=str(run.status).upper(),
                    snapshot_id=snap.id,
                    snapshot_sha256=snap.snapshot_sha256,
                    snapshot=snap,
                    source_sha256=snap.source_sha256 or target_sha,
                    target_source_sha256=target_sha,
                    dataset_sha256=snap.dataset_sha256,
                    dataset_revision=snap.dataset_revision,
                    frozen_selected_rows=(
                        list(snap.frozen_selected_rows)
                        if snap.frozen_selected_rows is not None
                        else None
                    ),
                    frozen_parameters=(
                        dict(snap.frozen_parameters)
                        if snap.frozen_parameters is not None
                        else None
                    ),
                    input_mode=resolve_snapshot_input_mode(snap),
                    schema_version=schema_ver,
                    prompt_version=prompt_ver,
                    prompt_sha256=prompt_sha,
                    condition_key=ckey,
                    total_cases=total_cases,
                    completed_cases=completed_cases,
                    passed_cases=passed_cases,
                    metrics=projections,
                    missing_snapshot_fields=missing_snap,
                    has_missing_metric_provenance=has_missing_prov,
                )
            )

        for rep, rep_snap in qres.standalone_report_runs:
            view = ReportingRepository._from_report_record(rep, snap=rep_snap)
            entries.append(self._entry_from_unified_view(view, snap=rep_snap))

        return entries

    @staticmethod
    def _entry_from_unified_view(
        view: UnifiedRunView, *, snap: ExperimentSnapshot | None = None
    ) -> _ComparableRunEntry:
        ckey = view.condition_key or build_condition_key(
            source_sha256=view.source_sha256,
            dataset_sha256=view.dataset_sha256,
            selected_rows=view.frozen_selected_rows,
            parameters=view.frozen_parameters,
            target_source_sha256=view.target_source_sha256,
            schema_version=view.schema_version,
        )
        missing_snap: set[str] = set()
        if snap is not None:
            missing_snap = _missing_snapshot_provenance(
                snap, target_source_sha256=view.target_source_sha256
            )
        else:
            if not (view.source_sha256 and view.source_sha256.strip()):
                missing_snap.add("source_sha256")
        return _ComparableRunEntry(
            run_id=view.id,
            provider=view.provider,
            model=view.model,
            function_name=view.function_name or "<suite>",
            strategy=normalize_strategy_code(view.strategy),
            status=view.status.upper(),
            snapshot_id=view.snapshot_id,
            snapshot_sha256=view.snapshot_sha256,
            snapshot=snap,
            source_sha256=view.source_sha256,
            target_source_sha256=view.target_source_sha256 or view.source_sha256,
            dataset_sha256=view.dataset_sha256,
            dataset_revision=view.dataset_revision,
            frozen_selected_rows=view.frozen_selected_rows,
            frozen_parameters=view.frozen_parameters,
            input_mode=view.input_mode,
            schema_version=view.schema_version,
            prompt_version=view.prompt_version,
            prompt_sha256=view.prompt_sha256,
            condition_key=ckey,
            total_cases=view.total_cases,
            completed_cases=view.completed_cases,
            passed_cases=view.passed_cases,
            metrics={k: v for k, v in view.metric_projections.items() if v.backed_by_record},
            missing_snapshot_fields=missing_snap,
            has_missing_metric_provenance=view.has_missing_metric_provenance,
        )

    def summary(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        snapshot_id: uuid.UUID | None = None,
        *,
        experiment_id: uuid.UUID | None = None,
        snapshot_ids: list[uuid.UUID] | None = None,
    ) -> StrategySummaryOutput:
        unique_snapshot_ids = self._validate_scope(
            owner_id,
            project_id,
            snapshot_id=snapshot_id,
            experiment_id=experiment_id,
            snapshot_ids=snapshot_ids,
        )
        entries = self._build_entries_from_db(
            project_id,
            snapshot_id=snapshot_id,
            experiment_id=experiment_id,
            unique_snapshot_ids=unique_snapshot_ids,
            include_standalone_report_runs=False,
        )
        grouped: dict[tuple[str, str, str], list[_ComparableRunEntry]] = defaultdict(list)
        summary_conditions_by_key: dict[tuple[str, uuid.UUID], ProvenanceConditionOutput] = {}
        for entry in entries:
            grouped[(entry.provider, entry.model, entry.function_name)].append(entry)
            if entry.snapshot is not None:
                pkey = (entry.condition_key, entry.snapshot.id)
                if pkey not in summary_conditions_by_key:
                    summary_conditions_by_key[pkey] = _build_provenance_condition(
                        entry.condition_key,
                        entry.snapshot,
                        effective_source_sha=entry.target_source_sha256,
                    )

        groups = [self._group(key, items)[0] for key, items in sorted(grouped.items())]
        summary_missing_set = {
            field for group in groups for field in group.missing_provenance_fields
        }
        summary_missing_fields = [
            f for f in _PROVENANCE_FIELD_ORDER if f in summary_missing_set
        ]
        summary_conditions = sorted(
            summary_conditions_by_key.values(),
            key=lambda c: (c.condition_key, str(c.snapshot_id)),
        )
        return StrategySummaryOutput(
            project_id=project_id,
            snapshot_id=snapshot_id,
            experiment_id=experiment_id,
            snapshot_ids=unique_snapshot_ids,
            methodology=METHODOLOGY,
            total_runs=len(entries),
            provenance_conditions=summary_conditions,
            missing_provenance_fields=summary_missing_fields,
            groups=groups,
        )

    @staticmethod
    def _evaluate_group_comparability(
        items: list[_ComparableRunEntry],
    ) -> tuple[bool, list[str], list[str], list[ProvenanceConditionOutput], list[str]]:
        conditions = sorted({entry.condition_key for entry in items})
        incomparable_reasons: list[str] = []

        target_digests = sorted(
            {entry.target_source_sha256 or "<MISSING>" for entry in items}
        )
        if len(target_digests) > 1:
            incomparable_reasons.append(
                f"Runs target {len(target_digests)} different target_source_sha256 digests for function "
                f"'{items[0].function_name}'; values are not pooled"
            )

        schema_versions = {entry.schema_version for entry in items}
        if any(sv is not None for sv in schema_versions) and len(schema_versions) > 1:
            rendered_sv = ", ".join(sorted(sv or "<unspecified>" for sv in schema_versions))
            incomparable_reasons.append(
                f"Runs mix different output schema_version values ({rendered_sv}); values are not pooled"
            )

        if len(conditions) > 1 and not incomparable_reasons:
            incomparable_reasons.append(
                f"Runs use {len(conditions)} different measurement conditions (source, dataset or parameters); "
                "values are not pooled"
            )
        elif len(conditions) > 1:
            incomparable_reasons.insert(
                0,
                f"Runs use {len(conditions)} different measurement conditions (source, dataset or parameters); "
                "values are not pooled",
            )

        prompts_by_strategy: dict[str, set[tuple[int | None, str | None]]] = defaultdict(set)
        for entry in items:
            if entry.prompt_version is not None or entry.prompt_sha256 is not None:
                prompts_by_strategy[entry.strategy].add(
                    (entry.prompt_version, entry.prompt_sha256)
                )
        for strat in sorted(prompts_by_strategy):
            if len(prompts_by_strategy[strat]) > 1:
                incomparable_reasons.append(
                    f"Strategy {strat} mixes {len(prompts_by_strategy[strat])} different prompt versions/revisions; "
                    "values are not pooled"
                )

        eval_versions: set[str] = set()
        formula_sigs_by_metric: dict[str, set[tuple[str | None, str | None]]] = defaultdict(set)
        for entry in items:
            for mname, proj in entry.metrics.items():
                if proj.backed_by_record and isinstance(proj.provenance, dict):
                    ev, fv, tv = _evaluator_signature(proj.provenance)
                    if ev is not None:
                        eval_versions.add(ev)
                    if fv is not None or tv is not None:
                        formula_sigs_by_metric[mname].add((fv, tv))
        if len(eval_versions) > 1:
            incomparable_reasons.append(
                f"Runs mix different evaluator versions ({', '.join(sorted(eval_versions))}); values are not pooled"
            )
        for mname in sorted(formula_sigs_by_metric):
            if len(formula_sigs_by_metric[mname]) > 1:
                incomparable_reasons.append(
                    f"Metric {mname} mixes different formula or tool versions; values are not pooled"
                )

        group_conditions_by_key: dict[tuple[str, uuid.UUID], ProvenanceConditionOutput] = {}
        missing: set[str] = set()
        for entry in items:
            missing.update(entry.missing_snapshot_fields)
            if entry.has_missing_metric_provenance:
                missing.add("metric_records.provenance")
            if entry.snapshot is not None:
                pkey = (entry.condition_key, entry.snapshot.id)
                if pkey not in group_conditions_by_key:
                    group_conditions_by_key[pkey] = _build_provenance_condition(
                        entry.condition_key,
                        entry.snapshot,
                        effective_source_sha=entry.target_source_sha256,
                    )

        missing_fields = [f for f in _PROVENANCE_FIELD_ORDER if f in missing]
        provenance_conditions = sorted(
            group_conditions_by_key.values(),
            key=lambda c: (c.condition_key, str(c.snapshot_id)),
        )
        comparable_conditions = len(conditions) == 1 and not incomparable_reasons
        return (
            comparable_conditions,
            incomparable_reasons,
            conditions,
            provenance_conditions,
            missing_fields,
        )

    @classmethod
    def _group(
        cls,
        key: tuple[str, str, str],
        items: list[_ComparableRunEntry],
    ) -> tuple[StrategyGroupOutput, bool]:
        provider, model, function_name = key
        (
            comparable_conditions,
            reasons,
            conditions,
            provenance_conditions,
            missing_fields,
        ) = cls._evaluate_group_comparability(items)
        pool = comparable_conditions and not missing_fields

        by_strategy: dict[str, list[_ComparableRunEntry]] = defaultdict(list)
        for entry in items:
            by_strategy[entry.strategy].append(entry)

        ordered_strategies = [s for s in STRATEGIES if s in by_strategy] + sorted(
            s for s in by_strategy if s not in STRATEGIES
        )
        rows: list[StrategyRowOutput] = []
        with_samples: list[str] = []
        for strategy in ordered_strategies:
            runs = by_strategy[strategy]
            cells = [
                _cell(
                    metric,
                    [r.metrics.get(metric.value) for r in runs],
                    pool=pool,
                )
                for metric in SUMMARY_METRICS
            ]
            if any(cell.valid_samples > 0 for cell in cells):
                with_samples.append(strategy)
            rows.append(
                StrategyRowOutput(
                    strategy=strategy,
                    runs=len(runs),
                    completed_runs=sum(1 for r in runs if r.status == "COMPLETED"),
                    metrics=cells,
                )
            )

        status: GroupStatus
        all_reasons = list(reasons)
        if not comparable_conditions:
            status = "INCOMPARABLE"
            if missing_fields:
                all_reasons.append(
                    f"Missing provenance fields ({', '.join(missing_fields)}); comparability cannot be verified"
                )
        elif missing_fields or len(with_samples) < 2:
            status = "INSUFFICIENT_EVIDENCE"
            if len(with_samples) < 2:
                all_reasons.append(
                    "Fewer than two strategies have valid measured samples; no comparison is drawn"
                )
            if missing_fields:
                all_reasons.append(
                    f"Missing provenance fields ({', '.join(missing_fields)}); comparability cannot be verified"
                )
        else:
            status = "COMPARABLE"

        return (
            StrategyGroupOutput(
                provider=provider,
                model=model,
                function_name=function_name,
                status=status,
                reasons=all_reasons,
                condition_keys=conditions,
                provenance_conditions=provenance_conditions,
                missing_provenance_fields=missing_fields,
                strategies_with_valid_samples=with_samples,
                strategies=rows,
            ),
            pool,
        )

    @classmethod
    def build_comparison_rows_from_views(
        cls,
        runs: list[UnifiedRunView],
        *,
        baseline_strategy: str = "L1",
        enforce_missing_provenance_gate: bool = False,
    ) -> list[StrategyComparisonExportRow]:
        """Single authoritative comparison table builder shared by JSON summaries and `strategy-comparison.csv`."""
        if not runs:
            return []

        entries = [cls._entry_from_unified_view(r) for r in runs]
        grouped: dict[tuple[str, str, str], list[_ComparableRunEntry]] = defaultdict(list)
        for entry in entries:
            grouped[(entry.provider, entry.model, entry.function_name)].append(entry)

        norm_base = normalize_strategy_code(baseline_strategy)
        export_rows: list[StrategyComparisonExportRow] = []

        for key in sorted(grouped):
            items = grouped[key]
            group_out, strict_pool = cls._group(key, items)
            # Comparable conditions are ALWAYS required to pool; missing provenance gate applies when
            # strict provenance verification is requested (or on GenerationRun groups with missing provenance).
            comparable_conditions = group_out.status != "INCOMPARABLE"
            pool_allowed = (
                strict_pool
                if enforce_missing_provenance_gate
                else comparable_conditions
            )

            by_strategy_entries: dict[str, list[_ComparableRunEntry]] = defaultdict(list)
            for entry in items:
                by_strategy_entries[entry.strategy].append(entry)

            prelim_group_rows: list[StrategyComparisonExportRow] = []
            for srow in group_out.strategies:
                s_entries = by_strategy_entries[srow.strategy]
                cells_map = {
                    c.metric: (
                        c
                        if pool_allowed == strict_pool
                        else _cell(
                            MetricName(c.metric),
                            [e.metrics.get(c.metric) for e in s_entries],
                            pool=pool_allowed,
                        )
                    )
                    for c in srow.metrics
                }

                executed_entries = [e for e in s_entries if e.total_cases is not None]
                tot_cases = (
                    sum(e.total_cases for e in executed_entries if e.total_cases is not None)
                    if executed_entries
                    else None
                )
                comp_cases = (
                    sum(
                        e.completed_cases
                        for e in executed_entries
                        if e.completed_cases is not None
                    )
                    if executed_entries
                    else None
                )
                pass_cases = (
                    sum(e.passed_cases for e in executed_entries if e.passed_cases is not None)
                    if executed_entries
                    else None
                )

                if not pool_allowed:
                    pass_rate: MetricDisplayValue = "N/A"
                elif cells_map[MetricName.RUNTIME_PASS_RATE.value].valid_samples > 0:
                    pass_rate = _display_from_cell(
                        cells_map[MetricName.RUNTIME_PASS_RATE.value], pool=pool_allowed
                    )
                elif comp_cases is not None and comp_cases > 0 and pass_cases is not None:
                    raw_pr = round((pass_cases / comp_cases) * 100.0, 2)
                    pass_rate = 0.0 if raw_pr == 0.0 else raw_pr
                else:
                    pass_rate = "N/A"

                comp_status: ComparabilityStatus = group_out.status

                summary_item = StrategyComparisonRowOutput(
                    strategy=srow.strategy,
                    provider=group_out.provider,
                    model=group_out.model,
                    function_name=None if group_out.function_name == "<suite>" else group_out.function_name,
                    snapshot_id=_collapse_str(
                        [str(e.snapshot_id) if e.snapshot_id else None for e in s_entries]
                    ),
                    snapshot_sha256=_collapse_str([e.snapshot_sha256 for e in s_entries]),
                    source_sha256=_collapse_str([e.source_sha256 for e in s_entries]),
                    target_source_sha256=_collapse_str(
                        [e.target_source_sha256 for e in s_entries]
                    ),
                    dataset_sha256=_collapse_str([e.dataset_sha256 for e in s_entries]),
                    schema_version=_collapse_str([e.schema_version for e in s_entries]),
                    prompt_version=_collapse_int_or_str([e.prompt_version for e in s_entries]),
                    prompt_sha256=_collapse_str([e.prompt_sha256 for e in s_entries]),
                    total_runs=srow.runs,
                    completed_runs=srow.completed_runs,
                    total_cases=tot_cases,
                    completed_cases=comp_cases,
                    passed_cases=pass_cases,
                    pass_rate=pass_rate,
                    avg_structural_validity=_display_from_cell(
                        cells_map[MetricName.STRUCTURAL_VALIDITY.value], pool=pool_allowed
                    ),
                    avg_syntax_validity=_display_from_cell(
                        cells_map[MetricName.SYNTAX_VALIDITY.value], pool=pool_allowed
                    ),
                    avg_pytest_collection=_display_from_cell(
                        cells_map[MetricName.PYTEST_COLLECTION.value], pool=pool_allowed
                    ),
                    avg_coverage=_display_from_cell(
                        cells_map[MetricName.LINE_COVERAGE.value], pool=pool_allowed
                    ),
                    avg_branch_coverage=_display_from_cell(
                        cells_map[MetricName.BRANCH_COVERAGE.value], pool=pool_allowed
                    ),
                    avg_mutation_score=_display_from_cell(
                        cells_map[MetricName.MUTATION_SCORE.value], pool=pool_allowed
                    ),
                    avg_assertion_quality=_display_from_cell(
                        cells_map[MetricName.ASSERTION_QUALITY.value], pool=pool_allowed
                    ),
                    avg_execution_duration=_display_from_cell(
                        cells_map[MetricName.EXECUTION_DURATION.value], pool=pool_allowed
                    ),
                    avg_generation_success_rate=_display_from_cell(
                        cells_map[MetricName.GENERATION_SUCCESS_RATE.value], pool=pool_allowed
                    ),
                    baseline_coverage_delta="N/A",
                    baseline_mutation_delta="N/A",
                    comparability_status=comp_status,
                    comparability_reasons=list(group_out.reasons),
                )
                prelim_group_rows.append(
                    StrategyComparisonExportRow(
                        summary_row=summary_item,
                        cells_by_metric=cells_map,
                        condition_keys=list(group_out.condition_keys),
                        missing_provenance_fields=list(group_out.missing_provenance_fields),
                        pool_allowed=pool_allowed,
                    )
                )

            base_item = next(
                (r.summary_row for r in prelim_group_rows if r.summary_row.strategy == norm_base),
                None,
            )
            for erow in prelim_group_rows:
                cov_delta: float | Literal["N/A"] = "N/A"
                mut_delta: float | Literal["N/A"] = "N/A"
                if erow.pool_allowed and base_item is not None:
                    if isinstance(erow.summary_row.avg_coverage, float) and isinstance(
                        base_item.avg_coverage, float
                    ):
                        cdiff = round(
                            erow.summary_row.avg_coverage - base_item.avg_coverage, 2
                        )
                        cov_delta = 0.0 if cdiff == 0.0 else cdiff
                    if isinstance(erow.summary_row.avg_mutation_score, float) and isinstance(
                        base_item.avg_mutation_score, float
                    ):
                        mdiff = round(
                            erow.summary_row.avg_mutation_score - base_item.avg_mutation_score, 2
                        )
                        mut_delta = 0.0 if mdiff == 0.0 else mdiff
                export_rows.append(
                    StrategyComparisonExportRow(
                        summary_row=erow.summary_row.model_copy(
                            update={
                                "baseline_coverage_delta": cov_delta,
                                "baseline_mutation_delta": mut_delta,
                            }
                        ),
                        cells_by_metric=erow.cells_by_metric,
                        condition_keys=erow.condition_keys,
                        missing_provenance_fields=erow.missing_provenance_fields,
                        pool_allowed=erow.pool_allowed,
                    )
                )

        return export_rows

    def export_rows(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        *,
        snapshot_id: uuid.UUID | None = None,
        experiment_id: uuid.UUID | None = None,
        snapshot_ids: list[uuid.UUID] | None = None,
        model: str | None = None,
        baseline_strategy: str = "L1",
    ) -> list[StrategyComparisonExportRow]:
        unique_snapshot_ids = self._validate_scope(
            owner_id,
            project_id,
            snapshot_id=snapshot_id,
            experiment_id=experiment_id,
            snapshot_ids=snapshot_ids,
        )
        entries = self._build_entries_from_db(
            project_id,
            snapshot_id=snapshot_id,
            experiment_id=experiment_id,
            unique_snapshot_ids=unique_snapshot_ids,
            include_standalone_report_runs=True,
        )
        if model and model.strip() and model.strip().upper() != "ALL":
            norm_model = model.strip().lower()
            entries = [e for e in entries if e.model.strip().lower() == norm_model]
        if not entries:
            return []

        grouped: dict[tuple[str, str, str], list[_ComparableRunEntry]] = defaultdict(list)
        for entry in entries:
            grouped[(entry.provider, entry.model, entry.function_name)].append(entry)

        norm_base = normalize_strategy_code(baseline_strategy)
        export_rows: list[StrategyComparisonExportRow] = []
        for key in sorted(grouped):
            items = grouped[key]
            # Enforce missing provenance gate when runs come from GenerationRun snapshots
            has_gen_snapshots = any(e.snapshot is not None for e in items)
            group_out, strict_pool = self._group(key, items)
            pool_allowed = strict_pool if has_gen_snapshots else (group_out.status != "INCOMPARABLE")

            by_strategy_entries: dict[str, list[_ComparableRunEntry]] = defaultdict(list)
            for entry in items:
                by_strategy_entries[entry.strategy].append(entry)

            prelim_group_rows: list[StrategyComparisonExportRow] = []
            for srow in group_out.strategies:
                s_entries = by_strategy_entries[srow.strategy]
                cells_map = {
                    c.metric: (
                        c
                        if pool_allowed == strict_pool
                        else _cell(
                            MetricName(c.metric),
                            [e.metrics.get(c.metric) for e in s_entries],
                            pool=pool_allowed,
                        )
                    )
                    for c in srow.metrics
                }
                executed_entries = [e for e in s_entries if e.total_cases is not None]
                tot_cases = (
                    sum(e.total_cases for e in executed_entries if e.total_cases is not None)
                    if executed_entries
                    else None
                )
                comp_cases = (
                    sum(
                        e.completed_cases
                        for e in executed_entries
                        if e.completed_cases is not None
                    )
                    if executed_entries
                    else None
                )
                pass_cases = (
                    sum(e.passed_cases for e in executed_entries if e.passed_cases is not None)
                    if executed_entries
                    else None
                )
                if not pool_allowed:
                    pass_rate: MetricDisplayValue = "N/A"
                elif cells_map[MetricName.RUNTIME_PASS_RATE.value].valid_samples > 0:
                    pass_rate = _display_from_cell(
                        cells_map[MetricName.RUNTIME_PASS_RATE.value], pool=pool_allowed
                    )
                elif comp_cases is not None and comp_cases > 0 and pass_cases is not None:
                    raw_pr = round((pass_cases / comp_cases) * 100.0, 2)
                    pass_rate = 0.0 if raw_pr == 0.0 else raw_pr
                else:
                    pass_rate = "N/A"

                summary_item = StrategyComparisonRowOutput(
                    strategy=srow.strategy,
                    provider=group_out.provider,
                    model=group_out.model,
                    function_name=None if group_out.function_name == "<suite>" else group_out.function_name,
                    snapshot_id=_collapse_str(
                        [str(e.snapshot_id) if e.snapshot_id else None for e in s_entries]
                    ),
                    snapshot_sha256=_collapse_str([e.snapshot_sha256 for e in s_entries]),
                    source_sha256=_collapse_str([e.source_sha256 for e in s_entries]),
                    target_source_sha256=_collapse_str(
                        [e.target_source_sha256 for e in s_entries]
                    ),
                    dataset_sha256=_collapse_str([e.dataset_sha256 for e in s_entries]),
                    schema_version=_collapse_str([e.schema_version for e in s_entries]),
                    prompt_version=_collapse_int_or_str([e.prompt_version for e in s_entries]),
                    prompt_sha256=_collapse_str([e.prompt_sha256 for e in s_entries]),
                    total_runs=srow.runs,
                    completed_runs=srow.completed_runs,
                    total_cases=tot_cases,
                    completed_cases=comp_cases,
                    passed_cases=pass_cases,
                    pass_rate=pass_rate,
                    avg_structural_validity=_display_from_cell(
                        cells_map[MetricName.STRUCTURAL_VALIDITY.value], pool=pool_allowed
                    ),
                    avg_syntax_validity=_display_from_cell(
                        cells_map[MetricName.SYNTAX_VALIDITY.value], pool=pool_allowed
                    ),
                    avg_pytest_collection=_display_from_cell(
                        cells_map[MetricName.PYTEST_COLLECTION.value], pool=pool_allowed
                    ),
                    avg_coverage=_display_from_cell(
                        cells_map[MetricName.LINE_COVERAGE.value], pool=pool_allowed
                    ),
                    avg_branch_coverage=_display_from_cell(
                        cells_map[MetricName.BRANCH_COVERAGE.value], pool=pool_allowed
                    ),
                    avg_mutation_score=_display_from_cell(
                        cells_map[MetricName.MUTATION_SCORE.value], pool=pool_allowed
                    ),
                    avg_assertion_quality=_display_from_cell(
                        cells_map[MetricName.ASSERTION_QUALITY.value], pool=pool_allowed
                    ),
                    avg_execution_duration=_display_from_cell(
                        cells_map[MetricName.EXECUTION_DURATION.value], pool=pool_allowed
                    ),
                    avg_generation_success_rate=_display_from_cell(
                        cells_map[MetricName.GENERATION_SUCCESS_RATE.value], pool=pool_allowed
                    ),
                    baseline_coverage_delta="N/A",
                    baseline_mutation_delta="N/A",
                    comparability_status=group_out.status,
                    comparability_reasons=list(group_out.reasons),
                )
                prelim_group_rows.append(
                    StrategyComparisonExportRow(
                        summary_row=summary_item,
                        cells_by_metric=cells_map,
                        condition_keys=list(group_out.condition_keys),
                        missing_provenance_fields=list(group_out.missing_provenance_fields),
                        pool_allowed=pool_allowed,
                    )
                )

            base_item = next(
                (r.summary_row for r in prelim_group_rows if r.summary_row.strategy == norm_base),
                None,
            )
            for erow in prelim_group_rows:
                cov_delta: float | Literal["N/A"] = "N/A"
                mut_delta: float | Literal["N/A"] = "N/A"
                if erow.pool_allowed and base_item is not None:
                    if isinstance(erow.summary_row.avg_coverage, float) and isinstance(
                        base_item.avg_coverage, float
                    ):
                        cdiff = round(
                            erow.summary_row.avg_coverage - base_item.avg_coverage, 2
                        )
                        cov_delta = 0.0 if cdiff == 0.0 else cdiff
                    if isinstance(erow.summary_row.avg_mutation_score, float) and isinstance(
                        base_item.avg_mutation_score, float
                    ):
                        mdiff = round(
                            erow.summary_row.avg_mutation_score - base_item.avg_mutation_score, 2
                        )
                        mut_delta = 0.0 if mdiff == 0.0 else mdiff
                export_rows.append(
                    StrategyComparisonExportRow(
                        summary_row=erow.summary_row.model_copy(
                            update={
                                "baseline_coverage_delta": cov_delta,
                                "baseline_mutation_delta": mut_delta,
                            }
                        ),
                        cells_by_metric=erow.cells_by_metric,
                        condition_keys=erow.condition_keys,
                        missing_provenance_fields=erow.missing_provenance_fields,
                        pool_allowed=erow.pool_allowed,
                    )
                )

        return export_rows
