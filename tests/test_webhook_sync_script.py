"""临时 Tunnel 地址同步到 GitHub Webhook 的测试。"""

import importlib.util
from pathlib import Path


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "sync_github_webhook.py"
SPEC = importlib.util.spec_from_file_location("webhook_sync_script", SCRIPT_PATH)
webhook_sync = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(webhook_sync)


def test_sync_reuses_existing_tunnel_webhook_and_persists_id(tmp_path):
    calls = []

    def fake_api(method, url, token, payload):
        calls.append((method, url, payload))
        if method == "GET":
            return [{"id": 17, "name": "web", "config": {"url": "https://old.trycloudflare.com/api/webhook"}}]
        assert method == "PATCH"
        return {"id": 17}

    result = webhook_sync.sync_webhook(
        public_url="https://new.trycloudflare.com",
        token="token",
        secret="secret",
        repository="huoyu48/Trademall-",
        state_path=tmp_path / "webhook.json",
        api_call=fake_api,
    )

    assert result["action"] == "已更新"
    assert calls[1][0] == "PATCH"
    assert calls[1][2]["config"]["url"] == "https://new.trycloudflare.com/api/webhook"
    assert (tmp_path / "webhook.json").read_text(encoding="utf-8").find('"hook_id": 17') > 0


def test_sync_creates_webhook_when_no_prior_codeguard_hook(tmp_path):
    calls = []

    def fake_api(method, url, token, payload):
        calls.append((method, url, payload))
        if method == "GET":
            return []
        assert method == "POST"
        return {"id": 23}

    result = webhook_sync.sync_webhook(
        public_url="https://fresh.trycloudflare.com/",
        token="token",
        secret="secret",
        repository="huoyu48/Trademall-",
        state_path=tmp_path / "webhook.json",
        api_call=fake_api,
    )

    assert result == {
        "action": "已创建",
        "hook_id": 23,
        "repository": "huoyu48/Trademall-",
        "url": "https://fresh.trycloudflare.com/api/webhook",
    }
    assert calls[1][2]["events"] == ["pull_request"]
