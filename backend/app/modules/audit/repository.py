from __future__ import annotations

import typing
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Text, cast, delete, func, or_, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditEvent
from app.modules.execution.models import TERMINAL_STATUSES, Execution

_RAW_EVIDENCE_LOG_KEYS = ("stdout", "stderr", "raw_log", "runner_log", "logs")


class AuditRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def add(self, event: AuditEvent) -> None:
        self.db.add(event)

    def list_for_user(
        self,
        user_id: uuid.UUID,
        *,
        action: str | None = None,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AuditEvent]:
        stmt = select(AuditEvent).where(AuditEvent.user_id == user_id)
        if action is not None:
            stmt = stmt.where(AuditEvent.action == action)
        if from_dt is not None:
            stmt = stmt.where(AuditEvent.created_at >= from_dt)
        if to_dt is not None:
            stmt = stmt.where(AuditEvent.created_at <= to_dt)
        stmt = (
            stmt.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(self.db.scalars(stmt))

    def prune_audit_events_before(self, cutoff: datetime) -> int:
        """Delete AuditEvent rows strictly older than cutoff; returns deleted row count.

        Issues no write statement when nothing is expired, so repeat runs stay mutation-free.
        """
        expired = self.db.scalar(
            select(func.count()).select_from(AuditEvent).where(AuditEvent.created_at < cutoff)
        )
        if not expired:
            return 0
        result = self.db.execute(delete(AuditEvent).where(AuditEvent.created_at < cutoff))
        return int(typing.cast(CursorResult[Any], result).rowcount or 0)

    def prune_terminal_execution_logs_before(self, cutoff: datetime) -> int:
        """Clear raw runner log payloads on terminal executions older than cutoff.

        Preserves Execution rows, status, case counts, cases, oracle metadata, and MetricRecords.
        Idempotent: a second invocation at the same cutoff mutates 0 rows.
        """
        terminal_values = tuple(status.value for status in TERMINAL_STATUSES)
        age_expr = func.coalesce(
            Execution.completed_at,
            Execution.cancelled_at,
            Execution.created_at,
        )
        stmt = select(Execution).where(
            Execution.status.in_(terminal_values),
            age_expr < cutoff,
            or_(
                func.coalesce(cast(Execution.logs, Text), "[]") != "[]",
                Execution.measurement_evidence.is_not(None),
            ),
        )
        pruned_count = 0
        for execution in self.db.scalars(stmt):
            changed = False
            if execution.logs:
                execution.logs = []
                changed = True
            evidence = execution.measurement_evidence
            if isinstance(evidence, dict):
                has_raw_log = any(
                    evidence.get(k) not in (None, "", []) for k in _RAW_EVIDENCE_LOG_KEYS
                )
                if has_raw_log:
                    cleaned_evidence: dict[str, Any] = dict(evidence)
                    for k in _RAW_EVIDENCE_LOG_KEYS:
                        if k in cleaned_evidence and cleaned_evidence[k] not in (None, "", []):
                            cleaned_evidence[k] = [] if k == "logs" else None
                    execution.measurement_evidence = cleaned_evidence
                    changed = True
            if changed:
                pruned_count += 1
        return pruned_count
