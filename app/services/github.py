import httpx
from app.config import get_settings

settings = get_settings()

class GitHubService:
    BASE_URL = "https://api.github.com"
    MANAGED_COMMENT_MARKER = "<!-- codeguard:managed-review -->"

    def __init__(self, access_token: str):
        self.client = httpx.AsyncClient(
            headers={
                "Authorization": f"token {access_token}",
                "Accept": "application/vnd.github.v3+json",
            },
            timeout=30,
        )
        self._authenticated_login: str | None = None
    async def get_pr_diff(self,owner: str, repo: str, pr_number: int) -> str:
        resp = await self.client.get(f"{self.BASE_URL}/repos/{owner}/{repo}/pulls/{pr_number}", headers={"Accept": "application/vnd.github.v3.diff"})
        resp.raise_for_status()
        return resp.text

    async def get_pull_request(self, owner: str, repo: str, pr_number: int) -> dict:
        """获取 PR 元数据，用 head SHA 读取与本次变更一致的源码。"""
        resp = await self.client.get(f"{self.BASE_URL}/repos/{owner}/{repo}/pulls/{pr_number}")
        resp.raise_for_status()
        return resp.json()

    async def get_file_content(self, owner: str, repo: str, path: str, ref: str) -> str:
        """读取仓库文本文件；调用方负责限制数量和大小，避免膨胀审查上下文。"""
        resp = await self.client.get(
            f"{self.BASE_URL}/repos/{owner}/{repo}/contents/{path}",
            params={"ref": ref},
            headers={"Accept": "application/vnd.github.raw+json"},
        )
        resp.raise_for_status()
        return resp.text
    async def post_review_comment(self,owner: str, repo: str, pr_number: int, body: str)-> dict:
        resp = await self.client.post(
            f"{self.BASE_URL}/repos/{owner}/{repo}/issues/{pr_number}/comments",
            json={"body": body},
        )
        resp.raise_for_status()
        return resp.json()

    async def upsert_review_comment(self, owner: str, repo: str, pr_number: int, body: str) -> dict:
        """一个 PR 只维护一条 CodeGuard 评论；重试时更新而不是重复新增。"""
        managed_body = f"{self.MANAGED_COMMENT_MARKER}\n{body}"
        existing = await self._find_managed_comment(owner, repo, pr_number)
        if existing is None:
            return await self.post_review_comment(owner, repo, pr_number, managed_body)

        resp = await self.client.patch(
            f"{self.BASE_URL}/repos/{owner}/{repo}/issues/comments/{existing['id']}",
            json={"body": managed_body},
        )
        resp.raise_for_status()
        return resp.json()

    async def _find_managed_comment(self, owner: str, repo: str, pr_number: int) -> dict | None:
        """在 GitHub 自动分页的 issue comments 中查找带 CodeGuard 隐藏标记的评论。"""
        bot_login = await self._get_authenticated_login()
        page = 1
        while True:
            resp = await self.client.get(
                f"{self.BASE_URL}/repos/{owner}/{repo}/issues/{pr_number}/comments",
                params={"per_page": 100, "page": page},
            )
            resp.raise_for_status()
            comments = resp.json()
            for comment in comments:
                if (
                    self.MANAGED_COMMENT_MARKER in (comment.get("body") or "")
                    and comment.get("user", {}).get("login") == bot_login
                ):
                    return comment
            if len(comments) < 100:
                return None
            page += 1

    async def _get_authenticated_login(self) -> str:
        """获取当前 token 对应的机器人账号，避免更新用户自己的评论。"""
        if self._authenticated_login is None:
            resp = await self.client.get(f"{self.BASE_URL}/user")
            resp.raise_for_status()
            self._authenticated_login = resp.json()["login"]
        return self._authenticated_login
