"""Budgeted multi-source research with observable adaptive search and evidence-bound cards."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
import time
import traceback

from agents import Agent, audit_card, http_backend, make_spans, bind_quotes
from catalog import deduplicate, rank, coverage
from coordinator import AdaptiveCoordinator
from sources import SourceClient, NAMES


def write_json(path, data):
    temp = Path(path).with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    # On Windows a short-lived HTTP reader can hold the destination open.
    for attempt in range(10):
        try:
            temp.replace(path)
            return
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(.02 * (attempt + 1))


def validate_plan(plan):
    topics = plan.get("topics")
    if not isinstance(topics, list) or not 1 <= len(topics) <= 3:
        return ["topics must contain 1–3 objects"]
    for topic in topics:
        if not isinstance(topic, dict) or not isinstance(topic.get("name"), str):
            return ["Each topic needs a string name"]
        query = topic.get("query")
        # Both common model representations are losslessly normalized; raw output is retained.
        if isinstance(query, list) and 1 <= len(query) <= 8 and all(isinstance(q, str) and q.strip() for q in query):
            topic["original_query_terms"] = query
            topic["query"] = " ".join(query)
        if not isinstance(topic.get("query"), str) or not 1 <= len(topic["query"]) <= 160:
            return ["query must be one string <=160 chars, or a short list of keyword strings"]
    return []


def validate_screening(value, known):
    decisions = value.get("decisions")
    if not isinstance(decisions, list) or len(decisions) != len(known) or any(
        not isinstance(d, dict) or not isinstance(d.get("paper_id"), str) or d["paper_id"] not in known
        or type(d.get("include")) is not bool or not isinstance(d.get("reason"), str) for d in decisions
    ) or len({d["paper_id"] for d in decisions}) != len(known):
        return ["decisions must cover every supplied paper_id exactly once with boolean include and string reason"]
    return []


def validate_semantic_checks(value, expected):
    checks = value.get("checks")
    if not isinstance(checks, list) or len(checks) != len(expected) or any(
        not isinstance(c, dict) or not isinstance(c.get("paper_id"), str) or type(c.get("claim_index")) is not int
        or (c["paper_id"], c["claim_index"]) not in expected or c.get("verdict") not in ("supported", "unclear", "unsupported")
        or not isinstance(c.get("reason"), str) for c in checks
    ) or len({(c["paper_id"], c["claim_index"]) for c in checks}) != len(expected):
        return ["checks must cover every supplied (paper_id, claim_index) exactly once with supported/unclear/unsupported verdict and string reason"]
    return []


def validate_synthesis(value, known):
    if not isinstance(value.get("overview"), str) or not isinstance(value.get("themes"), list):
        return ["overview must be a string and themes must be a list"]
    if not isinstance(value.get("gaps"), list) or any(not isinstance(g, str) for g in value["gaps"]):
        return ["gaps must be a list of strings"]
    for theme in value["themes"]:
        if not isinstance(theme, dict) or not isinstance(theme.get("name"), str) or not isinstance(theme.get("summary"), str):
            return ["every theme must contain string name and summary"]
        ids = theme.get("paper_ids")
        if not isinstance(ids, list) or not ids or any(not isinstance(key, str) or key not in known for key in ids):
            return ["every theme must cite known usable paper_ids"]
    return []


class Research:
    def __init__(self, output, client, backend=None, top_k=5, rounds=2, sources=NAMES, feedback_path=None, search_workers=None, ranking_mode="lexical", request_budget=None):
        if not 1 <= top_k <= 10 or not 1 <= rounds <= 3 or not sources or set(sources) - set(NAMES):
            raise ValueError("Invalid run budget")
        default_budget = len(set(sources)) * 3 * rounds
        requested_budget = request_budget
        if request_budget is None:
            request_budget = default_budget
        if type(request_budget) is not int or not 1 <= request_budget <= 27:
            raise ValueError("request_budget must be an integer from 1 to 27")
        request_budget = min(request_budget, default_budget)
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=False)
        self.client, self.top_k, self.rounds = client, top_k, rounds
        self.sources = tuple(dict.fromkeys(sources))
        self.search_workers = search_workers if search_workers is not None else len(self.sources)
        if type(self.search_workers) is not int or not 1 <= self.search_workers <= len(self.sources):
            raise ValueError("search_workers must be between 1 and the number of sources")
        self.agent = Agent(self.output, backend)
        if ranking_mode not in ("lexical", "qwen") or ranking_mode == "qwen" and not backend:
            raise ValueError("Qwen ranking requires a configured local model")
        self.ranking_mode = ranking_mode
        self.coordinator = AdaptiveCoordinator(self.sources, request_budget, rounds)
        self.events, self.traces, self.records = [], [], []
        self.started = time.monotonic()
        feedback_record = json.loads(Path(feedback_path).read_text(encoding="utf-8")) if feedback_path and Path(feedback_path).exists() else {}
        self.feedback = feedback_record.get("decisions", {})
        self.feedback_history = feedback_record.get("history", [])
        self.feedback_policy = None
        self.state = {"status": "running", "mode": "local_llm" if backend else "retrieval_only",
                      "data_mode": client.mode, "feedback_version": feedback_record.get("version", 0), "budgets": {"top_k": top_k, "rounds": rounds, "sources": self.sources,
                      "max_source_calls": request_budget, "request_budget": request_budget,
                      "request_budget_requested": requested_budget, "search_workers": self.search_workers,
                      "ranking_mode": ranking_mode}, "feedback_snapshot": self.feedback,
                      "software": {"python": sys.version, "sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                   for p in Path(__file__).parent.glob("*.py")}}}

    def event(self, role, action, **details):
        self.events.append({"index": len(self.events), "seconds": round(time.monotonic() - self.started, 3),
                            "role": role, "action": action, **details})
        write_json(self.output / "events.json", self.events)
        write_json(self.output / "state.json", self.state)

    def run(self, question, year_from=2020, year_to=None):
        year_to = year_to or datetime.now().year
        if not isinstance(question, str) or not question.strip() or len(question) > 2000 or not 1900 <= year_from <= year_to <= datetime.now().year:
            raise ValueError("Invalid question or year range")
        self.state.update(question=question, year_from=year_from, year_to=year_to)
        try:
            return self._run(question, year_from, year_to)
        except Exception as exc:
            self.state.update(status="failed", error=str(exc), seconds=time.monotonic() - self.started)
            self.event("coordinator", "failed", error=str(exc))
            (self.output / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise

    def _run(self, question, year_from, year_to):
        from feedback_learning import train_policy
        self.feedback_policy = train_policy(self.feedback_history, question)
        self.state["feedback_learning"] = {k: self.feedback_policy.get(k) for k in ("enabled", "status", "reason")}
        write_json(self.output / "feedback_policy.json", self.feedback_policy)
        write_json(self.output / "feedback_training_snapshot.json", {"version": self.state["feedback_version"], "history": self.feedback_history})
        self.event("screener", "feedback_policy", **self.state["feedback_learning"])
        self.event("planner", "start")
        if self.agent.backend:
            plan = self.agent.ask("planner", 'Decompose the research question into 2–3 complementary searchable subtopics. '
                'Return a JSON object with topics (array) and scope_note (string). Each topic has name '
                '(an actual concise Chinese topic label) and query (2–5 English academic keywords). '
                'Fill actual values, never placeholders. Preserve the application domain in each query. '
                'Queries must be concise keywords, not questions or Boolean syntax. Prefer query as ONE string.',
                {"question": question}, validator=validate_plan)
        else:
            plan = {"topics": [{"name": "用户查询", "query": question}], "scope_note": "检索模式：未调用模型进行主题拆分。"}
        topics = plan.get("topics")
        if not isinstance(topics, list) or not 1 <= len(topics) <= 3 or any(not isinstance(t, dict) or
            not isinstance(t.get("name"), str) or not isinstance(t.get("query"), str) or not 1 <= len(t["query"]) <= 160 for t in topics):
            raise ValueError("Planner returned invalid topics")
        write_json(self.output / "plan.json", plan)
        self.event("planner", "plan_completed", topics=topics, model_used=self.agent.backend is not None)
        selected, papers, coverage_result = [], [], []
        def save_coordination(decision):
            write_json(self.output / "coordinator_decisions.json", {"decisions": self.coordinator.decisions,
                       "observations": self.coordinator.observations})
            self.event("coordinator", "adaptive_allocation", decision=decision)
            if decision["stop_reason"]:
                self.state["search_stop_reason"] = decision["stop_reason"]
                self.event("coordinator", "stop_search", reason=decision["stop_reason"])

        for round_index in range(self.rounds):
            todo = topics if round_index == 0 else [t for t in coverage_result if not t["covered"]]
            # Stop before spending a model call on broadening if no requests can run.
            if not todo or self.coordinator.remaining <= 0 or len(self.coordinator.disabled) == len(self.sources):
                save_coordination(self.coordinator.decide(todo, round_index))
                break
            revised_topics = []
            for topic in todo:
                query = topic["query"]
                query_action = "initial_query" if not round_index else "try_deferred_source"
                if round_index and not self.coordinator.untried_sources(query):
                    query_action = "broaden_exhausted_query"
                    # Broaden, rather than append more restrictive words to a failed query.
                    words = re.findall(r"[\w-]+", query)[:max(2, 6 - 2 * round_index)]
                    query = " ".join(words)
                    if self.agent.backend:
                        revised = self.agent.ask("searcher", 'Broaden a failed academic search query. '
                            'Return {"query":"2–5 English keywords","reason":"str"}. Preserve the topic, remove over-specific constraints.',
                            {"topic": topic["name"], "previous_query": topic["query"]}, max_tokens=300)
                        if isinstance(revised.get("query"), str) and 1 <= len(revised["query"]) <= 160:
                            query = revised["query"]
                revised_topics.append({"name": topic["name"], "query": query, "query_action": query_action})
            decision = self.coordinator.decide(revised_topics, round_index)
            save_coordination(decision)
            tasks = [(a["source"], a["query"]) for a in decision["allocations"]]
            if not tasks:
                break
            self.event("searcher", "search_round", round=round_index, tasks=tasks,
                       reason="initial_search" if not round_index else "uncovered_topics")
            with ThreadPoolExecutor(max_workers=self.search_workers) as pool:
                futures = [(s, pool.submit(self.client.search, s, q, 8, year_from, year_to)) for s, q in tasks]
                for source, future in futures:
                    records, trace = future.result()
                    self.records.extend(records)
                    yield_details = self.coordinator.observe(source, records, trace["status"])
                    self.traces.append({**trace, "round": round_index, "yield": yield_details})
                    self.event("searcher", "source_result", **self.traces[-1])
            papers, merge_log, versions = deduplicate(self.records)
            ranked = rank(papers, " ".join(t["query"] for t in topics), self.feedback)
            from feedback_learning import rerank_with_policy
            ranked = rerank_with_policy(ranked, self.feedback_policy)
            # Zero-overlap candidates are not silently declared relevant.
            eligible = [p for p in ranked if p["feedback"] != "exclude" and (p["lexical_score"] > 0 or p["feedback"] == "include")]
            if self.ranking_mode == "qwen" and eligible:
                from ranking import rerank
                eligible, ranking_details = rerank(eligible, question, self.agent)
                # Explicit user inclusions take precedence; model ties retain lexical order.
                eligible = sorted(eligible, key=lambda p: p["feedback"] == "include", reverse=True)
                write_json(self.output / f"reranking_{round_index}.json", ranking_details)
                self.event("screener", "semantic_reranked", candidates=len(eligible), shortlist=ranking_details["shortlist"])
            selected = eligible[:min(12, self.top_k * 3)] if self.agent.backend else eligible[:self.top_k]
            self.event("screener", "deduplicate_and_rank", raw=len(self.records), unique=len(papers), selected=len(selected))
            if self.agent.backend and selected:
                known = {p["id"] for p in selected}
                self.event("screener", "screening_started", candidates=len(selected), round=round_index)
                screen = self.agent.ask("screener", 'Judge relevance to the research question. '
                    'Return {"decisions":[{"paper_id":"known ID","include":true,"reason":"brief Chinese reason"}]}. '
                    'Include a decision for every supplied paper. Do not judge based on citation count. '
                    'All required scope conditions must be met. For example, image generation or legal reasoning '
                    'without code-generation evaluation is not relevant to a code-generation question. '
                    'Do not include a paper merely because it mentions search, scaling or generation. '
                    'If evidence is insufficient to establish domain relevance, exclude and explain.',
                    {"question": question, "papers": [{"paper_id": p["id"], "title": p["title"], "abstract": p["abstract"][:900]} for p in selected]},
                    validator=lambda value: validate_screening(value, known))
                mapping = {d["paper_id"]: d for d in screen["decisions"]}
                approved = [{**p, "inclusion_reason": mapping[p["id"]]["reason"]} for p in selected
                            if mapping[p["id"]]["include"] or p["feedback"] == "include"]
                selected = sorted(approved, key=lambda p: (p["feedback"] == "include", bool(p["abstract"])), reverse=True)[:self.top_k]
                write_json(self.output / f"screening_{round_index}.json", screen)
                self.event("screener", "screening_completed", selected=len(selected), round=round_index)
            self.state["counts"] = {"raw": len(self.records), "unique": len(papers), "selected": len(selected)}
            coverage_result = coverage(selected, topics)
            write_json(self.output / "coverage.json", coverage_result)
            write_json(self.output / "papers.json", ranked)
            write_json(self.output / "selected.json", selected)
            write_json(self.output / "merge_log.json", merge_log)
            write_json(self.output / "possible_versions.json", versions)
            write_json(self.output / "source_requests.json", self.traces)
            self.event("coordinator", "coverage_checked", coverage=coverage_result)
        else:
            save_coordination(self.coordinator.decide(coverage_result, self.rounds))
        write_json(self.output / "coordinator_decisions.json", {"decisions": self.coordinator.decisions,
                   "observations": self.coordinator.observations})
        if not papers:
            self.state.update(status="no_results", gaps=["No usable records; inspect source failures and query scope."],
                              failed_sources=sorted({t["source"] for t in self.traces if t["status"] == "error"}),
                              counts={"raw": 0, "unique": 0, "selected": 0})
            self.finish([], [], {})
            return self.state
        return self.read_and_summarize(question, selected, coverage_result, papers)

    def read_and_summarize(self, question, selected, coverage_result, papers):
        """Read selected evidence, also reusable to refresh an explicitly frozen historical run."""
        cards, audit = [], []
        for paper in selected:
            self.event("reader", "paper_reading_started", paper_id=paper["id"], title=paper["title"],
                       model_used=self.agent.backend is not None)
            evidence = make_spans(paper)
            if not evidence:
                card = {"paper_id": paper["id"], "claims": [], "limitations": ["无可用摘要；仅有元数据，不生成研究结论。"],
                        "audit_status": "evidence_unavailable" if paper.get("abstract") else "metadata_only", "evidence": []}
                if paper.get("abstract"):
                    card["limitations"] = ["Available abstract contains no complete sentence within the evidence budget; inspect source text."]
            elif not self.agent.backend:
                card = {"paper_id": paper["id"], "claims": [{"statement": evidence[0]["text"],
                        "quote": evidence[0]["text"], "evidence_id": evidence[0]["id"]}],
                        "limitations": ["检索模式：仅展示摘要摘录，未做模型总结。"], "evidence": evidence,
                        "audit_status": "extractive_only"}
            else:
                payload = {"title": paper["title"], "paper_id": paper["id"], "evidence": evidence}
                instruction = ('Read this paper abstract. Return {"paper_id":"given ID","claims":['
                    '{"kind":"method","statement":"Chinese factual summary",'
                    '"claim_type":"author_proposal",'
                    '"evidence_ids":["given evidence ID"]}],"limitations":["str"]}. '
                    'There are TWO distinct fields: kind is an outline category and must be exactly one of '
                    'problem, method, finding. claim_type is an evidence attribution and must be exactly one of '
                    'author_proposal, reported_result, hypothesis, background. Never use problem/method/finding '
                    'as claim_type. Never output pipe-separated choices. The JSON above is one example, not fixed labels. '
                    'Use 1–3 concise claims, each statement <=150 Chinese characters. Select an existing source span ID '
                    'or up to THREE source span IDs that jointly support the claim. Do NOT generate quotes; '
                    'a tool will attach exact complete source sentences. Preserve author attribution: '
                    'a proposed method is not a demonstrated improvement, and speculation is not an experimental finding. '
                    'Do not invent experiments, limitations, numerical comparisons or full-text access. '
                    'If limitations are not stated, say not available in abstract.')
                card = self.agent.ask("reader", instruction, payload, max_tokens=1100)
                card = bind_quotes(card, evidence)
                errors = audit_card(card, paper, evidence)
                if errors:
                    self.event("auditor", "card_repair", paper_id=paper["id"], errors=errors)
                    previous_claims = card.get("claims")
                    previous = {"paper_id": card.get("paper_id"), "claims": [{k: v for k, v in cl.items()
                                if k in ("kind", "statement", "claim_type", "evidence_ids", "evidence_id")}
                                for cl in (previous_claims if isinstance(previous_claims, list) else []) if isinstance(cl, dict)],
                                "limitations": card.get("limitations", [])}
                    card = self.agent.ask("reader", instruction + ' Fix ALL listed errors, including claim_type and kind values. '
                                          'Use only the supplied source IDs. Do not reproduce invalid category values.',
                                          {**payload, "previous_card": previous, "errors": errors}, max_tokens=1100)
                    card = bind_quotes(card, evidence)
                    errors = audit_card(card, paper, evidence)
                card.update(audit_status="quote_located_needs_semantic_review" if not errors else "unverified",
                            evidence=evidence, audit_errors=errors)
                if errors:
                    # Invalid model fields remain in agent_*.json. Keep the
                    # displayed card safe to export, even after a failed repair.
                    card["paper_id"] = paper["id"]
                    claims = card.get("claims")
                    card["claims"] = [c for c in claims if isinstance(c, dict)] if isinstance(claims, list) else []
                    limitations = card.get("limitations")
                    card["limitations"] = [s for s in limitations if isinstance(s, str)] if isinstance(limitations, list) else []
                audit.append({"paper_id": paper["id"], "tool_errors": errors,
                              "scope": "Exact quote presence only; support relation still needs semantic/human review"})
            cards.append(card)
            self.event("reader", "paper_card_completed", paper_id=paper["id"], audit_status=card["audit_status"])
        report = {"overview": "尚无通过本轮证据审计的模型卡片，未生成跨论文综述。" if self.agent.backend else
                  "检索模式：请查看摘要摘录及论文表，尚未生成跨论文综述。", "themes": [], "gaps": []}
        usable = [c for c in cards if c["audit_status"] == "quote_located_needs_semantic_review"]
        if self.agent.backend and usable:
            checks_input = [{"paper_id": c["paper_id"], "claim_index": i, "statement": claim["statement"], "quote": claim["quote"],
                             "claim_type": claim.get("claim_type", "unspecified")}
                            for c in usable for i, claim in enumerate(c["claims"])]
            self.event("auditor", "semantic_audit_started", claims=len(checks_input))
            checks = []
            for offset in range(0, len(checks_input), 6):
                batch = checks_input[offset:offset + 6]
                expected = {(c["paper_id"], c["claim_index"]) for c in batch}
                semantic_batch = self.agent.ask("auditor", 'Judge whether each quoted passage supports its summary statement. '
                'Return {"checks":[{"paper_id":"given ID","claim_index":0,"verdict":"supported|unclear|unsupported",'
                '"reason":"brief explanation"}]}. Cover every claim once. Do not demand extra experiments or style changes. '
                'Unsupported numerical values, methods or causal claims are errors; conservative translations are acceptable. '
                'A proposal to improve performance does not establish measured improvement. Require the quote to state '
                'the claimed comparison and its conditions. An incomplete source ending cannot establish missing facts. '
                'Preserve hypotheses as hypotheses; judge combined passages jointly. If uncertain return unclear. '
                'This is abstract evidence, not full-text certification.', {"claims": batch}, max_tokens=1500,
                validator=lambda value: validate_semantic_checks(value, expected))
                checks.extend(semantic_batch["checks"])
            semantic = {"checks": checks}
            write_json(self.output / "semantic_audit.json", semantic)
            decisions = {(c["paper_id"], c["claim_index"]): c for c in checks}
            for card in usable:
                for i, claim in enumerate(card["claims"]):
                    claim["semantic_review"] = decisions[(card["paper_id"], i)]
                if any(c["semantic_review"]["verdict"] != "supported" for c in card["claims"]):
                    card["audit_status"] = "semantic_concern_needs_human_review"
                else:
                    card["audit_status"] = "model_supported_needs_human_review"
            usable = [c for c in usable if c["audit_status"] == "model_supported_needs_human_review"]
            self.event("auditor", "semantic_audit_completed", supported_cards=len(usable), checked_cards=len(cards))
        if self.agent.backend and usable:
            known = {c["paper_id"] for c in usable}
            self.event("synthesizer", "synthesis_started", usable_papers=len(usable))
            report = self.agent.ask("synthesizer", 'Synthesize ONLY these evidence-linked cards. Return '
                '{"overview":"short Chinese overview","themes":[{"name":"str","summary":"Chinese comparative synthesis",'
                '"paper_ids":["known ID"]}],"gaps":["limitations of THIS search/evidence, not invented universal research gaps"]}. '
                'Do not rank scores across incomparable datasets, or call preprints peer-reviewed. '
                'Distinguish claims from abstracts from full-text findings.', {"question": question,
                "cards": [{"paper_id": c["paper_id"], "claims": [{"statement": cl["statement"][:200],
                           "claim_type": cl.get("claim_type", "unspecified")} for cl in c["claims"]],
                           "limitations": c.get("limitations", [])[:3]} for c in usable]}, max_tokens=1600,
                validator=lambda value: validate_synthesis(value, known))
            write_json(self.output / "synthesis.json", report)
            self.event("synthesizer", "synthesis_completed", themes=len(report["themes"]), usable_papers=len(usable))
        gaps = [t["name"] for t in coverage_result if not t["covered"]]
        failures = [t for t in self.traces if t["status"] == "error"]
        self.state.update(status="completed_with_gaps" if gaps or failures or any(c["audit_status"] in ("unverified", "metadata_only", "evidence_unavailable", "semantic_concern_needs_human_review") for c in cards) or not cards else "completed_needs_review",
                          uncovered_topics=gaps, failed_sources=sorted({t["source"] for t in failures}),
                          counts={"raw": len(self.records), "unique": len(papers), "selected": len(selected)},
                          coverage=coverage_result)
        self.finish(cards, audit, report)
        return self.state

    def finish(self, cards, audit, report):
        self.state.update(seconds=time.monotonic() - self.started,
                          model_calls=[{"role": c["role"], "seconds": c["seconds"], "usage": c["usage"]} for c in self.agent.calls],
                          model_backend=getattr(self.agent.backend, "metadata", {"backend": "http_or_none"}),
                          source_requests=len(self.traces))
        write_json(self.output / "cards.json", cards)
        write_json(self.output / "audit.json", audit)
        write_json(self.output / "synthesis.json", report)
        write_json(self.output / "source_requests.json", self.traces)
        self.export(cards, report)
        self.event("coordinator", "exported", status=self.state["status"])

    def export(self, cards, report):
        papers = json.loads((self.output / "selected.json").read_text(encoding="utf-8")) if (self.output / "selected.json").exists() else []
        lines = ["# ScholarCompass 调研报告", "", "问题：" + self.state["question"], "",
                 f"状态：{self.state['status']}；模式：{self.state['mode']}；数据模式：{self.state['data_mode']}", "",
                 "> 当前证据来自摘要或元数据，未精读全文。引文存在不代表支持关系已获人工确认。", "",
                 "## 调研概述", "", str(report.get("overview", "无可用结果。")), ""]
        for theme in report.get("themes", []):
            lines.extend(["## " + str(theme.get("name", "主题")), "", str(theme.get("summary", "")), "",
                          "依据：" + ", ".join(theme["paper_ids"]), ""])
        mapping = {c["paper_id"]: c for c in cards}
        lines += ["## 建议阅读顺序", "", "以下按本轮相关性筛选顺序排列，不代表论文质量或学术影响力排名。", ""]
        lines.extend(f"{i}. {p['title']}（{p['id']}）：{p.get('inclusion_reason', '词法相关性匹配')}" for i, p in enumerate(papers, 1))
        lines.append("")
        for index, paper in enumerate(papers, 1):
            card = mapping.get(paper["id"], {})
            lines.extend([f"## {index}. {paper['title']}", "", f"ID：{paper['id']}；年份：{paper['year']}；来源：{', '.join(paper['sources'])}",
                          "链接：" + paper["url"], "", "证据层级：" + paper["evidence_level"],
                          "核查：" + card.get("audit_status", "unknown"), ""])
            for claim in card.get("claims", []):
                lines.extend(["- " + str(claim.get("statement", "")), "  - 原文：" + str(claim.get("quote", "")),
                              "  - 证据ID：" + str(claim.get("evidence_id", ""))])
            for limitation in card.get("limitations", []):
                lines.append("- 局限/待确认：" + str(limitation))
            lines.append("")
        lines += ["## 检索边界", "", "- 未覆盖子题：" + ", ".join(self.state.get("uncovered_topics", [])),
                  "- 失败来源：" + ", ".join(self.state.get("failed_sources", [])),
                  "- 候选集及词法覆盖不代表领域全集；无结果不意味着不存在相关论文。"]
        (self.output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        with (self.output / "papers.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["id", "title", "year", "doi", "sources", "url", "evidence_level", "inclusion_reason"])
            for p in papers:
                # Avoid spreadsheet formula execution on downloaded CSV.
                safe = lambda value: "'" + str(value) if str(value).startswith(("=", "+", "-", "@")) else str(value)
                writer.writerow(list(map(safe, [p["id"], p["title"], p["year"], p["doi"], ";".join(p["sources"]), p["url"], p["evidence_level"], p.get("inclusion_reason", "lexical ranking") ])))
        def bib(value):
            return re.sub(r"[{}\\]", " ", str(value)).replace("\n", " ")
        entries = ["@misc{" + p["id"] + ",\n  title={" + bib(p["title"]) + "},\n  author={" + bib(" and ".join(p["authors"])) +
                   "},\n  year={" + bib(p["year"] or "") + "},\n  doi={" + bib(p["doi"]) + "},\n  url={" + bib(p["url"]) + "}\n}" for p in papers]
        (self.output / "references.bib").write_text("\n\n".join(entries), encoding="utf-8")
        with (self.output / "comparison.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["paper_id", "title", "problem", "method", "finding", "limitations", "evidence_level", "audit_status"])
            for p in papers:
                card = mapping.get(p["id"], {})
                fields = {kind: " | ".join(str(cl.get("statement", "")) for cl in card.get("claims", []) if cl.get("kind") == kind)
                          or "Not established from available abstract" for kind in ("problem", "method", "finding")}
                cells = [p["id"], p["title"], fields["problem"], fields["method"], fields["finding"],
                         " | ".join(map(str, card.get("limitations", []))), p["evidence_level"], card.get("audit_status", "unknown")]
                writer.writerow(["'" + str(v) if str(v).startswith(("=", "+", "-", "@")) else str(v) for v in cells])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--question", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--cache", default="cache")
    parser.add_argument("--mode", choices=("live", "replay"), default="live")
    parser.add_argument("--year-from", type=int, default=2020)
    parser.add_argument("--year-to", type=int, default=datetime.now().year)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--sources", nargs="+", choices=NAMES, default=list(NAMES))
    parser.add_argument("--model-path")
    parser.add_argument("--search-workers", type=int)
    parser.add_argument("--request-budget", type=int, help="Maximum source requests within the round/source ceiling")
    parser.add_argument("--feedback-path", help="Optional versioned feedback JSON with labels and paper snapshots")
    parser.add_argument("--ranking", choices=("lexical", "qwen"), default="lexical")
    parser.add_argument("--base-url")
    parser.add_argument("--model", default="Qwen3-8B")
    args = parser.parse_args()
    backend = None
    if args.model_path:
        from local_backend import TransformersBackend
        backend = TransformersBackend(args.model_path)
    elif args.base_url:
        backend = http_backend(args.base_url, args.model)
    state = Research(args.output, SourceClient(args.cache, args.mode), backend, args.top_k, args.rounds, args.sources,
                     feedback_path=args.feedback_path, search_workers=args.search_workers,
                     ranking_mode=args.ranking, request_budget=args.request_budget).run(args.question, args.year_from, args.year_to)
    print(json.dumps(state, ensure_ascii=False, indent=2))
    return 1 if state["status"] in ("failed", "no_results") else 0


if __name__ == "__main__":
    raise SystemExit(main())
