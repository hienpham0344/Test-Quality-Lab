from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.exceptions import AppError, ErrorCode
from app.infrastructure.database.base import Base
from app.modules.audit.models import AuditEvent
from app.modules.auth.models import AuthSession, User
from app.modules.auth.security import (
    hash_password,
    new_token,
    token_hash,
    verify_password,
    verify_password_or_dummy,
)
from app.modules.auth.session_service import SessionService
from tests.conftest import PASSWORD


def test_password_hash_is_salted_one_way_digest():
    first, second = hash_password("long-enough-password"), hash_password("long-enough-password")
    assert first != second
    assert "long-enough-password" not in first
    assert first.startswith("pbkdf2_sha256$600000$")
    assert verify_password("long-enough-password", first)
    assert not verify_password("wrong-password-long", first)


def test_malformed_or_foreign_digest_never_verifies():
    assert not verify_password("anything", "not-a-digest")
    assert not verify_password("anything", "bcrypt$1$00$00")
    assert not verify_password("anything", "pbkdf2_sha256$1$zz$00")


def test_missing_account_still_spends_hashing_time_and_fails():
    assert verify_password_or_dummy("long-enough-password", None) is False
    assert verify_password_or_dummy("long-enough-password", hash_password("long-enough-password"))


def test_new_token_returns_raw_value_and_its_hash_only():
    raw, digest = new_token()
    assert len(raw) >= 43
    assert digest == token_hash(raw) != raw


@pytest.mark.parametrize("other", ["refresh", "logout"])
def test_only_one_sqlite_session_can_claim_the_same_pair(tmp_path, other):
    engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(User(email="race@example.com", password_digest=hash_password(PASSWORD),
                    email_verified_at=utcnow()))
        db.commit()
        pair = SessionService(db).login("race@example.com", PASSWORD)
    barrier = Barrier(2, timeout=10)

    def compete(operation):
        with Session(engine) as db:
            service = SessionService(db)
            revoke = service.repo.revoke_session

            def simultaneous_revoke(session, when):
                barrier.wait()
                return revoke(session, when)

            service.repo.revoke_session = simultaneous_revoke
            try:
                if operation == "logout":
                    service.logout(pair.access_token)
                else:
                    service.refresh(pair.refresh_token)
                return operation
            except AppError as error:
                assert error.code == ErrorCode.AUTH_SESSION_INVALID
                return None

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(compete, ["refresh", other]))
        with Session(engine) as db:
            active = list(db.scalars(select(AuthSession).where(AuthSession.revoked_at.is_(None))))
            assert results.count(None) == 1
            assert len(active) == results.count("refresh")
            logged_out = db.scalar(select(AuditEvent).where(AuditEvent.action == "auth.logged_out"))
            assert (logged_out is not None) == ("logout" in results)
            with pytest.raises(AppError):
                SessionService(db).refresh(pair.refresh_token)
    finally:
        engine.dispose()


def test_atomic_rotation_rechecks_epoch_after_loading_user(auth, db, monkeypatch):
    user = auth.register_verified()
    pair = auth.sessions.login(user.email, PASSWORD)
    repo = auth.sessions.repo
    revoke = repo.revoke_session

    def bump_before_rotation(session, when):
        db.execute(update(User).values(auth_epoch=User.auth_epoch + 1)
                   .execution_options(synchronize_session=False))
        return revoke(session, when)

    monkeypatch.setattr(repo, "revoke_session", bump_before_rotation)
    with pytest.raises(AppError) as error:
        auth.sessions.refresh(pair.refresh_token)
    assert error.value.code == ErrorCode.AUTH_SESSION_INVALID
    assert len(list(db.scalars(select(AuthSession)))) == 1
