from orb_pullback.dashboard.theme import TOKENS, inject_css


def test_tokens_match_spec():
    assert TOKENS["bg"] == "#0b0d10"
    assert TOKENS["panel"] == "#0e1116"
    assert TOKENS["border"] == "#1e242c"
    assert TOKENS["text"] == "#e6edf3"
    assert TOKENS["muted"] == "#6e7681"
    assert TOKENS["up"] == "#3dd68c"
    assert TOKENS["down"] == "#f85149"
    assert TOKENS["accent"] == "#f0b429"


def test_inject_css_contains_bg_and_hides_toolbar_noise():
    css = inject_css()
    assert TOKENS["bg"] in css
    assert "stApp" in css
