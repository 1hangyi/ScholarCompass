# ScholarCompass：多源论文检索与证据总结

本项目是大模型第二次作业的新场景，独立于旧的paper_agent写作原型。使用本地Qwen3-8B，不设置云端模型回退。

队友首次接手请先读[SHARING.md](SHARING.md)。GitHub上传包包含examples/下的两份完成样例，可先导入并在无GPU的电脑上查看历史结果；完整新任务仍需配置本地模型。

## 当前功能

- arXiv、OpenAlex、Crossref三个官方元数据源适配，独立限速、原始响应缓存和SHA256校验。
- 本地模型拆分研究子问题；跨源请求可并发，每个来源串行限速。
- DOI/arXiv ID/标题作者年份去重，保存合并理由、字段冲突和疑似版本关系。
- 词法候选排序、模型相关性筛选、子主题覆盖检查；覆盖不足时最多两轮补检索（可设1–3轮）。
- 单篇摘要证据卡片：研究问题/方法/发现、原文引句、局限；检查引文存在性，再由独立角色评估支持关系。
- 综合主题报告、比较表CSV、相关性阅读顺序、论文CSV、BibTeX及调用日志导出。
- 网页提交任务、查看来源故障和缓存、论文与原文证据、审计、反馈和ZIP下载。
- 用户反馈版本化：确认相关/排除后，对下次任务的相同论文ID生效，不训练模型。
- 可选本地Qwen语义重排，与离线评测共用排序模块；完整句证据、每条论断最多三段引用和论断类型标记。
- BIRCO DORIS-MAE公开标签评测：TF-IDF、应用BM25式基线、BM25+Qwen重排；另有真实联网串/并行计时程序。

**证据层级目前为摘要或元数据，不是全文精读。** 精确引句存在及模型审计通过也不构成事实认证。覆盖是词法操作指标，不代表找全论文。相同模型承担不同角色，尚未证明多角色优于单模型直接总结。

## 运行入口

只做检索和摘要摘录，无模型依赖：

```bash
python research.py --question "test time scaling code generation" --top-k 3 --rounds 1 --output runs/retrieval_001
```

使用本地模型，按实际路径替换：

```bash
OMP_NUM_THREADS=4 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
 /root/miniconda3/envs/financial_qwen35/bin/python research.py \
 --question "调研代码生成中的推理时计算扩展，比较搜索与验证器" \
 --model-path /mnt/data/financial-qa/modelscope_verified/b968826d9c46dd6066d109eabc6255188de91218 \
 --top-k 3 --rounds 2 --output runs/qwen_001
```

无模型时明确标记retrieval_only，不会拿摘录冒充模型总结。缓存回放用`--mode replay`，缺缓存明确失败，不发网络请求。live允许复用24小时内的缓存，每个请求记录origin和获取时间；不是强制刷新。

输出目录必须不存在，避免覆盖。每次保存代码哈希、依赖版本、模型设置、输入范围、请求和模型原始响应。正式实验建议冻结cache，并注明抓取时间和source失败情况。

已完成一个真实样例：`runs/qwen_research_004/report.md`。处理三源72条记录（复用真实抓取缓存），去重67篇、阅读3篇摘要、生成9条带原文片段的论断及综合报告。状态为completed_needs_review，人工抽查仍发现支持审计漏检，详见测试报告，不能宣称零幻觉。网页“历史任务”可以直接查看该样例，不会自动重新检索。

- [设计文档](DESIGN.md)
- [部署说明](DEPLOYMENT.md)
- [测试报告](TEST_REPORT.md)
- [五天交付与实验计划](EXPERIMENTS.md)
- [公开数据、排序和并发评测复现说明](BENCHMARKS.md)

## 文件说明

|文件|用途|
|---|---|
|sources.py|API请求、解析、缓存、限速|
|catalog.py|标准化、去重、候选排序、覆盖|
|agents.py|角色调用、JSON格式修正、引句检查|
|research.py|预算约束状态机、补检索、阅读与审计、导出|
|local_backend.py|既有权重离线NF4推理，复用已验证加载器|
|web.py / ui.html / static/|回环地址网页、结果优先的界面与串行任务服务|
|tests/|全部为明确标注的合成测试夹具，非真实论文质量评测|
|ranking.py / benchmarks/|应用语义重排、固定版本数据下载、排名与计时评测、成对比较|

## 尚未完成

全文获取及逐页证据、真实引文网络扩展、总结支持关系的人工准确率评测、自动选择检索源的学习策略、跨任务反馈收益验证。Semantic Scholar未接入，不能宣称四源检索。当前不做系统综述完整性认证，也不生成或投稿论文。排序基准与串并行评测的范围、运行协议见BENCHMARKS.md。

元数据来源和全文来源需分开标识；arXiv版本并不自动代表已同行评审。当前预印本/会议版本关系只给出疑似关联，未自动裁定所有版本关系。

## 前端信息层级

默认展示精选论文、作者来源和关键发现；新建任务时显示问题输入，检索设置按需展开。原文依据在侧栏查看，综述使用阅读版式；调研记录和开发者数据放在独立入口。默认不展示模型名、片段ID、原始JSON和工具内部状态码。

页面支持结果筛选、排序、候选分页、历史切换、相关性反馈与单独导出报告/CSV。可选Windows浏览器验收：`python tests/browser_smoke.py`，需要Edge、开发依赖websockets和本地归档的runs/qwen_research_004；使用隔离配置及合成推理服务，不请求实验室模型或论文源。
