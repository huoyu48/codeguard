"""CodeGuard 一键提交代码并触发审查（小白友好版）。

用法:
    python demo/submit_and_review.py your_code.py
    python demo/submit_and_review.py your_code.py --branch feat/my-change
    python demo/submit_and_review.py your_code.py --review-only   # 只审查不提交

流程:
    1. 读取你的代码文件
    2. 在 GitHub 创建新分支
    3. 把代码文件推到新分支
    4. 创建 PR（base=main, head=新分支）
    5. 拉取 PR 的 diff
    6. Plan-Execute-Cooperate 多 Agent 协作审查
    7. 把审查报告贴到 PR 评论区

前提: .env 里有 DEEPSEEK_API_KEY 和 GITHUB_TOKEN
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import os
import sys
import time
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

from dotenv import load_dotenv
load_dotenv()

from app.config import get_settings
from app.agent.pipeline import run_collaboration_review

settings = get_settings()

DEFAULT_OWNER = "huoyu48"
DEFAULT_REPO = "codeguard"


def print_header(title: str):
    print("\n" + "=" * 70)
    print(f"  {title}")
    print("=" * 70)


def print_step(n: int, title: str):
    print(f"\n{'─' * 70}")
    print(f"  步骤 {n}: {title}")
    print(f"{'─' * 70}")


class GitHubAPI:
    """轻量 GitHub API 封装，用于提交代码和创建 PR。"""

    BASE_URL = "https://api.github.com"

    def __init__(self, token: str):
        self.token = token
        self.headers = {
            "Authorization": f"token {token}",
            "Accept": "application/vnd.github.v3+json",
        }

    async def get_main_sha(self, owner: str, repo: str) -> str:
        """获取 main 分支最新 commit 的 sha。"""
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(
                f"{self.BASE_URL}/repos/{owner}/{repo}/git/ref/heads/main",
                headers=self.headers,
            )
            resp.raise_for_status()
            return resp.json()["object"]["sha"]

    async def create_branch(self, owner: str, repo: str, branch: str, sha: str):
        """基于指定 sha 创建新分支。"""
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.BASE_URL}/repos/{owner}/{repo}/git/refs",
                headers=self.headers,
                json={"ref": f"refs/heads/{branch}", "sha": sha},
            )
            resp.raise_for_status()
            return resp.json()

    async def create_file(
        self, owner: str, repo: str, branch: str, path: str, content: str, message: str
    ) -> dict:
        """在指定分支创建文件。"""
        encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.put(
                f"{self.BASE_URL}/repos/{owner}/{repo}/contents/{path}",
                headers=self.headers,
                json={
                    "message": message,
                    "content": encoded,
                    "branch": branch,
                },
            )
            resp.raise_for_status()
            return resp.json()

    async def create_pr(
        self, owner: str, repo: str, title: str, body: str, head: str, base: str = "main"
    ) -> dict:
        """创建 Pull Request。"""
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.BASE_URL}/repos/{owner}/{repo}/pulls",
                headers=self.headers,
                json={"title": title, "body": body, "head": head, "base": base},
            )
            resp.raise_for_status()
            return resp.json()

    async def get_pr_diff(self, owner: str, repo: str, pr_number: int) -> str:
        """获取 PR 的 diff 内容。"""
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(
                f"{self.BASE_URL}/repos/{owner}/{repo}/pulls/{pr_number}",
                headers={**self.headers, "Accept": "application/vnd.github.v3.diff"},
            )
            resp.raise_for_status()
            return resp.text

    async def post_comment(self, owner: str, repo: str, pr_number: int, body: str) -> dict:
        """在 PR 发布评论。"""
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.BASE_URL}/repos/{owner}/{repo}/issues/{pr_number}/comments",
                headers=self.headers,
                json={"body": body},
            )
            resp.raise_for_status()
            return resp.json()


async def submit_and_review(
    code_path: str,
    branch: str | None,
    owner: str,
    repo: str,
    review_only_pr: int | None,
):
    if not settings.deepseek_api_key:
        print("❌ .env 里没配 DEEPSEEK_API_KEY")
        return 1
    if not settings.github_token:
        print("❌ .env 里没配 GITHUB_TOKEN")
        return 1

    gh = GitHubAPI(settings.github_token)

    # ========== 模式判断 ==========
    if review_only_pr is not None:
        # 只审查模式：跳过提交步骤，直接审查指定 PR
        print_header(f"CodeGuard 审查模式 — PR #{review_only_pr}")
        print(f"  跳过提交步骤，直接审查已存在的 PR #{review_only_pr}")
        pr_number = review_only_pr
        pr_url = f"https://github.com/{owner}/{repo}/pull/{pr_number}"
    else:
        # 完整模式：提交代码 + 创建 PR + 审查
        code_file = Path(code_path).resolve()
        if not code_file.is_file():
            print(f"❌ 找不到代码文件: {code_file}")
            return 1

        code_content = code_file.read_text(encoding="utf-8")
        file_name = code_file.name

        if not branch:
            ts = int(time.time())
            branch = f"review/{file_name.replace('.', '-')}-{ts}"

        print_header("CodeGuard 一键提交 + 审查")
        print(f"""
  代码文件: {code_file}
  文件名:   {file_name}
  目标仓库: {owner}/{repo}
  新分支:   {branch}
  基分支:   main

  接下来会自动完成:
    1. 在 GitHub 创建新分支 {branch}
    2. 把 {file_name} 推到新分支
    3. 创建 PR (base=main, head={branch})
    4. Agent 协作审查
    5. 把审查报告贴到 PR 评论区
""")

        # ========== 步骤 1：创建分支 ==========
        print_step(1, f"在 GitHub 创建新分支 {branch}")
        t0 = time.time()
        try:
            main_sha = await gh.get_main_sha(owner, repo)
            print(f"  main 分支最新 commit: {main_sha[:7]}")
            await gh.create_branch(owner, repo, branch, main_sha)
            print(f"  ✅ 分支 {branch} 创建成功")
        except Exception as e:
            print(f"  ❌ 创建分支失败: {e}")
            return 1
        print(f"  ⏱ {time.time() - t0:.1f}s")

        # ========== 步骤 2：推代码 ==========
        print_step(2, f"把 {file_name} 推到分支 {branch}")
        t0 = time.time()
        try:
            await gh.create_file(
                owner, repo, branch,
                path=f"submissions/{file_name}",
                content=code_content,
                message=f"Add {file_name} for CodeGuard review",
            )
            print(f"  ✅ 文件已提交: submissions/{file_name}")
        except Exception as e:
            print(f"  ❌ 提交文件失败: {e}")
            return 1
        print(f"  ⏱ {time.time() - t0:.1f}s")

        # ========== 步骤 3：创建 PR ==========
        print_step(3, "创建 Pull Request")
        t0 = time.time()
        pr_title = f"[CodeGuard审查] {file_name}"
        pr_body = (
            f"## 待审查代码\n\n"
            f"文件: `submissions/{file_name}`\n\n"
            f"由 CodeGuard 一键提交脚本自动创建，等待 AI 审查。\n\n"
            f"---\n"
            f"_此 PR 由 `demo/submit_and_review.py` 自动创建_"
        )
        try:
            pr_data = await gh.create_pr(
                owner, repo, pr_title, pr_body, head=branch, base="main"
            )
            pr_number = pr_data["number"]
            pr_url = pr_data["html_url"]
            print(f"  ✅ PR #{pr_number} 创建成功")
            print(f"  🔗 {pr_url}")
        except Exception as e:
            print(f"  ❌ 创建 PR 失败: {e}")
            print(f"  分支已推上去，可手动去 GitHub 创建 PR")
            return 1
        print(f"  ⏱ {time.time() - t0:.1f}s")

    # ========== 步骤 4：拉 diff ==========
    print_step(4, f"拉取 PR #{pr_number} 的 diff")
    t0 = time.time()
    try:
        diff = await gh.get_pr_diff(owner, repo, pr_number)
    except Exception as e:
        print(f"  ❌ 拉 diff 失败: {e}")
        return 1
    fetch_time = time.time() - t0
    diff_lines = diff.count("\n")
    print(f"  ⏱ {fetch_time:.1f}s")
    print(f"  📄 diff: {diff_lines} 行")
    print(f"\n  diff 预览（前 15 行）:")
    for line in diff.split("\n")[:15]:
        print(f"    {line}")
    if diff_lines > 15:
        print(f"    ...（共 {diff_lines} 行）")

    # ========== 步骤 5：Agent 协作审查 ==========
    print_step(5, "Plan-Execute-Cooperate 多 Agent 协作审查")
    print("  1) Planner 分析 diff → 生成审查计划（~6s）")
    print("  2) 三个专家 ReAct 并行审查（~15s）")
    print("  3) Coordinator 汇总 + 跨领域兜底（~6s）")
    print("\n  正在运行，请耐心等待...\n")

    t0 = time.time()
    report = run_collaboration_review(diff_content=diff, context="")
    review_time = time.time() - t0

    print(f"  ⏱ 审查耗时: {review_time:.1f}s")
    print(f"\n  📋 审查报告（前 1200 字）:")
    print("  " + report.replace("\n", "\n  ")[:1200])
    if len(report) > 1200:
        print("  ...[截断，完整报告会贴到 PR]")

    # ========== 步骤 6：贴评论 ==========
    print_step(6, f"把审查报告贴到 PR #{pr_number} 评论区")
    t0 = time.time()
    try:
        result = await gh.post_comment(owner, repo, pr_number, report)
    except Exception as e:
        print(f"  ❌ 贴评论失败: {e}")
        return 1
    post_time = time.time() - t0
    comment_url = result.get("html_url", "")
    print(f"  ⏱ {post_time:.1f}s")
    print(f"\n  ✅ 评论已发布！")
    print(f"  🔗 {comment_url}")

    # ========== 总结 ==========
    print_header("完成！")
    print(f"""
  PR: {pr_url}
  评论: {comment_url}

  整个流程:
    1) 创建分支 + 推代码 + 建 PR  →  自动完成
    2) 拉 diff                    →  {fetch_time:.1f}s
    3) Agent 协作审查              →  {review_time:.1f}s
    4) 贴评论                      →  {post_time:.1f}s

  现在去 GitHub 看你的 PR 和审查评论:
    {pr_url}

  生产环境里，你只要在 GitHub 正常提 PR，
  Webhook 会自动触发上面 2-4 步，不需要手动跑脚本。
""")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="CodeGuard 一键提交代码 + 触发审查",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 提交一个文件并触发审查
  python demo/submit_and_review.py my_code.py

  # 指定分支名
  python demo/submit_and_review.py my_code.py --branch feat/fix-bug

  # 只审查已存在的 PR（不提交新代码）
  python demo/submit_and_review.py --review-only 1

  # 指定仓库
  python demo/submit_and_review.py my_code.py --owner yourname --repo yourrepo
""",
    )
    parser.add_argument("code", nargs="?", help="要提交的代码文件路径")
    parser.add_argument("--branch", help="新分支名（默认自动生成）")
    parser.add_argument("--owner", default=DEFAULT_OWNER, help="仓库 owner")
    parser.add_argument("--repo", default=DEFAULT_REPO, help="仓库名")
    parser.add_argument(
        "--review-only",
        type=int,
        metavar="PR_NUMBER",
        help="跳过提交步骤，直接审查指定 PR",
    )
    args = parser.parse_args()

    if args.review_only is None and not args.code:
        parser.error("要么提供代码文件路径，要么用 --review-only PR_NUMBER")

    return asyncio.run(
        submit_and_review(
            code_path=args.code,
            branch=args.branch,
            owner=args.owner,
            repo=args.repo,
            review_only_pr=args.review_only,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
