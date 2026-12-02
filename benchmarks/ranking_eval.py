"""Candidate-pool ranking with frozen configuration and separate grading step."""
import argparse
from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
import time

from agents import Agent, http_backend
from catalog import rank, tokens
from ranking import INSTRUCTION, rerank


def metrics(order, labels):
    if len(order) != len(labels) or len(set(order)) != len(order) or set(order) != set(labels):
        raise ValueError("Ranking must contain the entire candidate pool exactly once")
    ideal = sorted(labels.values(), reverse=True)[:10]
    idcg = sum(v / math.log2(i + 2) for i, v in enumerate(ideal))
    dcg = sum(labels[d] / math.log2(i + 2) for i, d in enumerate(order[:10]))
    relevant = {d for d, grade in labels.items() if grade >= 1}
    result = {"ndcg@10": dcg / idcg if idcg else None, "positives": len(relevant), "pool": len(labels)}
    for k in (5, 10):
        hits = len(set(order[:k]) & relevant)
        result[f"p@{k}"] = hits / k
        result[f"recall@{k}"] = hits / len(relevant) if relevant else None
    return result


def tfidf(papers, query):
    docs = [tokens(p["abstract"]) for p in papers]
    df = Counter(t for doc in docs for t in doc)
    idf = {t: math.log((1 + len(docs)) / (1 + n)) + 1 for t, n in df.items()}
    def vector(words):
        v = {t: (1 + math.log(tf)) * idf[t] for t, tf in words.items() if t in idf}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1
        return {t: x / norm for t, x in v.items()}
    q = vector(tokens(query))
    scores = [sum(q.get(t, 0) * v for t, v in vector(d).items()) for d in docs]
    return [p for _, p in sorted(zip(scores, papers), key=lambda item: item[0], reverse=True)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", default="data/benchmarks/doris_mae")
    parser.add_argument("--split", choices=("dev", "test"), required=True)
    parser.add_argument("--method", choices=("tfidf", "bm25", "qwen"), required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--base-url", default="http://127.0.0.1:8877/v1")
    args = parser.parse_args()
    folder = Path(args.output)
    folder.mkdir(parents=True, exist_ok=False)
    inputs = Path(args.data) / f"{args.split}_inputs.json"
    data = json.loads(inputs.read_text(encoding="utf-8"))
    qids = sorted(data["queries"], key=lambda q: (int(q[2:]) if q.startswith("q_") else q))
    if args.limit:
        qids = qids[:args.limit]
    protocol = {"split": args.split, "method": args.method, "query_ids": qids, "full_split": len(qids) == len(data["queries"]),
                "inputs_sha256": hashlib.sha256(inputs.read_bytes()).hexdigest(), "dataset_commit": data["commit"],
                "shortlist": 20, "batch_size": 3, "prompt": INSTRUCTION,
                "positive_threshold": 1, "ndcg_gain": "linear (BIRCO ndcg_normal)",
                "software_sha256": {p: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in
                                    ("ranking.py", "catalog.py", "agents.py", "benchmarks/ranking_eval.py")}}
    (folder / "protocol.json").write_text(json.dumps(protocol, indent=2), encoding="utf-8")
    backend = http_backend(args.base_url, "Qwen3-8B") if args.method == "qwen" else None
    rankings, rows = {}, []
    started = time.monotonic()
    for index, q in enumerate(qids):
        start = time.monotonic()
        papers = [{"id": d, "title": "", "abstract": data["corpus"][d]} for d in data["candidates"][q]]
        ordered = tfidf(papers, data["queries"][q]) if args.method == "tfidf" else rank(papers, data["queries"][q])
        details = {}
        if backend:
            calls = folder / q
            calls.mkdir()
            ordered, details = rerank(ordered, data["queries"][q], Agent(calls, backend))
        rankings[q] = [p["id"] for p in ordered]
        rows.append({"qid": q, "seconds": time.monotonic() - start, **details})
        (folder / "rankings.json").write_text(json.dumps(rankings), encoding="utf-8")
        (folder / "timings.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print(f"[{index + 1}/{len(qids)}] {q} {rows[-1]['seconds']:.2f}s", flush=True)
    ranking_seconds = time.monotonic() - started
    # Grades are first opened here, after all rankings have been saved.
    qrel_file = Path(args.data) / f"{args.split}_qrels.json"
    labels = json.loads(qrel_file.read_text(encoding="utf-8"))
    per_query = [{"qid": q, **metrics(rankings[q], labels[q]), "seconds": row["seconds"]} for q, row in zip(qids, rows)]
    summary = {"queries": len(qids), "full_split": protocol["full_split"], "method": args.method, "split": args.split,
               "ranking_seconds": ranking_seconds, "positive_threshold": 1, "ndcg_gain": "linear",
               "qrels_sha256": hashlib.sha256(qrel_file.read_bytes()).hexdigest(),
               "backend": getattr(backend, "metadata", {"backend": "CPU lexical"}), "metrics": {}}
    for name in ("ndcg@10", "p@5", "p@10", "recall@5", "recall@10", "seconds"):
        values = [r[name] for r in per_query if r[name] is not None]
        summary["metrics"][name] = {"mean": sum(values) / len(values) if values else None, "valid_queries": len(values)}
    with (folder / "per_query.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(per_query[0]))
        writer.writeheader()
        writer.writerows(per_query)
    (folder / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
