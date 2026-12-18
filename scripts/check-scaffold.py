"""Static smoke check; does not start containers or execute user code."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
required = [
    "frontend/package.json",
    "backend/app/main.py",
    "compose.yaml",
    "e2e_tests/compose.e2e.yaml",
    "sandbox/runner/main.py",
    "AGENTS.md",
]
for name in required:
    assert (ROOT / name).is_file(), name

removed_legacy = [
    "frontend/src/components/PlannedModuleCard.tsx",
    "frontend/src/components/common/PlannedModuleCard.tsx",
]
for rel in removed_legacy:
    assert not (ROOT / rel).exists(), f"Removed legacy artifact should not exist: {rel}"

for compose_rel in ("compose.yaml", "e2e_tests/compose.e2e.yaml"):
    assert "- /var/run/docker.sock:" not in (ROOT / compose_rel).read_text(encoding="utf-8"), (
        f"Docker socket mount is prohibited in {compose_rel}"
    )

print("Static scaffold file checks: OK")
