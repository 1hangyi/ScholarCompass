"""Paired serial/parallel live source stage; caches and raw traces retained per trial."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime
import json
from pathlib import Path
import statistics
import time

from catalog import deduplicate
from sources import SourceClient, NAMES


def trial(output, query, workers, year_from, year_to, timeout=15):
    output.mkdir(parents=True, exist_ok=False)
    client = SourceClient(output / "cache", timeout=timeout, ttl=-1)
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(client.search, source, query, 8, year_from, year_to) for source in NAMES]
        values = [f.result() for f in futures]
    seconds = time.monotonic() - started
    traces = [t for _, t in values]
    records = [r for rows, _ in values for r in rows]
    papers, _, _ = deduplicate(records)
    (output / "traces.json").write_text(json.dumps(traces, indent=2), encoding="utf-8")
    ids = sorted(p["id"] for p in papers)
    successes = sum(t["status"] == "ok" for t in traces)
    return {"workers": workers, "seconds": seconds, "requests_ok": successes, "requests_total": len(NAMES),
            "request_success_rate": successes / len(NAMES), "all_requests_ok": int(successes == len(NAMES)),
            "raw_records": len(records), "unique_papers": len(papers), "paper_ids": ids}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--query", default="code generation")
    parser.add_argument("--year-from", type=int, default=2022)
    parser.add_argument("--year-to", type=int, default=datetime.now().year)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    folder = Path(args.output)
    folder.mkdir(parents=True, exist_ok=False)
    (folder / "protocol.json").write_text(json.dumps({**vars(args), "sources": NAMES,
        "cache": "fresh per trial; no cache hits", "order": "alternating serial-first / parallel-first",
        "scope": "source retrieval stage only, no LLM; HTTP success does not certify relevance",
        "rate_limit_seconds": {"arxiv": 3.1, "openalex": 1.1, "crossref": 1.1}}, indent=2), encoding="utf-8")
    rows = []
    for repeat in range(args.repeats):
        pair = []
        for workers in ((1, 3) if repeat % 2 == 0 else (3, 1)):
            row = trial(folder / f"repeat_{repeat + 1}_workers_{workers}", args.query, workers, args.year_from, args.year_to)
            row["repeat"] = repeat + 1
            pair.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != "paper_ids"}), flush=True)
        a, b = map(lambda r: set(r["paper_ids"]), pair)
        jaccard = len(a & b) / len(a | b) if a | b else None
        for row in pair:
            row["paired_candidate_jaccard"] = jaccard
        rows.extend(pair)
        (folder / "trials.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    summary = {}
    for workers in (1, 3):
        values = [r for r in rows if r["workers"] == workers]
        summary[str(workers)] = {"trials": len(values), "seconds_mean": statistics.mean(r["seconds"] for r in values),
            "seconds_median": statistics.median(r["seconds"] for r in values),
            "request_success_rate": sum(r["requests_ok"] for r in values) / sum(r["requests_total"] for r in values),
            "all_requests_ok_rate": statistics.mean(r["all_requests_ok"] for r in values)}
    summary["stage_speedup_ratio"] = summary["1"]["seconds_mean"] / summary["3"]["seconds_mean"]
    (folder / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    with (folder / "trials.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        keys = [k for k in rows[0] if k != "paper_ids"]
        writer = csv.DictWriter(stream, fieldnames=keys, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
