"""异步审查任务测试。"""
import pytest

from app.tasks import review_task


def test_process_review_retries_when_diff_fetch_fails(monkeypatch):
    class FailingGitHubService:
        def __init__(self, token):
            self.token = token

        async def get_pr_diff(self, owner, repo, pr_number):
            raise RuntimeError("github unavailable")

    retry_calls = {}

    def fake_retry(**kwargs):
        retry_calls.update(kwargs)
        raise RuntimeError("retry scheduled")

    monkeypatch.setattr(review_task, "GitHubService", FailingGitHubService)
    monkeypatch.setattr(review_task.process_review, "retry", fake_retry)

    with pytest.raises(RuntimeError, match="retry scheduled"):
        review_task.process_review.run("octo", "repo", 3)

    assert isinstance(retry_calls["exc"], RuntimeError)
    assert retry_calls["countdown"] == 10
