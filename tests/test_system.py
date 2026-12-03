"""Synthetic fixtures only: these tests measure software, not scientific retrieval quality."""
import copy
from datetime import datetime
import io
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
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agents import Agent, audit_card, make_spans, bind_quotes
from catalog import deduplicate, rank, coverage
from research import Research, validate_plan
from sources import SourceClient, parse_arxiv, parse_openalex, parse_crossref, base_record
import sources
import web

ABSTRACT = "Search and verifier methods improve candidate selection for code generation. This is a synthetic software fixture."


def paper(source="openalex", key="test-1", **kwargs):
    return base_record(source, key, "Synthetic search verifier study", authors=["Test Author"], year=2024,
                       doi="10.0000/synthetic-test", abstract=ABSTRACT, url="https://example.org/test", **kwargs)


class FakeClient:
    mode = "synthetic_fixture"

    def __init__(self, fail=None, adaptive=False):
        self.fail, self.adaptive = fail, adaptive

    def search(self, source, query, count=8, year_from=2020, year_to=2026):
        if source == self.fail:
            return [], {"source": source, "query": query, "status": "error", "error": "Injected unavailable source", "count": 0}
        records = [] if self.adaptive and query != "search" else [paper(source, source + "-test")]
        return records, {"source": source, "query": query, "status": "ok", "count": len(records), "origin": "synthetic_fixture"}


class FakeModel:
    metadata = {"backend": "synthetic_fixture", "not_model_quality_test": True}

    def __init__(self, bad_quote=False, unsupported=False):
        self.bad_quote, self.unsupported = bad_quote, unsupported

    def __call__(self, messages, options):
        instruction = messages[0]["content"]
        data = json.loads(messages[1]["content"])
        if instruction.startswith("Decompose"):
            result = {"topics": [{"name": "搜索", "query": "search missing"}], "scope_note": "fixture"}
        elif instruction.startswith("Broaden"):
            result = {"query": "search", "reason": "fixture broadening"}
        elif instruction.startswith("Judge relevance"):
            result = {"decisions": [{"paper_id": p["paper_id"], "include": True, "reason": "fixture"} for p in data["papers"]]}
        elif instruction.startswith("Read this"):
            result = {"paper_id": data["paper_id"], "claims": [{"statement": "合成测试的候选选择方法。",
                      "quote": "A made-up quote not in evidence" if self.bad_quote else data["evidence"][0]["text"][:80],
                      "evidence_id": "unknown-span" if self.bad_quote else data["evidence"][0]["id"]}], "limitations": ["软件测试夹具"]}
        elif instruction.startswith("Judge whether"):
            result = {"checks": [{"paper_id": c["paper_id"], "claim_index": c["claim_index"],
                      "verdict": "unsupported" if self.unsupported else "supported", "reason": "fixture"} for c in data["claims"]]}
        else:
            result = {"overview": "合成调研测试", "themes": [{"name": "方法", "summary": "测试总结。",
                      "paper_ids": [c["paper_id"] for c in data["cards"]]}], "gaps": []}
        return json.dumps(result, ensure_ascii=False), {"fixture": True}


class CatalogTests(unittest.TestCase):
    def test_doi_normalization_and_provenance(self):
        a, b = paper(), paper("crossref", "test-2")
        b["doi"] = "https://doi.org/10.0000/SYNTHETIC-TEST"
        items, log, _ = deduplicate([b, a])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["sources"], ["crossref", "openalex"])
        self.assertEqual(log[0]["reason"], "exact_identifier")

    def test_conflicting_dois_not_force_merged(self):
        a, b = paper(), paper("crossref", "test-2")
        b["doi"] = "10.0000/another-test"
        items, _, versions = deduplicate([a, b])
        self.assertEqual(len(items), 2)
        self.assertEqual(len(versions), 1)

    def test_arxiv_versions_merged(self):
        a, b = paper("arxiv", "a"), paper("arxiv", "b")
        a.update(doi="", arxiv_id="9999.00001v1")
        b.update(doi="", arxiv_id="9999.00001v2")
        items, _, _ = deduplicate([a, b])
        self.assertEqual(len(items), 1)
        self.assertEqual(len(items[0]["records"]), 2)

    def test_title_only_without_author_not_merged(self):
        a, b = paper(), paper("crossref", "b")
        a.update(doi="", authors=[])
        b.update(doi="", authors=[])
        self.assertEqual(len(deduplicate([a, b])[0]), 2)

    def test_feedback_exclusion_and_topic_coverage(self):
        items = deduplicate([paper()])[0]
        ranked = rank(items, "search", {items[0]["id"]: "exclude"})
        self.assertEqual(ranked[0]["screening"], "excluded_by_user")
        self.assertTrue(coverage(items, [{"name": "search", "query": "search verifier"}])[0]["covered"])
        self.assertFalse(coverage(items, [{"name": "other", "query": "protein docking"}])[0]["covered"])

    def test_domain_match_beats_short_unrelated_title(self):
        a, b = paper(), paper("crossref", "short")
        a.update(id="A", title="Code generation search", abstract=ABSTRACT)
        b.update(id="B", title="Image generation search", abstract="")
        self.assertEqual(rank([a, b], "code generation")[0]["id"], "A")


class AdapterTests(unittest.TestCase):
    def test_openalex_abstract_and_absent_locations(self):
        body = json.dumps({"results": [{"id": "test", "title": "Fixture", "publication_year": 2024,
            "abstract_inverted_index": {"Hello": [0], "world": [1]}, "primary_location": None}]})
        record = parse_openalex(body)[0]
        self.assertEqual(record["abstract"], "Hello world")
        self.assertEqual(record["pdf_url"], "")

    def test_crossref_html_and_date(self):
        body = json.dumps({"message": {"items": [{"DOI": "10.0000/test", "title": ["Fixture"],
            "abstract": "<jats:p>Some &amp; text</jats:p>", "published": {"date-parts": [[2024, 1]]}}]}})
        record = parse_crossref(body)[0]
        self.assertEqual(record["abstract"], "Some & text")
        self.assertEqual(record["year"], 2024)

    def test_arxiv_atom_version(self):
        body = '<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/9999.00001v2</id><title>Fixture</title><published>2024-01-01</published><summary>Test abstract</summary><author><name>Test</name></author><link title="pdf" href="http://arxiv.org/pdf/9999.00001v2"/></entry></feed>'
        self.assertEqual(parse_arxiv(body)[0]["arxiv_id"], "9999.00001v2")

    def test_cache_replay_and_integrity(self):
        body = json.dumps({"results": []})
        with tempfile.TemporaryDirectory() as tmp, patch.dict(sources.LAST, {s: 0 for s in sources.NAMES}):
            first = SourceClient(tmp, fetch=lambda *_: body)
            _, trace = first.search("openalex", "test")
            self.assertEqual(trace["origin"], "network")
            replay = SourceClient(tmp, "replay", fetch=lambda *_: self.fail("Replay called network"))
            _, trace = replay.search("openalex", "test")
            self.assertEqual(trace["origin"], "cache")
            path = next(Path(tmp).glob("*.json"))
            cached = json.loads(path.read_text(encoding="utf-8"))
            cached["body"] += " "
            path.write_text(json.dumps(cached), encoding="utf-8")
            self.assertEqual(replay.search("openalex", "test")[1]["status"], "error")

    def test_replay_missing_cache_does_not_fetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = SourceClient(tmp, "replay", fetch=lambda *_: self.fail("Unexpected network"))
            self.assertEqual(client.search("arxiv", "test")[1]["status"], "error")


class ResearchTests(unittest.TestCase):
    def execute(self, folder, model=None, client=None, **kwargs):
        return Research(folder, client or FakeClient(), model, **kwargs).run("search verifier", 2020, datetime.now().year)

    def test_plan_keyword_list_normalization_preserves_terms(self):
        plan = {"topics": [{"name": "搜索", "query": ["code generation", "test time scaling"]}]}
        self.assertFalse(validate_plan(plan))
        self.assertEqual(plan["topics"][0]["query"], "code generation test time scaling")
        self.assertEqual(plan["topics"][0]["original_query_terms"], ["code generation", "test time scaling"])

    def test_optional_semantic_ranking_is_used_in_pipeline(self):
        class RankedModel(FakeModel):
            def __call__(self, messages, options):
                if messages[0]["content"].startswith("Score each"):
                    data = json.loads(messages[1]["content"])
                    return json.dumps({"scores": [{"paper_id": p["paper_id"], "score": 3}
                                      for p in data["candidates"]]}), {"fixture": True}
                return super().__call__(messages, options)
        with tempfile.TemporaryDirectory() as tmp:
            state = self.execute(Path(tmp) / "run", RankedModel(), ranking_mode="qwen")
            self.assertEqual(state["status"], "completed_needs_review")
            self.assertIn("reranker", {c["role"] for c in state["model_calls"]})
            self.assertEqual(state["budgets"]["ranking_mode"], "qwen")

    def test_schema_error_gets_one_recorded_retry(self):
        replies = iter([{"topics": "invalid"}, {"topics": [{"name": "搜索", "query": "code search"}]}])
        def backend(*_):
            return json.dumps(next(replies)), {"fixture": True}
        with tempfile.TemporaryDirectory() as tmp:
            agent = Agent(tmp, backend)
            plan = agent.ask("planner", "Test fixture", {}, validator=validate_plan)
            self.assertEqual(plan["topics"][0]["query"], "code search")
            self.assertEqual(len(agent.calls), 2)

    def test_real_pipeline_with_synthetic_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "run"
            state = self.execute(folder, FakeModel())
            self.assertEqual(state["status"], "completed_needs_review")
            roles = {c["role"] for c in state["model_calls"]}
            self.assertTrue({"planner", "screener", "reader", "auditor", "synthesizer"} <= roles)
            for name in ("report.md", "papers.csv", "references.bib", "cards.json", "source_requests.json", "semantic_audit.json"):
                self.assertTrue((folder / name).is_file())

    def test_source_failure_preserves_partial_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = self.execute(Path(tmp) / "run", client=FakeClient(fail="arxiv"))
            self.assertEqual(state["status"], "completed_with_gaps")
            self.assertEqual(state["failed_sources"], ["arxiv"])
            self.assertEqual(state["counts"]["unique"], 1)

    def test_relevant_readable_paper_selected_over_metadata_only(self):
        class TwoPapers(FakeClient):
            def search(self, source, query, *args):
                a, b = paper(source, "readable"), paper(source, "metadata")
                b.update(doi="10.0000/metadata", abstract="", title="Search verifier")
                return [a, b], {"source": source, "query": query, "status": "ok", "count": 2}
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "run"
            self.execute(folder, FakeModel(), TwoPapers(), top_k=1)
            selected = json.loads((folder / "selected.json").read_text(encoding="utf-8"))
            self.assertTrue(selected[0]["abstract"])

    def test_adaptive_broadening(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "run"
            state = self.execute(folder, FakeModel(), FakeClient(adaptive=True))
            events = json.loads((folder / "events.json").read_text(encoding="utf-8"))
            self.assertEqual(sum(e["action"] == "search_round" for e in events), 2)
            self.assertIn("searcher", {c["role"] for c in state["model_calls"]})

    def test_bad_quotes_not_promoted_to_synthesis(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = self.execute(Path(tmp) / "run", FakeModel(bad_quote=True))
            self.assertEqual(state["status"], "completed_with_gaps")
            self.assertNotIn("synthesizer", {c["role"] for c in state["model_calls"]})

    def test_unsupported_claims_excluded_from_synthesis(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = self.execute(Path(tmp) / "run", FakeModel(unsupported=True))
            self.assertEqual(state["status"], "completed_with_gaps")
            self.assertNotIn("synthesizer", {c["role"] for c in state["model_calls"]})

    def test_quote_presence_is_not_semantic_support(self):
        p = paper()
        p["id"] = "Ptest"
        evidence = [{"id": "E1", "text": ABSTRACT}]
        self.assertFalse(audit_card({"paper_id": "Ptest", "claims": [{"statement": "Unsupported meaning", "quote": ABSTRACT, "evidence_id": "E1"}]}, p, evidence))

    def test_quotes_are_bound_to_source_not_generated_by_model(self):
        p = {**paper(), "id": "Ptest"}
        spans = make_spans(p)
        card = {"paper_id": "Ptest", "claims": [{"statement": "测试总结", "quote": "invented quote", "evidence_id": spans[0]["id"]}]}
        bind_quotes(card, spans)
        self.assertEqual(card["claims"][0]["quote"], spans[0]["text"])
        self.assertEqual(card["claims"][0]["quote_origin"], "source_span_tool")
        self.assertFalse(audit_card(card, p, spans))


class WebTests(unittest.TestCase):
    def test_run_export_feedback_and_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "ui.html").write_text("<title>Fixture UI</title>", encoding="utf-8")
            ready, servers = threading.Event(), []
            args = SimpleNamespace(port=0)
            def on_ready(server):
                servers.append(server)
                ready.set()
            with patch.object(web, "ROOT", root):
                thread = threading.Thread(target=web.serve, args=(args, FakeModel(), on_ready, lambda _: FakeClient()), daemon=True)
                thread.start()
                self.assertTrue(ready.wait(5))
                base = f"http://127.0.0.1:{args.port}"
                def request(path, data=None):
                    req = Request(base + path, json.dumps(data).encode() if data is not None else None,
                                  {"Content-Type": "application/json"})
                    with urlopen(req, timeout=5) as response:
                        return json.load(response)
                try:
                    key = request("/api/run", {"question": "search verifier", "top_k": 2, "rounds": 1,
                                              "request_budget": 1})["id"]
                    for _ in range(100):
                        state = request("/api/status?id=" + key)
                        if not state["active"]:
                            break
                        time.sleep(.02)
                    self.assertEqual(state["state"]["status"], "completed_needs_review", state["state"].get("error"))
                    self.assertEqual(len(state["source_requests"]), 1)
                    self.assertIn("coordinator_decisions", state)
                    self.assertFalse(state["feedback_policy"]["enabled"])
                    paper_id = state["selected"][0]["id"]
                    result = request("/api/feedback", {"run_id": key, "paper_id": paper_id, "decision": "exclude"})
                    self.assertEqual(result["version"], 1)
                    saved_feedback = json.loads((root / "feedback/decisions.json").read_text(encoding="utf-8"))
                    sample = saved_feedback["history"][-1]
                    self.assertEqual(sample["question"], "search verifier")
                    self.assertEqual(sample["paper_snapshot"]["id"], paper_id)
                    self.assertEqual(sample["paper_snapshot"]["abstract"], state["selected"][0]["abstract"])
                    with self.assertRaises(HTTPError) as invalid_budget:
                        request("/api/run", {"question": "search verifier", "request_budget": 1.5})
                    self.assertEqual(invalid_budget.exception.code, 400)
                    invalid_budget.exception.close()
                    with urlopen(base + "/api/download?id=" + key, timeout=5) as response:
                        self.assertIn("report.md", zipfile.ZipFile(io.BytesIO(response.read())).namelist())
                    bad = Request(base + "/api/run", b"{}", {"Origin": "https://example.org"})
                    with self.assertRaises(HTTPError) as raised:
                        urlopen(bad, timeout=5)
                    self.assertEqual(raised.exception.code, 403)
                    raised.exception.close()
                finally:
                    servers[0].shutdown()
                    thread.join(5)


if __name__ == "__main__":
    unittest.main()
