"""Download a pinned BIRCO release and convert inert builtin pickle data to JSON."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import pickle
from urllib.request import Request, urlopen

REVISION = "84b2b05c862cff6f6a80c06a6a11e6a7cd12e838"
BASE = f"https://raw.githubusercontent.com/BIRCO-benchmark/BIRCO_dataset/{REVISION}/"


class BuiltinsOnly(pickle.Unpickler):
    def find_class(self, module, name):
        raise pickle.UnpicklingError(f"Executable pickle globals are forbidden: {module}.{name}")


def prepare(output):
    output = Path(output)
    raw = output / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    manifest = {"repository": "https://github.com/BIRCO-benchmark/BIRCO_dataset", "commit": REVISION,
                "downloaded_at": datetime.now(timezone.utc).isoformat(), "files": {}, "splits": {}}
    for name in ("dataset_license.md", "datasets/readme.md", "evaluation/util.py",
                 "datasets/doris-mae/dev_set.pickle", "datasets/doris-mae/test_set.pickle"):
        target = raw / name.replace("/", "__")
        if not target.exists():
            with urlopen(Request(BASE + name, headers={"User-Agent": "ScholarCompass-course/1.0"}), timeout=90) as response:
                body = response.read(64 * 1024**2 + 1)
            if len(body) > 64 * 1024**2:
                raise ValueError("File exceeds download budget")
            target.write_bytes(body)
        body = target.read_bytes()
        manifest["files"][name] = {"url": BASE + name, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        if not name.endswith(".pickle"):
            continue
        data = BuiltinsOnly(io.BytesIO(body)).load()
        assert isinstance(data, dict) and set(("corpus", "query", "qrel")) <= set(data)
        corpus = {str(k): v for k, v in data["corpus"].items()}
        queries = {str(k): v for k, v in data["query"].items()}
        qrels = {str(q): {str(d): float(v) for d, v in rows.items()} for q, rows in data["qrel"].items()}
        assert all(isinstance(v, str) for v in (*corpus.values(), *queries.values()))
        assert set(queries) == set(qrels) and all(set(rows) <= set(corpus) for rows in qrels.values())
        split = "dev" if "dev_set" in name else "test"
        # Inference sees candidate membership, never relevance grades. Evaluator opens grades separately.
        inputs = {"commit": REVISION, "split": split, "corpus": corpus, "queries": queries,
                  "candidates": {q: list(rows) for q, rows in qrels.items()}}
        for filename, value in ((f"{split}_inputs.json", inputs), (f"{split}_qrels.json", qrels)):
            (output / filename).write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        counts = [len(rows) for rows in qrels.values()]
        manifest["splits"][split] = {"queries": len(queries), "corpus": len(corpus),
            "pool_min": min(counts), "pool_max": max(counts), "pool_mean": sum(counts) / len(counts),
            "grade_distribution": dict(Counter(v for rows in qrels.values() for v in rows.values()))}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: {a: b for a, b in v.items() if a != "grade_distribution"}
                      for k, v in manifest["splits"].items()}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="data/benchmarks/doris_mae")
    prepare(parser.parse_args().output)
