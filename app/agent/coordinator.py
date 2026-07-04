"""Coordinator Agent — 协调层。

汇总三个专家 Agent 的报告，做跨领域兜底和冲突仲裁。

解决的核心问题（评测发现）：
  security Agent 漏掉非安全问题（高复杂度/docstring/魔法数字），
  因为各专家只盯自己的领域。Coordinator 补这个视野盲区。
"""
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage
from app.config import get_settings

settings = get_settings()

coordinator_llm = ChatOpenAI(
    model=settings.deepseek_model,
    temperature=0.15,
    openai_api_key=settings.deepseek_api_key,  # type: ignore
    openai_api_base=settings.deepseek_base_url,  # type: ignore
)

COORDINATOR_PROMPT = """你是代码审查的协调者（Coordinator）。三个专家 Agent（代码质量、安全、文档）已经分别审查了同一段代码，你需要：

1. **汇总**三份报告，去除重复，按严重度排序
2. **跨领域兜底**：补上专家们可能漏掉的、跨领域的问题。重点检查：
   - 高圈复杂度（专家可能各自忽略，认为"不归我管"）
   - 公共函数缺 docstring（security 专家容易忽略）
   - 魔法数字、命名规范（security 专家容易忽略）
   - 资源未释放、异常吞没等横跨质量与安全的问题
3. **冲突仲裁**：如果专家意见冲突，给出最终判断

你的输出是最终交付给开发者的审查报告。

报告格式：
## CodeGuard 审查报告

### 严重问题（如有）
- [严重] 问题 + 修复建议

### 一般问题
- [建议] 问题 + 修复建议

### 亮点
（做得好的地方）

### 审查统计
- 严重：X 个 | 建议：Y 个 | 覆盖：质量/安全/文档

---
*由 Plan-Execute-Cooperate 多 Agent 架构生成*
"""


def coordinate(
    diff_content: str,
    code_report: str,
    security_report: str,
    doc_report: str,
    plan: str = "",
) -> str:
    """汇总三份专家报告，生成最终审查报告。

    Args:
        diff_content: 原始代码变更
        code_report: 代码质量专家报告
        security_report: 安全专家报告
        doc_report: 文档专家报告
        plan: Planner 生成的审查计划（可选，增强上下文）

    Returns:
        最终汇总审查报告
    """
    plan_section = f"\n\n## 审查计划（Planner 生成）\n{plan}" if plan else ""
    messages = [
        SystemMessage(content=COORDINATOR_PROMPT),
        HumanMessage(content=f"""请汇总以下三份专家报告，做跨领域兜底，生成最终审查报告。

## 原始代码变更
```python
{diff_content}
```
{plan_section}

## 代码质量专家报告
---
{code_report}
---

## 安全专家报告
---
{security_report}
---

## 文档专家报告
---
{doc_report}
---

请汇总并补漏，生成最终报告。"""),
    ]
    response = coordinator_llm.invoke(messages)
    return response.content
