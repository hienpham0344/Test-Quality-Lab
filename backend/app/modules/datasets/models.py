import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    Uuid,
    event,
    select,
)
from sqlalchemy.orm import Mapped, column_property, mapped_column

from app.core.exceptions import AppError, ErrorCode
from app.infrastructure.database.base import Base


class Dataset(Base):
    __tablename__ = "datasets"
    __table_args__ = (
        CheckConstraint(
            "original_sha256 IS NULL OR length(original_sha256) = 64",
            name="ck_datasets_original_sha",
        ),
    )

    original_csv: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    original_sha256: Mapped[str | None] = mapped_column(String(64))

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class DatasetVersion(Base):
    __tablename__ = "dataset_versions"
    __table_args__ = (
        UniqueConstraint("dataset_id", "revision"),
        CheckConstraint(
            "(reference_source_id IS NULL AND reference_revision IS NULL) OR (reference_source_id IS NOT NULL AND reference_revision IS NOT NULL)",
            name="ck_dataset_versions_reference",
        ),
        ForeignKeyConstraint(
            ["reference_source_id", "reference_revision"],
            ["source_versions.source_id", "source_versions.revision"],
            name="fk_dataset_versions_source",
            ondelete="SET NULL",
        ),
    )

    mapping: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    schema_version: Mapped[str | None] = mapped_column(String(64))
    delimiter: Mapped[str | None] = mapped_column(String(1))

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("datasets.id", ondelete="CASCADE"), index=True
    )
    original_sha256 = column_property(
        select(Dataset.original_sha256)
        .where(Dataset.id == dataset_id)
        .correlate_except(Dataset)
        .scalar_subquery()
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    input_rows: Mapped[list[dict]] = mapped_column(JSON, nullable=False)
    rows: Mapped[list[dict]] = mapped_column(JSON, nullable=False)
    selected_rows: Mapped[list[int]] = mapped_column(JSON, nullable=False)
    reference_source_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reference_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


@event.listens_for(DatasetVersion, "before_update")
def _guard_dataset_update(_mapper: object, _connection: object, _target: DatasetVersion) -> None:
    raise AppError(ErrorCode.SNAPSHOT_IMMUTABLE, "Dataset versions are immutable")
