"""SRS v1.2 foundations, preserving legacy snapshot and evaluation identities."""

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import sqlalchemy as sa
from alembic import op
from alembic.operations import BatchOperations

revision = "20261218_0017"
down_revision = "20261209_0016"
branch_labels = None
depends_on = None

# Local to the revision so future application changes cannot change this migration.
_CHECKS = {
    "prompt_versions": {
        "origin": "origin IN ('USER_CUSTOM', 'LEGACY_UNKNOWN')",
        "strategy": "strategy IN ('L1', 'L2', 'L3', 'L4', 'L5')",
        "status": "status IN ('UNAPPROVED', 'APPROVED', 'DEPRECATED')",
        "approved_schema": "status <> 'APPROVED' OR (origin = 'USER_CUSTOM' AND output_schema IS NOT NULL AND schema_version IS NOT NULL)",
    },
    "source_versions": {
        "origin": "origin IN ('PASTE', 'FILE', 'UNKNOWN')",
        "revision": "revision > 0",
        "size": "byte_size BETWEEN 1 AND 1048576",
        "sha": "length(sha256) = 64",
    },
    "datasets": {"original_sha": "original_sha256 IS NULL OR length(original_sha256) = 64"},
    "dataset_versions": {
        "reference": "(reference_source_id IS NULL AND reference_revision IS NULL) OR (reference_source_id IS NOT NULL AND reference_revision IS NOT NULL)"
    },
    "experiment_snapshots": {
        "source": "(source_id IS NULL AND source_revision IS NULL AND source_sha256 IS NULL AND frozen_code IS NULL) OR (source_id IS NOT NULL AND source_revision IS NOT NULL AND source_sha256 IS NOT NULL AND frozen_code IS NOT NULL)",
        "input": "source_id IS NOT NULL OR dataset_id IS NOT NULL",
        "dataset": "(dataset_id IS NULL AND dataset_revision IS NULL AND dataset_sha256 IS NULL) OR (dataset_id IS NOT NULL AND dataset_revision IS NOT NULL AND dataset_sha256 IS NOT NULL)",
        "counts": "repeats > 0 AND run_count BETWEEN 1 AND 1000",
    },
    "experiment_snapshot_runs": {
        "target_sha": "length(target_source_sha256) = 64",
        "position": "ordinal > 0 AND repeat_index > 0",
    },
    "generation_runs": {"attempts": "attempt_count >= 0"},
    "generation_attempts": {
        "attempt_no": "attempt_no > 0",
        "dispatch": "dispatch_state IN ('PREPARED', 'SENDING', 'SENT', 'NOT_SENT', 'UNKNOWN')",
        "prompt_sha": "rendered_prompt_sha256 IS NULL OR length(rendered_prompt_sha256) = 64",
        "artifact_sha": "artifact_sha256 IS NULL OR length(artifact_sha256) = 64",
    },
    "executions": {
        "duration": "duration_ms IS NULL OR duration_ms >= 0",
        "total": "total_cases >= 0",
        "passed": "passed_cases >= 0",
        "failed": "failed_cases >= 0",
        "error": "error_cases >= 0",
        "skipped": "skipped_cases >= 0",
        "timeout": "timeout_cases >= 0",
    },
    "metric_records": {
        "execution": "execution_id IS NULL OR run_id IS NOT NULL",
        "state": "state IN ('MEASURED', 'N/A', 'FAILED', 'TIMEOUT')",
        "value": "(state = 'MEASURED' AND numeric_value IS NOT NULL) OR (state <> 'MEASURED' AND numeric_value IS NULL)",
    },
    "assertion_reviews": {"run": "run_id IS NOT NULL OR legacy_run_id IS NOT NULL"},
}
_SOURCE_COLUMNS = {
    "source_id": sa.Uuid(),
    "source_revision": sa.Integer(),
    "source_sha256": sa.String(64),
    "frozen_code": sa.Text(),
}
_NAMING = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
}


@contextmanager
def _safe_rebuild() -> Iterator[None]:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        yield
        return

    # PRAGMA foreign_keys = OFF is ignored inside an active SQLite transaction.
    # Python 3.12's sqlite3_db_config works there without committing the caller's work.
    driver = bind.connection.driver_connection
    driver.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_FKEY, False)
    try:
        if bind.exec_driver_sql("PRAGMA foreign_keys").scalar_one():
            raise RuntimeError("Cannot safely rebuild SQLite parent tables")
        yield
    finally:
        driver.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_FKEY, True)
    if not bind.exec_driver_sql("PRAGMA foreign_keys").scalar_one():
        raise RuntimeError("SQLite foreign key enforcement was not restored")
    if bind.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
        raise RuntimeError("Foreign key violation after SQLite table rebuild")


def _checks(batch: BatchOperations, table: str, *, drop: bool = False) -> None:
    for suffix, sql in _CHECKS[table].items():
        name = f"ck_{table}_{suffix}"
        if drop:
            batch.drop_constraint(name, type_="check")
        else:
            batch.create_check_constraint(name, sql)


def _constraint_name(table: str, columns: list[str], *, foreign: bool) -> str:
    inspector = sa.inspect(op.get_bind())
    if foreign:
        for fk in inspector.get_foreign_keys(table):
            if fk["constrained_columns"] == columns:
                return fk["name"] or f"fk_{table}_{columns[0]}_{fk['referred_table']}"
    else:
        for uq in inspector.get_unique_constraints(table):
            if uq["column_names"] == columns:
                return uq["name"] or f"uq_{table}_{columns[0]}"
    raise RuntimeError(f"Missing expected constraint on {table} {columns}")


def _prompts() -> None:
    op.add_column("prompt_versions", sa.Column("origin", sa.String(24)))
    op.add_column("prompt_versions", sa.Column("output_schema", sa.JSON(none_as_null=True)))
    op.add_column("prompt_versions", sa.Column("schema_version", sa.String(64)))
    op.execute("""UPDATE prompt_versions SET origin = 'LEGACY_UNKNOWN',
        status = CASE WHEN status = 'APPROVED' THEN 'UNAPPROVED' ELSE status END""")
    op.execute("""UPDATE prompt_templates SET approved_version = NULL WHERE NOT EXISTS (
        SELECT 1 FROM prompt_versions v WHERE v.template_id = prompt_templates.id
        AND v.status = 'APPROVED')""")
    with op.batch_alter_table("prompt_versions") as batch:
        batch.alter_column("origin", existing_type=sa.String(24), nullable=False)
        _checks(batch, "prompt_versions")
    approved = sa.text("status = 'APPROVED'")
    op.create_index(
        "uq_prompt_versions_approved",
        "prompt_versions",
        ["template_id"],
        unique=True,
        sqlite_where=approved,
        postgresql_where=approved,
    )


def _sources_and_datasets() -> None:
    op.add_column("source_versions", sa.Column("origin", sa.String(16)))
    op.execute("UPDATE source_versions SET origin = 'UNKNOWN'")
    with op.batch_alter_table("source_versions") as batch:
        batch.alter_column("origin", existing_type=sa.String(16), nullable=False)
        _checks(batch, "source_versions")
    with op.batch_alter_table("datasets") as batch:
        batch.add_column(sa.Column("original_csv", sa.LargeBinary()))
        batch.add_column(sa.Column("original_sha256", sa.String(64)))
        _checks(batch, "datasets")
    op.execute("""UPDATE dataset_versions SET reference_source_id = NULL, reference_revision = NULL
        WHERE (reference_source_id IS NOT NULL OR reference_revision IS NOT NULL)
        AND NOT EXISTS (SELECT 1 FROM source_versions s
            WHERE s.source_id = dataset_versions.reference_source_id
            AND s.revision = dataset_versions.reference_revision)""")
    with op.batch_alter_table("dataset_versions") as batch:
        batch.add_column(sa.Column("mapping", sa.JSON(none_as_null=True)))
        batch.add_column(sa.Column("schema_version", sa.String(64)))
        batch.add_column(sa.Column("delimiter", sa.String(1)))
        _checks(batch, "dataset_versions")
        batch.create_foreign_key(
            "fk_dataset_versions_source",
            "source_versions",
            ["reference_source_id", "reference_revision"],
            ["source_id", "revision"],
            ondelete="SET NULL",
        )


def _experiments() -> None:
    with op.batch_alter_table("experiment_snapshots") as batch:
        for name, typ in _SOURCE_COLUMNS.items():
            batch.alter_column(name, existing_type=typ, nullable=True)
        _checks(batch, "experiment_snapshots")
    op.add_column("experiment_snapshot_runs", sa.Column("target_source_sha256", sa.String(64)))
    op.execute("""UPDATE experiment_snapshot_runs SET target_source_sha256 = (
        SELECT s.source_sha256 FROM experiment_snapshots s
        WHERE s.id = experiment_snapshot_runs.snapshot_id)""")
    with op.batch_alter_table("experiment_snapshot_runs") as batch:
        batch.alter_column("target_source_sha256", existing_type=sa.String(64), nullable=False)
        _checks(batch, "experiment_snapshot_runs")
        batch.create_unique_constraint(
            "uq_snapshot_run_target",
            [
                "snapshot_id",
                "target_source_sha256",
                "function_name",
                "provider",
                "model",
                "strategy",
                "repeat_index",
            ],
        )


def _generation() -> None:
    with op.batch_alter_table("generation_runs") as batch:
        _checks(batch, "generation_runs")
    op.create_table(
        "generation_attempts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "run_id",
            sa.Uuid(),
            sa.ForeignKey("generation_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("dispatch_state", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("dispatched_at", sa.DateTime()),
        sa.Column("response_received_at", sa.DateTime()),
        sa.Column("finished_at", sa.DateTime()),
        sa.Column("rendered_prompt_redacted", sa.JSON(none_as_null=True)),
        sa.Column("rendered_prompt_sha256", sa.String(64)),
        sa.Column("validation", sa.JSON(none_as_null=True)),
        sa.Column("error_info", sa.JSON(none_as_null=True)),
        sa.Column("response_metadata", sa.JSON(none_as_null=True)),
        sa.Column("artifact_sha256", sa.String(64)),
        sa.UniqueConstraint("run_id", "attempt_no", name="uq_generation_attempts_run_no"),
        *(
            sa.CheckConstraint(sql, name=f"ck_generation_attempts_{suffix}")
            for suffix, sql in _CHECKS["generation_attempts"].items()
        ),
    )
    op.create_index(
        "ix_generation_attempts_run_dispatch", "generation_attempts", ["run_id", "dispatch_state"]
    )


def _executions(*, downgrade: bool = False) -> None:
    fk = _constraint_name("executions", ["generation_run_id"], foreign=True)
    with op.batch_alter_table("executions", naming_convention=_NAMING) as batch:
        batch.drop_constraint(fk, type_="foreignkey")
        batch.create_foreign_key(
            "fk_executions_run",
            "generation_runs",
            ["generation_run_id"],
            ["id"],
            ondelete="SET NULL" if downgrade else "CASCADE",
        )
        _checks(batch, "executions", drop=downgrade)
        if downgrade:
            batch.drop_column("measurement_evidence")
        else:
            batch.add_column(sa.Column("measurement_evidence", sa.JSON(none_as_null=True)))


def _link_executions() -> None:
    bind = op.get_bind()
    metrics = sa.table(
        "metric_records",
        sa.column("id"),
        sa.column("run_id"),
        sa.column("project_id"),
        sa.column("execution_id"),
        sa.column("provenance", sa.JSON()),
    )
    executions = sa.table(
        "executions",
        sa.column("id", sa.Uuid()),
        sa.column("project_id"),
        sa.column("generation_run_id"),
    )
    rows = bind.execute(
        sa.select(metrics.c.id, metrics.c.provenance).where(
            metrics.c.run_id.is_not(None), metrics.c.provenance.is_not(None)
        )
    )
    for metric_id, provenance in rows:
        if not isinstance(provenance, dict):
            continue
        inputs = provenance.get("inputs", provenance)
        if not isinstance(inputs, dict):
            continue
        try:
            execution_id = uuid.UUID(str(inputs.get("execution_id")))
        except ValueError:
            continue
        verified = (
            sa.select(executions.c.id)
            .where(
                executions.c.id == execution_id,
                executions.c.project_id == metrics.c.project_id,
                executions.c.generation_run_id == metrics.c.run_id,
            )
            .scalar_subquery()
        )
        bind.execute(
            metrics.update().where(metrics.c.id == metric_id).values(execution_id=verified)
        )


def _evaluation() -> None:
    unique = _constraint_name("metric_records", ["run_id", "metric_name"], foreign=False)
    for table in ("metric_records", "assertion_reviews"):
        with op.batch_alter_table(table, naming_convention=_NAMING) as batch:
            batch.alter_column("run_id", existing_type=sa.Uuid(), nullable=True)
            batch.add_column(sa.Column("legacy_run_id", sa.Uuid()))
            if table == "metric_records":
                batch.drop_constraint(unique, type_="unique")
                batch.alter_column("source_sha256", existing_type=sa.String(64), nullable=True)
                batch.add_column(sa.Column("evaluation_key", sa.String(64)))
                batch.add_column(sa.Column("execution_id", sa.Uuid()))
        aggregate = (
            "OR (metric_name = 'generation_success' AND run_id = snapshot_id)"
            if table == "metric_records"
            else ""
        )
        op.execute(f"""UPDATE {table} SET legacy_run_id = run_id, run_id = NULL
            WHERE NOT EXISTS (SELECT 1 FROM generation_runs r
                WHERE r.id = {table}.run_id AND r.project_id = {table}.project_id)
            {aggregate}""")
    op.execute("""UPDATE metric_records SET state = 'FAILED'
        WHERE state NOT IN ('MEASURED', 'N/A', 'FAILED', 'TIMEOUT')
        OR (state = 'MEASURED' AND numeric_value IS NULL)""")
    op.execute("UPDATE metric_records SET numeric_value = NULL WHERE state <> 'MEASURED'")
    _link_executions()
    with op.batch_alter_table("metric_records") as batch:
        batch.create_foreign_key(
            "fk_metric_records_run", "generation_runs", ["run_id"], ["id"], ondelete="CASCADE"
        )
        batch.create_foreign_key(
            "fk_metric_records_execution",
            "executions",
            ["execution_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_unique_constraint(
            "uq_metric_records_batch", ["project_id", "evaluation_key", "metric_name"]
        )
        _checks(batch, "metric_records")
    op.create_index(
        "ix_metric_records_run_execution_time",
        "metric_records",
        ["project_id", "run_id", "execution_id", "evaluated_at"],
    )
    with op.batch_alter_table("assertion_reviews") as batch:
        batch.create_foreign_key(
            "fk_assertion_reviews_run", "generation_runs", ["run_id"], ["id"], ondelete="CASCADE"
        )
        _checks(batch, "assertion_reviews")


def upgrade() -> None:
    with _safe_rebuild():
        _prompts()
        _sources_and_datasets()
        _experiments()
        _generation()
        _executions()
        _evaluation()


def _check_downgrade() -> None:
    blockers = {
        "CSV_ONLY snapshots": "SELECT 1 FROM experiment_snapshots WHERE source_id IS NULL",
        "multiple attempts": "SELECT 1 FROM generation_attempts GROUP BY run_id HAVING count(*) > 1",
        "multiple evaluation batches": """SELECT 1 FROM metric_records
            GROUP BY coalesce(run_id, legacy_run_id, snapshot_id), metric_name HAVING count(*) > 1""",
        "unrepresentable metrics": """SELECT 1 FROM metric_records WHERE source_sha256 IS NULL
            OR coalesce(run_id, legacy_run_id, snapshot_id) IS NULL""",
        "conflicting assertion reviews": """SELECT 1 FROM assertion_reviews
            GROUP BY coalesce(run_id, legacy_run_id), assertion_id HAVING count(*) > 1""",
    }
    for reason, query in blockers.items():
        if op.get_bind().execute(sa.text(query + " LIMIT 1")).first() is not None:
            raise RuntimeError(f"Cannot downgrade to 0016 without data loss: {reason}")


def _restore_evaluation() -> None:
    op.drop_index("ix_metric_records_run_execution_time", table_name="metric_records")
    for table in ("assertion_reviews", "metric_records"):
        with op.batch_alter_table(table) as batch:
            _checks(batch, table, drop=True)
            batch.drop_constraint(f"fk_{table}_run", type_="foreignkey")
            if table == "metric_records":
                batch.drop_constraint("fk_metric_records_execution", type_="foreignkey")
                batch.drop_constraint("uq_metric_records_batch", type_="unique")
                batch.drop_column("execution_id")
                batch.drop_column("evaluation_key")
        fallback = (
            "coalesce(legacy_run_id, snapshot_id)" if table == "metric_records" else "legacy_run_id"
        )
        op.execute(f"UPDATE {table} SET run_id = {fallback} WHERE run_id IS NULL")
        with op.batch_alter_table(table) as batch:
            batch.drop_column("legacy_run_id")
            batch.alter_column("run_id", existing_type=sa.Uuid(), nullable=False)
            if table == "metric_records":
                batch.alter_column("source_sha256", existing_type=sa.String(64), nullable=False)
                batch.create_unique_constraint(
                    "uq_metric_records_run_name", ["run_id", "metric_name"]
                )


def downgrade() -> None:
    _check_downgrade()
    with _safe_rebuild():
        _restore_evaluation()
        _executions(downgrade=True)
        op.drop_table("generation_attempts")
        with op.batch_alter_table("generation_runs") as batch:
            _checks(batch, "generation_runs", drop=True)
        with op.batch_alter_table("experiment_snapshot_runs") as batch:
            _checks(batch, "experiment_snapshot_runs", drop=True)
            batch.drop_constraint("uq_snapshot_run_target", type_="unique")
            batch.drop_column("target_source_sha256")
        with op.batch_alter_table("experiment_snapshots") as batch:
            _checks(batch, "experiment_snapshots", drop=True)
            for name, typ in _SOURCE_COLUMNS.items():
                batch.alter_column(name, existing_type=typ, nullable=False)
        with op.batch_alter_table("dataset_versions") as batch:
            _checks(batch, "dataset_versions", drop=True)
            batch.drop_constraint("fk_dataset_versions_source", type_="foreignkey")
            for col in ("mapping", "schema_version", "delimiter"):
                batch.drop_column(col)
        with op.batch_alter_table("datasets") as batch:
            _checks(batch, "datasets", drop=True)
            batch.drop_column("original_csv")
            batch.drop_column("original_sha256")
        with op.batch_alter_table("source_versions") as batch:
            _checks(batch, "source_versions", drop=True)
            batch.drop_column("origin")
        op.drop_index("uq_prompt_versions_approved", table_name="prompt_versions")
        with op.batch_alter_table("prompt_versions") as batch:
            _checks(batch, "prompt_versions", drop=True)
            for col in ("origin", "output_schema", "schema_version"):
                batch.drop_column(col)
