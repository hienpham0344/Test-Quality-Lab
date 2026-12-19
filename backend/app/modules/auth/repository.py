import uuid
from datetime import datetime
from typing import cast

from sqlalchemy import delete, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditEvent
from app.modules.auth.models import AuthSession, AuthToken, User


class AuthRepository:
    def __init__(self, db: Session):
        self.db = db

    def email_exists(self, email: str) -> bool:
        return self.db.scalar(select(User.id).where(User.email == email)) is not None

    def add_user(self, user: User) -> None:
        self.db.add(user)
        self.db.flush()

    def add_session(self, session: AuthSession) -> None:
        self.db.add(session)

    def add_token(self, token: AuthToken) -> None:
        self.db.add(token)
        self.db.flush()

    def record_delivery_failure(self, user_id: uuid.UUID, kind: str, when: datetime) -> None:
        self.db.add(AuditEvent(
            user_id=user_id, action=f"auth.{kind}_delivery_failed", created_at=when,
        ))

    def last_delivery_failure(self, user_id: uuid.UUID, kind: str) -> datetime | None:
        return self.db.scalar(
            select(AuditEvent.created_at)
            .where(AuditEvent.user_id == user_id, AuditEvent.action == f"auth.{kind}_delivery_failed")
            .order_by(AuditEvent.created_at.desc())
            .limit(1)
        )

    def user_by_email(self, email: str, lock: bool = False) -> User | None:
        query = select(User).where(User.email == email)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return self.db.scalar(query)

    def user_by_id(self, user_id: uuid.UUID, lock: bool = False) -> User | None:
        query = select(User).where(User.id == user_id)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return self.db.scalar(query)

    def token(self, kind: str, token_hash: str, lock: bool = True) -> AuthToken | None:
        query = select(AuthToken).where(AuthToken.kind == kind, AuthToken.token_hash == token_hash)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return self.db.scalar(query)

    def session_by_access(self, token_hash: str, lock: bool = False) -> AuthSession | None:
        query = select(AuthSession).where(AuthSession.access_hash == token_hash)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return self.db.scalar(query)

    def session_by_refresh(self, token_hash: str, lock: bool = False) -> AuthSession | None:
        query = select(AuthSession).where(AuthSession.refresh_hash == token_hash)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return self.db.scalar(query)

    def revoke_session(self, session: AuthSession, when: datetime) -> bool:
        # Recheck the epoch in SQL too: SQLite ignores SELECT FOR UPDATE.
        epoch = select(User.auth_epoch).where(User.id == session.user_id).scalar_subquery()
        result = self.db.execute(
            update(AuthSession)
            .where(
                AuthSession.id == session.id,
                AuthSession.user_id == session.user_id,
                AuthSession.revoked_at.is_(None),
                AuthSession.refresh_expires_at > when,
                AuthSession.auth_epoch == session.auth_epoch,
                AuthSession.auth_epoch == epoch,
            )
            .values(revoked_at=when)
            .execution_options(synchronize_session=False)
        )
        return cast(CursorResult, result).rowcount == 1

    def revoke_user_sessions(self, user_id: uuid.UUID, when: datetime) -> None:
        self.db.execute(
            update(AuthSession)
            .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
            .values(revoked_at=when)
        )

    def claim_token(self, token_id: uuid.UUID, when: datetime) -> bool:
        result = self.db.execute(
            update(AuthToken)
            .where(AuthToken.id == token_id, AuthToken.used_at.is_(None), AuthToken.expires_at > when)
            .values(used_at=when)
        )
        return cast(CursorResult, result).rowcount == 1

    def consume_user_tokens(
        self, user_id: uuid.UUID, kind: str, when: datetime, *, keep: uuid.UUID | None = None
    ) -> None:
        statement = update(AuthToken).where(
            AuthToken.user_id == user_id, AuthToken.kind == kind, AuthToken.used_at.is_(None)
        )
        if keep is not None:
            statement = statement.where(AuthToken.id != keep)
        self.db.execute(statement.values(used_at=when))

    def cleanup_expired(self, before: datetime) -> tuple[int, int]:
        tokens = self.db.execute(delete(AuthToken).where(AuthToken.expires_at < before))
        sessions = self.db.execute(
            delete(AuthSession).where(AuthSession.refresh_expires_at < before)
        )
        return cast(CursorResult, tokens).rowcount, cast(CursorResult, sessions).rowcount
