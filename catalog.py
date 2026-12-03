"""Deterministic catalog normalization, cautious deduplication and lexical screening."""
import difflib
import hashlib
import math
import re
import unicodedata
from collections import Counter


_WORD_PATTERN = re.compile(r"[a-z][a-z0-9_-]+")
_CHINESE_PATTERN = re.compile(r"[\u4e00-\u9fff]+")
_STOP_WORDS = frozenset({"the", "and", "for", "with", "from", "that", "this", "are", "was", "into", "using", "paper", "study", "of", "to", "in", "on", "a", "an"})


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
    words = _WORD_PATTERN.findall(text.lower())
    for part in _CHINESE_PATTERN.findall(text):
        words.extend(part[i:i + 2] for i in range(max(1, len(part) - 1)))
    return Counter(w for w in words if w not in _STOP_WORDS)


def identifiers(record):
    doi = doi_id(record.get("doi", ""))
    arxiv = arxiv_id(record)
    return {"doi:" + doi for _ in [0] if doi} | {"arxiv:" + arxiv for _ in [0] if arxiv}


def conflicting_doi(a, b):
    da, db = doi_id(a.get("doi", "")), doi_id(b.get("doi", ""))
    return bool(da and db and da != db and not da.startswith("10.48550/arxiv.") and not db.startswith("10.48550/arxiv."))


def deduplicate(records):
    # Resolve exact identifiers globally before considering weaker title matches.
    # A later record may bridge two existing DOI/arXiv groups; first-match scans
    # leave that component split and can consequently produce duplicate paper IDs.
    ordered = sorted((r for r in records if r.get("title")), key=lambda r: (r["source"], r["source_id"]))
    record_ids = [identifiers(r) for r in ordered]
    titles = [norm(r["title"]) for r in ordered]
    authors = [{name for a in r.get("authors", []) if (name := norm(a))} for r in ordered]
    parents = list(range(len(ordered)))
    publication_dois = [{d for d in ids if d.startswith("doi:") and not d.startswith("doi:10.48550/arxiv.")}
                        for ids in record_ids]
    decisions = []

    def find(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def merge(left, right, reason):
        a, b = find(left), find(right)
        if a == b:
            return
        first, second = sorted((a, b))
        parents[second] = first
        publication_dois[first].update(publication_dois[second])
        decisions.append({"record": ordered[right]["source_id"],
                          "merged_with": ordered[left]["source_id"], "reason": reason})

    by_identifier = {}
    for index, ids in enumerate(record_ids):
        for identity in sorted(ids):
            if identity in by_identifier:
                merge(by_identifier[identity], index, "exact_identifier")
            else:
                by_identifier[identity] = index

    by_title = {}
    for index, record in enumerate(ordered):
        for other in by_title.get(titles[index], ()):
            a, b = find(other), find(index)
            if a == b or not authors[index] & authors[other]:
                continue
            year, other_year = record.get("year"), ordered[other].get("year")
            if not year or not other_year or abs(year - other_year) > 2:
                continue
            # Missing DOI must not bridge two conflicting publication identities.
            if publication_dois[a] and publication_dois[b] and len(publication_dois[a] | publication_dois[b]) > 1:
                continue
            merge(other, index, "exact_title_author_year")
        by_title.setdefault(titles[index], []).append(index)

    grouped = {}
    for index, record in enumerate(ordered):
        grouped.setdefault(find(index), []).append(record)
    groups = list(grouped.values())
    papers = []
    for group in groups:
        primary = max(group, key=lambda r: (len(r.get("abstract", "")), bool(r.get("doi"))))
        all_ids = sorted(set().union(*(identifiers(r) for r in group)))
        identity = next((key for key in all_ids if key.startswith("arxiv:")), None) or next((key for key in all_ids if key.startswith("doi:")), None)
        if identity is None:
            names = sorted({name for author in primary.get("authors", []) if (name := norm(author))})
            identity = norm(primary["title"]) + "|" + "|".join(names) + "|" + str(primary.get("year") or "")
            # Without authors/year there is insufficient evidence to merge;
            # equally titled records must still receive distinct feedback IDs.
            if not names or not primary.get("year"):
                identity += "|" + group[0]["source"] + "|" + group[0]["source_id"]
        paper = {**primary, "id": "P" + hashlib.sha256(identity.encode()).hexdigest()[:12],
                 "sources": sorted({r["source"] for r in group}), "records": group,
                 "identifiers": all_ids, "evidence_level": "abstract" if primary.get("abstract") else "metadata_only"}
        for field in ("doi", "arxiv_id", "pdf_url", "venue"):
            if not paper.get(field):
                paper[field] = next((r.get(field) for r in group if r.get(field)), "")
        paper["field_conflicts"] = {field: sorted({str(r[field]) for r in group if r.get(field)})
                                    for field in ("year", "doi", "venue") if len({str(r[field]) for r in group if r.get(field)}) > 1}
        papers.append(paper)
    return papers, decisions, _possible_versions(papers)


def _possible_versions(papers):
    # Similar-title checks only matter when authors overlap. Build those pairs
    # from an inverted author index instead of running SequenceMatcher for n² pairs.
    paper_titles = [norm(p["title"]) for p in papers]
    paper_authors = [{name for author in p.get("authors", []) if (name := norm(author))} for p in papers]
    by_author = {}
    for index, names in enumerate(paper_authors):
        for name in names:
            by_author.setdefault(name, []).append(index)
    possible_versions = []
    for index, a in enumerate(papers):
        candidates = {other for name in paper_authors[index] for other in by_author[name] if other > index}
        for other in sorted(candidates):
            b = papers[other]
            matcher = difflib.SequenceMatcher(None, paper_titles[index], paper_titles[other])
            if matcher.real_quick_ratio() < .9 or matcher.quick_ratio() < .9:
                continue
            similarity = matcher.ratio()
            if similarity >= .9:
                possible_versions.append({"a": a["id"], "b": b["id"], "title_similarity": round(similarity, 4),
                                          "status": "possible_version_or_duplicate_needs_confirmation"})
    return possible_versions


def rank(papers, query, feedback=None):
    query_terms = tokens(query)
    docs = [tokens(p["title"] + " " + p.get("abstract", "")) for p in papers]
    frequency = Counter(t for doc in docs for t in doc)
    lengths = [sum(d.values()) for d in docs]
    average_length = sum(lengths) / max(1, len(docs))
    idfs = {term: math.log(1 + (len(docs) - frequency[term] + .5) / (frequency[term] + .5))
            for term in query_terms}
    feedback = feedback or {}
    result = []
    for paper, words, doc_length in zip(papers, docs, lengths):
        title_words = tokens(paper["title"])
        length = max(1, doc_length)
        score = 0.0
        for term in query_terms:
            tf = words[term] + 3 * title_words[term]
            if tf:
                score += idfs[term] * tf * 2.2 / (tf + 1.2 * (.25 + .75 * length / max(1, average_length)))
        decision = feedback.get(paper["id"])
        if decision == "exclude":
            score = -1
        result.append({**paper, "lexical_score": round(score, 6), "feedback": decision,
                       "screening": "excluded_by_user" if decision == "exclude" else "candidate"})
    return sorted(result, key=lambda p: (p["feedback"] == "include", p["lexical_score"]), reverse=True)


def coverage(papers, topics):
    words_by_paper = [(paper["id"], tokens(paper["title"] + " " + paper.get("abstract", ""))) for paper in papers]
    results = []
    for topic in topics:
        terms = tokens(topic["query"])
        matched = []
        for paper_id, words in words_by_paper:
            overlap = sum(t in words for t in terms) / max(1, len(terms))
            if overlap >= .4:
                matched.append(paper_id)
        results.append({**topic, "paper_ids": matched, "covered": bool(matched),
                        "measure": "lexical overlap >= 0.4; not a completeness guarantee"})
    return results
