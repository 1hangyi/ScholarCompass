# 部署指南

## 运行要求

Python 3.11及以上可运行无模型网页、检索工具、软件测试和CPU排序基线。模型调研需要本地Qwen3-8B权重与CUDA环境，或已配置的兼容模型服务。模型权重和运行时数据不随源码提供。

|运行模式|启动方式|功能|
|---|---|---|
|检索与摘要摘录|`python web.py`|多源检索、去重、关键词排序、摘要摘录、相关性反馈|
|本地模型调研|`python web.py --model-path /path/to/Qwen3-8B`|规划、相关性筛选、阅读、支持关系审计、综合及可选语义重排|
|兼容模型服务|`python web.py --base-url http://127.0.0.1:8000/v1 --model Qwen3-8B`|通过指定服务执行模型角色|

网页默认监听`127.0.0.1:8877`。服务运行在服务器时，浏览器开在个人电脑上，通过IDE或SSH转发访问；服务器不需要安装浏览器。

## 无GPU运行

在项目根目录执行：

```bash
python web.py
```

同机浏览器打开 **http://127.0.0.1:8877/?new=1**。无模型时建议输入英文关键词，例如`code generation search verifier`；系统不会执行模型查询翻译、语义审计或综合，页面明确显示未启用的阶段。

查看已有模型任务结果：

```bash
python import_run.py examples/finance_evidence_v3
python import_run.py examples/codegen_evidence_v3
```

刷新网页后从侧栏选择历史样例。导入只复制完成结果，不重新访问论文源或调用模型；样例来自冻结论文选择的证据回归，保留历史来源标识。

## GPU模型环境

在GPU服务器创建独立环境：

```bash
conda create -n scholar-compass python=3.11 -y
conda activate scholar-compass
python -m pip install -r requirements-local.txt
nvidia-smi
python -c "import torch; print(torch.__version__); print(torch.cuda.is_available())"
```

已记录的模型环境为Linux、RTX 3090、Python 3.11与torch 2.6.0+cu124；固定依赖见`requirements-local.txt`。依赖文件使用CUDA 12.4轮子，更换硬件或驱动后需检查兼容性。模型目录应包含完整的Qwen3-8B配置、tokenizer和权重；加载器只读取指定本地目录。

启动模型服务：

```bash
OMP_NUM_THREADS=4 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
 python -u web.py --model-path /path/to/Qwen3-8B
```

将模型路径替换为实际目录，等待加载完成后访问网页。加载配置为NF4双重量化、BF16、关闭思考与15GiB PyTorch进程分配预算，仍需为CUDA运行时等额外占用预留显存。模型上下文预算为8192 token，超预算输入会明确失败。

已有兼容模型服务时，可使用表中的`--base-url`方式。该地址应指向独立后端，不能指向ScholarCompass自身的8877推理接口，否则会循环调用。`HF_HUB_OFFLINE`与`TRANSFORMERS_OFFLINE`限制模型仓库访问，不限制论文API请求。

## 从个人电脑访问服务器

### VS Code Remote SSH

在连接服务器的VS Code窗口打开“端口／Ports”面板，转发服务器端口`8877`，确认电脑本地端口也是`8877`。在电脑浏览器访问 **http://127.0.0.1:8877/?new=1**。

### SSH隧道

在个人电脑终端执行，`my-server`替换为已有SSH配置中的Host别名：

```bash
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8877:127.0.0.1:8877 my-server
```

没有Host别名时，使用实际用户名、地址和端口：

```bash
ssh -p 22 -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8877:127.0.0.1:8877 your_user@your_server
```

保持电脑上的隧道终端开启。命令正常运行时可能没有输出；随后在电脑浏览器访问上述地址。`-L`左侧是电脑监听端口，右侧是服务器本机地址和端口。

也可在个人电脑的`~/.ssh/config`中，为已有Host块增加以下配置；Windows路径为`C:\Users\你的用户名\.ssh\config`：

```sshconfig
    LocalForward 127.0.0.1:8877 127.0.0.1:8877
    ExitOnForwardFailure yes
```

保留原HostName、User、Port和IdentityFile，保存后重新连接。已有转发配置时可执行`ssh -N my-server`，同一本地端口不要重复建立转发。

当前HTTP接口校验Host与Origin，请使用`127.0.0.1`并保持电脑与服务器端口一致。如果改用8878，服务器启动参数、SSH转发两端及浏览器地址均改为8878；仅改变电脑端口可能导致提交任务返回403。

## 持续运行与停止

需要在断开SSH后继续运行时，在服务器使用tmux：

```bash
tmux new -s scholar-compass
python -u web.py
```

模型模式将最后一行替换为带`--model-path`或`--base-url`的启动命令。按Ctrl+B再按D离开会话，服务继续运行。重新进入并停止服务：

```bash
tmux attach -t scholar-compass
```

在运行服务的服务器终端按Ctrl+C可停止服务。电脑隧道终端中的Ctrl+C只断开访问通道，不会停止服务器进程。

## 验证与故障排查

在服务器另一个终端执行：

```bash
curl --max-time 5 http://127.0.0.1:8877/api/config
python -m unittest discover -s tests -v
node tests/interaction_dom_smoke.js
```

配置接口的`mode`在无模型模式下为`retrieval_only`，已配置模型时为`local_llm`。测试环境和已记录结果见[TEST_REPORT.md](TEST_REPORT.md)；Node脚本验证前端交互语义，不代替浏览器视觉检查。

|现象|检查与处理|
|---|---|
|端口8877已被占用|先用配置接口确认现有服务；可沿用现有服务，或选择另一端口|
|服务器接口正常，电脑网页打不开|检查电脑端IDE或SSH转发是否仍在运行，本地端口是否一致|
|提交任务返回403|使用127.0.0.1访问，确认转发端口和服务端口一致|
|模型目录不存在|指定实际权重目录，源码不包含模型权重|
|CUDA不可用或显存不足|检查驱动、模型环境及显存占用，避免重复加载权重|
|请求返回409|已有任务或评测占用模型，等待完成后再提交|
|来源403、限流、超时或证书错误|保留错误记录，检查来源授权、网络和证书，或稍后重试|
|只有摘录，没有模型综述|检查启动参数与配置接口mode；无模型时不执行语义审计和综合|

## 网络、评测与数据目录

来源请求使用默认TLS证书校验，错误保留在请求记录中。OpenAlex授权可通过`OPENALEX_API_KEY`环境变量配置，认证头不会写入请求日志；各来源实际可用性取决于网络与授权。缓存默认有效期24小时，`replay`模式缺少精确请求缓存时失败，不静默联网。

模型加载后，服务器本机评测可使用`http://127.0.0.1:8877/v1`。此接口与网页调研互斥，忙碌时返回409；复现命令见[BENCHMARKS.md](BENCHMARKS.md)。关键词基线和数据准备不需要GPU。

网页任务保存在`runs/web/<id>`，CLI输出由`--output`指定，目录必须尚不存在。反馈保存在`feedback/decisions.json`，网页自动读取；CLI通过`--feedback-path feedback/decisions.json`显式启用。训练快照、用户反馈、缓存、模型和完整运行日志不进入源码归档。

本服务面向单机使用，不提供公网身份认证，应保持回环监听并通过SSH或IDE转发访问。
