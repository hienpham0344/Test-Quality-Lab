"""Field rules for the AUT input group (SRS Table 6, FR-AUT-001)."""

import re

from app.core.exceptions import AppError, ErrorCode

EMAIL_MAX_LENGTH = 320
PASSWORD_MIN_LENGTH = 12
PASSWORD_MAX_LENGTH = 1024
DISPLAY_NAME_MAX_LENGTH = 100
_LOCAL_PART = re.compile(r"[^@\s\x00-\x1f\x7f]{1,64}")
_DOMAIN_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def _valid_tld(label: str) -> bool:
    if label.startswith("xn--"):
        if label[4:].isdigit():
            return False
        try:
            decoded = label.encode("ascii").decode("idna")
        except UnicodeError:
            return False
        return decoded.isalnum() and not decoded.isdigit()
    return len(label) >= 2 and label.isalpha()


def invalid_input(fields: dict[str, str]) -> AppError:
    return AppError(ErrorCode.AUTH_INVALID_INPUT, "Invalid input", fields)


def email_error(email: str) -> str | None:
    normalized = email.strip().lower()
    local, _, domain = normalized.partition("@")
    labels = domain.split(".")
    if (
        len(normalized) > EMAIL_MAX_LENGTH
        or not _LOCAL_PART.fullmatch(local)
        or local.startswith(".")
        or local.endswith(".")
        or ".." in normalized
        or len(domain) > 255
        or len(labels) < 2
        or not all(_DOMAIN_LABEL.fullmatch(label) for label in labels)
        or not _valid_tld(labels[-1])
    ):
        return "Enter a valid email address"
    return None


def password_error(password: str) -> str | None:
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        return f"Password must contain {PASSWORD_MIN_LENGTH} to {PASSWORD_MAX_LENGTH} characters"
    return None


def normalize_email(email: str) -> str:
    """Lower-cased, trimmed email; raises AUTH_INVALID_INPUT when malformed."""
    error = email_error(email)
    if error:
        raise invalid_input({"email": error})
    return email.strip().lower()


def validate_password(password: str, field: str = "password") -> None:
    error = password_error(password)
    if error:
        raise invalid_input({field: error})


def clean_display_name(display_name: str | None) -> str | None:
    cleaned = (display_name or "").strip()
    return cleaned or None


def validate_registration(
    email: str, password: str, confirm_password: str, display_name: str | None
) -> tuple[str, str | None]:
    """Check every registration field at once and report all errors by field.

    Returns the normalized email and cleaned display name.
    """
    errors = {
        "email": email_error(email),
        "password": password_error(password),
        "confirm_password": None if password == confirm_password else "Passwords do not match",
        "display_name": None,
    }
    name = clean_display_name(display_name)
    if name is not None and len(name) > DISPLAY_NAME_MAX_LENGTH:
        errors["display_name"] = f"Display name must be at most {DISPLAY_NAME_MAX_LENGTH} characters"
    fields = {field: message for field, message in errors.items() if message}
    if fields:
        raise invalid_input(fields)
    return email.strip().lower(), name
