import pytest

from app.core.exceptions import AppError, ErrorCode
from app.modules.auth.validation import (
    DISPLAY_NAME_MAX_LENGTH,
    EMAIL_MAX_LENGTH,
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    clean_display_name,
    normalize_email,
    validate_password,
    validate_registration,
)


def test_normalize_email_trims_and_lowercases():
    assert normalize_email("  USER@Example.COM ") == "user@example.com"


@pytest.mark.parametrize("email", ["", "user", "user@", "@example.com", "a b@example.com", "user@example"])
def test_normalize_email_rejects_malformed_address_with_field_error(email):
    with pytest.raises(AppError) as error:
        normalize_email(email)
    assert error.value.code == ErrorCode.AUTH_INVALID_INPUT
    assert set(error.value.fields) == {"email"}


def test_normalize_email_rejects_address_longer_than_limit():
    with pytest.raises(AppError):
        normalize_email("a" * (EMAIL_MAX_LENGTH - len("@example.com") + 1) + "@example.com")


@pytest.mark.parametrize(
    "length,valid",
    [
        (PASSWORD_MIN_LENGTH - 1, False),
        (PASSWORD_MIN_LENGTH, True),
        (PASSWORD_MAX_LENGTH, True),
        (PASSWORD_MAX_LENGTH + 1, False),
    ],
)
def test_password_length_boundaries(length, valid):
    if valid:
        validate_password("x" * length)
    else:
        with pytest.raises(AppError) as error:
            validate_password("x" * length, field="new_password")
        assert set(error.value.fields) == {"new_password"}


def test_registration_reports_every_invalid_field_at_once():
    with pytest.raises(AppError) as error:
        validate_registration("bad", "short", "different", "x" * (DISPLAY_NAME_MAX_LENGTH + 1))
    assert error.value.code == ErrorCode.AUTH_INVALID_INPUT
    assert set(error.value.fields) == {"email", "password", "confirm_password", "display_name"}


def test_registration_returns_normalized_email_and_clean_display_name():
    assert validate_registration(
        " New@Example.com", "long-enough-password", "long-enough-password", "  Hoa  "
    ) == ("new@example.com", "Hoa")


@pytest.mark.parametrize("raw,expected", [(None, None), ("", None), ("   ", None), (" A ", "A")])
def test_blank_display_name_is_stored_as_none(raw, expected):
    assert clean_display_name(raw) == expected


@pytest.mark.parametrize("email", [
    ".user@example.org", "user.@example.org", "a..b@example.org", "x@y..org",
    "x@.example.org", "x@example.org.", "x@example", "x@@example.org", "x@a_b.org",
    "x@-label.org", "x@label-.org", "x@bad.-x.org", "x@☃.org", "x@a.1a",
    "x@a.123", "x@a.b", "x@a.xn--", "x@a.xn--a", "x@a.xn--1234",
    "x" * 65 + "@a.org", "x@" + "a" * 64 + ".org", "a@" + ("b" * 63 + ".") * 4 + "org",
])
def test_invalid_email_parts(email):
    with pytest.raises(AppError) as error:
        normalize_email(email)
    assert error.value.code == ErrorCode.AUTH_INVALID_INPUT
    assert "email" in error.value.fields


def test_email_exact_local_domain_and_total_limits_and_idn():
    email = "u" * 64 + "@" + ".".join(["a" * 63] * 4)
    assert len(email) == 320
    assert normalize_email(email) == email
    assert normalize_email(" A.B+TAG@MY-1.XN--P1AI ") == "a.b+tag@my-1.xn--p1ai"
