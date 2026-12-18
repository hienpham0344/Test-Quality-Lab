"""SRS v1.2 constants shared across application boundaries."""

from datetime import timedelta
from enum import StrEnum

ACCESS_TOKEN_TTL = timedelta(hours=1)
REFRESH_TOKEN_TTL = timedelta(days=1)
CSV_MAX_REQUEST_BYTES = 20 * 1024 * 1024
PYTHON_SOURCE_MAX_BYTES = 1024 * 1024
MAX_TARGET_FUNCTIONS = 500
MAX_PLANNED_RUNS = 1000
LOG_AUDIT_RETENTION_DAYS = 90
BACKUP_RETENTION_DAYS = 30


class PromptOrigin(StrEnum):
    USER_CUSTOM = "USER_CUSTOM"
    LEGACY_UNKNOWN = "LEGACY_UNKNOWN"


class SourceOrigin(StrEnum):
    PASTE = "PASTE"
    FILE = "FILE"
    UNKNOWN = "UNKNOWN"


class DispatchState(StrEnum):
    PREPARED = "PREPARED"
    SENDING = "SENDING"
    SENT = "SENT"
    NOT_SENT = "NOT_SENT"
    UNKNOWN = "UNKNOWN"


class ExperimentInputMode(StrEnum):
    PYTHON_SOURCE = "PYTHON_SOURCE"
    PYTHON_AND_CSV = "PYTHON_AND_CSV"
    CSV_ONLY = "CSV_ONLY"
