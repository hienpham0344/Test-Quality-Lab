"""Tier 1 category-partition happy-path API E2E tests for BE-01 (Unicode & JSON validation)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from helpers.client import E2EClient


def _list_datasets(client: E2EClient, project_id: str) -> list[dict[str, Any]]:
    return client.request(
        "GET", f"/api/v1/projects/{project_id}/datasets", expected_status=200
    ).json()


def _get_dataset_version(
    client: E2EClient, project_id: str, dataset_id: str, revision: int | None = None
) -> dict[str, Any]:
    path = (
        f"/api/v1/projects/{project_id}/datasets/{dataset_id}/versions/{revision}"
        if revision is not None
        else f"/api/v1/projects/{project_id}/datasets/{dataset_id}"
    )
    return client.request("GET", path, expected_status=200).json()


@pytest.mark.tier1
@pytest.mark.be01
def test_json_dataset_valid_vietnamese_emoji_and_nested_structures(
    client: E2EClient, project: dict
) -> None:
    """Valid Vietnamese diacritics, multi-byte emoji, surrogate pairs, and nested JSON persist cleanly."""
    project_id = project["id"]
    rows = [
        {
            "row_number": 2,
            "task_id": "VN-EMOJI-1",
            "task_title": "Kiểm tra dấu tiếng Việt và biểu tượng 😀🚀👨‍👩‍👧",
            "description": "Đảm bảo chuỗi Unicode nhiều byte (ă, â, đ, ê, ô, ơ, ư) nguyên vẹn",
            "function_name": "add",
            "python_source": "def add(a: int, b: int) -> int:\n    return a + b\n",
            "input_data": json.dumps(
                {
                    "nested": {"tiếng_việt": "Xin chào thế giới", "flags": [True, 2, "🧪"]},
                    "matrix": [[1, 2], [3, 4]],
                },
                ensure_ascii=False,
            ),
            "expected_output": r'"Xin chào \ud83d\ude00"',
        }
    ]

    created = client.create_dataset(project_id, rows)
    assert created["revision"] == 1
    assert len(created["rows"]) == 1

    row = created["rows"][0]
    assert row["status"] == "valid"
    assert row["reasons"] == []
    assert row["task_title"] == "Kiểm tra dấu tiếng Việt và biểu tượng 😀🚀👨‍👩‍👧"
    assert row["description"] == "Đảm bảo chuỗi Unicode nhiều byte (ă, â, đ, ê, ô, ơ, ư) nguyên vẹn"
    assert row["input_data"]["nested"]["tiếng_việt"] == "Xin chào thế giới"
    assert row["input_data"]["nested"]["flags"] == [True, 2, "🧪"]
    assert row["expected_output"] == "Xin chào 😀"

    fetched = _get_dataset_version(client, project_id, created["dataset_id"])
    assert fetched["sha256"] == created["sha256"]
    assert fetched["rows"] == created["rows"]

    selected = client.select_dataset_rows(project_id, created["dataset_id"], [2])
    assert selected["revision"] == 2
    assert selected["selected_rows"] == [2]


@pytest.mark.tier1
@pytest.mark.be01
def test_json_dataset_nested_lone_surrogate_row_isolation(
    client: E2EClient, project: dict
) -> None:
    """Lone surrogates inside row JSON strings isolate failing rows without breaking valid rows or GET."""
    project_id = project["id"]
    rows = [
        {
            "row_number": 2,
            "task_id": "VALID-1",
            "task_title": "Hàng hợp lệ ✅",
            "description": "Kiểm thử hợp lệ tiếng Việt",
            "function_name": "add",
            "python_source": "def add(a: int, b: int) -> int:\n    return a + b\n",
            "input_data": '{"a": 2, "b": 3}',
            "expected_output": "5",
        },
        {
            "row_number": 3,
            "task_id": "SURROGATE-DICT-VAL",
            "function_name": "add",
            "python_source": "def add(a: int, b: int) -> int:\n    return a + b\n",
            "input_data": r'{"nested": ["ok", "\ud800"]}',
            "expected_output": "5",
        },
        {
            "row_number": 4,
            "task_id": "SURROGATE-LIST-ITEM",
            "function_name": "add",
            "python_source": "def add(a: int, b: int) -> int:\n    return a + b\n",
            "input_data": '{"a": 1}',
            "expected_output": r'["ok", "\udc00"]',
        },
        {
            "row_number": 5,
            "task_id": "SURROGATE-DICT-KEY",
            "function_name": "add",
            "python_source": "def add(a: int, b: int) -> int:\n    return a + b\n",
            "input_data": r'{"\udfff": 1}',
            "expected_output": "1",
        },
    ]

    created = client.create_dataset(project_id, rows)
    by_row = {row["row_number"]: row for row in created["rows"]}

    assert by_row[2]["status"] == "valid"
    assert by_row[2]["expected_output"] == 5

    assert by_row[3]["status"] == "invalid"
    assert by_row[3]["input_data"] is None
    assert by_row[3]["runtime_reason"] == "Row is invalid"
    assert any("input_data must be valid JSON" in r for r in by_row[3]["reasons"])

    assert by_row[4]["status"] == "invalid"
    assert by_row[4]["expected_output"] is None
    assert by_row[4]["runtime_reason"] == "Row is invalid"
    assert any("expected_output must be valid JSON" in r for r in by_row[4]["reasons"])

    assert by_row[5]["status"] == "invalid"
    assert by_row[5]["input_data"] is None
    assert by_row[5]["runtime_reason"] == "Row is invalid"
    assert any("input_data must be valid JSON" in r for r in by_row[5]["reasons"])

    # Readback must serialize cleanly with zero 500 UnicodeEncodeError
    fetched = _get_dataset_version(client, project_id, created["dataset_id"])
    assert fetched["dataset_id"] == created["dataset_id"]
    listed = _list_datasets(client, project_id)
    assert len(listed) == 1


@pytest.mark.tier1
@pytest.mark.be01
def test_csv_preview_valid_utf8_vietnamese_non_persisting(
    client: E2EClient, project: dict
) -> None:
    """CSV preview decodes UTF-8 BOM, semicolon delimiter, Vietnamese, and emoji without DB writes."""
    project_id = project["id"]
    csv_text = (
        "\ufefffn;title;input;expected\n"
        'add;Phép cộng tiếng Việt 😀;"{""a"": 1, ""b"": 2}";3\n'
        'mul;Phép nhân 🚀;"{""a"": 3, ""b"": 4}";12\n'
    )
    resp = client.request(
        "POST",
        f"/api/v1/projects/{project_id}/datasets/preview",
        content=csv_text.encode("utf-8"),
        headers={"Content-Type": "text/csv"},
        expected_status=200,
    ).json()

    assert resp["headers"] == ["fn", "title", "input", "expected"]
    assert resp["delimiter"] == ";"
    assert resp["row_count"] == 2
    assert len(resp["preview_rows"]) == 2
    assert resp["preview_rows"][0]["values"][1] == "Phép cộng tiếng Việt 😀"
    assert resp["preview_rows"][1]["values"][1] == "Phép nhân 🚀"

    # Preview must not create any Dataset record in DB
    assert _list_datasets(client, project_id) == []


@pytest.mark.tier1
@pytest.mark.be01
def test_csv_import_vietnamese_and_row_surrogate_isolation(
    client: E2EClient, project: dict
) -> None:
    """CSV import preserves valid Vietnamese/emoji rows, isolates cell surrogates, and keeps revisions immutable."""
    project_id = project["id"]
    csv_lines = [
        "fn,title,code,input,expected",
        'add,Cộng hai số 🌟,"def add(a, b): return a + b","{""a"": 4, ""b"": 5}",9',
        r'add,Lỗi surrogate,"def add(a, b): return a + b","{""bad"": ""\ud800""}",0',
    ]
    csv_bytes = ("\n".join(csv_lines) + "\n").encode("utf-8")
    mapping = {
        "function_name": "fn",
        "task_title": "title",
        "python_source": "code",
        "input_data": "input",
        "expected_output": "expected",
    }

    imported = client.import_dataset_csv(project_id, csv_bytes, mapping)
    assert imported["revision"] == 1
    by_row = {row["row_number"]: row for row in imported["rows"]}

    assert by_row[2]["status"] == "valid"
    assert by_row[2]["task_title"] == "Cộng hai số 🌟"
    assert by_row[2]["input_data"] == {"a": 4, "b": 5}
    assert by_row[2]["expected_output"] == 9

    assert by_row[3]["status"] == "invalid"
    assert by_row[3]["input_data"] is None
    assert any("input_data must be valid JSON" in r for r in by_row[3]["reasons"])

    rev2 = client.select_dataset_rows(project_id, imported["dataset_id"], [2])
    assert rev2["revision"] == 2
    assert rev2["selected_rows"] == [2]

    rev1 = _get_dataset_version(client, project_id, imported["dataset_id"], revision=1)
    assert rev1["revision"] == 1
    assert rev1["selected_rows"] == []


@pytest.mark.tier1
@pytest.mark.be01
def test_dataset_reference_source_link_and_selection_flow(
    client: E2EClient, project: dict
) -> None:
    """Attaching a reference source promotes preview_only rows to valid and creates immutable revisions."""
    project_id = project["id"]
    source = client.create_source(
        project_id,
        "def add(a: int, b: int) -> int:\n    return a + b\n",
    )

    rev1 = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "REF-1",
                "task_title": "Tham chiếu nguồn tiếng Việt",
                "function_name": "add",
                "input_data": '{"a": 10, "b": 20}',
                "expected_output": "30",
            }
        ],
    )
    assert rev1["revision"] == 1
    assert rev1["rows"][0]["status"] == "preview_only"
    assert rev1["reference_source_id"] is None

    rev2 = client.set_dataset_reference(
        project_id, rev1["dataset_id"], source["source_id"], source["revision"]
    )
    assert rev2["revision"] == 2
    assert rev2["reference_source_id"] == source["source_id"]
    assert rev2["reference_revision"] == source["revision"]
    assert rev2["rows"][0]["status"] == "valid"

    rev3 = client.select_dataset_rows(project_id, rev1["dataset_id"], [2])
    assert rev3["revision"] == 3
    assert rev3["selected_rows"] == [2]

    stored_rev1 = _get_dataset_version(client, project_id, rev1["dataset_id"], revision=1)
    stored_rev3 = _get_dataset_version(client, project_id, rev1["dataset_id"], revision=3)
    assert stored_rev1["reference_source_id"] is None
    assert stored_rev1["selected_rows"] == []
    assert stored_rev3["selected_rows"] == [2]


@pytest.mark.tier1
@pytest.mark.be01
def test_dataset_json_nesting_at_max_depth_accepted(
    client: E2EClient, project: dict
) -> None:
    """Nested JSON inside row fields at exact depth boundary (200) is accepted and readable."""
    project_id = project["id"]
    depth_200 = ("[" * 200) + "1" + ("]" * 200)

    created = client.create_dataset(
        project_id,
        rows=[
            {
                "row_number": 2,
                "task_id": "DEPTH-200",
                "function_name": "add",
                "python_source": "def add(a: int, b: int) -> int:\n    return a + b\n",
                "expected_output": depth_200,
            }
        ],
    )
    assert created["rows"][0]["status"] == "valid"
    fetched = _get_dataset_version(client, project_id, created["dataset_id"])
    assert fetched["rows"][0]["status"] == "valid"
