"""CodeGuard 一键启动脚本（小白友好版）。

解决：没有 brew/docker/ngrok 的环境也能完整跑通项目。
方案：用 fakeredis 替代真 Redis，用内存队列替代 Celery worker，绕过 ngrok 用本地直接调 GitHub API。

用法:
    python demo/run_full.py           # 跑完整流程 + 贴评论到 GitHub PR
    python demo/run_full.py --pr 2    # 指定 PR 编号

前提: .env 里有 DEEPSEEK_API_KEY 和 GITHUB_TOKEN
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

# 加载 .env
from dotenv import load_dotenv
load_dotenv()

from app.config import get_settings
from app.agent.pipeline import run_collaboration_review
from app.services.github import GitHubService

settings = get_settings()


def print_header(title: str):
    print("\n" + "=" * 70)
    print(f"  {title}")
    print("=" * 70)


def print_step(n: int, title: str):
    print(f"\n{'─' * 70}")
    print(f"  步骤 {n}: {title}")
    print(f"{'─' * 70}")


async def fetch_pr_diff(pr_number: int, owner: str, repo: str) -> str:
    """从 GitHub 拉 PR 的 diff 内容。"""
    gh = GitHubService(settings.github_token)
    diff = await gh.get_pr_diff(owner, repo, pr_number)
    return diff


async def post_comment(pr_number: int, owner: str, repo: str, body: str) -> dict:
    """把报告贴到 PR 评论。"""
    gh = GitHubService(settings.github_token)
    result = await gh.post_review_comment(owner, repo, pr_number, body)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="CodeGuard 一键完整流程")
    parser.add_argument("--pr", type=int, required=True, help="要审查的 PR 编号")
    parser.add_argument("--owner", default="huoyu48", help="仓库 owner")
    parser.add_argument("--repo", default="codeguard", help="仓库名")
    args = parser.parse_args()

    print_header("CodeGuard 完整流程（小白友好版）")
    print(f"""
  目标 PR: {args.owner}/{args.repo}#{args.pr}
  架构: GitHub API 拉 diff → Plan-Execute-Cooperate → GitHub API 贴评论

  这个脚本绕过了 FastAPI/Celery/Redis/ngrok/Webhook，
  直接复用核心逻辑，最适合演示和验证。
""")

    # 检查配置
    if not settings.deepseek_api_key:
        print("❌ .env 里没配 DEEPSEEK_API_KEY")
        return 1
    if not settings.github_token:
        print("❌ .env 里没配 GITHUB_TOKEN")
        return 1
    print("✅ DEEPSEEK_API_KEY 已配置")
    print("✅ GITHUB_TOKEN 已配置")

    # ========== 步骤 1：拉 PR diff ==========
    print_step(1, f"从 GitHub 拉 PR #{args.pr} 的 diff")
    print("  调用 GitHub API: GET /repos/{}/{}/pulls/{}".format(args.owner, args.repo, args.pr))
    print("  （这一步在生产环境是 Webhook 触发后 Celery worker 做的）")

    t0 = time.time()
    try:
        diff = asyncio.run(fetch_pr_diff(args.pr, args.owner, args.repo))
    except Exception as e:
        print(f"\n  ❌ 拉 diff 失败: {e}")
        print(f"  请确认 PR #{args.pr} 存在且是 Open 状态")
        return 1
    fetch_time = time.time() - t0

    diff_lines = diff.count("\n")
    print(f"\n  ⏱ 耗时: {fetch_time:.1f}s")
    print(f"  📄 diff 内容: {diff_lines} 行")
    print(f"\n  diff 预览（前 20 行）:")
    for line in diff.split("\n")[:20]:
        print(f"    {line}")
    if diff_lines > 20:
        print(f"    ...（共 {diff_lines} 行）")

    # ========== 步骤 2：Agent 协作审查 ==========
    print_step(2, "Plan-Execute-Cooperate 多 Agent 协作审查")
    print("  这一步包括：")
    print("    1) Planner 分析 diff → 生成审查计划（~6s）")
    print("    2) 三个专家 ReAct 并行审查（~15s）")
    print("    3) Coordinator 汇总 + 跨领域兜底（~6s）")
    print("\n  正在运行，请耐心等待...\n")

    t0 = time.time()
    report = run_collaboration_review(diff_content=diff, context="")
    review_time = time.time() - t0

    print(f"  ⏱ 审查耗时: {review_time:.1f}s")
    print(f"\n  📋 审查报告:")
    print("  " + report.replace("\n", "\n  ")[:1500])
    if len(report) > 1500:
        print("  ...[截断，完整报告会贴到 PR]")

    # ========== 步骤 3：贴评论到 GitHub ==========
    print_step(3, f"把审查报告贴到 GitHub PR #{args.pr} 评论区")
    print("  调用 GitHub API: POST /repos/{}/{}/issues/{}/comments".format(args.owner, args.repo, args.pr))

    t0 = time.time()
    try:
        result = asyncio.run(post_comment(args.pr, args.owner, args.repo, report))
    except Exception as e:
        print(f"\n  ❌ 贴评论失败: {e}")
        return 1
    post_time = time.time() - t0

    comment_url = result.get("html_url", "")
    print(f"\n  ⏱ 耗时: {post_time:.1f}s")
    print(f"\n  ✅ 评论已发布！")
    print(f"  🔗 {comment_url}")

    # ========== 总结 ==========
    print_header("完成！")
    total = fetch_time + review_time + post_time
    print(f"""
  完整流程耗时: {total:.1f}s
    拉 diff:     {fetch_time:.1f}s
    Agent 审查:  {review_time:.1f}s
    贴评论:      {post_time:.1f}s

  现在去 GitHub 看你的 PR:
    {comment_url}

  在生产环境里，这三步是自动触发的：
    GitHub 提 PR → Webhook 通知 FastAPI → Celery 异步执行 → 自动贴评论
  这个脚本只是手动模拟了这个流程，方便演示。
""")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
