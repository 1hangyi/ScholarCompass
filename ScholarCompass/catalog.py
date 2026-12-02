"""Deterministic catalog normalization, cautious deduplication and lexical screening."""
import difflib
import hashlib
import math
import re
import unicodedata
from collections import Counter


def norm(text):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", text or "").lower()))


def doi_id(value):
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value or "", flags=re.I).strip().lower()


def arxiv_id(record):
    value = record.get("arxiv_id", "")
    doi = doi_id(record.get("doi", ""))
    if not value and doi.startswith("10.48550/arxiv."):
        value = doi.split("arxiv.", 1)[1]
    if not value:
        match = re.search(r"arxiv\.org/(?:abs|pdf)/([^?#]+)", record.get("url", ""), re.I)
        value = match[1].removesuffix(".pdf") if match else ""
    return re.sub(r"v\d+$", "", value.strip(), flags=re.I)


def tokens(text):
    words = re.findall(r"[a-z][a-z0-9_-]+", text.lower())
    stop = {"the", "and", "for", "with", "from", "that", "this", "are", "was", "into", "using", "paper", "study", "of", "to", "in", "on", "a", "an"}
    for part in re.findall(r"[\u4e00-\u9fff]+", text):
        words.extend(part[i:i + 2] for i in range(max(1, len(part) - 1)))
    return Counter(w for w in words if w not in stop)


def identifiers(record):
    doi = doi_id(record.get("doi", ""))
    arxiv = arxiv_id(record)
    return {"doi:" + doi for _ in [0] if doi} | {"arxiv:" + arxiv for _ in [0] if arxiv}


def conflicting_doi(a, b):
    da, db = doi_id(a.get("doi", "")), doi_id(b.get("doi", ""))
    return bool(da and db and da != db and not da.startswith("10.48550/arxiv.") and not db.startswith("10.48550/arxiv."))


def deduplicate(records):
    groups, decisions = [], []
    # Stable sorting makes the result independent of source-response timing.
    for record in sorted(records, key=lambda r: (r["source"], r["source_id"])):
        if not record.get("title"):
            continue
        group = None
        reason = ""
        for candidate in groups:
            if any(identifiers(record) & identifiers(other) for other in candidate):
                group, reason = candidate, "exact_identifier"
                break
            title_match = any(norm(record["title"]) == norm(other["title"]) for other in candidate)
            authors = {norm(a) for a in record.get("authors", []) if a}
            author_match = any(authors & {norm(a) for a in other.get("authors", []) if a} for other in candidate)
            year_match = any(record.get("year") and other.get("year") and abs(record["year"] - other["year"]) <= 2 for other in candidate)
            if title_match and author_match and year_match and not any(conflicting_doi(record, other) for other in candidate):
                group, reason = candidate, "exact_title_author_year"
                break
        if group is None:
            groups.append([record])
        else:
            decisions.append({"record": record["source_id"], "merged_with": group[0]["source_id"], "reason": reason})
            group.append(record)
    papers = []
    for group in groups:
        primary = max(group, key=lambda r: (len(r.get("abstract", "")), bool(r.get("doi"))))
        all_ids = sorted(set().union(*(identifiers(r) for r in group)))
        identity = next((key for key in all_ids if key.startswith("arxiv:")), None) or next((key for key in all_ids if key.startswith("doi:")), None)
        identity = identity or norm(primary["title"]) + "|" + "|".join(sorted(map(norm, primary.get("authors", []))))
        paper = {**primary, "id": "P" + hashlib.sha256(identity.encode()).hexdigest()[:12],
                 "sources": sorted({r["source"] for r in group}), "records": group,
                 "identifiers": all_ids, "evidence_level": "abstract" if primary.get("abstract") else "metadata_only"}
        for field in ("doi", "arxiv_id", "pdf_url", "venue"):
            if not paper.get(field):
                paper[field] = next((r.get(field) for r in group if r.get(field)), "")
        paper["field_conflicts"] = {field: sorted({str(r[field]) for r in group if r.get(field)})
                                    for field in ("year", "doi", "venue") if len({str(r[field]) for r in group if r.get(field)}) > 1}
        papers.append(paper)
    possible_versions = []
    for index, a in enumerate(papers):
        for b in papers[index + 1:]:
            authors_match = set(map(norm, a["authors"])) & set(map(norm, b["authors"]))
            similarity = difflib.SequenceMatcher(None, norm(a["title"]), norm(b["title"])).ratio()
            if authors_match and similarity >= .9:
                possible_versions.append({"a": a["id"], "b": b["id"], "title_similarity": round(similarity, 4),
                                          "status": "possible_version_or_duplicate_needs_confirmation"})
    return papers, decisions, possible_versions


def rank(papers, query, feedback=None):
    query_terms = tokens(query)
    docs = [tokens(p["title"] + " " + p.get("abstract", "")) for p in papers]
    frequency = Counter(t for doc in docs for t in doc)
    average_length = sum(sum(d.values()) for d in docs) / max(1, len(docs))
    feedback = feedback or {}
    result = []
    for paper, words in zip(papers, docs):
        title_words = tokens(paper["title"])
        length = max(1, sum(words.values()))
        score = 0.0
        for term in query_terms:
            tf = words[term] + 3 * title_words[term]
            if tf:
                idf = math.log(1 + (len(docs) - frequency[term] + .5) / (frequency[term] + .5))
                score += idf * tf * 2.2 / (tf + 1.2 * (.25 + .75 * length / max(1, average_length)))
        decision = feedback.get(paper["id"])
        if decision == "exclude":
            score = -1
        result.append({**paper, "lexical_score": round(score, 6), "feedback": decision,
                       "screening": "excluded_by_user" if decision == "exclude" else "candidate"})
    return sorted(result, key=lambda p: (p["feedback"] == "include", p["lexical_score"], p.get("year") or 0), reverse=True)


def coverage(papers, topics):
    results = []
    for topic in topics:
        terms = tokens(topic["query"])
        matched = []
        for paper in papers:
            words = tokens(paper["title"] + " " + paper.get("abstract", ""))
            overlap = sum(t in words for t in terms) / max(1, len(terms))
            if overlap >= .4:
                matched.append(paper["id"])
        results.append({**topic, "paper_ids": matched, "covered": bool(matched),
                        "measure": "lexical overlap >= 0.4; not a completeness guarantee"})
    return results
