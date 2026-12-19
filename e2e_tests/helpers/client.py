"""Opaque-box HTTP, Mailpit, pipeline seeding, and CSV helpers for API E2E tests."""

from __future__ import annotations

import csv
import email as email_stdlib
import io
import json
import os
import re
import time
import urllib.parse
import uuid
from typing import Any

import httpx

DEFAULT_PASSWORD = "E2ETestPassword!123"
DEFAULT_SYSTEM_TEMPLATE = (
    "You are a concise Python pytest generator. Output only valid Python pytest code."
)
DEFAULT_USER_TEMPLATE = (
    "Target: {function_name}\n"
    "Signature: {function_signature}\n"
    "Code:\n{function_code}\n"
    "Cases:\n{csv_cases}\n"
)
DEFAULT_SCHEMA_VERSION = "pytest-module/v1"
DEFAULT_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"test_module": {"type": "string", "minLength": 1}},
    "required": ["test_module"],
    "additionalProperties": False,
}


def unique_email(prefix: str = "e2e") -> str:
    return f"{prefix}-{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}@example.com"


def _decode_raw_mime(raw_text: str) -> str:
    msg = email_stdlib.message_from_string(raw_text)
    parts: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype in ("text/plain", "text/html"):
                payload = part.get_payload(decode=True)
                if isinstance(payload, bytes):
                    parts.append(payload.decode("utf-8", errors="replace"))
    else:
        payload = msg.get_payload(decode=True)
        if isinstance(payload, bytes):
            parts.append(payload.decode("utf-8", errors="replace"))
        else:
            parts.append(raw_text)
    return "\n".join(parts) if parts else raw_text


def wait_for_mail_token(
    mailpit_url: str,
    recipient_email: str,
    subject_substring: str = "Verify",
    timeout: float = 30.0,
    poll_interval: float = 0.25,
) -> str:
    """Poll Mailpit for a recipient-matched message and extract `#token=...`."""
    base = mailpit_url.rstrip("/")
    deadline = time.monotonic() + timeout
    target_lower = recipient_email.strip().lower()
    subj_lower = subject_substring.strip().lower()

    with httpx.Client(timeout=10.0, trust_env=False) as http:
        while time.monotonic() < deadline:
            resp = http.get(f"{base}/api/v1/messages", params={"limit": 50})
            if resp.status_code == 200:
                messages = resp.json().get("messages") or []
                for msg in messages:
                    recipients = msg.get("To") or []
                    matches_recipient = any(
                        str(r.get("Address", "")).strip().lower() == target_lower
                        for r in recipients
                        if isinstance(r, dict)
                    )
                    subject = str(msg.get("Subject") or "")
                    if not matches_recipient or subj_lower not in subject.lower():
                        continue

                    msg_id = msg.get("ID")
                    if not msg_id:
                        continue

                    detail_resp = http.get(f"{base}/api/v1/message/{msg_id}")
                    body_candidates: list[str] = []
                    if detail_resp.status_code == 200:
                        detail = detail_resp.json()
                        if detail.get("Text"):
                            body_candidates.append(str(detail["Text"]))
                        if detail.get("HTML"):
                            body_candidates.append(str(detail["HTML"]))

                    raw_resp = http.get(f"{base}/api/v1/message/{msg_id}/raw")
                    if raw_resp.status_code == 200:
                        body_candidates.append(_decode_raw_mime(raw_resp.text))

                    for body in body_candidates:
                        match = re.search(r"#token=([^\s\"'<>]+)", body)
                        if match:
                            return urllib.parse.unquote(match.group(1))
            time.sleep(poll_interval)

    raise TimeoutError(
        f"Timed out after {timeout}s waiting for Mailpit '{subject_substring}' token for {recipient_email}"
    )


def parse_csv(text: str) -> tuple[list[str], list[dict[str, str]]]:
    """Parse RFC-4180 CSV text into (headers, rows_as_dicts)."""
    cleaned = text.lstrip("\ufeff")
    reader = csv.reader(io.StringIO(cleaned))
    rows = list(reader)
    if not rows:
        return [], []
    headers = rows[0]
    dict_rows = [
        {headers[i]: (row[i] if i < len(row) else "") for i in range(len(headers))}
        for row in rows[1:]
    ]
    return headers, dict_rows


class E2EClient:
    """Opaque-box HTTP client wrapping Test Quality Lab public API v1."""

    def __init__(
        self,
        api_url: str,
        mailpit_url: str,
        access_token: str | None = None,
        refresh_token: str | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.api_url = api_url.rstrip("/")
        self.mailpit_url = mailpit_url.rstrip("/")
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.http = httpx.Client(base_url=self.api_url, timeout=timeout, trust_env=False)

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> E2EClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
        if extra:
            headers.update(extra)
        return headers

    def request(
        self,
        method: str,
        path: str,
        *,
        expected_status: int | tuple[int, ...] | None = None,
        headers: dict[str, str] | None = None,
        **kwargs: Any,
    ) -> httpx.Response:
        full_path = path if path.startswith("/") else f"/{path}"
        resp = self.http.request(method, full_path, headers=self._headers(headers), **kwargs)
        if expected_status is not None:
            allowed = (
                (expected_status,)
                if isinstance(expected_status, int)
                else tuple(expected_status)
            )
            if resp.status_code not in allowed:
                raise AssertionError(
                    f"{method} {full_path} returned {resp.status_code} "
                    f"(expected {allowed}): {resp.text}"
                )
        return resp

    # --- System & Auth ---

    def health(self) -> dict[str, Any]:
        return self.request("GET", "/health", expected_status=200).json()

    def ready(self) -> dict[str, Any]:
        return self.request("GET", "/ready", expected_status=200).json()

    def system_info(self) -> dict[str, Any]:
        return self.request("GET", "/api/v1/system/info", expected_status=200).json()

    def register(
        self,
        email: str,
        password: str = DEFAULT_PASSWORD,
        *,
        confirm_password: str | None = None,
        display_name: str | None = "E2E User",
    ) -> httpx.Response:
        payload: dict[str, Any] = {
            "email": email,
            "password": password,
            "confirm_password": confirm_password or password,
        }
        if display_name is not None:
            payload["display_name"] = display_name
        return self.request("POST", "/api/v1/auth/register", json=payload)

    def verify_email(self, token: str) -> dict[str, Any]:
        return self.request(
            "POST",
            "/api/v1/auth/verify",
            json={"token": token},
            expected_status=200,
        ).json()

    def login(self, email: str, password: str = DEFAULT_PASSWORD) -> dict[str, Any]:
        data = self.request(
            "POST",
            "/api/v1/auth/login",
            json={"email": email, "password": password},
            expected_status=200,
        ).json()
        self.access_token = data["access_token"]
        self.refresh_token = data["refresh_token"]
        return data

    def refresh(self, refresh_token: str | None = None) -> dict[str, Any]:
        tok = refresh_token or self.refresh_token
        if not tok:
            raise ValueError("No refresh_token available")
        data = self.request(
            "POST",
            "/api/v1/auth/refresh",
            json={"token": tok},
            expected_status=200,
        ).json()
        self.access_token = data["access_token"]
        self.refresh_token = data["refresh_token"]
        return data

    def me(self) -> dict[str, Any]:
        return self.request("GET", "/api/v1/auth/me", expected_status=200).json()

    def register_verify_login(
        self,
        email: str | None = None,
        password: str = DEFAULT_PASSWORD,
        display_name: str = "E2E User",
    ) -> dict[str, Any]:
        target_email = email or unique_email("e2e-api")
        reg_resp = self.register(target_email, password, display_name=display_name)
        if reg_resp.status_code != 201:
            raise AssertionError(
                f"POST /api/v1/auth/register failed ({reg_resp.status_code}): {reg_resp.text}"
            )
        token = wait_for_mail_token(self.mailpit_url, target_email, "Verify")
        self.verify_email(token)
        tokens = self.login(target_email, password)
        return {"email": target_email, "password": password, **tokens}

    @classmethod
    def get_or_create_shared_user(
        cls,
        api_url: str,
        mailpit_url: str,
        shared_user_file: str | None = None,
    ) -> dict[str, Any]:
        """Return a shared verified user for the current run to stay well under 5/60s register limit."""
        file_path = shared_user_file or os.environ.get("E2E_SHARED_USER_FILE")
        if file_path and os.path.exists(file_path):
            try:
                with open(file_path, encoding="utf-8") as fh:
                    cached = json.load(fh)
                if cached.get("email") and cached.get("password"):
                    with cls(api_url, mailpit_url) as client:
                        tokens = client.login(cached["email"], cached["password"])
                    return {"email": cached["email"], "password": cached["password"], **tokens}
            except Exception:
                pass

        with cls(api_url, mailpit_url) as client:
            creds = client.register_verify_login(email=unique_email("e2e-shared"))

        if file_path:
            os.makedirs(os.path.dirname(file_path), exist_ok=True)
            with open(file_path, "w", encoding="utf-8") as fh:
                json.dump({"email": creds["email"], "password": creds["password"]}, fh)
        return creds

    # --- Projects, AI Config, Sources, Datasets ---

    def create_project(self, name: str, description: str | None = "E2E test project") -> dict[str, Any]:
        payload: dict[str, Any] = {"name": name}
        if description is not None:
            payload["description"] = description
        return self.request("POST", "/api/v1/projects", json=payload, expected_status=201).json()

    def configure_groq(
        self,
        project_id: str,
        api_key: str = "gsk_e2e_mock_secret_123456",
        default_model: str = "llama-3.3-70b-versatile",
        default_params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "api_key": api_key,
            "default_model": default_model,
            "default_params": default_params
            or {
                "temperature": 0.0,
                "max_tokens": 512,
                "top_p": 1.0,
                "timeout_seconds": 10.0,
            },
        }
        return self.request(
            "PUT",
            f"/api/v1/projects/{project_id}/ai-configs/groq",
            json=payload,
            expected_status=200,
        ).json()

    def create_source(self, project_id: str, code: str) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/sources",
            json={"code": code},
            expected_status=201,
        ).json()

    def create_source_version(self, project_id: str, source_id: str, code: str) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/sources/{source_id}/versions",
            json={"code": code},
            expected_status=201,
        ).json()

    def create_dataset(
        self,
        project_id: str,
        rows: list[dict[str, Any]],
        *,
        select_rows: list[int] | None = None,
        reference_source_id: str | None = None,
        reference_revision: int = 1,
    ) -> dict[str, Any]:
        version = self.request(
            "POST",
            f"/api/v1/projects/{project_id}/datasets",
            json={"rows": rows},
            expected_status=201,
        ).json()
        dataset_id = version["dataset_id"]
        if reference_source_id is not None:
            version = self.set_dataset_reference(
                project_id, dataset_id, reference_source_id, reference_revision
            )
        if select_rows is not None:
            version = self.select_dataset_rows(project_id, dataset_id, select_rows)
        return version

    def import_dataset_csv(
        self,
        project_id: str,
        csv_bytes: bytes,
        mapping: dict[str, str],
        *,
        delimiter: str | None = None,
        select_rows: list[int] | None = None,
        reference_source_id: str | None = None,
        reference_revision: int = 1,
    ) -> dict[str, Any]:
        params: dict[str, str] = {"mapping": json.dumps(mapping)}
        if delimiter is not None:
            params["delimiter"] = delimiter
        version = self.request(
            "POST",
            f"/api/v1/projects/{project_id}/datasets/import",
            params=params,
            content=csv_bytes,
            headers={"Content-Type": "text/csv"},
            expected_status=201,
        ).json()
        if reference_source_id is not None:
            version = self.set_dataset_reference(
                project_id, version["dataset_id"], reference_source_id, reference_revision
            )
        if select_rows is not None:
            version = self.select_dataset_rows(project_id, version["dataset_id"], select_rows)
        return version

    def select_dataset_rows(
        self, project_id: str, dataset_id: str, row_numbers: list[int]
    ) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/selection",
            json={"row_numbers": row_numbers},
            expected_status=200,
        ).json()

    def set_dataset_reference(
        self, project_id: str, dataset_id: str, source_id: str, revision: int = 1
    ) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/datasets/{dataset_id}/reference",
            json={"source_id": source_id, "revision": revision},
            expected_status=200,
        ).json()

    # --- Prompts ---

    def create_prompt_version(
        self,
        project_id: str,
        strategy: str,
        *,
        system_template: str = DEFAULT_SYSTEM_TEMPLATE,
        user_template: str = DEFAULT_USER_TEMPLATE,
        notes: str = "e2e",
        schema_version: str = DEFAULT_SCHEMA_VERSION,
        output_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/prompts/{strategy}/versions",
            json={
                "origin": "USER_CUSTOM",
                "schema_version": schema_version,
                "output_schema": output_schema or dict(DEFAULT_OUTPUT_SCHEMA),
                "system_template": system_template,
                "user_template": user_template,
                "notes": notes,
            },
            expected_status=201,
        ).json()

    def approve_prompt_version(
        self, project_id: str, strategy: str, version: int
    ) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/prompts/{strategy}/versions/{version}/approve",
            expected_status=200,
        ).json()

    def approve_prompts(
        self,
        project_id: str,
        strategies: tuple[str, ...] | list[str] = ("L1",),
        *,
        system_template: str = DEFAULT_SYSTEM_TEMPLATE,
        user_template: str = DEFAULT_USER_TEMPLATE,
        notes: str = "e2e",
        schema_version: str = DEFAULT_SCHEMA_VERSION,
        output_schema: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        approved: list[dict[str, Any]] = []
        for strategy in strategies:
            ver = self.create_prompt_version(
                project_id,
                strategy,
                system_template=system_template,
                user_template=user_template,
                notes=notes,
                schema_version=schema_version,
                output_schema=output_schema,
            )
            approved.append(self.approve_prompt_version(project_id, strategy, ver["version"]))
        return approved

    def finalize_prompt_bundle(
        self,
        project_id: str,
        strategies_payload: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        items = strategies_payload or [
            {
                "strategy": s,
                "origin": "USER_CUSTOM",
                "schema_version": DEFAULT_SCHEMA_VERSION,
                "output_schema": dict(DEFAULT_OUTPUT_SCHEMA),
                "system_template": DEFAULT_SYSTEM_TEMPLATE,
                "user_template": DEFAULT_USER_TEMPLATE,
                "review_notes": f"e2e {s}",
                "placeholder_verified": True,
            }
            for s in ("L1", "L2", "L3", "L4", "L5")
        ]
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/prompts/bundles/finalize",
            json={"strategies": items},
            expected_status=200,
        ).json()

    # --- Experiments & Snapshots ---

    def validate_experiment(self, project_id: str, config: dict[str, Any]) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/experiments/validate",
            json=config,
            expected_status=200,
        ).json()

    def create_experiment(
        self,
        project_id: str,
        name: str,
        config: dict[str, Any],
        description: str | None = "E2E experiment",
    ) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/experiments",
            json={"name": name, "description": description, "config": config},
            expected_status=201,
        ).json()

    def freeze_snapshot(self, project_id: str, experiment_id: str) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/experiments/{experiment_id}/snapshots",
            expected_status=201,
        ).json()

    def create_experiment_and_freeze(
        self,
        project_id: str,
        *,
        name: str,
        source_id: str,
        source_revision: int = 1,
        function_names: list[str],
        dataset_id: str | None = None,
        dataset_revision: int | None = None,
        selected_rows: list[int] | None = None,
        models: list[dict[str, str]] | None = None,
        strategies: list[str] | tuple[str, ...] = ("L1",),
        repeats: int = 1,
        parameters: dict[str, Any] | None = None,
        description: str | None = "E2E experiment",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        config: dict[str, Any] = {
            "source_id": source_id,
            "source_revision": source_revision,
            "function_names": function_names,
            "models": models or [{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
            "strategies": list(strategies),
            "repeats": repeats,
            "parameters": parameters
            or {
                "temperature": 0.0,
                "max_tokens": 512,
                "top_p": 1.0,
                "timeout_seconds": 10.0,
            },
        }
        if dataset_id is not None:
            config["dataset_id"] = dataset_id
            config["dataset_revision"] = dataset_revision or 1
        if selected_rows is not None:
            config["selected_rows"] = selected_rows

        experiment = self.create_experiment(project_id, name, config, description=description)
        snapshot = self.freeze_snapshot(project_id, experiment["id"])
        return experiment, snapshot

    # --- Generation ---

    def start_generation(
        self, project_id: str, snapshot_id: str, request_id: str | None = None
    ) -> dict[str, Any]:
        req_id = request_id or f"e2e-gen-{uuid.uuid4().hex[:12]}"
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/generation",
            json={"snapshot_id": snapshot_id, "request_id": req_id},
            expected_status=202,
        ).json()

    def get_generation_dashboard(self, project_id: str) -> dict[str, Any]:
        return self.request(
            "GET", f"/api/v1/projects/{project_id}/generation", expected_status=200
        ).json()

    def start_generation_and_wait(
        self,
        project_id: str,
        snapshot_id: str,
        request_id: str | None = None,
        timeout: float = 45.0,
        poll_interval: float = 0.5,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        launch = self.start_generation(project_id, snapshot_id, request_id=request_id)
        job_id = launch["job_id"]
        deadline = time.monotonic() + timeout
        terminal = {"COMPLETED", "FAILED", "CANCELLED"}

        while time.monotonic() < deadline:
            dash = self.get_generation_dashboard(project_id)
            job = next((j for j in dash.get("jobs", []) if j["id"] == job_id), None)
            if job and job.get("status") in terminal:
                runs = [r for r in dash.get("runs", []) if r.get("job_id") == job_id]
                return job, runs
            time.sleep(poll_interval)

        raise TimeoutError(f"Generation job {job_id} did not finish within {timeout}s")

    def get_run_artifacts(self, project_id: str, run_id: str) -> dict[str, Any]:
        return self.request(
            "GET",
            f"/api/v1/projects/{project_id}/generation/runs/{run_id}/artifacts",
            expected_status=200,
        ).json()

    # --- Executions ---

    def trigger_execution(
        self,
        project_id: str,
        *,
        suite_name: str = "E2E Execution",
        generation_run_id: str | None = None,
        source_id: str | None = None,
        dataset_id: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "suite_name": suite_name,
            "generation_run_id": generation_run_id,
        }
        if source_id is not None:
            payload["source_id"] = source_id
        if dataset_id is not None:
            payload["dataset_id"] = dataset_id
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/executions",
            json=payload,
            expected_status=201,
        ).json()

    def get_execution(self, project_id: str, execution_id: str) -> dict[str, Any]:
        return self.request(
            "GET",
            f"/api/v1/projects/{project_id}/executions/{execution_id}",
            expected_status=200,
        ).json()

    def list_executions(self, project_id: str) -> list[dict[str, Any]]:
        return self.request(
            "GET",
            f"/api/v1/projects/{project_id}/executions",
            expected_status=200,
        ).json()

    def trigger_execution_and_wait(
        self,
        project_id: str,
        *,
        generation_run_id: str | None = None,
        suite_name: str = "E2E Execution",
        source_id: str | None = None,
        dataset_id: str | None = None,
        timeout: float = 30.0,
        poll_interval: float = 0.4,
    ) -> dict[str, Any]:
        execution = self.trigger_execution(
            project_id,
            suite_name=suite_name,
            generation_run_id=generation_run_id,
            source_id=source_id,
            dataset_id=dataset_id,
        )
        execution_id = execution["id"]
        terminal = {"BLOCKED", "COMPLETED", "FAILED", "TIMEOUT", "CANCELLED"}
        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:
            current = self.get_execution(project_id, execution_id)
            if current.get("status") in terminal:
                return current
            time.sleep(poll_interval)

        raise TimeoutError(f"Execution {execution_id} did not reach terminal status in {timeout}s")

    # --- Evaluation ---

    def evaluate_run(
        self,
        project_id: str,
        run_id: str,
        payload: dict[str, Any] | None = None,
        *,
        execution_id: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {}
        eff_exec_id = execution_id or (payload.get("execution_id") if payload else None)
        if eff_exec_id is not None:
            body["execution_id"] = eff_exec_id
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/evaluate",
            json=body,
            expected_status=200,
        ).json()

    def get_run_evaluation(
        self, project_id: str, run_id: str, execution_id: str | None = None
    ) -> dict[str, Any]:
        params = {"execution_id": execution_id} if execution_id else None
        return self.request(
            "GET",
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}",
            params=params,
            expected_status=200,
        ).json()

    def get_assertion_reviews(self, project_id: str, run_id: str) -> dict[str, Any]:
        return self.request(
            "GET",
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/assertion-reviews",
            expected_status=200,
        ).json()

    def upsert_assertion_reviews(
        self, project_id: str, run_id: str, reviews: list[dict[str, Any]]
    ) -> dict[str, Any]:
        return self.request(
            "PUT",
            f"/api/v1/projects/{project_id}/evaluations/runs/{run_id}/assertion-reviews",
            json={"reviews": reviews},
            expected_status=200,
        ).json()

    # --- Reports & Audit ---

    def get_report_summary(self, project_id: str) -> dict[str, Any]:
        return self.request(
            "GET",
            f"/api/v1/projects/{project_id}/reports/summary",
            expected_status=200,
        ).json()

    def get_report_results(self, project_id: str, **params: Any) -> dict[str, Any]:
        clean = {k: v for k, v in params.items() if v is not None}
        return self.request(
            "GET",
            f"/api/v1/projects/{project_id}/reports/results",
            params=clean or None,
            expected_status=200,
        ).json()

    def get_strategy_summary(self, project_id: str, **params: Any) -> dict[str, Any]:
        clean = {k: v for k, v in params.items() if v is not None}
        return self.request(
            "GET",
            f"/api/v1/projects/{project_id}/reports/strategy-summary",
            params=clean or None,
            expected_status=200,
        ).json()

    def export_runs_csv(self, project_id: str, **params: Any) -> str:
        clean = {k: v for k, v in params.items() if v is not None}
        return self.request(
            "GET",
            f"/api/v1/projects/{project_id}/reports/exports/results.csv",
            params=clean or None,
            expected_status=200,
        ).text

    def export_strategy_comparison_csv(self, project_id: str, **params: Any) -> str:
        clean = {k: v for k, v in params.items() if v is not None}
        return self.request(
            "GET",
            f"/api/v1/projects/{project_id}/reports/exports/strategy-comparison.csv",
            params=clean or None,
            expected_status=200,
        ).text

    def delete_run(self, project_id: str, run_id: str) -> dict[str, Any]:
        return self.request(
            "DELETE",
            f"/api/v1/projects/{project_id}/reports/runs/{run_id}",
            expected_status=200,
        ).json()

    def get_integrity(self, project_id: str) -> dict[str, Any]:
        return self.request(
            "GET",
            f"/api/v1/projects/{project_id}/audit/integrity",
            expected_status=200,
        ).json()

    def cleanup_orphans(self, project_id: str, *, dry_run: bool = False) -> dict[str, Any]:
        return self.request(
            "POST",
            f"/api/v1/projects/{project_id}/audit/cleanup-orphans",
            params={"dry_run": str(dry_run).lower()},
            expected_status=200,
        ).json()
