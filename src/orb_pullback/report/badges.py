"""§9 reporting badges / disclaimers."""

from __future__ import annotations

from typing import Any

from orb_pullback.profiles import factory_overrides


def profile_differs_from_factory(profile: dict[str, Any] | None) -> bool:
    if not profile:
        return False
    overrides = profile.get("overrides") or {}
    if not overrides:
        return False
    factory = factory_overrides()
    for key, fval in factory.items():
        if key not in overrides:
            continue
        if overrides[key] != fval:
            return True
    return False


def tuned_on_history_badge(profile: dict[str, Any] | None) -> str | None:
    """§9: mark when parameters were changed vs factory on this history."""
    if profile_differs_from_factory(profile):
        return "Параметры подбирались на этой истории"
    return None
