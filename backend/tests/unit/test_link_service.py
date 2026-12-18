from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.audit.models import AuditEvent
from app.modules.auth.link_service import LINK_TTL, AuthLinkService, LinkKind
from app.modules.auth.models import AuthToken
from app.modules.auth.repository import AuthRepository
from app.modules.auth.security import token_hash


def test_verification_is_sent_only_to_existing_unverified_accounts(auth, db, link_worker):
    links = AuthLinkService(db, link_worker.capture)
    links.send_verification("missing@example.com")
    auth.register_verified("verified@example.com")
    links.send_verification("verified@example.com")
    auth.register("pending@example.com")
    links.send_verification("PENDING@example.com")

    assert [item[1] for item in link_worker.outbox] == ["verified@example.com", "pending@example.com"]


def test_reset_is_sent_only_to_verified_accounts(auth, db, link_worker):
    links = AuthLinkService(db, link_worker.capture)
    auth.register("pending@example.com")
    links.send_password_reset("pending@example.com")
    links.send_password_reset("missing@example.com")
    auth.register_verified("verified@example.com")
    links.send_password_reset("verified@example.com")

    resets = [(email, valid_for) for kind, email, _, valid_for in link_worker.outbox if kind == "reset"]
    assert resets == [("verified@example.com", timedelta(minutes=30))]


def test_link_lifetimes_match_the_specification():
    assert LINK_TTL == {LinkKind.VERIFY: timedelta(hours=24), LinkKind.RESET: timedelta(minutes=30)}


@pytest.mark.parametrize("exception", [OSError, ValueError, RuntimeError])
@pytest.mark.parametrize("exhausted", [True, False])
def test_send_failure_rolls_back_and_only_final_attempt_records_failure(
    auth, db, engine, exception, exhausted
):
    user = auth.register()
    previous = auth.latest_link("verify")
    user_id = user.id

    def fail(kind, email, raw, ttl):
        assert db.scalar(select(AuthToken).where(AuthToken.token_hash == token_hash(raw)))
        raise exception("delivery failed")

    with pytest.raises(exception):
        AuthLinkService(db, fail, retries_exhausted=exhausted).send_verification(user.email)
    with Session(engine) as check:
        tokens = list(check.scalars(select(AuthToken)))
        assert len(tokens) == 1 and tokens[0].used_at is None
        assert tokens[0].token_hash == token_hash(previous)
        repo = AuthRepository(check)
        assert (repo.last_delivery_failure(user_id, "verify") is not None) == exhausted
        assert repo.last_delivery_failure(user_id, "reset") is None
        if exhausted:
            failure = check.scalar(select(AuditEvent).where(AuditEvent.action.like("%failed")))
            assert failure.action == "auth.verify_delivery_failed"
            assert failure.user_id == user_id and failure.resource_id is None
    auth.accounts.verify_email(previous)


def test_successful_reset_delivery_only_retires_previous_reset(auth, db, link_worker):
    user = auth.register_verified()
    links = AuthLinkService(db, link_worker.capture)
    links.send_password_reset(user.email)
    old = link_worker.latest("reset")
    links.send_password_reset(user.email)
    new = link_worker.latest("reset")
    assert old != new
    assert links.repo.token("reset", token_hash(old)).used_at is not None
    assert links.repo.token("reset", token_hash(new)).used_at is None
    assert links.repo.last_delivery_failure(user.id, "reset") is None
