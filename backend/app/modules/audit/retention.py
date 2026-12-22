"""Idempotent 90d audit/execution-log and 30d backup archive retention cleanup."""

from __future__ import annotations

import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError, ErrorCode
from app.core.srs_contracts import BACKUP_RETENTION_DAYS, LOG_AUDIT_RETENTION_DAYS
from app.modules.audit.repository import AuditRepository

_UNSET = object()

_FORBIDDEN_EXACT_DIRS: tuple[str, ...] = (
    "/",
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/home",
    "/lib",
    "/lib64",
    "/media",
    "/mnt",
    "/opt",
    "/proc",
    "/root",
    "/run",
    "/sbin",
    "/srv",
    "/sys",
    "/tmp",
    "/usr",
    "/var",
    "/var/tmp",
)

_FORBIDDEN_SYSTEM_TREES: tuple[str, ...] = (
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/lib",
    "/lib64",
    "/proc",
    "/root",
    "/sbin",
    "/sys",
    "/usr",
)


def _detect_repo_root() -> Path | None:
    here = Path(__file__).resolve()
    for idx in (4, 3):
        if len(here.parents) > idx:
            candidate = here.parents[idx]
            if candidate != Path("/") and (
                (candidate / "AGENTS.md").exists()
                or (candidate / "compose.yaml").exists()
                or (candidate / ".git").exists()
            ):
                return candidate
    return None


def _paths_overlap(a: Path, b: Path) -> bool:
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def _normalize_utc(now: datetime | None) -> tuple[datetime, datetime]:
    """Return (naive_utc, aware_utc) from optional caller timestamp."""
    if now is None:
        naive = utcnow()
        return naive, naive.replace(tzinfo=UTC)
    if now.tzinfo is not None:
        aware = now.astimezone(UTC)
        return aware.replace(tzinfo=None), aware
    return now, now.replace(tzinfo=UTC)


def validate_backup_storage_dir(
    raw_dir: str | Path | None,
    *,
    artifact_dir: str | Path | None = None,
    sandbox_workdir: str | Path | None = None,
) -> Path | None:
    """Validate explicit backup_storage_dir; return None if unset/empty, raise ACCESS_DENIED if unsafe."""
    if raw_dir is None:
        return None
    raw_text = str(raw_dir).strip()
    if not raw_text:
        return None

    candidate = Path(raw_text)
    if candidate.is_symlink() or (candidate.parent != candidate and candidate.parent.is_symlink()):
        raise AppError(
            ErrorCode.ACCESS_DENIED,
            "Symlinked backup_storage_dir is forbidden",
        )

    base_resolved = candidate.resolve(strict=False)

    for exact_raw in _FORBIDDEN_EXACT_DIRS:
        exact_path = Path(exact_raw)
        if base_resolved == exact_path or base_resolved == exact_path.resolve(strict=False):
            raise AppError(
                ErrorCode.ACCESS_DENIED,
                f"Unsafe broad backup_storage_dir is forbidden: {exact_raw}",
            )

    for tree_raw in _FORBIDDEN_SYSTEM_TREES:
        tree_resolved = Path(tree_raw).resolve(strict=False)
        if base_resolved == tree_resolved or base_resolved.is_relative_to(tree_resolved):
            raise AppError(
                ErrorCode.ACCESS_DENIED,
                f"System directory is forbidden for backup_storage_dir: {tree_raw}",
            )

    user_home = Path.home().resolve(strict=False)
    if base_resolved == user_home or user_home.is_relative_to(base_resolved):
        raise AppError(
            ErrorCode.ACCESS_DENIED,
            "User home directory is forbidden for backup_storage_dir",
        )

    app_pkg_dir = Path(__file__).resolve().parents[2]
    if _paths_overlap(base_resolved, app_pkg_dir):
        raise AppError(
            ErrorCode.ACCESS_DENIED,
            "Application source tree is forbidden for backup_storage_dir",
        )

    repo_root = _detect_repo_root()
    if repo_root is not None and _paths_overlap(base_resolved, repo_root):
        raise AppError(
            ErrorCode.ACCESS_DENIED,
            "Repository root or subdirectory is forbidden for backup_storage_dir",
        )

    for protected_raw, label in (
        (artifact_dir, "artifact_dir"),
        (sandbox_workdir, "sandbox_workdir"),
    ):
        if protected_raw is not None and str(protected_raw).strip():
            protected_resolved = Path(str(protected_raw).strip()).resolve(strict=False)
            if _paths_overlap(base_resolved, protected_resolved):
                raise AppError(
                    ErrorCode.ACCESS_DENIED,
                    f"backup_storage_dir must not overlap {label}",
                )

    if candidate.exists() and not candidate.is_dir():
        raise AppError(
            ErrorCode.ACCESS_DENIED,
            "backup_storage_dir must be a directory",
        )

    return base_resolved


def _prune_expired_json_archives(
    current_dir: Path,
    base_resolved: Path,
    cutoff_epoch: float,
) -> tuple[int, int]:
    pruned = 0
    skipped = 0
    if not current_dir.exists():
        return 0, 0

    for entry in sorted(current_dir.iterdir(), key=lambda p: p.name):
        if entry.is_symlink():
            skipped += 1
            continue
        resolved_entry = entry.resolve(strict=False)
        if not resolved_entry.is_relative_to(base_resolved):
            skipped += 1
            continue
        try:
            st = os.stat(entry, follow_symlinks=False)
        except FileNotFoundError:
            continue

        if stat.S_ISDIR(st.st_mode):
            sub_pruned, sub_skipped = _prune_expired_json_archives(
                resolved_entry, base_resolved, cutoff_epoch
            )
            pruned += sub_pruned
            skipped += sub_skipped
        elif stat.S_ISREG(st.st_mode):
            if entry.suffix.lower() != ".json" or entry.name == ".json":
                skipped += 1
                continue
            if st.st_mtime < cutoff_epoch:
                entry.unlink(missing_ok=True)
                pruned += 1
        else:
            skipped += 1

    return pruned, skipped


class RetentionCleanupOutput(BaseModel):
    executed_at: datetime
    audit_cutoff: datetime
    backup_cutoff: datetime
    pruned_audit_events: int
    pruned_execution_logs: int
    pruned_backup_archives: int
    skipped_backup_entries: int = 0
    backup_pruning_enabled: bool

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)


class RetentionService:
    """SRS v1.2 retention cleanup: 90d audit events & raw runner logs, 30d backup JSON archives."""

    def __init__(
        self,
        db: Session,
        *,
        settings: Settings | None = None,
        backup_storage_dir: str | Path | None | object = _UNSET,
        artifact_storage_dir: str | Path | None | object = _UNSET,
        log_audit_retention_days: int | None = None,
        backup_retention_days: int | None = None,
    ) -> None:
        self.db = db
        self.repo = AuditRepository(db)
        cfg = settings if settings is not None else get_settings()
        self._backup_storage_dir: str | Path | None = (
            cfg.backup_storage_dir if backup_storage_dir is _UNSET else backup_storage_dir  # type: ignore[assignment]
        )
        self._artifact_dir: str | Path | None = (
            cfg.artifact_dir if artifact_storage_dir is _UNSET else artifact_storage_dir  # type: ignore[assignment]
        )
        self._sandbox_workdir: str | None = cfg.sandbox_workdir
        self._log_audit_days = (
            int(log_audit_retention_days)
            if log_audit_retention_days is not None
            else int(getattr(cfg, "log_audit_retention_days", LOG_AUDIT_RETENTION_DAYS))
        )
        self._backup_days = (
            int(backup_retention_days)
            if backup_retention_days is not None
            else int(getattr(cfg, "backup_retention_days", BACKUP_RETENTION_DAYS))
        )
        if not (1 <= self._log_audit_days <= LOG_AUDIT_RETENTION_DAYS
                and 1 <= self._backup_days <= BACKUP_RETENTION_DAYS):
            raise AppError(
                ErrorCode.INPUT_INVALID,
                "Retention days must be positive integers within the 90-day log and 30-day backup limits",
            )

    def run_retention_cleanup(self, *, now: datetime | None = None) -> RetentionCleanupOutput:
        now_naive, now_aware = _normalize_utc(now)
        audit_cutoff = now_naive - timedelta(days=self._log_audit_days)
        backup_cutoff_naive = now_naive - timedelta(days=self._backup_days)
        backup_cutoff_epoch = (now_aware - timedelta(days=self._backup_days)).timestamp()

        # Fail closed before mutating DB if backup_storage_dir is symlinked or unsafe.
        validated_backup_dir = validate_backup_storage_dir(
            self._backup_storage_dir,
            artifact_dir=self._artifact_dir,
            sandbox_workdir=self._sandbox_workdir,
        )

        pruned_audit = self.repo.prune_audit_events_before(audit_cutoff)
        pruned_exec_logs = self.repo.prune_terminal_execution_logs_before(audit_cutoff)
        if pruned_audit or pruned_exec_logs:
            self.db.commit()

        pruned_backups = 0
        skipped_backups = 0
        if validated_backup_dir is not None and validated_backup_dir.exists():
            pruned_backups, skipped_backups = _prune_expired_json_archives(
                validated_backup_dir,
                validated_backup_dir,
                backup_cutoff_epoch,
            )

        return RetentionCleanupOutput(
            executed_at=now_naive,
            audit_cutoff=audit_cutoff,
            backup_cutoff=backup_cutoff_naive,
            pruned_audit_events=pruned_audit,
            pruned_execution_logs=pruned_exec_logs,
            pruned_backup_archives=pruned_backups,
            skipped_backup_entries=skipped_backups,
            backup_pruning_enabled=(validated_backup_dir is not None),
        )
