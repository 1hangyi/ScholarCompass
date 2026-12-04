# 快速开始

ScholarCompass提供多源论文检索、摘要证据整理和可选的本地模型调研流程。Python 3.11及以上可运行无模型模式；完整模型流程需要本地权重或兼容模型服务。

## 启动网页

在项目根目录执行：

```bash
python web.py
```

打开 **http://127.0.0.1:8877/?new=1**，输入英文关键词或点击示例后开始检索。页面显示来源返回、候选论文、摘要摘录、调度记录和反馈状态。未配置模型时，语义重排、模型审计与综合不可用。

如果程序运行在服务器上，在个人电脑通过IDE或SSH转发8877端口后访问网页。服务器启动、端口转发和GPU环境配置见[部署指南](DEPLOYMENT.md)。

点击“查看原文依据”核对摘要；标记“有帮助／不相关”后可“使用反馈重新运行”。“调整问题再调研”会保留参数并重新打开输入框。交互以独立调研任务为单位，尚不支持连续聊天追问。

## 查看完成样例

```bash
python import_run.py examples/finance_evidence_v3
python import_run.py examples/codegen_evidence_v3
```

刷新网页并在侧栏选择历史样例。样例来自冻结论文选择的阅读、审计与综合回归，不重新访问论文源或调用模型。摘要证据与模型支持判断仍需人工核对。

## 软件验证与实验复现

```bash
python -m unittest discover -s tests -v
node tests/interaction_dom_smoke.js
```

软件测试使用明确标注的夹具验证实现，不能代替真实检索相关性或总结正确率评测。已记录结果与环境见[测试报告](TEST_REPORT.md)。

数据准备与公开排序评测见[BENCHMARKS.md](BENCHMARKS.md)：

```bash
python -m benchmarks.prepare_doris
```

TF-IDF和BM25基线可在CPU运行，Qwen重排需要模型后端。独立软件场景命令如下，输出路径应尚不存在：

```bash
python -m benchmarks.coordinator_scenario --output runs/coordinator_check.json
python -m benchmarks.feedback_cycle --output runs/feedback_check.json
python -m benchmarks.catalog_speed --output runs/catalog_check.json
```

这些构造场景分别验证预算调度、反馈训练闭环和CPU版本候选检查，不构成真实召回或用户反馈收益证据。

## 重建历史实验报告

已提供的PNG/PDF可直接查看。安装可选绘图依赖matplotlib后，可从结果表离线重建报告和图表：

```bash
python -m benchmarks.publish_report --from-results results/retrieval_evaluation_20261202 --output results/review_new
```

发布器复算逐题均值、成对区间和检索计时汇总，拒绝不一致证据及已有输出目录。导出表不包含原始排名和完整标签，因此只能复核汇总一致性，不能独立重算逐题nDCG。

## 源码归档

```bash
python tools/package_share.py --output ../ScholarCompass-source.zip
python tools/package_share.py --verify ../ScholarCompass-source.zip
```

归档程序使用文件白名单并生成逐文件SHA256清单；在同一环境下，相同输入可生成字节一致的ZIP，已有输出拒绝覆盖。归档包含代码、文档、整理后的实验结果与完成样例，不包含模型、下载的评测输入、完整运行目录、缓存、用户反馈或训练快照。

## 文档索引

- [项目说明](README.md)：功能、运行入口与限制。
- [系统设计](DESIGN.md)：模型角色、调度、证据约束和反馈学习。
- [部署指南](DEPLOYMENT.md)：无GPU运行、模型环境和远程访问。
- [测试报告](TEST_REPORT.md)：软件验收、模型回归及结果范围。
- [评测协议](BENCHMARKS.md)：数据版本、指标与复现命令。
