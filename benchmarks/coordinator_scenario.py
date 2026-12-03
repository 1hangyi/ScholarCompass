"""Reproducible synthetic allocation scenario; never calls a source or model."""
import argparse
import json
from pathlib import Path

from coordinator import AdaptiveCoordinator
from sources import base_record


def fixture(key):
    return base_record("openalex", key, "Synthetic verifier search " + key, authors=["Fixture Author"],
                       year=2024, doi="10.0000/scenario-" + key,
                       abstract="Synthetic scheduling fixture; no scientific quality evaluation.")


def run_scenario():
    coordinator = AdaptiveCoordinator(("arxiv", "openalex", "crossref"), request_budget=6, rounds=3)
    topics = [{"name": "搜索", "query": "search"}, {"name": "验证器", "query": "verifier"},
              {"name": "扩展", "query": "scaling"}]
    first = coordinator.decide(topics, 0)
    shared = [fixture("one"), fixture("two")]
    for allocation in first["allocations"]:
        source = allocation["source"]
        coordinator.observe(source, [] if source == "arxiv" else shared, "error" if source == "arxiv" else "ok")
    # The verifier topic is now covered. Existing source/query pairs are retained:
    # openalex yielded two unique papers, crossref repeated them, arxiv failed.
    topics[1]["covered"] = True
    second = coordinator.decide(topics, 1)
    for allocation in second["allocations"]:
        records = [fixture("three")] if allocation["query"] == "scaling" else shared
        coordinator.observe(allocation["source"], records, "ok")
    topics[2]["covered"] = True
    third = coordinator.decide(topics, 2)
    for allocation in third["allocations"]:
        coordinator.observe(allocation["source"], shared, "ok")
    stop = coordinator.decide(topics, 3)
    requests = [a for decision in coordinator.decisions for a in decision["allocations"]]
    pairs = [(a["source"], a["query"]) for a in requests]
    checks = {"exactly_six_requests": len(requests) == 6,
              "unique_source_query_pairs": len(pairs) == len(set(pairs)),
              "failed_source_not_retried": all(a["source"] != "arxiv" for a in requests[3:]),
              "covered_topic_not_retried": all(a["topic"] != "验证器" for a in requests[3:]),
              "higher_yield_source_preferred": second["allocations"][0]["source"] == "openalex",
              "low_yield_source_still_explored": third["allocations"][0]["source"] == "crossref",
              "budget_stop": stop["stop_reason"] == "request_budget_exhausted"}
    if not all(checks.values()):
        raise AssertionError(checks)
    return {"kind": "synthetic_software_scenario", "network_calls": 0, "model_calls": 0,
            "scope": "Deterministic budget, coverage, failure and observed marginal-yield routing; not retrieval quality or recall",
            "checks": checks, "request_count": len(requests), "natural_cartesian_ceiling": 27,
            "final_source_statistics": coordinator.stats, "decisions": coordinator.decisions,
            "observations": coordinator.observations}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = run_scenario()
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(target), "requests": result["request_count"], "checks": result["checks"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
