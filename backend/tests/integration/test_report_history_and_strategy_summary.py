"""Run progress + history (#60, FR-RPT-001/003) and comparable L1-L5 summary (#61, FR-EVL-006, FR-RPT-004)."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.clock import utcnow
from app.infrastructure.database.base import Base
from app.infrastructure.database.session import get_db
from app.main import app
from app.modules.audit.models import AuditEvent
from app.modules.auth.dependencies import current_user
from app.modules.auth.models import User
from app.modules.evaluation.models import MetricRecord
from app.modules.experiments.models import Experiment, ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.generation.models import GenerationJob, GenerationRun
from app.modules.projects.service import ProjectService

T0 = datetime(2026, 11, 20, 8, 0, 0)
CONFIG = {"source_id": str(uuid.uuid4()), "source_revision": 1, "function_names": ["add"],
          "models": [{"provider": "groq", "model": "m"}], "strategies": ["L1"], "repeats": 1}


class Seed:
    def __init__(self, db: Session, project_id: uuid.UUID):
        self.db, self.project_id = db, project_id
        self.exp = Experiment(id=uuid.uuid4(), project_id=project_id, name="Exp A", description=None,
                              draft_config=CONFIG, latest_snapshot_number=0, created_at=T0, updated_at=T0)
        db.add(self.exp)
        db.flush()

    def snapshot(
        self,
        *,
        experiment: Experiment | None = None,
        source_sha="a" * 64,
        temperature=0.0,
        run_count=4,
        dataset_id: uuid.UUID | None = None,
        dataset_revision: int | None = None,
        dataset_sha256: str | None = None,
        frozen_selected_rows: list[int] | None = None,
        frozen_parameters: dict | None = ...,
    ) -> ExperimentSnapshot:
        exp = experiment or self.exp
        exp.latest_snapshot_number += 1
        params = {"temperature": temperature} if frozen_parameters is ... else frozen_parameters
        snap = ExperimentSnapshot(
            id=uuid.uuid4(), experiment_id=exp.id, project_id=self.project_id,
            snapshot_number=exp.latest_snapshot_number, source_id=uuid.uuid4(), source_revision=1,
            source_sha256=source_sha, frozen_code="", frozen_functions=[], frozen_models=[],
            dataset_id=dataset_id, dataset_revision=dataset_revision, dataset_sha256=dataset_sha256,
            frozen_selected_rows=frozen_selected_rows,
            frozen_parameters=params, frozen_prompts={}, repeats=1, run_count=run_count,
            snapshot_sha256="s" * 64, created_at=T0,
        )
        self.db.add(snap)
        self.db.flush()
        self.plan = ExperimentSnapshotRun(
            id=uuid.uuid4(), snapshot_id=snap.id, ordinal=0, function_name="add", function_line=1,
            provider="groq", model="m", strategy="L1", prompt_version=1, prompt_sha256="p" * 64,
            rendered_prompt_sha256="r" * 64, repeat_index=0, run_hash="h" * 64)
        self.db.add(self.plan)
        self.db.flush()
        return snap

    def job(self, snap, status="COMPLETED", updated=T0) -> GenerationJob:
        job = GenerationJob(id=uuid.uuid4(), project_id=self.project_id, snapshot_id=snap.id,
                            request_id=str(uuid.uuid4()), status=status, created_at=T0, updated_at=updated)
        self.db.add(job)
        self.db.flush()
        return job

    def run(self, job, snap, ordinal, strategy, status="COMPLETED", *, function="add", minutes=0,
            metrics=None, provenance: dict | None = None, provider: str = "groq", model: str = "m") -> GenerationRun:
        run = GenerationRun(
            id=uuid.uuid4(), job_id=job.id, project_id=self.project_id, snapshot_id=snap.id,
            snapshot_run_id=self.plan.id, ordinal=ordinal, function_name=function, provider=provider, model=model,
            strategy=strategy, repeat_index=0, status=status,
            created_at=T0 + timedelta(minutes=minutes), updated_at=T0 + timedelta(minutes=minutes),
            error_info={"code": "PROVIDER_TIMEOUT"} if status == "TIMEOUT" else None,
        )
        self.db.add(run)
        self.db.flush()
        for name, (state, value, num, den) in (metrics or {}).items():
            self.db.add(MetricRecord(
                id=uuid.uuid4(), project_id=self.project_id, snapshot_id=snap.id, run_id=run.id, metric_name=name,
                state=state, numeric_value=value, numerator=num, denominator=den,
                reason=None if state == "MEASURED" else "n/a", source_sha256=snap.source_sha256, details={},
                provenance=provenance, evaluated_at=T0))
        return run


@pytest.fixture
def report_api():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    owner, other = uuid.uuid4(), uuid.uuid4()
    with Session(engine) as db:
        db.add_all([User(id=owner, email="o@example.com", password_digest="x"),
                    User(id=other, email="x@example.com", password_digest="x")])
        db.commit()
        project_id = ProjectService(db).create(owner, "Reports", None).id
        other_project_id = ProjectService(db).create(other, "Other", None).id
    state = {"user": owner}

    def db_override():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = db_override
    app.dependency_overrides[current_user] = lambda: User(id=state["user"], email="a@b.c", password_digest="x")
    with TestClient(app) as client:
        yield {"client": client, "engine": engine, "project_id": project_id, "other_project_id": other_project_id,
               "owner": owner, "other": other, "state": state}
    app.dependency_overrides.clear()


def _seed_matrix(api):
    with Session(api["engine"]) as db:
        seed = Seed(db, api["project_id"])
        snap = seed.snapshot(run_count=4)
        job = seed.job(snap, status="RUNNING", updated=utcnow() - timedelta(hours=1))
        seed.run(job, snap, 0, "L1", "COMPLETED", minutes=1)
        seed.run(job, snap, 1, "L2", "TIMEOUT", minutes=2)
        seed.run(job, snap, 2, "L3", "RUNNING", minutes=3)
        db.commit()
        return snap.id, job.id


# ------------------------------------------------------------------ #60 progress

def test_progress_counts_positions_and_unconfirmed_worker(report_api):
    snap_id, job_id = _seed_matrix(report_api)
    res = report_api["client"].get(f"/api/v1/projects/{report_api['project_id']}/reports/progress",
                                   params={"snapshot_id": str(snap_id)})
    assert res.status_code == 200
    body = res.json()
    assert body["planned_runs"] == 4 and body["total_runs"] == 3
    assert body["by_status"]["COMPLETED"] == 1 and body["by_status"]["TIMEOUT"] == 1
    assert body["by_status"]["RUNNING"] == 1 and body["by_status"]["QUEUED"] == 0
    assert body["unconfirmed_jobs"] == [str(job_id)]
    assert "3 run(s) recorded for 4 planned" in body["mismatch_reason"] and "unconfirmed" in body["mismatch_reason"]
    assert [(r["ordinal"], r["strategy"], r["function_name"], r["repeat_index"]) for r in body["runs"]] == [
        (0, "L1", "add", 0), (1, "L2", "add", 0), (2, "L3", "add", 0)]
    assert body["updated_at"]

    whole = report_api["client"].get(f"/api/v1/projects/{report_api['project_id']}/reports/progress").json()
    assert whole["planned_runs"] == 4 and whole["total_runs"] == 3


def test_progress_empty_project_and_ownership(report_api):
    client = report_api["client"]
    empty = client.get(f"/api/v1/projects/{report_api['project_id']}/reports/progress").json()
    assert (empty["total_runs"], empty["planned_runs"], empty["mismatch_reason"], empty["runs"]) == (0, 0, None, [])
    assert client.get(f"/api/v1/projects/{report_api['project_id']}/reports/progress",
                      params={"snapshot_id": str(uuid.uuid4())}).status_code == 404
    assert client.get(f"/api/v1/projects/{report_api['other_project_id']}/reports/progress").status_code == 404


# ------------------------------------------------------------------ #60 history

def test_history_filters_pages_and_reports_total(report_api):
    _seed_matrix(report_api)
    client, url = report_api["client"], f"/api/v1/projects/{report_api['project_id']}/reports/history"
    everything = client.get(url)
    assert everything.status_code == 200 and everything.headers["X-Total-Count"] == "3"
    assert [r["strategy"] for r in everything.json()] == ["L3", "L2", "L1"]  # newest first
    first = everything.json()[1]
    assert first["experiment_name"] == "Exp A" and first["error_code"] == "PROVIDER_TIMEOUT"

    timeout = client.get(url, params={"status": "timeout"})
    assert [r["strategy"] for r in timeout.json()] == ["L2"] and timeout.headers["X-Total-Count"] == "1"
    page = client.get(url, params={"limit": 1, "offset": 1})
    assert [r["strategy"] for r in page.json()] == ["L2"] and page.headers["X-Total-Count"] == "3"
    dated = client.get(url, params={"from": "2026-11-20T08:01:30", "to": "2026-11-20"})
    assert [r["strategy"] for r in dated.json()] == ["L3", "L2"]
    assert client.get(url, params={"strategy": "L5"}).json() == []
    assert client.get(url, params={"function_name": "missing"}).headers["X-Total-Count"] == "0"


@pytest.mark.parametrize(("params", "field"), [
    ({"status": "DONE"}, "status"), ({"strategy": "L9"}, "strategy"), ({"from": "yesterday"}, "from"),
    ({"from": "2026-11-21", "to": "2026-11-20"}, "from"), ({"limit": 0}, "limit"), ({"limit": 201}, "limit"),
    ({"offset": -1}, "offset"),
])
def test_history_rejects_invalid_filters(report_api, params, field):
    res = report_api["client"].get(f"/api/v1/projects/{report_api['project_id']}/reports/history", params=params)
    assert res.status_code == 422 and res.json()["detail"]["code"] == "INPUT_INVALID"
    assert field in res.json()["detail"]["fields"]


def test_history_never_exposes_other_owners(report_api):
    _seed_matrix(report_api)
    report_api["state"]["user"] = report_api["other"]
    client = report_api["client"]
    assert client.get(f"/api/v1/projects/{report_api['project_id']}/reports/history").status_code == 404
    own = client.get(f"/api/v1/projects/{report_api['other_project_id']}/reports/history")
    assert own.status_code == 200 and own.json() == [] and own.headers["X-Total-Count"] == "0"


# ------------------------------------------------------------------ #61 strategy summary

def M(value, num=None, den=None):  # noqa: N802 — short helper for measured metrics
    return ("MEASURED", value, num, den)


def test_strategy_summary_pools_same_conditions_with_sample_counts(report_api):
    full_prov = {"evaluator_version": "tql-evaluator/1.1.0", "inputs": {"execution_id": None}}
    with Session(report_api["engine"]) as db:
        seed = Seed(db, report_api["project_id"])
        snap = seed.snapshot(dataset_id=uuid.uuid4(), dataset_revision=1, dataset_sha256="d" * 64)
        job = seed.job(snap)
        seed.run(job, snap, 0, "L1", metrics={"line_coverage": M(50.0, 3, 6), "syntax_validity": M(100.0, 1, 1)},
                 provenance=full_prov)
        seed.run(job, snap, 1, "L1", metrics={"line_coverage": M(100.0, 6, 6), "syntax_validity": M(0.0, 0, 1)},
                 provenance=full_prov)
        seed.run(job, snap, 2, "L2", metrics={"line_coverage": M(0.0, 0, 6),
                                              "syntax_validity": ("N/A", None, None, None)},
                 provenance=full_prov)
        seed.run(job, snap, 3, "L2", "TIMEOUT", metrics={"line_coverage": ("TIMEOUT", None, None, None)},
                 provenance=full_prov)
        seed.run(job, snap, 4, "L3")  # never evaluated (0 MetricRecord rows)
        db.commit()
        snap_id = str(snap.id)
    body = report_api["client"].get(f"/api/v1/projects/{report_api['project_id']}/reports/strategy-summary").json()
    assert body["total_runs"] == 5 and "no strategy is declared better" in body["methodology"]
    assert body["missing_provenance_fields"] == []
    assert len(body["provenance_conditions"]) == 1
    assert body["provenance_conditions"][0]["snapshot_id"] == snap_id
    assert body["provenance_conditions"][0]["dataset_sha256"] == "d" * 64
    assert body["provenance_conditions"][0]["dataset_revision"] == 1
    [group] = body["groups"]
    assert (group["provider"], group["model"], group["function_name"]) == ("groq", "m", "add")
    assert group["status"] == "COMPARABLE" and group["strategies_with_valid_samples"] == ["L1", "L2"]
    assert group["missing_provenance_fields"] == []
    assert group["provenance_conditions"] == body["provenance_conditions"]
    rows = {row["strategy"]: row for row in group["strategies"]}
    l1_cov = next(c for c in rows["L1"]["metrics"] if c["metric"] == "line_coverage")
    assert (l1_cov["valid_samples"], l1_cov["mean"], l1_cov["min"], l1_cov["max"]) == (2, 75.0, 50.0, 100.0)
    assert (l1_cov["pooled_numerator"], l1_cov["pooled_denominator"], l1_cov["pooled_value"]) == (9, 12, 75.0)
    l2_cov = next(c for c in rows["L2"]["metrics"] if c["metric"] == "line_coverage")
    assert l2_cov["valid_samples"] == 1 and l2_cov["mean"] == 0.0 and l2_cov["excluded"] == {"TIMEOUT": 1}
    l2_syntax = next(c for c in rows["L2"]["metrics"] if c["metric"] == "syntax_validity")
    assert l2_syntax["excluded"] == {"N/A": 1, "NOT_EVALUATED": 1} and l2_syntax["mean"] is None
    l3_cov = next(c for c in rows["L3"]["metrics"] if c["metric"] == "line_coverage")
    assert l3_cov["valid_samples"] == 0 and l3_cov["excluded"] == {"NOT_EVALUATED": 1}
    assert rows["L2"]["runs"] == 2 and rows["L2"]["completed_runs"] == 1


def test_strategy_summary_refuses_to_pool_mixed_conditions(report_api):
    with Session(report_api["engine"]) as db:
        seed = Seed(db, report_api["project_id"])
        cold, warm = seed.snapshot(temperature=0.0), seed.snapshot(temperature=0.7)
        seed.run(seed.job(cold), cold, 0, "L1", metrics={"line_coverage": M(50.0, 1, 2)})
        seed.run(seed.job(warm), warm, 0, "L2", metrics={"line_coverage": M(100.0, 2, 2)})
        db.commit()
        cold_id = cold.id
    client, url = report_api["client"], f"/api/v1/projects/{report_api['project_id']}/reports/strategy-summary"
    [group] = client.get(url).json()["groups"]
    assert group["status"] == "INCOMPARABLE" and len(group["condition_keys"]) == 2
    assert len(group["provenance_conditions"]) == 2
    assert "dataset_sha256" in group["missing_provenance_fields"]
    assert "metric_records.provenance" in group["missing_provenance_fields"]
    assert "not pooled" in group["reasons"][0]
    cells = [c for row in group["strategies"] for c in row["metrics"] if c["metric"] == "line_coverage"]
    assert all(c["mean"] is None and c["pooled_value"] is None for c in cells)
    assert all(c["valid_samples"] == 1 for c in cells)  # counts stay visible

    [single] = client.get(url, params={"snapshot_id": str(cold_id)}).json()["groups"]
    assert single["status"] == "INSUFFICIENT_EVIDENCE" and "Fewer than two strategies" in single["reasons"][0]


def test_strategy_summary_scope_and_empty_state(report_api):
    client = report_api["client"]
    empty = client.get(f"/api/v1/projects/{report_api['project_id']}/reports/strategy-summary").json()
    assert empty["groups"] == [] and empty["total_runs"] == 0
    assert empty["provenance_conditions"] == [] and empty["missing_provenance_fields"] == []
    assert client.get(f"/api/v1/projects/{report_api['other_project_id']}/reports/strategy-summary").status_code == 404
    assert client.get(f"/api/v1/projects/{report_api['project_id']}/reports/strategy-summary",
                      params={"snapshot_id": str(uuid.uuid4())}).status_code == 404


def test_strategy_summary_filters_by_experiment_id_and_snapshot_ids(report_api):
    full_prov = {"evaluator_version": "tql-evaluator/1.1.0"}
    with Session(report_api["engine"]) as db:
        seed = Seed(db, report_api["project_id"])
        exp_b = Experiment(id=uuid.uuid4(), project_id=report_api["project_id"], name="Exp B", description=None,
                           draft_config=CONFIG, latest_snapshot_number=0, created_at=T0, updated_at=T0)
        exp_empty = Experiment(id=uuid.uuid4(), project_id=report_api["project_id"], name="Exp Empty", description=None,
                               draft_config=CONFIG, latest_snapshot_number=0, created_at=T0, updated_at=T0)
        db.add_all([exp_b, exp_empty])
        db.flush()

        snap_a1 = seed.snapshot(dataset_id=uuid.uuid4(), dataset_revision=1, dataset_sha256="d" * 64)
        snap_a2 = seed.snapshot(dataset_id=uuid.uuid4(), dataset_revision=1, dataset_sha256="d" * 64)
        snap_b1 = seed.snapshot(experiment=exp_b, dataset_id=uuid.uuid4(), dataset_revision=2, dataset_sha256="e" * 64)
        seed.run(seed.job(snap_a1), snap_a1, 0, "L1", metrics={"line_coverage": M(50.0, 1, 2)}, provenance=full_prov)
        seed.run(seed.job(snap_a2), snap_a2, 0, "L2", metrics={"line_coverage": M(100.0, 2, 2)}, provenance=full_prov)
        seed.run(seed.job(snap_b1), snap_b1, 0, "L4", metrics={"line_coverage": M(75.0, 3, 4)}, provenance=full_prov)
        db.commit()

        exp_a_id, exp_b_id, exp_empty_id = seed.exp.id, exp_b.id, exp_empty.id
        snap_a1_id, snap_a2_id, snap_b1_id = snap_a1.id, snap_a2.id, snap_b1.id

        # Foreign snapshot for 404 check
        other_seed = Seed(db, report_api["other_project_id"])
        foreign_snap = other_seed.snapshot()
        db.commit()
        foreign_snap_id = foreign_snap.id

    client = report_api["client"]
    url = f"/api/v1/projects/{report_api['project_id']}/reports/strategy-summary"

    # Filter by experiment_id -> pools snap_a1 + snap_a2 with identical provenance!
    res_exp_a = client.get(url, params={"experiment_id": str(exp_a_id)})
    assert res_exp_a.status_code == 200
    body_a = res_exp_a.json()
    assert body_a["experiment_id"] == str(exp_a_id)
    assert body_a["total_runs"] == 2
    assert body_a["groups"][0]["status"] == "COMPARABLE"
    assert body_a["groups"][0]["strategies_with_valid_samples"] == ["L1", "L2"]

    # Filter by repeated snapshot_ids
    res_snaps = client.get(url, params=[("snapshot_ids", str(snap_a1_id)), ("snapshot_ids", str(snap_b1_id))])
    assert res_snaps.status_code == 200
    body_snaps = res_snaps.json()
    assert body_snaps["snapshot_ids"] == [str(snap_a1_id), str(snap_b1_id)]
    assert body_snaps["total_runs"] == 2
    assert body_snaps["groups"][0]["status"] == "INCOMPARABLE"

    # Combined experiment_id + snapshot_ids intersects filters
    res_inter = client.get(
        url,
        params=[("experiment_id", str(exp_a_id)), ("snapshot_ids", str(snap_a1_id)), ("snapshot_ids", str(snap_b1_id))],
    )
    assert res_inter.status_code == 200
    assert res_inter.json()["total_runs"] == 1
    assert res_inter.json()["groups"][0]["status"] == "INSUFFICIENT_EVIDENCE"

    # Empty experiment returns 200 with 0 runs
    res_empty = client.get(url, params={"experiment_id": str(exp_empty_id)})
    assert res_empty.status_code == 200
    assert res_empty.json()["total_runs"] == 0 and res_empty.json()["groups"] == []

    # Unknown / foreign experiment_id or snapshot_ids -> 404
    assert client.get(url, params={"experiment_id": str(uuid.uuid4())}).status_code == 404
    assert client.get(url, params=[("snapshot_ids", str(foreign_snap_id))]).status_code == 404
    assert client.get(url, params=[("snapshot_ids", str(snap_a1_id)), ("snapshot_ids", str(uuid.uuid4()))]).status_code == 404
    assert exp_b_id != exp_a_id and snap_a2_id != snap_a1_id


@pytest.mark.parametrize(
    ("missing_kind", "expected_field"),
    [
        ("source_sha256", "source_sha256"),
        ("dataset_sha256", "dataset_sha256"),
        ("frozen_parameters", "frozen_parameters"),
        ("metric_provenance", "metric_records.provenance"),
    ],
)
def test_strategy_summary_reports_insufficient_evidence_when_provenance_missing(
    report_api, missing_kind, expected_field
):
    full_prov = {"evaluator_version": "tql-evaluator/1.1.0"}
    with Session(report_api["engine"]) as db:
        seed = Seed(db, report_api["project_id"])
        snap = seed.snapshot(
            source_sha="" if missing_kind == "source_sha256" else "a" * 64,
            dataset_id=uuid.uuid4(),
            dataset_revision=1,
            dataset_sha256=None if missing_kind == "dataset_sha256" else "d" * 64,
            frozen_parameters=None if missing_kind == "frozen_parameters" else {"temperature": 0.0},
        )
        job = seed.job(snap)
        rec_prov = None if missing_kind == "metric_provenance" else full_prov
        seed.run(job, snap, 0, "L1", metrics={"line_coverage": M(50.0, 1, 2)}, provenance=rec_prov)
        seed.run(job, snap, 1, "L2", metrics={"line_coverage": M(100.0, 2, 2)}, provenance=rec_prov)
        db.commit()

    body = report_api["client"].get(
        f"/api/v1/projects/{report_api['project_id']}/reports/strategy-summary"
    ).json()
    assert body["missing_provenance_fields"] == [expected_field]
    [group] = body["groups"]
    assert group["status"] == "INSUFFICIENT_EVIDENCE"
    assert group["missing_provenance_fields"] == [expected_field]
    assert any("Missing provenance fields" in r for r in group["reasons"])
    assert len(group["provenance_conditions"]) == 1
    cells = [c for row in group["strategies"] for c in row["metrics"] if c["metric"] == "line_coverage"]
    assert all(c["valid_samples"] == 1 for c in cells)
    assert all(c["mean"] is None and c["pooled_value"] is None for c in cells)


def test_strategy_summary_exposes_provenance_conditions_and_mixed_edge_cases(report_api):
    with Session(report_api["engine"]) as db:
        seed = Seed(db, report_api["project_id"])
        snap = seed.snapshot(dataset_id=uuid.uuid4(), dataset_revision=2, dataset_sha256=None)
        job = seed.job(snap)
        # 0 measured samples AND missing dataset_sha256 -> INSUFFICIENT_EVIDENCE with both reasons
        seed.run(job, snap, 0, "L1", "FAILED", metrics={"line_coverage": ("FAILED", None, None, None)}, provenance=None)
        db.commit()

    body = report_api["client"].get(
        f"/api/v1/projects/{report_api['project_id']}/reports/strategy-summary"
    ).json()
    [group] = body["groups"]
    assert group["status"] == "INSUFFICIENT_EVIDENCE"
    assert group["missing_provenance_fields"] == ["dataset_sha256", "metric_records.provenance"]
    assert any("Fewer than two strategies" in r for r in group["reasons"])
    assert any("Missing provenance fields" in r for r in group["reasons"])
    assert group["provenance_conditions"][0]["dataset_revision"] == 2
    assert group["provenance_conditions"][0]["dataset_sha256"] is None


def test_strategy_summary_distinguishes_disjoint_frozen_selected_rows(report_api):
    """GAP-2: Snapshots on the same DatasetVersion with disjoint frozen_selected_rows must get distinct condition_keys and INCOMPARABLE."""
    full_prov = {"evaluator_version": "tql-evaluator/1.1.0"}
    ds_id = uuid.uuid4()
    with Session(report_api["engine"]) as db:
        seed = Seed(db, report_api["project_id"])
        snap_rows_2 = seed.snapshot(
            dataset_id=ds_id,
            dataset_revision=1,
            dataset_sha256="d" * 64,
            frozen_selected_rows=[2],
        )
        snap_rows_3 = seed.snapshot(
            dataset_id=ds_id,
            dataset_revision=1,
            dataset_sha256="d" * 64,
            frozen_selected_rows=[3],
        )
        seed.run(seed.job(snap_rows_2), snap_rows_2, 0, "L1", metrics={"line_coverage": M(50.0, 1, 2)}, provenance=full_prov)
        seed.run(seed.job(snap_rows_3), snap_rows_3, 0, "L2", metrics={"line_coverage": M(100.0, 2, 2)}, provenance=full_prov)

        # Same selected row subset in different order ([2, 4] vs [4, 2]) in a separate experiment shares condition_key
        exp_same = Experiment(
            id=uuid.uuid4(),
            project_id=report_api["project_id"],
            name="Exp Same Rows",
            description=None,
            draft_config=CONFIG,
            latest_snapshot_number=0,
            created_at=T0,
            updated_at=T0,
        )
        db.add(exp_same)
        db.flush()
        snap_24 = seed.snapshot(
            experiment=exp_same,
            dataset_id=ds_id,
            dataset_revision=1,
            dataset_sha256="d" * 64,
            frozen_selected_rows=[2, 4],
        )
        snap_42 = seed.snapshot(
            experiment=exp_same,
            dataset_id=ds_id,
            dataset_revision=1,
            dataset_sha256="d" * 64,
            frozen_selected_rows=[4, 2],
        )
        seed.run(seed.job(snap_24), snap_24, 0, "L1", metrics={"line_coverage": M(50.0, 1, 2)}, provenance=full_prov)
        seed.run(seed.job(snap_42), snap_42, 0, "L2", metrics={"line_coverage": M(100.0, 2, 2)}, provenance=full_prov)
        db.commit()
        disjoint_exp_id = seed.exp.id
        same_exp_id = exp_same.id

    client = report_api["client"]
    url = f"/api/v1/projects/{report_api['project_id']}/reports/strategy-summary"

    disjoint_body = client.get(url, params={"experiment_id": str(disjoint_exp_id)}).json()
    [disjoint_group] = disjoint_body["groups"]
    assert disjoint_group["status"] == "INCOMPARABLE"
    assert len(disjoint_group["condition_keys"]) == 2
    assert {tuple(c["frozen_selected_rows"]) for c in disjoint_group["provenance_conditions"]} == {(2,), (3,)}
    cells = [c for row in disjoint_group["strategies"] for c in row["metrics"] if c["metric"] == "line_coverage"]
    assert all(c["mean"] is None and c["pooled_value"] is None for c in cells)

    same_body = client.get(url, params={"experiment_id": str(same_exp_id)}).json()
    [same_group] = same_body["groups"]
    assert same_group["status"] == "COMPARABLE"
    assert len(same_group["condition_keys"]) == 1


# ------------------------------------------------------------------ UC-13 delete, export filters, CORS

def _run_ids_by_status(api) -> dict[str, uuid.UUID]:
    with Session(api["engine"]) as db:
        return {run.status: run.id for run in db.query(GenerationRun).all()}


def test_delete_refuses_active_runs_and_keeps_their_data(report_api):
    _seed_matrix(report_api)
    with Session(report_api["engine"]) as db:
        seed = Seed(db, report_api["project_id"])
        snap = seed.snapshot()
        seed.run(seed.job(snap, status="QUEUED"), snap, 0, "L4", "QUEUED", minutes=4)
        db.commit()
    ids = _run_ids_by_status(report_api)
    client, base = report_api["client"], f"/api/v1/projects/{report_api['project_id']}/reports"

    for status in ("RUNNING", "QUEUED"):
        refused = client.delete(f"{base}/runs/{ids[status]}")
        assert refused.status_code == 409, status
        assert refused.json()["detail"]["code"] == "RUN_INVALID_STATE"
    history = client.get(f"{base}/history").json()
    assert {r["status"] for r in history} == {"COMPLETED", "TIMEOUT", "RUNNING", "QUEUED"}
    with Session(report_api["engine"]) as db:
        assert db.query(AuditEvent).filter(AuditEvent.action == "report.result_deleted").count() == 0

    assert client.delete(f"{base}/runs/{ids['COMPLETED']}").status_code == 200
    assert {r["status"] for r in client.get(f"{base}/history").json()} == {"TIMEOUT", "RUNNING", "QUEUED"}


def _seed_two_experiments(api) -> tuple[uuid.UUID, uuid.UUID]:
    _seed_matrix(api)
    with Session(api["engine"]) as db:
        seed = Seed(db, api["project_id"])
        snap = seed.snapshot()
        job = seed.job(snap)
        seed.run(job, snap, 0, "L5", "COMPLETED", function="sub", minutes=10)
        seed.run(job, snap, 1, "L1", "FAILED", function="sub", minutes=11)
        db.commit()
        return seed.exp.id, snap.id


def _csv_run_ids(response) -> set[str]:
    assert response.status_code == 200, response.text
    return {row["run_id"] for row in csv.DictReader(io.StringIO(response.text))}


@pytest.mark.parametrize("params", [
    {},
    {"experiment_id": "EXP"},
    {"snapshot_id": "SNAP"},
    {"status": "timeout"},
    {"strategy": "L5"},
    {"provider": "GROQ"},
    {"provider": "gemini"},
    {"model": "M"},
    {"function_name": "sub"},
    {"from": "2026-11-20T08:02:00", "to": "2026-11-20T08:10:00"},
    {"experiment_id": "EXP", "status": "failed", "function_name": "sub"},
])
def test_runs_csv_export_matches_history_filters(report_api, params):
    exp_id, snap_id = _seed_two_experiments(report_api)
    resolved = {k: {"EXP": str(exp_id), "SNAP": str(snap_id)}.get(v, v) for k, v in params.items()}
    client, base = report_api["client"], f"/api/v1/projects/{report_api['project_id']}/reports"

    history = client.get(f"{base}/history", params={**resolved, "limit": 200})
    exported = client.get(f"{base}/exports/runs.csv", params=resolved)

    assert _csv_run_ids(exported) == {r["run_id"] for r in history.json()}
    assert exported.text.startswith("run_id,") and "\r\n" in exported.text


@pytest.mark.parametrize(("params", "field"), [
    ({"status": "DONE"}, "status"), ({"strategy": "L9"}, "strategy"), ({"from": "yesterday"}, "from"),
    ({"from": "2026-11-21", "to": "2026-11-20"}, "from"),
])
def test_runs_csv_export_rejects_invalid_filters_like_history(report_api, params, field):
    res = report_api["client"].get(
        f"/api/v1/projects/{report_api['project_id']}/reports/exports/runs.csv", params=params)
    assert res.status_code == 422 and res.json()["detail"]["code"] == "INPUT_INVALID"
    assert field in res.json()["detail"]["fields"]


def test_export_filename_header_is_exposed_to_cors(report_api):
    res = report_api["client"].get(
        f"/api/v1/projects/{report_api['project_id']}/reports/exports/runs.csv",
        headers={"Origin": "http://localhost:5173"},
    )
    assert res.status_code == 200
    assert "attachment; filename=" in res.headers["content-disposition"]
    exposed = res.headers.get("access-control-expose-headers", "").lower()
    assert "content-disposition" in exposed and "x-total-count" in exposed


def test_strategy_comparison_csv_filters_scope_model_baseline_and_strategies(report_api):
    full_prov = {"evaluator_version": "tql-evaluator/1.1.0"}
    with Session(report_api["engine"]) as db:
        seed = Seed(db, report_api["project_id"])
        exp_b = Experiment(
            id=uuid.uuid4(),
            project_id=report_api["project_id"],
            name="Exp B",
            description=None,
            draft_config=CONFIG,
            latest_snapshot_number=0,
            created_at=T0,
            updated_at=T0,
        )
        exp_empty = Experiment(
            id=uuid.uuid4(),
            project_id=report_api["project_id"],
            name="Exp Empty",
            description=None,
            draft_config=CONFIG,
            latest_snapshot_number=0,
            created_at=T0,
            updated_at=T0,
        )
        db.add_all([exp_b, exp_empty])
        db.flush()

        snap_a = seed.snapshot(dataset_id=uuid.uuid4(), dataset_revision=1, dataset_sha256="d" * 64)
        job_a = seed.job(snap_a)
        seed.run(
            job_a,
            snap_a,
            0,
            "L1",
            model="gpt-4",
            metrics={"line_coverage": M(50.0, 1, 2), "mutation_score": M(40.0, 2, 5)},
            provenance=full_prov,
        )
        seed.run(
            job_a,
            snap_a,
            1,
            "L2",
            model="gpt-4",
            metrics={"line_coverage": M(70.0, 7, 10), "mutation_score": M(55.0, 11, 20)},
            provenance=full_prov,
        )
        seed.run(
            job_a,
            snap_a,
            2,
            "L3",
            model="gpt-4",
            metrics={"line_coverage": M(85.0, 17, 20), "mutation_score": M(75.0, 3, 4)},
            provenance=full_prov,
        )
        # Near-substring model name must NOT match exact trimmed model="gpt-4"
        seed.run(
            job_a,
            snap_a,
            3,
            "L1",
            model="gpt-4o-mini",
            metrics={"line_coverage": M(20.0, 1, 5), "mutation_score": M(10.0, 1, 10)},
            provenance=full_prov,
        )

        snap_b = seed.snapshot(
            experiment=exp_b,
            source_sha="b" * 64,
            dataset_id=uuid.uuid4(),
            dataset_revision=2,
            dataset_sha256="e" * 64,
        )
        seed.run(
            seed.job(snap_b),
            snap_b,
            0,
            "L4",
            model="gpt-4",
            metrics={"line_coverage": M(95.0, 19, 20)},
            provenance=full_prov,
        )

        other_seed = Seed(db, report_api["other_project_id"])
        foreign_snap = other_seed.snapshot()
        db.commit()

        exp_a_id, exp_empty_id = seed.exp.id, exp_empty.id
        snap_a_id, snap_b_id, foreign_snap_id = snap_a.id, snap_b.id, foreign_snap.id

    client = report_api["client"]
    url = f"/api/v1/projects/{report_api['project_id']}/reports/exports/strategy-comparison.csv"

    # Unfiltered export stays 100% backwards-compatible and includes all strategies across snapshots
    unfiltered = client.get(url)
    assert unfiltered.status_code == 200
    unfiltered_rows = list(csv.DictReader(io.StringIO(unfiltered.text)))
    assert len(unfiltered_rows) == 5

    # Scoped by experiment_id + exact trimmed case-insensitive model + baseline_strategy=L2 + strategies=[L3]
    filtered = client.get(
        url,
        params=[
            ("experiment_id", str(exp_a_id)),
            ("model", " GPT-4 "),
            ("baseline_strategy", "l2"),
            ("strategies", "L3"),
        ],
    )
    assert filtered.status_code == 200
    rows = list(csv.DictReader(io.StringIO(filtered.text)))
    assert [r["strategy"] for r in rows] == ["L3"]
    assert rows[0]["model"] == "gpt-4"
    # Baseline delta computed relative to L2 (85 - 70 = 15.0; 75 - 55 = 20.0) BEFORE filtering strategies to L3!
    assert rows[0]["baseline_coverage_delta"] == "15.0"
    assert rows[0]["baseline_mutation_delta"] == "20.0"
    assert rows[0]["comparability_status"] == "COMPATIBLE"

    # Intersecting experiment_id + disjoint snapshot_ids -> header-only CSV
    disjoint = client.get(
        url,
        params=[("experiment_id", str(exp_a_id)), ("snapshot_ids", str(snap_b_id))],
    )
    assert disjoint.status_code == 200
    assert list(csv.DictReader(io.StringIO(disjoint.text))) == []
    assert disjoint.text.startswith("project_id,snapshot_id,")

    # Empty experiment -> header-only CSV
    empty_exp_res = client.get(url, params={"experiment_id": str(exp_empty_id)})
    assert empty_exp_res.status_code == 200
    assert list(csv.DictReader(io.StringIO(empty_exp_res.text))) == []

    # Ownership / existence checks (404) & invalid strategy codes (422)
    assert client.get(url, params={"experiment_id": str(uuid.uuid4())}).status_code == 404
    assert client.get(url, params={"snapshot_id": str(foreign_snap_id)}).status_code == 404
    assert client.get(url, params=[("snapshot_ids", str(snap_a_id)), ("snapshot_ids", str(foreign_snap_id))]).status_code == 404
    assert client.get(url, params={"baseline_strategy": "L9"}).status_code == 422
    assert client.get(url, params=[("strategies", "L9")]).status_code == 422
