"""Run progress (FR-RPT-001) and filtered run history (FR-RPT-003) — issue #60.

Owner scope is always applied first (project ownership), filters only narrow it. Progress counts match
the planned matrix or explain the difference, and a job whose worker went silent is shown as
UNCONFIRMED instead of being reported as Completed (SRS 3.13).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Protocol

from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.exceptions import AppError, ErrorCode
from app.modules.generation.models import ACTIVE_JOB_STATUSES, GenerationRunStatus
from app.modules.projects.repository import ProjectRepository
from app.modules.reporting.repository import ReportingRepository

STALE_AFTER = timedelta(minutes=10)
HISTORY_LIMIT_MAX = 200
STRATEGIES = ("L1", "L2", "L3", "L4", "L5")
RUN_STATUSES = tuple(
    dict.fromkeys([*(status.value for status in GenerationRunStatus), "PENDING"])
)
ACTIVE_FILTER_STATUSES = frozenset({"QUEUED", "PENDING", "RUNNING", "CANCELLING"})


class ProgressRunOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: uuid.UUID
    job_id: uuid.UUID
    ordinal: int
    function_name: str
    provider: str
    model: str
    strategy: str
    repeat_index: int
    status: str
    attempt_count: int
    updated_at: datetime


class ProgressOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_id: uuid.UUID
    snapshot_id: uuid.UUID | None
    updated_at: datetime | None
    planned_runs: int
    total_runs: int
    by_status: dict[str, int]
    unconfirmed_jobs: list[uuid.UUID]
    mismatch_reason: str | None
    runs: list[ProgressRunOutput]


class HistoryItemOutput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_id: uuid.UUID
    job_id: uuid.UUID
    experiment_id: uuid.UUID
    experiment_name: str
    snapshot_id: uuid.UUID
    snapshot_number: int
    function_name: str
    provider: str
    model: str
    strategy: str
    repeat_index: int
    status: str
    artifact_eligible: bool | None
    error_code: str | None
    created_at: datetime
    finished_at: datetime | None


@dataclass(frozen=True)
class HistoryFilters:
    experiment_id: uuid.UUID | None = None
    snapshot_id: uuid.UUID | None = None
    status: str | None = None
    strategy: str | None = None
    provider: str | None = None
    model: str | None = None
    function_name: str | None = None
    created_from: str | None = None
    created_to: str | None = None
    search: str | None = None
    limit: int = 50
    offset: int = 0


def _bound(raw: str | None, field: str, *, end_of_day: bool) -> datetime | None:
    if raw is None or not raw.strip():
        return None
    text = raw.strip()
    try:
        if len(text) == 10:
            return datetime.combine(date.fromisoformat(text), time.max if end_of_day else time.min)
        parsed = datetime.fromisoformat(
            text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
        )
    except ValueError as exc:
        raise AppError(
            ErrorCode.INPUT_INVALID,
            "Invalid filter",
            {field: "Must be YYYY-MM-DD or an ISO 8601 datetime"},
        ) from exc
    return parsed.astimezone(UTC).replace(tzinfo=None) if parsed.tzinfo else parsed


def _clean(raw: str | None) -> str | None:
    return raw.strip() if raw and raw.strip() else None


class RunFields(Protocol):
    id: uuid.UUID
    experiment_id: uuid.UUID | None
    snapshot_id: uuid.UUID | None
    status: str
    strategy: str
    provider: str
    model: str
    function_name: str | None
    created_at: datetime


@dataclass(frozen=True)
class RunFilter:
    """Validated history filters; shared across `/history`, `/results`, `/summary`, and `runs.csv`."""

    experiment_id: uuid.UUID | None
    snapshot_id: uuid.UUID | None
    status: str | None
    strategy: str | None
    provider: str | None
    model: str | None
    function_name: str | None
    start: datetime | None
    end: datetime | None
    search: str | None = None

    def matches(self, run: RunFields) -> bool:
        actual_status = run.status.strip().upper()
        if self.status is not None:
            if self.status == "ACTIVE":
                if actual_status not in ACTIVE_FILTER_STATUSES:
                    return False
            elif actual_status != self.status:
                return False

        checks = (
            (self.experiment_id, run.experiment_id),
            (self.snapshot_id, run.snapshot_id),
            (self.strategy, run.strategy),
            (self.provider, run.provider.strip().lower()),
            (self.model, run.model.strip().lower()),
            (self.function_name, run.function_name),
        )
        if any(wanted is not None and wanted != actual for wanted, actual in checks):
            return False
        if self.start is not None and run.created_at < self.start:
            return False
        if self.end is not None and run.created_at > self.end:
            return False
        if self.search is not None:
            haystack = " ".join(
                str(part)
                for part in (
                    getattr(run, "id", None),
                    getattr(run, "suite_name", None),
                    getattr(run, "experiment_name", None),
                    getattr(run, "dataset_name", None),
                    getattr(run, "source_name", None),
                    run.function_name,
                    run.model,
                    run.provider,
                    run.strategy,
                )
                if part
            ).lower()
            if self.search not in haystack:
                return False
        return True


def normalize_run_filters(
    f: HistoryFilters,
    fields: dict[str, str] | None = None,
    *,
    allow_ui_sentinels: bool = False,
) -> RunFilter:
    """Validate the shared run filter set; raises INPUT_INVALID with every bad field."""
    errors = dict(fields or {})
    raw_status = (_clean(f.status) or "").upper() or None
    if allow_ui_sentinels and raw_status == "ALL":
        status = None
    elif allow_ui_sentinels and raw_status == "ACTIVE":
        status = "ACTIVE"
    else:
        status = raw_status
        if status and status not in RUN_STATUSES:
            errors["status"] = f"Allowed: {', '.join(RUN_STATUSES)}"

    raw_strategy = (_clean(f.strategy) or "").upper() or None
    if allow_ui_sentinels and raw_strategy == "ALL":
        strategy = None
    else:
        strategy = raw_strategy
        if strategy and strategy not in STRATEGIES:
            errors["strategy"] = "Must be one of L1, L2, L3, L4, L5"

    if errors:
        raise AppError(ErrorCode.INPUT_INVALID, "Invalid filter", errors)

    start = _bound(f.created_from, "from", end_of_day=False)
    end = _bound(f.created_to, "to", end_of_day=True)
    if start and end and start > end:
        raise AppError(ErrorCode.INPUT_INVALID, "Invalid filter", {"from": "Must be <= to"})

    provider = _clean(f.provider)
    if allow_ui_sentinels and provider and provider.upper() == "ALL":
        provider = None
    model = _clean(f.model)
    if allow_ui_sentinels and model and model.upper() == "ALL":
        model = None
    search = _clean(f.search)

    return RunFilter(
        experiment_id=f.experiment_id,
        snapshot_id=f.snapshot_id,
        status=status,
        strategy=strategy,
        provider=provider.lower() if provider else None,
        model=model.lower() if model else None,
        function_name=_clean(f.function_name),
        start=start,
        end=end,
        search=search.lower() if search else None,
    )


class ReportHistoryService:
    def __init__(self, db: Session) -> None:
        self.repo = ReportingRepository(db)
        self.projects = ProjectRepository(db)

    def _require_project(self, owner_id: uuid.UUID, project_id: uuid.UUID) -> None:
        if self.projects.get(owner_id, project_id) is None:
            raise AppError(ErrorCode.NOT_FOUND, "Project not found")

    def progress(
        self, owner_id: uuid.UUID, project_id: uuid.UUID, snapshot_id: uuid.UUID | None
    ) -> ProgressOutput:
        """FR-RPT-001: counts per status, position of every run, and an explained mismatch."""
        self._require_project(owner_id, project_id)
        snap, runs, jobs, sizes = self.repo.load_progress_records(project_id, snapshot_id)
        if snapshot_id is not None and snap is None:
            raise AppError(ErrorCode.NOT_FOUND, "Snapshot not found")

        if snap is not None:
            planned = snap.run_count * max(len(jobs), 1)
        else:
            planned = sum(sizes.get(job.snapshot_id, 0) for job in jobs)

        by_status = {status.value: 0 for status in GenerationRunStatus}
        for run in runs:
            by_status[run.status] = by_status.get(run.status, 0) + 1
        now = utcnow()
        unconfirmed = [
            job.id
            for job in jobs
            if job.status in ACTIVE_JOB_STATUSES and now - job.updated_at > STALE_AFTER
        ]
        mismatch = None
        if len(runs) != planned:
            mismatch = f"{len(runs)} run(s) recorded for {planned} planned matrix run(s)"
        if unconfirmed:
            mismatch = ((mismatch + "; ") if mismatch else "") + (
                f"{len(unconfirmed)} job(s) have not reported for over {int(STALE_AFTER.total_seconds() // 60)} "
                "minutes; their state is unconfirmed"
            )
        updated = max([r.updated_at for r in runs] + [j.updated_at for j in jobs], default=None)
        return ProgressOutput(
            project_id=project_id,
            snapshot_id=snapshot_id,
            updated_at=updated,
            planned_runs=planned,
            total_runs=len(runs),
            by_status=by_status,
            unconfirmed_jobs=unconfirmed,
            mismatch_reason=mismatch,
            runs=[
                ProgressRunOutput(
                    run_id=r.id,
                    job_id=r.job_id,
                    ordinal=r.ordinal,
                    function_name=r.function_name,
                    provider=r.provider,
                    model=r.model,
                    strategy=r.strategy,
                    repeat_index=r.repeat_index,
                    status=r.status,
                    attempt_count=r.attempt_count,
                    updated_at=r.updated_at,
                )
                for r in runs
            ],
        )

    def history(
        self, owner_id: uuid.UUID, project_id: uuid.UUID, filters: HistoryFilters
    ) -> tuple[list[HistoryItemOutput], int]:
        """FR-RPT-003: filtered runs of the owner's project with the matching total; empty is not an error."""
        self._require_project(owner_id, project_id)
        fields: dict[str, str] = {}
        if not 1 <= filters.limit <= HISTORY_LIMIT_MAX:
            fields["limit"] = f"Must be between 1 and {HISTORY_LIMIT_MAX}"
        if filters.offset < 0:
            fields["offset"] = "Must be >= 0"
        n = normalize_run_filters(filters, fields)

        rows, total = self.repo.query_history_page(
            project_id,
            experiment_id=n.experiment_id,
            snapshot_id=n.snapshot_id,
            status=n.status,
            strategy=n.strategy,
            provider=n.provider,
            model=n.model,
            function_name=n.function_name,
            start=n.start,
            end=n.end,
            search=n.search,
            limit=filters.limit,
            offset=filters.offset,
        )
        items = [
            HistoryItemOutput(
                run_id=run.id,
                job_id=run.job_id,
                experiment_id=exp.id,
                experiment_name=exp.name,
                snapshot_id=snap.id,
                snapshot_number=snap.snapshot_number,
                function_name=run.function_name,
                provider=run.provider,
                model=run.model,
                strategy=run.strategy,
                repeat_index=run.repeat_index,
                status=run.status,
                artifact_eligible=(run.validation or {}).get("eligible")
                if run.validation
                else None,
                error_code=(run.error_info or {}).get("code") if run.error_info else None,
                created_at=run.created_at,
                finished_at=run.finished_at,
            )
            for run, snap, exp in rows
        ]
        return items, total
