"""Fix rules/parameters after prototype acceptance (§9.2): record config hash + git tag."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from orb_pullback.atomic_io import atomic_write_json
from orb_pullback.config import config_hash, load_config


def main() -> None:
    cfg = load_config()
    h = config_hash()
    tag = f"rules-lock-{h}"
    state = Path(cfg["paths"]["state_dir"]) / "rules_lock.json"
    payload = {
        "config_hash": h,
        "tag": tag,
        "locked_at_utc": datetime.now(timezone.utc).isoformat(),
        "note": "Forward sample starts after this lock. Any rule change voids the sample.",
    }
    atomic_write_json(state, payload)

    print(json.dumps(payload, indent=2))
    print(
        f"Create git tag on the host (git is not in the slim image):\n"
        f"  git tag -a {tag} -m \"ORB-Pullback rules lock config_hash={h}\""
    )


if __name__ == "__main__":
    main()
