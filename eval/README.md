# CodeGuard 评测体系

为 CodeGuard 三个 AI Agent（代码质量 / 安全 / 文档）建立可量化、可复现的评测，回答面试官最关心的一个问题：

> **"你怎么知道你的 Agent 审得对？"**

## 目录结构

```
eval/
├── README.md              # 本文档
├── __init__.py
├── run_eval.py            # 评测主脚本
├── judge.py               # LLM-as-Judge 评测器
├── samples/
│   └── dataset.json       # 带人工标注的样本集
└── results/
    ├── metrics.json       # 量化指标（机器可读）
    ├── details.json       # 逐样本原始报告 + 判定明细
    └── report.md          # 人类可读报告
```

## 快速开始

```bash
# 1. 确认 .env 里有 DEEPSEEK_API_KEY
# 2. 装依赖（已有项目 venv 可跳过）
pip install langchain-openai langchain-core langgraph pydantic-settings python-dotenv

# 3. dry-run：只验证样本集，不花 token
python eval/run_eval.py --dry-run

# 4. 真实评测（约 5 分钟，会产生 API 费用）
python eval/run_eval.py

# 5. 只跑前 3 个样本快速验证
python eval/run_eval.py --limit 3

# 6. 只评测安全 Agent
python eval/run_eval.py --agents security

# 7. 协作模式（Plan-Execute-Cooperate：Planner + 三专家 ReAct + Coordinator）
python eval/run_eval.py --mode coop
```

## 两种评测模式

| 模式 | 命令 | 架构 | 输出文件 |
|---|---|---|---|
| **solo**（默认） | `--mode solo` | 三个独立 Agent 各出报告 | `metrics.json` / `report.md` |
| **coop** | `--mode coop` | Plan-Execute-Cooperate 协作流水线 | `metrics_coop.json` / `report_coop.md` |

coop 模式评测 Plan-Execute-Cooperate 架构：Planner 规划 → 三专家 ReAct 并行 → Coordinator 汇总兜底。
输出一份汇总报告，按整体召回率评测（不再分 agent 拆分）。

对比 `metrics.json` 和 `metrics_coop.json` 可验证协作架构的改进效果。

## 评测方法学

### 为什么不用关键词匹配？

三个 Agent 的输出是自由 Markdown 文本（不是结构化 issue 列表），同一问题不同模型/不同次运行可能用不同措辞。硬关键词匹配会严重低估召回率。

### LLM-as-Judge（业界主流）

对每个 `expected_issue`，调用一个**独立的 LLM**（temperature=0 提升稳定性）做裁判，输入：

- 原始代码
- 人工标注的预期问题（类别 / 严重度 / 关键词 / 描述）
- Agent 生成的报告

Judge 输出结构化 JSON：
```json
{"detected": true, "evidence": "报告中原话", "reason": "判定理由"}
```

判定规则：只有当报告**明确针对该问题**给出描述/风险/修复建议时才算检出；泛泛的"建议改善代码质量"不算。

### 指标定义

| 指标 | 公式 | 含义 |
|---|---|---|
| **召回率 Recall** | 检出真问题数 / 应检出真问题数 | 最关键。Agent 漏报了多少 |
| **误报率 FPR** | 干净样本被判有问题数 / 干净样本总数 | Agent 是否乱报 |
| **特异度 Specificity** | 1 - FPR | 干净样本被正确放过的比例 |
| **F1\*** | 2·Recall·Specificity / (Recall+Specificity) | 近似整体质量 |

> **F1\* 为什么是近似？** 真正的 Precision 需要枚举 Agent 报告的**每一条 claim** 再逐一验证真伪。由于 Agent 输出是自由文本，无法精确切分 claim，因此用「干净样本不误报率」（特异度）代理 Precision 的反面。精确枚举 claim 的评测可作为后续工作——这本身就是一个可以写进简历的"已知局限 + 改进方向"。

## 样本集

`eval/samples/dataset.json` 包含 15 个带人工标注的样本：

| 类别 | 数量 | 覆盖问题 |
|---|---|---|
| 安全 (security) | 6 | SQL注入、命令注入、pickle反序列化、硬编码密钥、yaml.load、eval |
| 代码质量 (quality) | 5 | 可变默认参数、裸except、高复杂度、资源未关闭、异常吞没 |
| 文档可读性 (docs) | 3 | 缺docstring、命名不规范、魔法数字 |
| 干净对照 (control) | 1 | 无问题的代码，用于测误报 |

共 **25 个预期问题**，按严重度：high / medium / low。

### 样本格式

```json
{
  "id": "S01",
  "name": "sql_injection_fstring",
  "category": "security",
  "language": "python",
  "code": "import sqlite3\n\ndef get_user(user_id):\n    ...",
  "expected_issues": [
    {
      "category": "security",
      "severity": "high",
      "keyword": "SQL注入",
      "should_detect": true,
      "description": "f-string 拼接 SQL 导致 SQL 注入"
    }
  ]
}
```

干净样本用 `"expected_clean": true` 标记，无 `expected_issues`。

### 怎么加样本

1. 在 `dataset.json` 的 `samples` 数组追加新样本
2. `id` 用 `Sxx`/`Qxx`/`Dxx`/`Cxx` 前缀分类
3. `expected_issues` 要尽量精准——**标注质量决定评测可信度**
4. 建议每个真实漏洞配 2 个 expected_issue（一个点出根因、一个点出修复方向），这样能区分"Agent 只是提到了"vs"Agent 真懂了"

## 分维度指标

评测按三个维度拆分召回率，便于定位 Agent 的薄弱环节：

- **分 Agent**：code / security / docs 各自召回率
- **分类别**：安全 / 质量 / 文档各自召回率
- **分严重度**：high / medium / low —— **高危问题召回率最重要**，漏一个高危比漏三个 low 严重得多

## 扩展：消融实验（Ablation）

要回答"每个组件值不值得"，可对比以下配置：

| 配置 | 做法 | 验证什么 |
|---|---|---|
| 无工具 vs 有工具 | 注释掉 `code_reviewer.py` 里的预跑工具调用 | 工具增强 LLM 是否真的提升准确率 |
| 无 RAG vs 有 RAG | 清空 ChromaDB 跑一遍 | 团队规范注入是否真的有用 |
| 单 Agent vs 三 Agent | `--agents security` 只跑一个 | 多 Agent 是否比单 Agent 覆盖更全 |
| 不同 temperature | 改 `code_reviewer.py` 的 temperature | 稳定性 vs 创造性 trade-off |

跑法：复制 `dataset.json` 不变，改 Agent 实现后重跑 `run_eval.py`，把 `metrics.json` 存成不同名字对比。

## 已知局限

1. **Judge 自身可能误判**：LLM-as-Judge 不是金标准。缓解：temperature=0 + 严格 prompt + 输出 evidence 便于人工抽查。后续可对 Judge 结果做人工抽样复核。
2. **样本量小（15 个）**：指标波动大。简历/面试里应说"在小规模标注集上的初步结果"，不要吹成生产级数据。
3. **Precision 是近似**：见上文 F1\* 说明。
4. **只覆盖 Python**：扩展到多语言需要新样本。

## 简历表述建议

> 为 CodeGuard 三个 Agent 搭建了基于 LLM-as-Judge 的评测体系：构造 15 个带人工标注的代码样本（覆盖安全/质量/文档三类、25 个预期问题），用独立 LLM（temperature=0）判定 Agent 是否检出每个问题，计算召回率/误报率/分严重度召回。测得整体召回率 X%、高危召回率 Y%、误报率 Z%，并定位出 [某类问题] 是薄弱环节，据此优化了 [某 Agent] 的 prompt/工具。
