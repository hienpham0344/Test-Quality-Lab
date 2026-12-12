"""Tier 2 boundary, negative, and fault-case API E2E tests for BE-01 (Unicode & JSON validation)."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

import pytest
from helpers.client import E2EClient

VALID_ADD_CODE = "def add(a: int, b: int) -> int:\n    return a + b\n"


def _list_datasets(client: E2EClient, project_id: str) -> list[dict[str, Any]]:
    return client.request(
        "GET", f"/api/v1/projects/{project_id}/datasets", expected_status=200
    ).json()


def _get_dataset(client: E2EClient, project_id: str, dataset_id: str) -> dict[str, Any]:
    return client.request(
        "GET", f"/api/v1/projects/{project_id}/datasets/{dataset_id}", expected_status=200
    ).json()


@pytest.fixture(scope="module")
def secondary_client(api_url: str, mailpit_url: str) -> E2EClient:
    shared_primary = os.environ.get("E2E_SHARED_USER_FILE")
    secondary_file = (
        str(Path(shared_primary).with_name("e2e_secondary_user.json"))
        if shared_primary
        else None
    )
    auth = E2EClient.get_or_create_shared_user(
        api_url, mailpit_url, shared_user_file=secondary_file
    )
    client = E2EClient(
        api_url=api_url,
        mailpit_url=mailpit_url,
        access_token=auth["access_token"],
        refresh_token=auth["refresh_token"],
    )
    try:
        yield client
    finally:
        client.close()


@pytest.mark.tier2
@pytest.mark.be01
def test_outer_json_lone_surrogate_rejects_422_zero_db_commit(
    client: E2EClient, project: dict
) -> None:
    """Outer HTTP JSON payloads with lone surrogates in values or nested keys reject 422 with 0 commits."""
    project_id = project["id"]
    payloads = [
        b'{"rows":[{"row_number":2,"function_name":"add","description":"\\ud800"}]}',
        b'{"rows":[{"row_number":2,"function_name":"add","task_title":"\\udfff"}]}',
        b'{"rows":[{"row_number":2,"function_name":"add","input_data":{"\\ud800":["\\udc00"]}}]}',
    ]

    for raw_body in payloads:
        resp = client.request(
            "POST",
            f"/api/v1/projects/{project_id}/datasets",
            content=raw_body,
            headers={"Content-Type": "application/json"},
            expected_status=422,
        )
        assert resp.json()["detail"]["code"] == "CSV_SCHEMA"

    assert _list_datasets(client, project_id) == []

    # Control: identical canonical nested-dict payload WITHOUT lone surrogates passes schema validation (201)
    control_resp = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets",
        content=b'{"rows":[{"row_number":2,"function_name":"add","input_data":{"ok":["ok"]}}]}',
        headers={"Content-Type": "application/json"},
        expected_status=201,
    )
    assert control_resp.json()["revision"] == 1
    assert len(_list_datasets(client, project_id)) == 1


@pytest.mark.tier2
@pytest.mark.be01
def test_outer_json_and_row_nonfinite_numbers_rejected_consistently(
    client: E2EClient, project: dict
) -> None:
    """Non-finite floats (NaN/Infinity/-Infinity) fail 422 at outer JSON and isolate rows in string cells."""
    project_id = project["id"]

    for token in (b"NaN", b"Infinity", b"-Infinity"):
        raw = b'{"rows":[{"row_number":2,"function_name":"add","expected_output":' + token + b"}]}"
        resp = client.request(
            "POST",
            f"/api/v1/projects/{project_id}/datasets",
            content=raw,
            headers={"Content-Type": "application/json"},
            expected_status=422,
        )
        assert resp.json()["detail"]["code"] == "CSV_SCHEMA"

    assert _list_datasets(client, project_id) == []

    # Row-level JSON string cells containing non-finite constants must mark rows invalid cleanly
    created = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "NAN-CELL",
                "function_name": "add",
                "python_source": VALID_ADD_CODE,
                "expected_output": "NaN",
            },
            {
                "row_number": 3,
                "task_id": "INF-CELL",
                "function_name": "add",
                "python_source": VALID_ADD_CODE,
                "input_data": '{"limit": Infinity}',
            },
            {
                "row_number": 4,
                "task_id": "NEG-INF-CELL",
                "function_name": "add",
                "python_source": VALID_ADD_CODE,
                "expected_output": "-Infinity",
            },
        ],
    )
    assert created["revision"] == 1
    for row in created["rows"]:
        assert row["status"] == "invalid"
        assert row["expected_output"] is None
        assert row["input_data"] is None
        assert any("must be valid JSON" in r for r in row["reasons"])

    sel_err = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets/{created['dataset_id']}/selection",
        json={"row_numbers": [2]},
        expected_status=422,
    )
    assert sel_err.json()["detail"]["code"] == "CSV_ROW_INVALID"
    assert _get_dataset(client, project_id, created["dataset_id"])["revision"] == 1


@pytest.mark.tier2
@pytest.mark.be01
def test_csv_preview_and_import_invalid_utf8_bytes_and_bad_mapping_zero_commit(
    client: E2EClient, project: dict
) -> None:
    """Invalid UTF-8 bytes, NUL bytes, and malformed/surrogate mapping JSON reject 422 without DB writes."""
    project_id = project["id"]
    bad_csv_samples = [
        b"fn,expected\nadd,\xff\xfe\n",
        b"fn,expected\nadd,\x00\n",
    ]
    valid_mapping = json.dumps({"function_name": "fn", "expected_output": "expected"})

    for raw_csv in bad_csv_samples:
        prev_resp = client.request(
            "POST",
            f"/api/v1/projects/{project_id}/datasets/preview",
            content=raw_csv,
            headers={"Content-Type": "text/csv"},
            expected_status=422,
        )
        assert prev_resp.json()["detail"]["code"] == "CSV_SCHEMA"

        imp_resp = client.request(
            "POST",
            f"/api/v1/projects/{project_id}/datasets/import",
            params={"mapping": valid_mapping},
            content=raw_csv,
            headers={"Content-Type": "text/csv"},
            expected_status=422,
        )
        assert imp_resp.json()["detail"]["code"] == "CSV_SCHEMA"

    good_csv = b"fn,expected\nadd,5\n"
    bad_mappings = [
        '{"function_name":"fn","\\ud800":"expected"}',
        '{"function_name":"fn","function_name":"fn"}',
        '{"expected_output":"expected"}',
        "{not-json",
    ]
    for bad_map in bad_mappings:
        resp = client.request(
            "POST",
            f"/api/v1/projects/{project_id}/datasets/import",
            params={"mapping": bad_map},
            content=good_csv,
            headers={"Content-Type": "text/csv"},
            expected_status=422,
        )
        assert resp.json()["detail"]["code"] == "CSV_SCHEMA"

    assert _list_datasets(client, project_id) == []


@pytest.mark.tier2
@pytest.mark.be01
def test_empty_whitespace_and_invalid_row_selection_preserves_revision(
    client: E2EClient, project: dict
) -> None:
    """Whitespace function_name/input_data mark rows invalid; invalid selection keeps revision unchanged."""
    project_id = project["id"]
    created = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "   ",
                "function_name": "   ",
                "python_source": VALID_ADD_CODE,
            },
            {
                "row_number": 3,
                "task_id": "   ",
                "function_name": "add",
                "python_source": VALID_ADD_CODE,
                "input_data": "   ",
                "expected_output": "5",
            },
            {
                "row_number": 4,
                "task_id": "   ",
                "function_name": "add",
                "python_source": VALID_ADD_CODE,
                "input_data": '{"a": 2, "b": 3}',
                "expected_output": "5",
            },
        ],
    )
    by_row = {row["row_number"]: row for row in created["rows"]}
    assert by_row[2]["status"] == "invalid"
    assert "function_name is required" in by_row[2]["reasons"]
    assert by_row[3]["status"] == "invalid"
    assert "input_data must be valid JSON" in by_row[3]["reasons"]
    assert by_row[4]["status"] == "valid"
    assert by_row[4]["task_id"] is None

    dataset_id = created["dataset_id"]
    for bad_selection in ([2], [3], [], [4, 4], [999]):
        resp = client.request(
            "POST",
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/selection",
            json={"row_numbers": bad_selection},
            expected_status=422,
        )
        assert resp.json()["detail"]["code"] == "CSV_ROW_INVALID"

    current = _get_dataset(client, project_id, dataset_id)
    assert current["revision"] == 1
    assert current["selected_rows"] == []


@pytest.mark.tier2
@pytest.mark.be01
def test_excessive_nesting_depth_isolated_and_wrong_media_type_rejected(
    client: E2EClient, project: dict
) -> None:
    """JSON nesting depth > 200 (depth 255) marks row invalid; wrong Content-Type returns 415."""
    project_id = project["id"]
    depth_255 = ("[" * 255) + "1" + ("]" * 255)

    created = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "DEPTH-255",
                "function_name": "add",
                "python_source": VALID_ADD_CODE,
                "expected_output": depth_255,
            }
        ],
    )
    assert created["rows"][0]["status"] == "invalid"
    assert created["rows"][0]["expected_output"] is None
    assert "expected_output must be valid JSON" in created["rows"][0]["reasons"]
    assert _get_dataset(client, project_id, created["dataset_id"])["revision"] == 1

    # Wrong media types must reject 415 with zero extra datasets
    r1 = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets",
        content=b"fn\nadd\n",
        headers={"Content-Type": "text/csv"},
        expected_status=415,
    )
    assert r1.json()["detail"]["code"] == "CSV_SCHEMA"

    r2 = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets/import",
        params={"mapping": '{"function_name":"fn"}'},
        content=b"{}",
        headers={"Content-Type": "application/json"},
        expected_status=415,
    )
    assert r2.json()["detail"]["code"] == "CSV_SCHEMA"

    r3 = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets/preview",
        content=b"{}",
        headers={"Content-Type": "application/json"},
        expected_status=415,
    )
    assert r3.json()["detail"]["code"] == "CSV_SCHEMA"
    assert len(_list_datasets(client, project_id)) == 1


@pytest.mark.tier2
@pytest.mark.be01
def test_cross_user_dataset_endpoints_return_404(
    client: E2EClient, secondary_client: E2EClient, project: dict
) -> None:
    """Secondary user cannot read or mutate primary user's project datasets (404 NOT_FOUND)."""
    project_id = project["id"]
    source = client.create_source(project_id, VALID_ADD_CODE)
    created = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "OWN-1",
                "function_name": "add",
                "python_source": VALID_ADD_CODE,
                "input_data": '{"a": 1, "b": 2}',
                "expected_output": "3",
            }
        ],
    )
    dataset_id = created["dataset_id"]

    calls = [
        ("GET", f"/api/v1/projects/{project_id}/datasets", {}),
        ("GET", f"/api/v1/projects/{project_id}/datasets/{dataset_id}", {}),
        ("GET", f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions/1", {}),
        (
            "POST",
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/selection",
            {"json": {"row_numbers": [2]}},
        ),
        (
            "POST",
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/reference",
            {"json": {"source_id": source["source_id"], "revision": 1}},
        ),
        (
            "POST",
            f"/api/v1/projects/{project_id}/datasets/preview",
            {"content": b"fn\nadd\n", "headers": {"Content-Type": "text/csv"}},
        ),
        (
            "POST",
            f"/api/v1/projects/{project_id}/datasets/import",
            {
                "params": {"mapping": '{"function_name":"fn"}'},
                "content": b"fn\nadd\n",
                "headers": {"Content-Type": "text/csv"},
            },
        ),
        (
            "POST",
            f"/api/v1/projects/{project_id}/datasets",
            {"json": {"rows": [{"row_number": 2, "function_name": "add"}]}},
        ),
        (
            "GET",
            f"/api/v1/projects/{project_id}/datasets/{uuid.uuid4()}",
            {},
        ),
    ]
    for method, path, kwargs in calls:
        resp = secondary_client.request(method, path, expected_status=404, **kwargs)
        assert resp.json()["detail"]["code"] == "NOT_FOUND"

    untouched = _get_dataset(client, project_id, dataset_id)
    assert untouched["revision"] == 1
    assert untouched["selected_rows"] == []
