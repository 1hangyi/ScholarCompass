"""Optional Windows headless Edge UI test. Uses an isolated profile and fixture server.

Requires the development-only websockets package. Never accesses the lab model or paper APIs.
Screenshots and test fixtures are retained under runs/ui_qa; not part of production data.
"""
import base64
import argparse
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from urllib.request import urlopen
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import web
from test_system import FakeClient, FakeModel
from websockets.sync.client import connect


class CDP:
    def __init__(self, url):
        self.manager = connect(url, max_size=25 * 1024**2, open_timeout=15)
        self.ws = self.manager.__enter__()
        self.index = 0
        self.errors = []

    def call(self, method, params=None):
        self.index += 1
        key = self.index
        self.ws.send(json.dumps({"id": key, "method": method, "params": params or {}}))
        while True:
            value = json.loads(self.ws.recv(timeout=20))
            if value.get("method") == "Runtime.exceptionThrown":
                self.errors.append(value["params"])
            if value.get("id") == key:
                if "error" in value:
                    raise RuntimeError(value["error"])
                return value.get("result", {})

    def js(self, expression):
        response = self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
        if "exceptionDetails" in response:
            raise RuntimeError(response["exceptionDetails"])
        return response.get("result", {}).get("value")

    def until(self, expression, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.js(expression):
                return
            time.sleep(.1)
        raise AssertionError("UI condition timed out: " + expression)

    def screenshot(self, file):
        data = self.call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
        file.write_bytes(base64.b64decode(data["data"]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", default="runs/qwen_research_004")
    args_cli = parser.parse_args()
    artifacts = ROOT / "runs/ui_qa"
    artifacts.mkdir(parents=True, exist_ok=True)
    site = artifacts / ("site_" + str(time.time_ns()))
    site.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "ui.html", site / "ui.html")
    shutil.copytree(ROOT / "static", site / "static", dirs_exist_ok=True)
    fixture = ROOT / args_cli.fixture
    if not fixture.exists():
        raise RuntimeError("Real saved sample needed for visual QA: " + str(fixture))
    fixture_cards = json.loads((fixture / "cards.json").read_text(encoding="utf-8"))
    expected_quotes = sum(max(1, len(c.get("quote_parts", []))) for c in fixture_cards[0]["claims"])
    sample_id = "00000000000000000000000000000001"
    sample = site / "runs/web" / sample_id
    shutil.copytree(fixture, sample, dirs_exist_ok=True)
    ready, servers = threading.Event(), []
    args = SimpleNamespace(port=0)
    def on_ready(server):
        servers.append(server); ready.set()
    edge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    if not edge.exists():
        raise RuntimeError("Microsoft Edge executable not found")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0)); debug_port = sock.getsockname()[1]
    profile = artifacts / ("edge_profile_" + str(time.time_ns()))
    browser, cdp = None, None
    checks = []
    def check(name, expression):
        assert cdp.js(expression), name
        checks.append(name)
    try:
        with patch.object(web, "ROOT", site):
            thread = threading.Thread(target=web.serve, args=(args, FakeModel(), on_ready, lambda _: FakeClient()), daemon=True)
            thread.start(); assert ready.wait(5)
            browser = subprocess.Popen([str(edge), "--headless=new", "--disable-gpu", "--no-first-run",
                "--no-default-browser-check", "--disable-extensions", "--disable-background-networking",
                "--remote-debugging-address=127.0.0.1", f"--remote-debugging-port={debug_port}",
                f"--user-data-dir={profile}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW)
            deadline = time.monotonic() + 25
            target = None
            while time.monotonic() < deadline:
                try:
                    with urlopen(f"http://127.0.0.1:{debug_port}/json/list", timeout=2) as response:
                        pages = json.load(response)
                    target = next((page for page in pages if page["type"] == "page"), None)
                    if target: break
                except Exception:
                    time.sleep(.2)
            if not target: raise RuntimeError("Headless browser did not start")
            cdp = CDP(target["webSocketDebuggerUrl"])
            cdp.call("Page.enable"); cdp.call("Runtime.enable")
            cdp.call("Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 1040, "deviceScaleFactor": 1, "mobile": False})
            cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{args.port}/"})
            cdp.until("document.querySelectorAll('.paper-card').length === 3")
            check("default_results_hide_technical_details", "!document.body.innerText.includes('model_supported_needs_human_review') && !document.body.innerText.includes('词法匹配') && !document.body.innerText.includes('Qwen3')")
            check("composer_collapsed_for_saved_results", "document.getElementById('composer').hidden")
            check("desktop_has_no_horizontal_overflow", "document.documentElement.scrollWidth <= innerWidth")
            cdp.screenshot(artifacts / "desktop.png")
            cdp.js("document.querySelector('.paper-card .text-button').click()")
            cdp.until("document.getElementById('evidenceDialog').open")
            check("source_evidence_drawer", f"document.querySelectorAll('#evidenceContent blockquote').length === {expected_quotes}")
            cdp.screenshot(artifacts / "evidence.png")
            cdp.js("document.getElementById('evidenceDialog').close();document.getElementById('tabSummary').click()")
            check("readable_summary_without_internal_ids", "!document.getElementById('summary').hidden && document.querySelectorAll('.summary-section').length >= 3 && !document.getElementById('summary').innerText.includes('P37d41bf25601')")
            cdp.screenshot(artifacts / "summary.png")
            cdp.js("document.getElementById('tabAll').click()")
            check("candidate_pagination", "document.querySelectorAll('.paper-card').length === 20 && !document.getElementById('loadMore').hidden")
            cdp.js("document.getElementById('loadMore').click()")
            check("candidate_load_more", "document.querySelectorAll('.paper-card').length === 40")
            cdp.js("document.getElementById('filter').value='this-does-not-exist';document.getElementById('filter').dispatchEvent(new Event('input'))")
            check("filter_empty_state", "document.querySelectorAll('.paper-card').length === 0 && document.querySelector('.no-results') !== null")
            cdp.js("document.getElementById('filter').value='';document.getElementById('filter').dispatchEvent(new Event('input'));document.getElementById('tabPapers').click();document.querySelector('.feedback-button').click()")
            cdp.until("document.getElementById('toast').textContent.includes('已标记为相关')")
            checks.append("feedback_action")
            downloads = artifacts / "downloads"; downloads.mkdir(exist_ok=True)
            cdp.call("Page.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(downloads)})
            cdp.js("document.getElementById('exportMenu').open=true;document.getElementById('exportReport').click()")
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and not list(downloads.glob("*.md")): time.sleep(.1)
            assert list(downloads.glob("*.md")), "report_download"
            checks.append("report_download")
            cdp.js("document.getElementById('activityButton').click()")
            check("diagnostics_are_opt_in", "document.getElementById('activityDialog').open && !document.querySelector('#activityContent details').open")
            cdp.js("document.getElementById('activityDialog').close();document.getElementById('newResearch').click()")
            check("new_research_form", "!document.getElementById('composer').hidden && !document.getElementById('searchSettings').open")
            check("new_research_hides_previous_results", "document.getElementById('results').hidden")
            cdp.js("document.getElementById('toast').hidden=true")
            cdp.screenshot(artifacts / "composer.png")
            cdp.js("document.querySelector('[data-example]').click()")
            check("example_fills_question", "document.getElementById('question').value.includes('代码生成')")
            cdp.js("document.getElementById('question').value='[界面测试] search verifier';document.getElementById('start').click()")
            cdp.until("document.getElementById('resultQuestion').textContent.includes('[界面测试]') && document.getElementById('status').textContent === '已完成'", timeout=20)
            checks.append("new_task_submission_and_polling_with_fixtures")
            cdp.js("[...document.querySelectorAll('.history-item')].find(e=>e.textContent.includes('test time scaling')).click()")
            cdp.until("document.querySelectorAll('.paper-card').length === 3")
            checks.append("history_switch")
            cdp.call("Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True})
            cdp.js("window.scrollTo(0,0);document.getElementById('toast').hidden=true"); time.sleep(.3)
            check("mobile_has_no_horizontal_overflow", "document.documentElement.scrollWidth <= innerWidth")
            cdp.screenshot(artifacts / "mobile.png")
            cdp.js("document.getElementById('navToggle').click()")
            check("mobile_navigation", "document.body.classList.contains('nav-open')")
            cdp.js("document.getElementById('newResearch').click()")
            check("mobile_new_research_closes_navigation", "!document.body.classList.contains('nav-open') && !document.getElementById('composer').hidden")
            cdp.screenshot(artifacts / "mobile_composer.png")
            assert not cdp.errors, cdp.errors
            checks.append("no_javascript_exceptions")
            (artifacts / "browser_checks.json").write_text(json.dumps({"checks": checks, "count": len(checks),
                "test_backend": "synthetic_fixture", "visual_data": "saved real sample; no new model or paper API calls"}, indent=2), encoding="utf-8")
            print(json.dumps({"passed": len(checks), "screenshots": str(artifacts)}, ensure_ascii=True))
    finally:
        if cdp:
            try: cdp.call("Browser.close")
            except Exception: pass
            cdp.ws.close()
            cdp.manager.__exit__(None, None, None)
        if browser:
            try: browser.wait(timeout=8)
            except subprocess.TimeoutExpired: browser.terminate()
        for server in servers: server.shutdown()


if __name__ == "__main__":
    main()
