"""CodeGuard 评测主脚本。

用法:
    # 跑全量样本（真实调用 DeepSeek，会产生 token 费用和耗时）
    python eval/run_eval.py

    # 只验证样本集和流程，不调 LLM（dry-run）
    python eval/run_eval.py --dry-run

    # 只跑前 3 个样本
    python eval/run_eval.py --limit 3

    # 指定单个 agent（可选: code / security / docs / all）
    python eval/run_eval.py --agents security

    # 协作模式（Plan-Execute-Cooperate：Planner + 三专家 ReAct + Coordinator）
    python eval/run_eval.py --mode coop

评测流程:
    1. 加载 eval/samples/dataset.json
    2. 对每个样本，调用指定的 Agent 生成报告
    3. 对每个 expected_issue，调用 LLM-as-Judge 判定是否被报告
    4. 对干净样本（expected_clean），判定是否误报
    5. 计算召回率 / 准确率 / F1 / 误报率 / 延迟
    6. 输出 eval/results/metrics.json 和 eval/results/report.md
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from statistics import mean

# 让脚本无论从哪里启动都能 import app
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

EVAL_DIR = PROJECT_ROOT / "eval"
DATASET_PATH = EVAL_DIR / "samples" / "dataset.json"
RESULTS_DIR = EVAL_DIR / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)


# ---------- Agent 调用 ----------

def run_agents(code: str, agents: set[str]) -> dict[str, str]:
    """调用指定的 Agent，返回 {agent_name: report}。"""
    reports: dict[str, str] = {}
    if "code" in agents:
        from app.agent.code_reviewer import review_code
        reports["code"] = review_code(code)
    if "security" in agents:
        from app.agent.security_scanner import scan_security
        reports["security"] = scan_security(code)
    if "docs" in agents:
        from app.agent.doc_reviewer import review_docs
        reports["docs"] = review_docs(code)
    return reports


def run_coop(code: str) -> dict[str, str]:
    """协作模式：Plan-Execute-Cooperate 流水线，返回 {coordinator: 最终报告}。"""
    from app.agent.pipeline import run_collaboration_review
    report = run_collaboration_review(code)
    return {"coordinator": report}


# ---------- 指标计算 ----------

def compute_metrics(judgments: list[dict]) -> dict:
    """根据 Judge 结果计算指标。

    judgments 中每个元素形如:
        {"sample_id", "agent", "expected_issue" (dict|None), "judge": {...}}
    对于 expected_issue 不为 None 的：算召回（应检出是否检出）
    对于干净样本：算误报
    """
    # 召回：应检出的 issue 中，被检出的比例
    tp = [j for j in judgments if j.get("expected_issue") and j["judge"].get("detected")]
    fn = [j for j in judgments if j.get("expected_issue") and not j["judge"].get("detected")]
    total_should = tp + fn
    recall = len(tp) / len(total_should) if total_should else 0.0

    # 按 agent 拆分召回
    per_agent_recall: dict[str, dict] = {}
    for agent in {j["agent"] for j in judgments if j.get("expected_issue")}:
        a_tp = [j for j in tp if j["agent"] == agent]
        a_fn = [j for j in fn if j["agent"] == agent]
        a_total = len(a_tp) + len(a_fn)
        per_agent_recall[agent] = {
            "recall": len(a_tp) / a_total if a_total else 0.0,
            "tp": len(a_tp),
            "fn": len(a_fn),
        }

    # 按 category 拆分召回
    per_category_recall: dict[str, dict] = {}
    for j in judgments:
        if not j.get("expected_issue"):
            continue
        cat = j["expected_issue"]["category"]
        d = per_category_recall.setdefault(cat, {"tp": 0, "fn": 0})
        if j["judge"].get("detected"):
            d["tp"] += 1
        else:
            d["fn"] += 1
    for cat, d in per_category_recall.items():
        total = d["tp"] + d["fn"]
        d["recall"] = d["tp"] / total if total else 0.0

    # 按 severity 拆分召回（高危问题最关心）
    per_severity_recall: dict[str, dict] = {}
    for j in judgments:
        if not j.get("expected_issue"):
            continue
        sev = j["expected_issue"]["severity"]
        d = per_severity_recall.setdefault(sev, {"tp": 0, "fn": 0})
        if j["judge"].get("detected"):
            d["tp"] += 1
        else:
            d["fn"] += 1
    for sev, d in per_severity_recall.items():
        total = d["tp"] + d["fn"]
        d["recall"] = d["tp"] / total if total else 0.0

    # 误报：干净样本被判为有问题
    fp_samples = [j for j in judgments if j.get("is_clean") and j["judge"].get("false_positive")]
    clean_total = [j for j in judgments if j.get("is_clean")]
    false_positive_rate = len(fp_samples) / len(clean_total) if clean_total else 0.0

    # 准确率（precision）说明：
    # Agent 报告是自由文本，无法精确统计"报告了多少个 issue"，
    # 因此 precision 用"干净样本不误报率"代理 + 在样本级做近似。
    # 真正的 precision 需要枚举 Agent 所有 claim 再逐一验证，这里用 F1* = 2*recall*(1-fpr)/(recall+(1-fpr)) 近似。
    specificity = 1 - false_positive_rate
    if recall + specificity > 0:
        f1_proxy = 2 * recall * specificity / (recall + specificity)
    else:
        f1_proxy = 0.0

    return {
        "total_should_detect": len(total_should),
        "total_detected": len(tp),
        "total_missed": len(fn),
        "recall": round(recall, 4),
        "false_positive_rate": round(false_positive_rate, 4),
        "specificity": round(specificity, 4),
        "f1_proxy": round(f1_proxy, 4),
        "per_agent_recall": {k: {kk: (round(vv, 4) if isinstance(vv, float) else vv) for kk, vv in v.items()} for k, v in per_agent_recall.items()},
        "per_category_recall": {k: {kk: (round(vv, 4) if isinstance(vv, float) else vv) for kk, vv in v.items()} for k, v in per_category_recall.items()},
        "per_severity_recall": {k: {kk: (round(vv, 4) if isinstance(vv, float) else vv) for kk, vv in v.items()} for k, v in per_severity_recall.items()},
    }


# ---------- 报告生成 ----------

def generate_report_md(metrics: dict, sample_results: list[dict], agents: set[str], elapsed: float) -> str:
    lines: list[str] = []
    lines.append("# CodeGuard 评测报告\n")
    lines.append(f"- 评测 Agent: {', '.join(sorted(agents))}")
    lines.append(f"- 样本数: {len(sample_results)}")
    lines.append(f"- 总耗时: {elapsed:.1f}s")
    lines.append(f"- 生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")

    lines.append("## 核心指标\n")
    lines.append("| 指标 | 值 | 含义 |")
    lines.append("|---|---|---|")
    lines.append(f"| 召回率 (Recall) | **{metrics['recall']:.1%}** | 应检出的真问题中，Agent 实际检出的比例 |")
    lines.append(f"| 误报率 (FPR) | {metrics['false_positive_rate']:.1%} | 干净样本被报告存在问题的比例 |")
    lines.append(f"| 特异度 (Specificity) | {metrics['specificity']:.1%} | 干净样本被正确判为无问题的比例 |")
    lines.append(f"| F1* (近似) | {metrics['f1_proxy']:.1%} | 召回与特异度的调和平均，近似整体质量 |")
    lines.append(f"| 应检出 | {metrics['total_should_detect']} | 人工标注的真问题总数 |")
    lines.append(f"| 实检出 | {metrics['total_detected']} | Agent 实际检出数 |")
    lines.append(f"| 漏检 | {metrics['total_missed']} | Agent 漏掉的真问题数 |\n")

    lines.append("## 分 Agent 召回率\n")
    lines.append("| Agent | 召回率 | 检出 | 漏检 |")
    lines.append("|---|---|---|---|")
    for agent, d in sorted(metrics["per_agent_recall"].items()):
        lines.append(f"| {agent} | {d['recall']:.1%} | {d['tp']} | {d['fn']} |")
    lines.append("")

    lines.append("## 分问题类别召回率\n")
    lines.append("| 类别 | 召回率 | 检出 | 漏检 |")
    lines.append("|---|---|---|---|")
    cat_name = {"security": "安全", "quality": "代码质量", "docs": "文档可读性"}
    for cat, d in sorted(metrics["per_category_recall"].items()):
        lines.append(f"| {cat_name.get(cat, cat)} | {d['recall']:.1%} | {d['tp']} | {d['fn']} |")
    lines.append("")

    lines.append("## 分严重度召回率（高危问题最关键）\n")
    lines.append("| 严重度 | 召回率 | 检出 | 漏检 |")
    lines.append("|---|---|---|---|")
    sev_name = {"high": "高 (high)", "medium": "中 (medium)", "low": "低 (low)"}
    for sev in ["high", "medium", "low"]:
        if sev in metrics["per_severity_recall"]:
            d = metrics["per_severity_recall"][sev]
            lines.append(f"| {sev_name[sev]} | {d['recall']:.1%} | {d['tp']} | {d['fn']} |")
    lines.append("")

    lines.append("## 逐样本明细\n")
    lines.append("| 样本 | 类别 | Agent | 预期问题 | 是否检出 |")
    lines.append("|---|---|---|---|---|")
    for sr in sample_results:
        sid = sr["sample_id"]
        sname = sr["sample_name"]
        cat = sr.get("category", "")
        for detail in sr.get("details", []):
            agent = detail["agent"]
            ei = detail.get("expected_issue")
            if ei:
                detected = "✅" if detail["judge"].get("detected") else "❌"
                lines.append(f"| {sid} {sname} | {cat} | {agent} | {ei['keyword']}({ei['severity']}) | {detected} |")
            elif detail.get("is_clean"):
                fp = "❌ 误报" if detail["judge"].get("false_positive") else "✅ 无误报"
                lines.append(f"| {sid} {sname} | 对照 | {agent} | (干净样本) | {fp} |")
    lines.append("")

    # 漏检明细（面试官会看这个）
    lines.append("## 漏检明细（需重点改进）\n")
    missed = []
    for sr in sample_results:
        for detail in sr.get("details", []):
            ei = detail.get("expected_issue")
            if ei and not detail["judge"].get("detected"):
                missed.append((sr["sample_id"], sr["sample_name"], detail["agent"], ei))
    if missed:
        lines.append("| 样本 | Agent | 漏检问题 | 严重度 |")
        lines.append("|---|---|---|---|")
        for sid, sname, agent, ei in missed:
            lines.append(f"| {sid} {sname} | {agent} | {ei['description']} | {ei['severity']} |")
    else:
        lines.append("无漏检 🎉")
    lines.append("")

    lines.append("---")
    lines.append("*F1* 为近似值：由于 Agent 输出是自由文本，无法精确枚举其所有 claim，"
                 "故用召回率与特异度（1-误报率）的调和平均近似。真正精确的 precision 需要"
                 "枚举 Agent 报告的每条 claim 并逐一验证，可作为后续工作。*")
    return "\n".join(lines)


# ---------- 主流程 ----------

def main() -> int:
    parser = argparse.ArgumentParser(description="CodeGuard 评测脚本")
    parser.add_argument("--dry-run", action="store_true", help="不调 LLM，只验证样本集和流程")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 个样本（0=全部）")
    parser.add_argument("--agents", default="all", help="指定 agent: code/security/docs/all")
    parser.add_argument("--mode", default="solo", choices=["solo", "coop"], help="solo=三独立Agent / coop=Plan-Execute-Cooperate协作")
    args = parser.parse_args()

    # 加载样本
    with open(DATASET_PATH, encoding="utf-8") as f:
        dataset = json.load(f)
    samples = dataset["samples"]
    if args.limit > 0:
        samples = samples[: args.limit]

    # 解析模式
    is_coop = args.mode == "coop"
    if is_coop:
        agents = {"coordinator"}
        mode_label = "coop (Plan-Execute-Cooperate)"
    else:
        mode_label = "solo"
        if args.agents == "all":
            agents = {"code", "security", "docs"}
        else:
            agents = set(args.agents.split(","))
            valid = {"code", "security", "docs"}
            if not agents.issubset(valid):
                print(f"无效 agent: {agents - valid}，可选: {valid}")
                return 1

    print(f"[eval] 样本数: {len(samples)} | mode: {mode_label} | dry-run: {args.dry_run}")

    if args.dry_run:
        print("\n[eval] DRY-RUN 模式：只验证样本集，不调用 LLM。")
        print(f"[eval] 样本类别分布: {_category_dist(samples)}")
        print(f"[eval] 预期问题总数: {sum(len(s.get('expected_issues', [])) for s in samples)}")
        print(f"[eval] 干净对照样本: {sum(1 for s in samples if s.get('expected_clean'))}")
        print("[eval] ✅ 样本集格式校验通过")
        return 0

    # 检查 API key
    from app.config import get_settings
    s = get_settings()
    if not s.deepseek_api_key:
        print("[eval] ⚠️ 未配置 DEEPSEEK_API_KEY，无法运行真实评测。请配置 .env 后重试，或用 --dry-run。")
        return 1

    from eval.judge import judge_issue, judge_false_positive

    sample_results: list[dict] = []
    all_judgments: list[dict] = []
    overall_start = time.time()

    for idx, sample in enumerate(samples, 1):
        sid = sample["id"]
        sname = sample["name"]
        code = sample["code"]
        is_clean = sample.get("expected_clean", False)
        cat = sample.get("category", "control")
        print(f"\n[eval] ({idx}/{len(samples)}) {sid} {sname} ...", flush=True)

        # 1. 调 Agent（计时）
        t0 = time.time()
        try:
            reports = run_coop(code) if is_coop else run_agents(code, agents)
        except Exception as e:  # noqa: BLE001
            print(f"[eval]   ❌ Agent 调用失败: {e}")
            continue
        agent_elapsed = time.time() - t0
        print(f"[eval]   Agent 耗时: {agent_elapsed:.1f}s")

        # 保存原始报告（便于 debug）
        sample_results.append({
            "sample_id": sid,
            "sample_name": sname,
            "category": cat,
            "is_clean": is_clean,
            "agent_elapsed_sec": round(agent_elapsed, 2),
            "reports": reports,
            "details": [],
        })

        # 2. 对每个 agent 报告做 judge
        for agent_name, report in reports.items():
            if is_clean:
                # 干净样本：判误报
                j = judge_false_positive(code, report)
                sample_results[-1]["details"].append({
                    "agent": agent_name,
                    "is_clean": True,
                    "judge": j,
                })
                all_judgments.append({
                    "sample_id": sid,
                    "agent": agent_name,
                    "expected_issue": None,
                    "is_clean": True,
                    "judge": j,
                })
                tag = "❌ 误报" if j.get("false_positive") else "✅"
                print(f"[eval]   [{agent_name}] clean: {tag}")
            else:
                # 有标注样本：对每个 expected_issue 判是否检出
                for ei in sample.get("expected_issues", []):
                    j = judge_issue(code, ei, report)
                    sample_results[-1]["details"].append({
                        "agent": agent_name,
                        "expected_issue": ei,
                        "judge": j,
                    })
                    all_judgments.append({
                        "sample_id": sid,
                        "agent": agent_name,
                        "expected_issue": ei,
                        "is_clean": False,
                        "judge": j,
                    })
                    tag = "✅" if j.get("detected") else "❌"
                    print(f"[eval]   [{agent_name}] {ei['keyword']}: {tag}")

    total_elapsed = time.time() - overall_start
    print(f"\n[eval] 总耗时: {total_elapsed:.1f}s")

    # 3. 计算指标
    metrics = compute_metrics(all_judgments)
    avg_agent_latency = mean(sr["agent_elapsed_sec"] for sr in sample_results) if sample_results else 0
    metrics["avg_agent_latency_sec"] = round(avg_agent_latency, 2)
    metrics["total_eval_elapsed_sec"] = round(total_elapsed, 1)

    # 4. 输出
    metrics_path = RESULTS_DIR / "metrics.json"
    # 输出（coop 模式用独立文件名，便于和 solo 对比）
    suffix = "_coop" if is_coop else ""
    metrics_path = RESULTS_DIR / f"metrics{suffix}.json"
    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    # 保存逐样本原始报告 + 判定（便于 debug 和面试展示）
    detail_path = RESULTS_DIR / f"details{suffix}.json"
    with open(detail_path, "w", encoding="utf-8") as f:
        json.dump(sample_results, f, ensure_ascii=False, indent=2)

    report_md = generate_report_md(metrics, sample_results, agents, total_elapsed)
    report_path = RESULTS_DIR / f"report{suffix}.md"
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report_md)

    print(f"\n[eval] ✅ 完成")
    print(f"[eval]    召回率: {metrics['recall']:.1%}")
    print(f"[eval]    误报率: {metrics['false_positive_rate']:.1%}")
    print(f"[eval]    F1*:    {metrics['f1_proxy']:.1%}")
    print(f"[eval]    报告:   {report_path}")
    print(f"[eval]    指标:   {metrics_path}")
    print(f"[eval]    明细:   {detail_path}")
    return 0


def _category_dist(samples: list[dict]) -> dict:
    d: dict[str, int] = {}
    for s in samples:
        c = s.get("category", "control")
        d[c] = d.get(c, 0) + 1
    return d


if __name__ == "__main__":
    raise SystemExit(main())
