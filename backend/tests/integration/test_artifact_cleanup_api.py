"""Integration tests for BE-02 durable artifact deletion & orphan cleanup APIs."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path
from typing import Any

from kombu.exceptions import OperationalError
from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.infrastructure.queue import artifact_cleanup as artifact_cleanup_queue
from app.jobs import tasks
from app.main import app
from app.modules.audit.models import ArtifactCleanupOutbox, ArtifactCleanupStatus, AuditEvent
from app.modules.reporting.schemas import ReportRunCreateInput
from app.modules.reporting.service import ReportingService
from tests.integration.conftest import Api, bearer


def _override_artifact_dir(artifact_dir: Path) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(artifact_dir=str(artifact_dir))


class TestArtifactCleanupApi:
    def test_delete_and_cleanup_are_project_scoped_and_dry_run_is_readonly(
        self, api: Api, engine: Engine, tmp_path: Path, monkeypatch: Any
    ) -> None:
        artifact_dir = tmp_path / "artifacts"
        artifact_dir.mkdir(parents=True)
        _override_artifact_dir(artifact_dir)

        owner_tokens = api.register_and_login("m2-owner@example.com")
        other_tokens = api.register_and_login("m2-other@example.com")

        proj = api.client.post(
            "/api/v1/projects",
            headers=bearer(owner_tokens),
            json={"name": "M2 Project", "description": None},
        ).json()
        project_id = uuid.UUID(proj["id"])

        orphan_rel = f"{project_id}/orphan.py"
        orphan_file = artifact_dir / orphan_rel
        orphan_file.parent.mkdir(parents=True)
        orphan_file.write_text("# orphan\n", encoding="utf-8")

        dispatched: list[list[uuid.UUID]] = []
        monkeypatch.setattr(
            artifact_cleanup_queue,
            "enqueue_artifact_cleanup",
            lambda ids: dispatched.append(list(ids)),
        )

        # Non-owner gets 404 on orphan cleanup
        assert (
            api.client.post(
                f"/api/v1/projects/{project_id}/audit/cleanup-orphans",
                headers=bearer(other_tokens),
            ).status_code
            == 404
        )

        # dry_run=true is strictly read-only
        dry_res = api.client.post(
            f"/api/v1/projects/{project_id}/audit/cleanup-orphans",
            params={"dry_run": "true"},
            headers=bearer(owner_tokens),
        )
        assert dry_res.status_code == 200
        dry_body = dry_res.json()
        assert dry_body["dry_run"] is True
        assert dry_body["deleted_count"] == 0
        assert dry_body["queued_count"] == 0
        assert dry_body["orphan_files"] == [orphan_rel]
        assert dispatched == []
        assert orphan_file.exists()

        with Session(engine) as db:
            assert list(db.scalars(select(ArtifactCleanupOutbox))) == []
            assert (
                list(
                    db.scalars(
                        select(AuditEvent).where(AuditEvent.action == "system.artifact_cleanup")
                    )
                )
                == []
            )

    def test_api_outbox_broker_outage_then_worker_and_sweep_execution(
        self, api: Api, engine: Engine, tmp_path: Path, monkeypatch: Any
    ) -> None:
        artifact_dir = tmp_path / "artifacts"
        artifact_dir.mkdir(parents=True)
        _override_artifact_dir(artifact_dir)

        tokens = api.register_and_login("m2-broker@example.com")
        proj = api.client.post(
            "/api/v1/projects",
            headers=bearer(tokens),
            json={"name": "M2 Broker Outage", "description": None},
        ).json()
        project_id = uuid.UUID(proj["id"])

        run_rel = f"{project_id}/job-1/run.py"
        run_file = artifact_dir / run_rel
        run_file.parent.mkdir(parents=True)
        run_file.write_text("def test_run(): assert True\n", encoding="utf-8")

        orphan_rel = f"{project_id}/orphan-2.py"
        orphan_file = artifact_dir / orphan_rel
        orphan_file.write_text("# orphan 2\n", encoding="utf-8")

        with Session(engine) as db:
            owner_id = uuid.UUID(
                str(
                    db.scalar(
                        text("SELECT owner_id FROM projects WHERE id = :pid"),
                        {"pid": project_id.hex},
                    )
                )
            )
            run = ReportingService(db, artifact_dir=str(artifact_dir)).record_run_result(
                owner_id,
                project_id,
                ReportRunCreateInput(
                    source_sha256="a" * 64,
                    suite_name="M2Run",
                    provider="groq",
                    model="llama-3.3-70b-versatile",
                    strategy="L1",
                    status="COMPLETED",
                    artifact_relpath=run_rel,
                    artifact_sha256=hashlib.sha256(run_file.read_bytes()).hexdigest(),
                ),
            )
            run_id = run.id

        # Simulate Redis broker outage during both API calls
        def fail_broker(_: list[uuid.UUID]) -> None:
            raise OperationalError("broker down")

        monkeypatch.setattr(artifact_cleanup_queue, "enqueue_artifact_cleanup", fail_broker)

        del_res = api.client.delete(
            f"/api/v1/projects/{project_id}/reports/runs/{run_id}",
            headers=bearer(tokens),
        )
        assert del_res.status_code == 200
        assert del_res.json()["total_runs"] == 0
        assert run_file.exists()

        cleanup_res = api.client.post(
            f"/api/v1/projects/{project_id}/audit/cleanup-orphans",
            params={"dry_run": "false"},
            headers=bearer(tokens),
        )
        assert cleanup_res.status_code == 200
        assert cleanup_res.json()["deleted_count"] == 0
        assert cleanup_res.json()["queued_count"] == 1
        assert orphan_file.exists()

        # Repeated orphan cleanup while PENDING deduplicates active rows
        cleanup_res_dup = api.client.post(
            f"/api/v1/projects/{project_id}/audit/cleanup-orphans",
            params={"dry_run": "false"},
            headers=bearer(tokens),
        )
        assert cleanup_res_dup.status_code == 200
        assert cleanup_res_dup.json()["queued_count"] == 0

        with Session(engine) as db:
            rows = list(db.scalars(select(ArtifactCleanupOutbox)))
            assert len(rows) == 2
            assert {r.status for r in rows} == {ArtifactCleanupStatus.PENDING.value}
            assert {r.reason for r in rows} == {"run_deleted", "orphan_cleanup"}

        # Beat sweep recovers all PENDING rows once worker runs
        monkeypatch.setattr(tasks, "SessionLocal", lambda: Session(engine))
        monkeypatch.setattr(
            tasks, "_worker_settings", lambda: Settings(artifact_dir=str(artifact_dir))
        )
        sweep = tasks.sweep_artifact_cleanup.run()
        assert sweep["completed"] == 2
        assert not run_file.exists()
        assert not orphan_file.exists()

        with Session(engine) as db:
            rows = list(db.scalars(select(ArtifactCleanupOutbox)))
            assert {r.status for r in rows} == {ArtifactCleanupStatus.COMPLETED.value}
