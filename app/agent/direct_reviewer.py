"""小范围 PR 的单次结构化审查器。"""
from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.agent.reporting import parse_structured_report
from app.agent.routing import ReviewRoute
from app.config import get_settings
from app.models.schemas import StructuredReviewReport

settings = get_settings()

_llm = ChatOpenAI(
    model=settings.deepseek_model,
    temperature=0.1,
    max_tokens=settings.review_max_tokens,
    openai_api_key=settings.deepseek_api_key,  # type: ignore
    openai_api_base=settings.deepseek_base_url,  # type: ignore
)

DIRECT_REVIEW_PROMPT = """你是 CodeGuard 的精简代码审查器。只依据提供的 PR diff、相关生产代码和团队规范作结论，不要猜测未展示的实现。

输出必须是 JSON，不要 Markdown 或代码围栏。格式：
{
  "summary": "一句话结论",
  "issues": [{
    "severity": "critical|high|medium|low|info",
    "category": "security|quality|docs|other",
    "title": "不超过 25 字",
    "description": "一句具体说明",
    "file_path": "变更文件路径或 null",
    "line": "行号或 null",
    "evidence": "必须是从输入逐字摘取的短代码或事实",
    "fix": "一句可执行建议",
    "confidence": "verified|needs_confirmation"
  }],
  "coverage": ["quality"],
  "checked": ["已检查的项目"]
}

严格规则：
1. 只有能在输入中直接找到证据且会导致安全、数据正确性或运行失败的问题，才可标记 critical/high，并且 confidence 必须为 verified。
2. 只改测试时，先用相关生产代码核对业务规则；未提供生产代码时不得推测线上逻辑有 bug。
3. 不确定、依赖外部配置或仅是最佳实践的内容必须标记 needs_confirmation，且严重度最高为 medium。
4. 最多输出 3 个问题；没有直接问题时 issues 为空。不要把“魔法数字、国际化、注释”等泛化建议当作必须修改。
5. 金额、状态机、权限、SQL 相关结论必须写明输入中的直接证据，禁止自行假设百分比、门槛或业务规则。
"""


def review_directly(
    diff_content: str,
    route: ReviewRoute,
    context: str = "",
    source_context: str = "",
) -> StructuredReviewReport:
    """对小/中型 PR 只调用一次模型，返回结构化结果。"""
    messages = [
        SystemMessage(content=DIRECT_REVIEW_PROMPT),
        HumanMessage(
            content=f"""审查模式：{route.mode}；本次角色：{', '.join(route.reviewers)}；原因：{route.reason}

## PR Diff
```diff
{diff_content}
```

## 相关生产代码（仅在这里出现的内容可作为生产行为证据）
```text
{source_context or '未提供'}
```

## 团队规范（仅作参考，不可覆盖代码事实）
{context or '未提供'}
"""
        ),
    ]
    response = _llm.invoke(messages)
    report = parse_structured_report(response.content)
    if not report.coverage:
        report.coverage = route.coverage  # type: ignore[assignment]
    if not report.checked:
        report.checked = [f"审查模式：{route.reason}"]
    return report
