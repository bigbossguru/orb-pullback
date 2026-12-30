# ORB-Pullback local ops (Git Bash / make).
#
#   make clean   — remove caches and accidental junk dirs
#   make apply   — full config apply: rebuild, test, backtest, commit, push

.PHONY: help clean apply

help:
	@echo "Targets:"
	@echo "  make clean  - remove __pycache__, pytest cache, egg-info, path-glitch dirs (*;C)"
	@echo "  make apply  - ./scripts/apply_config.sh --rebuild --test --commit --push"
	@echo "                (relock, Docker rebuild, pytest, history backtest, commit+push)"

clean:
	@echo "==> Removing Python / test caches"
	@find . -type d -name '__pycache__' -not -path './.venv/*' -not -path './.git/*' -prune -exec rm -rf {} +
	@rm -rf .pytest_cache .mypy_cache .ruff_cache
	@find . -maxdepth 3 -type d -name '*.egg-info' -not -path './.venv/*' -prune -exec rm -rf {} +
	@echo "==> Removing Windows path-glitch dirs (e.g. reports;C, scripts;C)"
	@find . -maxdepth 1 -type d -name '*;C' -exec rm -rf {} +
	@echo "==> Done."

apply:
	./scripts/apply_config.sh --rebuild --test --commit --push
