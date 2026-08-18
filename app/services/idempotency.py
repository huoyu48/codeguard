"""Webhook 与 PR 审查的 Redis 幂等控制。

Redis 不可用时选择 fail-open：GitHub 评论的 upsert 仍是第二道防线，
避免临时 Redis 故障让所有 Webhook 直接丢失；同时写日志供监控告警。
"""
import logging
import uuid

import redis

from app.config import get_settings

logger = logging.getLogger(__name__)


class ReviewIdempotencyStore:
    DELIVERY_TTL_SECONDS = 30 * 24 * 60 * 60
    LOCK_TTL_SECONDS = 10 * 60

    def __init__(self, redis_url: str | None = None):
        self.redis_url = redis_url or get_settings().redis_url
        self._client: redis.Redis | None = None

    @property
    def client(self) -> redis.Redis:
        if self._client is None:
            self._client = redis.Redis.from_url(
                self.redis_url,
                decode_responses=True,
                socket_connect_timeout=1,
                socket_timeout=1,
            )
        return self._client

    def claim_delivery(self, delivery_id: str) -> bool:
        """首次 GitHub delivery 返回 True；重复投递返回 False。"""
        try:
            key = f"codeguard:webhook:delivery:{delivery_id}"
            return bool(self.client.set(key, "1", nx=True, ex=self.DELIVERY_TTL_SECONDS))
        except redis.RedisError as exc:
            logger.warning("Redis 不可用，Webhook 去重降级为评论 upsert: %s", exc)
            return True

    def release_delivery(self, delivery_id: str) -> None:
        """仅在 Celery 入队失败时释放，允许 GitHub 后续重试重新入队。"""
        try:
            self.client.delete(f"codeguard:webhook:delivery:{delivery_id}")
        except redis.RedisError as exc:
            logger.warning("释放 delivery 去重键失败: %s", exc)

    def acquire_pr_lock(self, repo_owner: str, repo_name: str, pr_number: int) -> str | None:
        """同一 PR 同一时刻只允许一个任务生成并 upsert 评论。"""
        token = str(uuid.uuid4())
        key = f"codeguard:review:lock:{repo_owner}:{repo_name}:{pr_number}"
        try:
            acquired = self.client.set(key, token, nx=True, ex=self.LOCK_TTL_SECONDS)
            return token if acquired else None
        except redis.RedisError as exc:
            logger.warning("Redis 不可用，PR 评论锁降级: %s", exc)
            return token

    def release_pr_lock(self, repo_owner: str, repo_name: str, pr_number: int, token: str) -> None:
        """比较 token 后再删锁，避免过期重入后误删其他任务的锁。"""
        key = f"codeguard:review:lock:{repo_owner}:{repo_name}:{pr_number}"
        script = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"
        try:
            self.client.eval(script, 1, key, token)
        except redis.RedisError as exc:
            logger.warning("释放 PR 评论锁失败: %s", exc)
