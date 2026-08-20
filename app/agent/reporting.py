"""结构化审查报告的解析与 Markdown 渲染。"""
from __future__ import annotations

import json
import re

from pydantic import ValidationError

from app.models.schemas import ReviewIssue, StructuredReviewReport


SEVERITY_RANK = {
    "critical": 0,
    "high": 1,
    "medium": 2,
    "low": 3,
    "info": 4,
}

SEVERITY_LABEL = {
    "critical": "严重",
    "high": "严重",
    "medium": "建议",
    "low": "建议",
    "info": "信息",
}

CATEGORY_LABEL = {
    "security": "安全",
    "quality": "质量",
    "docs": "文档",
    "other": "其他",
}


def parse_structured_report(raw: str) -> StructuredReviewReport:
    """从 LLM 输出中解析结构化报告，失败时回退到 Markdown 摘要解析。"""
    cleaned = _extract_json_object(raw)
    if cleaned:
        try:
            payload = json.loads(cleaned)
            return StructuredReviewReport.model_validate(payload)
        except (json.JSONDecodeError, ValidationError, TypeError, ValueError):
            pass
    return parse_markdown_report(raw)


def parse_markdown_report(markdown: str) -> StructuredReviewReport:
    """把旧版 Markdown 报告尽力转换为结构化报告。"""
    issues: list[ReviewIssue] = []
    highlights: list[str] = []
    summary_lines: list[str] = []
    current_section = ""

    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            current_section = line.strip("# ").lower()
            continue
        if line.startswith("*由"):
            continue

        issue_match = re.match(r"^[-*]\s*\[(严重|建议|信息|高|中|低)\]\s*(.+)$", line)
        if issue_match:
            label, text = issue_match.groups()
            severity = _severity_from_label(label)
            category = _guess_category(text)
            title, fix = _split_fix(text)
            issues.append(
                ReviewIssue(
                    severity=severity,
                    category=category,
                    title=title[:120],
                    description=text,
                    evidence=_extract_evidence(text),
                    fix=fix,
                )
            )
            continue

        if line.startswith(("-", "*")) and "亮点" in current_section:
            highlights.append(line.lstrip("-* ").strip())
        elif "总结" in current_section and not line.startswith("---"):
            summary_lines.append(line)

    summary = " ".join(summary_lines).strip() or _first_sentence(markdown)
    return StructuredReviewReport(
        summary=summary or "审查完成。",
        issues=dedupe_and_sort_issues(issues),
        highlights=highlights,
        coverage=_coverage_from_issues(issues),
    )


def render_markdown_report(report: StructuredReviewReport) -> str:
    """渲染为短报告：必须修改、可优化、已核查、待确认。"""
    issues = dedupe_and_sort_issues(report.issues)
    severe = [i for i in issues if i.severity in {"critical", "high"} and i.confidence == "verified"][:3]
    pending = [i for i in issues if i.confidence == "needs_confirmation"][:3]
    normal = [
        i for i in issues
        if i.severity not in {"critical", "high"} and i.confidence == "verified"
    ][:3]
    coverage = report.coverage or _coverage_from_issues(issues)

    conclusion = "建议修改后合并" if severe else "可合并"
    if not severe and (normal or pending):
        conclusion += "（有可选优化或待确认项）"

    lines = ["## CodeGuard 审查报告", "", "### 审查结论", conclusion, "", "### 必须修改"]
    lines.extend(_render_issue_lines(severe) or ["无"])
    lines.append("")
    lines.append("### 可优化")
    lines.extend(_render_issue_lines(normal) or ["无"])
    lines.append("")
    lines.append("### 已核查")
    checked = report.checked or [f"覆盖：{_format_coverage(coverage)}"]
    lines.extend([f"- {item}" for item in checked[:4]])
    lines.append("")
    lines.append("### 待确认")
    lines.extend(_render_issue_lines(pending) or ["无"])
    return "\n".join(lines)


def enforce_evidence_policy(
    report: StructuredReviewReport,
    evidence_source: str,
    *,
    test_only: bool = False,
) -> StructuredReviewReport:
    """防止模型把猜测写成严重问题。

    高严重度必须带有输入中可定位的证据；测试专属改动没有生产代码佐证时，
    不能据此断言线上实现存在缺陷。
    """
    uncertainty_words = ("可能", "推测", "无法确认", "需确认", "疑似", "暗示", "如果", "若")
    normalized_source = _normalize_for_evidence(evidence_source)
    normalized_issues: list[ReviewIssue] = []
    for issue in report.issues:
        item = issue.model_copy(deep=True)
        text = " ".join((item.title, item.description, item.fix))
        evidence_is_direct = bool(item.evidence.strip()) and _normalize_for_evidence(item.evidence) in normalized_source
        uncertain = any(word in text for word in uncertainty_words)
        if uncertain or not evidence_is_direct:
            item.confidence = "needs_confirmation"
        if item.severity in {"critical", "high"} and (
            item.confidence != "verified" or not evidence_is_direct or test_only
        ):
            item.severity = "medium"
            item.confidence = "needs_confirmation"
        normalized_issues.append(item)
    return report.model_copy(update={"issues": dedupe_and_sort_issues(normalized_issues)})


def dedupe_and_sort_issues(issues: list[ReviewIssue]) -> list[ReviewIssue]:
    """按核心字段去重，并按严重度排序。"""
    seen: set[tuple[str, str, str, str | None, int | None]] = set()
    unique: list[ReviewIssue] = []
    for issue in issues:
        key = (
            issue.severity,
            issue.category,
            re.sub(r"\s+", " ", issue.title.lower()).strip(),
            issue.file_path,
            issue.line,
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(issue)
    return sorted(unique, key=lambda i: (SEVERITY_RANK[i.severity], i.category, i.title))


def _render_issue_lines(issues: list[ReviewIssue]) -> list[str]:
    lines: list[str] = []
    for issue in issues:
        location = ""
        if issue.file_path and issue.line:
            location = f" ({issue.file_path}:{issue.line})"
        elif issue.file_path:
            location = f" ({issue.file_path})"

        detail = issue.description.strip()
        fix = issue.fix.strip()
        evidence = issue.evidence.strip()
        suffix_parts = []
        if evidence:
            suffix_parts.append(f"证据：`{evidence}`")
        if fix:
            suffix_parts.append(f"修复建议：{fix}")
        suffix = "；".join(suffix_parts)
        if suffix:
            detail = f"{detail}；{suffix}"
        prefix = "[待确认] " if issue.confidence == "needs_confirmation" else ""
        lines.append(f"- {prefix}[{CATEGORY_LABEL[issue.category]}] {issue.title}{location}：{detail}")
    return lines


def _extract_json_object(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return ""
    return text[start : end + 1]


def _severity_from_label(label: str) -> str:
    if label in {"严重", "高"}:
        return "high"
    if label in {"建议", "中"}:
        return "medium"
    if label == "低":
        return "low"
    return "info"


def _guess_category(text: str) -> str:
    security_words = ["注入", "漏洞", "密钥", "认证", "授权", "pickle", "eval", "yaml", "shell"]
    docs_words = ["docstring", "命名", "注释", "文档", "可读性", "魔法数字"]
    if any(word.lower() in text.lower() for word in security_words):
        return "security"
    if any(word.lower() in text.lower() for word in docs_words):
        return "docs"
    return "quality"


def _split_fix(text: str) -> tuple[str, str]:
    for marker in ["修复建议", "建议", "应使用", "改为"]:
        if marker in text:
            before, after = text.split(marker, 1)
            return before.strip(" ：:，,。") or text[:80], f"{marker}{after}".strip(" ：:")
    return text[:80], ""


def _extract_evidence(text: str) -> str:
    code_match = re.search(r"`([^`]+)`", text)
    if code_match:
        return code_match.group(1)
    call_match = re.search(r"([A-Za-z_][\w.]*\([^)]*\))", text)
    return call_match.group(1) if call_match else ""


def _coverage_from_issues(issues: list[ReviewIssue]) -> list[str]:
    categories = {issue.category for issue in issues}
    ordered = ["quality", "security", "docs", "other"]
    return [category for category in ordered if category in categories]


def _format_coverage(coverage: list[str]) -> str:
    if not coverage:
        return "质量/安全/文档"
    return "/".join(CATEGORY_LABEL.get(item, item) for item in coverage)


def _first_sentence(markdown: str) -> str:
    text = re.sub(r"[#*_`>-]", " ", markdown)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    return text[:200]


def _normalize_for_evidence(value: str) -> str:
    return re.sub(r"\s+", "", value).strip()
