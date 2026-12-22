#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="${REPO_ROOT}/.env"

if [[ -f "${ENV_FILE}" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "${ENV_FILE}"
  set +a
fi

if [[ "${SANDBOX_EXECUTION_ENABLED:-false}" != "true" ]]; then
  echo "Refusing to start launcher: SANDBOX_EXECUTION_ENABLED is not 'true' in .env" >&2
  exit 1
fi

if [[ -z "${SANDBOX_SECURITY_REVIEW_ID:-}" ]]; then
  echo "Refusing to start launcher: SANDBOX_SECURITY_REVIEW_ID is empty in .env" >&2
  exit 1
fi

if [[ "${SANDBOX_IMAGE:-}" != *@sha256:* ]]; then
  echo "Refusing to start launcher: SANDBOX_IMAGE must be pinned by @sha256: digest" >&2
  exit 1
fi

if [[ -z "${SANDBOX_LAUNCHER_SECRET:-}" || "${#SANDBOX_LAUNCHER_SECRET}" -lt 32 ]]; then
  echo "Refusing to start launcher: SANDBOX_LAUNCHER_SECRET must be at least 32 characters" >&2
  exit 1
fi

export LAUNCHER_ALLOWED_IMAGES="${LAUNCHER_ALLOWED_IMAGES:-${SANDBOX_IMAGE}}"
export LAUNCHER_ALLOWED_REVIEWS="${LAUNCHER_ALLOWED_REVIEWS:-${SANDBOX_SECURITY_REVIEW_ID}}"
export LAUNCHER_SECCOMP_PROFILE="${LAUNCHER_SECCOMP_PROFILE:-${REPO_ROOT}/infra/security/seccomp.json}"
export LAUNCHER_WORK_ROOT="${LAUNCHER_WORK_ROOT:-/tmp/tql-launcher-work}"
export LAUNCHER_BIND_HOST="${LAUNCHER_BIND_HOST:-0.0.0.0}"
export LAUNCHER_PORT="${LAUNCHER_PORT:-8788}"
export PYTHONPATH="${REPO_ROOT}:${REPO_ROOT}/backend:${PYTHONPATH:-}"

echo "Starting isolated TQL Sandbox Launcher on ${LAUNCHER_BIND_HOST}:${LAUNCHER_PORT}"
echo "  Review ID : ${LAUNCHER_ALLOWED_REVIEWS}"
echo "  Image     : ${LAUNCHER_ALLOWED_IMAGES}"
echo "  Seccomp   : ${LAUNCHER_SECCOMP_PROFILE}"

exec "${REPO_ROOT}/backend/.venv/bin/python" -m infra.launcher.server
