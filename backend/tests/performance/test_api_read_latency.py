"""NFR-PERF-001 Read-Latency Benchmark Suite.

Verifies SRS v1.2 NFR-PERF-001: 20 concurrent async read requests across:
- GET /api/v1/projects
- GET /api/v1/projects/{project_id}/reports/history
- GET /api/v1/projects/{project_id}/reports/results
- GET /api/v1/projects/{project_id}/reports/strategy-summary
against a populated multi-strategy benchmark project complete with 0 HTTP/transport
errors and 95th-percentile latency p95 <= 3.0 seconds.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import time
import uuid
from pathlib import Path

import httpx
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.core.clock import utcnow
from app.infrastructure.database.base import Base
from app.infrastructure.database.session import get_db
from app.main import app
from app.modules.auth.dependencies import current_user
from app.modules.auth.models import User
from app.modules.evaluation.models import MetricRecord
from app.modules.execution.models import Execution
from app.modules.experiments.models import Experiment, ExperimentSnapshot, ExperimentSnapshotRun
from app.modules.generation.models import GenerationJob, GenerationRun
from app.modules.projects.service import ProjectService
from app.modules.sources.service import SourceService

STRATEGIES = ("L1", "L2", "L3", "L4", "L5")
APPENDIX_D_METRICS = (
    ("structural_validity", 100.0, 1, 1),
    ("syntax_validity", 100.0, 1, 1),
    ("pytest_collection", 100.0, 1, 1),
    ("runtime_pass_rate", 80.0, 4, 5),
    ("line_coverage", 75.0, 6, 8),
    ("branch_coverage", 50.0, 2, 4),
    ("mutation_score", 60.0, 3, 5),
    ("assertion_quality", 50.0, 1, 2),
    ("execution_duration", 0.35, None, None),
    ("generation_success_rate", 100.0, 1, 1),
)


def _nearest_rank_p95(latencies_sec: list[float]) -> float:
    assert latencies_sec, "Latency sample list must not be empty"
    ordered = sorted(latencies_sec)
    idx = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[idx]


def _seed_populated_project(engine, owner_id: uuid.UUID) -> tuple[uuid.UUID, User]:
    now = utcnow()
    sample_code = (
        "def clamp(val: int, low: int, high: int) -> int:\n"
        "    if val < low:\n"
        "        return low\n"
        "    if val > high:\n"
        "        return high\n"
        "    return val\n"
    )
    gen_code = "def test_clamp():\n    assert clamp(5, 0, 10) == 5\n"
    art_sha = hashlib.sha256(gen_code.encode("utf-8")).hexdigest()
    default_schema = {
        "type": "object",
        "properties": {"test_module": {"type": "string", "minLength": 1}},
        "required": ["test_module"],
        "additionalProperties": False,
    }

    with Session(engine) as db:
        owner = User(
            id=owner_id,
            email="perf-nfr-001@example.com",
            password_digest="unused",
            email_verified_at=now,
        )
        db.add(owner)
        db.commit()

        project = ProjectService(db).create(
            owner_id,
            "NFR-PERF-001 Benchmark Lab",
            "20-concurrent read latency benchmark project",
        )
        src = SourceService(db).create(owner_id, project.id, sample_code.encode("utf-8"))
        assert src is not None

        frozen_prompts = {
            strat: {
                "version": 1,
                "sha256": f"{idx:064x}",
                "origin": "USER_CUSTOM",
                "schema_version": "pytest-module/v1",
                "output_schema": default_schema,
                "output_schema_sha256": "a" * 64,
            }
            for idx, strat in enumerate(STRATEGIES, start=1)
        }
        exp = Experiment(
            id=uuid.uuid4(),
            project_id=project.id,
            name="NFR-PERF-001 Multi-Strategy Experiment",
            description="25 seeded runs with 250 Appendix D metric records",
            draft_config={"strategies": list(STRATEGIES), "repeats": 5},
            latest_snapshot_number=1,
            created_at=now,
            updated_at=now,
        )
        snap = ExperimentSnapshot(
            id=uuid.uuid4(),
            experiment_id=exp.id,
            project_id=project.id,
            snapshot_number=1,
            source_id=src.source_id,
            source_revision=src.revision,
            source_sha256=src.sha256,
            frozen_code=sample_code,
            frozen_functions=[{"name": "clamp", "line": 1}],
            dataset_id=uuid.uuid4(),
            dataset_revision=1,
            dataset_sha256="d" * 64,
            frozen_rows=[
                {
                    "row_number": 2,
                    "task_id": "PERF-1",
                    "function_name": "clamp",
                    "input_data": "[5, 0, 10]",
                    "expected_output": "5",
                }
            ],
            frozen_selected_rows=[2],
            frozen_models=[{"provider": "groq", "model": "llama-3.3-70b-versatile"}],
            frozen_parameters={"temperature": 0.0, "max_tokens": 512},
            frozen_prompts=frozen_prompts,
            repeats=5,
            run_count=25,
            snapshot_sha256="b" * 64,
            created_at=now,
        )
        job = GenerationJob(
            id=uuid.uuid4(),
            project_id=project.id,
            snapshot_id=snap.id,
            request_id="req-nfr-perf-001",
            status="COMPLETED",
            created_at=now,
            updated_at=now,
        )
        for obj in (exp, snap, job):
            db.add(obj)
            db.flush()

        ordinal = 0
        for strat_idx, strat in enumerate(STRATEGIES, start=1):
            for rep in range(1, 6):
                ordinal += 1
                srun = ExperimentSnapshotRun(
                    id=uuid.uuid4(),
                    snapshot_id=snap.id,
                    ordinal=ordinal,
                    target_source_sha256=src.sha256,
                    function_name="clamp",
                    function_line=1,
                    provider="groq",
                    model="llama-3.3-70b-versatile",
                    strategy=strat,
                    prompt_version=1,
                    prompt_sha256=f"{strat_idx:064x}",
                    rendered_prompt_sha256=f"{ordinal:064x}",
                    repeat_index=rep,
                    run_hash=f"{(ordinal * 17):064x}",
                )
                grun = GenerationRun(
                    id=uuid.uuid4(),
                    job_id=job.id,
                    project_id=project.id,
                    snapshot_id=snap.id,
                    snapshot_run_id=srun.id,
                    ordinal=ordinal,
                    function_name="clamp",
                    provider="groq",
                    model="llama-3.3-70b-versatile",
                    strategy=strat,
                    repeat_index=rep,
                    status="COMPLETED",
                    attempt_count=1,
                    latency_ms=420,
                    generated_code=gen_code,
                    parsed_code=gen_code,
                    artifact_sha256=art_sha,
                    created_at=now,
                    updated_at=now,
                )
                exe = Execution(
                    id=uuid.uuid4(),
                    project_id=project.id,
                    generation_run_id=grun.id,
                    suite_name="Perf Suite",
                    source_sha256=src.sha256,
                    artifact_sha256=art_sha,
                    status="COMPLETED",
                    duration_ms=350,
                    total_cases=5,
                    passed_cases=4,
                    failed_cases=1,
                    oracle={"source": "DATASET_UNVERIFIED", "usable": False, "reason": None},
                    created_at=now,
                    updated_at=now,
                    completed_at=now,
                )
                for obj in (srun, grun, exe):
                    db.add(obj)
                    db.flush()

                eval_key = f"perf-batch-{ordinal:03d}"
                for m_name, m_val, num, den in APPENDIX_D_METRICS:
                    db.add(
                        MetricRecord(
                            id=uuid.uuid4(),
                            project_id=project.id,
                            snapshot_id=snap.id,
                            run_id=grun.id,
                            execution_id=exe.id,
                            evaluation_key=eval_key,
                            metric_name=m_name,
                            state="MEASURED",
                            numeric_value=m_val,
                            numerator=num,
                            denominator=den,
                            source_sha256=src.sha256,
                            details={
                                "unit": "seconds" if m_name == "execution_duration" else "percent"
                            },
                            provenance={
                                "evaluator_version": "tql-evaluator/1.1.0",
                                "formula_version": "appendix-d/1.2",
                            },
                            evaluated_at=now,
                        )
                    )
        db.commit()
        db.refresh(owner)
        db.expunge(owner)
        return project.id, owner


def test_nfr_perf_001_20_concurrent_async_reads_p95_under_3_seconds(tmp_path: Path) -> None:
    """NFR-PERF-001: 20 concurrent async GET requests across 4 read endpoints have p95 <= 3.0s and 0 errors."""
    db_file = tmp_path / "nfr_perf_001.sqlite3"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 15.0},
        pool_size=25,
        max_overflow=15,
    )

    @event.listens_for(engine, "connect")
    def _configure_sqlite(conn, _record) -> None:
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")

    with engine.connect() as init_conn:
        init_conn.exec_driver_sql("PRAGMA journal_mode=WAL")

    Base.metadata.create_all(engine)
    owner_id = uuid.uuid4()
    project_id, owner_user = _seed_populated_project(engine, owner_id)

    # Pre-warm 20 pooled DB connections so benchmark measures steady-state API read latency
    warmed = [engine.connect() for _ in range(20)]
    for conn in warmed:
        conn.close()

    def _override_db():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[current_user] = lambda: owner_user

    endpoints = [
        "/api/v1/projects",
        f"/api/v1/projects/{project_id}/reports/history",
        f"/api/v1/projects/{project_id}/reports/results",
        f"/api/v1/projects/{project_id}/reports/strategy-summary",
    ]
    # 20 concurrent read requests distributed evenly across the 4 target endpoints (5 each)
    concurrent_paths = [endpoints[idx % len(endpoints)] for idx in range(20)]
    assert len(concurrent_paths) == 20

    async def _run_benchmark() -> tuple[list[int], list[float]]:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Warm-up & payload sanity check across all 4 endpoints
            p_res = await client.get(endpoints[0])
            h_res = await client.get(endpoints[1])
            r_res = await client.get(endpoints[2])
            s_res = await client.get(endpoints[3])
            for warmup_res in (p_res, h_res, r_res, s_res):
                assert warmup_res.status_code == 200, warmup_res.text
            assert len(p_res.json()) == 1
            assert len(h_res.json()) == 25
            assert r_res.json()["summary"]["total_runs"] == 25
            assert s_res.json()["groups"][0]["status"] == "COMPARABLE"

            barrier = asyncio.Event()

            async def _timed_get(path: str) -> tuple[int, float]:
                await barrier.wait()
                started = time.perf_counter()
                response = await client.get(path)
                elapsed = time.perf_counter() - started
                return response.status_code, elapsed

            tasks = [asyncio.create_task(_timed_get(path)) for path in concurrent_paths]
            await asyncio.sleep(0)
            barrier.set()
            results = await asyncio.gather(*tasks)
            statuses = [code for code, _ in results]
            latencies = [elapsed for _, elapsed in results]
            return statuses, latencies

    try:
        statuses, latencies = asyncio.run(_run_benchmark())
    finally:
        app.dependency_overrides.clear()
        engine.dispose()

    assert len(statuses) == 20
    errors = [code for code in statuses if code != 200]
    assert errors == [], f"Expected 0 errors across 20 concurrent reads, got {errors}"

    p95_seconds = _nearest_rank_p95(latencies)
    assert p95_seconds <= 3.0, (
        f"NFR-PERF-001 violated: p95 read latency {p95_seconds:.4f}s > 3.0s "
        f"(max={max(latencies):.4f}s)"
    )
