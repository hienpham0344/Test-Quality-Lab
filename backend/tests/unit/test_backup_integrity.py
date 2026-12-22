"""Unit tests for IntegrityService, orphan artifact cleanup, and BackupService export/restore."""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.exceptions import AppError, ErrorCode
from app.core.security import CredentialVault
from app.core.srs_contracts import DispatchState, PromptOrigin, SourceOrigin
from app.infrastructure.llm import GenerationParameters, ProviderId
from app.modules.ai_config.schemas import ProviderCredentialInput
from app.modules.ai_config.service import AIConfigService
from app.modules.audit.backup import BackupService, _safe_csv
from app.modules.audit.cleanup import ArtifactCleanupWorker
from app.modules.audit.integrity import IntegrityService
from app.modules.audit.models import ArtifactCleanupOutbox, ArtifactCleanupStatus, AuditEvent
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.datasets.service import DatasetService
from app.modules.datasets.service import _snapshot_hash as compute_dataset_sha256
from app.modules.evaluation.models import AssertionReview, MetricRecord
from app.modules.execution.models import Execution
from app.modules.experiments.frozen import compute_snapshot_hash, target_key_from_row
from app.modules.experiments.models import Experiment, ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.experiments.schemas import (
    ExperimentConfigInput,
    ExperimentCreateInput,
    ModelTargetInput,
)
from app.modules.experiments.service import ExperimentService
from app.modules.generation.models import GenerationAttempt, GenerationJob, GenerationRun
from app.modules.generation.service import GenerationExecutionService
from app.modules.projects.service import ProjectService
from app.modules.prompts.models import PromptStatus, PromptTemplate, PromptVersion, StrategyCode
from app.modules.prompts.renderer import compute_template_sha256, extract_template_variables
from app.modules.prompts.service import PromptRegistryService
from app.modules.reporting.schemas import ReportRunCreateInput
from app.modules.reporting.service import ReportingService
from app.modules.sources.service import SourceService

_TEST_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"test_module": {"type": "string"}},
    "required": ["test_module"],
}
_TEST_SCHEMA_VERSION = "pytest-module/v1"


def _make_vault() -> CredentialVault:
    key = Fernet.generate_key().decode("ascii")
    return CredentialVault(f"k1:{key}")


def _seed_full_project(db: Session, owner_id: uuid.UUID, artifact_dir: Path) -> dict[str, Any]:
    projects = ProjectService(db)
    project = projects.create(
        owner_id,
        "Integrity & Backup Lab",
        "Initial description with token gsk_abcdefghijklmnop123456",
    )
    projects.patch(
        owner_id,
        project.id,
        {"description": "Updated description Authorization: Bearer superSecretJwt987654321"},
    )

    vault = _make_vault()
    ai_svc = AIConfigService(db, vault)
    ai_svc.upsert_credential(
        owner_id,
        project.id,
        "groq",
        ProviderCredentialInput(
            api_key=SecretStr("gsk_realProviderSecretKey999999999"),
            default_model="llama-3.3-70b-versatile",
            default_params=GenerationParameters(),
        ),
    )

    src_svc = SourceService(db)
    src_ver = src_svc.create(
        owner_id,
        project.id,
        b"def clamp(x: int, lo: int, hi: int) -> int:\n    return max(lo, min(x, hi))\n"
        b"def by_length(xs):\n    return sorted(xs, key=len)\n",
    )
    assert src_ver is not None

    ds_svc = DatasetService(db)
    ds_ver = ds_svc.create(
        owner_id,
        project.id,
        [
            {
                "row_number": 2,
                "task_id": "T-1",
                "function_name": "clamp",
                "input_data": '{"x": 5, "lo": 0, "hi": 10}',
                "expected_output": "5",
            }
        ],
    )
    assert ds_ver is not None
    ds_linked = ds_svc.link_reference(owner_id, project.id, ds_ver.dataset_id, src_ver.source_id, 1)
    assert ds_linked is not None
    ds_selected = ds_svc.select(owner_id, project.id, ds_ver.dataset_id, [2])
    assert ds_selected is not None

    prompt_svc = PromptRegistryService(db)
    prompt_svc.ensure_default_strategies(project.id)
    tpl = db.scalar(
        select(PromptTemplate).where(
            PromptTemplate.project_id == project.id,
            PromptTemplate.strategy == StrategyCode.L1.value,
        )
    )
    assert tpl is not None
    now = utcnow()
    sys_tpl = "Test template note (non-official TBD-04 example)."
    usr_tpl = "Write unit tests for {function_name}:\n{function_code}\nCases: {csv_cases}"
    pv = PromptVersion(
        id=uuid.uuid4(),
        template_id=tpl.id,
        strategy=StrategyCode.L1.value,
        version=1,
        status=PromptStatus.APPROVED.value,
        origin=PromptOrigin.USER_CUSTOM.value,
        output_schema=copy.deepcopy(_TEST_OUTPUT_SCHEMA),
        schema_version=_TEST_SCHEMA_VERSION,
        system_template=sys_tpl,
        user_template=usr_tpl,
        required_variables=extract_template_variables(sys_tpl, usr_tpl),
        sha256=compute_template_sha256(StrategyCode.L1.value, sys_tpl, usr_tpl),
        notes="Reviewer note sk-abcdefghijklmnop123456",
        created_by=owner_id,
        approved_at=now,
        created_at=now,
    )
    tpl.current_version = 1
    tpl.approved_version = 1
    tpl.updated_at = now
    db.add(pv)
    db.commit()

    exp_svc = ExperimentService(db)
    exp = exp_svc.create(
        owner_id,
        project.id,
        ExperimentCreateInput(
            name="Clamp Benchmark",
            description="Experiment note AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz1234",
            config=ExperimentConfigInput(
                source_id=src_ver.source_id,
                source_revision=src_ver.revision,
                function_names=["clamp"],
                dataset_id=ds_selected.dataset_id,
                dataset_revision=ds_selected.revision,
                selected_rows=[2],
                models=[ModelTargetInput(provider=ProviderId.GROQ, model="llama-3.3-70b-versatile")],
                strategies=[StrategyCode.L1],
                parameters=GenerationParameters(),
                repeats=1,
            ),
        ),
    )
    snap = exp_svc.freeze_snapshot(owner_id, project.id, exp.id)

    artifact_bytes = b"def test_clamp():\n    assert clamp(5, 0, 10) == 5\n"
    artifact_sha = hashlib.sha256(artifact_bytes).hexdigest()
    relpath = f"{project.id}/runs/run-valid.py"
    artifact_file = artifact_dir / relpath
    artifact_file.parent.mkdir(parents=True, exist_ok=True)
    artifact_file.write_bytes(artifact_bytes)

    reporting = ReportingService(db, artifact_dir=str(artifact_dir))
    run_record = reporting.record_run_result(
        owner_id,
        project.id,
        ReportRunCreateInput(
            snapshot_id=snap.id,
            snapshot_sha256=snap.snapshot_sha256,
            source_id=src_ver.source_id,
            source_name="clamp.py",
            source_sha256=src_ver.sha256,
            dataset_id=ds_selected.dataset_id,
            dataset_name="clamp_cases.csv",
            dataset_sha256=ds_selected.sha256,
            suite_name="Clamp Suite #1",
            function_name="clamp",
            provider="groq",
            model="llama-3.3-70b-versatile",
            strategy="L1",
            prompt_version=pv.version,
            prompt_sha256=pv.sha256,
            repeat_index=1,
            status="COMPLETED",
            duration_ms=420,
            total_cases=1,
            completed_cases=1,
            passed_cases=1,
            failed_cases=0,
            timeout_cases=0,
            syntax_validity_state="MEASURED",
            syntax_validity_value=100.0,
            line_coverage_state="MEASURED",
            line_coverage_value=0.0,
            mutation_score_state="N/A",
            mutation_score_value=None,
            assertion_quality_state="MEASURED",
            assertion_quality_value=100.0,
            artifact_relpath=relpath,
            artifact_sha256=artifact_sha,
        ),
    )

    return {
        "project": project,
        "source_version": src_ver,
        "dataset_version": ds_selected,
        "prompt_version": pv,
        "snapshot": snap,
        "run_record": run_record,
        "artifact_file": artifact_file,
    }


class TestIntegrityService:
    def test_verify_project_integrity_detects_clean_and_tampered_records(
        self, db: Session, auth: Any, tmp_path: Path
    ) -> None:
        user = auth.register_verified("owner@example.com")
        other = auth.register_verified("stranger@example.com")
        artifact_dir = tmp_path / "artifacts"
        seeded = _seed_full_project(db, user.id, artifact_dir)
        project_id = seeded["project"].id

        integrity = IntegrityService(db)
        with pytest.raises(AppError) as denied:
            integrity.verify_project_integrity(other.id, project_id, str(artifact_dir))
        assert denied.value.code == ErrorCode.NOT_FOUND

        clean = integrity.verify_project_integrity(user.id, project_id, str(artifact_dir))
        assert clean.ok is True
        assert clean.checked_records >= 4
        assert clean.checked_artifacts == 1
        assert clean.violations == []

        # Tamper on-disk artifact content
        seeded["artifact_file"].write_bytes(b"def test_clamp():\n    assert False\n")
        tampered_art = integrity.verify_project_integrity(user.id, project_id, str(artifact_dir))
        assert tampered_art.ok is False
        assert any(v["kind"] == "artifact_hash_mismatch" for v in tampered_art.violations)

        # Restore file, then tamper SourceVersion, DatasetVersion, PromptVersion, ExperimentSnapshot via SQL
        seeded["artifact_file"].write_bytes(b"def test_clamp():\n    assert clamp(5, 0, 10) == 5\n")
        db.execute(
            text("UPDATE source_versions SET code = :code WHERE id = :id"),
            {"code": "def clamp(x): return 0\n", "id": seeded["source_version"].id.hex},
        )
        db.execute(
            text("UPDATE dataset_versions SET sha256 = :sha WHERE id = :id"),
            {"sha": "0" * 64, "id": seeded["dataset_version"].id.hex},
        )
        db.execute(
            text("UPDATE prompt_versions SET user_template = :tpl WHERE id = :id"),
            {"tpl": "Tampered {function_name}", "id": seeded["prompt_version"].id.hex},
        )
        db.execute(
            text("UPDATE experiment_snapshots SET frozen_code = :code WHERE id = :id"),
            {"code": "def tampered(): pass\n", "id": seeded["snapshot"].id.hex},
        )
        db.commit()
        db.expire_all()

        multi_tampered = integrity.verify_project_integrity(user.id, project_id, str(artifact_dir))
        assert multi_tampered.ok is False
        entities = {v["entity"] for v in multi_tampered.violations}
        assert {
            "source_version",
            "dataset_version",
            "prompt_version",
            "experiment_snapshot",
        } <= entities

    def test_cleanup_orphan_artifacts_supports_dry_run_and_blocks_symlinks(
        self, db: Session, auth: Any, tmp_path: Path
    ) -> None:
        user = auth.register_verified("cleanup@example.com")
        artifact_dir = tmp_path / "artifacts"
        seeded = _seed_full_project(db, user.id, artifact_dir)
        project_id = seeded["project"].id

        orphan = artifact_dir / str(project_id) / "runs" / "orphan-stale.py"
        orphan.write_text("# stale orphan\n", encoding="utf-8")

        integrity = IntegrityService(db, enqueue_cleanup_fn=None)
        preview = integrity.cleanup_orphan_artifacts(
            user.id, project_id, str(artifact_dir), dry_run=True
        )
        assert preview.dry_run is True
        assert preview.deleted_count == 0
        assert preview.queued_count == 0
        assert len(preview.orphan_files) == 1
        assert orphan.exists()
        assert seeded["artifact_file"].exists()

        executed = integrity.cleanup_orphan_artifacts(
            user.id, project_id, str(artifact_dir), dry_run=False
        )
        assert executed.dry_run is False
        assert executed.deleted_count == 0
        assert executed.queued_count == 1
        assert orphan.exists()

        outbox_rows = list(db.scalars(select(ArtifactCleanupOutbox)))
        assert len(outbox_rows) == 1
        assert outbox_rows[0].status == ArtifactCleanupStatus.PENDING.value

        worker_counts = ArtifactCleanupWorker(db, artifact_dir=artifact_dir).sweep_and_process()
        assert worker_counts["completed"] == 1
        assert not orphan.exists()
        assert seeded["artifact_file"].exists()

        events = list(
            db.scalars(select(AuditEvent).where(AuditEvent.action == "system.artifact_cleanup"))
        )
        assert len(events) == 1

        # Symlink inside project artifact dir must fail closed with ACCESS_DENIED
        outside = tmp_path / "outside_important.txt"
        outside.write_text("important", encoding="utf-8")
        bad_link = artifact_dir / str(project_id) / "runs" / "evil_symlink.py"
        bad_link.symlink_to(outside)

        with pytest.raises(AppError) as sym_exc:
            integrity.cleanup_orphan_artifacts(
                user.id, project_id, str(artifact_dir), dry_run=False
            )
        assert sym_exc.value.code == ErrorCode.ACCESS_DENIED
        assert outside.exists()


class TestBackupService:
    @pytest.mark.parametrize("field", [
        "access_token", "refresh_token", "auth_token", "id_token", "api_key", "secret",
        "password", "authorization", "credential", "private_key", "client_secret", "bearer",
    ])
    def test_omit_original_csv_with_sensitive_unmapped_header(self, field):
        assert _safe_csv(f'function_name;"{field}"\nf;synthetic\n'.encode()) is None
        assert _safe_csv(b"function_name,task_id\nf,42\n") == "function_name,task_id\nf,42\n"

    def test_unmapped_token_is_absent_from_export(self, db, auth, tmp_path):
        owner = auth.register_verified("unmapped@example.com").id
        project = ProjectService(db).create(owner, "CSV backup", None)
        raw = b"function_name,access_token\nf,synthetic-private-value\n"
        DatasetService(db).import_csv(owner, project.id, raw, {"function_name": "function_name"})
        bundle = BackupService(db).export_project_backup(owner, project.id, str(tmp_path))
        assert "synthetic-private-value" not in json.dumps(bundle)
        assert bundle["datasets"][0]["original_csv"] is None
        assert bundle["datasets"][0]["original_sha256"] == hashlib.sha256(raw).hexdigest()

    def test_restore_keeps_python_key_argument_and_frozen_csv_prompt(self, db, auth, tmp_path):
        owner = auth.register_verified("csv-prompt@example.com").id
        seeded = _seed_full_project(db, owner, tmp_path)
        project_id = seeded["project"].id
        original = seeded["snapshot"]
        worker = GenerationExecutionService(db)
        backup = BackupService(db)

        def plan_for(snap):
            return db.scalar(select(ExperimentSnapshotRun).where(ExperimentSnapshotRun.snapshot_id == snap.id))

        plan = plan_for(original)
        expected = worker._render_frozen_prompt(original, plan)
        assert str(original.dataset_id) in expected[1]
        for _ in range(2):
            bundle = backup.export_project_backup(owner, project_id, str(tmp_path))
            assert "sorted(xs, key=len)" in bundle["sources"][0]["versions"][0]["code"]
            project_id = backup.restore_project_backup(owner, bundle).project_id
            snap = db.scalar(select(ExperimentSnapshot).where(ExperimentSnapshot.project_id == project_id))
            assert snap.dataset_id != original.dataset_id
            assert snap.frozen_rows == original.frozen_rows
            assert snap.frozen_code == original.frozen_code
            assert plan_for(snap).rendered_prompt_sha256 == plan.rendered_prompt_sha256
            assert worker._render_frozen_prompt(snap, plan_for(snap)) == expected

    def test_export_omits_credentials_redacts_secrets_and_verifies_restore_hashes(
        self, db: Session, auth: Any, tmp_path: Path
    ) -> None:
        user = auth.register_verified("backup-owner@example.com")
        artifact_dir = tmp_path / "artifacts"
        seeded = _seed_full_project(db, user.id, artifact_dir)
        project_id = seeded["project"].id

        backup_svc = BackupService(db)
        bundle = backup_svc.export_project_backup(user.id, project_id, str(artifact_dir))

        assert bundle["schema_version"] == "1.0"
        assert set(bundle.keys()) >= {
            "schema_version",
            "project",
            "project_history",
            "sources",
            "datasets",
            "prompts",
            "experiments",
            "snapshots",
            "artifact_checksums",
            "bundle_sha256",
        }
        assert "provider_credentials" not in bundle

        serialized = json.dumps(bundle)
        assert "gsk_realProviderSecretKey999999999" not in serialized
        assert "gsk_abcdefghijklmnop123456" not in serialized
        assert "superSecretJwt987654321" not in serialized
        assert "sk-abcdefghijklmnop123456" not in serialized
        assert "AIzaSyAbCdEfGhIjKlMnOpQrStUvWxYz1234" not in serialized
        assert "encrypted_secret" not in serialized
        assert "[REDACTED]" in serialized

        # 1. Tamper bundle_sha256 -> 422 INPUT_INVALID
        bad_bundle_hash = copy.deepcopy(bundle)
        bad_bundle_hash["bundle_sha256"] = "f" * 64
        with pytest.raises(AppError) as err1:
            backup_svc.restore_project_backup(user.id, bad_bundle_hash)
        assert err1.value.code == ErrorCode.INPUT_INVALID

        # 2. Tamper embedded source code AND recompute outer bundle_sha256 -> still 422 INPUT_INVALID!
        bad_source = copy.deepcopy(bundle)
        bad_source["sources"][0]["versions"][0]["code"] = "def clamp(x: int) -> int:\n    return -999\n"
        payload_no_sha = {k: v for k, v in bad_source.items() if k != "bundle_sha256"}
        bad_source["bundle_sha256"] = hashlib.sha256(
            json.dumps(payload_no_sha, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        with pytest.raises(AppError) as err2:
            backup_svc.restore_project_backup(user.id, bad_source)
        assert err2.value.code == ErrorCode.INPUT_INVALID

        # 3. Tamper embedded prompt user_template AND recompute outer bundle_sha256 -> still 422 INPUT_INVALID!
        bad_prompt = copy.deepcopy(bundle)
        bad_prompt["prompts"][0]["versions"][0]["user_template"] = "Injected template {function_name}"
        payload_no_sha2 = {k: v for k, v in bad_prompt.items() if k != "bundle_sha256"}
        bad_prompt["bundle_sha256"] = hashlib.sha256(
            json.dumps(payload_no_sha2, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        with pytest.raises(AppError) as err3:
            backup_svc.restore_project_backup(user.id, bad_prompt)
        assert err3.value.code == ErrorCode.INPUT_INVALID

        # 4. Valid restore into a new owned project in the same database
        restored = backup_svc.restore_project_backup(user.id, bundle)
        assert restored.project_id != project_id
        assert restored.restored_sources == 1
        assert restored.restored_datasets == 1
        assert restored.restored_prompts >= 1
        assert restored.restored_experiments == 1
        assert restored.restored_snapshots == 1

        # Restored project passes full integrity verification
        check = IntegrityService(db).verify_project_integrity(
            user.id, restored.project_id, str(artifact_dir)
        )
        assert check.ok is True

        actions = [
            ev.action
            for ev in db.scalars(select(AuditEvent).where(AuditEvent.user_id == user.id))
        ]
        assert "system.backup_exported" in actions
        assert "system.backup_restored" in actions

    def test_csv_only_project_export_verify_tamper_reject_and_restore_roundtrip(
        self, db: Session, auth: Any, tmp_path: Path
    ) -> None:
        user = auth.register_verified("csv-only-owner@example.com")
        artifact_dir = tmp_path / "artifacts"
        artifact_dir.mkdir(parents=True, exist_ok=True)
        now = utcnow()

        project = ProjectService(db).create(user.id, "CSV-Only Lab", "No standalone Source")

        raw_csv_bytes = b"task_id;function_name;python_source\nT1;add;def add(a, b): return a + b\n"
        orig_csv_sha = hashlib.sha256(raw_csv_bytes).hexdigest()
        py_src_1 = "def add(a: int, b: int) -> int:\n    return a + b\n"
        py_src_2 = "def mul(a: int, b: int) -> int:\n    return a * b\n"
        sha_1 = hashlib.sha256(py_src_1.encode("utf-8")).hexdigest()
        sha_2 = hashlib.sha256(py_src_2.encode("utf-8")).hexdigest()

        input_rows = [
            {
                "row_number": 2,
                "task_id": "T-1",
                "function_name": "add",
                "python_source": py_src_1,
                "input_data": '{"a": 2, "b": 3}',
                "expected_output": "5",
            },
            {
                "row_number": 3,
                "task_id": "T-2",
                "function_name": "mul",
                "python_source": py_src_2,
                "input_data": '{"a": 4, "b": 5}',
                "expected_output": "20",
            },
        ]
        frozen_rows = [
            {
                **input_rows[0],
                "status": "valid",
                "source_sha256": sha_1,
            },
            {
                **input_rows[1],
                "status": "valid",
                "source_sha256": sha_2,
            },
        ]
        selected_rows = [2, 3]
        ds_sha = compute_dataset_sha256(input_rows, selected_rows, None, None)

        dataset = Dataset(
            id=uuid.uuid4(),
            project_id=project.id,
            original_csv=raw_csv_bytes,
            original_sha256=orig_csv_sha,
            current_revision=1,
            created_at=now,
            updated_at=now,
        )
        db.add(dataset)
        db.flush()

        dataset_ver = DatasetVersion(
            id=uuid.uuid4(),
            dataset_id=dataset.id,
            revision=1,
            sha256=ds_sha,
            mapping={"task_id": "task_id", "function_name": "function_name", "python_source": "python_source"},
            delimiter=";",
            schema_version="csv-import/v1.2",
            input_rows=input_rows,
            rows=frozen_rows,
            selected_rows=selected_rows,
            reference_source_id=None,
            reference_revision=None,
            created_at=now,
        )
        db.add(dataset_ver)

        PromptRegistryService(db).ensure_default_strategies(project.id)
        tpl = db.scalar(
            select(PromptTemplate).where(
                PromptTemplate.project_id == project.id,
                PromptTemplate.strategy == StrategyCode.L1.value,
            )
        )
        assert tpl is not None
        usr_tpl = "Generate pytest tests for {function_name}:\n{function_code}"
        pv = PromptVersion(
            id=uuid.uuid4(),
            template_id=tpl.id,
            strategy=StrategyCode.L1.value,
            version=1,
            status=PromptStatus.APPROVED.value,
            origin=PromptOrigin.USER_CUSTOM.value,
            output_schema=copy.deepcopy(_TEST_OUTPUT_SCHEMA),
            schema_version=_TEST_SCHEMA_VERSION,
            system_template=None,
            user_template=usr_tpl,
            required_variables=extract_template_variables(None, usr_tpl),
            sha256=compute_template_sha256(StrategyCode.L1.value, None, usr_tpl),
            notes="CSV_ONLY prompt",
            created_by=user.id,
            approved_at=now,
            created_at=now,
        )
        tpl.current_version = 1
        tpl.approved_version = 1
        tpl.updated_at = now
        db.add(pv)

        draft_cfg = ExperimentConfigInput(
            source_id=None,
            source_revision=None,
            function_names=["add", "mul"],
            dataset_id=dataset.id,
            dataset_revision=1,
            selected_rows=[2, 3],
            models=[ModelTargetInput(provider=ProviderId.GROQ, model="llama-3.3-70b-versatile")],
            strategies=[StrategyCode.L1],
            repeats=1,
        ).model_dump(mode="json")
        exp = Experiment(
            id=uuid.uuid4(),
            project_id=project.id,
            name="CSV_ONLY Experiment",
            description="Independent CSV mode",
            draft_config=draft_cfg,
            latest_snapshot_number=1,
            created_at=now,
            updated_at=now,
        )
        db.add(exp)
        db.flush()

        snap_id = uuid.uuid4()
        s_runs: list[ExperimentSnapshotRun] = []
        for idx, row in enumerate(frozen_rows, 1):
            t_key = target_key_from_row(row)
            r_sha = hashlib.sha256(f"rendered-{idx}".encode("utf-8")).hexdigest()
            run_hash = hashlib.sha256(f"run-hash-{idx}".encode("utf-8")).hexdigest()
            s_runs.append(
                ExperimentSnapshotRun(
                    id=uuid.uuid4(),
                    snapshot_id=snap_id,
                    ordinal=idx,
                    target_source_sha256=t_key.target_source_sha256,
                    function_name=t_key.function_name,
                    function_line=1,
                    provider="groq",
                    model="llama-3.3-70b-versatile",
                    strategy="L1",
                    prompt_version=1,
                    prompt_sha256=pv.sha256,
                    rendered_prompt_sha256=r_sha,
                    repeat_index=1,
                    run_hash=run_hash,
                )
            )

        snap = ExperimentSnapshot(
            id=snap_id,
            experiment_id=exp.id,
            project_id=project.id,
            snapshot_number=1,
            source_id=None,
            source_revision=None,
            source_sha256=None,
            frozen_code=None,
            frozen_functions=[],
            dataset_id=dataset.id,
            dataset_revision=1,
            dataset_sha256=ds_sha,
            frozen_rows=frozen_rows,
            frozen_selected_rows=[2, 3],
            frozen_models=[{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
            frozen_parameters=GenerationParameters().model_dump(mode="json"),
            frozen_prompts={"L1": {"template_id": str(tpl.id), "version": 1, "sha256": pv.sha256}},
            repeats=1,
            run_count=len(s_runs),
            snapshot_sha256="0" * 64,
            created_at=now,
        )
        snap.snapshot_sha256 = compute_snapshot_hash(snap, s_runs)
        db.add(snap)
        db.flush()
        db.add_all(s_runs)
        db.flush()

        # Add GenerationJob -> GenerationRun -> GenerationAttempt -> Execution -> MetricRecords -> AssertionReview
        gen_job = GenerationJob(
            id=uuid.uuid4(),
            project_id=project.id,
            snapshot_id=snap.id,
            request_id="req-csv-only-1",
            status="COMPLETED",
            created_at=now,
            updated_at=now,
        )
        db.add(gen_job)
        db.flush()

        parsed_code = "def test_add():\n    assert add(2, 3) == 5\n"
        parsed_sha = hashlib.sha256(parsed_code.encode("utf-8")).hexdigest()
        gen_run = GenerationRun(
            id=uuid.uuid4(),
            job_id=gen_job.id,
            project_id=project.id,
            snapshot_id=snap.id,
            snapshot_run_id=s_runs[0].id,
            ordinal=1,
            function_name="add",
            provider="groq",
            model="llama-3.3-70b-versatile",
            strategy="L1",
            repeat_index=1,
            status="COMPLETED",
            attempt_count=1,
            generated_code=parsed_code,
            parsed_code=parsed_code,
            artifact_relpath=None,
            artifact_sha256=parsed_sha,
            created_at=now,
            updated_at=now,
        )
        db.add(gen_run)
        db.flush()

        gen_attempt = GenerationAttempt(
            id=uuid.uuid4(),
            run_id=gen_run.id,
            attempt_no=1,
            dispatch_state=DispatchState.SENT.value,
            created_at=now,
            dispatched_at=now,
            response_received_at=now,
            finished_at=now,
            rendered_prompt_redacted={"user": "Generate pytest tests for add"},
            rendered_prompt_sha256=s_runs[0].rendered_prompt_sha256,
            artifact_sha256=parsed_sha,
        )
        db.add(gen_attempt)

        execution = Execution(
            id=uuid.uuid4(),
            project_id=project.id,
            generation_run_id=gen_run.id,
            suite_name="CSV-Only Suite",
            source_id=None,
            source_revision=None,
            source_sha256=sha_1,
            dataset_id=dataset.id,
            dataset_revision=1,
            dataset_sha256=ds_sha,
            artifact_sha256=parsed_sha,
            status="BLOCKED",
            total_cases=1,
            passed_cases=0,
            failed_cases=0,
            error_cases=0,
            skipped_cases=0,
            timeout_cases=0,
            cases=[],
            logs=[{"stream": "system", "level": "SECURITY", "message": "Sandbox disabled"}],
            oracle={"mode": "csv"},
            sandbox_policy={"network": "none"},
            completed_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(execution)
        db.flush()

        metric_zero = MetricRecord(
            id=uuid.uuid4(),
            project_id=project.id,
            snapshot_id=snap.id,
            run_id=gen_run.id,
            execution_id=execution.id,
            evaluation_key="eval-batch-csv-1",
            metric_name="line_coverage",
            state="MEASURED",
            numeric_value=0.0,
            numerator=0,
            denominator=4,
            source_sha256=sha_1,
            details={"unit": "percent"},
            provenance={"tool": "coverage.py"},
            evaluated_at=now,
        )
        metric_na = MetricRecord(
            id=uuid.uuid4(),
            project_id=project.id,
            snapshot_id=snap.id,
            run_id=gen_run.id,
            execution_id=None,
            evaluation_key="eval-batch-csv-1",
            metric_name="mutation_score",
            state="N/A",
            numeric_value=None,
            reason="Sandbox execution disabled",
            source_sha256=None,
            details={"unit": "percent"},
            provenance=None,
            evaluated_at=now,
        )
        review = AssertionReview(
            id=uuid.uuid4(),
            project_id=project.id,
            run_id=gen_run.id,
            assertion_id="assert-1",
            rubric_label="EFFECTIVE",
            notes="Exact equality check",
            reviewer_id=user.id,
            created_at=now,
            updated_at=now,
        )
        db.add_all([metric_zero, metric_na, review])
        db.commit()

        # 1. IntegrityService passes cleanly on CSV_ONLY project
        integrity = IntegrityService(db)
        report = integrity.verify_project_integrity(user.id, project.id, str(artifact_dir))
        assert report.ok is True
        assert report.violations == []

        # 2. Export CSV_ONLY project backup
        backup_svc = BackupService(db)
        bundle = backup_svc.export_project_backup(user.id, project.id, str(artifact_dir))

        assert bundle["sources"] == []
        assert bundle["datasets"][0]["original_sha256"] == orig_csv_sha
        assert bundle["datasets"][0]["versions"][0]["reference_source_id"] is None
        assert bundle["datasets"][0]["versions"][0]["delimiter"] == ";"
        assert bundle["datasets"][0]["versions"][0]["schema_version"] == "csv-import/v1.2"
        assert bundle["experiments"][0]["input_mode"] == "CSV_ONLY"
        assert bundle["experiments"][0]["draft_config"]["source_id"] is None
        exported_snap = bundle["snapshots"][0]
        assert exported_snap["input_mode"] == "CSV_ONLY"
        assert exported_snap["source_id"] is None
        assert exported_snap["source_revision"] is None
        assert exported_snap["source_sha256"] is None
        assert exported_snap["frozen_code"] is None
        assert [r["target_source_sha256"] for r in exported_snap["runs"]] == [sha_1, sha_2]
        assert len(bundle["generation_jobs"]) == 1
        assert len(bundle["generation_jobs"][0]["runs"][0]["attempts"]) == 1
        assert len(bundle["executions"]) == 1
        assert bundle["executions"][0]["source_id"] is None
        assert len(bundle["metric_records"]) == 2

        def _rehash(candidate: dict[str, Any]) -> dict[str, Any]:
            no_sha = {k: v for k, v in candidate.items() if k != "bundle_sha256"}
            candidate["bundle_sha256"] = hashlib.sha256(
                json.dumps(no_sha, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
                    "utf-8"
                )
            ).hexdigest()
            return candidate

        # 3a. Tamper CSV_ONLY frozen_rows python_source -> 422 INPUT_INVALID
        tampered_row = copy.deepcopy(bundle)
        tampered_row["snapshots"][0]["frozen_rows"][0]["python_source"] = (
            "def add(a: int, b: int) -> int:\n    return a - b\n"
        )
        with pytest.raises(AppError) as exc_row:
            backup_svc.restore_project_backup(user.id, _rehash(tampered_row))
        assert exc_row.value.code == ErrorCode.INPUT_INVALID

        # 3b. Tamper snapshot run target_source_sha256 -> 422 INPUT_INVALID
        tampered_target = copy.deepcopy(bundle)
        tampered_target["snapshots"][0]["runs"][0]["target_source_sha256"] = sha_2
        with pytest.raises(AppError) as exc_target:
            backup_svc.restore_project_backup(user.id, _rehash(tampered_target))
        assert exc_target.value.code == ErrorCode.INPUT_INVALID

        # 3c. Malformed string "None" in nullable UUID field -> 422 INPUT_INVALID (never ValueError)
        bad_uuid_str = copy.deepcopy(bundle)
        bad_uuid_str["snapshots"][0]["source_id"] = "None"
        with pytest.raises(AppError) as exc_uuid:
            backup_svc.restore_project_backup(user.id, _rehash(bad_uuid_str))
        assert exc_uuid.value.code == ErrorCode.INPUT_INVALID

        # 3d. Strip output_schema from APPROVED USER_CUSTOM PromptVersion -> 422 INPUT_INVALID
        bad_approved_prompt = copy.deepcopy(bundle)
        for p_tpl in bad_approved_prompt["prompts"]:
            for p_ver in p_tpl["versions"]:
                if p_ver["status"] == "APPROVED":
                    p_ver["output_schema"] = None
        with pytest.raises(AppError) as exc_prompt:
            backup_svc.restore_project_backup(user.id, _rehash(bad_approved_prompt))
        assert exc_prompt.value.code == ErrorCode.INPUT_INVALID

        # 4. Full restore round-trip into new owned project
        restored = backup_svc.restore_project_backup(user.id, bundle)
        assert restored.project_id != project.id
        assert restored.restored_sources == 0
        assert restored.restored_datasets == 1
        assert restored.restored_experiments == 1
        assert restored.restored_snapshots == 1

        restored_check = integrity.verify_project_integrity(
            user.id, restored.project_id, str(artifact_dir)
        )
        assert restored_check.ok is True
        assert restored_check.violations == []

        restored_snap = db.scalar(
            select(ExperimentSnapshot).where(ExperimentSnapshot.project_id == restored.project_id)
        )
        assert restored_snap is not None
        assert restored_snap.input_mode == "CSV_ONLY"
        assert restored_snap.source_id is None
        assert restored_snap.source_revision is None
        assert restored_snap.source_sha256 is None
        assert restored_snap.frozen_code is None

        restored_exp = db.scalar(
            select(Experiment).where(Experiment.project_id == restored.project_id)
        )
        assert restored_exp is not None
        assert ExperimentConfigInput.model_validate(restored_exp.draft_config).input_mode == "CSV_ONLY"

        restored_metrics = list(
            db.scalars(
                select(MetricRecord)
                .where(MetricRecord.project_id == restored.project_id)
                .order_by(MetricRecord.metric_name.asc())
            )
        )
        assert len(restored_metrics) == 2
        by_name = {m.metric_name: m for m in restored_metrics}
        assert by_name["line_coverage"].state == "MEASURED"
        assert by_name["line_coverage"].numeric_value == 0.0
        assert by_name["line_coverage"].execution_id is not None
        assert by_name["line_coverage"].details.get("unit") == "percent"
        assert by_name["mutation_score"].state == "N/A"
        assert by_name["mutation_score"].numeric_value is None

        restored_exec = db.scalar(
            select(Execution).where(Execution.project_id == restored.project_id)
        )
        assert restored_exec is not None
        assert restored_exec.source_id is None
        assert restored_exec.id == by_name["line_coverage"].execution_id

        # 5. Direct SQL tamper on CSV_ONLY frozen_rows is caught by IntegrityService
        tampered_rows_sql = copy.deepcopy(frozen_rows)
        tampered_rows_sql[0]["python_source"] = "def add(a, b): return 999\n"
        db.execute(
            text("UPDATE experiment_snapshots SET frozen_rows = :rows WHERE id = :id"),
            {"rows": json.dumps(tampered_rows_sql), "id": restored_snap.id.hex},
        )
        db.commit()
        db.expire_all()
        tampered_report = integrity.verify_project_integrity(
            user.id, restored.project_id, str(artifact_dir)
        )
        assert tampered_report.ok is False
        assert any(v["entity"] == "experiment_snapshot" for v in tampered_report.violations)
        assert SourceOrigin.UNKNOWN.value == "UNKNOWN"
