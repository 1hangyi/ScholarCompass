# 部署说明

## 队友从新目录开始

GitHub仓库根目录应有README.md、web.py、static/、tests/、examples/。Python 3.11及以上可以运行无模型网页、软件测试和CPU评测；Windows、Linux均可。完整新任务需要本地模型，本文已验证的GPU部署环境为Linux，具体版本在requirements-local.txt。

### 1. 无GPU先查看完成样例

进入克隆或解压后的项目根目录，执行：

```bash
python import_run.py examples/finance_evidence_v3
python import_run.py examples/codegen_evidence_v3
python web.py
```

同一电脑浏览器打开 http://127.0.0.1:8877，选择最近任务。历史查看不重新调用模型和论文源。此模式不需要安装torch；新提交的任务只有检索与摘录，完整模型总结需按下一步配置。

开始新的无GPU交互可直接打开 http://127.0.0.1:8877/?new=1 。页面顶部常驻显示实际运行模式；点击“代码生成”填入英文关键词后开始，过程面板展示真实阶段与来源数量。点击相关性反馈后可用“使用反馈重新运行”；“调整问题再调研”会保留参数重新打开输入框。模型未配置时语义重排不可选，模型审计和综合明确标未启用。

### 2. 在GPU服务器准备独立环境

已经有经过验证的环境时可以复用。新服务器可按以下步骤建立环境；GPU模型依赖仅在GPU服务器安装，不要求普通电脑安装。

```bash
conda create -n scholar-compass python=3.11 -y
conda activate scholar-compass
python -m pip install -r requirements-local.txt
nvidia-smi
python -c "import torch; print(torch.__version__); print(torch.cuda.is_available())"
```

要求最后输出GPU可用。已验证为RTX 3090、Python 3.11、torch 2.6.0+cu124及requirements-local.txt中的固定版本。该依赖文件使用CUDA 12.4轮子；换硬件/驱动后先检查兼容性。模型目录需要已有完整的Qwen3-8B配置、tokenizer和权重；模型不随GitHub上传包提供，代码只从指定本地目录加载。

### 3. 配置模型路径并启动

下面的`/path/to/Qwen3-8B`需要替换为实际模型目录，先切到项目根目录：

```bash
tmux new -s scholar-compass
OMP_NUM_THREADS=4 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
 python -u web.py --model-path /path/to/Qwen3-8B
```

等待模型加载完成后，服务监听服务器的127.0.0.1:8877。按Ctrl+B后按D离开tmux，服务继续运行。后端已配置NF4双重量化、BF16、关闭思考、15GiB PyTorch进程分配预算；仍需给CUDA等额外占用留出空间。模型加载期间不要再启动另一份web.py。

也可以连接已有本地兼容服务：`python web.py --base-url http://127.0.0.1:8000/v1 --model Qwen3-8B`。实际地址由该模型服务决定，不能把ScholarCompass自己的8877推理接口配置成自己的后端而形成循环调用。

### 4. 从个人电脑连接服务器网页

在个人电脑终端执行SSH转发，下面的用户名、地址、端口和私钥路径都替换为你有权限使用的配置：

```bash
ssh -p 22 -i /path/to/private_key -N -L 127.0.0.1:8877:127.0.0.1:8877 your_user@your_server
```

终端保持开启，电脑浏览器访问 http://127.0.0.1:8877。该命令不需要项目自带connect.ps1；实验负责人的专用连接脚本未放入GitHub上传包。不要将私钥上传仓库。

### 5. 启动验收和停止

在服务器另一个终端执行：

```bash
curl --max-time 10 http://127.0.0.1:8877/api/config
python -m unittest discover -s tests -v
```

配置接口应返回JSON，`mode`应为`local_llm`，当前软件测试应91项通过；无模型启动则应为`retrieval_only`。网页提交一个小任务，确认出现论文卡片与原文依据；只有模型模式会进行语义审计和综合。过程面板显示真实阶段与来源状态，arXiv等来源失败须保留并核对，不能据此说三源全部成功。

新版“更多选项”可设置来源请求上限；“调研过程→开发者详情”可查看自适应分配与反馈策略。反馈学习采用标准库CPU模型，不额外安装GPU依赖；相同原问题需至少每类6篇人工标签并通过保留集门槛才启用。CLI对应参数为`--request-budget 6 --feedback-path feedback/decisions.json`，不指定反馈路径时CLI不读取网页反馈。原用户数据不随分享包提供。

停止服务时`tmux attach -t scholar-compass`，在本项目服务窗口按Ctrl+C。关闭个人电脑的SSH转发窗口只断开网页访问，不会停止服务器tmux服务。

|现象|检查与处理|
|---|---|
|电脑127.0.0.1拒绝连接|先查SSH转发是否仍在，再查服务器配置接口及tmux会话|
|模型目录/权重不存在|核对实际目录，模型未包含在上传包中|
|CUDA不可用或显存不足|确认环境、驱动及自己获准资源，不重复加载模型；先用历史查看模式验证前端|
|请求返回409|已有调研或评测正在使用模型，等它结束再提交|
|来源403、限流、超时或证书错误|保留来源错误，检查网络/授权/证书或稍后重试；不关闭TLS校验|
|只看到摘录，没有模型总结|检查启动时是否指定model-path/base-url，以及配置接口mode|

## 原实验室环境示例

以下保留实验负责人当前机器的部署记录。队友迁移时使用上面的通用步骤并替换路径，不要求使用同一账号、服务器或SSH密钥。

## 当前服务器

- 项目：`/mnt/data/scholar-compass-hw2-v1`。
- Python：`/root/miniconda3/envs/financial_qwen35/bin/python`。
- Qwen3-8B权重：`/mnt/data/financial-qa/modelscope_verified/b968826d9c46dd6066d109eabc6255188de91218`。
- 使用现有环境，不重新下载权重，不改共享依赖；15GiB PyTorch分配预算仍需给CUDA额外占用留空间，按获准16GB额度运行。

## 启动网页

先确保旧paper_agent网页已停止，避免闲置模型占显存。只停止本项目/旧项目自己的进程，不操作其他同学任务。

```bash
cd /mnt/data/scholar-compass-hw2-v1
tmux new -s scholar-compass
OMP_NUM_THREADS=4 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
 /root/miniconda3/envs/financial_qwen35/bin/python -u web.py \
 --model-path /mnt/data/financial-qa/modelscope_verified/b968826d9c46dd6066d109eabc6255188de91218
```

web.py默认8877。回到会话用`tmux attach -t scholar-compass`；Ctrl+B再D离开但保持进程；Ctrl+C停止服务释放显存。HF_HUB_OFFLINE只禁止模型仓库访问，不禁止论文API访问。

## 电脑连接（PowerShell，窗口保持开启）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "D:\course\LLM-course\第二次大作业\scholar_compass\connect.ps1"
```

访问 **http://127.0.0.1:8877**。127.0.0.1是电脑本地，需要SSH隧道；关掉窗口会断开网页，但服务器tmux仍在。无输出是SSH隧道正常运行的表现。不要使用旧的8765链接。

网页的“历史任务”可查看已经完成的真实CLI样例，该操作不发起新检索，不冒充实时执行。要导入新的已完成CLI任务，运行`python import_run.py runs/<任务目录>`，失败/仍在运行的任务不能导入为完成示例。

## 不用模型的本地开发

Python>=3.11即可运行检索、解析和软件测试；网络需能访问论文API。

```bash
python web.py
python -m unittest discover -s tests -v
```

不传model-path/base-url会标记retrieval_only，只提供检索和摘要摘录。支持本地模型服务时可传`--base-url http://127.0.0.1:8000/v1 --model Qwen3-8B`，没有云端回退。模型后端依赖见requirements-local.txt，迁移时在独立环境安装，不覆盖其他项目环境。

## API与网络

当前OpenAlex小规模查询可匿名；可通过OPENALEX_API_KEY环境变量提高授权预算。不要把key放在URL或GitHub；本项目认证只放Authorization头。Crossref无需注册。arXiv在当前服务器可能超时，UI会标记来源失败并保留其余来源结果。不能以“两个源成功”宣称三个源全部通过。

不关闭TLS校验；网络故障保留错误。若来源限流，等待恢复或缩小任务，不通过多机器并发规避源配额。缓存默认24小时，回放不联网且需精确命中相同查询/年份/条数。

## 本地模型评测

已有网页服务加载模型后，服务器本机的评测程序可用 `http://127.0.0.1:8877/v1`，命令见[BENCHMARKS.md](BENCHMARKS.md)。此接口与网页调研互斥，忙碌时返回409，避免多份模型占用显存。请在运行整套评测期间暂停提交新调研；查看历史结果不受影响。

网页“检索设置 → 更多选项 → 论文排序”提供关键词匹配和语义重排。后者要额外处理词法前20篇摘要，耗时更长。只做CPU基线与数据下载可在个人电脑运行。

## 输出和维护

网页任务位于runs/web/<id>，CLI输出由--output指定且必须新建。文件含原始摘要与模型输入，分享前检查。程序无公网认证，保持回环监听。仓库不上传模型权重、cache、用户反馈和runs，必要的实验产物单独整理并注明来源及许可。
