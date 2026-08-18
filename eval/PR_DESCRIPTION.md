# feat(eval): 添加 LLM-as-Judge 评测体系

## 背景

三个审查 Agent（代码质量 / 安全 / 文档）此前没有量化评测，无法回答"Agent 审得对不对"。本 PR 补上一套基于 **LLM-as-Judge** 的评测体系。

## 改动内容

新增 `eval/` 目录：

| 文件 | 作用 |
|---|---|
| `samples/dataset.json` | 15 个带人工标注样本（6 安全 + 5 质量 + 3 文档 + 1 干净对照），共 25 个预期问题 |
| `judge.py` | 独立 LLM-as-Judge（temp=0），判定每个预期问题是否被报告检出 + 干净样本是否误报 |
| `run_eval.py` | 评测主脚本，支持 `--dry-run` / `--limit` / `--agents` |
| `README.md` | 方法学说明（为什么用 LLM-as-Judge、F1* 为何近似、消融实验扩展） |
| `results/` | 首测结果：metrics.json / details.json / report.md |

同时更新 `.gitignore`，忽略 `.workbuddy/` `.codebuddy/` `.venv-eval/`。

## 首测结果（DeepSeek，15 样本，5m20s）

| 指标 | 值 |
|---|---|
| **整体召回率** | **90.7%** (68/75) |
| **高危召回率** | **100%** (18/18，零漏检) |
| **误报率** | **0%** (0/3) |
| F1*（近似） | 95.1% |

### 分 Agent 召回

| Agent | 召回率 | 检出 | 漏检 |
|---|---|---|---|
| code | 96.0% | 24 | 1 |
| docs | 92.0% | 23 | 2 |
| security | 84.0% | 21 | 4 |

### 关键发现

- **高危零漏检**：SQL注入 / 命令注入 / pickle / eval / 硬编码密钥 / yaml.load 全部 100% 检出
- **security Agent 是最弱环节**：4 个漏检全是非安全问题（高复杂度 / docstring / 魔法数字），印证多 Agent 视野割裂问题
- **Q03 高复杂度是系统性盲区**：三个 Agent 全漏，根因是 `calculate_complexity` 工具已算出但 prompt 未让 Agent 重视

## 复跑方式

```bash
pip install langchain-openai langchain-core langgraph pydantic-settings python-dotenv
python eval/run_eval.py --dry-run           # 不花 token，验证样本集
python eval/run_eval.py                     # 全量评测
python eval/run_eval.py --agents security   # 只测某个 Agent
```

## 已知局限

1. 样本量小（15 个），指标波动大——简历表述用"小规模标注集初步结果"
2. F1* 为近似值（自由文本无法精确枚举 claim 算 precision，用特异度代理）
3. 仅覆盖 Python
4. Judge 自身可能误判（已用 temp=0 + 严格 prompt + 输出 evidence 缓解）

## 后续工作

- [ ] 加 coordinator Agent 做跨领域兜底，验证能否修复 security Agent 的视野盲区
- [ ] 消融实验：有工具 vs 无工具、有 RAG vs 无 RAG
- [ ] 扩充样本量到 50+ 并做多语言覆盖
