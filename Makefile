# ORB-Pullback local ops (Git Bash / make).
#
#   make clean            — remove caches and accidental junk dirs
#   make volumes-migrate  — copy host data/state/reports into Docker named volumes
#   make volumes-sync     — copy rules_lock + review pack from volumes to host (for git)
#   make apply            — full config apply: rebuild image, test, backtest, commit, push

.PHONY: help clean apply volumes-migrate volumes-sync

help:
	@echo "Targets:"
	@echo "  make clean            - remove __pycache__, pytest cache, egg-info, path-glitch dirs (*;C)"
	@echo "  make volumes-migrate  - seed Docker volumes from host ./data ./state ./reports (once)"
	@echo "  make volumes-sync     - export rules_lock + review pack from volumes to host"
	@echo "  make apply            - ./scripts/apply_config.sh --test --commit --push"
	@echo "                          (always rebuilds image; config/src baked at build time)"

clean:
	@echo "==> Removing Python / test caches"
	@find . -type d -name '__pycache__' -not -path './.venv/*' -not -path './.git/*' -prune -exec rm -rf {} +
	@rm -rf .pytest_cache .mypy_cache .ruff_cache
	@find . -maxdepth 3 -type d -name '*.egg-info' -not -path './.venv/*' -prune -exec rm -rf {} +
	@echo "==> Removing Windows path-glitch dirs (e.g. reports;C, scripts;C)"
	@find . -maxdepth 1 -type d -name '*;C' -exec rm -rf {} +
	@echo "==> Done."

volumes-migrate:
	./scripts/migrate_host_to_volumes.sh

volumes-sync:
	./scripts/sync_runtime_to_host.sh

apply:
	./scripts/apply_config.sh --test --commit --push
