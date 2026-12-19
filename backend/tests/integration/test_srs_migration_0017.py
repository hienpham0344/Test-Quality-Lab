"""Exercise 0016 data through the real migration graph, including parent rebuilds."""

import uuid
from datetime import datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext

from app.infrastructure.database.base import Base

OLD = "20261209_0016"
HEAD = "20261218_0017"
NOW = datetime(2026, 12, 18)
SHA = "a" * 64


def _config(connection=None):
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parents[2] / "migrations"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def _seed(c):
    legacy = sa.MetaData()
    legacy.reflect(c)

    def insert(table, **data):
        key = uuid.uuid4()
        c.execute(
            legacy.tables[table].insert().values(id=key if table == "users" else key.hex, **data)
        )
        return key.hex

    times = dict(created_at=NOW, updated_at=NOW)
    owner = insert(
        "users", email="migration@example.invalid", password_digest="unused", auth_epoch=0
    )
    project = insert("projects", owner_id=owner, name="Legacy", current_revision=1, **times)
    source = insert("sources", project_id=project, current_revision=1, **times)
    insert(
        "source_versions",
        source_id=source,
        revision=1,
        sha256=SHA,
        byte_size=4,
        code="pass",
        created_at=NOW,
    )
    dataset = insert("datasets", project_id=project, current_revision=4, **times)
    for i, (ref, rev) in enumerate(((source, 1), (source, 2), (source, None), (None, 1)), 1):
        insert(
            "dataset_versions",
            dataset_id=dataset,
            revision=i,
            sha256=SHA,
            input_rows=[],
            rows=[],
            selected_rows=[],
            reference_source_id=ref,
            reference_revision=rev,
            created_at=NOW,
        )
    template = insert(
        "prompt_templates",
        project_id=project,
        strategy="L1",
        title="Legacy",
        current_version=1,
        approved_version=1,
        **times,
    )
    insert(
        "prompt_versions",
        template_id=template,
        strategy="L1",
        version=1,
        status="APPROVED",
        user_template="legacy",
        required_variables=[],
        sha256=SHA,
        created_at=NOW,
    )
    experiment = insert(
        "experiments",
        project_id=project,
        name="Legacy",
        draft_config={},
        latest_snapshot_number=1,
        **times,
    )
    snapshot = insert(
        "experiment_snapshots",
        project_id=project,
        experiment_id=experiment,
        snapshot_number=1,
        source_id=source,
        source_revision=1,
        source_sha256=SHA,
        frozen_code="pass",
        frozen_functions=[],
        frozen_models=[],
        frozen_parameters={},
        frozen_prompts={"L1": {"sha256": SHA}},
        repeats=1,
        run_count=1,
        snapshot_sha256="b" * 64,
        created_at=NOW,
    )
    matrix = dict(
        snapshot_id=snapshot,
        ordinal=1,
        function_name="same",
        provider="groq",
        model="m",
        strategy="L1",
        repeat_index=1,
    )
    planned = insert(
        "experiment_snapshot_runs",
        **matrix,
        function_line=1,
        prompt_version=1,
        prompt_sha256=SHA,
        rendered_prompt_sha256=SHA,
        run_hash=SHA,
    )
    job = insert(
        "generation_jobs",
        project_id=project,
        snapshot_id=snapshot,
        request_id="r",
        status="COMPLETED",
        **times,
    )
    run = insert(
        "generation_runs",
        **matrix,
        project_id=project,
        job_id=job,
        snapshot_run_id=planned,
        attempt_count=1,
        status="COMPLETED",
        **times,
    )
    execution = dict(
        project_id=project,
        suite_name="suite",
        status="COMPLETED",
        total_cases=0,
        passed_cases=0,
        failed_cases=0,
        error_cases=0,
        skipped_cases=0,
        timeout_cases=0,
        cases=[],
        logs=[],
        sandbox_policy={},
        **times,
    )
    linked = insert("executions", **execution, generation_run_id=run)
    unrelated = insert("executions", **execution, generation_run_id=None)
    orphan = uuid.uuid4().hex
    for rid, name, state, value, evidence in (
        (snapshot, "generation_success", "MEASURED", 0, None),
        (orphan, "syntax_validity", "N/A", 23, None),
        (run, "line_coverage", "MEASURED", 0, str(uuid.UUID(linked))),
        (run, "branch_coverage", "MEASURED", None, unrelated),
        (run, "mutation_score", "INVALID", 1, "invalid"),
    ):
        insert(
            "metric_records",
            project_id=project,
            run_id=rid,
            snapshot_id=snapshot,
            metric_name=name,
            state=state,
            numeric_value=value,
            source_sha256=SHA,
            details={},
            provenance={"inputs": {"execution_id": evidence}},
            evaluated_at=NOW,
        )
    for rid in (run, orphan):
        insert(
            "assertion_reviews",
            project_id=project,
            run_id=rid,
            assertion_id="a",
            rubric_label="WEAK",
            **times,
        )
    return dict(
        run=run,
        snapshot=snapshot,
        execution=linked,
        orphan=orphan,
        source=source,
        dataset=dataset,
        project=project,
    )


@pytest.fixture
def upgraded():
    engine = sa.create_engine("sqlite://")
    with engine.connect() as c:
        c.exec_driver_sql("PRAGMA foreign_keys = ON")
        c.commit()
        cfg = _config(c)
        command.upgrade(cfg, OLD)
        ids = _seed(c)
        # Exercise an externally owned, already active DBAPI transaction.
        assert c.connection.driver_connection.in_transaction
        command.upgrade(cfg, HEAD)
        assert c.connection.driver_connection.in_transaction
        assert c.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        assert c.exec_driver_sql("PRAGMA foreign_key_check").all() == []
        c.commit()
        yield c, cfg, ids
    engine.dispose()


def _one(c, sql):
    return tuple(c.exec_driver_sql(sql).one())


def test_upgrade_preserves_history_orphans_and_schema(upgraded):
    c, _, ids = upgraded
    assert _one(c, "SELECT origin,status,sha256,output_schema FROM prompt_versions") == (
        "LEGACY_UNKNOWN",
        "UNAPPROVED",
        SHA,
        None,
    )
    assert _one(c, "SELECT approved_version FROM prompt_templates") == (None,)
    assert _one(c, "SELECT id,snapshot_sha256,frozen_code FROM experiment_snapshots") == (
        ids["snapshot"],
        "b" * 64,
        "pass",
    )
    assert _one(c, "SELECT target_source_sha256,run_hash FROM experiment_snapshot_runs") == (
        SHA,
        SHA,
    )
    assert _one(c, "SELECT origin FROM source_versions") == ("UNKNOWN",)
    assert (
        c.exec_driver_sql("""SELECT reference_source_id,reference_revision
        FROM dataset_versions ORDER BY revision""").all()
        == [(ids["source"], 1)] + [(None, None)] * 3
    )
    records = {r.metric_name: r for r in c.exec_driver_sql("SELECT * FROM metric_records")}
    assert len(records) == 5
    aggregate = records["generation_success"]
    assert aggregate.run_id is None and aggregate.numeric_value == 0
    assert aggregate.legacy_run_id == aggregate.snapshot_id == ids["snapshot"]
    orphan = records["syntax_validity"]
    assert orphan.run_id is None and orphan.legacy_run_id == ids["orphan"]
    assert orphan.state == "N/A" and orphan.numeric_value is None
    assert records["line_coverage"].execution_id == ids["execution"]
    for key in ("branch_coverage", "mutation_score"):
        assert records[key].state == "FAILED" and records[key].numeric_value is None
        assert records[key].execution_id is None
    assert _one(c, "SELECT legacy_run_id FROM assertion_reviews WHERE run_id IS NULL") == (
        ids["orphan"],
    )
    assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
    for table in Base.metadata.sorted_tables:
        expected = {k.name for k in table.constraints if isinstance(k, sa.CheckConstraint)}
        actual = {k["name"] for k in sa.inspect(c).get_check_constraints(table.name)}
        assert actual == expected, table.name


def _attempt(c, run, number):
    c.execute(
        sa.text("""INSERT INTO generation_attempts (id,run_id,attempt_no,dispatch_state,created_at)
              VALUES (:id,:run,:number,'SENT',:now)"""),
        dict(id=uuid.uuid4().hex, run=run, number=number, now=NOW.isoformat()),
    )


def _batch(c, ids, key):
    c.execute(
        sa.text("""INSERT INTO metric_records
        (id,project_id,run_id,execution_id,evaluation_key,metric_name,state,numeric_value,
         source_sha256,details,evaluated_at)
        VALUES (:id,:project,:run,:execution,:key,'line_coverage','MEASURED',0,:sha,'{}',:now)"""),
        dict(ids, id=uuid.uuid4().hex, key=key, sha=SHA, now=NOW.isoformat()),
    )


def test_attempts_batches_and_delete_cascade(upgraded):
    c, _, ids = upgraded
    _attempt(c, ids["run"], 1)
    _batch(c, ids, "first")
    _batch(c, ids, "second")
    with pytest.raises(sa.exc.IntegrityError):
        _attempt(c, ids["run"], 1)
    with pytest.raises(sa.exc.IntegrityError):
        _attempt(c, ids["run"], 0)
    with pytest.raises(sa.exc.IntegrityError):
        _batch(c, ids, "first")
    c.exec_driver_sql("DELETE FROM generation_runs")
    for table, remaining in (
        ("executions", 1),
        ("metric_records", 2),
        ("assertion_reviews", 1),
        ("generation_attempts", 0),
    ):
        assert c.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one() == remaining
    assert _one(c, "SELECT generation_run_id FROM executions") == (None,)
    assert c.exec_driver_sql("PRAGMA foreign_key_check").all() == []


def _csv_snapshot(c, ids):
    c.execute(
        sa.text("""UPDATE experiment_snapshots SET source_id=NULL,source_revision=NULL,
        source_sha256=NULL,frozen_code=NULL,dataset_id=:dataset,dataset_revision=1,
        dataset_sha256=:sha,run_count=2"""),
        dict(ids, sha=SHA),
    )
    stmt = sa.text("""INSERT INTO experiment_snapshot_runs
        (id,snapshot_id,ordinal,target_source_sha256,function_name,function_line,provider,
         model,strategy,prompt_version,prompt_sha256,rendered_prompt_sha256,repeat_index,run_hash)
        SELECT :id,snapshot_id,:ordinal,:digest,function_name,function_line,provider,model,strategy,
         prompt_version,prompt_sha256,rendered_prompt_sha256,repeat_index,run_hash
         FROM experiment_snapshot_runs WHERE ordinal=1""")
    c.execute(stmt, dict(id=uuid.uuid4().hex, ordinal=2, digest="c" * 64))
    with pytest.raises(sa.exc.IntegrityError):
        c.execute(stmt, dict(id=uuid.uuid4().hex, ordinal=3, digest=SHA))


@pytest.mark.parametrize("reason", ["CSV_ONLY", "multiple attempts", "multiple evaluation batches"])
def test_downgrade_refuses_loss_before_ddl(upgraded, reason):
    c, cfg, ids = upgraded
    if reason == "CSV_ONLY":
        _csv_snapshot(c, ids)
    elif reason == "multiple attempts":
        _attempt(c, ids["run"], 1)
        _attempt(c, ids["run"], 2)
    else:
        _batch(c, ids, "new")
    c.commit()
    with pytest.raises(RuntimeError, match=reason):
        command.downgrade(cfg, OLD)
    assert _one(c, "SELECT version_num FROM alembic_version") == (HEAD,)
    assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
    assert c.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1


def test_clean_downgrade_restores_legacy_ids_and_reupgrade(upgraded):
    c, cfg, ids = upgraded
    command.downgrade(cfg, OLD)
    assert _one(c, "SELECT version_num FROM alembic_version") == (OLD,)
    assert not sa.inspect(c).has_table("generation_attempts")
    assert _one(c, "SELECT run_id FROM metric_records WHERE metric_name='generation_success'") == (
        ids["snapshot"],
    )
    assert set(c.exec_driver_sql("SELECT run_id FROM assertion_reviews").scalars()) == {
        ids["orphan"],
        ids["run"],
    }
    assert _one(c, "SELECT count(*) FROM metric_records") == (5,)
    assert c.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    c.exec_driver_sql("DELETE FROM generation_runs")
    assert _one(c, "SELECT count(*) FROM executions WHERE generation_run_id IS NULL") == (2,)
    c.rollback()
    command.upgrade(cfg, HEAD)
    assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []


def test_programmatic_url_override(tmp_path):
    cfg = _config()
    url = f"sqlite:///{tmp_path / 'upgrade.sqlite'}"
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, HEAD)
    engine = sa.create_engine(url)
    with engine.connect() as c:
        assert _one(c, "SELECT version_num FROM alembic_version") == (HEAD,)
    engine.dispose()


def test_sqlite_failed_rebuild_rolls_back_and_restores_foreign_keys():
    engine = sa.create_engine("sqlite://")
    with engine.connect() as c:
        c.exec_driver_sql("PRAGMA foreign_keys = ON")
        c.commit()
        cfg = _config(c)
        command.upgrade(cfg, OLD)
        _seed(c)
        c.exec_driver_sql("UPDATE generation_runs SET attempt_count = -1")
        c.commit()
        with pytest.raises(sa.exc.IntegrityError, match="ck_generation_runs_attempts"):
            command.upgrade(cfg, HEAD)
        assert c.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        assert c.exec_driver_sql("PRAGMA foreign_key_check").all() == []
        assert _one(c, "SELECT version_num FROM alembic_version") == (OLD,)
        assert _one(c, "SELECT status FROM prompt_versions") == ("APPROVED",)
        assert _one(c, "SELECT count(*) FROM executions") == (2,)
        assert not sa.inspect(c).has_table("generation_attempts")
        assert "origin" not in {col["name"] for col in sa.inspect(c).get_columns("prompt_versions")}
    engine.dispose()
