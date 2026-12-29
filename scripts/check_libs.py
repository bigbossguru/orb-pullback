"""Stage 1: verify Python 3.13 + required libraries import together."""

from __future__ import annotations

import importlib
import sys


REQUIRED = [
    ("yfinance", "yfinance"),
    ("pandas", "pandas"),
    ("numpy", "numpy"),
    ("streamlit", "streamlit"),
    ("lightweight_charts_v5", "streamlit-lightweight-charts-v5"),
    ("pytest", "pytest"),
    ("yaml", "PyYAML"),
]


def main() -> int:
    print(f"Python: {sys.version}")
    if sys.version_info[:2] != (3, 13):
        print(f"FAIL: expected Python 3.13.x, got {sys.version_info[:3]}")
        return 1

    failed = False
    for module_name, dist_name in REQUIRED:
        try:
            mod = importlib.import_module(module_name)
            version = getattr(mod, "__version__", "unknown")
            print(f"OK  {dist_name}: import={module_name} version={version}")
        except Exception as exc:  # noqa: BLE001 — report any import failure
            failed = True
            print(f"FAIL {dist_name}: {exc!r}")

    # Chart package smoke: module must expose Streamlit component helpers.
    try:
        import lightweight_charts_v5 as lwc

        attrs = [a for a in dir(lwc) if not a.startswith("_")]
        print(f"OK  lightweight_charts_v5 public attrs ({len(attrs)}): {attrs[:12]}")
    except Exception as exc:  # noqa: BLE001
        failed = True
        print(f"FAIL lightweight_charts_v5 introspection: {exc!r}")

    try:
        from orb_pullback.config import load_config

        cfg = load_config()
        print(f"OK  config loaded; primary={cfg['primary_instrument']}")
    except Exception as exc:  # noqa: BLE001
        failed = True
        print(f"FAIL config load: {exc!r}")

    if failed:
        print("RESULT: FAILED")
        return 1
    print("RESULT: PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
