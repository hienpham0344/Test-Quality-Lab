import hashlib
import importlib
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from pydantic import TypeAdapter, ValidationError

from app.core import srs_contracts as srs
from app.core.exceptions import AppError, ErrorCode
from app.modules.audit.integrity import compute_snapshot_sha256
from app.modules.auth import session_service
from app.modules.auth.models import User
from app.modules.datasets.constants import MAX_REQUEST_BYTES
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.evaluation.eligibility import MetricState
from app.modules.evaluation.models import AssertionReview, MetricName, MetricRecord
from app.modules.execution.models import Execution
from app.modules.experiments.frozen import (
    compute_snapshot_hash,
    derive_experiment_input_mode,
    frozen_target_key,
    target_key_from_row,
    verify_snapshot_hash,
)
from app.modules.experiments.models import Experiment, ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.experiments.schemas import ExperimentConfigInput
from app.modules.generation.models import (
    GenerationAttempt,
    GenerationJob,
    GenerationJobStatus,
    GenerationRun,
    GenerationRunStatus,
)
from app.modules.generation.schemas import GenerationAttemptOutput
from app.modules.projects.models import Project
from app.modules.prompts.models import PromptTemplate, PromptVersion
from app.modules.prompts.protocol import (
    TBD04_OFFICIAL_TEMPLATES_APPROVED,
    canonicalize_output_schema,
    validate_output_schema,
    validate_schema_version,
)
from app.modules.prompts.schemas import PromptVersionInput
from app.modules.reporting.schemas import ComparabilityStatus, RunMetricsOutput
from app.modules.sources.models import Source, SourceVersion

NOW = datetime(2026, 12, 18)
SHA = "a" * 64
SCHEMA = {"type": "object", "properties": {"mã": {"type": "string"}}, "required": ["mã"]}


def test_all_application_services_import():
    assert importlib.import_module("app.main").app is not None
    root = Path(__file__).parents[2]
    services = list((root / "app/modules").rglob("service.py"))
    assert services
    for path in services:
        assert importlib.import_module(".".join(path.relative_to(root).with_suffix("").parts))


def test_contracts():
    assert session_service.ACCESS_TOKEN_TTL == srs.ACCESS_TOKEN_TTL == timedelta(hours=1)
    assert session_service.REFRESH_TOKEN_TTL == srs.REFRESH_TOKEN_TTL == timedelta(days=1)
    assert MAX_REQUEST_BYTES == srs.CSV_MAX_REQUEST_BYTES == 20 * 1024**2
    assert srs.PYTHON_SOURCE_MAX_BYTES == 1024**2
    assert (srs.MAX_TARGET_FUNCTIONS, srs.MAX_PLANNED_RUNS) == (500, 1000)
    assert (srs.LOG_AUDIT_RETENTION_DAYS, srs.BACKUP_RETENTION_DAYS) == (90, 30)
    assert set(srs.DispatchState) == {"PREPARED", "SENDING", "SENT", "NOT_SENT", "UNKNOWN"}
    assert set(srs.PromptOrigin) == {"USER_CUSTOM", "LEGACY_UNKNOWN"}
    for status in (GenerationJobStatus, GenerationRunStatus):
        assert {"PAUSED", "CANCELLING"} <= set(status)
    from app.modules.evaluation.models import MetricState as ExportedState

    assert ExportedState is MetricState
    for status in ("COMPARABLE", "INCOMPARABLE", "INSUFFICIENT_EVIDENCE", "COMPATIBLE", "CAUTION"):
        assert TypeAdapter(ComparabilityStatus).validate_python(status) == status
    assert set(MetricState) == {"MEASURED", "FAILED", "N/A", "TIMEOUT"}
    canonical = {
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
    }
    assert canonical <= set(MetricName)
    assert canonical <= RunMetricsOutput.model_fields.keys()
    assert MetricName.GENERATION_SUCCESS == "generation_success"


def test_protocol_is_canonical_unicode_and_user_defined():
    assert TBD04_OFFICIAL_TEMPLATES_APPROVED is False
    assert validate_schema_version("pytest-module/v1") == "pytest-module/v1"
    assert validate_schema_version("a" * 64) == "a" * 64
    assert canonicalize_output_schema(SCHEMA) == (
        '{"properties":{"mã":{"type":"string"}},"required":["mã"],"type":"object"}'
    )
    version = PromptVersionInput(
        user_template="x", output_schema=SCHEMA, schema_version="pytest-module/v1"
    )
    assert version.origin == "USER_CUSTOM" and version.output_schema == SCHEMA
    with pytest.raises(ValidationError):
        PromptVersionInput(user_template="x", origin="LEGACY_UNKNOWN")
    with pytest.raises(ValidationError):
        PromptVersionInput(user_template="x", output_schema={})


@pytest.mark.parametrize("bad", ["", " ", "v1\n", "a b", "/", "../v1", "a" * 65, None, 3])
def test_unclean_schema_version(bad):
    with pytest.raises(ValueError):
        validate_schema_version(bad)


@pytest.mark.parametrize(
    "bad",
    [
        {},
        None,
        [],
        {"type": "string"},
        {"type": "object"},
        {"type": "object", "properties": []},
        {**SCHEMA, "required": "mã"},
        {**SCHEMA, "required": ["x", "x"]},
        {**SCHEMA, "properties": {"x": {"type": "invalid"}}},
        {**SCHEMA, "properties": {"x": {"type": ["number", "number"]}}},
        {**SCHEMA, "items": {"type": ["object", "bad"]}},
        {**SCHEMA, "allOf": []},
        {**SCHEMA, "minimum": "bad"},
        {**SCHEMA, "pattern": "["},
        {**SCHEMA, "dependentRequired": {"x": ["a", "a"]}},
        {**SCHEMA, "minLength": -1},
        {**SCHEMA, "default": float("nan")},
        {**SCHEMA, "default": object()},
        {**SCHEMA, "description": 5},
        {**SCHEMA, "default": {1: "x"}},
    ],
)
def test_invalid_output_schema(bad):
    with pytest.raises(ValueError):
        validate_output_schema(bad)


def test_input_modes_and_target_limit():
    source, dataset = uuid.uuid4(), uuid.uuid4()
    assert derive_experiment_input_mode(source, None) == "PYTHON_SOURCE"
    assert derive_experiment_input_mode(source, dataset) == "PYTHON_AND_CSV"
    assert derive_experiment_input_mode(None, dataset) == "CSV_ONLY"
    with pytest.raises(ValueError):
        derive_experiment_input_mode(None, None)
    cfg = dict(
        dataset_id=dataset,
        dataset_revision=1,
        models=[{"provider": "groq", "model": "m"}],
        strategies=["L1"],
        function_names=[f"f{i}" for i in range(500)],
    )
    assert ExperimentConfigInput(**cfg).input_mode == "CSV_ONLY"
    with pytest.raises(ValidationError):
        ExperimentConfigInput(**dict(cfg, function_names=cfg["function_names"] + ["extra"]))


def _snapshot(**values):
    defaults = dict(
        id=uuid.uuid4(),
        experiment_id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        snapshot_number=1,
        source_id=uuid.uuid4(),
        source_revision=1,
        source_sha256=SHA,
        frozen_code="pass",
        frozen_functions=[],
        frozen_models=[],
        frozen_parameters={"seed": 0},
        frozen_prompts={"L1": {"sha256": SHA}},
        repeats=1,
        run_count=1,
        snapshot_sha256=SHA,
        created_at=NOW,
    )
    return ExperimentSnapshot(**(defaults | values))


def _planned(snapshot_id, **values):
    defaults = dict(
        id=uuid.uuid4(),
        snapshot_id=snapshot_id,
        ordinal=1,
        function_name="same",
        function_line=1,
        provider="groq",
        model="m",
        strategy="L1",
        prompt_version=1,
        prompt_sha256=SHA,
        rendered_prompt_sha256=SHA,
        repeat_index=1,
        run_hash=SHA,
    )
    return ExperimentSnapshotRun(**(defaults | values))


def test_legacy_hash_matches_existing_integrity_and_detects_target_substitution():
    snapshot = _snapshot()
    run = _planned(snapshot.id)
    snapshot.snapshot_sha256 = compute_snapshot_sha256(snapshot, [run])
    assert verify_snapshot_hash(snapshot, [run])
    run.target_source_sha256 = SHA
    assert verify_snapshot_hash(snapshot, [run])
    current = compute_snapshot_hash(snapshot, [run])
    assert snapshot.snapshot_sha256 != current
    assert verify_snapshot_hash(snapshot, [run], current)
    run.model = "different"
    assert not verify_snapshot_hash(snapshot, [run], current)
    run.model = "m"
    run.target_source_sha256 = "b" * 64
    assert not verify_snapshot_hash(snapshot, [run])
    run.target_source_sha256 = SHA
    snapshot.frozen_code = "changed"
    assert not verify_snapshot_hash(snapshot, [run])


def test_csv_frozen_rows_and_distinct_targets_are_bound_to_snapshot():
    rows = [
        {"python_source": f"def same(): return {i}", "function_name": "same", "row_number": i + 1}
        for i in range(2)
    ]
    keys = [target_key_from_row(row) for row in rows]
    assert len(set(keys)) == 2
    assert keys[0] == (hashlib.sha256(rows[0]["python_source"].encode()).hexdigest(), "same")
    with pytest.raises(ValueError):
        frozen_target_key("x" * 64, "same")
    with pytest.raises(ValueError):
        target_key_from_row(dict(rows[0], source_sha256=SHA))
    snapshot = _snapshot(
        source_id=None,
        source_revision=None,
        source_sha256=None,
        frozen_code=None,
        dataset_id=uuid.uuid4(),
        dataset_revision=1,
        dataset_sha256=SHA,
        frozen_rows=rows,
        run_count=2,
    )
    runs = [
        _planned(snapshot.id, ordinal=i, target_source_sha256=key.target_source_sha256)
        for i, key in enumerate(keys, 1)
    ]
    assert snapshot.input_mode == "CSV_ONLY"
    snapshot.snapshot_sha256 = compute_snapshot_hash(snapshot, runs)
    assert verify_snapshot_hash(snapshot, list(reversed(runs)))
    with pytest.raises(ValueError):
        compute_snapshot_hash(snapshot, runs, version=1)
    runs[0].target_source_sha256 = None
    assert not verify_snapshot_hash(snapshot, runs)
    runs[0].target_source_sha256 = keys[0].target_source_sha256
    rows[0]["python_source"] += " "
    assert not verify_snapshot_hash(snapshot, runs)


def _add(db, obj):
    db.add(obj)
    db.flush()
    return obj


@pytest.fixture
def graph(db):
    assert db.scalar(sa.text("PRAGMA foreign_keys")) == 1
    owner = _add(db, User(email="unit@example.invalid", password_digest="unused"))
    times = dict(created_at=NOW, updated_at=NOW)
    project = _add(db, Project(owner_id=owner.id, name="P", **times))
    pid = project.id
    source = _add(db, Source(project_id=pid, current_revision=1, **times))
    version = _add(
        db,
        SourceVersion(
            source_id=source.id, revision=1, byte_size=4, code="pass", sha256=SHA, created_at=NOW
        ),
    )
    dataset = _add(db, Dataset(project_id=pid, current_revision=1, **times))
    data = _add(
        db,
        DatasetVersion(
            dataset_id=dataset.id,
            revision=1,
            sha256=SHA,
            input_rows=[],
            rows=[],
            selected_rows=[],
            reference_source_id=source.id,
            reference_revision=1,
            created_at=NOW,
        ),
    )
    template = _add(db, PromptTemplate(project_id=pid, strategy="L1", title="Custom", **times))
    prompt = _add(
        db,
        PromptVersion(
            template_id=template.id,
            strategy="L1",
            version=1,
            status="APPROVED",
            user_template="x",
            required_variables=[],
            sha256=SHA,
            output_schema=SCHEMA,
            schema_version="v1",
            created_at=NOW,
        ),
    )
    exp = _add(db, Experiment(project_id=pid, name="E", draft_config={}, **times))
    snapshot = _add(db, _snapshot(project_id=pid, experiment_id=exp.id, source_id=source.id))
    planned = _add(db, _planned(snapshot.id))
    job = _add(
        db,
        GenerationJob(
            project_id=pid, snapshot_id=snapshot.id, request_id="a", status="RUNNING", **times
        ),
    )
    run = _add(
        db,
        GenerationRun(
            project_id=pid,
            job_id=job.id,
            snapshot_id=snapshot.id,
            snapshot_run_id=planned.id,
            ordinal=1,
            function_name="same",
            provider="groq",
            model="m",
            strategy="L1",
            repeat_index=1,
            status="RUNNING",
            **times,
        ),
    )
    attempt = _add(db, GenerationAttempt(run_id=run.id, attempt_no=1, created_at=NOW))
    execution = _add(
        db,
        Execution(
            project_id=pid, generation_run_id=run.id, suite_name="suite", status="BLOCKED", **times
        ),
    )
    metric = _add(
        db,
        MetricRecord(
            project_id=pid,
            snapshot_id=snapshot.id,
            run_id=run.id,
            execution_id=execution.id,
            evaluation_key="batch",
            metric_name="line_coverage",
            state="MEASURED",
            numeric_value=0,
            details={},
            evaluated_at=NOW,
        ),
    )
    review = _add(
        db,
        AssertionReview(
            project_id=pid, run_id=run.id, assertion_id="a", rubric_label="WEAK", **times
        ),
    )
    return {
        type(item): item
        for item in (
            project,
            source,
            version,
            dataset,
            data,
            prompt,
            snapshot,
            planned,
            run,
            attempt,
            execution,
            metric,
            review,
        )
    }


def test_fk_on_checks_and_partial_uniqueness(db, graph):
    assert graph[PromptVersion].origin == "USER_CUSTOM" and graph[SourceVersion].origin == "UNKNOWN"
    assert graph[ExperimentSnapshotRun].target_source_sha256 == SHA
    assert (
        GenerationAttemptOutput.model_validate(graph[GenerationAttempt]).dispatch_state
        == "PREPARED"
    )
    invalid = [
        (PromptVersion, dict(origin="UNKNOWN")),
        (PromptVersion, dict(strategy="L6")),
        (PromptVersion, dict(status="DRAFT")),
        (PromptVersion, dict(origin="LEGACY_UNKNOWN")),
        (PromptVersion, dict(output_schema=None)),
        (PromptVersion, dict(schema_version=None)),
        (SourceVersion, dict(origin="bad")),
        (SourceVersion, dict(byte_size=0)),
        (SourceVersion, dict(byte_size=1048577)),
        (SourceVersion, dict(sha256="bad")),
        (SourceVersion, dict(revision=0)),
        (Dataset, dict(original_sha256="bad")),
        (DatasetVersion, dict(reference_revision=None)),
        (DatasetVersion, dict(reference_source_id=None)),
        (DatasetVersion, dict(reference_revision=2)),
        (ExperimentSnapshot, dict(source_sha256=None)),
        (
            ExperimentSnapshot,
            dict(source_id=None, source_revision=None, source_sha256=None, frozen_code=None),
        ),
        (ExperimentSnapshot, dict(dataset_id=uuid.uuid4())),
        (ExperimentSnapshot, dict(repeats=0)),
        (ExperimentSnapshot, dict(run_count=0)),
        (ExperimentSnapshot, dict(run_count=1001)),
        (ExperimentSnapshotRun, dict(target_source_sha256="bad")),
        (ExperimentSnapshotRun, dict(ordinal=0)),
        (ExperimentSnapshotRun, dict(repeat_index=0)),
        (GenerationRun, dict(attempt_count=-1)),
        (GenerationAttempt, dict(attempt_no=0)),
        (GenerationAttempt, dict(dispatch_state="BAD")),
        (GenerationAttempt, dict(artifact_sha256="x")),
        (GenerationAttempt, dict(rendered_prompt_sha256="x")),
        (Execution, dict(duration_ms=-1)),
        (MetricRecord, dict(run_id=None)),
        (MetricRecord, dict(state="invalid", numeric_value=None)),
        (MetricRecord, dict(numeric_value=None)),
        (MetricRecord, dict(state="N/A")),
        (AssertionReview, dict(run_id=None)),
    ]
    invalid.extend(
        (Execution, {f"{field}_cases": -1})
        for field in ("total", "passed", "failed", "error", "skipped", "timeout")
    )
    for model, values in invalid:
        with pytest.raises(sa.exc.IntegrityError), db.begin_nested():
            db.execute(sa.update(model.__table__).values(**values))
    for model, updates in (
        (PromptVersion, dict(version=2)),
        (ExperimentSnapshotRun, dict(ordinal=2)),
        (ExperimentSnapshotRun, dict(target_source_sha256="b" * 64)),
        (GenerationAttempt, {}),
        (MetricRecord, {}),
    ):
        table = model.__table__
        row = dict(db.execute(sa.select(table)).mappings().one())
        with pytest.raises(sa.exc.IntegrityError), db.begin_nested():
            db.execute(table.insert().values(dict(row, id=uuid.uuid4(), **updates)))
    assert db.scalar(sa.text("PRAGMA foreign_keys")) == 1


def test_legacy_singleton_inheritance_and_csv_requires_digest(db, graph):
    snap = graph[ExperimentSnapshot]
    second = _add(
        db,
        _snapshot(project_id=snap.project_id, experiment_id=snap.experiment_id, snapshot_number=2),
    )
    old_run = _add(db, _planned(second.id, ordinal=0, repeat_index=0))
    assert (old_run.ordinal, old_run.repeat_index, old_run.target_source_sha256) == (1, 1, SHA)
    csv = _add(
        db,
        _snapshot(
            project_id=snap.project_id,
            experiment_id=snap.experiment_id,
            snapshot_number=3,
            source_id=None,
            source_revision=None,
            source_sha256=None,
            frozen_code=None,
            dataset_id=graph[Dataset].id,
            dataset_revision=1,
            dataset_sha256=SHA,
        ),
    )
    with pytest.raises(sa.exc.IntegrityError), db.begin_nested():
        _add(db, _planned(csv.id))
    _add(db, _planned(csv.id, target_source_sha256="b" * 64))
    _add(db, _planned(csv.id, ordinal=2, target_source_sha256="c" * 64))


def test_version_and_finalized_batch_guards_keep_legacy_updates(db, graph):
    for model, field, value in (
        (SourceVersion, "code", "changed"),
        (DatasetVersion, "mapping", {"a": "b"}),
        (PromptVersion, "schema_version", "v2"),
        (PromptVersion, "origin", "LEGACY_UNKNOWN"),
        (PromptVersion, "output_schema", {}),
        (MetricRecord, "numeric_value", 42),
        (MetricRecord, "evaluation_key", None),
    ):
        with pytest.raises(AppError) as err, db.begin_nested():
            setattr(graph[model], field, value)
            db.flush()
        assert err.value.code == ErrorCode.SNAPSHOT_IMMUTABLE
    metric = graph[MetricRecord]
    legacy = _add(
        db,
        MetricRecord(
            project_id=metric.project_id,
            run_id=metric.run_id,
            metric_name=metric.metric_name,
            state="TIMEOUT",
            details={},
            evaluated_at=NOW,
        ),
    )
    legacy.state = "MEASURED"
    legacy.numeric_value = 0
    db.flush()
    assert legacy.numeric_value == 0


def test_foreign_key_actions_and_immutable_versions_allow_deletion(db, graph):
    db.delete(graph[SourceVersion])
    db.flush()
    data = graph[DatasetVersion]
    db.refresh(data)
    assert data.reference_source_id is None and data.reference_revision is None
    db.delete(data)
    db.delete(graph[Execution])
    db.flush()
    assert db.scalar(sa.select(sa.func.count()).select_from(MetricRecord)) == 0
    db.delete(graph[GenerationRun])
    db.flush()
    for model in (GenerationAttempt, AssertionReview, Execution, DatasetVersion):
        assert db.scalar(sa.select(sa.func.count()).select_from(model)) == 0
    assert db.execute(sa.text("PRAGMA foreign_key_check")).all() == []


def test_legacy_snapshot_metric_write_does_not_reference_a_nonexistent_run(db, graph):
    snap = graph[ExperimentSnapshot]
    aggregate = _add(
        db,
        MetricRecord(
            project_id=snap.project_id,
            snapshot_id=snap.id,
            run_id=snap.id,
            metric_name=MetricName.GENERATION_SUCCESS,
            state="MEASURED",
            numeric_value=0,
            source_sha256=snap.source_sha256,
            details={},
            evaluated_at=NOW,
        ),
    )
    db.refresh(aggregate)
    assert aggregate.run_id is None
    assert aggregate.legacy_run_id == aggregate.snapshot_id == snap.id
