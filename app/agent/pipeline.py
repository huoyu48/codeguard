"""CodeGuard 多 Agent 协作流水线。

三层架构：Plan → Execute → Cooperate
  - Planner：分析 diff，生成审查计划（Plan-and-Execute）
  - 三个专家 Agent：各自走 ReAct 循环（LLM ↔ tools 条件边），并行执行
  - Coordinator：汇总三份报告 + 跨领域兜底 + 冲突仲裁

用 LangGraph StateGraph 编排。
"""
from typing import TypedDict
from langchain_openai import ChatOpenAI
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import StateGraph, END
from app.agent.tools import analyze_code_structure, scan_security_issues, calculate_complexity
from app.agent.security_scanner import check_injection_risks
from app.agent.doc_reviewer import check_docstrings, check_naming_conventions
from app.agent.planner import make_plan
from app.agent.coordinator import coordinate
from app.agent.direct_reviewer import review_directly
from app.agent.reporting import enforce_evidence_policy, render_markdown_report
from app.agent.routing import choose_review_route
from app.config import get_settings

settings = get_settings()


# ---------- 通用 ReAct Agent 构建器 ----------

def build_react_agent(llm, tools: list, system_prompt: str, max_iterations: int = 4):
    """构建一个 ReAct Agent（reviewer ↔ tools 条件边循环）。

    手动执行工具（不用 ToolNode），避免 DeepSeek API 消息格式兼容性问题。
    max_iterations 防止死循环。
    """
    llm_with_tools = llm.bind_tools(tools)
    tool_map = {t.name: t for t in tools}

    class ReactState(TypedDict):
        messages: list
        iterations: int

    def reviewer(state: ReactState):
        response = llm_with_tools.invoke(state["messages"])
        return {"messages": state["messages"] + [response], "iterations": state.get("iterations", 0) + 1}

    def tool_executor(state: ReactState):
        last = state["messages"][-1]
        results = []
        for tc in last.tool_calls:
            tool_fn = tool_map[tc["name"]]
            result = tool_fn.invoke(tc["args"])
            results.append(ToolMessage(content=str(result), tool_call_id=tc["id"]))
        return {"messages": state["messages"] + results}

    def should_continue(state: ReactState):
        # 达到最大迭代次数，强制结束
        if state.get("iterations", 0) >= max_iterations:
            return END
        last = state["messages"][-1]
        if hasattr(last, "tool_calls") and last.tool_calls:
            return "tools"
        return END

    graph = StateGraph(ReactState)
    graph.add_node("reviewer", reviewer)
    graph.add_node("tools", tool_executor)
    graph.set_entry_point("reviewer")
    graph.add_conditional_edges("reviewer", should_continue, {"tools": "tools", END: END})
    graph.add_edge("tools", "reviewer")
    return graph.compile()


# ---------- 三个专家的 LLM 实例 + ReAct Agent ----------

_code_llm = ChatOpenAI(
    model=settings.deepseek_model, temperature=0.2,
    max_tokens=settings.review_max_tokens,
    openai_api_key=settings.deepseek_api_key,  # type: ignore
    openai_api_base=settings.deepseek_base_url,  # type: ignore
)
_security_llm = ChatOpenAI(
    model=settings.deepseek_model, temperature=0.1,
    max_tokens=settings.review_max_tokens,
    openai_api_key=settings.deepseek_api_key,  # type: ignore
    openai_api_base=settings.deepseek_base_url,  # type: ignore
)
_docs_llm = ChatOpenAI(
    model=settings.deepseek_model, temperature=0.2,
    max_tokens=settings.review_max_tokens,
    openai_api_key=settings.deepseek_api_key,  # type: ignore
    openai_api_base=settings.deepseek_base_url,  # type: ignore
)

CODE_PROMPT = """你是一个资深代码审查专家。你的任务是审查代码变更（diff），找出其中有直接证据的问题并给出改进建议。

你可以调用工具来分析代码。请先调用工具获取客观数据，再基于数据给出判断。

审查时请关注：
1. 代码质量和可读性
2. 潜在的 Bug 和逻辑错误
3. 性能问题
4. 是否遵循 Python 最佳实践

严格要求：不要根据测试断言或未展示代码推测生产逻辑；不确定的结论写“待确认”，不能作为严重问题。

报告格式：
## 审查总结
（一段话概括）

## 发现的问题
- [严重] / [建议] / [信息] 问题描述 + 修改建议

## 亮点
（做得好的地方）"""

SECURITY_PROMPT = """你是一个应用安全专家。你的任务是审查代码变更中的安全隐患。

你可以调用工具来检测注入风险等安全问题。请先调用工具，再基于结果给出判断。

重点关注：
1. 注入漏洞（SQL注入、命令注入、XSS）
2. 认证和授权缺陷
3. 敏感数据泄露
4. 不安全的依赖使用
5. 反序列化风险

只有可从 diff 或工具结果直接验证的漏洞才能标为高风险；不确定的风险需明确标“待确认”。"""

DOCS_PROMPT = """你是一个代码文档和可读性专家。你的任务是审查代码的文档质量和可读性。

你可以调用工具检查 docstring 和命名规范。请先调用工具，再基于结果给出判断。

重点关注：
1. 函数和类是否有清晰的 docstring
2. 命名是否规范、有表达力
3. 复杂逻辑是否有注释说明
4. 代码整体可读性
5. 魔法数字是否应抽为常量

只输出对本次改动有直接影响的建议，最多 3 条；不要泛化地要求国际化、抽常量或补注释。"""

# 三个专家各自的 ReAct Agent（工具集不同）
_code_agent = build_react_agent(_code_llm, [analyze_code_structure, calculate_complexity, scan_security_issues], CODE_PROMPT)
_security_agent = build_react_agent(_security_llm, [check_injection_risks, scan_security_issues], SECURITY_PROMPT)
_docs_agent = build_react_agent(_docs_llm, [check_docstrings, check_naming_conventions], DOCS_PROMPT)


# ---------- ReAct 版专家入口（评测兼容） ----------

def review_code_react(diff_content: str, plan: str = "") -> str:
    """代码质量专家（ReAct 版）：LLM 自主决定调哪个工具、看结果、继续还是结束。"""
    plan_hint = f"\n\n## 审查计划参考\n{plan}" if plan else ""
    messages = [
        SystemMessage(content=CODE_PROMPT),
        HumanMessage(content=f"请审查以下代码变更。{plan_hint}\n\n```python\n{diff_content}\n```"),
    ]
    result = _code_agent.invoke({"messages": messages})
    return result["messages"][-1].content


def scan_security_react(diff_content: str, plan: str = "") -> str:
    """安全专家（ReAct 版）。"""
    plan_hint = f"\n\n## 审查计划参考\n{plan}" if plan else ""
    messages = [
        SystemMessage(content=SECURITY_PROMPT),
        HumanMessage(content=f"请审查以下代码变更中的安全隐患。{plan_hint}\n\n```python\n{diff_content}\n```"),
    ]
    result = _security_agent.invoke({"messages": messages})
    return result["messages"][-1].content


def review_docs_react(diff_content: str, plan: str = "") -> str:
    """文档专家（ReAct 版）。"""
    plan_hint = f"\n\n## 审查计划参考\n{plan}" if plan else ""
    messages = [
        SystemMessage(content=DOCS_PROMPT),
        HumanMessage(content=f"请审查以下代码变更的文档和可读性。{plan_hint}\n\n```python\n{diff_content}\n```"),
    ]
    result = _docs_agent.invoke({"messages": messages})
    return result["messages"][-1].content


# ---------- 协作图 State + 节点 ----------

class CollaborationState(TypedDict):
    diff_content: str
    context: str  # RAG 检索的团队规范
    source_context: str  # 与测试变更关联的生产代码
    plan: str
    code_report: str
    security_report: str
    doc_report: str
    final_report: str


def planner_node(state: CollaborationState):
    """规划层：分析 diff，生成审查计划。"""
    plan = make_plan(state["diff_content"])
    return {"plan": plan}


def code_expert_node(state: CollaborationState):
    """代码质量专家（ReAct）。"""
    report = review_code_react(state["diff_content"], state.get("plan", ""))
    return {"code_report": report}


def security_expert_node(state: CollaborationState):
    """安全专家（ReAct）。"""
    report = scan_security_react(state["diff_content"], state.get("plan", ""))
    return {"security_report": report}


def docs_expert_node(state: CollaborationState):
    """文档专家（ReAct）。"""
    report = review_docs_react(state["diff_content"], state.get("plan", ""))
    return {"doc_report": report}


def coordinator_node(state: CollaborationState):
    """协调层：汇总 + 跨领域兜底 + 冲突仲裁。"""
    final = coordinate(
        diff_content=state["diff_content"],
        code_report=state["code_report"],
        security_report=state["security_report"],
        doc_report=state["doc_report"],
        plan=state.get("plan", ""),
        context=state.get("context", ""),
        source_context=state.get("source_context", ""),
    )
    return {"final_report": final}


def build_collaboration_pipeline():
    """构建 Plan-Execute-Cooperate 协作图。

    结构：
        planner → [code_expert, security_expert, docs_expert] (fan-out 并行)
        → coordinator (fan-in) → END
    """
    graph = StateGraph(CollaborationState)
    graph.add_node("planner", planner_node)
    graph.add_node("code_expert", code_expert_node)
    graph.add_node("security_expert", security_expert_node)
    graph.add_node("docs_expert", docs_expert_node)
    graph.add_node("coordinator", coordinator_node)

    graph.set_entry_point("planner")
    # fan-out：planner 完成后三个专家并行
    graph.add_edge("planner", "code_expert")
    graph.add_edge("planner", "security_expert")
    graph.add_edge("planner", "docs_expert")
    # fan-in：三个专家都完成后进 coordinator
    graph.add_edge("code_expert", "coordinator")
    graph.add_edge("security_expert", "coordinator")
    graph.add_edge("docs_expert", "coordinator")
    graph.add_edge("coordinator", END)
    return graph.compile()


# 预编译的协作 pipeline（懒加载避免 import 时就调 API）
_collaboration_pipeline = None


def get_collaboration_pipeline():
    global _collaboration_pipeline
    if _collaboration_pipeline is None:
        _collaboration_pipeline = build_collaboration_pipeline()
    return _collaboration_pipeline


def run_collaboration_review(diff_content: str, context: str = "", source_context: str = "") -> str:
    """按风险路由审查：小改动单次审查，大/敏感改动再进入多 Agent。

    Args:
        diff_content: 代码变更
        context: RAG 检索的团队规范（可选）
        source_context: 测试改动关联的生产代码（可选）

    Returns:
        最终审查报告文本
    """
    route = choose_review_route(diff_content)
    evidence_source = f"{diff_content}\n{source_context}"
    if route.mode != "full":
        report = review_directly(
            diff_content=diff_content,
            route=route,
            context=context,
            source_context=source_context,
        )
        report = enforce_evidence_policy(
            report,
            evidence_source,
            test_only=route.mode == "test",
        )
        return render_markdown_report(report)

    pipeline = get_collaboration_pipeline()
    result = pipeline.invoke({
        "diff_content": diff_content,
        "context": context,
        "source_context": source_context,
        "plan": "",
        "code_report": "",
        "security_report": "",
        "doc_report": "",
        "final_report": "",
    })
    # 完整模式的 Coordinator 也接受同一份规范和相关源码，但不能把无证据的结论升为严重。
    # 由于 LangGraph State 兼容旧结构，这里对最终 Markdown 无法逐项二次结构化，
    # 因此完整模式只用于大范围/敏感改动，专家提示词已强制证据优先。
    return result["final_report"]
