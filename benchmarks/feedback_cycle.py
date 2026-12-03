"""Deterministic synthetic feedback-to-ranking demo; no real user labels."""
import argparse
import hashlib
import json
from pathlib import Path

from feedback_learning import train_policy, rerank_with_policy


def synthetic_history(question="code generation"):
    rows = []
    for label, topic in ((1, "Code generation search verifier"), (0, "Protein folding molecule biology")):
        for number in range(8):
            identity = f"fixture_{label}_{number}"
            snapshot = {"id": identity, "title": f"{topic} experiment {number}",
                        "abstract": f"We evaluate {topic.lower()} methods in a controlled synthetic experiment."}
            rows.append({"version": len(rows) + 1, "question": question, "paper_id": identity,
                         "decision": "include" if label else "exclude", "paper_snapshot": snapshot})
    return rows


def run():
    question = "code generation"
    history = synthetic_history(question)
    policy = train_policy(history, question)
    papers = [{"id": "unseen_protein", "title": "Protein folding molecule biology", "abstract": "Biological molecule structure.", "lexical_score": 1.},
              {"id": "unseen_code", "title": "Code generation search verifier", "abstract": "Search verifier methods for code generation.", "lexical_score": 1.}]
    ordered = rerank_with_policy(papers, policy)
    explicit = [{**papers[0], "feedback": "include"}, {**papers[1], "feedback": "exclude"}]
    feedback_order = rerank_with_policy(explicit, policy)
    train_ids = {row["paper_id"] for row in policy["samples"] if row["partition"] == "train"}
    holdout_ids = {row["paper_id"] for row in policy["samples"] if row["partition"] == "holdout"}
    return {"evidence_type": "synthetic_fixture_not_real_quality", "question": question,
            "history": history, "policy": policy, "train_holdout_id_overlap": sorted(train_ids & holdout_ids),
            "inference_papers_seen_during_training": sorted({p["id"] for p in papers} & (train_ids | holdout_ids)),
            "order_before": [p["id"] for p in papers], "order_after": [p["id"] for p in ordered],
            "reordered_papers": ordered, "explicit_feedback_order": [p["id"] for p in feedback_order],
            "explicit_feedback_priority_preserved": feedback_order[0]["feedback"] == "include" and feedback_order[-1]["feedback"] == "exclude",
            "software_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "limitation": "Constructed separable vocabulary only; no real user preference accuracy or benefit is established"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = run()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({"enabled": result["policy"]["enabled"], "validation": result["policy"]["validation"],
                      "order_after": result["order_after"], "output": str(output)}, indent=2))


if __name__ == "__main__":
    main()
