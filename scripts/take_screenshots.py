"""Regenerate the README screenshots (docs/screenshots/*.png) by playing the demo.

Needs: fresh demo data (python -m app.seed --reset), the server on 8001,
`pip install playwright` and Microsoft Edge (no browser download needed).
Run:   .venv\\Scripts\\python scripts\\take_screenshots.py
It changes the demo data; reset afterwards.
"""
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8001"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)

# Silent stand-ins for speech so typed chat isn't read aloud during capture.
QUIET = "speechSynthesis.speak = u => setTimeout(() => u.onend && u.onend(), 10);"

link = httpx.get(f"{BASE}/api/demo").json()[0]["projects"][0]["client_link"]


def shot(page, name, **kw):
    page.screenshot(path=str(OUT / f"{name}.png"), **kw)
    print("saved", name)


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    ctx = b.new_context(viewport={"width": 1366, "height": 900})
    ctx.add_init_script(QUIET)
    page = ctx.new_page()

    page.goto(BASE + "/", wait_until="networkidle")
    shot(page, "01_start")

    # Onboarding (option A: a second client, Bloom & Co, from a PDF). Not saved.
    page.goto(BASE + "/agency/northwind/new", wait_until="networkidle")
    page.set_input_files("#file", str(ROOT / "app/web/samples/Bloom_Florist_SOW.pdf"))
    page.click("#extract")
    page.wait_for_selector("#stage-review:not([hidden])", timeout=60000)
    page.wait_for_timeout(400)
    shot(page, "02_onboarding_review", full_page=True)

    # Client conversation (typed; same path as voice)
    page.goto(BASE + link, wait_until="networkidle")
    page.uncheck("#opt-handsfree")
    page.click("#start")
    page.wait_for_selector(".line.agent")
    for i, text in enumerate(["How's the app going?", "Can you add live GPS tracking for the drivers?",
                              "No wait, I meant push notifications."], start=2):
        page.fill("#msg", text)
        page.click("#send")
        page.wait_for_function(f"document.querySelectorAll('.line.agent').length >= {i}", timeout=60000)
    page.wait_for_timeout(500)
    shot(page, "03_client_conversation")

    # Agency side: slip arrives after End
    agency = ctx.new_page()
    agency.goto(BASE + "/agency/northwind", wait_until="networkidle")
    page.click("#end")
    agency.wait_for_selector(".slip:not(.approved) [data-approve]", timeout=60000)
    agency.wait_for_timeout(800)
    shot(agency, "04_agency_slip", clip={"x": 0, "y": 0, "width": 1366, "height": 860})
    agency.click(".slip:not(.approved) [data-approve]")
    agency.wait_for_timeout(1200)
    shot(agency, "05_agency_approved", clip={"x": 0, "y": 0, "width": 1366, "height": 860})

    page.wait_for_timeout(3500)  # client page polls every 3 s
    shot(page, "06_client_quote_sent", full_page=True)

    mobile = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    m = mobile.new_page()
    m.goto(BASE + link, wait_until="networkidle")
    shot(m, "07_client_mobile")
    b.close()
