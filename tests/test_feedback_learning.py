"""Synthetic software tests; these numbers are not real preference accuracy."""
import copy
import json
import unittest

from benchmarks.feedback_cycle import synthetic_history, run
from feedback_learning import train_policy, rerank_with_policy


class FeedbackLearningTests(unittest.TestCase):
    def test_cold_start_and_old_history_are_explicit(self):
        for history in ([], [{"paper_id": "old", "decision": "include"}], synthetic_history()[:4]):
            policy = train_policy(history, "code generation")
            self.assertFalse(policy["enabled"])
            self.assertEqual(policy["status"], "insufficient_labels")
            self.assertIsNone(policy["model"])
            json.dumps(policy, allow_nan=False)

    def test_real_training_has_disjoint_id_holdout_and_is_deterministic(self):
        history = synthetic_history()
        policy = train_policy(history, "code generation")
        self.assertEqual(policy, train_policy(history, "code generation"))
        self.assertTrue(policy["enabled"])
        self.assertEqual(policy["validation"]["balanced_accuracy"], 1.)
        self.assertEqual(policy["validation"]["holdout_papers"], 4)
        self.assertFalse(policy["validation"]["refit_holdout"])
        train_ids = {r["paper_id"] for r in policy["samples"] if r["partition"] == "train"}
        holdout_ids = {r["paper_id"] for r in policy["samples"] if r["partition"] == "holdout"}
        self.assertFalse(train_ids & holdout_ids)
        self.assertEqual(len(train_ids), policy["model"]["training_papers"])
        self.assertLess(policy["model"]["objective_first_last"][-1], policy["model"]["objective_first_last"][0])
        self.assertTrue(any(weight != 0 for weight in policy["model"]["weights"]))
        json.dumps(policy, allow_nan=False)

    def test_other_questions_do_not_supply_training_labels(self):
        history = synthetic_history()
        policy = train_policy(history, "protein folding")
        self.assertFalse(policy["enabled"])
        self.assertEqual(policy["class_counts"], {"exclude": 0, "include": 0})
        equivalent = train_policy(history, "CODE   generation!")
        self.assertTrue(equivalent["enabled"])

    def test_latest_decision_wins_without_counting_same_paper_twice(self):
        history = synthetic_history()
        old = copy.deepcopy(history[0])
        old["decision"] = "exclude"
        old["version"] = 0
        policy = train_policy([old] + history, "code generation")
        self.assertEqual(policy["class_counts"], {"exclude": 8, "include": 8})
        self.assertEqual(len(policy["samples"]), 16)
        self.assertEqual(next(row["label"] for row in policy["samples"] if row["paper_id"] == old["paper_id"]), 1)

    def test_ambiguous_latest_label_and_content_alias_conflicts_are_removed(self):
        history = synthetic_history()
        ambiguous = copy.deepcopy(history[0])
        ambiguous["decision"] = "exclude"
        history.append(ambiguous)
        alias = copy.deepcopy(history[1])
        alias["paper_id"] = alias["paper_snapshot"]["id"] = "alias-with-conflicting-label"
        alias["decision"] = "exclude"
        history.append(alias)
        policy = train_policy(history, "code generation")
        self.assertEqual(policy["statistics"]["conflicting_papers"], 1)
        self.assertEqual(policy["statistics"]["conflicting_content_papers"], 2)
        used = {row["paper_id"] for row in policy["samples"]}
        self.assertNotIn(ambiguous["paper_id"], used)
        self.assertNotIn(alias["paper_id"], used)

    def test_identical_content_cannot_leak_between_train_and_holdout_via_alias(self):
        history = synthetic_history()
        alias = copy.deepcopy(history[0])
        alias["paper_id"] = alias["paper_snapshot"]["id"] = "alias-same-label"
        alias["version"] = 99
        policy = train_policy(history + [alias], "code generation")
        self.assertEqual(policy["statistics"]["duplicate_content_papers"], 1)
        hashes = [row["snapshot_sha256"] for row in policy["samples"]]
        self.assertEqual(len(hashes), len(set(hashes)))
        self.assertEqual(len(policy["samples"]), 16)

    def test_aliases_differing_only_after_model_budget_are_deduplicated(self):
        history = synthetic_history()
        visible = "Measured synthetic evidence. " * 300
        history[0]["paper_snapshot"]["abstract"] = visible + " First hidden tail."
        alias = copy.deepcopy(history[0])
        alias["paper_id"] = alias["paper_snapshot"]["id"] = "tail-only-alias"
        alias["paper_snapshot"]["abstract"] = visible + " Different hidden tail."
        alias["version"] = 99
        policy = train_policy(history + [alias], "code generation")
        self.assertEqual(policy["statistics"]["duplicate_content_papers"], 1)
        self.assertEqual(len(policy["samples"]), 16)

    def test_chance_level_holdout_rejects_model(self):
        # Different paper/content IDs, identical model-visible words: no signal.
        history = synthetic_history()
        for index, row in enumerate(history):
            row["paper_snapshot"]["title"] = f"Observed method {index}"
            row["paper_snapshot"]["abstract"] = "A complete method observation."
        policy = train_policy(history, "code generation")
        self.assertFalse(policy["enabled"])
        self.assertEqual(policy["status"], "validation_rejected")
        self.assertEqual(policy["validation"]["balanced_accuracy"], .5)
        papers = [{"id": "a", "title": "Unseen", "lexical_score": 3}, {"id": "b", "title": "Other", "lexical_score": 1}]
        self.assertEqual(rerank_with_policy(papers, policy), papers)

    def test_new_papers_change_order_and_explicit_feedback_has_priority(self):
        result = run()
        self.assertEqual(result["order_before"], ["unseen_protein", "unseen_code"])
        self.assertEqual(result["order_after"], ["unseen_code", "unseen_protein"])
        self.assertFalse(result["train_holdout_id_overlap"])
        self.assertFalse(result["inference_papers_seen_during_training"])
        self.assertTrue(result["explicit_feedback_priority_preserved"])

    def test_ranking_preserves_input_fields_and_does_not_modify_papers(self):
        policy = train_policy(synthetic_history(), "code generation")
        papers = [{"id": "new", "title": "Code generation", "abstract": "Search methods.",
                   "lexical_score": 1., "custom_provenance": {"source": "fixture"}}]
        original = copy.deepcopy(papers)
        ranked = rerank_with_policy(papers, policy)
        self.assertEqual(papers, original)
        self.assertEqual(ranked[0]["custom_provenance"], original[0]["custom_provenance"])
        self.assertIn("learned_relevance", ranked[0])
        self.assertEqual(ranked, rerank_with_policy(papers, json.loads(json.dumps(policy))))
        self.assertEqual(rerank_with_policy([], policy), [])


if __name__ == "__main__":
    unittest.main()
