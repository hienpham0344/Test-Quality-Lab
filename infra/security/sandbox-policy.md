# Sandbox Security Gate — NOT APPROVED FOR UNTRUSTED CODE

The sandbox **must not** be exposed as an executable feature until verified.
The `sandbox/runner/main.py` intentionally exits with nonzero status.

Before enabling, implement an isolated launcher owned by a privileged service
outside the API/worker, with narrow authenticated controls and an allowlist of
images and inputs. Worker/API may never mount the Docker socket.

Verify at minimum: network disabled, non-root UID, read-only root filesystem,
strict read-only source mounts, ephemeral tmpfs, no host secrets, disabled Linux
capabilities, no-new-privileges, custom seccomp/AppArmor policy as appropriate,
pid/memory/CPU/time limits, termination cleanup, no host file access,
path traversal and symlink defenses, archive decompression limits, and
separate artifact extraction/validation.

Resource targets from SRS pilot: 1 CPU, 1 GiB memory and 60 seconds per suite.
These are **targets, not proof of enforcement**. Container isolation alone is
not a security guarantee; review the threat model before implementing runtime.

## Implementation status (#45-#49)

What exists now (backend, all disabled by default):
- `backend/app/infrastructure/sandbox/policy.py`: `SandboxPolicy` refuses anything weaker than the targets
  (CPU at most 1, memory at most 1 GiB with swap disabled, timeout at most 60 seconds, network `none`, non-root UID 65534,
  read-only root filesystem, `--cap-drop ALL`, `no-new-privileges`, pids/nofile/fsize ulimits, `noexec` tmpfs,
  read-only workspace bind mount, no secret-looking environment variables). `build_docker_run_args` builds the argv only.
- `backend/app/infrastructure/sandbox/launcher.py`: `DisabledLauncher` (default) refuses every run. With it, the
  execution worker ends the run `BLOCKED` before creating a workspace, so generated code is never written to the host.
  `DockerSandboxLauncher` is returned only when `SANDBOX_EXECUTION_ENABLED=true` **and** `SANDBOX_SECURITY_REVIEW_ID`
  is set **and** the image is pinned by `@sha256:` digest (`--pull never`). It always removes the container, drains and
  bounds output, reports OOM kills, and keeps no Docker log on disk. It must run in a
  separate launcher service: the API and worker still never mount the Docker socket.
- `sandbox/runner/main.py` is unchanged and still exits with nonzero status 78; the backend records that as `BLOCKED` (`SANDBOX_DISABLED`) with `duration_ms = None` and zero fabricated runtime cases or metrics.
- `backend/app/modules/execution/service.py` locks execution inputs to the run's frozen `ExperimentSnapshot` (`409 SNAPSHOT_IMMUTABLE` on any `source_id`/`dataset_id` override, including `CSV_ONLY` snapshots), and `backend/app/modules/evaluation/schemas.py` (`extra="forbid"`) rejects spoofed runtime trace payloads on public HTTP endpoints so `pytest_collection`, `runtime_pass_rate`, `line_coverage`, `branch_coverage`, `mutation_score`, `execution_duration`, and `generation_success_rate` fail closed to `N/A` while the sandbox is disabled.
- `execution.recover_stale` ends runs whose worker was lost, removing their container and workspace; runs are never replayed.
- Live evidence: `RUN_LIVE_SANDBOX_TESTS=1 pytest tests/live/test_sandbox_isolation_live.py` runs trusted probes for
  network, DNS, filesystem, privileges, secrets, CPU/memory/pids limits, fork bomb, timeout, cancel and output flood.
  It is input for the security review, not an approval.
- Known residual risk: generated tests share a process with pytest, so they could forge one consistent JUnit report.
  The reviewed runner must separate them.

Still required before enabling: human sign-off of the security review below, recording an approved
`SANDBOX_SECURITY_REVIEW_ID` in both the Sign-Off Ledger below and `.env`, and starting the standalone
host launcher daemon (`scripts/start_sandbox_launcher.sh`).

---

## Security Review Package — `feature/sandbox-runtime` (Candidate Ready for Human Sign-Off)

### 1. Threat Model & Control Matrix (`NFR-SEC-002`, `FR-EXE-001`..`004`)

| Threat | Mitigation Implemented | Code & Test Evidence |
|---|---|---|
| **T1 — Docker socket privilege escalation from `backend` / `worker`** | Neither `backend` nor `worker` mounts `/var/run/docker.sock` or runs privileged. Worker calls a separate host daemon (`infra/launcher/server.py`) over HMAC-SHA256 authenticated HTTP (`X-TQL-Timestamp`, `X-TQL-Nonce`, `X-TQL-Signature`) with +/-60s skew check, TTL nonce replay cache, and signed responses. | `compose.yaml`, `infra/launcher/server.py`, `backend/app/infrastructure/sandbox/launcher.py`, `sandbox/tests/test_isolation_policy.py` |
| **T2 — Unreviewed or mutable container image** | `get_launcher()` and `infra/launcher/server.py` both require `SANDBOX_EXECUTION_ENABLED=true`, an approved `SANDBOX_SECURITY_REVIEW_ID`, and an `@sha256:` digest-pinned image launched with `docker run --pull never`. Missing any of the 5 gates falls back to `DisabledLauncher` (`BLOCKED` / `SANDBOX_DISABLED`). | `backend/app/infrastructure/sandbox/policy.py`, `launcher.py`, `backend/tests/unit/test_sandbox_execution_units.py` |
| **T3 — Direct or unintended runner execution** | `sandbox/runner/main.py` fails closed with exit `78` and empty stdout whenever invoked directly (or with any CLI args) unless `TQL_SANDBOX_LAUNCH=1` and a valid one-use JSON ticket (`nonce`, `hmac_secret`, `source_sha256`, `artifact_sha256`) is piped on `stdin`. | `sandbox/runner/main.py`, `sandbox/runner/policy.py`, `sandbox/tests/test_disabled.py`, `sandbox/tests/test_runner_authenticated.py` |
| **T4 — Network exfiltration, kernel escape, or host filesystem/secret access** | Container runs with `--network none`, UID/GID `65534:65534`, `--read-only` rootfs, `:ro` workspace bind mount, `--cap-drop ALL`, `--security-opt no-new-privileges`, custom allowlist `infra/security/seccomp.json` (`defaultAction: SCMP_ACT_ERRNO`, denying `socket*`, `mount*`, `ptrace`, `bpf`, `unshare`, `setns`, `io_uring_*`, `keyctl`, `*module`), `noexec,nosuid,nodev` `/tmp` tmpfs, and strict env allowlist (zero host API/JWT/DB secrets). | `infra/security/seccomp.json`, `backend/app/infrastructure/sandbox/policy.py`, `backend/tests/live/test_sandbox_isolation_live.py` |
| **T5 — Resource exhaustion (CPU, RAM, fork bomb, infinite loop, log flood)** | Enforces `1 CPU`, `1 GiB` RAM with swap disabled (`--memory-swap 1g`), `128` PIDs, `nofile`/`fsize` ulimits, `60s` total container deadline + per-phase `SIGALRM` timers, bounded `2 MiB` output draining, and forced `docker rm -f` cleanup on timeout, cancel, or lost worker (`execution.recover_stale`). | `backend/app/infrastructure/sandbox/launcher.py`, `backend/tests/live/test_sandbox_isolation_live.py` |
| **T6 — Forged JUnit, coverage, or mutation metrics from untrusted `pytest`** | Supervisor in `sandbox/runner/main.py` duplicates container `stdout` before forking, closes the trusted stdout FD and scrubs `TQL_SANDBOX_LAUNCH` + `hmac_secret` inside every `os.fork()` child, scrubs `<<<TQL-` substrings from child logs, cross-checks collected node count against JUnit XML, runs `coverage.py` (`branch=True`) and deterministic AST mutants (`AOR`, `ROR`, `LCR`, `UOI`, `ASR`) in isolated per-phase child processes, and signs `<<<TQL-EVIDENCE-BEGIN>>>` with the one-use HMAC secret. Backend cross-checks SHA-256 bindings and `verified=True` flags before persisting `MetricRecord`s. | `sandbox/runner/pytest_runner.py`, `sandbox/runner/metrics/{coverage,mutation}.py`, `backend/app/infrastructure/sandbox/results.py`, `backend/app/modules/{execution,evaluation}/service.py` |

### 2. Verified Candidate Image & Live Probe Evidence

- **Candidate image built from `sandbox/Dockerfile`**:
  `tql-sandbox@sha256:512d96799f0a3ceaac9dfb2dbf9d1ec36583d1195cc6c6d6834625af2d3935bc`
- **Automated verification executed (`2026-12-21`)**:
  - `RUN_LIVE_SANDBOX_TESTS=1 pytest -v tests/live/test_sandbox_isolation_live.py`: **`8/8 passed`** (network/DNS/socket-syscall denial under `seccomp.json`, `65534:65534`, `CapEff=0`, `NoNewPrivs=1`, read-only root & `/workspace`, `noexec` `/tmp`, OOM kill at `1 GiB`, fork-bomb stop `< 128` PIDs, `3s` timeout container removal, mid-run cancel container removal, `128 MiB` output flood bound, fail-closed exit `78` on direct pinned-image invocation, end-to-end authenticated launcher measurement of JUnit + statement/branch coverage + AST mutation + marker-forgery defeat).
  - Sandbox & backend unit/integration regression suites: **`315/315 passed`**, `ruff check` clean.
  - Frontend executions/evaluations suites: **`227/227 passed`**, `eslint` clean.

### 3. Human Sign-Off Ledger & Activation Procedure

- **Review status**: `PENDING_HUMAN_SIGNOFF` (default remains `SANDBOX_EXECUTION_ENABLED=false`)
- **Approved `SANDBOX_SECURITY_REVIEW_ID`**: *(human reviewer: record ID here, e.g. `SR-LOCAL-2026-12-21-01`, after reviewing sections 1–2)*
- **Approved Image Digest**: `tql-sandbox@sha256:512d96799f0a3ceaac9dfb2dbf9d1ec36583d1195cc6c6d6834625af2d3935bc`

To activate live runtime measurements (`Pytest Collection`, `Runtime Pass Rate`, `Line Coverage`, `Branch Coverage`, `Mutation Score`, `Execution Duration`, `Generation Success Rate`) locally after human approval:
1. Record your chosen `SANDBOX_SECURITY_REVIEW_ID` above and add to `.env`:
   ```dotenv
   SANDBOX_EXECUTION_ENABLED=true
   SANDBOX_SECURITY_REVIEW_ID=SR-LOCAL-2026-12-21-01
   SANDBOX_IMAGE=tql-sandbox@sha256:512d96799f0a3ceaac9dfb2dbf9d1ec36583d1195cc6c6d6834625af2d3935bc
   SANDBOX_LAUNCHER_URL=http://host.docker.internal:8788
   SANDBOX_LAUNCHER_SECRET=<generate with: openssl rand -hex 32>
   ```
2. Start the isolated host launcher daemon (outside Docker Compose):
   ```bash
   ./scripts/start_sandbox_launcher.sh
   ```
3. Recreate `backend` and `worker` so they pick up `.env`:
   ```bash
   docker compose up -d backend worker
   ```


