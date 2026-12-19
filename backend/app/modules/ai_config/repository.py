from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.modules.ai_config.models import ProviderCredential
from app.modules.projects.models import Project


class AIConfigRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def list_by_project(self, project_id: uuid.UUID) -> list[ProviderCredential]:
        stmt = (
            select(ProviderCredential)
            .where(ProviderCredential.project_id == project_id)
            .order_by(ProviderCredential.provider.asc())
        )
        return list(self.db.scalars(stmt))

    def get_by_provider(self, project_id: uuid.UUID, provider: str) -> ProviderCredential | None:
        stmt = select(ProviderCredential).where(
            ProviderCredential.project_id == project_id,
            ProviderCredential.provider == provider,
        )
        return self.db.scalar(stmt.execution_options(populate_existing=True))

    def lock_credential(self, project_id: uuid.UUID, provider: str) -> ProviderCredential | None:
        # The project is the stable lock when the credential does not exist yet.
        if self.db.get_bind().dialect.name == "sqlite":
            self.db.execute(
                update(Project)
                .where(Project.id == project_id)
                .values(name=Project.name)
                .execution_options(synchronize_session=False)
            )
        self.db.scalar(select(Project.id).where(Project.id == project_id).with_for_update())
        return self.db.scalar(
            select(ProviderCredential)
            .where(
                ProviderCredential.project_id == project_id, ProviderCredential.provider == provider
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )

    def add(self, record: ProviderCredential) -> None:
        self.db.add(record)

    def delete(self, record: ProviderCredential) -> None:
        self.db.delete(record)
