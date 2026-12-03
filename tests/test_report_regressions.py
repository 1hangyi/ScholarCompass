"""Offline reporting regressions using the frozen, publicly shared evaluation tables."""
import csv
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from benchmarks.publish_report import EVIDENCE_FILES, publish_from_results, validate_evidence


SOURCE = Path(__file__).resolve().parents[1] / "results/retrieval_evaluation_20261202"


class ReportRegressionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / "inputs"
        self.source.mkdir()
        for name in EVIDENCE_FILES:
            shutil.copy2(SOURCE / name, self.source / name)

    def change_json(self, name, mutate):
        path = self.source / name
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        mutate(value)
        path.write_text(json.dumps(value), encoding="utf-8")

    def test_frozen_export_rebuilds_without_private_runs_and_preserves_evidence(self):
        target = Path(self.temp.name) / "review"
        publish_from_results(self.source, target, figures=False)
        report = (target / "实验结果与分析.md").read_text(encoding="utf-8")
        validation = json.loads((target / "evidence_validation.json").read_text(encoding="utf-8"))
        self.assertIn("58/0/2", report)
        self.assertIn("q_95", report)
        self.assertIn("没有重新检索", report)
        self.assertEqual(validation["kind"], "offline_reanalysis_of_exported_historical_evidence")
        for name in EVIDENCE_FILES:
            self.assertEqual((target / name).read_bytes(), (self.source / name).read_bytes())
        with self.assertRaises(FileExistsError):
            publish_from_results(self.source, target, figures=False)

    def test_tampered_mean_is_rejected_before_any_output_is_written(self):
        self.change_json("qwen_summary.json", lambda value: value["metrics"]["ndcg@10"].update(mean=.999))
        target = Path(self.temp.name) / "review"
        with self.assertRaisesRegex(ValueError, "qwen.summary.metrics.ndcg@10"):
            publish_from_results(self.source, target, figures=False)
        self.assertFalse(target.exists())

    def test_duplicate_query_is_not_silently_dropped(self):
        path = self.source / "bm25_per_query.csv"
        with path.open("r", encoding="utf-8-sig") as stream:
            rows = list(csv.reader(stream))
        with path.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows(rows + [rows[1]])
        with self.assertRaisesRegex(ValueError, "duplicate query ID"):
            validate_evidence(self.source)

    def test_mismatched_input_hash_is_rejected(self):
        self.change_json("tfidf_protocol.json", lambda value: value.update(inputs_sha256="different-inputs"))
        with self.assertRaisesRegex(ValueError, "identical input bytes"):
            validate_evidence(self.source)

    def test_tampered_paired_interval_is_rejected(self):
        self.change_json("ranking_comparison.json", lambda value: value["paired_ndcg_comparisons"]["bm25_to_qwen"].update(ci95_percentile=[0, 1]))
        with self.assertRaisesRegex(ValueError, "ci95_percentile"):
            validate_evidence(self.source)

    def test_speed_trial_failure_counts_are_checked(self):
        path = self.source / "source_speed_trials.csv"
        with path.open(encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            fields, rows = reader.fieldnames, list(reader)
        rows[0]["requests_ok"] = "4"
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        with self.assertRaisesRegex(ValueError, "invalid request counts"):
            validate_evidence(self.source)


if __name__ == "__main__":
    unittest.main()
