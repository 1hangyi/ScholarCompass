"""Expose a completed CLI run as clearly labeled historical results in the web UI."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import uuid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    source = args.run.resolve()
    state = json.loads((source / "state.json").read_text(encoding="utf-8"))
    if not state.get("status", "").startswith("completed"):
        raise ValueError("Only completed runs can be imported; failed/active runs are not demos")
    target = Path(__file__).resolve().parent / "runs/web" / uuid.uuid4().hex
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target)
    (target / "imported_history.json").write_text(json.dumps({"original_run": str(source),
        "imported_at": datetime.now(timezone.utc).isoformat(), "historical_result_not_a_live_execution": True}, indent=2), encoding="utf-8")
    print(target.name)


if __name__ == "__main__":
    main()
