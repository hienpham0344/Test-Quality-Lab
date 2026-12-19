import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.exceptions import AppError, ErrorCode
from app.core.srs_contracts import SourceOrigin
from app.infrastructure.database.base import Base
from app.modules.sources.policy import FunctionSummary, inspect_python


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class SourceVersion(Base):
    __tablename__ = "source_versions"
    __table_args__ = (
        UniqueConstraint("source_id", "revision"),
        CheckConstraint("origin IN ('PASTE', 'FILE', 'UNKNOWN')", name="ck_source_versions_origin"),
        CheckConstraint("revision > 0", name="ck_source_versions_revision"),
        CheckConstraint("byte_size BETWEEN 1 AND 1048576", name="ck_source_versions_size"),
        CheckConstraint("length(sha256) = 64", name="ck_source_versions_sha"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), index=True
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    origin: Mapped[str] = mapped_column(String(16), default=SourceOrigin.UNKNOWN.value)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    @property
    def functions(self) -> list[FunctionSummary]:
        return inspect_python(self.code)


@event.listens_for(SourceVersion, "before_update")
def _guard_source_update(_mapper: object, _connection: object, _target: SourceVersion) -> None:
    raise AppError(ErrorCode.SNAPSHOT_IMMUTABLE, "Source versions are immutable")
