"""Build a reviewable GitHub source bundle using an explicit file allowlist."""
import argparse
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(ROOT.parent / "ScholarCompass-GitHub.zip"))
    args = parser.parse_args()
    files = []
    root_names = (".gitignore", "README.md", "DESIGN.md", "DEPLOYMENT.md", "TEST_REPORT.md", "EXPERIMENTS.md",
                  "BENCHMARKS.md", "SHARING.md", "requirements-local.txt", "agents.py", "catalog.py", "sources.py",
                  "research.py", "ranking.py", "web.py", "local_backend.py", "import_run.py", "ui.html")
    files.extend((ROOT / name, name) for name in root_names)
    for directory, pattern in (("static", "*"), ("benchmarks", "*.py"), ("tests", "*.py"),
                                ("results/retrieval_evaluation_20261202", "*")):
        files.extend((p, p.relative_to(ROOT).as_posix()) for p in (ROOT / directory).glob(pattern) if p.is_file())
    for name in ("refresh_evidence.py", "package_share.py"):
        files.append((ROOT / "tools" / name, "tools/" + name))
    # Finished examples are explicit historical artifacts, not a dump of the private runs directory.
    for name in ("finance_evidence_v3", "codegen_evidence_v3"):
        folder = ROOT / "runs" / name
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        if not state["status"].startswith("completed"):
            raise ValueError("Only completed examples may be packaged")
        for filename in ("state.json", "cards.json", "selected.json", "papers.json", "coverage.json", "synthesis.json",
                         "plan.json", "report.md", "semantic_audit.json", "source_requests.json", "refresh_provenance.json",
                         "papers.csv", "comparison.csv", "references.bib"):
            path = folder / filename
            if path.is_file():
                files.append((path, f"examples/{name}/{filename}"))
    missing = [str(p) for p, _ in files if not p.is_file()]
    if missing:
        raise ValueError("Missing required files: " + str(missing))
    with zipfile.ZipFile(args.output, "w", zipfile.ZIP_DEFLATED) as archive:
        for source, destination in files:
            archive.write(source, destination)
        archive.writestr("SHARE_MANIFEST.json", json.dumps({"purpose": "source, evaluation tables and frozen completed examples",
            "file_count": len(files), "excluded": ["model weights", "downloaded benchmark inputs/qrels", "cache", "private keys",
            "full runs", "feedback", "lab-only connection/deployment scripts"],
            "historical_examples": "Reader/auditor/synthesizer regenerated from a frozen historical selection; not fresh searches"}, indent=2))
    print(json.dumps({"output": str(Path(args.output).resolve()), "files": len(files) + 1,
                      "bytes": Path(args.output).stat().st_size}, ensure_ascii=False))


if __name__ == "__main__":
    main()
