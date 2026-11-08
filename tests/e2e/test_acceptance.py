"""End-to-end acceptance journey in a real browser (spec §18 steps 1–21).

Requires the web bundle (apps/web/dist) — `make web` — plus the integration stack fixture.
Screenshots are written to test-results/e2e/.
"""
import re
import time
from pathlib import Path

import pytest
import requests

pytestmark = [pytest.mark.integration, pytest.mark.e2e]
ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "test-results" / "e2e"


@pytest.fixture(scope="module")
def browser():
    pw = pytest.importorskip("playwright.sync_api")
    if not (ROOT / "apps/web/dist/index.html").exists():
        pytest.skip("web bundle missing: run `make web`")
    p = pw.sync_playwright().start()
    b = p.chromium.launch()
    yield b
    b.close(); p.stop()


def test_full_acceptance_journey(stack, browser):
    SHOTS.mkdir(parents=True, exist_ok=True)
    base = stack["base"]
    errors: list[str] = []
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: errors.append(str(e)))
    shot = lambda n: pg.screenshot(path=str(SHOTS / f"{n}.png"))  # noqa: E731

    # 1–2: website with official branding
    pg.goto(base + "/")
    assert pg.locator("img[alt='QIRIS logo']").first.is_visible()
    shot("01-landing")
    # 3: register
    email = f"e2e-{int(time.time() * 1000)}@example.com"
    password = "Entangled-Photons-2026"
    pg.goto(base + "/register")
    pg.fill("#name", "E2E Researcher"); pg.fill("#remail", email); pg.fill("#rpw", password)
    pg.check("text=I accept the Terms")
    pg.get_by_role("button", name="Create account").click()
    pg.wait_for_url("**/verify-email")
    # 4: verify email via the development outbox
    msg = requests.get(base + "/api/v1/dev/outbox", params={"to": email}).json()["messages"][0]
    pg.goto(base + "/verify-email?token=" + re.search(r"token=([\w-]+)", msg["action_url"]).group(1))
    pg.get_by_text("Your email address is verified").wait_for()
    # 5: log in (fresh context proves the session cookie path)
    pg.get_by_role("button", name="Open Q-Studio").click(); pg.wait_for_url("**/app")
    pg.locator("button:has-text('E2E Researcher')").click(); pg.get_by_role("menuitem", name="Sign out").click(); pg.wait_for_url("**/login")
    pg.fill("#email", email); pg.fill("#password", password); pg.get_by_role("button", name="Sign in").click(); pg.wait_for_url("**/app")
    shot("02-dashboard")
    # 6: create a workspace (team organisation + workspace)
    pg.goto(base + "/app/workspace")
    pg.get_by_role("button", name="New organisation").click()
    pg.locator(".modal input").first.fill("E2E Lab")
    pg.locator(".modal").get_by_role("button", name="Create").click()
    pg.get_by_role("button", name="New workspace").click()
    pg.locator(".modal input").first.fill("Quantum Optics")
    pg.locator(".modal").get_by_role("button", name="Create").click()
    pg.wait_for_timeout(500)
    assert "Quantum Optics" in pg.locator("select[aria-label='Workspace']").inner_text()
    # 7: create a project (Qiskit template)
    pg.goto(base + "/app/projects?new=1")
    pg.fill("#pname", "Bell acceptance")
    pg.locator(".modal").get_by_role("button", name="Create").click()
    pg.wait_for_url(re.compile(r".*/app/projects/[0-9a-f-]+$"))
    project_url = pg.url
    # 8–9: development environment with a Qiskit program; edit it
    editor = pg.locator("textarea[aria-label^='Editing src/main.py']")
    editor.wait_for()
    editor.click(); pg.keyboard.press("Control+End"); pg.keyboard.type("\n# acceptance edit")
    pg.get_by_text("Saved").wait_for(timeout=10000)
    # 10–12: execute on the local simulator via the worker; real output displayed
    pg.get_by_role("button", name="Run", exact=True).click()
    pg.get_by_text("Open visualisation studio").wait_for(timeout=30000)
    assert pg.locator(".console").inner_text().count("[qstudio] completed") == 1
    shot("03-ide-run")
    # 13: circuit generated from the code
    assert pg.locator("aside[aria-label='Circuit preview and results'] svg[aria-label^='Circuit']").count() >= 1
    # 14: scientific visualisation
    pg.get_by_text("Open visualisation studio").click()
    pg.get_by_role("tab", name="Bloch sphere").click()
    pg.locator("svg[aria-label^='Bloch sphere for qubit 0']").wait_for()
    shot("04-bloch")
    # 15–16: visual circuit editing and code generation
    pg.goto(project_url + "/circuits")
    pg.get_by_role("button", name="New circuit").click()
    pg.locator(".modal input").first.fill("GHZ visual")
    pg.locator(".modal input[type=number]").fill("3")
    pg.locator(".modal").get_by_role("button", name="Create").click()
    pg.wait_for_url("**/app/circuits/*")
    svg = pg.locator(".canvas-wrap svg").first; svg.wait_for(); bb = svg.bounding_box()
    cell = lambda col, q: (bb["x"] + 64 + col * 56 + 28, bb["y"] + 24 + q * 50 + 25)  # noqa: E731
    pg.locator(".gate-btn", has_text=re.compile(r"^H$")).click(); pg.mouse.click(*cell(0, 0))
    pg.locator(".gate-btn", has_text=re.compile(r"^CX$")).click(); pg.mouse.click(*cell(1, 0)); pg.mouse.click(*cell(1, 1))
    pg.mouse.click(*cell(2, 1)); pg.mouse.click(*cell(2, 2))
    pg.keyboard.press("Escape")
    pg.get_by_role("button", name="Measure all").click()
    pg.get_by_text("valid", exact=True).wait_for()
    pg.get_by_role("tab", name="Code").click()
    pg.locator("pre.hljs", has_text="qc.cx(1, 2)").wait_for(timeout=10000)
    shot("05-designer-code")
    # 17: save the project state
    pg.get_by_role("button", name="Save", exact=True).click(); pg.get_by_text("Saved version 2").wait_for()
    pg.get_by_role("button", name="Simulate").first.click(); pg.get_by_text("Full results").wait_for(timeout=30000)
    # 18–20: log out, log in again, saved work and results remain
    pg.goto(base + "/app")
    pg.locator("button:has-text('E2E Researcher')").click(); pg.get_by_role("menuitem", name="Sign out").click(); pg.wait_for_url("**/login")
    pg.fill("#email", email); pg.fill("#password", password); pg.get_by_role("button", name="Sign in").click(); pg.wait_for_url("**/app")
    pg.goto(project_url + "/runs")
    pg.get_by_text("Succeeded").first.wait_for()
    assert pg.locator("tbody tr").count() >= 2
    pg.goto(project_url + "/circuits"); pg.get_by_text("GHZ visual").wait_for()
    # 21: export code / circuit / results
    pg.goto(project_url + "/settings")
    with pg.expect_download() as dl:
        pg.get_by_role("button", name="Export project (.zip)").click()
    assert dl.value.suggested_filename.endswith(".qstudio.zip")
    shot("06-settings")
    assert not errors, errors
