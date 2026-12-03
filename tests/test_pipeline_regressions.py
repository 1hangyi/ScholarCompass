"""Offline regression fixtures: concurrency and schema handling, not model quality."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agents import Agent, audit_card
from research import Research, validate_semantic_checks, validate_synthesis
import sources
from sources import SourceClient, base_record


class FixtureClient:
    mode = "synthetic_fixture"

    def search(self, source, query, *args):
        record = base_record(source, "fixture", "Synthetic search method", authors=["Test Author"],
                             year=2024, doi="10.0000/schema-fixture", url="https://example.org/fixture",
                             abstract="We propose a search method for candidate selection. This is a software fixture.")
        return [record], {"source": source, "query": query, "status": "ok", "count": 1}


class SchemaFixtureModel:
    def __init__(self, invalid_role, invalid_value, persistent=False):
        self.invalid_role, self.invalid_value, self.persistent = invalid_role, invalid_value, persistent
        self.calls = Counter()

    def __call__(self, messages, options):
        instruction = messages[0]["content"]
        payload = json.loads(messages[1]["content"])
        if instruction.startswith("Decompose"):
            role = "planner"
            result = {"topics": [{"name": "搜索", "query": "search"}]}
        elif instruction.startswith("Judge relevance"):
            role = "screener"
            result = {"decisions": [{"paper_id": p["paper_id"], "include": True, "reason": "fixture"}
                                    for p in payload["papers"]]}
        elif instruction.startswith("Read this"):
            role = "reader"
            result = {"paper_id": payload["paper_id"], "claims": [{"statement": "作者提出候选选择的搜索方法。",
                      "kind": "method", "claim_type": "author_proposal",
                      "evidence_ids": [payload["evidence"][0]["id"]]}], "limitations": []}
        elif instruction.startswith("Judge whether"):
            role = "auditor"
            result = {"checks": [{"paper_id": c["paper_id"], "claim_index": c["claim_index"],
                                  "verdict": "supported", "reason": "fixture"} for c in payload["claims"]]}
        else:
            role = "synthesizer"
            result = {"overview": "合成夹具", "themes": [{"name": "方法", "summary": "测试总结。",
                      "paper_ids": [c["paper_id"] for c in payload["cards"]]}], "gaps": []}
        self.calls[role] += 1
        if role == self.invalid_role and (self.calls[role] == 1 or self.persistent):
            result.update(self.invalid_value)
        return json.dumps(result, ensure_ascii=False), {"synthetic_fixture": True}


class SchemaRegressionTests(unittest.TestCase):
    def test_role_schema_errors_receive_one_recorded_repair(self):
        cases = [("screener", {"decisions": None}), ("auditor", {"checks": []}),
                 ("synthesizer", {"themes": [{"name": "主题", "summary": "无来源论断", "paper_ids": ["unknown"]}]})]
        for role, invalid in cases:
            with self.subTest(role=role), tempfile.TemporaryDirectory() as tmp:
                model = SchemaFixtureModel(role, invalid)
                run = Research(Path(tmp) / "run", FixtureClient(), model, sources=("openalex",), rounds=1)
                self.assertEqual(run.run("search", 2020, datetime.now().year)["status"], "completed_needs_review")
                calls = [c for c in run.agent.calls if c["role"] == role]
                self.assertEqual([c["format_attempt"] for c in calls], [0, 1])
                self.assertEqual(len(calls[0]["messages"]), 2)
                self.assertEqual(len(calls[1]["messages"]), 4)
                self.assertIn("Schema validation", calls[1]["messages"][-1]["content"])

    def test_null_or_nonlist_reader_claims_can_be_repaired(self):
        for claims in (None, 42, "invalid"):
            with self.subTest(claims=claims), tempfile.TemporaryDirectory() as tmp:
                model = SchemaFixtureModel("reader", {"claims": claims})
                run = Research(Path(tmp) / "run", FixtureClient(), model, sources=("openalex",), rounds=1)
                self.assertEqual(run.run("search", 2020, datetime.now().year)["status"], "completed_needs_review")
                self.assertEqual(model.calls["reader"], 2)

    def test_persistent_invalid_reader_stays_out_of_synthesis(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = SchemaFixtureModel("reader", {"claims": None}, persistent=True)
            run = Research(Path(tmp) / "run", FixtureClient(), model, sources=("openalex",), rounds=1)
            self.assertEqual(run.run("search", 2020, datetime.now().year)["status"], "completed_with_gaps")
            self.assertEqual(model.calls["reader"], 2)
            self.assertEqual(model.calls["synthesizer"], 0)
            self.assertEqual(json.loads((run.output / "cards.json").read_text())[0]["audit_status"], "unverified")

    def test_persistent_unknown_synthesis_citations_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = SchemaFixtureModel("synthesizer", {"themes": [{"name": "主题", "summary": "测试", "paper_ids": ["unknown"]}]},
                                       persistent=True)
            run = Research(Path(tmp) / "run", FixtureClient(), model, sources=("openalex",), rounds=1)
            with self.assertRaisesRegex(ValueError, "synthesizer: invalid JSON after one repair"):
                run.run("search", 2020, datetime.now().year)
            self.assertEqual(model.calls["synthesizer"], 2)
            self.assertEqual(run.state["status"], "failed")
            self.assertFalse((run.output / "synthesis.json").exists())

    def test_semantic_batch_rejects_duplicates_foreign_ids_and_boolean_indices(self):
        valid = {"paper_id": "P", "claim_index": 0, "verdict": "supported", "reason": "fixture"}
        self.assertFalse(validate_semantic_checks({"checks": [valid]}, {("P", 0)}))
        for checks in ([valid, valid], [{**valid, "paper_id": "other"}], [{**valid, "claim_index": False}]):
            self.assertTrue(validate_semantic_checks({"checks": checks}, {("P", 0)}))

    def test_invalid_limitations_cannot_reach_export(self):
        self.assertIn("invalid_limitations", audit_card({"paper_id": "P", "claims": [], "limitations": None}, {"id": "P"}, []))
        self.assertTrue(validate_synthesis({"overview": "fixture", "themes": [], "gaps": "not-a-list"}, {"P"}))


class CacheRegressionTests(unittest.TestCase):
    def test_simultaneous_identical_requests_share_one_network_fetch(self):
        fetching, release, waiter_checked = threading.Event(), threading.Event(), threading.Event()
        fetch_calls, results, errors = [], [], []

        class ObservedClient(SourceClient):
            def _read_cached(self, path, url):
                result = super()._read_cached(path, url)
                if threading.current_thread().name == "cache_waiter" and result is None:
                    waiter_checked.set()
                return result

        def fetch(*args):
            fetch_calls.append(args[0])
            fetching.set()
            if not release.wait(3):
                raise TimeoutError("fixture fetch was not released")
            return '{"results": []}'

        with tempfile.TemporaryDirectory() as tmp, patch.dict(sources.LAST, {s: 0 for s in sources.NAMES}):
            client = ObservedClient(tmp, fetch=fetch)

            def search():
                try:
                    results.append(client.search("openalex", "same query"))
                except Exception as exc:
                    errors.append(str(exc))

            first = threading.Thread(target=search)
            second = threading.Thread(target=search, name="cache_waiter")
            first.start()
            try:
                self.assertTrue(fetching.wait(3))
                second.start()
                self.assertTrue(waiter_checked.wait(3))
            finally:
                release.set()
                first.join(4)
                if second.ident is not None:
                    second.join(4)
            self.assertFalse(first.is_alive() or second.is_alive())
            self.assertFalse(errors)
            self.assertEqual(len(fetch_calls), 1)
            self.assertEqual(sorted(r[1]["origin"] for r in results), ["cache", "network"])
            self.assertTrue(all(r[1]["status"] == "ok" for r in results))
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

    def test_network_response_is_parsed_once(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sources.LAST, {s: 0 for s in sources.NAMES}), \
                patch.dict(sources.PARSERS, {"openalex": unittest.mock.Mock(wraps=sources.parse_openalex)}):
            client = SourceClient(tmp, fetch=lambda *_: '{"results": []}')
            self.assertEqual(client.search("openalex", "fixture")[1]["status"], "ok")
            self.assertEqual(sources.PARSERS["openalex"].call_count, 1)

    def test_misplaced_cache_is_rejected_even_when_body_hash_matches(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sources.LAST, {s: 0 for s in sources.NAMES}):
            client = SourceClient(tmp, fetch=lambda *_: '{"results": []}')
            self.assertEqual(client.search("openalex", "fixture")[1]["status"], "ok")
            path = next(Path(tmp).glob("*.json"))
            cached = json.loads(path.read_text())
            cached["url"] = "https://example.org/different-request"
            path.write_text(json.dumps(cached))
            replay = SourceClient(tmp, "replay", fetch=lambda *_: self.fail("Replay called network"))
            trace = replay.search("openalex", "fixture")[1]
            self.assertEqual(trace["status"], "error")
            self.assertIn("URL does not match", trace["error"])

    def test_error_payloads_are_failures_and_are_not_cached(self):
        cases = [("openalex", '{"error":"rate limited"}'), ("crossref", '{"message":"unavailable"}'),
                 ("arxiv", "<html><body>service unavailable</body></html>"),
                 ("arxiv", '<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/api/errors#bad_query</id><summary>Invalid query</summary></entry></feed>')]
        for source, body in cases:
            with self.subTest(source=source, body=body), tempfile.TemporaryDirectory() as tmp, \
                    patch.dict(sources.LAST, {s: 0 for s in sources.NAMES}):
                trace = SourceClient(tmp, fetch=lambda *_: body).search(source, "fixture")[1]
                self.assertEqual(trace["status"], "error")
                self.assertEqual(list(Path(tmp).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
