"""Coordinator Agent — 协调层。

汇总三个专家 Agent 的报告，做跨领域兜底和冲突仲裁。

解决的核心问题（评测发现）：
  security Agent 漏掉非安全问题（高复杂度/docstring/魔法数字），
  因为各专家只盯自己的领域。Coordinator 补这个视野盲区。
"""
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage
from app.config import get_settings
from app.agent.reporting import enforce_evidence_policy, parse_structured_report, render_markdown_report
from app.models.schemas import StructuredReviewReport

settings = get_settings()

coordinator_llm = ChatOpenAI(
    model=settings.deepseek_model,
    temperature=0.15,
    max_tokens=settings.review_max_tokens,
    openai_api_key=settings.deepseek_api_key,  # type: ignore
    openai_api_base=settings.deepseek_base_url,  # type: ignore
)

COORDINATOR_PROMPT = """你是代码审查的协调者（Coordinator）。三个专家 Agent（代码质量、安全、文档）已经分别审查了同一段代码，你需要：

1. **汇总**已给出的专家报告，去除重复，按严重度排序
2. **冲突仲裁**：证据不足、专家意见不一致或依赖外部条件的内容必须标为待确认，不能扩大为严重问题
3. 不主动添加 diff 和相关生产代码中没有直接证据的“补漏”问题；尤其不得根据测试断言猜测金额公式、门槛或线上逻辑

你的输出必须是一个 JSON 对象，不要输出 Markdown，不要用 ``` 包裹。

JSON Schema：
{
  "summary": "一段审查总结",
  "issues": [
    {
      "severity": "critical|high|medium|low|info",
      "category": "security|quality|docs|other",
      "title": "简短问题标题",
      "description": "具体问题描述",
      "file_path": "可选文件路径，没有则为 null",
      "line": 可选行号，没有则为 null,
      "evidence": "触发问题的代码片段或证据",
      "fix": "具体修复建议",
      "confidence": "verified|needs_confirmation"
    }
  ],
  "highlights": ["做得好的地方"],
  "coverage": ["quality", "security", "docs"],
  "checked": ["已检查的项目"]
}

要求：
- issues 必须去重
- 只有直接证据可复现的安全/数据/运行故障才使用 high 或 critical，且 confidence 必须为 verified
- 不确定的结论一律使用 needs_confirmation，严重度最高 medium
- evidence 必须从输入逐字摘取，不能自行编造
- fix 必须可执行，不要只写“建议优化”
- 最多输出 6 个问题，其中 verified 问题和待确认问题均应优先保留最重要的 3 个
"""


def coordinate_structured(
    diff_content: str,
    code_report: str,
    security_report: str,
    doc_report: str,
    plan: str = "",
    context: str = "",
    source_context: str = "",
) -> StructuredReviewReport:
    """汇总三份专家报告，生成结构化审查报告。

    Args:
        diff_content: 原始代码变更
        code_report: 代码质量专家报告
        security_report: 安全专家报告
        doc_report: 文档专家报告
        plan: Planner 生成的审查计划（可选，增强上下文）

    Returns:
        结构化审查报告
    """
    plan_section = f"\n\n## 审查计划（Planner 生成）\n{plan}" if plan else ""
    source_section = f"\n\n## 相关生产代码\n{source_context}" if source_context else ""
    context_section = f"\n\n## 团队规范\n{context}" if context else ""
    messages = [
        SystemMessage(content=COORDINATOR_PROMPT),
        HumanMessage(content=f"""请汇总以下三份专家报告，做跨领域兜底，生成最终审查报告。

## 原始代码变更
```python
{diff_content}
```
{plan_section}
{source_section}
{context_section}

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
    return parse_structured_report(response.content)


def coordinate(
    diff_content: str,
    code_report: str,
    security_report: str,
    doc_report: str,
    plan: str = "",
    context: str = "",
    source_context: str = "",
) -> str:
    """汇总三份专家报告，生成最终 Markdown 审查报告。"""
    report = coordinate_structured(
        diff_content=diff_content,
        code_report=code_report,
        security_report=security_report,
        doc_report=doc_report,
        plan=plan,
        context=context,
        source_context=source_context,
    )
    report = enforce_evidence_policy(report, f"{diff_content}\n{source_context}")
    return render_markdown_report(report)
