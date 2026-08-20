"""API 请求/响应模型"""
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Literal


class WebhookPayload(BaseModel):
    """GitHub Webhook 载荷（简化版）"""
    action: str
    number: int | None = None
    repository: dict = Field(default_factory=dict)
    pull_request: dict | None = None


class ReviewRequest(BaseModel):
    """审查请求"""
    repo_owner: str
    repo_name: str
    pr_number: int
    diff_content: str
    source_context: str = ""
    language: str = "python"


class ReviewResult(BaseModel):
    """审查结果"""
    review_id: str
    pr_number: int
    status: str  # "pending" | "completed" | "failed"
    summary: str = ""
    issues_found: int = 0
    created_at: datetime = Field(default_factory=datetime.now)


Severity = Literal["critical", "high", "medium", "low", "info"]
IssueCategory = Literal["security", "quality", "docs", "other"]
IssueConfidence = Literal["verified", "needs_confirmation"]


class ReviewIssue(BaseModel):
    """结构化审查问题，便于评测、去重、排序和渲染。"""

    severity: Severity
    category: IssueCategory
    title: str
    description: str
    file_path: str | None = None
    line: int | None = Field(default=None, ge=1)
    evidence: str = ""
    fix: str = ""
    confidence: IssueConfidence = "needs_confirmation"


class StructuredReviewReport(BaseModel):
    """结构化审查报告。外部可渲染为 Markdown，内部可直接做指标统计。"""

    summary: str
    issues: list[ReviewIssue] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)
    coverage: list[IssueCategory] = Field(default_factory=list)
    checked: list[str] = Field(default_factory=list)
