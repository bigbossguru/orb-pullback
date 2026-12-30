"""Screenshot Streamlit History tab for layout QA."""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "reports" / "screenshots"
URL = "http://127.0.0.1:8501"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1100})
        page.goto(URL, wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(2500)
        # Open History tab
        page.get_by_role("tab", name="History").click()
        page.wait_for_timeout(2500)
        page.screenshot(path=str(OUT / "history_full.png"), full_page=True)
        # Crop focus around FUNNEL if present
        funnel = page.locator("text=FUNNEL").first
        if funnel.count():
            box = funnel.bounding_box()
            page.screenshot(path=str(OUT / "history_funnel.png"), full_page=False)
            print("funnel_box", box)
        else:
            print("FUNNEL not found")
        browser.close()
        print("wrote", OUT)


if __name__ == "__main__":
    main()
