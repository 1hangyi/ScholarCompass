"""Validate exported evidence and rebuild reports without a model or benchmark download."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import shutil
import statistics
import tempfile

from benchmarks.compare import paired_ci

METHODS = ("tfidf", "bm25", "qwen")
NAMES = {"tfidf": "TF-IDF", "bm25": "应用 BM25 式排序", "qwen": "BM25 + Qwen3-8B 重排"}
METRICS = ("ndcg@10", "p@5", "p@10", "recall@5", "recall@10", "seconds")
EVIDENCE_FILES = tuple(f"{m}_{f}" for m in METHODS for f in ("protocol.json", "per_query.csv", "summary.json")) + (
    "ranking_comparison.json", "ranking_comparison.csv", "source_speed_summary.json", "source_speed_trials.csv",
    "dataset_manifest.json", "dataset_license.md", "qwen_resources.json")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def check_equal(actual, expected, label):
    """Compare recomputed values with frozen evidence, allowing rounding noise only."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            raise ValueError(f"{label}: expected an object")
        for key, value in expected.items():
            if key not in actual:
                raise ValueError(f"{label}: missing {key}")
            check_equal(actual[key], value, f"{label}.{key}")
    elif isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            raise ValueError(f"{label}: list length differs")
        for i, value in enumerate(expected):
            check_equal(actual[i], value, f"{label}[{i}]")
    elif isinstance(expected, (float, int)) and not isinstance(expected, bool):
        if isinstance(actual, bool) or not isinstance(actual, (float, int)) or not math.isfinite(actual) or not math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-12):
            raise ValueError(f"{label}: stored {actual!r}, recomputed {expected!r}")
    elif actual != expected:
        raise ValueError(f"{label}: stored {actual!r}, expected {expected!r}")


def finite(value, label, nullable=False):
    if nullable and value == "":
        return None
    try:
        number = float(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{label}: invalid number {value!r}") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label}: nonfinite number")
    return number


def validate_evidence(source):
    """Recompute table aggregation and paired statistics; never imply raw rankings were rerun."""
    source = Path(source)
    missing = [name for name in EVIDENCE_FILES if not (source / name).is_file()]
    if missing:
        raise ValueError("Missing evidence files: " + ", ".join(missing))
    per_query, protocols, summaries, rows = {}, {}, {}, []
    for method in METHODS:
        protocol = protocols[method] = read_json(source / f"{method}_protocol.json")
        summary = summaries[method] = read_json(source / f"{method}_summary.json")
        values = {}
        for row in read_csv(source / f"{method}_per_query.csv"):
            qid = row["qid"]
            if not qid or qid in values:
                raise ValueError(f"{method}: empty or duplicate query ID {qid!r}")
            values[qid] = {k: finite(row[k], f"{method}.{qid}.{k}", nullable=k.startswith("recall"))
                           for k in (*METRICS, "positives", "pool")}
            v = values[qid]
            if v["seconds"] < 0 or v["pool"] <= 0 or v["positives"] < 0 or v["positives"] > v["pool"] or not v["pool"].is_integer() or not v["positives"].is_integer():
                raise ValueError(f"{method}.{qid}: invalid time or candidate counts")
            for key in METRICS[:-1]:
                if v[key] is not None and not 0 <= v[key] <= 1:
                    raise ValueError(f"{method}.{qid}.{key}: metric outside [0, 1]")
            for key in ("recall@5", "recall@10"):
                if (v[key] is None) != (v["positives"] == 0):
                    raise ValueError(f"{method}.{qid}: recall must be undefined exactly when there are no positives")
        if not values:
            raise ValueError(f"{method}: empty per-query table")
        if len(protocol["query_ids"]) != len(set(protocol["query_ids"])) or set(protocol["query_ids"]) != set(values):
            raise ValueError(f"{method}: protocol query IDs differ from per-query table")
        aggregate = {}
        for key in METRICS:
            valid = [r[key] for r in values.values() if r[key] is not None]
            aggregate[key] = {"mean": statistics.mean(valid) if valid else None, "valid_queries": len(valid)}
        check_equal(protocol, {"positive_threshold": 1, "ndcg_gain": "linear (BIRCO ndcg_normal)"}, f"{method}.protocol")
        check_equal(summary, {"method": method, "queries": len(values), "split": protocol["split"],
                             "positive_threshold": protocol["positive_threshold"], "ndcg_gain": "linear",
                             "full_split": protocol["full_split"], "metrics": aggregate}, f"{method}.summary")
        check_equal(protocol["method"], method, f"{method}.protocol.method")
        rows.append({"method": method, "queries": len(values), "full_split": protocol["full_split"],
                     **{k: v["mean"] for k, v in aggregate.items()}})
        per_query[method] = values
    if len({(p["inputs_sha256"], p["split"], p["dataset_commit"]) for p in protocols.values()}) != 1:
        raise ValueError("Methods must share identical input bytes, split and dataset commit")
    if len({s["qrels_sha256"] for s in summaries.values()}) != 1:
        raise ValueError("Methods must share identical qrels bytes")
    if len({p["full_split"] for p in protocols.values()}) != 1:
        raise ValueError("Methods must agree whether the complete split was evaluated")
    for method in METHODS[1:]:
        if set(per_query[method]) != set(per_query[METHODS[0]]):
            raise ValueError("Methods must share exactly the same query IDs")
        for qid, value in per_query[method].items():
            check_equal(value, {k: per_query[METHODS[0]][qid][k] for k in ("pool", "positives")}, f"{method}.{qid}")
    stored = read_json(source / "ranking_comparison.json")
    stored_rows = {r["method"]: r for r in stored["rows"]}
    if len(stored_rows) != len(stored["rows"]) or set(stored_rows) != set(METHODS):
        raise ValueError("Comparison must contain each method exactly once")
    csv_rows = read_csv(source / "ranking_comparison.csv")
    if len(csv_rows) != len(METHODS) or {r["method"] for r in csv_rows} != set(METHODS):
        raise ValueError("Comparison CSV must contain each method exactly once")
    for row in rows:
        method = row["method"]
        check_equal(stored_rows[method], row, f"comparison.{method}")
        csv_row = next(r for r in csv_rows if r["method"] == method)
        if csv_row["full_split"].lower() not in ("true", "false"):
            raise ValueError("Comparison CSV has invalid full_split")
        parsed = {k: finite(v, f"comparison.csv.{method}.{k}") if k not in ("method", "full_split") else v
                  for k, v in csv_row.items()}
        parsed["full_split"] = csv_row["full_split"].lower() == "true"
        check_equal(parsed, row, f"comparison.csv.{method}")
    pairs = {f"{base}_to_qwen": paired_ci(per_query[base], per_query["qwen"]) for base in ("bm25", "tfidf")}
    check_equal(stored["paired_ndcg_comparisons"], pairs, "paired_ndcg_comparisons")

    trials = [{k: finite(v, f"speed.{k}", nullable=k == "paired_candidate_jaccard") for k, v in r.items()}
              for r in read_csv(source / "source_speed_trials.csv")]
    seen = set()
    for trial in trials:
        identity = (trial["repeat"], trial["workers"])
        if identity in seen or trial["workers"] not in (1, 3) or trial["repeat"] < 1 or not trial["repeat"].is_integer():
            raise ValueError("Speed trials have duplicate/invalid repeat or worker IDs")
        seen.add(identity)
        ok, total = trial["requests_ok"], trial["requests_total"]
        if total <= 0 or not total.is_integer() or not ok.is_integer() or not 0 <= ok <= total or trial["seconds"] <= 0:
            raise ValueError("Speed trials contain invalid request counts or elapsed time")
        check_equal(trial, {"request_success_rate": ok / total, "all_requests_ok": int(ok == total)}, f"speed.{identity}")
    if not trials or {r["repeat"] for r in trials if r["workers"] == 1} != {r["repeat"] for r in trials if r["workers"] == 3}:
        raise ValueError("Speed trials must contain complete serial/parallel pairs")
    speed = {}
    for workers in (1, 3):
        values = [r for r in trials if r["workers"] == workers]
        speed[str(workers)] = {"trials": len(values), "seconds_mean": statistics.mean(r["seconds"] for r in values),
            "seconds_median": statistics.median(r["seconds"] for r in values),
            "request_success_rate": sum(r["requests_ok"] for r in values) / sum(r["requests_total"] for r in values),
            "all_requests_ok_rate": statistics.mean(r["all_requests_ok"] for r in values)}
    speed["stage_speedup_ratio"] = speed["1"]["seconds_mean"] / speed["3"]["seconds_mean"]
    check_equal(read_json(source / "source_speed_summary.json"), speed, "source_speed_summary")
    manifest = read_json(source / "dataset_manifest.json")
    check_equal(manifest["commit"], protocols["qwen"]["dataset_commit"], "dataset commit")
    resources = read_json(source / "qwen_resources.json")
    return {"rows": rows, "pairs": pairs, "per_query": per_query, "protocols": protocols,
            "summaries": summaries, "trials": trials, "speed": speed, "manifest": manifest, "resources": resources}


def report_text(evidence, generated_at):
    rows = {r["method"]: r for r in evidence["rows"]}
    qwen = rows["qwen"]
    protocol = evidence["protocols"]["qwen"]
    valid = evidence["summaries"]["qwen"]["metrics"]["recall@10"]["valid_queries"]
    lines = ["# ScholarCompass：历史实验复核与质量、延迟分析", "",
        f"重分析时间：{generated_at}。本报告从已导出的历史逐题指标和计时表离线生成，没有重新检索、运行排序模型或调用 GPU。",
        "", "## 1. 复核范围", "",
        f"{protocol['split']} 划分 {qwen['queries']} 题，数据提交 `{protocol['dataset_commit']}`。"
        "核对逐题均值、有效题数、查询与输入/标签哈希一致性、成对 bootstrap 区间和逐次网络计时汇总；生成文件另存，不覆盖原始证据。",
        "", "当前导出表不含原始候选排名、标签及完整模型调用日志，因此这里不能独立重算 nDCG 的逐题原值、核验标签隔离或复验模型事实正确性。",
        "", "## 2. 候选排序质量与代价", "",
        f"|方法|nDCG@10|P@5|P@10|Recall@10（{valid}题）|平均每题秒数|", "|---|---:|---:|---:|---:|---:|"]
    for method in METHODS:
        r = rows[method]
        lines.append(f"|{NAMES[method]}|{r['ndcg@10']:.4f}|{r['p@5']:.4f}|{r['p@10']:.4f}|{r['recall@10']:.4f}|{r['seconds']:.3f}|")
    lines += ["", f"nDCG 使用线性增益；相关性阈值为 {protocol['positive_threshold']}。"
              f"{qwen['queries'] - valid} 题没有阈值正例，Recall 未定义并从该指标均值中排除；其余排序指标保留所有题。",
              "", "![候选排序指标](ranking_quality.png)", ""]
    for base in ("bm25", "tfidf"):
        p = evidence["pairs"][f"{base}_to_qwen"]
        lo, hi = p["ci95_percentile"]
        gain = qwen["ndcg@10"] / rows[base]["ndcg@10"] - 1
        lines.append(f"- 相对{NAMES[base]}：nDCG 均值差 {p['delta_mean']:+.4f}，相对变化 {gain:+.2%}；"
                     f"成对 bootstrap 95%区间 [{lo:+.4f}, {hi:+.4f}]（10000次，seed=42）；"
                     f"胜/平/负 {p['wins']}/{p['ties']}/{p['losses']} 题。")
    losses = [(qid, value["ndcg@10"] - evidence["per_query"]["bm25"][qid]["ndcg@10"])
              for qid, value in evidence["per_query"]["qwen"].items()
              if value["ndcg@10"] < evidence["per_query"]["bm25"][qid]["ndcg@10"] - 1e-12]
    lines += ["", "平均提升不代表每题改善。对 BM25 的降分题：" + ("；".join(f"{qid}（{delta:+.6f}）" for qid, delta in losses) or "无") + "。",
        "", f"Qwen 每题平均 {qwen['seconds']:.3f} 秒，较 BM25 增加 {qwen['seconds']-rows['bm25']['seconds']:.3f} 秒；"
        f"同机历史均值比约 {qwen['seconds']/rows['bm25']['seconds']:.0f} 倍。该比值包括模型推理，不能解释为 CPU 排序实现变慢。"
        "耗时不含模型冷加载，也不是完整研究工作流耗时。",
        "", f"历史协议仅重排前 {protocol['shortlist']} 篇，每批 {protocol['batch_size']} 篇，尾部保持词法次序。"
        "对快速预览保留词法排序；用户愿意等待时可选择语义重排。当前实验不能证明自动决定何时重排的策略有效。",
        "", "## 3. 串行与并发检索", "",
        "|方式|试次数|平均秒数|中位秒数|请求成功率|全部来源成功比例|", "|---|---:|---:|---:|---:|---:|"]
    for workers, name in (("1", "串行"), ("3", "跨来源并发")):
        v = evidence["speed"][workers]
        lines.append(f"|{name}|{v['trials']}|{v['seconds_mean']:.3f}|{v['seconds_median']:.3f}|{v['request_success_rate']:.2%}|{v['all_requests_ok_rate']:.2%}|")
    lines += ["", f"历史均值比 {evidence['speed']['stage_speedup_ratio']:.2f} 倍。"
        "只有一个查询和少量成对试次，且失败请求计入耗时；不能据此推广固定加速倍数或成功率提升。"
        "导出表只有请求计数，具体错误来源和 HTTP 状态需要回看原始请求日志。",
        "", "![逐次网络检索耗时](source_latency.png)", "", "## 4. 证据边界与复现", "",
        "两份 v3 样例来自冻结论文选择的阅读、审计与综合回归，并非本次重新联网。"
        "完整句/段引用和工具位置校验已有实现；同一模型的支持判断仍可能漏错，不能视为人工支持关系正确率。",
        "", "本次重分析只确认已导出表的内部一致性。公开候选池排序收益不能推出开放网络召回、整个多角色架构收益或综述事实正确率。",
        "", "`evidence_validation.json` 保存输入文件 SHA256、校验范围和生成器哈希。原始协议和表格随本报告保留。"
        "无需模型及原始下载数据，运行（项目根目录）：", "", "```bash",
        "python -m benchmarks.publish_report --from-results results/retrieval_evaluation_20261202 --output results/review_new",
        "```", "", "绘图需要 matplotlib。目标目录必须不存在；输入不一致时拒绝发布。",
        "", "数据来源与许可见 `dataset_manifest.json`、`dataset_license.md`（BIRCO DORIS-MAE，CC BY-NC 4.0）。"]
    return "\n".join(lines) + "\n"


def make_figures(evidence, target):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    colors = ["#a9b8c8", "#617f9b", "#257b70"]
    rows = {r["method"]: r for r in evidence["rows"]}
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.4), layout="constrained")
    for ax, metric in zip(axes, ("ndcg@10", "p@5", "p@10")):
        bars = ax.bar(range(3), [rows[m][metric] for m in METHODS], color=colors, width=.65)
        ax.set_xticks(range(3), ["TF-IDF", "BM25 (app)", "BM25 + Qwen3-8B"], rotation=18, ha="right", fontsize=9)
        ax.set_ylim(0, 1)
        ax.set_title(metric.replace("ndcg", "nDCG").replace("p@", "P@"))
        ax.bar_label(bars, fmt="%.3f", padding=4, fontsize=10)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_axisbelow(True)
        ax.yaxis.grid(True, alpha=.18)
    fig.suptitle(f"DORIS-MAE historical evidence: {rows['qwen']['queries']} queries (linear nDCG)")
    for extension in ("png", "pdf"):
        fig.savefig(target / f"ranking_quality.{extension}", dpi=240)
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(6.5, 4.5), layout="constrained")
    for i, workers in enumerate((1, 3)):
        vals = [r["seconds"] for r in evidence["trials"] if r["workers"] == workers]
        offsets = [i + (j - (len(vals)-1)/2) * .08 for j in range(len(vals))]
        ax.scatter(offsets, vals, s=50, c=colors[i+1], zorder=3)
        ax.hlines(statistics.mean(vals), i-.22, i+.22, colors=colors[i+1], linewidth=3)
    ax.set_xticks([0, 1], ["Serial", "Parallel (3 sources)"])
    ax.set_ylim(bottom=0)
    ax.set_ylabel("Retrieval-stage wall time (seconds)")
    ax.set_title("Historical paired source trials\nDots = trials; line = mean; source errors retained", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_axisbelow(True)
    ax.yaxis.grid(True, alpha=.18)
    for extension in ("png", "pdf"):
        fig.savefig(target / f"source_latency.{extension}", dpi=240)
    plt.close(fig)


def publish_from_results(source, target, *, figures=True):
    source, target = Path(source), Path(target)
    if target.exists():
        raise FileExistsError(f"Output directory already exists: {target}")
    evidence = validate_evidence(source)
    generated_at = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    validation = {"kind": "offline_reanalysis_of_exported_historical_evidence", "generated_at": generated_at,
        "source_directory": str(source.resolve()), "source_sha256": {name: hashlib.sha256((source / name).read_bytes()).hexdigest() for name in EVIDENCE_FILES},
        "generator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "checks": ["per-query aggregation and valid counts", "query IDs and shared input/qrels hashes",
                   "comparison JSON/CSV", "paired bootstrap 10000 samples seed 42", "paired source trials and success counts"],
        "limits": ["No raw ranking or label recomputation", "No new model/network experiment", "No independent semantic correctness validation"],
        "paired_ndcg_comparisons_recomputed": evidence["pairs"], "source_speed_recomputed": evidence["speed"]}
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".report-", dir=target.parent) as tmp:
        stage = Path(tmp) / "result"
        stage.mkdir()
        for name in EVIDENCE_FILES:
            shutil.copy2(source / name, stage / name)
        (stage / "实验结果与分析.md").write_text(report_text(evidence, generated_at), encoding="utf-8")
        (stage / "evidence_validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if figures:
            make_figures(evidence, stage)
        stage.rename(target)
    return target


def export_original_runs(target):
    """Keep the original runs-based entry point while using the same validated publisher."""
    for source, name in (("runs/doris_comparison_v1/comparison.json", "ranking_comparison.json"),
                         ("runs/doris_comparison_v1/comparison.csv", "ranking_comparison.csv"),
                         ("runs/source_speed_v1/summary.json", "source_speed_summary.json"),
                         ("runs/source_speed_v1/trials.csv", "source_speed_trials.csv"),
                         ("data/benchmarks/doris_mae/manifest.json", "dataset_manifest.json"),
                         ("data/benchmarks/doris_mae/raw/dataset_license.md", "dataset_license.md")):
        shutil.copy2(source, target / name)
    for method, folder in (("tfidf", "doris_test_tfidf_server_v1"), ("bm25", "doris_test_bm25_server_v1"), ("qwen", "doris_test_qwen_v1")):
        for filename in ("protocol.json", "per_query.csv", "summary.json"):
            shutil.copy2(Path("runs") / folder / filename, target / f"{method}_{filename}")
    calls = [read_json(p) for p in Path("runs/doris_test_qwen_v1").glob("q_*/agent_*.json")]
    if not calls:
        raise ValueError("Original Qwen call logs are missing; use --from-results with exported evidence")
    resources = {"calls": len(calls), "format_repairs": sum(c["format_attempt"] > 0 for c in calls),
        "all_calls_ended_with_eos": all(c["usage"].get("ended_with_eos") for c in calls),
        "peak_allocated_gib": max(c["usage"].get("peak_allocated_bytes", 0) for c in calls) / 1024**3,
        "peak_reserved_gib": max(c["usage"].get("peak_reserved_bytes", 0) for c in calls) / 1024**3}
    (target / "qwen_resources.json").write_text(json.dumps(resources, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-results", type=Path, help="Rebuild from exported tables without runs/, model or network")
    parser.add_argument("--output", type=Path, required=True, help="A new output directory; existing evidence is never overwritten")
    args = parser.parse_args()
    if args.from_results:
        result = publish_from_results(args.from_results, args.output)
    else:
        with tempfile.TemporaryDirectory(prefix="scholar-report-input-") as tmp:
            export_original_runs(Path(tmp))
            result = publish_from_results(Path(tmp), args.output)
    print(str(result.resolve()))


if __name__ == "__main__":
    main()
