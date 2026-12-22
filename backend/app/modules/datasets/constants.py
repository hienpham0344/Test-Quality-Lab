from app.core.srs_contracts import CSV_MAX_REQUEST_BYTES

DEFAULT_SCHEMA_VERSION = "csv-dataset/v1"
MAX_STORED_CSV_BYTES = CSV_MAX_REQUEST_BYTES
MAX_ROWS = 10_000
MAX_REQUEST_BYTES = CSV_MAX_REQUEST_BYTES
MAX_JSON_NESTING_DEPTH = 200
CANONICAL_FIELDS = frozenset({
    "task_id", "function_name", "python_source", "expected_output", "input_data",
    "description", "task_title", "difficulty",
})
