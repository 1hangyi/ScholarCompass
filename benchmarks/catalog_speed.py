"""Offline synthetic microbenchmark, isolated from retrieval-quality evaluation.

Compare the original all-pairs possible-version scan with its author index.
No paper data, network, GPU, or model is required. Timings cover this stage
only; they are not a claim about end-to-end research-task speed.
"""
import argparse
import difflib
import hashlib
import json
from pathlib import Path
import platform
import statistics
import time

from catalog import _possible_versions, norm


def all_pairs_reference(papers):
    """Original catalog.deduplicate possible_versions loop, frozen 2026-12-03."""
    possible = []
    for index, a in enumerate(papers):
        for b in papers[index + 1:]:
            authors_match = set(map(norm, a["authors"])) & set(map(norm, b["authors"]))
            similarity = difflib.SequenceMatcher(None, norm(a["title"]), norm(b["title"])).ratio()
            if authors_match and similarity >= .9:
                possible.append({"a": a["id"], "b": b["id"], "title_similarity": round(similarity, 4),
                                 "status": "possible_version_or_duplicate_needs_confirmation"})
    return possible


def run(paper_count=300, author_pool=50, repeats=3):
    if paper_count < 1 or author_pool < 1 or repeats < 1:
        raise ValueError("paper_count, author_pool and repeats must be positive")
    papers = [{"id": f"P{i}", "title": f"Transformer search configuration {i:04d}",
               "authors": [f"Synthetic Author {i % author_pool}"]} for i in range(paper_count)]
    timings = {"all_pairs_reference": [], "author_index": []}
    methods = [("all_pairs_reference", all_pairs_reference), ("author_index", _possible_versions)]
    reference = None
    for repeat in range(repeats):
        # Alternate order to reduce systematic warmup/order bias.
        for name, method in methods[::1 if repeat % 2 == 0 else -1]:
            started = time.perf_counter()
            result = method(papers)
            timings[name].append(time.perf_counter() - started)
            if reference is None:
                reference = result
            if result != reference:
                raise AssertionError("Version candidates differ from the all-pairs reference")
    medians = {name: statistics.median(values) for name, values in timings.items()}
    return {"fixture": "synthetic titles and authors; no research quality labels", "papers": paper_count,
            "author_pool": author_pool, "repeats": repeats, "scope": "possible-version stage only",
            "baseline_source": "Original catalog.deduplicate possible_versions loop, frozen 2026-12-03; copied in all_pairs_reference",
            "output_equivalent": True, "possible_pairs": len(reference),
            "all_pairs": paper_count * (paper_count - 1) // 2,
            "seconds": timings, "median_seconds": medians,
            "median_speedup": medians["all_pairs_reference"] / medians["author_index"],
            "python": platform.python_version(), "platform": platform.platform(),
            "software_sha256": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in
                                (("catalog.py", Path(__file__).resolve().parents[1] / "catalog.py"),
                                 ("benchmarks/catalog_speed.py", Path(__file__)))}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--papers", type=int, default=300)
    parser.add_argument("--author-pool", type=int, default=50)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", required=True, help="New JSON result file; existing files are never overwritten")
    args = parser.parse_args()
    result = run(args.papers, args.author_pool, args.repeats)
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
