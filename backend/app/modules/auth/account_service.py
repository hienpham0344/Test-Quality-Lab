"""Account lifecycle: registration and email verification (UC-01), password reset (UC-12)."""

import uuid
from collections.abc import Callable
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.exceptions import AppError, ErrorCode
from app.infrastructure.email.queue import EmailQueueUnavailable
from app.modules.audit.service import AuditAction, AuditService
from app.modules.auth.link_service import LinkKind
from app.modules.auth.models import User
from app.modules.auth.repository import AuthRepository
from app.modules.auth.security import hash_password, token_hash
from app.modules.auth.validation import normalize_email, validate_password, validate_registration

# (kind, normalized email) -> None; puts a link request on the email queue.
QueueLink = Callable[[str, str], None]


def _invalid_link() -> AppError:
    return AppError(ErrorCode.AUTH_INVALID_TOKEN, "This link is invalid or has expired")


class AccountService:
    def __init__(self, db: Session, queue_link: QueueLink):
        self.db = db
        self.repo = AuthRepository(db)
        self.audit = AuditService(db)
        self.queue_link = queue_link

    def register(
        self, email: str, password: str, confirm_password: str, display_name: str | None = None
    ) -> User:
        """Create an unverified USER and queue the verification email (FR-AUT-001)."""
        email, display_name = validate_registration(email, password, confirm_password, display_name)
        if self.repo.email_exists(email):
            raise self._duplicate_email()
        user = self._create_user(email, password, display_name)
        self._queue(LinkKind.VERIFY, user.email)
        return user

    def request_verification_email(self, email: str) -> None:
        """UC-01 A1. Same response whether or not the account exists."""
        self._queue(LinkKind.VERIFY, normalize_email(email))

    def request_password_reset_email(self, email: str) -> None:
        """FR-AUT-006. Same response whether or not the account exists."""
        self._queue(LinkKind.RESET, normalize_email(email))

    def verify_email(self, raw_token: str) -> None:
        """Activate the account with a one-time, unexpired token (FR-AUT-005)."""
        user, now = self._claim_link(LinkKind.VERIFY, raw_token)
        user.email_verified_at = user.email_verified_at or now
        self.repo.consume_user_tokens(user.id, LinkKind.VERIFY, now)
        self.audit.record(AuditAction.EMAIL_VERIFIED, user.id)
        self.db.commit()

    def reset_password(self, raw_token: str, new_password: str) -> None:
        """Replace the password digest and revoke every session (FR-AUT-006)."""
        validate_password(new_password, field="new_password")
        user, now = self._claim_link(LinkKind.RESET, raw_token)
        user.password_digest = hash_password(new_password)
        user.auth_epoch += 1
        self.repo.revoke_user_sessions(user.id, now)
        self.repo.consume_user_tokens(user.id, LinkKind.RESET, now)
        self.audit.record(AuditAction.PASSWORD_RESET, user.id)
        self.db.commit()

    def _create_user(self, email: str, password: str, display_name: str | None) -> User:
        user = User(
            id=uuid.uuid4(), email=email, password_digest=hash_password(password),
            display_name=display_name,
        )
        try:
            self.repo.add_user(user)
            self.audit.record(AuditAction.REGISTERED, user.id)
            self.db.commit()
        except IntegrityError as exc:  # concurrent registration of the same email
            self.db.rollback()
            raise self._duplicate_email() from exc
        return user

    def _queue(self, kind: LinkKind, email: str) -> None:
        try:
            self.queue_link(kind, email)
        except EmailQueueUnavailable as exc:
            raise AppError(ErrorCode.SERVICE_UNAVAILABLE, "Email service unavailable") from exc

    def _claim_link(self, kind: LinkKind, raw_token: str) -> tuple[User, datetime]:
        digest = token_hash(raw_token)
        candidate = self.repo.token(kind, digest, lock=False)
        if candidate is None:
            raise _invalid_link()
        # Match the worker's user -> token lock order, including during resend.
        user = self.repo.user_by_id(candidate.user_id, lock=True)
        token = self.repo.token(kind, digest, lock=True)
        now = utcnow()
        if user is None or token is None or token.used_at is not None or token.expires_at <= now:
            raise _invalid_link()
        if not self.repo.claim_token(token.id, now):
            self.db.rollback()
            raise _invalid_link()
        return user, now

    @staticmethod
    def _duplicate_email() -> AppError:
        return AppError(
            ErrorCode.AUTH_DUPLICATE_EMAIL, "Email already registered",
            {"email": "This email is already registered"},
        )
