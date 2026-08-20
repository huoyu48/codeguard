"""GitHub Webhook 签名验证测试。"""
import hashlib
import hmac

from fastapi.testclient import TestClient

from app.main import app
from app.api import webhook as webhook_api
from app.middleware import webhook_auth


def _signature(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_webhook_rejects_invalid_signature(monkeypatch):
    secret = "test-secret"
    body = b'{"action":"opened","number":1,"repository":{},"pull_request":{"number":1}}'
    monkeypatch.setattr(webhook_auth.settings, "github_webhook_secret", secret)

    client = TestClient(app)
    response = client.post(
        "/api/webhook",
        content=body,
        headers={"X-Hub-Signature-256": "sha256=bad"},
    )

    assert response.status_code == 401


def test_webhook_queues_valid_pull_request(monkeypatch):
    secret = "test-secret"
    body = (
        b'{"action":"opened","number":7,'
        b'"repository":{"owner":{"login":"octo"},"name":"repo"},'
        b'"pull_request":{"number":7}}'
    )
    queued = {}

    def fake_delay(**kwargs):
        queued.update(kwargs)

    class DeliveryStore:
        def claim_delivery(self, delivery_id):
            assert delivery_id == "delivery-1"
            return True

        def release_delivery(self, delivery_id):
            raise AssertionError("入队成功时不应释放 delivery")

    monkeypatch.setattr(webhook_auth.settings, "github_webhook_secret", secret)
    monkeypatch.setattr(webhook_api.process_review, "delay", fake_delay)
    monkeypatch.setattr(webhook_api, "delivery_store", DeliveryStore())

    client = TestClient(app)
    response = client.post(
        "/api/webhook",
        content=body,
        headers={"X-Hub-Signature-256": _signature(secret, body), "X-GitHub-Delivery": "delivery-1"},
    )

    assert response.status_code == 202
    assert queued == {"repo_owner": "octo", "repo_name": "repo", "pr_number": 7}


def test_webhook_ignores_duplicate_delivery(monkeypatch):
    secret = "test-secret"
    body = (
        b'{"action":"synchronize","number":7,'
        b'"repository":{"owner":{"login":"octo"},"name":"repo"},'
        b'"pull_request":{"number":7}}'
    )

    class DuplicateDeliveryStore:
        def claim_delivery(self, delivery_id):
            assert delivery_id == "delivery-duplicated"
            return False

    monkeypatch.setattr(webhook_auth.settings, "github_webhook_secret", secret)
    monkeypatch.setattr(webhook_api, "delivery_store", DuplicateDeliveryStore())
    monkeypatch.setattr(webhook_api.process_review, "delay", lambda **_: (_ for _ in ()).throw(AssertionError()))

    response = TestClient(app).post(
        "/api/webhook",
        content=body,
        headers={
            "X-Hub-Signature-256": _signature(secret, body),
            "X-GitHub-Delivery": "delivery-duplicated",
        },
    )

    assert response.status_code == 202
    assert response.json()["message"] == "Duplicate delivery ignored"
