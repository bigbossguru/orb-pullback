#!/usr/bin/env bash
# Apply config/calendar changes: relock rules (§9.2), tag, restart stack,
# re-run history backtest (History / Review / funnel), optional tests.
#
# Usage:
#   ./scripts/apply_config.sh
#   ./scripts/apply_config.sh --commit --push --test
#   ./scripts/apply_config.sh --rebuild
#   ./scripts/apply_config.sh --no-backtest
#
# Flags:
#   --commit      commit config, calendar, lock, review pack if dirty
#   --push        git push HEAD + rules-lock tag
#   --test        run pytest suite in Docker
#   --rebuild     docker compose build (default is restart only; YAML is bind-mounted)
#   --no-backtest skip history backtest + verdict (default: run them)
#   --help        show this help

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

DO_COMMIT=0
DO_PUSH=0
DO_TEST=0
DO_REBUILD=0
DO_BACKTEST=1

usage() {
  cat <<'EOF'
Apply config/calendar changes: relock rules (§9.2), tag, restart stack,
re-run history backtest (History / Review / funnel).

Usage:
  ./scripts/apply_config.sh
  ./scripts/apply_config.sh --commit --push --test
  ./scripts/apply_config.sh --rebuild
  ./scripts/apply_config.sh --no-backtest

Flags:
  --commit      commit config, calendar, lock, review pack if dirty
  --push        git push HEAD + rules-lock tag
  --test        run pytest suite in Docker
  --rebuild     docker compose build (default is restart only; YAML is bind-mounted)
  --no-backtest skip history backtest + verdict (default: run them)
  --help        show this help
EOF
}

for arg in "$@"; do
  case "$arg" in
    --commit) DO_COMMIT=1 ;;
    --push) DO_PUSH=1 ;;
    --test) DO_TEST=1 ;;
    --rebuild) DO_REBUILD=1 ;;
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

echo "==> Computing config hash (config.yaml + calendar_events.csv)"
NEW_HASH="$(
  docker compose run --rm --no-deps dashboard \
    python -c "from orb_pullback.config import config_hash; print(config_hash(), end='')"
)"
TAG="rules-lock-${NEW_HASH}"
echo "    hash=${NEW_HASH}"
echo "    tag=${TAG}"

OLD_HASH=""
if [[ -f state/rules_lock.json ]]; then
  OLD_HASH="$(python -c "import json; print(json.load(open('state/rules_lock.json'))['config_hash'])" 2>/dev/null || true)"
fi
if [[ -n "${OLD_HASH}" && "${OLD_HASH}" != "${NEW_HASH}" ]]; then
  echo "==> WARNING: config hash changed (${OLD_HASH} -> ${NEW_HASH})"
  echo "    Forward sample is VOID under §9.2 — archiving forward journals + annotations."
  docker compose run --rm --no-deps dashboard \
    python -c "from orb_pullback.report.artifacts import archive_voided_forward_sample; print('\n'.join(archive_voided_forward_sample()) or '    (nothing to archive)')"
fi

echo "==> Writing state/rules_lock.json"
docker compose run --rm --no-deps dashboard python scripts/lock_rules.py >/dev/null

if ! git rev-parse "${TAG}" >/dev/null 2>&1; then
  echo "==> Creating annotated git tag ${TAG}"
  git tag -a "${TAG}" -m "ORB-Pullback rules lock config_hash=${NEW_HASH}"
else
  echo "==> Tag ${TAG} already exists"
fi

if [[ "${DO_REBUILD}" -eq 1 ]]; then
  echo "==> docker compose up -d --build"
  docker compose up -d --build
else
  echo "==> docker compose up -d && restart (config is bind-mounted)"
  docker compose up -d
  docker compose restart dashboard live
fi

if [[ "${DO_TEST}" -eq 1 ]]; then
  echo "==> pytest"
  docker compose run --rm --no-deps dashboard python -m pytest tests/ -q --tb=line
fi

if [[ "${DO_BACKTEST}" -eq 1 ]]; then
  echo "==> history backtest (MNQ + MES → reports/, Review pack)"
  docker compose run --rm --no-deps dashboard python -m orb_pullback.backtest
  echo "==> §9 verdict"
  docker compose run --rm --no-deps dashboard python -m orb_pullback.report.verdict || true
  echo "==> restart dashboard (refresh bind-mounted reports)"
  docker compose restart dashboard
fi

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
echo "Note: any rule/param/calendar change voids the forward sample."
