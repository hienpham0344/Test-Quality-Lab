from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection, Uuid, engine_from_config, pool

from app.core.config import get_settings
from app.infrastructure.database.base import Base
from app.modules.ai_config.models import ProviderCredential  # noqa: F401 — register metadata
from app.modules.audit.models import (  # noqa: F401 — register metadata
    ArtifactCleanupOutbox,
    AuditEvent,
)
from app.modules.auth.models import AuthSession, AuthToken, User  # noqa: F401 — register metadata
from app.modules.datasets.models import Dataset, DatasetVersion  # noqa: F401 — register metadata
from app.modules.evaluation.models import (  # noqa: F401 — register metadata
    AssertionReview,
    MetricRecord,
)
from app.modules.execution.models import Execution  # noqa: F401 — register metadata
from app.modules.experiments.models import (  # noqa: F401 — register metadata
    Experiment,
    ExperimentSnapshot,
    ExperimentSnapshotRun,
)
from app.modules.generation.models import (  # noqa: F401
    GenerationAttempt,
    GenerationJob,
    GenerationRun,
)
from app.modules.projects.models import Project, ProjectHistory  # noqa: F401 — register metadata
from app.modules.prompts.models import (  # noqa: F401 — register metadata
    PromptTemplate,
    PromptVersion,
)
from app.modules.reporting.models import ReportRunRecord  # noqa: F401 — register metadata
from app.modules.sources.models import Source, SourceVersion  # noqa: F401 — register metadata

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name)
provided_connection = config.attributes.get("connection")
if provided_connection is None and config.get_main_option("sqlalchemy.url") in (
    None,
    "",
    "driver://unused",
):
    config.set_main_option("sqlalchemy.url", get_settings().database_url.replace("%", "%%"))
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _migrate(connection: Connection) -> None:
    sqlite = connection.dialect.name == "sqlite"
    if sqlite:
        # 0001 declared users.id as UUID. SQLite otherwise reflects that literal
        # declaration as NUMERIC. Register its real type on this dialect only.
        connection.dialect.ischema_names = {**connection.dialect.ischema_names, "UUID": Uuid}
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,
        transactional_ddl=True if sqlite else None,
    )
    with context.begin_transaction():
        # sqlite3 legacy transaction mode does not issue BEGIN for DDL.
        if sqlite and not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN")
        context.run_migrations()


def run_migrations_online() -> None:
    if provided_connection is not None:
        _migrate(provided_connection)
        return
    engine = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    try:
        with engine.connect() as connection:
            _migrate(connection)
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
