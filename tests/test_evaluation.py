import math
import unittest

from agents import make_spans, bind_quotes, audit_card, sentence_ranges
from benchmarks.prepare_doris import BuiltinsOnly
from benchmarks.ranking_eval import metrics
import io
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from unittest.mock import patch
import web
from ranking import rerank
from agents import Agent, http_backend


class EvidenceTests(unittest.TestCase):
    def test_sentence_crossing_500_is_not_cut(self):
        text = "This study proposes a method. " + "The study is conducted " + "on measured data " * 35 + "with five held-out datasets."
        paper = {"id": "P1", "url": "https://example.org", "abstract": text}
        spans = make_spans(paper)
        self.assertEqual(spans[-1]["text"], text[len("This study proposes a method. "):])
        self.assertTrue(spans[-1]["text"].endswith("datasets."))
        for span in spans:
            self.assertEqual(span["text"], text[span["offset"]:span["end_offset"]])

    def test_decimal_abbreviation_and_chinese_boundaries(self):
        text = "We use e.g. ARIMA with 1.5 percent error. Next result. 中文完整句子。下一句！"
        parts = [text[a:b] for a, b in sentence_ranges(text)]
        self.assertEqual(parts, ["We use e.g. ARIMA with 1.5 percent error.", "Next result.", "中文完整句子。", "下一句！"])

    def test_limit_never_cuts_a_sentence(self):
        text = "A complete sentence. " + "a" * 100 + "."
        spans = make_spans({"id": "P", "url": "", "abstract": text}, limit=50)
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0]["text"], "A complete sentence.")
        self.assertTrue(spans[0]["truncated"])

    def test_multiple_evidence_and_invalid_ids(self):
        evidence = [{"id": "E1", "text": "We propose a new method."}, {"id": "E2", "text": "We evaluate on three datasets."}]
        paper = {"id": "P1"}
        claim = {"statement": "Test statement", "claim_type": "author_proposal", "evidence_ids": ["E1", "E2"]}
        card = bind_quotes({"paper_id": "P1", "claims": [claim]}, evidence)
        self.assertFalse(audit_card(card, paper, evidence))
        self.assertEqual(len(claim["quote_parts"]), 2)
        for ids in (["E1", "E1"], ["unknown"], ["E1", "E2", "E3", "E4"]):
            bad = bind_quotes({"paper_id": "P1", "claims": [{"statement": "x", "evidence_ids": ids}]}, evidence)
            self.assertTrue(audit_card(bad, paper, evidence))


class MetricTests(unittest.TestCase):
    def test_linear_gain_and_threshold(self):
        labels = {"a": 2, "b": 1, "c": .5, "d": 0}
        result = metrics(["c", "b", "a", "d"], labels)
        expected = (.5 + 1/math.log2(3) + 2/math.log2(4)) / (2 + 1/math.log2(3) + .5/math.log2(4))
        self.assertAlmostEqual(result["ndcg@10"], expected)
        self.assertEqual(result["p@5"], .4)
        self.assertEqual(result["recall@5"], 1)
        self.assertEqual(metrics(["a", "b", "c", "d"], labels)["ndcg@10"], 1)

    def test_incomplete_or_duplicate_ranking_rejected(self):
        for order in (["a"], ["a", "a"], ["a", "x"]):
            with self.assertRaises(ValueError):
                metrics(order, {"a": 1, "b": 0})

    def test_no_positive_queries_are_reported_as_undefined_recall(self):
        result = metrics(["a", "b"], {"a": .5, "b": 0})
        self.assertIsNone(result["recall@10"])
        self.assertEqual(result["p@10"], 0)

    def test_pickle_globals_are_rejected(self):
        with self.assertRaises(Exception):
            BuiltinsOnly(io.BytesIO(b"cos\nsystem\n.")).load()


class RerankerTests(unittest.TestCase):
    def test_shortlist_only_and_stable_ties(self):
        def backend(messages, options):
            payload = json.loads(messages[-1]["content"])
            self.assertNotIn("qrel", payload)
            return json.dumps({"scores": [{"paper_id": p["paper_id"], "score": 4 if p["paper_id"] == "P2" else 1}
                                for p in payload["candidates"]]}), {}
        papers = [{"id": f"P{i}", "title": "", "abstract": "A complete scientific abstract."} for i in range(6)]
        with tempfile.TemporaryDirectory() as tmp:
            ordered, info = rerank(papers, "a need", Agent(tmp, backend), shortlist=4)
        self.assertEqual([p["id"] for p in ordered], ["P2", "P0", "P1", "P3", "P4", "P5"])
        self.assertEqual(info["shortlist"], 4)


class LocalInferenceTests(unittest.TestCase):
    def test_model_shared_busy_rejection_and_release_after_exception(self):
        entered, release, ready = threading.Event(), threading.Event(), threading.Event()
        servers, errors = [], []
        def backend(messages, options):
            if messages[-1]["content"] == "fail":
                raise ValueError("fixture failure")
            entered.set()
            if not release.wait(4):
                raise TimeoutError("fixture release missing")
            return '{"fixture":true}', {"prompt_tokens": 5}
        with tempfile.TemporaryDirectory() as tmp, patch.object(web, "ROOT", Path(tmp)):
            args = SimpleNamespace(port=0)
            def on_ready(server):
                servers.append(server)
                ready.set()
            service = threading.Thread(target=web.serve, args=(args, backend, on_ready), daemon=True)
            service.start()
            self.assertTrue(ready.wait(5))
            base = f"http://127.0.0.1:{args.port}"
            def post(path, data):
                with urlopen(Request(base + path, json.dumps(data).encode(), {"Content-Type": "application/json"}), timeout=5) as response:
                    return json.load(response)
            def first():
                try:
                    http_backend(base + "/v1", "fixture")([{"role": "user", "content": "ok"}], SimpleNamespace(max_tokens=40))
                except Exception as exc:
                    errors.append(str(exc))
            worker = threading.Thread(target=first)
            worker.start()
            try:
                self.assertTrue(entered.wait(4))
                for path, data in (("/api/run", {"question": "test"}), ("/v1/chat/completions", {
                        "messages": [{"role": "user", "content": "ok"}]})):
                    with self.assertRaises(HTTPError) as raised:
                        post(path, data)
                    self.assertEqual(raised.exception.code, 409)
                    raised.exception.close()
                release.set()
                worker.join(5)
                self.assertFalse(errors)
                with self.assertRaises(HTTPError) as raised:
                    post("/v1/chat/completions", {"messages": [{"role": "user", "content": "fail"}]})
                self.assertEqual(raised.exception.code, 500)
                raised.exception.close()
                result = post("/v1/chat/completions", {"messages": [{"role": "user", "content": "ok"}]})
                self.assertEqual(result["usage"]["prompt_tokens"], 5)
            finally:
                release.set()
                worker.join(5)
                servers[0].shutdown()
                service.join(5)
