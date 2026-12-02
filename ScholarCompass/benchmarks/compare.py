"""Summarize paired frozen ranking runs, preserving negative or inconclusive results."""
import argparse
import csv
import json
from pathlib import Path
import random


def paired_ci(a, b, metric="ndcg@10", samples=10000):
    if set(a) != set(b):
        raise ValueError("Paired comparison requires exactly the same query IDs")
    delta = [b[q][metric] - a[q][metric] for q in sorted(a) if a[q][metric] is not None and b[q][metric] is not None]
    rng = random.Random(42)
    draws = sorted(sum(rng.choice(delta) for _ in delta) / len(delta) for _ in range(samples))
    return {"metric": metric, "delta_mean": sum(delta) / len(delta), "ci95_percentile": [draws[int(.025*samples)], draws[int(.975*samples)]],
            "paired_queries": len(delta), "bootstrap_samples": samples, "seed": 42,
            "wins": sum(d > 1e-12 for d in delta), "ties": sum(abs(d) <= 1e-12 for d in delta), "losses": sum(d < -1e-12 for d in delta)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", nargs="+", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    folder = Path(args.output)
    folder.mkdir(parents=True, exist_ok=False)
    rows, per_query, protocols = [], {}, []
    for name in args.runs:
        root = Path(name)
        summary = json.loads((root / "summary.json").read_text(encoding="utf-8"))
        protocol = json.loads((root / "protocol.json").read_text(encoding="utf-8"))
        protocols.append(protocol)
        row = {"method": summary["method"], "queries": summary["queries"], "full_split": summary["full_split"],
               **{k: v["mean"] for k, v in summary["metrics"].items()}}
        rows.append(row)
        with (root / "per_query.csv").open(encoding="utf-8-sig", newline="") as stream:
            per_query[row["method"]] = {r["qid"]: {k: float(v) if v else None for k, v in r.items() if k != "qid"} for r in csv.DictReader(stream)}
    if len({(p["inputs_sha256"], p["split"]) for p in protocols}) != 1:
        raise ValueError("Comparison must use identical input bytes and split")
    with (folder / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    pairs = {base + "_to_qwen": paired_ci(per_query[base], per_query["qwen"]) for base in ("bm25", "tfidf")
             if base in per_query and "qwen" in per_query}
    result = {"rows": rows, "paired_ndcg_comparisons": pairs, "note": "Query-level paired bootstrap; not a guarantee for live search or unseen domains."}
    (folder / "comparison.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
