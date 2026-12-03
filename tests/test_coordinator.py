"""Synthetic source-allocation and feedback-snapshot integration checks."""
from datetime import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchmarks.coordinator_scenario import run_scenario, fixture
from coordinator import AdaptiveCoordinator
from research import Research


class EmptyClient:
    mode = "synthetic_fixture"

    def __init__(self):
        self.calls = []

    def search(self, source, query, *args):
        self.calls.append((source, query))
        return [], {"source": source, "query": query, "status": "ok", "count": 0}


class CoordinatorTests(unittest.TestCase):
    def test_initial_round_covers_topics_and_explores_sources_without_cartesian_product(self):
        scheduler = AdaptiveCoordinator(("arxiv", "openalex", "crossref"), 9, 3)
        topics = [{"name": str(i), "query": "query " + str(i)} for i in range(3)]
        decision = scheduler.decide(topics, 0)
        self.assertEqual(len(decision["allocations"]), 3)
        self.assertEqual(len({a["topic"] for a in decision["allocations"]}), 3)
        self.assertEqual(len({a["source"] for a in decision["allocations"]}), 3)
        self.assertEqual(len(decision["deferred"]), 3)
        self.assertTrue(scheduler.untried_sources(topics[0]["query"]))

    def test_failed_requests_consume_budget_and_disable_source(self):
        scheduler = AdaptiveCoordinator(("arxiv",), 1, 3)
        topics = [{"name": "topic", "query": "query"}]
        scheduler.decide(topics, 0)
        scheduler.observe("arxiv", [], "error")
        self.assertEqual(scheduler.remaining, 0)
        self.assertEqual(scheduler.decide(topics, 1)["stop_reason"], "request_budget_exhausted")
        self.assertEqual(scheduler.stats["arxiv"]["failures"], 1)

    def test_duplicate_records_do_not_earn_unique_yield(self):
        scheduler = AdaptiveCoordinator(("openalex", "crossref"), 6, 2)
        first = scheduler.observe("openalex", [fixture("one")], "ok")
        duplicate = scheduler.observe("crossref", [fixture("one")], "ok")
        self.assertEqual((first["new_unique"], first["new_identifiers"]), (1, 1))
        self.assertEqual((duplicate["new_unique"], duplicate["new_identifiers"]), (0, 0))
        decision = scheduler.decide([{"name": "topic", "query": "new query"}], 1)
        self.assertEqual(decision["allocations"][0]["source"], "openalex")

    def test_covered_topics_and_exhausted_pairs_have_explainable_stops(self):
        scheduler = AdaptiveCoordinator(("openalex",), 6, 3)
        topics = [{"name": "topic", "query": "query"}]
        scheduler.decide(topics, 0)
        self.assertEqual(scheduler.decide(topics, 1)["stop_reason"], "no_new_query_or_available_source")
        topics[0]["covered"] = True
        self.assertEqual(scheduler.decide(topics, 2)["stop_reason"], "all_topics_have_lexical_matches_not_exhaustive")

    def test_six_request_scenario_is_reproducible(self):
        first, second = run_scenario(), run_scenario()
        self.assertEqual(first, second)
        self.assertTrue(all(first["checks"].values()))

    def test_research_enforces_total_request_budget_and_exports_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = EmptyClient()
            run = Research(Path(tmp) / "run", client, rounds=3, request_budget=1)
            state = run.run("unmatched query", 2020, datetime.now().year)
            self.assertEqual(len(client.calls), 1)
            self.assertEqual(state["source_requests"], 1)
            self.assertEqual(state["search_stop_reason"], "request_budget_exhausted")
            trace = json.loads((run.output / "coordinator_decisions.json").read_text())
            self.assertEqual(len(trace["observations"]), 1)
            self.assertEqual(trace["decisions"][-1]["stop_reason"], "request_budget_exhausted")

    def test_high_requested_budget_is_capped_by_source_round_ceiling(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Research(Path(tmp) / "run", EmptyClient(), sources=("openalex",), rounds=1, request_budget=27)
            self.assertEqual(run.state["budgets"]["request_budget_requested"], 27)
            self.assertEqual(run.state["budgets"]["max_source_calls"], 3)

    def test_invalid_budget_has_no_output_directory_side_effect(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "run"
            for budget in (True, 0, 28, "3"):
                with self.subTest(budget=budget), self.assertRaises(ValueError):
                    Research(target, EmptyClient(), request_budget=budget)
                self.assertFalse(target.exists())

    def test_training_uses_feedback_snapshot_taken_when_task_was_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            feedback = root / "feedback.json"
            old = {"version": 1, "decisions": {}, "history": [{"question": "search", "decision": "include",
                   "version": 1, "paper_snapshot": {"id": "Pold", "title": "Old search sample", "abstract": "Old text."}}]}
            feedback.write_text(json.dumps(old))
            run = Research(root / "run", EmptyClient(), sources=("openalex",), rounds=1, feedback_path=feedback)
            feedback.write_text(json.dumps({"version": 2, "decisions": {}, "history": []}))
            run.run("search", 2020, datetime.now().year)
            snapshot = json.loads((run.output / "feedback_training_snapshot.json").read_text())
            policy = json.loads((run.output / "feedback_policy.json").read_text())
            self.assertEqual(snapshot, {"version": 1, "history": old["history"]})
            self.assertEqual(policy["statistics"]["history_entries"], 1)
            self.assertFalse(policy["enabled"])

    def test_untried_original_query_sources_precede_model_broadening(self):
        model_calls = []

        def backend(messages, options):
            model_calls.append(messages[0]["content"])
            if not messages[0]["content"].startswith("Decompose"):
                self.fail("No broadening or reading call should be needed for this empty fixture")
            return json.dumps({"topics": [{"name": "topic " + str(i), "query": "query " + str(i)} for i in range(3)]}), {}

        with tempfile.TemporaryDirectory() as tmp:
            client = EmptyClient()
            run = Research(Path(tmp) / "run", client, backend, rounds=2)
            run.run("research scope", 2020, datetime.now().year)
            self.assertEqual(len(client.calls), 6)
            self.assertEqual(len(set(client.calls)), 6)
            self.assertEqual({query for _, query in client.calls}, {"query 0", "query 1", "query 2"})
            self.assertEqual(len(model_calls), 1)
            second = run.coordinator.decisions[1]["allocations"]
            self.assertTrue(all(a["query_action"] == "try_deferred_source" for a in second))

    def test_learned_order_survives_screening_and_readable_selection(self):
        class TwoPaperClient(EmptyClient):
            def search(self, source, query, *args):
                first, second = fixture("first"), fixture("second")
                first["title"] = "Search search search search method"
                second["title"] = "Search supplementary analysis"
                return [first, second], {"source": source, "query": query, "status": "ok", "count": 2}

        def backend(messages, options):
            instruction = messages[0]["content"]
            data = json.loads(messages[1]["content"])
            if instruction.startswith("Decompose"):
                result = {"topics": [{"name": "搜索", "query": "search"}]}
            elif instruction.startswith("Judge relevance"):
                result = {"decisions": [{"paper_id": p["paper_id"], "include": True, "reason": "fixture"} for p in data["papers"]]}
            else:
                # Deliberately unverified cards keep this test focused on selection.
                result = {"paper_id": data["paper_id"], "claims": [], "limitations": []}
            return json.dumps(result), {}

        policy = {"enabled": True, "status": "enabled", "reason": "synthetic ordering fixture"}
        with tempfile.TemporaryDirectory() as tmp, patch("feedback_learning.train_policy", return_value=policy), \
                patch("feedback_learning.rerank_with_policy", side_effect=lambda papers, _: list(reversed(papers))):
            run = Research(Path(tmp) / "run", TwoPaperClient(), backend, top_k=1, sources=("openalex",), rounds=1)
            run.run("search", 2020, datetime.now().year)
            selected = json.loads((run.output / "selected.json").read_text())
            self.assertEqual(selected[0]["title"], "Search supplementary analysis")


if __name__ == "__main__":
    unittest.main()
