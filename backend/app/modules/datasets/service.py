"""Validate normalized CSV rows and preserve immutable selection snapshots.

This module inspects Python syntax and policy only. It never executes CSV code.
"""

import hashlib
import json
import keyword
import math
import uuid

import pydantic_core
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.core.exceptions import AppError, ErrorCode
from app.modules.datasets.constants import (
    CANONICAL_FIELDS,
    DEFAULT_SCHEMA_VERSION,
    MAX_JSON_NESTING_DEPTH,
    MAX_ROWS,
    MAX_STORED_CSV_BYTES,
)
from app.modules.datasets.csv_import import ParsedCsv, map_csv, parse_csv
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.datasets.repository import DatasetRepository
from app.modules.sources.policy import SourcePolicyError, inspect_python
from app.modules.sources.repository import SourceRepository
from app.modules.sources.service import MAX_SOURCE_BYTES


def with_source_origin(row: dict, version: DatasetVersion) -> dict:
    """Resolve legacy row metadata without mutating an immutable dataset version."""
    linked = any(getattr(version, field, None) for field in (
        "reference_source_id", "reference_revision", "source_version_id", "reference_sha256"
    ))
    origin = row.get("source_origin")
    inferred = origin == "embedded" or (origin is None and bool(row.get("source_sha256")) and not linked)
    embedded = row.get("has_embedded_source", inferred) is True and origin != "reference"
    if origin is None:
        origin = "embedded" if embedded else ("reference" if linked else None)
    return {**row, "has_embedded_source": embedded, "source_origin": origin}


def _is_valid_utf8(value: str) -> bool:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _assert_valid_utf8_tree(value: object, *, max_depth: int = MAX_JSON_NESTING_DEPTH) -> None:
    pending: list[tuple[int, object]] = [(0, value)]
    active_containers: set[int] = set()
    while pending:
        depth, item = pending.pop()
        if depth < 0 and isinstance(item, int):
            active_containers.remove(item)
            continue
        if isinstance(item, str):
            if not _is_valid_utf8(item):
                raise ValueError("Invalid Unicode surrogate in dataset")
        elif isinstance(item, float):
            if not math.isfinite(item):
                raise ValueError("Non-finite JSON number")
        elif isinstance(item, (list, tuple)):
            next_depth = depth + 1
            if next_depth > max_depth:
                raise ValueError("JSON nesting depth exceeds maximum")
            obj_id = id(item)
            if obj_id in active_containers:
                raise ValueError("Circular reference detected")
            active_containers.add(obj_id)
            pending.append((-1, obj_id))
            for elem in item:
                pending.append((next_depth, elem))
        elif isinstance(item, dict):
            next_depth = depth + 1
            if next_depth > max_depth:
                raise ValueError("JSON nesting depth exceeds maximum")
            obj_id = id(item)
            if obj_id in active_containers:
                raise ValueError("Circular reference detected")
            active_containers.add(obj_id)
            pending.append((-1, obj_id))
            for key, val in item.items():
                if isinstance(key, str) and not _is_valid_utf8(key):
                    raise ValueError("Invalid Unicode surrogate in dataset")
                pending.append((next_depth, val))


def _assert_utf8_json_serializable(payload: object) -> None:
    _assert_valid_utf8_tree(payload, max_depth=MAX_JSON_NESTING_DEPTH + 2)
    try:
        json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("Dataset contains invalid UTF-8 sequences") from exc
    try:
        pydantic_core.to_json(payload)
    except pydantic_core.PydanticSerializationError as exc:
        raise ValueError("Dataset payload is not JSON serializable") from exc


def _strict_json(value: str):
    def reject_constant(_: str):
        raise ValueError("Non-finite JSON number")

    parsed = json.loads(value, parse_constant=reject_constant)
    _assert_valid_utf8_tree(parsed)
    return parsed


def _snapshot_hash(rows: list[dict], selected: list[int], source_id: uuid.UUID | None, revision: int | None,
                   *, original_sha256: str | None = None, mapping: dict | None = None) -> str:
    payload = {"rows": rows, "selected": selected, "source_id": str(source_id) if source_id else None, "revision": revision}
    if original_sha256 is not None:
        payload.update(original_sha256=original_sha256, mapping=mapping)
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def validate_rows(input_rows: list[dict], *, reference_code: str | None = None, reference_sha256: str | None = None) -> list[dict]:
    """Validate canonical rows from the CSV mapping stage; keep every source row."""
    seen_ids: set[str] = set()
    validated: list[dict] = []
    reference_names: set[str] | None = None
    reference_error: str | None = None
    reference_checked = False
    for raw in input_rows:
        number = raw["row_number"]
        reasons: list[str] = [raw["csv_error"]] if raw.get("csv_error") else []
        function_name = raw.get("function_name")
        task_id = raw.get("task_id")
        code = raw.get("python_source")
        expected = None
        expected_provenance = None
        input_data = None
        if not isinstance(function_name, str) or not function_name.strip():
            reasons.append("function_name is required")
            function_name = None
        elif not _is_valid_utf8(function_name):
            reasons.append("function_name must be valid UTF-8")
            function_name = None
        else:
            function_name = function_name.strip()
            if not function_name.isidentifier() or keyword.iskeyword(function_name):
                reasons.append("function_name must be a Python identifier")
        if task_id is not None:
            if not isinstance(task_id, str):
                reasons.append("task_id must be a string")
                task_id = None
            elif not _is_valid_utf8(task_id):
                reasons.append("task_id must be valid UTF-8")
                task_id = None
            elif task_id.strip():
                task_id = task_id.strip()
                if task_id in seen_ids:
                    reasons.append(f"Duplicate task_id {task_id}")
                seen_ids.add(task_id)
            else:
                task_id = None
        clean_meta: dict[str, str | None] = {}
        for field in ("description", "task_title", "difficulty"):
            val = raw.get(field)
            if val is None:
                clean_meta[field] = None
            elif not isinstance(val, str):
                reasons.append(f"{field} must be a string")
                clean_meta[field] = None
            elif not _is_valid_utf8(val):
                reasons.append(f"{field} must be valid UTF-8")
                clean_meta[field] = None
            else:
                clean_meta[field] = val
        for field in ("expected_output", "input_data"):
            if field in raw and raw[field] is not None:
                if not isinstance(raw[field], str):
                    reasons.append(f"{field} must be a JSON string")
                else:
                    try:
                        value = _strict_json(raw[field])
                    except (ValueError, RecursionError):
                        reasons.append(f"{field} must be valid JSON")
                    else:
                        if field == "expected_output":
                            expected = value
                            expected_provenance = "csv"
                        else:
                            input_data = value
        if code is not None and not isinstance(code, str):
            reasons.append("python_source must be a string")
            code = None
        code = code if code and code.strip() else None
        invalid_code_utf8 = bool(code and not _is_valid_utf8(code))
        if invalid_code_utf8:
            reasons.append("python_source must be valid UTF-8")
            code = None
        oversized_code = bool(code and len(code.encode("utf-8")) > MAX_SOURCE_BYTES)
        if oversized_code:
            reasons.append(f"python_source exceeds {MAX_SOURCE_BYTES} bytes")
        source = None if invalid_code_utf8 else (code or reference_code)
        source_sha256 = (
            hashlib.sha256(code.encode("utf-8")).hexdigest()
            if code and not oversized_code
            else (None if invalid_code_utf8 else reference_sha256)
        )
        if source and not oversized_code:
            source_error = False
            if code:
                try:
                    names = {item.name for item in inspect_python(code)}
                except SourcePolicyError as exc:
                    reasons.append(str(exc))
                    names = set()
                    source_error = True
            else:
                if not reference_checked:
                    if not _is_valid_utf8(source):
                        reference_error = "reference_code must be valid UTF-8"
                    else:
                        try:
                            reference_names = {item.name for item in inspect_python(source)}
                        except SourcePolicyError as exc:
                            reference_error = str(exc)
                    reference_checked = True
                names = reference_names or set()
                if reference_error:
                    reasons.append(reference_error)
                    source_error = True
            if function_name and function_name not in names and not source_error:
                origin = "embedded" if code else "reference"
                reasons.append(f"Function {function_name} not found in {origin} source")
        status = "invalid" if reasons else "valid" if source else "preview_only"
        validated.append({
            "row_number": number,
            "task_id": task_id,
            "function_name": function_name,
            "description": clean_meta["description"],
            "task_title": clean_meta["task_title"],
            "difficulty": clean_meta["difficulty"],
            "expected_output": expected,
            "expected_output_provenance": expected_provenance,
            "input_data": input_data,
            "status": status,
            "reasons": reasons if reasons else (["Reference source is required"] if not source else []),
            "has_embedded_source": bool(code),
            "source_origin": "embedded" if code else ("reference" if reference_code else None),
            "embedded_source_preview": code[:500] if code else None,
            "source_sha256": source_sha256 if status == "valid" else None,
            "runtime_status": "N/A",
            "runtime_reason": "Row is invalid" if reasons else "Untrusted execution is disabled" if source else "Reference source is required",
            "execution_enabled": False,
        })
    return validated


class DatasetService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = DatasetRepository(db)
        self.sources = SourceRepository(db)

    def preview_csv(
        self, owner_id: uuid.UUID, project_id: uuid.UUID, data: bytes,
        delimiter: str | None = None,
    ) -> ParsedCsv | None:
        if not self.repo.owned_project_exists(owner_id, project_id):
            return None
        return parse_csv(data, delimiter)

    def import_csv(
        self, owner_id: uuid.UUID, project_id: uuid.UUID, data: bytes, mapping: dict,
        delimiter: str | None = None, *, schema_version: str = DEFAULT_SCHEMA_VERSION,
    ) -> DatasetVersion | None:
        if not self.repo.owned_project_exists(owner_id, project_id):
            return None
        parsed = parse_csv(data, delimiter, mapping=mapping)
        resolved, rows = map_csv(parsed, mapping)
        return self._create(
            project_id, rows, schema_version, raw=data, mapping=resolved, delimiter=parsed.delimiter
        )

    def create(
        self, owner_id: uuid.UUID, project_id: uuid.UUID, rows: list[dict],
        *, schema_version: str = DEFAULT_SCHEMA_VERSION,
    ) -> DatasetVersion | None:
        if not self.repo.owned_project_exists(owner_id, project_id):
            return None
        return self._create(project_id, rows, schema_version)

    def _create(
        self, project_id: uuid.UUID, rows: list[dict], schema_version: str, *,
        raw: bytes | None = None, mapping: dict[str, str] | None = None,
        delimiter: str | None = None,
    ) -> DatasetVersion:
        schema_version = schema_version.strip()
        if not 1 <= len(schema_version) <= 64 or "\x00" in schema_version or not _is_valid_utf8(schema_version):
            raise AppError(ErrorCode.INPUT_INVALID, "Invalid schema version",
                           {"schema_version": "Use 1 to 64 UTF-8 characters"})
        if not rows or len(rows) > MAX_ROWS:
            raise ValueError(f"Dataset must contain 1 to {MAX_ROWS} rows")
        numbers = [row.get("row_number") for row in rows]
        if any(type(number) is not int or number < 2 for number in numbers) or len(numbers) != len(set(numbers)):
            raise ValueError("row_number must be a unique integer >= 2")
        allowed = CANONICAL_FIELDS | {"row_number"}
        if raw is not None:
            allowed |= {"csv_error"}
        if any(set(row) - allowed for row in rows):
            raise ValueError("Unknown CSV row field")
        _assert_valid_utf8_tree(rows, max_depth=MAX_JSON_NESTING_DEPTH + 2)
        normalized = json.loads(json.dumps(rows, ensure_ascii=False, allow_nan=False))
        _assert_valid_utf8_tree(normalized, max_depth=MAX_JSON_NESTING_DEPTH + 2)
        validated = validate_rows(normalized)
        _assert_utf8_json_serializable(validated)
        original_sha256 = hashlib.sha256(raw).hexdigest() if raw is not None else None
        sha256 = _snapshot_hash(normalized, [], None, None,
                                original_sha256=original_sha256, mapping=mapping)
        now = utcnow()
        dataset = Dataset(
            id=uuid.uuid4(), project_id=project_id, current_revision=1, created_at=now, updated_at=now,
            original_sha256=original_sha256,
            original_csv=raw if raw is not None and len(raw) <= MAX_STORED_CSV_BYTES else None,
        )
        version = DatasetVersion(
            id=uuid.uuid4(), dataset_id=dataset.id, revision=1, sha256=sha256,
            input_rows=normalized, rows=validated, selected_rows=[], created_at=now,
            mapping=mapping, delimiter=delimiter, schema_version=schema_version,
        )
        self.repo.add_dataset(dataset, version)
        self.db.commit()
        return version

    def get(self, owner_id: uuid.UUID, project_id: uuid.UUID, dataset_id: uuid.UUID, revision: int | None = None) -> DatasetVersion | None:
        dataset = self.repo.dataset(owner_id, project_id, dataset_id)
        return self.repo.version(dataset_id, revision if revision is not None else dataset.current_revision) if dataset else None

    def list_owned(self, owner_id: uuid.UUID, project_id: uuid.UUID) -> list[Dataset] | None:
        return self.repo.list_owned(owner_id, project_id) if self.repo.owned_project_exists(owner_id, project_id) else None

    def _next(self, dataset: Dataset, previous: DatasetVersion, *, rows: list[dict] | None = None, selected: list[int] | None = None, source_id: uuid.UUID | None = None, source_revision: int | None = None) -> DatasetVersion:
        now = utcnow()
        next_rows = rows if rows is not None else previous.rows
        next_selected = selected if selected is not None else previous.selected_rows
        next_source_id = source_id if source_id is not None else previous.reference_source_id
        next_source_revision = source_revision if source_revision is not None else previous.reference_revision
        _assert_utf8_json_serializable(next_rows)
        _assert_utf8_json_serializable(previous.input_rows)
        next_revision = dataset.current_revision + 1
        sha256 = _snapshot_hash(
            previous.input_rows, next_selected, next_source_id, next_source_revision,
            original_sha256=dataset.original_sha256, mapping=previous.mapping,
        )
        dataset.current_revision = next_revision
        dataset.updated_at = now
        version = DatasetVersion(
            id=uuid.uuid4(), dataset_id=dataset.id, revision=next_revision, sha256=sha256,
            input_rows=previous.input_rows, rows=next_rows, selected_rows=next_selected,
            reference_source_id=next_source_id, reference_revision=next_source_revision,
            mapping=previous.mapping, delimiter=previous.delimiter,
            schema_version=previous.schema_version, created_at=now,
        )
        self.repo.add_version(version)
        self.db.commit()
        return version

    def select(self, owner_id: uuid.UUID, project_id: uuid.UUID, dataset_id: uuid.UUID, row_numbers: list[int]) -> DatasetVersion | None:
        dataset = self.repo.dataset(owner_id, project_id, dataset_id, lock=True)
        if dataset is None:
            return None
        if not row_numbers:
            raise ValueError("Select at least one row")
        if len(row_numbers) != len(set(row_numbers)):
            raise ValueError("Duplicate selected row")
        previous = self.repo.version(dataset_id, dataset.current_revision)
        if previous is None:
            raise RuntimeError("Current dataset revision is missing")
        selectable = {row["row_number"] for row in previous.rows if row["status"] == "valid"}
        if not set(row_numbers) <= selectable:
            raise ValueError("One or more rows are not selectable")
        rows = [with_source_origin(row, previous) for row in previous.rows]
        return self._next(dataset, previous, rows=rows, selected=sorted(row_numbers))

    def link_reference(self, owner_id: uuid.UUID, project_id: uuid.UUID, dataset_id: uuid.UUID, source_id: uuid.UUID, revision: int) -> DatasetVersion | None:
        dataset = self.repo.dataset(owner_id, project_id, dataset_id, lock=True)
        if dataset is None or self.sources.source(owner_id, project_id, source_id) is None:
            return None
        source = self.sources.version(source_id, revision)
        if source is None:
            return None
        previous = self.repo.version(dataset_id, dataset.current_revision)
        if previous is None:
            raise RuntimeError("Current dataset revision is missing")
        rows = validate_rows(previous.input_rows, reference_code=source.code, reference_sha256=source.sha256)
        valid = {row["row_number"] for row in rows if row["status"] == "valid"}
        selected = [number for number in previous.selected_rows if number in valid]
        return self._next(dataset, previous, rows=rows, selected=selected, source_id=source_id, source_revision=revision)
