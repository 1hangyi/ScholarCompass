# 队友接手说明

本项目为大模型第二次作业的多源论文检索与总结智能体。当前代码、公开排序基准和两份完成样例可以用于团队整合。设计、测试和部署文档均在仓库根目录。

## 优先查看

1. README.md：功能、入口与边界。
2. results/optimization_20261203/实质优化与验证.md：新增自适应调度、反馈学习闭环、代码修复及合成验证。
3. results/retrieval_review_20261203/实验结果与分析.md：60题历史排序结果复核、图表、质量/延迟折中与限制。
4. BENCHMARKS.md：数据版本、指标公式、复现命令。
5. DESIGN.md、DEPLOYMENT.md、TEST_REPORT.md：设计、运行和验证情况。

## 先看现成样例

Python 3.11及以上，在项目根目录执行：

```bash
python import_run.py examples/finance_evidence_v3
python import_run.py examples/codegen_evidence_v3
python web.py
```

浏览器打开 http://127.0.0.1:8877，在最近调研中选择结果。以上只查看历史结果，不需GPU、不启动模型、不新检索。两份样例都从冻结的历史论文选择重新生成证据卡，保留来源记录；摘要证据及模型审计仍须人工核对。

启动web.py时不指定模型后端，提交的新任务只会检索和摘录，不会生成Qwen总结。要演示完整智能体，请按DEPLOYMENT.md接入实际模型路径或已有本地服务。lab服务器路径和环境名称是原部署示例，迁移时需要替换；SSH私钥和模型权重不包含在仓库中。

## 验证与复现实验

```bash
python -m unittest discover -s tests -v
python -m benchmarks.prepare_doris
```

普通电脑能运行软件测试、数据准备和TF-IDF/BM25基线。Qwen重排在有GPU的机器或已有本地模型服务上执行。两个历史样例和实验图表用于展示已完成结果，不把历史查看当成新执行。

浏览器验收为可选开发工具：Windows Edge加websockets依赖，指定上传包中的样例目录：

```bash
python tests/browser_smoke.py --fixture examples/codegen_evidence_v3
```

结果图表已提供PNG和PDF。重新生成历史报告与图表只需可选依赖matplotlib，无需GPU、数据下载或私有runs：

```bash
python -m benchmarks.publish_report --from-results results/retrieval_evaluation_20261202 --output results/review_new
```

生成前会复算均值、成对区间和计时汇总，拒绝不一致证据。导出表无法独立重算每题nDCG原值；完整排名和模型原始日志仍在实验负责人归档中。已有结果目录不覆盖。

本地重新打包及校验：

```bash
python tools/package_share.py --output ../ScholarCompass-optimized.zip
python tools/package_share.py --verify ../ScholarCompass-optimized.zip
```

打包优先读取examples中的完成样例；生成逐文件SHA256清单，相同输入在同一运行环境下得到相同压缩包。已存在输出拒绝覆盖。用户反馈、训练快照、运行日志和模型仍留在私有运行目录，不进入分享包。

## 团队最后要完成

- 让另一位同学从干净目录按文档运行，检查模型路径、依赖和演示网络。
- 整理PPT、演示脚本，录制完整任务流程；网络失败时保留实际提示，也可明确标注后查看历史样例。
- 报告区分已实测的排序收益与尚未独立评估的总结正确率、多智能体编排收益、反馈收益；不再把增加来源或代理数量作为交付前的必做项。

上传时解压ScholarCompass-GitHub.zip，仓库根目录直接放README.md、web.py、static/等文件。不要只上传压缩包。项目不需要第一次作业或旧paper_agent目录。
