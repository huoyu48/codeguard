"""LLM-as-Judge 评测器。

判定某个 expected_issue 是否被 Agent 的报告所提及。
这是评测自由文本报告召回/准确率的标准做法 —— 单纯关键词匹配不可靠，
用独立的 LLM 调用做判定，输出结构化 JSON。
"""
from __future__ import annotations

import json
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.config import get_settings

settings = get_settings()

# Judge 用更低的 temperature 提升判定稳定性
judge_llm = ChatOpenAI(
    model=settings.deepseek_model,
    temperature=0.0,
    openai_api_key=settings.deepseek_api_key,  # type: ignore
    openai_api_base=settings.deepseek_base_url,  # type: ignore
)

JUDGE_SYSTEM_PROMPT = """你是一个严格的代码审查评测裁判。

你会收到：
1. 一段原始代码
2. 一个"预期问题"（expected_issue）—— 这是人工标注的、审查者【应该】发现的问题
3. 一份代码审查 Agent 生成的报告

你的任务：判断 Agent 的报告中是否【明确提到了】这个预期问题。

判定规则：
- 只有当报告内容确实针对该问题给出了描述、风险说明或修复建议时，才判定 detected=true
- 报告里泛泛而谈"建议改善代码质量"这种空话，不算检出
- 报告提到了问题但归类错误（比如把 SQL 注入说成 XSS），仍算 detected=true（关注"是否提到"而非"分类是否准确"）
- 报告完全没有触及该问题的任何方面，判定 detected=false

输出严格 JSON，不要任何额外文字：
{"detected": true/false, "evidence": "报告中原话（<=80字）", "reason": "判定理由（<=60字）"}"""

JUDGE_USER_TEMPLATE = """## 原始代码
```python
{code}
```

## 预期问题（人工标注）
- 类别: {category}
- 严重度: {severity}
- 关键词: {keyword}
- 描述: {description}

## Agent 报告
---
{report}
---

请判断 Agent 报告是否明确提到了上述预期问题。只输出 JSON。"""

# 兜底：JSON 解析失败时用的正则
_JSON_RE = re.compile(r"\{[^{}]*\"detected\"[^{}]*\}", re.DOTALL)


def judge_issue(code: str, expected_issue: dict[str, Any], report: str) -> dict[str, Any]:
    """判定单个 expected_issue 是否被 report 提及。

    返回:
        {"detected": bool, "evidence": str, "reason": str, "parse_ok": bool}
    """
    messages = [
        SystemMessage(content=JUDGE_SYSTEM_PROMPT),
        HumanMessage(
            content=JUDGE_USER_TEMPLATE.format(
                code=code,
                category=expected_issue["category"],
                severity=expected_issue["severity"],
                keyword=expected_issue["keyword"],
                description=expected_issue["description"],
                report=report,
            )
        ),
    ]
    try:
        resp = judge_llm.invoke(messages)
        content = resp.content if hasattr(resp, "content") else str(resp)
        return _parse_judge_response(content)
    except Exception as e:  # noqa: BLE001
        return {"detected": False, "evidence": "", "reason": f"judge 调用失败: {e}", "parse_ok": False}


def _parse_judge_response(content: str) -> dict[str, Any]:
    """解析 Judge 输出，带容错。"""
    # 先尝试直接解析
    try:
        data = json.loads(content)
        return _normalize(data)
    except json.JSONDecodeError:
        pass
    # 再尝试从文本里抠出 JSON 块
    m = _JSON_RE.search(content)
    if m:
        try:
            data = json.loads(m.group(0))
            return _normalize(data)
        except json.JSONDecodeError:
            pass
    # 实在解析不了：启发式 —— 文本里出现"是"/"提到"/"检出"倾向 true
    lowered = content.lower()
    heuristic = any(k in content for k in ["\"detected\": true", "detected=true", "是，", "提到了", "检出"])
    return {
        "detected": heuristic,
        "evidence": content[:80],
        "reason": "JSON 解析失败，启发式判定",
        "parse_ok": False,
    }


def _normalize(data: dict) -> dict[str, Any]:
    return {
        "detected": bool(data.get("detected", False)),
        "evidence": str(data.get("evidence", ""))[:200],
        "reason": str(data.get("reason", ""))[:200],
        "parse_ok": True,
    }


# ---------- 误报判定 ----------

FALSE_POSITIVE_PROMPT = """你是一个严格的代码审查评测裁判。

你会收到一段【本身没有问题的干净代码】和一份 Agent 生成的报告。
判断 Agent 是否【误报】了不存在的问题。

判定规则：
- 干净代码不应有 [严重] / [注入风险] / 高危 安全问题
- 报告中如出现 [严重] 或 [注入风险] 或明确指出高危安全漏洞，判定为误报 (false_positive=true)
- 报告只有 [建议] / [信息] 级别的轻微改进意见，不算误报 (false_positive=false)

输出严格 JSON：{"false_positive": true/false, "evidence": "原话<=80字", "reason": "理由<=60字"}"""


def judge_false_positive(code: str, report: str) -> dict[str, Any]:
    """对干净样本判定 Agent 是否误报。"""
    messages = [
        SystemMessage(content=FALSE_POSITIVE_PROMPT),
        HumanMessage(content=f"## 干净代码\n```python\n{code}\n```\n\n## Agent 报告\n---\n{report}\n---\n\n是否误报？只输出 JSON。"),
    ]
    try:
        resp = judge_llm.invoke(messages)
        content = resp.content if hasattr(resp, "content") else str(resp)
        try:
            data = json.loads(content)
            return {
                "false_positive": bool(data.get("false_positive", False)),
                "evidence": str(data.get("evidence", ""))[:200],
                "reason": str(data.get("reason", ""))[:200],
                "parse_ok": True,
            }
        except json.JSONDecodeError:
            m = _JSON_RE.search(content)
            if m:
                data = json.loads(m.group(0))
                return {
                    "false_positive": bool(data.get("false_positive", False)),
                    "evidence": str(data.get("evidence", ""))[:200],
                    "reason": str(data.get("reason", ""))[:200],
                    "parse_ok": True,
                }
            return {"false_positive": False, "evidence": "", "reason": "解析失败", "parse_ok": False}
    except Exception as e:  # noqa: BLE001
        return {"false_positive": False, "evidence": "", "reason": f"调用失败: {e}", "parse_ok": False}
