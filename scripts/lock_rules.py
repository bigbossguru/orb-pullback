"""Fix rules/parameters after prototype acceptance (§9.2): record config hash + git tag."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from orb_pullback.atomic_io import atomic_write_bytes, atomic_write_json
from orb_pullback.config import (
    DEFAULT_CONFIG_PATH,
    config_hash,
    load_config,
    locked_config_path,
    read_rules_lock,
    rules_lock_fields,
)
from orb_pullback.runtime_config import reset_runtime_to_factory


def promote_factory_to_locked() -> None:
    """Replace locked overlay with factory image bytes and drop the Explore draft."""
    locked_path = locked_config_path()
    locked_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_bytes(locked_path, DEFAULT_CONFIG_PATH.read_bytes())
    reset_runtime_to_factory()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Lock ORB-Pullback rules (§9.2)")
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--from-factory",
        action="store_true",
        help="Promote image config/config.yaml → state/locked_config.yaml and reset Explore draft",
    )
    source.add_argument(
        "--keep-ui-lock",
        action="store_true",
        help="Keep locked_config.yaml as is (default; promotes factory only if none exists)",
    )
    args = parser.parse_args(argv)

    promoted = args.from_factory or not locked_config_path().exists()
    if promoted:
        promote_factory_to_locked()
    elif config_hash(source="locked") != config_hash(source="factory"):
        print(
            "NOTE: keeping state/locked_config.yaml, which differs from image config. "
            "Pass --from-factory to apply config/config.yaml."
        )

    cfg = load_config(source="locked")
    new_hash = config_hash(source="locked")
    prev = read_rules_lock()
    fields = rules_lock_fields()

    if prev and prev.get("config_hash") and prev.get("config_hash") != new_hash:
        from orb_pullback.report.artifacts import archive_voided_forward_sample

        moved = archive_voided_forward_sample()
        print(f"config hash changed — archived forward artifacts: {moved or '(none)'}")

    # Preserve forward start ONLY when config + calendar fingerprint are unchanged.
    # Never recompute calendar_hash_through_lock here — that would launder edits to
    # past calendar rows (§9.2).
    if (
        prev
        and prev.get("config_hash") == new_hash
        and prev.get("locked_at_utc")
        and prev.get("calendar_hash_through_lock")
        and prev.get("calendar_hash_through_lock") == fields.get("calendar_hash_through_lock")
    ):
        fields["locked_at_utc"] = str(prev["locked_at_utc"])
        fields["calendar_hash_through_lock"] = str(prev["calendar_hash_through_lock"])
    elif prev and prev.get("config_hash") == new_hash and prev.get("locked_at_utc"):
        # Config same but calendar through old lock date may have drifted.
        from orb_pullback.config import calendar_hash, calendar_path, lock_date_et
        from orb_pullback.report.artifacts import archive_voided_forward_sample

        old_through = lock_date_et(prev)
        if old_through is not None:
            current_cal = calendar_hash(old_through, calendar_path(cfg))
            if current_cal == prev.get("calendar_hash_through_lock"):
                fields["locked_at_utc"] = str(prev["locked_at_utc"])
                fields["calendar_hash_through_lock"] = str(prev["calendar_hash_through_lock"])
            else:
                # Past calendar rows changed → void forward before accepting new fingerprint.
                moved = archive_voided_forward_sample()
                print(f"calendar drift — archived forward artifacts: {moved or '(none)'}")

    h, tag = fields["config_hash"], fields["tag"]
    state = Path(cfg["paths"]["state_dir"]) / "rules_lock.json"
    payload = {
        **fields,
        "note": "Forward sample starts after this lock. Any rule change voids the sample.",
        "source": "factory" if promoted else "keep_ui_lock",
    }
    atomic_write_json(state, payload)

    print(json.dumps(payload, indent=2))
    print(
        "Create git tag on the host (git is not in the slim image):\n"
        f"  git tag -a {tag} -m \"ORB-Pullback rules lock config_hash={h}\""
    )


if __name__ == "__main__":
    main()
