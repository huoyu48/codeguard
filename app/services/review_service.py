import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from app.models.schemas import ReviewRequest, ReviewResult
from app.services.knowledge_base import KnowledgeBase
from app.services.github import GitHubService
from app.agent.pipeline import run_collaboration_review


class ReviewService:
    def __init__(self, github_token: str):
        self.github = GitHubService(github_token)
        self.knowledge_base = KnowledgeBase()

    async def process_review(self, request: ReviewRequest) -> ReviewResult:
        """执行完整的审查流程：RAG 检索 + Plan-Execute-Cooperate 协作流水线 + 回写"""
        review_id = str(uuid.uuid4())

        # 1. 从知识库检索相关编码规范
        relevant_standards = self.knowledge_base.search(
            query=request.diff_content,
            top_k=3,
        )

        # 2. 把规范注入到审查上下文中
        context = ""
        if relevant_standards:
            context = "参考以下团队编码规范：\n" + "\n---\n".join(relevant_standards)

        # 3. 运行 Plan-Execute-Cooperate 协作流水线
        #    Planner 规划 → 三专家 ReAct 并行 → Coordinator 汇总兜底
        comment_body = run_collaboration_review(
            diff_content=request.diff_content,
            context=context,
        )

        # 4. 更新该 PR 唯一的 CodeGuard 评论。任务重试不会刷出重复评论。
        await self.github.upsert_review_comment(
            owner=request.repo_owner,
            repo=request.repo_name,
            pr_number=request.pr_number,
            body=comment_body,
        )

        # 5. 返回审查结果
        return ReviewResult(
            review_id=review_id,
            pr_number=request.pr_number,
            status="completed",
            summary=comment_body[:200],
            issues_found=comment_body.count("[严重]") + comment_body.count("[建议]"),
            created_at=datetime.now(),
        )
