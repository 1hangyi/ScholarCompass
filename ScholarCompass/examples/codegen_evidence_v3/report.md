# ScholarCompass 调研报告

问题：test time scaling for code generation: search and verifiers

状态：completed_needs_review；模式：local_llm；数据模式：frozen_selection_evidence_refresh

> 当前证据来自摘要或元数据，未精读全文。引文存在不代表支持关系已获人工确认。

## 调研概述

研究聚焦于代码生成中的时间扩展性优化，提出多种搜索与验证方法以提升效率和准确性。

## 变量粒度搜索算法

通过可调参数g统一生成与验证过程，动态调整g可提升计算效率和扩展性，减少FLOPs超过52%，同时提升准确率。

依据：P37d41bf25601

## 解码时间验证框架

提出DTV框架，通过结构边界检查和结构感知回滚防止错误传播，显著提高代码翻译任务的通过率并减少生成token数量。

依据：Pd825b85c8948

## 局部搜索与修订框架

提出ReLoc框架，通过局部搜索进行代码生成，结合四个关键组件进行代码修订，实验结果表明其在多种代码生成任务中表现优于其他方法。

依据：P3f6a66fb13dc

## 建议阅读顺序

以下按本轮相关性筛选顺序排列，不代表论文质量或学术影响力排名。

1. Rethinking Optimal Verification Granularity for Compute-Efficient Test-Time Scaling（P37d41bf25601）：研究测试时间扩展中验证粒度的影响，与问题相关
2. Verifiers in the Loop: Decoding Time Verification for Code Translation（Pd825b85c8948）：探讨解码时间验证在代码翻译中的应用，与问题相关
3. Let's Revise Step-by-Step: A Unified Local Search Framework for Code Generation with LLMs（P3f6a66fb13dc）：提出统一的局部搜索框架用于代码生成，与问题相关

## 1. Rethinking Optimal Verification Granularity for Compute-Efficient Test-Time Scaling

ID：P37d41bf25601；年份：2025；来源：arxiv
链接：http://arxiv.org/abs/2505.11730v2

证据层级：abstract
核查：model_supported_needs_human_review

- 提出变量粒度搜索（VG-Search）算法，通过可调参数g统一生成和验证过程。
  - 原文：In this work, we challenge the conventional paradigms of verification, and make the first attempt toward systematically investigating the impact of verification granularity-that is, how frequently the verifier is invoked during generation, beyond verifying only the final output or individual generation steps. To this end, we introduce Variable Granularity Search (VG-Search), a unified algorithm that generalizes beam search and Best-of-N sampling via a tunable granularity parameter g.
  - 证据ID：P37d41bf25601:S2
- 动态选择g可提升计算效率和扩展性，减少FLOPs超过52%。
  - 原文：Extensive experiments with VG-Search under varying compute budgets, generator-verifier configurations, and task attributes reveal that dynamically selecting g can improve the compute efficiency and scaling behavior. Building on these findings, we propose adaptive VG-Search strategies that achieve accuracy gains of up to 3.1\% over Beam Search and 3.6\% over Best-of-N, while reducing FLOPs by over 52\%. We will open-source the code to support future research.
  - 证据ID：P37d41bf25601:S3
- 提出自适应VG-Search策略，提升准确率3.1%和3.6%。
  - 原文：Extensive experiments with VG-Search under varying compute budgets, generator-verifier configurations, and task attributes reveal that dynamically selecting g can improve the compute efficiency and scaling behavior. Building on these findings, we propose adaptive VG-Search strategies that achieve accuracy gains of up to 3.1\% over Beam Search and 3.6\% over Best-of-N, while reducing FLOPs by over 52\%. We will open-source the code to support future research.
  - 证据ID：P37d41bf25601:S3
- 局限/待确认：not available in abstract

## 2. Verifiers in the Loop: Decoding Time Verification for Code Translation

ID：Pd825b85c8948；年份：2026；来源：arxiv, openalex
链接：https://arxiv.org/abs/2605.17626

证据层级：abstract
核查：model_supported_needs_human_review

- 提出解码时间验证框架DTV，通过结构边界检查和结构感知回滚防止错误传播。
  - 原文：We introduce Decoding Time Verification (DTV), a framework that treats structural boundaries as meta steps for verifier-guided decoding. DTV interleaves generation with verifier calls under a state-machine controller that commits verified prefixes, using structural-boundary checks and structure-aware rollback to prevent error propagation while reducing wasted tokens. We evaluate DTV on C-to-Rust and JavaScript-to-TypeScript translation.
  - 证据ID：Pd825b85c8948:S2
- DTV在C到Rust和JavaScript到TypeScript翻译任务中显著提高了通过率，同时减少了生成的token数量。
  - 原文：Using Qwen3-4B as the primary generator under matched token budgets, DTV improves pass rates from 72.3% to 82.0% on C-to-Rust and from 33.3% to 46.0% on JavaScript-to-TypeScript relative to matched self-refinement baselines, while using fewer tokens per case; the same trend largely transfers to Gemma-4-E4B and Qwen3-30B-A3B. In the evaluated cost-matched grid, DTV achieves a more favorable tradeoff between pass rate and generated-token cost than post-hoc verification or sampling-based scaling.
  - 证据ID：Pd825b85c8948:S3
- DTV在推理时间计算中有效利用了验证器，提高了代码翻译任务的通过率与生成成本的平衡。
  - 原文：These results show that verifier-guided decoding is an effective use of inference-time compute for code translation.
  - 证据ID：Pd825b85c8948:S4
- 局限/待确认：not available in abstract

## 3. Let's Revise Step-by-Step: A Unified Local Search Framework for Code Generation with LLMs

ID：P3f6a66fb13dc；年份：2025；来源：arxiv, openalex
链接：https://doi.org/10.52202/085713-5275

证据层级：abstract
核查：model_supported_needs_human_review

- 提出ReLoc框架，通过局部搜索进行代码生成。
  - 原文：In this work, we propose \textbf{ReLoc}, a unified local search framework which effectively performs step-by-step code revision. Specifically, ReLoc explores a series of local revisions through four key algorithmic components: initial code drafting, neighborhood code generation, candidate evaluation, and incumbent code updating, each of which can be instantiated with specific decision rules to realize different local search algorithms such as Hill Climbing (HC) or Genetic Algorithm (GA).
  - 证据ID：P3f6a66fb13dc:S2
- 使用四个关键组件进行局部修订：初始代码草稿、邻域代码生成、候选评估和代码更新。
  - 原文：In this work, we propose \textbf{ReLoc}, a unified local search framework which effectively performs step-by-step code revision. Specifically, ReLoc explores a series of local revisions through four key algorithmic components: initial code drafting, neighborhood code generation, candidate evaluation, and incumbent code updating, each of which can be instantiated with specific decision rules to realize different local search algorithms such as Hill Climbing (HC) or Genetic Algorithm (GA).
  - 证据ID：P3f6a66fb13dc:S2
- 实验结果表明，ReLoc在多种代码生成任务中表现优于其他方法。
  - 原文：Furthermore, we develop a specialized revision reward model that evaluates code quality based on revision distance to produce fine-grained preferences that guide the local search toward more promising candidates. Finally, our extensive experimental results demonstrate that our approach achieves superior performance across diverse code generation tasks, significantly outperforming both construction-based tree search as well as the state-of-the-art improvement-based code generation methods.
  - 证据ID：P3f6a66fb13dc:S3
- 局限/待确认：not available in abstract

## 检索边界

- 未覆盖子题：
- 失败来源：
- 候选集及词法覆盖不代表领域全集；无结果不意味着不存在相关论文。
