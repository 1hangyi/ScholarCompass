"""Budgeted, explainable source allocation from observed incremental yield.

This is a deterministic UCB-style scheduling tool, not a learned claim about
semantic coverage. A round probes at most max(uncovered topics, healthy sources)
source/query pairs instead of always materializing their Cartesian product.
"""
import math

from catalog import deduplicate, identifiers


class AdaptiveCoordinator:
    def __init__(self, sources, request_budget, rounds):
        self.sources = tuple(dict.fromkeys(sources))
        if not self.sources or type(request_budget) is not int or request_budget < 1 or type(rounds) is not int or rounds < 1:
            raise ValueError("Coordinator needs sources and positive integer budgets")
        self.request_budget, self.rounds = request_budget, rounds
        self.searched, self.disabled = set(), set()
        self.decisions, self.observations = [], []
        self.stats = {source: {"requests": 0, "successes": 0, "failures": 0, "records": 0, "new_unique": 0,
                               "new_identifiers": 0} for source in self.sources}
        self._records, self._identifiers, self._unique_count = [], set(), 0

    @property
    def remaining(self):
        return self.request_budget - len(self.searched)

    def untried_sources(self, query):
        return [s for s in self.sources if s not in self.disabled and (s, query) not in self.searched]

    def _score(self, source, pending):
        stats = self.stats[source]
        attempts = stats["requests"] + pending[source]
        observed = stats["new_unique"] / max(1, stats["requests"])
        # A finite prior keeps an untried source available for exploration;
        # pending allocations prevent one source taking the entire first round.
        exploration = math.sqrt(2 * math.log(2 + len(self.searched)) / (1 + attempts))
        score = observed / (1 + pending[source]) + exploration
        return {"expected_new_unique": round(observed, 4), "exploration_bonus": round(exploration, 4),
                "pending": pending[source], "score": round(score, 4)}

    def decide(self, topics, round_index):
        """Reserve requests for uncovered topics, recording the exact decision.

        Each topic is {name, query, covered?}; callers may broaden query before
        this method. Source/query duplicates consume no budget. Reservations
        count against the cap even if their eventual requests fail.
        """
        todo = [t for t in topics if not t.get("covered", False)]
        available = [s for s in self.sources if s not in self.disabled]
        reason = None
        if not todo:
            reason = "all_topics_have_lexical_matches_not_exhaustive"
        elif self.remaining <= 0:
            reason = "request_budget_exhausted"
        elif round_index >= self.rounds:
            reason = "round_budget_exhausted"
        elif not available:
            reason = "no_available_source"
        decision = {"round": round_index, "budget_total": self.request_budget, "budget_used_before": len(self.searched),
                    "remaining_before": self.remaining, "uncovered_topics": [t["name"] for t in todo],
                    "disabled_sources": sorted(self.disabled), "source_statistics": {s: dict(v) for s, v in self.stats.items()},
                    "allocations": [], "stop_reason": reason}
        if reason:
            decision["remaining_after"] = self.remaining
            self.decisions.append(decision)
            return decision
        quota = min(self.remaining, max(len(todo), len(available)))
        pending = {s: 0 for s in self.sources}
        # Give each uncovered topic a chance before allocating its second source.
        # If budget is smaller than topic count, the original planner order wins.
        while len(decision["allocations"]) < quota:
            progressed = False
            for topic in todo:
                options = [s for s in available if (s, topic["query"]) not in self.searched]
                if not options:
                    continue
                scores = {s: self._score(s, pending) for s in options}
                source = max(options, key=lambda s: scores[s]["score"])
                decision["allocations"].append({"source": source, "query": topic["query"], "topic": topic["name"],
                                                "query_action": topic.get("query_action", "initial_query"),
                                                "reason": "explore_source" if not self.stats[source]["requests"] else "observed_yield_and_exploration",
                                                "candidates": scores})
                self.searched.add((source, topic["query"]))
                pending[source] += 1
                progressed = True
                if len(decision["allocations"]) >= quota:
                    break
            if not progressed:
                break
        if not decision["allocations"]:
            decision["stop_reason"] = "no_new_query_or_available_source"
        decision["round_request_quota"] = quota
        decision["remaining_after"] = self.remaining
        decision["deferred"] = [{"topic": topic["name"], "query": topic["query"],
                                  "untried_sources": self.untried_sources(topic["query"])}
                                 for topic in todo if self.untried_sources(topic["query"])]
        self.decisions.append(decision)
        return decision

    def observe(self, source, records, status):
        """Attribute actual incremental deduplicated yield in request order.

        Marginal credit depends on attribution order, recorded by observations.
        It measures this task's candidate yield, not source quality or recall.
        """
        stats = self.stats[source]
        stats["requests"] += 1
        observation = {"index": len(self.observations), "source": source, "status": status, "records": len(records),
                       "new_unique": 0, "net_unique_change": 0, "new_identifiers": 0}
        if status == "error":
            stats["failures"] += 1
            self.disabled.add(source)
        else:
            stats["successes"] += 1
            stats["records"] += len(records)
            new_ids = set().union(*(identifiers(r) for r in records)) if records else set()
            observation["new_identifiers"] = len(new_ids - self._identifiers)
            self._identifiers.update(new_ids)
            self._records.extend(records)
            current = len(deduplicate(self._records)[0])
            observation["net_unique_change"] = current - self._unique_count
            observation["new_unique"] = max(0, current - self._unique_count)
            self._unique_count = current
            stats["new_unique"] += observation["new_unique"]
            stats["new_identifiers"] += observation["new_identifiers"]
        self.observations.append(observation)
        return observation
