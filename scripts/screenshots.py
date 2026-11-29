"""Capture UI screenshots into docs/ (needs a running server and `pip install playwright`).

    python scripts/screenshots.py [--base http://127.0.0.1:8000] [--chrome /usr/bin/google-chrome]
"""
import argparse
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

DOCS = Path(__file__).resolve().parent.parent / "docs"


async def main(base: str, chrome: str | None):
    async with async_playwright() as p:
        kw = {"executable_path": chrome, "args": ["--no-sandbox"]} if chrome else {}
        b = await p.chromium.launch(**kw)
        await (await b.new_page()).request.post(base + "/api/reset")
        pg = await b.new_page(viewport={"width": 1280, "height": 860})
        await pg.goto(base + "/#inbox")
        await pg.wait_for_timeout(800)
        await pg.click("#run-all")
        await pg.wait_for_timeout(1500)
        await pg.evaluate("showTab('approvals')")
        await pg.wait_for_timeout(1000)
        await pg.screenshot(path=str(DOCS / "screenshot-approvals.png"))
        # open the trace of the safety job
        await pg.evaluate("showTab('tickets')")
        await pg.wait_for_timeout(800)
        await pg.evaluate("openTrace(S.tickets.find(t => t.safety === 'critical').runs[0])")
        await pg.wait_for_timeout(900)
        await pg.evaluate("document.querySelectorAll('#d-body details').forEach((d,i) => { if (i === 14) d.open = true }); document.querySelector('#d-body').scrollTop = 640")
        await pg.screenshot(path=str(DOCS / "screenshot-agent-trace.png"))
        await pg.evaluate("document.querySelector('#d-close').click(); showTab('summary')")
        await pg.wait_for_timeout(1200)
        await pg.screenshot(path=str(DOCS / "screenshot-owner-summary.png"))
        m = await b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        await m.goto(base + "/#tickets")
        await m.wait_for_timeout(1200)
        await m.screenshot(path=str(DOCS / "screenshot-mobile-jobs.png"))
        await b.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--chrome", default=None)
    a = ap.parse_args()
    asyncio.run(main(a.base, a.chrome))
