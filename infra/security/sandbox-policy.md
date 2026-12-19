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

Still required before enabling: the security review itself (threat model, seccomp/AppArmor profile, image
allowlist, launcher service authentication), a reviewed runner that prints the JUnit report between the
`<<<TQL-JUNIT-BEGIN>>>`/`<<<TQL-JUNIT-END>>>` markers, and the live
probes repeated against that reviewed image in its launcher service.

