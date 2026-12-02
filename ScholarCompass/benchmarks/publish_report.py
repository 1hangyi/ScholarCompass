"""Produce shareable tables, figures and an evidence-based experiment report."""
import argparse
import json
from pathlib import Path
import shutil


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="results/retrieval_evaluation_20261202")
    args = parser.parse_args()
    target = Path(args.output)
    target.mkdir(parents=True, exist_ok=False)
    comp = json.loads(Path("runs/doris_comparison_v1/comparison.json").read_text(encoding="utf-8"))
    speed = json.loads(Path("runs/source_speed_v1/summary.json").read_text(encoding="utf-8"))
    trials = json.loads(Path("runs/source_speed_v1/trials.json").read_text(encoding="utf-8"))
    calls = [json.loads(p.read_text(encoding="utf-8")) for p in Path("runs/doris_test_qwen_v1").glob("q_*/agent_*.json")]
    resources = {"calls": len(calls), "format_repairs": sum(c["format_attempt"] > 0 for c in calls),
                 "all_calls_ended_with_eos": all(c["usage"].get("ended_with_eos") for c in calls),
                 "peak_allocated_gib": max(c["usage"].get("peak_allocated_bytes", 0) for c in calls) / 1024**3,
                 "peak_reserved_gib": max(c["usage"].get("peak_reserved_bytes", 0) for c in calls) / 1024**3}
    (target / "qwen_resources.json").write_text(json.dumps(resources, indent=2), encoding="utf-8")
    names = {"tfidf": "TF-IDF", "bm25": "应用 BM25 式排序", "qwen": "BM25 + Qwen3-8B 重排"}
    for src, dest in (("runs/doris_comparison_v1/comparison.csv", "ranking_comparison.csv"),
                      ("runs/doris_comparison_v1/comparison.json", "ranking_comparison.json"),
                      ("runs/source_speed_v1/summary.json", "source_speed_summary.json"),
                      ("runs/source_speed_v1/trials.csv", "source_speed_trials.csv"),
                      ("data/benchmarks/doris_mae/manifest.json", "dataset_manifest.json"),
                      ("data/benchmarks/doris_mae/raw/dataset_license.md", "dataset_license.md")):
        shutil.copy2(src, target / dest)
    for method, folder in (("tfidf", "doris_test_tfidf_server_v1"), ("bm25", "doris_test_bm25_server_v1"), ("qwen", "doris_test_qwen_v1")):
        for filename in ("protocol.json", "per_query.csv", "summary.json"):
            shutil.copy2(Path("runs") / folder / filename, target / (method + "_" + filename))
    table = ["|方法|nDCG@10|P@5|P@10|Recall@10（56题）|平均每题秒数|", "|---|---:|---:|---:|---:|---:|"]
    for row in comp["rows"]:
        table.append(f"|{names[row['method']]}|{row['ndcg@10']:.4f}|{row['p@5']:.4f}|{row['p@10']:.4f}|{row['recall@10']:.4f}|{row['seconds']:.3f}|")
    pairs = []
    for key, value in comp["paired_ndcg_comparisons"].items():
        lo, hi = value["ci95_percentile"]
        status = "该区间包含零，提升尚不确定" if lo <= 0 <= hi else ("本测试集平均提升的区间高于零" if lo > 0 else "本测试集平均差值的区间低于零")
        pairs.append(f"- {key}：nDCG平均差值 {value['delta_mean']:+.4f}，成对bootstrap 95%区间 [{lo:+.4f}, {hi:+.4f}]；胜/平/负 {value['wins']}/{value['ties']}/{value['losses']} 题。{status}。")
    lines = ["# 多源论文检索与总结智能体：排序和并发实验", "", "日期：2026-12-02。真实运行结果；代码复现条件见项目 BENCHMARKS.md。", "",
        "## 1. 相关性排序", "", "采用 BIRCO DORIS-MAE test 全部60题，固定提交84b2b05c862cff6f6a80c06a6a11e6a7cd12e838。每题完整候选池100～138篇。开发集前3题只做流程试跑，随后固定提示词和参数。",
        "", *table, "", "nDCG使用官方线性增益。P@k沿用分数>=1的正例定义。4题无阈值正例，Recall仅对56题取均值；其余指标覆盖60题。时间为同一服务器每题排序墙钟耗时，Qwen模型已加载，冷启动不计入；不是整个智能体耗时。", "",
        "Qwen只重排BM25前20篇，每批3篇，尾部不变。同分保留词法次序；标签在保存完整排名之后读取。NF4双重量化、BF16、关闭思考、seed=42、greedy，使用既有本地权重，没有调用付费大模型API。", "",
        *pairs, "", "质量与延迟需要共同看待：语义重排增加模型调用成本；只看前20篇限制了可恢复的相关论文范围。这里的效果支持候选排序模块的结论，不等同于证明多角色编排、开放网络召回或总结真实性。", "",
        "![排序指标](ranking_quality.png)", "", "## 2. 串行与并发检索", "",
        "固定查询code generation、2022～2026、arXiv/OpenAlex/Crossref每源8条，各3次，交替先后顺序，每次新缓存且遵守原有限速。", "",
        "|方式|平均检索阶段秒数|中位秒数|请求成功率|三源全部成功比例|", "|---|---:|---:|---:|---:|"]
    for workers, label in (("1", "串行（1线程）"), ("3", "并发（3线程）")):
        v = speed[workers]
        lines.append(f"|{label}|{v['seconds_mean']:.3f}|{v['seconds_median']:.3f}|{v['request_success_rate']:.2%}|{v['all_requests_ok_rate']:.2%}|")
    from collections import Counter
    errors = Counter((t["source"], str(t.get("http_status", "network_error")))
                     for p in Path("runs/source_speed_v1").glob("repeat_*/traces.json")
                     for t in json.loads(p.read_text(encoding="utf-8")) if t["status"] == "error")
    error_note = "来源错误：" + "；".join(f"{source} HTTP/网络状态{status}，{count}次" for (source, status), count in errors.items()) if errors else "本次未记录来源错误。"
    lines += ["", f"本次小样本的均值比为 {speed['stage_speedup_ratio']:.2f} 倍。仅一个查询、各3轮，网络波动较大；来源失败保留在原始记录中，不据此宣称一般性的固定加速倍数或任务成功率提升。请求成功是有效API响应，不等于论文相关。", "", error_note, "",
        "![逐次检索时间](source_latency.png)", "", "## 3. 证据质量修复", "",
        "取消固定500字符硬切，按完整句/段组合并保存起止偏移；允许每条论断联合引用1～3段。摘要来源本身未闭句时显示提示。保留作者提出、实验报告、作者推测和背景的区别，审计要求比较关系及条件得到引文支持。",
        "", "旧记录保留。金融预测和代码生成样例从冻结论文选择重新运行阅读/审计/综合，单独记录provenance；不把它说成新联网检索。模型审计仍可能漏错，尚无独立人工支持关系准确率结果。", "",
        "## 4. 文件和复现", "", "本目录含可提交的表格、逐题指标、运行协议、数据来源与许可、图表。完整候选排名与模型原始输入输出保存在runs/中，不包含模型权重。软件测试与浏览器夹具用于验证实现，不能代替这些真实质量实验。", "",
        "数据来源：[BIRCO数据仓库](https://github.com/BIRCO-benchmark/BIRCO_dataset)，指标参考其evaluation/util.py；数据许可CC BY-NC 4.0。"]
    (target / "实验结果与分析.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    labels = ["TF-IDF", "BM25 (app)", "BM25 + Qwen3-8B"]
    colors = ["#a9b8c8", "#617f9b", "#257b70"]
    rows = {r["method"]: r for r in comp["rows"]}
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.4), layout="constrained")
    for ax, metric in zip(axes, ("ndcg@10", "p@5", "p@10")):
        vals = [rows[m][metric] for m in ("tfidf", "bm25", "qwen")]
        bars = ax.bar(range(3), vals, color=colors, width=.65)
        ax.set_xticks(range(3), labels, rotation=18, ha="right", fontsize=9)
        ax.set_ylim(0, 1)
        ax.set_title(metric.replace("ndcg", "nDCG").replace("p@", "P@"))
        ax.bar_label(bars, fmt="%.3f", padding=4, fontsize=10)
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_axisbelow(True)
        ax.yaxis.grid(True, alpha=.18)
    fig.suptitle("DORIS-MAE: all 60 test queries (linear-gain nDCG)")
    fig.savefig(target / "ranking_quality.png", dpi=240)
    fig.savefig(target / "ranking_quality.pdf")
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(6.5, 4.5), layout="constrained")
    for i, workers in enumerate((1, 3)):
        vals = [r["seconds"] for r in trials if r["workers"] == workers]
        ax.scatter([i-.08, i, i+.08], vals, s=50, c=colors[i+1], label=f"{workers} worker(s)", zorder=3)
        ax.hlines(sum(vals) / len(vals), i-.22, i+.22, colors=colors[i+1], linewidth=3)
    ax.set_xticks([0, 1], ["Serial", "Parallel (3 sources)"])
    ax.set_ylim(bottom=0)
    ax.set_ylabel("Retrieval-stage wall time (seconds)")
    ax.set_title("Live source test: one query, 3 paired trials\nDots = trials; line = mean; source errors retained", fontsize=11)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_axisbelow(True)
    ax.yaxis.grid(True, alpha=.18)
    fig.savefig(target / "source_latency.png", dpi=240)
    fig.savefig(target / "source_latency.pdf")
    plt.close(fig)
    print(str(target.resolve()))


if __name__ == "__main__":
    main()
