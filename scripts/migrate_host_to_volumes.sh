#!/usr/bin/env bash
# One-time: copy host ./data ./state ./reports into Docker named volumes.
# Uses `docker compose cp` (reliable on Windows Git Bash; avoids /c/... path mangling).
set -euo pipefail

# Prevent Git Bash from turning dashboard:/app/... into host junk dirs like "data;C".
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

FORCE=0
for arg in "$@"; do
  case "$arg" in
    --force) FORCE=1 ;;
    -h|--help)
      echo "Usage: $0 [--force]"
      echo "  Seeds Docker named volumes from host ./data ./state ./reports."
      echo "  Refuses non-empty volumes unless --force (after backup warning)."
      exit 0
      ;;
    *)
      echo "Unknown flag: $arg" >&2
      exit 2
      ;;
  esac
done

if ! command -v docker >/dev/null 2>&1; then
  echo "docker not found" >&2
  exit 1
fi

echo "==> Ensuring image + volumes (start dashboard briefly for compose cp)"
docker compose up -d --build --no-deps dashboard

volume_nonempty() {
  local container_dir="$1"
  MSYS_NO_PATHCONV=1 docker compose exec -T dashboard \
    /bin/sh -c "find '${container_dir}' -mindepth 1 ! -name '.gitkeep' 2>/dev/null | head -1 | grep -q ."
}

if [[ "${FORCE}" -ne 1 ]]; then
  for d in /app/data /app/state /app/reports; do
    if volume_nonempty "$d"; then
      echo "ERROR: ${d} already has data. Refusing to overwrite." >&2
      echo "  Back up first, stop services, then re-run with --force if you intend to replace." >&2
      exit 1
    fi
  done
else
  echo "==> --force: will overwrite volume contents from host (stop live first recommended)"
  docker compose stop live dashboard 2>/dev/null || true
  docker compose up -d --no-deps dashboard
fi

seed_dir() {
  local host_dir="$1"
  local container_dir="$2"
  if [[ ! -d "${host_dir}" ]]; then
    echo "    skip missing ${host_dir}"
    return 0
  fi
  echo "    seeding ${host_dir}/ -> ${container_dir}/"
  MSYS_NO_PATHCONV=1 docker compose exec -T -u root dashboard \
    /bin/sh -c "mkdir -p '${container_dir}'"
  docker compose cp "${host_dir}/." "dashboard:${container_dir}/"
}

echo "==> Seeding named volumes from host"
seed_dir "./data" "/app/data"
seed_dir "./state" "/app/state"
seed_dir "./reports" "/app/reports"

echo "==> Fixing ownership inside volumes (compose cp lands as root)"
MSYS_NO_PATHCONV=1 docker compose exec -T -u root dashboard \
  /bin/sh -c "chown -R appuser:appuser /app/data /app/state /app/reports"

echo "==> Verifying nested dirs are writable as appuser"
MSYS_NO_PATHCONV=1 docker compose exec -T dashboard \
  /bin/sh -c '
    set -e
    for d in /app/data/candles /app/state /app/reports/annotations; do
      mkdir -p "$d"
      f="$d/.write_test_$$"
      echo ok > "$f"
      rm -f "$f"
    done
    echo "    write check OK"
  '

echo "==> Starting full stack"
docker compose up -d

echo "Done. Runtime data now lives in Docker volumes orb_data / orb_state / orb_reports."
echo "Host ./data ./state ./reports are no longer mounted (keep as backup or delete later)."
