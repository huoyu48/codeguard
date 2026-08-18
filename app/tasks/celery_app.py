from celery import Celery
from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "codeguard",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    timezone="Asia/Shanghai",
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    include=["app.tasks.review_task"],
)