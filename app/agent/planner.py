"""Planner Agent — Plan-and-Execute 规划层。

分析 diff 后生成结构化审查计划，指导下游专家 Agent 关注什么、用什么工具。
体现 Plan-and-Execute 范式：先规划再执行，区别于 ReAct 的纯反应式。
"""
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage
from app.config import get_settings

settings = get_settings()

planner_llm = ChatOpenAI(
    model=settings.deepseek_model,
    temperature=0.1,
    openai_api_key=settings.deepseek_api_key,  # type: ignore
    openai_api_base=settings.deepseek_base_url,  # type: ignore
)

PLANNER_PROMPT = """你是一个代码审查规划专家。你的任务是分析代码变更（diff），生成一份结构化的审查计划。

这份计划会指导三个下游专家 Agent（代码质量、安全、文档）各自重点关注什么。

请分析 diff 的特征，输出审查计划，包含：
1. **风险预判**：这段代码涉及哪些风险领域（安全/性能/可维护性/文档）
2. **重点关注**：基于代码特征，各专家应特别关注哪些点（给出具体指引）
3. **优先级**：哪些问题最值得深查

计划要具体、可执行，不要泛泛而谈。例如：
- 如果看到 SQL 拼接 → 指示安全专家重点查注入
- 如果看到长函数 → 指示代码质量专家重点查复杂度
- 如果看到新公共函数 → 指示文档专家查 docstring

输出格式：
## 审查计划

### 风险预判
- ...

### 各专家重点
**代码质量**：...
**安全**：...
**文档**：...

### 优先级
1. ...
"""


def make_plan(diff_content: str) -> str:
    """分析 diff，生成审查计划。

    Args:
        diff_content: 代码变更内容

    Returns:
        结构化审查计划文本，会注入到下游专家 Agent 的上下文
    """
    messages = [
        SystemMessage(content=PLANNER_PROMPT),
        HumanMessage(content=f"请分析以下代码变更并生成审查计划：\n\n```python\n{diff_content}\n```"),
    ]
    response = planner_llm.invoke(messages)
    return response.content
