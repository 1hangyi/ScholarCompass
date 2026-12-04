"""Build and verify a reproducible source bundle without private runtime files."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def collect_files(root=ROOT):
    """Read the allowlist first, failing before any output is created."""
    root = Path(root).resolve()
    paths = {}
    root_names = (".gitignore", "README.md", "DESIGN.md", "DEPLOYMENT.md", "TEST_REPORT.md", "EXPERIMENTS.md",
                  "BENCHMARKS.md", "QUICKSTART.md", "requirements-local.txt", "agents.py", "catalog.py", "sources.py",
                  "research.py", "ranking.py", "coordinator.py", "feedback_learning.py", "web.py",
                  "local_backend.py", "import_run.py", "ui.html")
    paths.update((name, root / name) for name in root_names)
    for directory, pattern in (("static", "*"), ("benchmarks", "*.py"),
                               ("tests", "*.py"), ("tests", "*.js"), ("tools", "*.py")):
        for path in (root / directory).glob(pattern):
            if path.is_file():
                paths[path.relative_to(root).as_posix()] = path
    for directory in ("retrieval_evaluation_20261202", "retrieval_review_20261203", "optimization_20261203"):
        for path in (root / "results" / directory).rglob("*"):
            if path.is_file() and path.suffix in {".json", ".csv", ".md", ".png", ".pdf"}:
                paths[path.relative_to(root).as_posix()] = path
    # Finished examples are explicit historical artifacts, not a dump of the private runs directory.
    for name in ("finance_evidence_v3", "codegen_evidence_v3"):
        folder = root / "examples" / name
        if not folder.exists():  # Compatibility with the original experiment checkout.
            folder = root / "runs" / name
        state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
        if not str(state.get("status", "")).startswith("completed"):
            raise ValueError("Only completed examples may be packaged")
        for filename in ("state.json", "cards.json", "selected.json", "papers.json", "coverage.json", "synthesis.json",
                         "plan.json", "report.md", "semantic_audit.json", "source_requests.json", "refresh_provenance.json",
                         "papers.csv", "comparison.csv", "references.bib"):
            path = folder / filename
            paths[f"examples/{name}/{filename}"] = path
    files = {}
    for name, path in sorted(paths.items()):
        if not path.is_file():
            raise ValueError(f"Missing required file: {path}")
        if not path.resolve().is_relative_to(root) or any(
                p.is_symlink() for p in (path, *path.parents) if p != root):
            raise ValueError(f"Symlinks are not allowed in source bundles: {path}")
        files[name] = path.read_bytes()
    return files


def build_archive(output, root=ROOT):
    output = Path(output).absolute()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite: {output}")
    files = collect_files(root)
    manifest = {
        "format_version": 2,
        "purpose": "source, evaluation tables and frozen completed examples",
        "file_count": len(files),
        "files": {name: {"sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)}
                  for name, body in sorted(files.items())},
        "excluded": ["model weights", "downloaded benchmark inputs/qrels", "cache", "private keys",
                     "full runs", "feedback", "machine-specific connection settings"],
        "historical_examples": "Regenerated from frozen historical selections; not fresh searches",
    }
    files["SHARE_MANIFEST.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    # Fixed timestamps, ordering and permissions give identical bytes for identical inputs.
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".zip.tmp", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name, body in sorted(files.items()):
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, body, compresslevel=9)
        verify_archive(temporary)
        # Atomically publish without replacing an existing or concurrently created output.
        os.link(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)
    return {"output": str(output), "files": len(files), "bytes": output.stat().st_size,
            "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}


def verify_archive(path):
    """Check membership and payload digests without extracting the archive."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names):
            raise ValueError("Duplicate archive entries")
        for name in names:
            if "\\" in name or name.startswith("/") or ".." in name.split("/"):
                raise ValueError(f"Unsafe archive entry: {name}")
        manifest = json.loads(archive.read("SHARE_MANIFEST.json"))
        expected = manifest.get("files", {})
        if manifest.get("format_version") != 2 or not expected:
            raise ValueError("Expected a version 2 checksum manifest")
        if set(names) != set(expected) | {"SHARE_MANIFEST.json"} or manifest["file_count"] != len(expected):
            raise ValueError("Archive membership does not match manifest")
        for name, record in expected.items():
            body = archive.read(name)
            if len(body) != record["bytes"] or hashlib.sha256(body).hexdigest() != record["sha256"]:
                raise ValueError(f"Checksum mismatch: {name}")
    return {"verified": str(Path(path).resolve()), "files": len(names)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT.parent / "ScholarCompass-GitHub.zip")
    parser.add_argument("--verify", type=Path, help="Verify an existing bundle instead of building one")
    args = parser.parse_args()
    result = verify_archive(args.verify) if args.verify else build_archive(args.output)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
