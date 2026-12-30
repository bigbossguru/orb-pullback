#!/usr/bin/env bash
# Apply config/calendar changes: rebuild image (config baked in), relock (§9.2),
# restart stack, re-run history backtest, optional tests/commit/push.
# Runtime data (data/state/reports) lives in Docker named volumes.
#
# Usage:
#   ./scripts/apply_config.sh
#   ./scripts/apply_config.sh --commit --push --test
#   ./scripts/apply_config.sh --no-backtest
#
# Flags:
#   --commit      commit config, calendar, lock, review pack if dirty
#   --push        git push HEAD + rules-lock tag
#   --test        run pytest suite in Docker
#   --no-backtest skip history backtest + verdict (default: run them)
#   --help        show this help

set -euo pipefail

# Prevent Git Bash from turning container:/app/... into host junk dirs like "data;C".
export MSYS_NO_PATHCONV=1
export MSYS2_ARG_CONV_EXCL='*'

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DO_COMMIT=0
DO_PUSH=0
DO_TEST=0
DO_BACKTEST=1

usage() {
  cat <<'EOF'
Apply config/calendar changes: rebuild image (config/src/scripts baked in),
relock rules (§9.2), restart stack, re-run history backtest.

Runtime data uses Docker named volumes (orb_data/orb_state/orb_reports).
Code and config are copied into the image at build time — rebuild is required
after any config.yaml / calendar / code change.

Usage:
  ./scripts/apply_config.sh
  ./scripts/apply_config.sh --commit --push --test
  ./scripts/apply_config.sh --no-backtest

Flags:
  --commit      commit config, calendar, lock, review pack if dirty
  --push        git push HEAD + rules-lock tag
  --test        run pytest suite in Docker
  --no-backtest skip history backtest + verdict (default: run them)
  --help        show this help

--commit/--push refuse to run while src/ tests/ scripts/ have unstaged or
untracked files. Relocking promotes the image config and resets the Explore draft.
EOF
}

for arg in "$@"; do
  case "$arg" in
    --commit) DO_COMMIT=1 ;;
    --push) DO_PUSH=1 ;;
    --test) DO_TEST=1 ;;
    --no-backtest) DO_BACKTEST=0 ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown flag: $arg" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! command -v docker >/dev/null 2>&1; then
  echo "docker not found" >&2
  exit 1
fi
if ! command -v git >/dev/null 2>&1; then
  echo "git not found" >&2
  exit 1
fi

# The image is built from the working tree. A commit/tag that lacks code it ran
# with would misstate the locked rules, so require it to be committed or staged.
require_code_in_commit() {
  local status dirty
  [[ "${DO_COMMIT}" -eq 1 || "${DO_PUSH}" -eq 1 ]] || return 0
  status="$(git status --porcelain --untracked-files=all -- src tests scripts)"
  # Second status column: unstaged change, or "?" for untracked.
  dirty="$(printf '%s\n' "${status}" | grep '^.[^ ]' || true)"
  if [[ -n "${dirty}" ]]; then
    echo "Refusing --commit/--push: unstaged or untracked files under src/ tests/ scripts/:" >&2
    echo "${dirty}" >&2
    echo "Commit or 'git add' them (or remove them), then re-run." >&2
    exit 1
  fi
}
require_code_in_commit

echo "==> Building image (bakes config/src/scripts/tests/.streamlit)"
docker compose build

if [[ "${DO_TEST}" -eq 1 ]]; then
  echo "==> pytest before relock/deploy (conftest isolates state/reports)"
  docker compose run --rm --no-deps dashboard python -m pytest tests/ -q --tb=line
fi

echo "==> Computing factory config hash from image (not locked overlay)"
NEW_HASH="$(
  docker compose run --rm --no-deps dashboard \
    python -c "from orb_pullback.config import config_hash; print(config_hash(source='factory'), end='')"
)"
TAG="rules-lock-${NEW_HASH}"
echo "    hash=${NEW_HASH}"
echo "    tag=${TAG}"

echo "==> Checking previous lock in volume (if any)"
VOID_REASON="$(
  docker compose run --rm --no-deps dashboard \
    python -c "
from orb_pullback.config import (
    read_rules_lock, config_hash, calendar_hash, calendar_path, lock_date_et, load_config,
)
lock = read_rules_lock()
if not lock:
    print('', end='')
else:
    reasons = []
    old = str(lock.get('config_hash', ''))
    new = config_hash(source='factory')
    if old and old != new:
        reasons.append(f'config hash {old} -> {new}')
    through = lock_date_et(lock)
    stored = lock.get('calendar_hash_through_lock')
    if through is not None and stored:
        cur = calendar_hash(through, calendar_path(load_config(source='factory')))
        if stored != cur:
            reasons.append(f'calendar rows <= {through} changed')
    print('; '.join(reasons), end='')
"
)"
if [[ -n "${VOID_REASON}" ]]; then
  echo "==> WARNING: ${VOID_REASON}"
  echo "    Forward sample is VOID under §9.2 — archiving forward journals + annotations."
  docker compose run --rm --no-deps dashboard \
    python -c "from orb_pullback.report.artifacts import archive_voided_forward_sample; print('\n'.join(archive_voided_forward_sample()) or '    (nothing to archive)')"
fi

echo "==> Promoting factory → locked_config.yaml and writing rules_lock.json"
docker compose run --rm --no-deps dashboard python scripts/lock_rules.py --from-factory >/dev/null

echo "==> docker compose up -d (named volumes only)"
docker compose up -d

if [[ "${DO_BACKTEST}" -eq 1 ]]; then
  echo "==> history backtest (MNQ + MES → volume reports/, Review pack)"
  docker compose run --rm --no-deps dashboard python -m orb_pullback.backtest
  echo "==> §9 verdict"
  docker compose run --rm --no-deps dashboard python -m orb_pullback.report.verdict || true
  echo "==> restart dashboard (refresh reports from volume)"
  docker compose restart dashboard
fi

echo "==> Syncing git-tracked runtime files volume → host"
./scripts/sync_runtime_to_host.sh

require_code_in_commit # again: files may have changed during the build/backtest

if [[ "${DO_COMMIT}" -eq 1 ]]; then
  echo "==> Committing config + lock + review pack (if dirty)"
  git add \
    config/config.yaml \
    config/calendar_events.csv \
    state/rules_lock.json \
    reports/manual_review_pack.json \
    reports/manual_review_pack.md \
    || true
  if git diff --cached --quiet; then
    echo "    nothing to commit"
  else
    git commit -m "$(cat <<EOF
Apply strategy config and relock rules (${NEW_HASH}).

EOF
)"
  fi
fi

# Tag AFTER commit so the tag points at the locked rules commit.
if ! git rev-parse "${TAG}" >/dev/null 2>&1; then
  echo "==> Creating annotated git tag ${TAG} (after commit)"
  git tag -a "${TAG}" -m "ORB-Pullback rules lock config_hash=${NEW_HASH}"
else
  echo "==> Tag ${TAG} already exists"
fi

if [[ "${DO_PUSH}" -eq 1 ]]; then
  echo "==> git push"
  git push origin HEAD
  git push origin "${TAG}"
fi

echo
echo "Done."
echo "  config hash : ${NEW_HASH}"
echo "  rules tag   : ${TAG}"
echo "  dashboard   : http://127.0.0.1:8501"
echo "  Params tab  : digest must match lock"
if [[ "${DO_BACKTEST}" -eq 1 ]]; then
  echo "  History/Review refreshed from backtest"
fi
echo
echo "Note: any rule/param change or edit to past calendar rows voids the forward sample."
echo "Note: edit config on host, then re-run this script (image rebuild is required)."
