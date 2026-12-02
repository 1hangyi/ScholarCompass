"""Three official metadata adapters with rate limiting, audit trails and disk cache."""
import hashlib
import html
import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

NAMES = ("arxiv", "openalex", "crossref")
LOCKS = {name: threading.Lock() for name in NAMES}
LAST = {name: 0.0 for name in NAMES}


def clean(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", value or ""))).strip()


def inverted_abstract(index):
    positions = {}
    for word, indices in (index or {}).items():
        for position in indices:
            if isinstance(position, int) and 0 <= position < 10000:
                positions[position] = word
    return " ".join(positions[p] for p in sorted(positions))


def base_record(source, source_id, title, **values):
    return {"source": source, "source_id": str(source_id), "title": clean(title),
            "authors": [], "year": None, "doi": "", "arxiv_id": "", "abstract": "",
            "url": "", "pdf_url": "", "venue": "", "citations": None, **values}


def parse_arxiv(body):
    ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(body)
    records = []
    for entry in root.findall("a:entry", ns):
        link = entry.findtext("a:id", default="", namespaces=ns)
        if "/abs/" not in link:
            continue
        records.append(base_record("arxiv", link, entry.findtext("a:title", default="", namespaces=ns),
            authors=[clean(a.findtext("a:name", default="", namespaces=ns)) for a in entry.findall("a:author", ns)],
            year=int(entry.findtext("a:published", namespaces=ns)[:4]),
            arxiv_id=link.split("/abs/")[-1], abstract=clean(entry.findtext("a:summary", default="", namespaces=ns)),
            doi=entry.findtext("x:doi", default="", namespaces=ns), url=link,
            pdf_url=next((e.attrib.get("href", "") for e in entry.findall("a:link", ns) if e.attrib.get("title") == "pdf"), ""),
            venue=clean(entry.findtext("x:journal_ref", default="", namespaces=ns))))
    return records


def parse_openalex(body):
    records = []
    for item in json.loads(body).get("results", []):
        primary = item.get("primary_location") or {}
        oa = item.get("best_oa_location") or {}
        records.append(base_record("openalex", item["id"], item.get("title", ""),
            authors=[a.get("author", {}).get("display_name", "") for a in item.get("authorships", [])],
            year=item.get("publication_year"), doi=item.get("doi") or "",
            abstract=clean(inverted_abstract(item.get("abstract_inverted_index"))),
            url=primary.get("landing_page_url") or item.get("doi") or item["id"],
            pdf_url=oa.get("pdf_url") or "", venue=(primary.get("source") or {}).get("display_name", ""),
            citations=item.get("cited_by_count")))
    return records


def parse_crossref(body):
    records = []
    for item in json.loads(body).get("message", {}).get("items", []):
        dates = item.get("published", item.get("issued", {})).get("date-parts", [[]])
        records.append(base_record("crossref", item["DOI"], " ".join(item.get("title", [])),
            authors=[clean(a.get("given", "") + " " + a.get("family", "")) for a in item.get("author", [])],
            year=dates[0][0] if dates and dates[0] else None, doi=item["DOI"],
            abstract=clean(item.get("abstract", "")), url=item.get("URL", ""),
            venue=" ".join(item.get("container-title", [])), citations=item.get("is-referenced-by-count")))
    return records


PARSERS = {"arxiv": parse_arxiv, "openalex": parse_openalex, "crossref": parse_crossref}


def request_spec(source, query, count, year_from, year_to):
    if source == "arxiv":
        words = re.findall(r"[\w-]+", query, re.UNICODE)[:18]
        expression = " AND ".join("all:" + word for word in words)
        expression += f" AND submittedDate:[{year_from}01010000 TO {year_to}12312359]"
        return "https://export.arxiv.org/api/query?" + urlencode({"search_query": expression,
                "start": 0, "max_results": count, "sortBy": "relevance"})
    if source == "openalex":
        return "https://api.openalex.org/works?" + urlencode({"search": query, "per-page": count,
                "filter": f"from_publication_date:{year_from}-01-01,to_publication_date:{year_to}-12-31"})
    if source == "crossref":
        return "https://api.crossref.org/works?" + urlencode({"query.bibliographic": query, "rows": count,
                "filter": f"from-pub-date:{year_from}-01-01,until-pub-date:{year_to}-12-31"})
    raise ValueError("Unsupported source")


class SourceClient:
    def __init__(self, cache="cache", mode="live", timeout=15, ttl=86400, fetch=None):
        if mode not in ("live", "replay"):
            raise ValueError("mode must be live or replay")
        self.cache = Path(cache)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.mode, self.timeout, self.ttl, self.fetch = mode, timeout, ttl, fetch

    def search(self, source, query, count=8, year_from=2020, year_to=2026):
        url = request_spec(source, query, count, year_from, year_to)
        key = hashlib.sha256(url.encode()).hexdigest()
        path = self.cache / f"{source}_{key}.json"
        trace = {"source": source, "query": query, "url": url, "cache_key": key, "mode": self.mode}
        start = time.monotonic()
        try:
            cached = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
            if cached and (self.mode == "replay" or time.time() - cached["fetched_at"] <= self.ttl):
                if hashlib.sha256(cached["body"].encode()).hexdigest() != cached["sha256"]:
                    raise ValueError("Cache integrity check failed")
                body = cached["body"]
                trace.update(origin="cache", fetched_at=cached["fetched_at"], response_sha256=cached["sha256"])
            else:
                if self.mode == "replay":
                    raise RuntimeError("Replay cache missing; network was not called")
                headers = {"User-Agent": "ScholarCompass/0.1 (course research prototype)", "Accept": "*/*"}
                if source == "openalex" and os.getenv("OPENALEX_API_KEY"):
                    headers["Authorization"] = "Bearer " + os.environ["OPENALEX_API_KEY"]
                with LOCKS[source]:
                    interval = 3.1 if source == "arxiv" else 1.1
                    delay = LAST[source] + interval - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)
                    LAST[source] = time.monotonic()
                    if self.fetch:
                        body = self.fetch(url, headers)
                    else:
                        with urlopen(Request(url, headers=headers), timeout=self.timeout) as response:
                            body = response.read(8 * 1024**2 + 1)
                        if len(body) > 8 * 1024**2:
                            raise ValueError("API response exceeds 8MiB")
                        body = body.decode("utf-8")
                # Parse first: never cache an HTML error page as a valid API response.
                PARSERS[source](body)
                cached = {"url": url, "body": body, "fetched_at": time.time(),
                          "sha256": hashlib.sha256(body.encode()).hexdigest()}
                temporary = path.with_suffix(".tmp")
                temporary.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
                temporary.replace(path)
                trace.update(origin="network", fetched_at=cached["fetched_at"], response_sha256=cached["sha256"])
            records = PARSERS[source](body)
            trace.update(status="ok", count=len(records))
            return records, {**trace, "seconds": time.monotonic() - start}
        except Exception as exc:
            # Preserve partial source failures. No TLS bypass or synthetic fallback.
            trace.update(status="error", count=0, error=str(exc), seconds=time.monotonic() - start)
            if isinstance(exc, HTTPError):
                trace["http_status"] = exc.code
                trace["retry_after"] = exc.headers.get("Retry-After")
            return [], trace
