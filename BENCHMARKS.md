# 排序与并发评测复现说明

## 2026-12-03：离线复核与新增工具验证

历史结果的重新分析见[复核报告](results/retrieval_review_20261203/实验结果与分析.md)。从分享包的逐题表即可校验均值、成对bootstrap、协议一致性和请求计数，并重新绘图：

```bash
python -m benchmarks.publish_report --from-results results/retrieval_evaluation_20261202 --output results/review_new
```

绘图需matplotlib；目标目录必须不存在。没有原始排名与标签时，不能从导出表独立重算每题nDCG，只能复核汇总与统计的一致性。

新增工具的无网络、无GPU复现：

```bash
python -m benchmarks.coordinator_scenario --output runs/coordinator_check.json
python -m benchmarks.feedback_cycle --output runs/feedback_check.json
python -m benchmarks.catalog_speed --papers 300 --author-pool 50 --repeats 3 --output runs/catalog_check.json
```

前两项为明确标注的合成软件场景：分别验证预算内动态分配及反馈训练/保留集/启用/重排闭环，不代表真实召回或用户反馈收益。第三项比较同输入的旧全对版本候选扫描与作者倒排实现，检查输出一致再记录交替执行计时；300篇场景中位约1.515/0.030秒。作者全部重叠时仍可能二次复杂度，不能把50.75倍外推为完整智能体加速。原始实测JSON及代码哈希见results/optimization_20261203/。

下述DORIS/Qwen与真实联网结果属于2026-12-02版本；本次未重跑GPU或网络实验。新增调度与反馈策略尚未在这些公开排序结果上评测，不能归因到新模块。

## 数据集和用途

采用 [BIRCO DORIS-MAE](https://github.com/BIRCO-benchmark/BIRCO_dataset/tree/main/datasets/doris-mae)，适用于计算机领域复杂研究需求下的论文摘要排序。测试的是给定候选池内的排序质量；不用于证明开放网络召回率、摘要事实正确率或整个智能体任务成功率。

也核查了 [CSFCube](https://github.com/iesl/CSFCube)（以论文作为查询，按背景/方法/结果等方面找相似计算机论文）和 [SciFact](https://github.com/allenai/scifact)（科学论断的证据检索与验证）。当前输入是自然语言研究需求，因此先选DORIS-MAE，不同时扩展三个数据集。

下载固定在提交 `84b2b05c862cff6f6a80c06a6a11e6a7cd12e838`。官方文件采用 [CC BY-NC 4.0 数据许可](https://github.com/BIRCO-benchmark/BIRCO_dataset/blob/main/dataset_license.md)，报告引用 BIRCO 数据集，保留下载清单和许可；原始数据不重复提交到本项目仓库。

|划分|问题数|唯一文档数|每题候选数|
|---|---:|---:|---:|
|dev|40|2938|58～103|
|test|60|5544|100～138，平均110.57|

`prepare_doris` 把官方 pickle 转换为 JSON，禁止反序列化自定义类。输入文件与标签分开：`*_inputs.json` 只有查询、文档和候选ID；`*_qrels.json` 只由指标计算器在所有排名生成后读取。原始字节、URL、提交号、SHA256 和标签分布保存在 manifest.json。

## 固定实验条件

1. TF-IDF：与应用相同的分词规则，子线性词频、平滑IDF、余弦相似度；每题候选池内建立词表。
2. 应用BM25式基线：直接调用 `catalog.rank`，k1=1.2、b=0.75。数据集只提供摘要，标题字段置空，不虚构标题。相同分数沿用原候选顺序。
3. BM25 + Qwen 重排：先取词法前20篇，分批每次3篇，由本地Qwen3-8B打0～4整数相关性分；同分保留词法顺序；第21篇以后的尾部保持原顺序。模型评分并非数据集标签。

Qwen 使用服务器已有权重、NF4双重量化、BF16计算、greedy、seed=42、关闭思考，不调用付费模型API。不下载另一个模型。每个候选摘要最多4200字符预算，按完整句子保留；超过预算记录计数。全量排名仍覆盖每题完整候选池，每篇恰好出现一次。

先用dev中按数字ID排序的前3题检查运行、格式和资源；随后固定同一套提示词和参数运行test全部60题。开发集小试跑不作为泛化结论。不得根据test标签修改提示词后仍称为未见测试。

## 指标

- 主指标 nDCG@10 使用 BIRCO `evaluation/util.py` 中 `ndcg_normal` 的**线性增益**：`DCG=sum(rel_i/log2(i+2))`，除以理想排序的同类DCG。不能与采用指数增益的nDCG混用。
- P@5/P@10：依官方阈值，相关性分数 `>=1` 算正例，命中数除以5或10。
- Recall@5/10：命中数除以该题候选池内正例数。test有4题没有达到阈值的正例，其Recall未定义，报告56题的均值及有效题数；nDCG和P仍报告60题。此处理避免官方实现除零，须明示这一扩展。
- 耗时：每题词法排名或词法+重排的墙钟时间，不含模型冷加载；另保存每次模型调用的token、EOS和显存记录。同机基线用于与Qwen时延对比；本地Windows基线只作交叉验证。
- `compare` 对完全相同的查询做成对比较，按问题bootstrap 10000次、seed=42，给出nDCG差值95%区间和胜/平/负题数。它不证明对任意新领域有效。

运行协议在推理开始前保存，包括问题ID、是否全量、数据/代码哈希、提示词和预算。运行目录必须不存在，避免覆盖；所有排名先落盘，再读标签计算指标。原始模型响应保留。

## 复现命令

以下命令在项目根目录执行。Qwen调用已有网页服务的回环接口，地址指向服务器本机时，应在服务器执行；请勿同时提交网页调研任务。

```bash
python -m benchmarks.prepare_doris
python -m benchmarks.ranking_eval --split test --method tfidf --output runs/test_tfidf_new
python -m benchmarks.ranking_eval --split test --method bm25 --output runs/test_bm25_new
python -m benchmarks.ranking_eval --split dev --method qwen --limit 3 --output runs/dev_qwen_new
python -m benchmarks.ranking_eval --split test --method qwen --output runs/test_qwen_new
python -m benchmarks.compare --runs runs/test_tfidf_new runs/test_bm25_new runs/test_qwen_new --output runs/comparison_new
```

服务器 Python 入口为 `/root/miniconda3/envs/financial_qwen35/bin/python`。本地不需要GPU即可下载、预处理和运行两组词法基线；Qwen重排在服务器执行。

## 并发检索评测

```bash
python -m benchmarks.source_speed --query "code generation" --repeats 3 --output runs/source_speed_new
```

固定同一查询、年份、每源8条；分别串行1线程和跨源并发3线程，各3次。交替执行顺序，**每次使用新缓存**，真实联网；保留每个来源的限速和错误，不把缓存命中包装成网络提速。输出逐次时间、请求成功率、全来源成功比例及成对候选集合Jaccard。

这只是一个查询的检索阶段小样本测量。网络状态、服务端缓存及请求先后可能影响耗时。来源HTTP成功也不代表论文相关，且检索阶段加速不能直接换算成包含模型调用的全流程加速。

## 证据修复与应用接入

证据按完整句或段落组合，500字符为目标段长，长句可以完整超过500；总预算外的完整句不送入模型。保留原字符偏移。一条论断可引用1～3段，工具绑定原文，模型不能自行编造引句。来源本身没有闭句的尾部单独标记待核对。卡片区分作者提出、实验报告、作者推测与背景，审计要求保留比较条件。

网页的“检索设置 → 更多选项 → 论文排序”可选择语义重排；CLI 为 `--ranking qwen`。应用与评测共用 `ranking.py`。快速关键词排序仍可用。

旧历史结果不会被原地改写。`tools/refresh_evidence.py --from-run <旧目录> --output <新目录>` 复用明确冻结的论文选择，重跑Reader/Auditor/Synthesizer并记录来源；不宣称重新联网检索。仍需人工检查语义支持，软件回归测试不等于支持关系准确率。
