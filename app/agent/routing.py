"""根据 PR 变更范围选择审查深度，避免小改动触发完整多 Agent 流水线。"""
from __future__ import annotations

from dataclasses import dataclass
import re


SENSITIVE_PATH_WORDS = (
    "payment", "pay", "refund", "order", "auth", "login", "jwt", "token",
    "permission", "tenant", "security", "sql", "mapper", "repository", "migration",
)
TEST_PATH_MARKERS = ("/test/", "tests/", "__tests__", ".spec.", ".test.")
DOC_SUFFIXES = (".md", ".rst", ".txt", ".adoc")


@dataclass(frozen=True)
class ReviewRoute:
    """一次审查实际运行的角色及其原因。"""

    mode: str
    reviewers: tuple[str, ...]
    reason: str
    changed_files: tuple[str, ...]

    @property
    def coverage(self) -> list[str]:
        mapping = {"code": "quality", "security": "security", "docs": "docs"}
        return [mapping[reviewer] for reviewer in self.reviewers]


def changed_files_from_diff(diff_content: str) -> tuple[str, ...]:
    """从 unified diff 中提取实际变更文件路径。"""
    files: list[str] = []
    for line in diff_content.splitlines():
        if not line.startswith("+++ b/"):
            continue
        path = line.removeprefix("+++ b/").strip()
        if path != "/dev/null" and path not in files:
            files.append(path)
    return tuple(files)


def choose_review_route(diff_content: str) -> ReviewRoute:
    """按路径、风险词和变更量分流。

    小改动只跑一个直接审查器；支付、鉴权、SQL 等敏感改动才增加安全审查；
    大改动才进入完整的 Plan-Execute-Cooperate 流水线。
    """
    files = changed_files_from_diff(diff_content)
    lowered_paths = " ".join(files).lower()
    changed_lines = sum(
        1
        for line in diff_content.splitlines()
        if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
    )

    if files and all(path.lower().endswith(DOC_SUFFIXES) for path in files):
        return ReviewRoute("docs", ("docs",), "仅修改文档，执行文档审查", files)

    if files and all(any(marker in path.lower() for marker in TEST_PATH_MARKERS) for path in files):
        return ReviewRoute("test", ("code",), "仅修改测试，结合相关生产代码核对断言", files)

    if any(word in lowered_paths for word in SENSITIVE_PATH_WORDS):
        if changed_lines <= 160:
            return ReviewRoute("sensitive", ("code", "security"), "涉及支付、鉴权、订单或数据访问", files)
        return ReviewRoute("full", ("code", "security", "docs"), "敏感且变更范围较大", files)

    if changed_lines <= 80:
        return ReviewRoute("simple", ("code",), "小范围代码变更，使用单审查器", files)

    return ReviewRoute("full", ("code", "security", "docs"), "变更范围较大，执行完整协作审查", files)


def related_source_paths(diff_content: str) -> list[str]:
    """从测试 diff 提取被调用的 Java/Python 实现类，供任务层拉取生产代码。"""
    files = changed_files_from_diff(diff_content)
    if not files or not all(any(marker in path.lower() for marker in TEST_PATH_MARKERS) for path in files):
        return []

    paths: list[str] = []
    package_match = re.search(r"^\+?\s*package\s+([\w.]+)", diff_content, re.MULTILINE)
    package_path = package_match.group(1).replace(".", "/") if package_match else ""

    # Java 测试中常见的 ServiceImpl.method(...) 调用。
    for class_name in re.findall(r"\b([A-Z][A-Za-z0-9_]*(?:Service|ServiceImpl|Controller|Repository|Mapper|Handler))\s*\.", diff_content):
        if package_path:
            candidate = f"src/main/java/{package_path}/{class_name}.java"
            if candidate not in paths:
                paths.append(candidate)

    # Python 测试中的 from app.foo import Service / Service.method 调用。
    for module in re.findall(r"^\+?\s*from\s+([\w.]+)\s+import", diff_content, re.MULTILINE):
        candidate = module.replace(".", "/") + ".py"
        if candidate not in paths:
            paths.append(candidate)
    return paths[:3]
