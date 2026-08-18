"""结构化审查报告测试。"""
from app.agent.reporting import parse_structured_report, render_markdown_report
from app.models.schemas import ReviewIssue, StructuredReviewReport


def test_parse_structured_report_accepts_json_and_dedupes_on_render():
    raw = """
{
  "summary": "存在一个高危 SQL 注入问题。",
  "issues": [
    {
      "severity": "high",
      "category": "security",
      "title": "SQL 注入",
      "description": "f-string 拼接 SQL 会让用户输入进入查询语句",
      "file_path": "app.py",
      "line": 12,
      "evidence": "f\\"SELECT * FROM users WHERE id = {user_id}\\"",
      "fix": "改用参数化查询"
    },
    {
      "severity": "high",
      "category": "security",
      "title": "SQL 注入",
      "description": "重复问题",
      "file_path": "app.py",
      "line": 12,
      "evidence": "f-string",
      "fix": "参数化"
    }
  ],
  "highlights": ["拆分清晰"],
  "coverage": ["security"]
}
"""

    report = parse_structured_report(raw)
    markdown = render_markdown_report(report)

    assert report.summary.startswith("存在一个高危")
    assert markdown.count("[严重]") == 1
    assert "app.py:12" in markdown
    assert "改用参数化查询" in markdown


def test_parse_markdown_fallback_extracts_issue():
    raw = """
## 审查总结
整体可读，但有安全问题。

## 发现的问题
- [严重] SQL 注入：`execute(f"SELECT {user_id}")`，修复建议：使用参数化查询
"""

    report = parse_structured_report(raw)

    assert len(report.issues) == 1
    assert report.issues[0].severity == "high"
    assert report.issues[0].category == "security"
    assert "execute" in report.issues[0].evidence


def test_render_markdown_report_keeps_empty_sections_readable():
    report = StructuredReviewReport(
        summary="未发现明显问题。",
        issues=[],
        highlights=["代码结构简单"],
        coverage=["quality", "security", "docs"],
    )

    markdown = render_markdown_report(report)

    assert "### 严重问题\n无" in markdown
    assert "### 一般问题\n无" in markdown
    assert "质量/安全/文档" in markdown


def test_render_markdown_report_sorts_severity():
    report = StructuredReviewReport(
        summary="发现多个问题。",
        issues=[
            ReviewIssue(
                severity="low",
                category="docs",
                title="缺少 docstring",
                description="公共函数缺少 docstring",
            ),
            ReviewIssue(
                severity="critical",
                category="security",
                title="命令注入",
                description="shell=True 处理用户输入",
            ),
        ],
    )

    markdown = render_markdown_report(report)

    assert markdown.index("命令注入") < markdown.index("缺少 docstring")
