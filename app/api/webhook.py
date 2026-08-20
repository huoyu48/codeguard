from fastapi import APIRouter, Depends, Header, HTTPException
from app.middleware.webhook_auth import verify_webhook_signature
from app.models.schemas import WebhookPayload
from app.services.idempotency import ReviewIdempotencyStore
from app.tasks.review_task import process_review

router = APIRouter()
delivery_store = ReviewIdempotencyStore()

@router.post("/api/webhook", status_code=202)
async def receive_webhook(
    body: bytes = Depends(verify_webhook_signature),
    x_github_delivery: str | None = Header(default=None),
    x_github_event: str | None = Header(default=None),
):
    """接收 GitHub Webhook 请求，并将其发送到 Celery 任务队列进行处理"""
    # GitHub 新建 Webhook 时会先发送 ping；该事件没有 PR 的 action 字段，
    # 验签通过后只需确认接收，不能继续按 PR 载荷解析。
    if x_github_event == "ping":
        return {"message": "Webhook ping received"}

    import json
    payload = WebhookPayload(**json.loads(body))

    if payload.action not in ["opened", "synchronize"]:
        return {"message": f"Ignored action: {payload.action}"}
    if not payload.pull_request:
        raise HTTPException(400, "No pull request data found in the payload")
    if not x_github_delivery:
        raise HTTPException(400, "Missing X-GitHub-Delivery header")
    if not delivery_store.claim_delivery(x_github_delivery):
        return {"message": "Duplicate delivery ignored", "pr": payload.number}

    # 将任务发送到 Celery 队列
    try:
        process_review.delay(
            repo_owner=payload.repository["owner"]["login"],
            repo_name=payload.repository["name"],
            pr_number=payload.pull_request["number"],
        )
    except Exception:
        # 队列暂不可用时不吞掉 delivery；释放后 GitHub 重试可再次入队。
        delivery_store.release_delivery(x_github_delivery)
        raise
    return {"message": "Review task queued", "pr": payload.number}
