"""Regenerate evidence cards from a frozen real selection; never relabel this as a fresh search."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agents import http_backend
from research import Research, write_json
from sources import SourceClient


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-run", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:8877/v1")
    args = parser.parse_args()
    source = Path(args.from_run).resolve()
    old = json.loads((source / "state.json").read_text(encoding="utf-8"))
    selected = json.loads((source / "selected.json").read_text(encoding="utf-8"))
    job = Research(args.output, SourceClient(mode="replay"), http_backend(args.base_url, "Qwen3-8B"))
    # Keep the frozen metadata, selections and search provenance, but regenerate every model card.
    for name in ("plan.json", "papers.json", "selected.json", "coverage.json", "merge_log.json", "possible_versions.json", "source_requests.json"):
        if (source / name).exists():
            shutil.copy2(source / name, job.output / name)
    job.state.update(question=old["question"], year_from=old["year_from"], year_to=old["year_to"])
    job.state["data_mode"] = "frozen_selection_evidence_refresh"
    job.state["provenance"] = {"source_run": str(source), "source_state_sha256": hashlib.sha256((source / "state.json").read_bytes()).hexdigest(),
        "scope": "Historical paper selection and coverage reused. Reader/auditor/synthesizer rerun; no new paper search.",
        "historical_search_seconds": old.get("seconds")}
    job.traces = json.loads((source / "source_requests.json").read_text(encoding="utf-8"))
    papers = json.loads((source / "papers.json").read_text(encoding="utf-8"))
    job.records = [r for p in papers for r in p.get("records", [])]
    coverage = json.loads((source / "coverage.json").read_text(encoding="utf-8"))
    job.event("coordinator", "frozen_evidence_refresh", papers=len(selected))
    state = job.read_and_summarize(old["question"], selected, coverage, papers)
    write_json(job.output / "refresh_provenance.json", state["provenance"])
    print(json.dumps({"status": state["status"], "counts": state["counts"], "seconds": state["seconds"]}))


if __name__ == "__main__":
    main()
