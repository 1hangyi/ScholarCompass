"""Interaction contracts: truthful capabilities, history and visible task artifacts.

All sources/models below are synthetic software fixtures. Requests use loopback
only, and user feedback is written to an isolated temporary project directory.
"""
from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import web
from test_system import FakeClient, FakeModel


@contextmanager
def isolated_app(backend=None, seed=None):
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        if seed:
            seed(root)
        ready, servers = threading.Event(), []
        args = SimpleNamespace(port=0)

        def on_ready(server):
            servers.append(server)
            ready.set()

        with patch.object(web, "ROOT", root):
            thread = threading.Thread(target=web.serve,
                args=(args, backend, on_ready, lambda _: FakeClient()), daemon=True)
            thread.start()
            if not ready.wait(5):
                raise AssertionError("Loopback fixture did not start")
            base = f"http://127.0.0.1:{args.port}"

            def request(path, payload=None):
                body = json.dumps(payload).encode() if payload is not None else None
                with urlopen(Request(base + path, body, {"Content-Type": "application/json"}), timeout=5) as response:
                    return json.load(response)

            try:
                yield root, request
            finally:
                servers[0].shutdown()
                thread.join(5)


def submit_and_wait(request):
    identity = request("/api/run", {"question": "search verifier", "top_k": 1, "rounds": 1,
        "request_budget": 1, "sources": ["openalex"], "year_to": datetime.now().year})["id"]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        value = request("/api/status?id=" + identity)
        if not value["active"]:
            return identity, value
        time.sleep(.02)
    raise AssertionError("Synthetic task did not finish")


class InteractionTests(unittest.TestCase):
    def test_no_model_configuration_advertises_only_available_capabilities(self):
        with isolated_app() as (_, request):
            config = request("/api/config")
            self.assertFalse(config["model_configured"])
            self.assertEqual(config["mode"], "retrieval_only")
            self.assertEqual(config["model"], "none")
            for role in ("planning", "semantic_screening", "semantic_audit", "synthesis"):
                self.assertFalse(config["capabilities"][role], role)
            self.assertTrue(config["capabilities"]["feedback_learning"])

    def test_configured_backend_exposes_model_workflow_capabilities(self):
        with isolated_app(FakeModel()) as (_, request):
            config = request("/api/config")
            self.assertTrue(config["model_configured"])
            self.assertEqual(config["mode"], "local_llm")
            for role in ("planning", "semantic_screening", "semantic_audit", "synthesis"):
                self.assertTrue(config["capabilities"][role], role)

    def test_imported_history_is_explicit_in_listing_and_selected_task(self):
        identity = "0" * 31 + "1"
        provenance = {"historical_result_not_a_live_execution": True,
                      "original_run": "synthetic/history", "imported_at": "2026-12-03T00:00:00+00:00"}

        def seed(root):
            folder = root / "runs/web" / identity
            folder.mkdir(parents=True)
            (folder / "state.json").write_text(json.dumps({"status": "completed_needs_review",
                "question": "Synthetic history", "mode": "local_llm"}), encoding="utf-8")
            (folder / "imported_history.json").write_text(json.dumps(provenance), encoding="utf-8")

        with isolated_app(seed=seed) as (_, request):
            recent = request("/api/config")["recent_runs"]
            self.assertTrue(next(row for row in recent if row["id"] == identity)["historical"])
            self.assertEqual(request("/api/status?id=" + identity)["imported_history"], provenance)

    def test_semantic_ranking_without_backend_fails_before_creating_a_task(self):
        with isolated_app() as (root, request):
            before = set((root / "runs/web").iterdir())
            with self.assertRaises(HTTPError) as raised:
                request("/api/run", {"question": "search verifier", "ranking": "qwen"})
            self.assertEqual(raised.exception.code, 400)
            message = json.load(raised.exception)["error"]
            raised.exception.close()
            self.assertIn("configured model backend", message)
            self.assertEqual(set((root / "runs/web").iterdir()), before)

    def test_new_tasks_expose_actual_artifacts_and_truthful_execution_modes(self):
        for backend in (None, FakeModel()):
            with self.subTest(model=backend is not None), isolated_app(backend) as (_, request):
                _, value = submit_and_wait(request)
                self.assertNotIn("imported_history", value)
                self.assertTrue(value["plan"]["topics"])
                self.assertTrue(value["coordinator_decisions"]["decisions"])
                self.assertEqual(len(value["source_requests"]), 1)
                self.assertIn("paper_card_completed", {event["action"] for event in value["events"]})
                self.assertTrue(value["report"])
                roles = {call["role"] for call in value["state"]["model_calls"]}
                if backend is None:
                    self.assertEqual(value["state"]["mode"], "retrieval_only")
                    self.assertEqual(roles, set())
                    self.assertEqual(value["cards"][0]["audit_status"], "extractive_only")
                    self.assertNotIn("semantic_audit", value)
                else:
                    self.assertEqual(value["state"]["mode"], "local_llm")
                    self.assertTrue({"planner", "screener", "reader", "auditor", "synthesizer"} <= roles)
                    self.assertTrue(value["semantic_audit"]["checks"])
                    actions = [event["action"] for event in value["events"]]
                    self.assertLess(actions.index("synthesis_started"), actions.index("synthesis_completed"))

    def test_feedback_from_the_interface_is_saved_and_used_by_the_next_task(self):
        with isolated_app() as (root, request):
            identity, first = submit_and_wait(request)
            paper = first["selected"][0]
            result = request("/api/feedback", {"run_id": identity, "paper_id": paper["id"], "decision": "include"})
            self.assertEqual(result["effect"], "next_run")
            feedback = json.loads((root / "feedback/decisions.json").read_text(encoding="utf-8"))
            self.assertEqual(feedback["history"][0]["paper_snapshot"]["title"], paper["title"])
            _, second = submit_and_wait(request)
            self.assertEqual(second["selected"][0]["feedback"], "include")
            self.assertEqual(second["state"]["feedback_version"], result["version"])
            self.assertFalse(second["feedback_policy"]["enabled"])


if __name__ == "__main__":
    unittest.main()
