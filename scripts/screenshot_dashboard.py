"""Screenshot every dashboard screen and fail on exceptions or browser errors.

Usage: python scripts/screenshot_dashboard.py [base_url] [out_dir] [width]
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

SCREENS = ["LIVE", "OVER", "DAY", "STAT", "PARM"]


def settle(page: Page) -> None:
    page.wait_for_timeout(600)
    page.wait_for_function(
        """() => !document.querySelector('[data-testid="stStatusWidget"], [data-stale="true"]')""", timeout=60_000
    )
    page.wait_for_timeout(2200)  # chart iframes size their panes after load


def open_screen(page: Page, code: str) -> None:
    page.get_by_test_id("stButtonGroup").first.get_by_text(code).first.click()
    settle(page)


def main() -> int:
    base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8501"
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "reports/ui_audit")
    width = int(sys.argv[3]) if len(sys.argv) > 3 else 1600
    out.mkdir(parents=True, exist_ok=True)
    failed = 0
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": 1000})
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(base, wait_until="domcontentloaded")
        page.get_by_test_id("stButtonGroup").first.wait_for(timeout=60_000)
        for i, code in enumerate(SCREENS, 1):
            open_screen(page, code)
            exc = page.get_by_test_id("stException")
            text = exc.first.inner_text() if exc.count() else ""
            overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            # Streamlit scrolls an inner container, so grow the viewport to its content.
            h = page.evaluate("document.querySelector('[data-testid=\"stMain\"]').scrollHeight")
            page.set_viewport_size({"width": width, "height": max(1000, h)})
            page.wait_for_timeout(900)
            page.screenshot(path=out / f"{i}_{code.lower()}.png")
            page.set_viewport_size({"width": width, "height": 1000})
            ok = not text and not errors and overflow <= 0
            failed += not ok
            print(f"{code}: {'ok' if ok else 'FAIL'} height={h} overflow={overflow} {text[:900]} {errors}")
            errors.clear()
        fonts = page.evaluate("[...document.fonts].filter(f => f.status === 'loaded').map(f => f.family + ' ' + f.weight)")
        print("fonts:", sorted(set(fonts)))
        browser.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
