#!/usr/bin/env bash
# Copy git-tracked runtime artifacts from named volumes back to the host tree.
# Uses `docker compose cp` only (Git Bash rewrites `sh`/`test` on Windows).
set -euo pipefail

# Prevent Git Bash from turning dashboard:/app/... into host junk dirs like "data;C".
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

mkdir -p state reports

# Prefer a running dashboard; otherwise start one briefly.
# tr -d '\r' — Windows docker CLI may emit CRLF in service names.
if ! docker compose ps --status running --services 2>/dev/null | tr -d '\r' | grep -qx dashboard; then
  echo "==> Starting dashboard for volume export"
  docker compose up -d --no-deps dashboard
  sleep 3
fi

copy_out() {
  local container_path="$1"
  local host_path="$2"
  if docker compose cp "dashboard:${container_path}" "${host_path}" 2>/dev/null; then
    echo "    synced ${host_path}"
  else
    echo "    skip missing ${container_path}"
  fi
}

echo "==> Exporting git-tracked runtime files volume → host"
copy_out "/app/state/rules_lock.json" "./state/rules_lock.json"
copy_out "/app/state/locked_config.yaml" "./state/locked_config.yaml"
copy_out "/app/reports/manual_review_pack.json" "./reports/manual_review_pack.json"
copy_out "/app/reports/manual_review_pack.md" "./reports/manual_review_pack.md"
