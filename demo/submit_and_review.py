"""CodeGuard 一键提交代码并触发审查（支持单文件 / 多文件 / 目录）。

用法:
    # 单文件
    python demo/submit_and_review.py your_code.py

    # 多文件（全部推到同一分支，建一个 PR 统一审查）
    python demo/submit_and_review.py file1.py file2.py file3.py

    # 整个目录（递归收集 .py 文件）
    python demo/submit_and_review.py my_project/

    # 混合：文件 + 目录
    python demo/submit_and_review.py main.py utils/ config.py

    # 指定分支名
    python demo/submit_and_review.py your_code.py --branch feat/my-change

    # 只审查已存在的 PR（不提交新代码）
    python demo/submit_and_review.py --review-only 1

流程:
    1. 收集所有代码文件（支持多文件 / 目录递归）
    2. 在 GitHub 创建新分支
    3. 把所有文件推到新分支
    4. 创建 PR（base=main, head=新分支）
    5. 拉取 PR 的完整 diff（包含所有文件改动）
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

# 支持的代码文件后缀
CODE_EXTENSIONS = {".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".go", ".rs",
                   ".c", ".cpp", ".h", ".hpp", ".cs", ".rb", ".php", ".swift",
                   ".kt", ".scala", ".sh", ".sql", ".yaml", ".yml", ".json"}


def print_header(title: str):
    print("\n" + "=" * 70)
    print(f"  {title}")
    print("=" * 70)


def print_step(n: int, title: str):
    print(f"\n{'─' * 70}")
    print(f"  步骤 {n}: {title}")
    print(f"{'─' * 70}")


def collect_code_files(paths: list[str]) -> list[Path]:
    """收集所有要提交的代码文件。

    支持文件路径、目录路径（递归）、混合输入。
    去重并保持稳定顺序。
    """
    collected: list[Path] = []
    seen: set[Path] = set()

    for p in paths:
        path = Path(p).resolve()
        if path.is_file():
            if path not in seen:
                collected.append(path)
                seen.add(path)
        elif path.is_dir():
            for ext in CODE_EXTENSIONS:
                for f in sorted(path.rglob(f"*{ext}")):
                    # 跳过 __pycache__、.venv、node_modules、.git 等
                    parts = f.parts
                    if any(skip in parts for skip in
                           ("__pycache__", ".venv", "node_modules", ".git",
                            ".workbuddy", ".codebuddy", "chroma_data")):
                        continue
                    if f not in seen:
                        collected.append(f)
                        seen.add(f)
        else:
            print(f"  ⚠️ 跳过不存在的路径: {p}")

    return collected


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
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(
                f"{self.BASE_URL}/repos/{owner}/{repo}/git/ref/heads/main",
                headers=self.headers,
            )
            resp.raise_for_status()
            return resp.json()["object"]["sha"]

    async def create_branch(self, owner: str, repo: str, branch: str, sha: str):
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
        encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.put(
                f"{self.BASE_URL}/repos/{owner}/{repo}/contents/{path}",
                headers=self.headers,
                json={"message": message, "content": encoded, "branch": branch},
            )
            resp.raise_for_status()
            return resp.json()

    async def create_pr(
        self, owner: str, repo: str, title: str, body: str, head: str, base: str = "main"
    ) -> dict:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.BASE_URL}/repos/{owner}/{repo}/pulls",
                headers=self.headers,
                json={"title": title, "body": body, "head": head, "base": base},
            )
            resp.raise_for_status()
            return resp.json()

    async def get_pr_diff(self, owner: str, repo: str, pr_number: int) -> str:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(
                f"{self.BASE_URL}/repos/{owner}/{repo}/pulls/{pr_number}",
                headers={**self.headers, "Accept": "application/vnd.github.v3.diff"},
            )
            resp.raise_for_status()
            return resp.text

    async def post_comment(self, owner: str, repo: str, pr_number: int, body: str) -> dict:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(
                f"{self.BASE_URL}/repos/{owner}/{repo}/issues/{pr_number}/comments",
                headers=self.headers,
                json={"body": body},
            )
            resp.raise_for_status()
            return resp.json()


async def submit_and_review(
    code_paths: list[str],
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
        print_header(f"CodeGuard 审查模式 — PR #{review_only_pr}")
        print(f"  跳过提交步骤，直接审查已存在的 PR #{review_only_pr}")
        pr_number = review_only_pr
        pr_url = f"https://github.com/{owner}/{repo}/pull/{pr_number}"
        fetch_time = review_time = post_time = 0.0  # 后面填充
    else:
        # ========== 收集代码文件 ==========
        files = collect_code_files(code_paths)
        if not files:
            print("❌ 没有找到任何代码文件")
            print(f"  输入: {code_paths}")
            print(f"  支持的后缀: {', '.join(sorted(CODE_EXTENSIONS))}")
            return 1

        # 准备提交路径：统一放到 submissions/ 下，保留相对结构
        def to_submission_path(f: Path) -> str:
            rel = f
            # 尝试找到相对路径，去掉前面的绝对前缀
            try:
                rel = f.relative_to(Path.cwd())
            except ValueError:
                pass
            return f"submissions/{rel}"

        submission_paths = [to_submission_path(f) for f in files]

        if not branch:
            ts = int(time.time())
            branch = f"review/batch-{ts}"

        is_batch = len(files) > 1
        mode_label = f"批量审查 {len(files)} 个文件" if is_batch else f"审查 {files[0].name}"

        print_header(f"CodeGuard 一键提交 + 审查（{mode_label}）")
        print(f"""
  代码文件 ({len(files)} 个):""")
        for f, sp in zip(files, submission_paths):
            print(f"    {f}  →  {sp}")
        print(f"""
  目标仓库: {owner}/{repo}
  新分支:   {branch}
  基分支:   main
  模式:     {'批量（所有文件推到同一分支，建一个 PR 统一审查）' if is_batch else '单文件'}

  接下来会自动完成:
    1. 在 GitHub 创建新分支 {branch}
    2. 把 {len(files)} 个文件推到新分支
    3. 创建 PR (base=main, head={branch})
    4. 拉取 PR 完整 diff（含所有文件改动）
    5. Agent 协作审查
    6. 把审查报告贴到 PR 评论区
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

        # ========== 步骤 2：推所有文件 ==========
        print_step(2, f"把 {len(files)} 个文件推到分支 {branch}")
        t0 = time.time()
        pushed = 0
        failed = []
        for f, sp in zip(files, submission_paths):
            try:
                content = f.read_text(encoding="utf-8")
                await gh.create_file(
                    owner, repo, branch,
                    path=sp,
                    content=content,
                    message=f"Add {f.name} for CodeGuard review",
                )
                print(f"  ✅ {sp}")
                pushed += 1
            except Exception as e:
                print(f"  ❌ {sp}: {e}")
                failed.append(sp)
        if failed:
            print(f"\n  ⚠️ {len(failed)} 个文件提交失败: {failed}")
        if pushed == 0:
            print("  ❌ 没有文件提交成功，退出")
            return 1
        print(f"  ⏱ {time.time() - t0:.1f}s")
        print(f"  📊 成功 {pushed}/{len(files)}")

        # ========== 步骤 3：创建 PR ==========
        print_step(3, "创建 Pull Request")
        t0 = time.time()
        if is_batch:
            pr_title = f"[CodeGuard审查] 批量提交 {len(files)} 个文件"
            file_list = "\n".join(f"- `{sp}`" for sp in submission_paths)
            pr_body = (
                f"## 待审查代码（{len(files)} 个文件）\n\n"
                f"{file_list}\n\n"
                f"由 CodeGuard 一键提交脚本自动创建，等待 AI 审查。\n\n"
                f"---\n"
                f"_此 PR 由 `demo/submit_and_review.py` 自动创建_"
            )
        else:
            pr_title = f"[CodeGuard审查] {files[0].name}"
            pr_body = (
                f"## 待审查代码\n\n"
                f"文件: `{submission_paths[0]}`\n\n"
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
    print_step(4, f"拉取 PR #{pr_number} 的完整 diff")
    t0 = time.time()
    try:
        diff = await gh.get_pr_diff(owner, repo, pr_number)
    except Exception as e:
        print(f"  ❌ 拉 diff 失败: {e}")
        return 1
    fetch_time = time.time() - t0
    diff_lines = diff.count("\n")
    # 统计 diff 里涉及多少个文件
    file_count = diff.count("diff --git ")
    print(f"  ⏱ {fetch_time:.1f}s")
    print(f"  📄 diff: {diff_lines} 行，涉及 {file_count} 个文件")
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
        description="CodeGuard 一键提交代码 + 触发审查（支持多文件/目录）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  # 单文件
  python demo/submit_and_review.py my_code.py

  # 多文件（全部推到同一分支，建一个 PR 统一审查）
  python demo/submit_and_review.py file1.py file2.py file3.py

  # 整个目录（递归收集代码文件）
  python demo/submit_and_review.py my_project/

  # 混合：文件 + 目录
  python demo/submit_and_review.py main.py utils/ config.py

  # 指定分支名
  python demo/submit_and_review.py your_code.py --branch feat/fix-bug

  # 只审查已存在的 PR（不提交新代码）
  python demo/submit_and_review.py --review-only 1

  # 指定仓库
  python demo/submit_and_review.py your_code.py --owner yourname --repo yourrepo
""",
    )
    parser.add_argument("code", nargs="*", help="要提交的代码文件/目录路径（支持多个）")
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
        parser.error("要么提供代码文件/目录路径，要么用 --review-only PR_NUMBER")

    return asyncio.run(
        submit_and_review(
            code_paths=args.code,
            branch=args.branch,
            owner=args.owner,
            repo=args.repo,
            review_only_pr=args.review_only,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
