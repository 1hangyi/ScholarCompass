"""Loopback demo application. Inference jobs are serialized; source calls have separate queues."""
import argparse
from datetime import datetime
import errno
import io
import json
from pathlib import Path
import re
import sys
import threading
import time
import uuid
import zipfile
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from agents import http_backend
from research import Research, write_json
from sources import SourceClient, NAMES

ROOT = Path(__file__).resolve().parent


def serve(args, backend=None, on_ready=None, client_factory=None):
    jobs = ROOT / "runs/web"
    jobs.mkdir(parents=True, exist_ok=True)
    active, mutex = {"id": None, "experiment": False}, threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def send(self, value, code=200, kind="application/json; charset=utf-8"):
            body = json.dumps(value, ensure_ascii=False).encode() if isinstance(value, (dict, list)) else value
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def folder(self, key):
            if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key) or not (jobs / key).is_dir():
                raise ValueError("Unknown task")
            return jobs / key

        def do_GET(self):
            url = urlparse(self.path)
            try:
                if url.path == "/":
                    return self.send((ROOT / "ui.html").read_bytes(), kind="text/html; charset=utf-8")
                assets = {"/static/compass.svg": ("compass.svg", "image/svg+xml"),
                          "/static/styles.css": ("styles.css", "text/css; charset=utf-8"),
                          "/static/app.js": ("app.js", "text/javascript; charset=utf-8")}
                if url.path in assets:
                    filename, content_type = assets[url.path]
                    return self.send((ROOT / "static" / filename).read_bytes(), kind=content_type)
                if url.path == "/api/config":
                    recent = []
                    for directory in sorted(jobs.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
                        state_path = directory / "state.json"
                        if re.fullmatch("[0-9a-f]{32}", directory.name) and state_path.exists():
                            state = json.loads(state_path.read_text(encoding="utf-8"))
                            recent.append({"id": directory.name, "question": state.get("question", ""),
                                           "status": state.get("status", ""), "saved_at": state_path.stat().st_mtime,
                                           "historical": (directory / "imported_history.json").is_file()})
                        if len(recent) >= 8:
                            break
                    return self.send({"model": getattr(args, "model", "Qwen3-8B") if backend else "none", "mode": "local_llm" if backend else "retrieval_only",
                                      "model_configured": backend is not None,
                                      "capabilities": {"planning": backend is not None, "semantic_screening": backend is not None,
                                                       "semantic_audit": backend is not None, "synthesis": backend is not None,
                                                       "feedback_learning": True},
                                      "sources": NAMES, "active_run": active["id"], "model_busy": active["experiment"],
                                      "year": datetime.now().year, "recent_runs": recent})
                folder = self.folder(parse_qs(url.query).get("id", [""])[0])
                if url.path == "/api/status":
                    data = {"active": active["id"] == folder.name}
                    for name in ("state", "plan", "events", "papers", "selected", "cards", "coverage", "possible_versions", "semantic_audit", "source_requests", "coordinator_decisions", "feedback_policy", "synthesis", "refresh_provenance", "imported_history"):
                        path = folder / (name + ".json")
                        if path.exists():
                            data[name] = json.loads(path.read_text(encoding="utf-8"))
                    report = folder / "report.md"
                    if report.exists():
                        data["report"] = report.read_text(encoding="utf-8")
                    return self.send(data)
                if url.path == "/api/download":
                    if active["id"] == folder.name:
                        return self.send({"error": "Please wait for completion"}, 409)
                    buffer = io.BytesIO()
                    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                        for path in folder.iterdir():
                            if path.is_file():
                                archive.write(path, path.name)
                    return self.send(buffer.getvalue(), kind="application/zip")
                self.send({"error": "Not found"}, 404)
            except (ValueError, TypeError) as exc:
                self.send({"error": str(exc)}, 400)

        def do_POST(self):
            expected = f"127.0.0.1:{args.port}"
            if self.headers.get("Host") != expected or self.headers.get("Origin", "") not in ("", "http://" + expected):
                return self.send({"error": "Use documented loopback URL"}, 403)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 32_000:
                    raise ValueError("Request limit 32KB")
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("Expected JSON object")
                if self.path == "/v1/chat/completions":
                    messages, max_tokens = data.get("messages"), data.get("max_tokens", 1000)
                    if not backend:
                        return self.send({"error": "Local model is not configured"}, 503)
                    if not isinstance(messages, list) or not 1 <= len(messages) <= 12 or any(
                        not isinstance(m, dict) or m.get("role") not in ("system", "user", "assistant") or
                        not isinstance(m.get("content"), str) for m in messages) or type(max_tokens) is not int or not 1 <= max_tokens <= 2048:
                        raise ValueError("Invalid local inference request")
                    with mutex:
                        if active["id"] or active["experiment"]:
                            return self.send({"error": "Local model busy; wait for completion"}, 409)
                        active["experiment"] = True
                    try:
                        content, usage = backend(messages, SimpleNamespace(max_tokens=max_tokens, timeout=120))
                        result = {"choices": [{"message": {"role": "assistant", "content": content}}],
                                  "usage": usage, "backend_metadata": getattr(backend, "metadata", {})}
                    except Exception as exc:
                        return self.send({"error": str(exc)}, 500)
                    finally:
                        with mutex:
                            active["experiment"] = False
                    return self.send(result)
                if self.path == "/api/feedback":
                    folder = self.folder(data.get("run_id"))
                    papers_path = folder / "papers.json"
                    papers = json.loads(papers_path.read_text(encoding="utf-8")) if papers_path.exists() else []
                    if data.get("paper_id") not in {p["id"] for p in papers} or data.get("decision") not in ("include", "exclude"):
                        raise ValueError("Choose a known paper and include/exclude decision")
                    note = data.get("note", "")
                    if not isinstance(note, str) or len(note) > 1000:
                        raise ValueError("Feedback note must be <=1000 characters")
                    run_state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
                    paper = next(p for p in papers if p["id"] == data["paper_id"])
                    with mutex:
                        feedback_path = ROOT / "feedback/decisions.json"
                        feedback_path.parent.mkdir(exist_ok=True)
                        previous = json.loads(feedback_path.read_text(encoding="utf-8")) if feedback_path.exists() else {"version": 0, "decisions": {}, "history": []}
                        previous["version"] += 1
                        previous["decisions"][data["paper_id"]] = data["decision"]
                        previous["history"].append({"version": previous["version"], "run_id": data["run_id"],
                            "paper_id": data["paper_id"], "decision": data["decision"], "note": note, "time": time.time(),
                            "question": run_state.get("question", ""),
                            "paper_snapshot": {field: paper.get(field, "") for field in ("id", "title", "abstract")}})
                        write_json(feedback_path, previous)
                    return self.send({"version": previous["version"], "effect": "next_run"})
                if self.path != "/api/run":
                    return self.send({"error": "Not found"}, 404)
                question = data.get("question", "")
                y1, y2 = int(data.get("year_from", 2020)), int(data.get("year_to", datetime.now().year))
                top_k, rounds = int(data.get("top_k", 3)), int(data.get("rounds", 2))
                sources = data.get("sources", list(NAMES))
                mode = data.get("mode", "live")
                ranking_mode = data.get("ranking", "lexical")
                request_budget = data.get("request_budget")
                if request_budget is not None and (type(request_budget) is not int or not 1 <= request_budget <= 27):
                    raise ValueError("Request budget must be an integer from 1 to 27")
                if not isinstance(question, str) or not 1 <= len(question.strip()) <= 2000 or not 1900 <= y1 <= y2 <= datetime.now().year:
                    raise ValueError("Check the research question and year range")
                if not 1 <= top_k <= 10 or not 1 <= rounds <= 3 or not isinstance(sources, list) or not sources or any(s not in NAMES for s in sources) or mode not in ("live", "replay") or ranking_mode not in ("lexical", "qwen"):
                    raise ValueError("Invalid budget or source selection")
                if ranking_mode == "qwen" and backend is None:
                    raise ValueError("Semantic reranking requires a configured model backend")
                with mutex:
                    if active["id"] or active["experiment"]:
                        return self.send({"error": "Another job is running; wait for completion"}, 409)
                    key = uuid.uuid4().hex
                    client = client_factory(mode) if client_factory else SourceClient(ROOT / "cache", mode)
                    job = Research(jobs / key, client, backend, top_k, rounds, sources, ROOT / "feedback/decisions.json",
                                   ranking_mode=ranking_mode, request_budget=request_budget)
                    active["id"] = key
                def worker():
                    try:
                        job.run(question, y1, y2)
                    except Exception:
                        pass  # Research writes failed state and traceback.
                    finally:
                        with mutex:
                            active["id"] = None
                threading.Thread(target=worker, daemon=True).start()
                self.send({"id": key}, 202)
            except (ValueError, TypeError, KeyError) as exc:
                self.send({"error": str(exc)}, 400)

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    args.port = server.server_address[1]
    if on_ready:
        on_ready(server)
    print(f"ScholarCompass http://127.0.0.1:{args.port} | " + ("local Qwen" if backend else "retrieval only"), flush=True)
    print(f"新任务交互入口：http://127.0.0.1:{args.port}/?new=1", flush=True)
    print("运行模式：模型调研，按角色执行规划、筛选、阅读、审计与综合。" if backend else
          "运行模式：仅检索与摘要摘录；完整智能体需指定 --model-path 或 --base-url。", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8877)
    parser.add_argument("--model-path")
    parser.add_argument("--base-url")
    parser.add_argument("--model", default="Qwen3-8B")
    args = parser.parse_args()
    backend = None
    if args.model_path:
        from local_backend import TransformersBackend
        backend = TransformersBackend(args.model_path)
    elif args.base_url:
        backend = http_backend(args.base_url, args.model)
    try:
        serve(args, backend)
    except OSError as exc:
        if exc.errno not in (errno.EADDRINUSE, 10048):
            raise
        print(f"端口 {args.port} 已被占用。若已启动本项目，请直接在浏览器打开：\n"
              f"http://127.0.0.1:{args.port}/?new=1\n"
              "无需重复启动。若需另开服务，请用 --port 指定其他空闲端口，例如：\n"
              "python web.py --port 8878", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
