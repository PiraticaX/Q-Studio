"""Browser acceptance journey for Knowledge Copilot (Playwright + Chromium, local stack only)."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import pytest
import os

pytestmark = [pytest.mark.integration, pytest.mark.e2e]
ROOT = Path(__file__).resolve().parents[2]


def test_imported_model_phrases_verified_answer(stack, client, browser):
    neural = os.environ.get("QSTUDIO_TEST_GGUF")
    u = client("Local weights")
    base = stack["base"]
    ctx = browser.new_context()
    ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
    ctx.add_cookies([{"name": c.name, "value": c.value, "url": base} for c in u.s.cookies])
    page = ctx.new_page()
    try:
        page.goto(base + "/app/settings/privacy")
        page.locator("#neural-model").set_input_files({"name": "invalid.gguf", "mimeType": "application/octet-stream", "buffer": b"GGUF"})
        page.get_by_text("Choose the qualified SmolLM2-135M-Instruct Q4_K_M GGUF.", exact=True).wait_for()
        page.locator("#phrase-model").set_input_files(ROOT / "apps/web/public/models/qstudio-en.json")
        page.get_by_role("button", name="Remove phrasing model").wait_for()
        if neural:
            page.locator("#neural-model").set_input_files(neural)
            page.get_by_role("button", name="Remove neural model").wait_for()
        page.goto(base + "/app/copilot")
        page.fill("#kc-query", "Hadamard gate")
        page.press("#kc-query", "Enter")
        if neural:
            page.get_by_role("heading", name="Local model draft").or_(page.get_by_text("Verified explanation retained.", exact=True)).wait_for(timeout=65000)
        else:
            page.get_by_text("On-device phrasing · verified sources below").wait_for()
        page.get_by_role("heading", name="Evidence").wait_for()
        page.goto(base + "/app/settings/privacy")
        if neural:
            other_page = ctx.new_page()
            other_page.goto(base + "/app/settings/privacy")
            other_page.get_by_role("button", name="Remove neural model").wait_for()
            page.get_by_label("Enable local answer rewriting", exact=True).uncheck()
            from playwright.sync_api import expect
            expect(other_page.get_by_label("Enable local answer rewriting", exact=True)).not_to_be_checked()
            page.get_by_role("button", name="Remove neural model").click()
            expect(other_page.get_by_role("button", name="Remove neural model")).to_have_count(0)
            other_page.close()
        page.get_by_role("button", name="Remove phrasing model").click()
        page.reload()
        page.locator("#phrase-model").wait_for()
        assert page.get_by_role("button", name="Remove neural model").count() == 0
        assert page.get_by_role("button", name="Remove phrasing model").count() == 0
    finally:
        ctx.close()
SHOTS = ROOT / "test-results" / "e2e"
BELL = {"num_qubits": 2, "num_clbits": 2, "operations": [
    {"id": "h", "gate": "h", "qubits": [0]}, {"id": "cx", "gate": "cx", "qubits": [0, 1]},
    {"id": "m0", "gate": "measure", "qubits": [0], "clbits": [0]}, {"id": "m1", "gate": "measure", "qubits": [1], "clbits": [1]}]}
PARTIAL = "from qiskit import QuantumCircuit\nqc = QuantumCircuit(2, 2)\nqc.h(0)\nqc.initialize([1, 0], 1)\nqc.cx(0, 1)\n"


@pytest.fixture(scope="module")
def browser():
    pw = pytest.importorskip("playwright.sync_api")
    if not (ROOT / "apps/web/dist/index.html").exists():
        pytest.skip("web bundle missing: run `make web`")
    p = pw.sync_playwright().start()
    b = p.chromium.launch()
    yield b
    b.close(); p.stop()


def test_knowledge_copilot_journey(stack, client, browser):
    SHOTS.mkdir(parents=True, exist_ok=True)
    base = stack["base"]
    u = client("KC Browser")
    proj = u.ok("POST", "/projects", json={"workspace_id": u.workspace, "name": "KC journey"})["project"]
    circ = u.ok("POST", f"/projects/{proj['id']}/circuits", json={"name": "bell", "qsir": BELL})["circuit"]
    u.ok("PUT", f"/projects/{proj['id']}/file", json={"path": "partial.py", "content": PARTIAL})
    failed = u.wait_job(u.ok("POST", f"/projects/{proj['id']}/jobs", json={"kind": "native", "source": "raise RuntimeError('x')"})["job"]["id"])
    other = client("KC Other")
    op = other.ok("POST", "/projects", json={"workspace_id": other.workspace, "name": "private"})["project"]
    oc = other.ok("POST", f"/projects/{op['id']}/circuits", json={"name": "secret circuit", "qsir": BELL})["circuit"]

    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    ctx.add_cookies([{"name": c.name, "value": c.value, "url": base} for c in u.s.cookies])
    pg = ctx.new_page()
    hosts, errors = set(), []
    # Every API call (fetch/XHR) the UI makes; static font files from the existing design are not API traffic.
    pg.on("request", lambda r: hosts.add(urlparse(r.url).netloc) if r.resource_type in ("xhr", "fetch", "websocket", "eventsource") else None)
    pg.on("pageerror", lambda e: errors.append(str(e)))
    shot = lambda n: pg.screenshot(path=str(SHOTS / f"kc-{n}.png"))  # noqa: E731

    # 1–4: open the circuit, explain it — real metrics and approved gate explanations
    pg.goto(f"{base}/app/circuits/{circ['id']}")
    pg.get_by_role("button", name="Knowledge").click()
    modal = pg.locator(".modal")
    modal.get_by_text("Local knowledge only").wait_for()
    modal.get_by_role("button", name="Explain circuit").click()
    modal.get_by_text("Verified facts").wait_for()
    assert modal.get_by_text("CX q0 → q1").count() >= 1
    assert modal.get_by_text("Bell-state preparation pattern", exact=False).count() >= 1
    assert modal.get_by_text("Controlled-X (CNOT)").count() >= 1
    assert modal.get_by_text("Verified from QSIR").count() >= 1
    shot("01-explain-circuit")
    pg.keyboard.press("Escape")

    # 5–6: select a static-analysis diagnostic and see its exact explanation
    pg.goto(f"{base}/app/copilot")
    pg.get_by_role("heading", name="Knowledge Copilot").wait_for()
    pg.select_option("#kc-project", proj["id"])
    pg.select_option("#kc-kind", "file")
    pg.locator("#kc-ref").select_option(label="partial.py")
    pg.get_by_role("button", name="Explain conversion diagnostics").click()
    pg.get_by_text("qsir_unrepresentable_api").first.wait_for()
    pg.get_by_role("button", name="Explain", exact=True).first.click()
    pg.get_by_text("Can Q-Studio convert it?").wait_for()
    assert pg.get_by_text("Verified from static analysis").count() >= 1
    shot("02-diagnostic")

    # 7–9: diagnose a failed run from its real events
    pg.goto(f"{base}/app/projects/{proj['id']}/jobs/{failed['id']}")
    pg.get_by_role("button", name="Knowledge Copilot").click()
    pg.locator(".modal").get_by_role("button", name="Diagnose this run").click()
    pg.locator(".modal").get_by_text("Timeline (latest events)").wait_for()
    assert pg.locator(".modal").get_by_text(failed["error_code"]).count() >= 1
    assert pg.locator(".modal").get_by_text("Verified from job timeline").count() >= 1
    shot("03-diagnose-run")
    pg.keyboard.press("Escape")

    # 10–11: search export help and open the linked article (keyboard submit)
    pg.goto(f"{base}/app/copilot")
    pg.fill("#kc-query", "How do I export results?")
    pg.press("#kc-query", "Enter")
    pg.get_by_role("heading", name="Export formats").wait_for()
    pg.get_by_role("link", name="Open article").click()
    pg.wait_for_url("**/app/copilot?article=export-formats")
    pg.get_by_text("Source knowledge/product/export-formats.md", exact=False).wait_for()
    shot("04-article")

    # unknown question → explicit, honest fallback
    pg.goto(f"{base}/app/copilot")
    pg.fill("#kc-query", "write me a poem about the sea")
    pg.get_by_role("button", name="Ask").click()
    pg.get_by_text("Q-Studio does not have enough verified information to answer this.", exact=False).wait_for()

    # 13: an unauthorised resource cannot be explained (same API the UI uses)
    r = pg.request.post(f"{base}/api/v1/knowledge-copilot/resolve", headers={"X-CSRF-Token": u.csrf},
                        data={"intent": "EXPLAIN_CIRCUIT", "circuit_id": oc["id"], "job_ids": []})
    assert r.status == 404 and "secret circuit" not in r.text()

    # 14: native styling — tokens/components, no gradients, no chat bubbles
    bg = pg.evaluate("getComputedStyle(document.querySelector('.panel')).backgroundImage")
    assert bg == "none"
    assert pg.locator(".panel").count() >= 2 and pg.locator("[class*=bubble]").count() == 0

    # 12: no external model/provider (or any external API host) was contacted
    assert hosts <= {urlparse(base).netloc}, hosts
    assert not errors, errors
    ctx.close()


def test_device_model_selects_only_authorized_reading(stack, client, browser):
    u = client("On-device model")
    base = stack["base"]
    ctx = browser.new_context()
    ctx.add_cookies([{"name": c.name, "value": c.value, "url": base} for c in u.s.cookies])
    # Contract double for browsers on CI without installed weights.
    ctx.add_init_script("""Object.defineProperty(window, 'LanguageModel', {value: {
        availability: async () => 'available',
        create: async () => ({prompt: async () => window.modelOutput || '1', destroy() {}})
    }});""")
    pg = ctx.new_page()
    try:
        pg.goto(base + "/app/settings/privacy")
        pg.get_by_label("Use the installed browser model").check()
        pg.goto(base + "/app/copilot")
        pg.fill("#kc-query", "Hadamard gate")
        pg.press("#kc-query", "Enter")
        pg.get_by_role("heading", name="On-device suggested reading").wait_for()
        pg.evaluate("window.modelOutput = 'invented evidence'")
        pg.fill("#kc-query", "CNOT gate")
        pg.press("#kc-query", "Enter")
        pg.get_by_role("heading", name="CX gate (cx)", exact=True).wait_for()
        assert pg.get_by_text("invented evidence").count() == 0
        assert pg.get_by_role("heading", name="On-device suggested reading").count() == 0
    finally:
        ctx.close()
