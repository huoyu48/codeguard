"""CodeGuard 面试演示脚本。

一键展示完整工作流程：Planner 规划 → 三专家 ReAct 并行 → Coordinator 汇总。
用项目自带的 examples/insecure_api.py（含多个安全漏洞）作为演示输入。

用法:
    python demo/run_demo.py              # 完整协作流程演示
    python demo/run_demo.py --solo       # 对比 solo 模式
    python demo/run_demo.py --step       # 逐步演示（每步暂停按回车继续）
    python demo/run_demo.py --post-to-github --pr 2
                                        # 跑完流程后直接把报告贴到 GitHub PR 评论
                                        # 不需要启动 FastAPI/Celery/Redis/ngrok/Webhook

面试演示建议：
    1. 先讲架构图（docs/改进记录-协作架构.md 里的图）
    2. 跑 python demo/run_demo.py --step 逐步演示
    3. 展示评测对比数据
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.config import get_settings
from app.agent.planner import make_plan
from app.agent.coordinator import coordinate
from app.agent.code_reviewer import review_code
from app.agent.security_scanner import scan_security
from app.agent.doc_reviewer import review_docs

settings = get_settings()

# 演示用代码：项目自带的 insecure_api.py，含多个真实漏洞
DEMO_CODE_PATH = PROJECT_ROOT / "examples" / "insecure_api.py"


def load_demo_code() -> str:
    with open(DEMO_CODE_PATH, encoding="utf-8") as f:
        return f.read()


def print_header(title: str):
    print("\n" + "=" * 70)
    print(f"  {title}")
    print("=" * 70)


def print_step(title: str):
    print(f"\n{'─' * 70}")
    print(f"  ▶ {title}")
    print(f"{'─' * 70}")


def pause(step_mode: bool):
    if step_mode:
        input("\n  [按回车继续] ")


def run_coop_demo(code: str, step_mode: bool = False) -> str:
    """完整协作流程演示。"""
    print_header("CodeGuard 演示：Plan-Execute-Cooperate")
    print(f"""
  演示输入：examples/insecure_api.py（含多个安全漏洞）
  架构：Planner → 三专家 ReAct 并行 → Coordinator 汇总

  代码预览：
  {chr(10).join('  ' + line for line in code.split(chr(10))[:12])}
  ...（共 {len(code.split(chr(10)))} 行）
""")

    # ========== 第一层：Planner ==========
    pause(step_mode)
    print_step("第一层 PLAN：Planner 分析 diff，生成审查计划")
    print("  Planner Agent 正在分析代码特征，生成审查计划...")

    t0 = time.time()
    plan = make_plan(code)
    plan_time = time.time() - t0

    print(f"\n  ⏱ 耗时: {plan_time:.1f}s")
    print(f"\n  📋 审查计划：")
    print("  " + plan.replace("\n", "\n  "))

    # ========== 第二层：三专家并行 ==========
    pause(step_mode)
    print_step("第二层 EXECUTE：三个专家 Agent 并行审查（各走 ReAct 循环）")
    print("  三个专家同时启动，各自调用工具 + LLM 推理...")
    print("    · Code Expert    → analyze_code_structure + calculate_complexity + scan_security_issues")
    print("    · Security Expert → check_injection_risks + scan_security_issues")
    print("    · Docs Expert     → check_docstrings + check_naming_conventions")

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=3) as executor:
        future_code = executor.submit(review_code, code)
        future_sec = executor.submit(scan_security, code)
        future_doc = executor.submit(review_docs, code)

    code_report = future_code.result()
    sec_report = future_sec.result()
    doc_report = future_doc.result()
    expert_time = time.time() - t0

    print(f"\n  ⏱ 并行耗时: {expert_time:.1f}s（三专家同时跑，取最慢的）")

    pause(step_mode)
    print("\n  📝 代码质量专家报告：")
    print("  " + code_report[:800].replace("\n", "\n  ") + ("\n  ...[截断]" if len(code_report) > 800 else ""))

    pause(step_mode)
    print("\n  🔒 安全专家报告：")
    print("  " + sec_report[:800].replace("\n", "\n  ") + ("\n  ...[截断]" if len(sec_report) > 800 else ""))

    pause(step_mode)
    print("\n  📖 文档专家报告：")
    print("  " + doc_report[:800].replace("\n", "\n  ") + ("\n  ...[截断]" if len(doc_report) > 800 else ""))

    # ========== 第三层：Coordinator ==========
    pause(step_mode)
    print_step("第三层 COOPERATE：Coordinator 汇总 + 跨领域兜底 + 冲突仲裁")
    print("  Coordinator 正在汇总三份报告，补漏跨领域问题...")

    t0 = time.time()
    final_report = coordinate(code, code_report, sec_report, doc_report, plan)
    coord_time = time.time() - t0

    print(f"\n  ⏱ 耗时: {coord_time:.1f}s")

    # ========== 最终报告 ==========
    print_header("最终审查报告（回写到 GitHub PR 评论区）")
    print(final_report)

    total = plan_time + expert_time + coord_time
    print(f"\n{'─' * 70}")
    print(f"  总耗时: {total:.1f}s")
    print(f"    Planner:     {plan_time:.1f}s")
    print(f"    三专家并行:  {expert_time:.1f}s")
    print(f"    Coordinator: {coord_time:.1f}s")
    print(f"{'─' * 70}")

    global _last_report
    _last_report = final_report
    return final_report


def run_solo_demo(code: str):
    """solo 模式对比演示：三独立 Agent，无 Planner 无 Coordinator。"""
    print_header("CodeGuard 演示：solo 模式（三独立 Agent，无协作）")

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=3) as executor:
        future_code = executor.submit(review_code, code)
        future_sec = executor.submit(scan_security, code)
        future_doc = executor.submit(review_docs, code)

    code_report = future_code.result()
    sec_report = future_sec.result()
    doc_report = future_doc.result()
    total = time.time() - t0

    print(f"\n  ⏱ 总耗时: {total:.1f}s（无 Planner/Coordinator 开销）")
    print("\n  三份独立报告直接拼接（无汇总、无兜底）：\n")
    print("  ### 代码质量")
    print("  " + code_report[:400].replace("\n", "\n  ") + "...")
    print("\n  ### 安全")
    print("  " + sec_report[:400].replace("\n", "\n  ") + "...")
    print("\n  ### 文档")
    print("  " + doc_report[:400].replace("\n", "\n  ") + "...")


def show_eval_comparison():
    """展示评测对比数据。"""
    print_header("评测对比数据（15 样本 · 25 预期问题）")

    print("""
  ┌─────────────────┬───────────────┬───────────────┬──────────┐
  │ 指标            │ solo（改前）  │ coop（改后）  │ 变化     │
  ├─────────────────┼───────────────┼───────────────┼──────────┤
  │ 召回率          │ 90.7%         │ 100%          │ +9.3pp   │
  │ 漏检数          │ 7             │ 0             │ -7       │
  │ 误报率          │ 0%            │ 0%            │ 持平     │
  │ 中危召回        │ 87.9%         │ 100%          │ +12.1pp  │
  │ 低危召回        │ 87.5%         │ 100%          │ +12.5pp  │
  │ 平均延迟        │ 15s           │ 26s           │ +11s     │
  └─────────────────┴───────────────┴───────────────┴──────────┘

  关键验证：Q03 高复杂度样本
    solo: 三 Agent 全漏 (0/6)
    coop: 全检出 (2/2) ✅

  代价：延迟 +11s（多了 Planner + Coordinator 两轮 LLM）
  权衡：召回率 vs 延迟，代码审查场景可接受
""")


def post_to_github(report: str, pr_number: int, owner: str = "huoyu48", repo: str = "codeguard") -> bool:
    """直接调 GitHub API 把报告贴到 PR 评论，不走 Webhook 链路。

    用于面试演示：不需要启动 FastAPI/Celery/Redis/ngrok/Webhook，
    只要 .env 里有 GITHUB_TOKEN 就能贴评论。
    """
    import asyncio
    from app.services.github import GitHubService

    if not settings.github_token:
        print("⚠️ 未配置 GITHUB_TOKEN，无法贴评论")
        return False

    print(f"\n{'─' * 70}")
    print(f"  ▶ 回写到 GitHub PR #{pr_number} ({owner}/{repo})")
    print(f"{'─' * 70}")

    async def _post():
        gh = GitHubService(settings.github_token)
        result = await gh.post_review_comment(
            owner=owner, repo=repo, pr_number=pr_number, body=report,
        )
        return result

    try:
        result = asyncio.run(_post())
        comment_url = result.get("html_url", "")
        print(f"\n  ✅ 评论已发布！")
        print(f"  🔗 {comment_url}")
        return True
    except Exception as e:
        print(f"\n  ❌ 发布失败: {e}")
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="CodeGuard 面试演示")
    parser.add_argument("--solo", action="store_true", help="只跑 solo 模式对比")
    parser.add_argument("--step", action="store_true", help="逐步演示（每步暂停）")
    parser.add_argument("--eval", action="store_true", help="只展示评测对比数据")
    parser.add_argument("--post-to-github", action="store_true", help="跑完后把报告贴到 GitHub PR 评论（不需要启动服务）")
    parser.add_argument("--pr", type=int, default=0, help="目标 PR 编号（配合 --post-to-github）")
    parser.add_argument("--owner", default="huoyu48", help="仓库 owner")
    parser.add_argument("--repo", default="codeguard", help="仓库名")
    args = parser.parse_args()

    if not settings.deepseek_api_key:
        print("⚠️ 未配置 DEEPSEEK_API_KEY，请在 .env 中设置后重试")
        return 1

    code = load_demo_code()

    if args.eval:
        show_eval_comparison()
        return 0

    if args.solo:
        run_solo_demo(code)
        return 0

    run_coop_demo(code, step_mode=args.step)

    # 如果要贴到 GitHub
    if args.post_to_github:
        if not args.pr:
            print("\n⚠️ --post-to-github 需要配合 --pr <PR编号> 使用")
            return 1
        # 重新跑一次拿到完整报告（run_coop_demo 已经打印过但没返回）
        # 这里直接复用刚才的逻辑
        ok = post_to_github(_last_report, args.pr, args.owner, args.repo)
        if not ok:
            return 1

    if not args.step and not args.post_to_github:
        print("\n")
        show_eval_comparison()

    return 0


# 模块级变量存最后一次跑的报告，便于 --post-to-github 复用
_last_report = ""


if __name__ == "__main__":
    raise SystemExit(main())
