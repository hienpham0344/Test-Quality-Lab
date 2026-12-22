import uuid

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.security import CredentialVault, get_credential_vault
from app.infrastructure.database.session import get_db
from app.infrastructure.llm import ProviderRegistry
from app.modules.ai_config.service import AIConfigService
from app.modules.auth.dependencies import current_user
from app.modules.auth.models import User


def get_vault() -> CredentialVault:
    return get_credential_vault()


def get_provider_registry() -> ProviderRegistry:
    return ProviderRegistry.default()


def require_owned_project(
    project_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)
) -> None:
    AIConfigService(db).require_project(user.id, project_id)
