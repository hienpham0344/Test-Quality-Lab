"""Comparable L1-L5 strategy summary (SRS FR-EVL-006, FR-RPT-004, BR-04, BR-11) — issue #61.

Groups generation runs by (provider, model, function) and strategy. A metric is pooled only from runs that
share the same measurement conditions (source, dataset, generation parameters, metric unit); a group with
mixed conditions is not aggregated and says why. Each cell reports valid sample counts, excluded runs by
reason, the sample range and pooled numerator/denominator. Nothing here ranks strategies: with fewer than two
strategies holding valid samples the group is INSUFFICIENT_EVIDENCE.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import defaultdict
from typing import Any, Literal

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, ErrorCode
from app.modules.evaluation.models import MetricName, MetricRecord
from app.modules.experiments.models import Experiment, ExperimentSnapshot
from app.modules.generation.models import GenerationRun
from app.modules.projects.repository import ProjectRepository

STRATEGIES = ("L1", "L2", "L3", "L4", "L5")
SUMMARY_METRICS = (
    MetricName.SYNTAX_VALIDITY, MetricName.LINE_COVERAGE, MetricName.BRANCH_COVERAGE,
    MetricName.MUTATION_SCORE, MetricName.ASSERTION_QUALITY,
)
METHODOLOGY = (
    "Per-run metric values are pooled only within one model, one target function and identical measurement "
    "conditions (source, dataset and generation parameters). mean = average of MEASURED run values; "
    "pooled = sum(numerators) / sum(denominators) x 100. N/A, FAILED, TIMEOUT and unevaluated runs are excluded "
    "and counted. Coverage describes executed code, not absolute test quality; no strategy is declared better."
)

GroupStatus = Literal["COMPARABLE", "INCOMPARABLE", "INSUFFICIENT_EVIDENCE"]
_PROVENANCE_FIELD_ORDER: tuple[str, ...] = (
    "source_sha256",
    "dataset_sha256",
    "frozen_parameters",
    "metric_records.provenance",
)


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


def _missing_snapshot_provenance(snapshot: ExperimentSnapshot) -> set[str]:
    missing: set[str] = set()
    if not (snapshot.source_sha256 and snapshot.source_sha256.strip()):
        missing.add("source_sha256")
    if not (snapshot.dataset_sha256 and snapshot.dataset_sha256.strip()):
        missing.add("dataset_sha256")
    if snapshot.frozen_parameters is None:
        missing.add("frozen_parameters")
    return missing


def _build_provenance_condition(cond_key: str, snapshot: ExperimentSnapshot) -> ProvenanceConditionOutput:
    return ProvenanceConditionOutput(
        condition_key=cond_key,
        snapshot_id=snapshot.id,
        source_sha256=snapshot.source_sha256 if (snapshot.source_sha256 and snapshot.source_sha256.strip()) else None,
        dataset_sha256=snapshot.dataset_sha256 if (snapshot.dataset_sha256 and snapshot.dataset_sha256.strip()) else None,
        dataset_revision=snapshot.dataset_revision,
        frozen_selected_rows=(
            list(snapshot.frozen_selected_rows)
            if snapshot.frozen_selected_rows is not None
            else None
        ),
        frozen_parameters=dict(snapshot.frozen_parameters) if snapshot.frozen_parameters is not None else None,
    )


def condition_key(snapshot: ExperimentSnapshot) -> str:
    """Measurement conditions that must match before values may be pooled."""
    payload = {
        "source_sha256": snapshot.source_sha256,
        "dataset_sha256": snapshot.dataset_sha256,
        "selected_rows": (
            sorted(snapshot.frozen_selected_rows)
            if snapshot.frozen_selected_rows is not None
            else None
        ),
        "parameters": snapshot.frozen_parameters,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def _cell(metric: MetricName, records: list[MetricRecord | None], *, pool: bool) -> MetricCellOutput:
    excluded: dict[str, int] = defaultdict(int)
    values: list[float] = []
    numerators: list[int] = []
    denominators: list[int] = []
    for record in records:
        if record is None:
            excluded["NOT_EVALUATED"] += 1
        elif record.state != "MEASURED" or record.numeric_value is None:
            excluded[record.state] += 1
        else:
            values.append(float(record.numeric_value))
            if record.numerator is not None and record.denominator is not None:
                numerators.append(record.numerator)
                denominators.append(record.denominator)
    complete_ratio = pool and values and len(numerators) == len(values)
    pooled_den = sum(denominators) if complete_ratio else None
    return MetricCellOutput(
        metric=metric.value,
        unit="percent",
        valid_samples=len(values),
        excluded=dict(excluded),
        mean=round(sum(values) / len(values), 2) if pool and values else None,
        min=min(values) if pool and values else None,
        max=max(values) if pool and values else None,
        pooled_numerator=sum(numerators) if complete_ratio else None,
        pooled_denominator=pooled_den,
        pooled_value=round(sum(numerators) / pooled_den * 100.0, 2) if complete_ratio and pooled_den else None,
    )


class StrategySummaryService:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.projects = ProjectRepository(db)

    def summary(
        self,
        owner_id: uuid.UUID,
        project_id: uuid.UUID,
        snapshot_id: uuid.UUID | None = None,
        *,
        experiment_id: uuid.UUID | None = None,
        snapshot_ids: list[uuid.UUID] | None = None,
    ) -> StrategySummaryOutput:
        if self.projects.get(owner_id, project_id) is None:
            raise AppError(ErrorCode.NOT_FOUND, "Project not found")
        query = (
            select(GenerationRun, ExperimentSnapshot)
            .join(ExperimentSnapshot, ExperimentSnapshot.id == GenerationRun.snapshot_id)
            .where(GenerationRun.project_id == project_id)
        )
        if experiment_id is not None:
            if self.db.scalar(select(Experiment.id).where(
                    Experiment.id == experiment_id, Experiment.project_id == project_id)) is None:
                raise AppError(ErrorCode.NOT_FOUND, "Experiment not found")
            query = query.where(ExperimentSnapshot.experiment_id == experiment_id)
        if snapshot_id is not None:
            if self.db.scalar(select(ExperimentSnapshot.id).where(
                    ExperimentSnapshot.id == snapshot_id, ExperimentSnapshot.project_id == project_id)) is None:
                raise AppError(ErrorCode.NOT_FOUND, "Snapshot not found")
            query = query.where(GenerationRun.snapshot_id == snapshot_id)
        unique_snapshot_ids: list[uuid.UUID] | None = None
        if snapshot_ids is not None:
            unique_snapshot_ids = list(dict.fromkeys(snapshot_ids))
            if unique_snapshot_ids:
                found_ids = set(self.db.scalars(select(ExperimentSnapshot.id).where(
                    ExperimentSnapshot.project_id == project_id,
                    ExperimentSnapshot.id.in_(unique_snapshot_ids),
                )))
                if len(found_ids) != len(unique_snapshot_ids):
                    raise AppError(ErrorCode.NOT_FOUND, "Snapshot not found")
                query = query.where(GenerationRun.snapshot_id.in_(unique_snapshot_ids))
            else:
                query = query.where(sa.false())

        rows = self.db.execute(query).all()
        run_ids = [run.id for run, _ in rows]
        metrics: dict[tuple[uuid.UUID, str], MetricRecord] = {}
        metrics_by_run: dict[uuid.UUID, list[MetricRecord]] = defaultdict(list)
        if run_ids:
            for record in self.db.scalars(select(MetricRecord).where(
                    MetricRecord.project_id == project_id, MetricRecord.run_id.in_(run_ids))):
                metrics[(record.run_id, record.metric_name)] = record
                metrics_by_run[record.run_id].append(record)

        grouped: dict[tuple[str, str, str], list[tuple[GenerationRun, ExperimentSnapshot, str]]] = defaultdict(list)
        summary_conditions_by_snap: dict[uuid.UUID, ProvenanceConditionOutput] = {}
        for run, snap in rows:
            cond_key = condition_key(snap)
            grouped[(run.provider, run.model, run.function_name)].append((run, snap, cond_key))
            if snap.id not in summary_conditions_by_snap:
                summary_conditions_by_snap[snap.id] = _build_provenance_condition(cond_key, snap)

        groups = [self._group(key, items, metrics, metrics_by_run) for key, items in sorted(grouped.items())]
        summary_missing_set = {field for group in groups for field in group.missing_provenance_fields}
        summary_missing_fields = [f for f in _PROVENANCE_FIELD_ORDER if f in summary_missing_set]
        summary_conditions = sorted(
            summary_conditions_by_snap.values(),
            key=lambda c: (c.condition_key, str(c.snapshot_id)),
        )
        return StrategySummaryOutput(
            project_id=project_id,
            snapshot_id=snapshot_id,
            experiment_id=experiment_id,
            snapshot_ids=unique_snapshot_ids,
            methodology=METHODOLOGY,
            total_runs=len(rows),
            provenance_conditions=summary_conditions,
            missing_provenance_fields=summary_missing_fields,
            groups=groups,
        )

    @staticmethod
    def _group(
        key: tuple[str, str, str],
        items: list[tuple[GenerationRun, ExperimentSnapshot, str]],
        metrics: dict[tuple[uuid.UUID, str], MetricRecord],
        metrics_by_run: dict[uuid.UUID, list[MetricRecord]],
    ) -> StrategyGroupOutput:
        provider, model, function_name = key
        conditions = sorted({cond for _, _, cond in items})
        comparable_conditions = len(conditions) == 1

        group_conditions_by_snap: dict[uuid.UUID, ProvenanceConditionOutput] = {}
        missing: set[str] = set()
        for run, snap, cond_key in items:
            if snap.id not in group_conditions_by_snap:
                group_conditions_by_snap[snap.id] = _build_provenance_condition(cond_key, snap)
                missing.update(_missing_snapshot_provenance(snap))
            for rec in metrics_by_run.get(run.id, []):
                if rec.provenance is None:
                    missing.add("metric_records.provenance")

        missing_fields = [f for f in _PROVENANCE_FIELD_ORDER if f in missing]
        provenance_conditions = sorted(
            group_conditions_by_snap.values(),
            key=lambda c: (c.condition_key, str(c.snapshot_id)),
        )
        pool = comparable_conditions and not missing_fields

        reasons: list[str] = []
        if not comparable_conditions:
            reasons.append(
                f"Runs use {len(conditions)} different measurement conditions (source, dataset or parameters); "
                "values are not pooled"
            )
        by_strategy: dict[str, list[GenerationRun]] = defaultdict(list)
        for run, _, _ in items:
            by_strategy[run.strategy].append(run)

        rows: list[StrategyRowOutput] = []
        with_samples: list[str] = []
        for strategy in [s for s in STRATEGIES if s in by_strategy]:
            runs = by_strategy[strategy]
            cells = [_cell(metric, [metrics.get((r.id, metric.value)) for r in runs], pool=pool)
                     for metric in SUMMARY_METRICS]
            if any(cell.valid_samples > 0 for cell in cells):
                with_samples.append(strategy)
            rows.append(StrategyRowOutput(
                strategy=strategy, runs=len(runs),
                completed_runs=sum(1 for r in runs if r.status == "COMPLETED"), metrics=cells,
            ))

        status: GroupStatus
        if not comparable_conditions:
            status = "INCOMPARABLE"
            if missing_fields:
                reasons.append(
                    f"Missing provenance fields ({', '.join(missing_fields)}); comparability cannot be verified"
                )
        elif missing_fields or len(with_samples) < 2:
            status = "INSUFFICIENT_EVIDENCE"
            if len(with_samples) < 2:
                reasons.append("Fewer than two strategies have valid measured samples; no comparison is drawn")
            if missing_fields:
                reasons.append(
                    f"Missing provenance fields ({', '.join(missing_fields)}); comparability cannot be verified"
                )
        else:
            status = "COMPARABLE"
        return StrategyGroupOutput(
            provider=provider, model=model, function_name=function_name, status=status, reasons=reasons,
            condition_keys=conditions, provenance_conditions=provenance_conditions,
            missing_provenance_fields=missing_fields, strategies_with_valid_samples=with_samples, strategies=rows,
        )
