#!/usr/bin/env python3
"""将本次启动生成的临时 Tunnel 地址同步到指定 GitHub 仓库的 CodeGuard Webhook。

只依赖 Python 标准库，因此可以在宿主机直接运行，不会把 Token 写入容器或 Git 仓库。
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


DEFAULT_REPOSITORY = "huoyu48/Trademall-"
STATE_PATH = Path(".codeguard/webhook.json")
ApiCall = Callable[[str, str, str, dict[str, Any] | None], Any]


class WebhookSyncError(RuntimeError):
    """GitHub Webhook 同步失败时给出可直接处理的提示。"""


def load_env_file(path: Path) -> dict[str, str]:
    """读取本项目简单的 KEY=VALUE 格式 .env 文件。"""
    if not path.exists():
        return {}

    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip().removeprefix("export ")] = value.strip().strip('"').strip("'")
    return values


def request_github(method: str, url: str, token: str, payload: dict[str, Any] | None = None) -> Any:
    """发送 GitHub REST 请求，并转换成易懂的错误信息。"""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(
        url,
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "CodeGuard-Webhook-Sync",
            **({"Content-Type": "application/json"} if data is not None else {}),
        },
    )
    try:
        # macOS 上某些 Python 安装不会自动使用 certifi 的根证书，
        # 会导致 GitHub HTTPS 请求出现 CERTIFICATE_VERIFY_FAILED。
        try:
            import certifi

            ssl_context = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            ssl_context = ssl.create_default_context()
        with urlopen(request, timeout=20, context=ssl_context) as response:  # nosec B310: 固定 GitHub API 域名
            body = response.read().decode("utf-8")
            return json.loads(body) if body else {}
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        if exc.code in {401, 403, 404}:
            raise WebhookSyncError(
                "GitHub Token 无法管理该仓库的 Webhook。"
                "经典 Token 需要 repo / admin:repo_hook 权限；"
                "细粒度 Token 需要目标仓库的 Webhooks 读写权限。"
                f"（GitHub 返回 {exc.code}: {detail}）"
            ) from exc
        raise WebhookSyncError(f"GitHub API 返回 {exc.code}: {detail}") from exc
    except URLError as exc:
        raise WebhookSyncError(f"无法连接 GitHub API：{exc.reason}") from exc


def validate_public_url(public_url: str) -> str:
    parsed = urlparse(public_url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise WebhookSyncError("Tunnel 地址必须是完整的 HTTPS 地址。")
    return f"{parsed.scheme}://{parsed.netloc}/api/webhook"


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def save_state(path: Path, repo: str, hook_id: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"repository": repo, "hook_id": hook_id}, indent=2) + "\n", encoding="utf-8")


def find_existing_hook(hooks: list[dict[str, Any]]) -> dict[str, Any] | None:
    """仅匹配历史上指向临时 Tunnel 的 CodeGuard Webhook，避免误改其他 Webhook。"""
    candidates = []
    for hook in hooks:
        url = hook.get("config", {}).get("url", "")
        if hook.get("name") == "web" and url.endswith("/api/webhook") and ".trycloudflare.com" in url:
            candidates.append(hook)
    if len(candidates) > 1:
        ids = ", ".join(str(item.get("id")) for item in candidates)
        raise WebhookSyncError(
            f"发现多个旧的 CodeGuard 临时 Webhook（ID：{ids}），为避免改错请保留一个后重试。"
        )
    return candidates[0] if candidates else None


def sync_webhook(
    *,
    public_url: str,
    token: str,
    secret: str,
    repository: str,
    state_path: Path = STATE_PATH,
    api_call: ApiCall = request_github,
) -> dict[str, Any]:
    """创建或更新 CodeGuard 专属 Webhook，并记录 Hook ID 供下次精准更新。"""
    if "/" not in repository:
        raise WebhookSyncError("CODEGUARD_TARGET_REPO 格式应为 owner/repository。")
    if not token or not secret:
        raise WebhookSyncError(".env 中必须配置 GITHUB_TOKEN 和 GITHUB_WEBHOOK_SECRET。")

    owner, repo = repository.split("/", 1)
    endpoint = f"https://api.github.com/repos/{owner}/{repo}/hooks"
    webhook_url = validate_public_url(public_url)
    state = load_state(state_path)
    hook: dict[str, Any] | None = None

    if state.get("repository") == repository and state.get("hook_id"):
        try:
            hook = api_call("GET", f"{endpoint}/{state['hook_id']}", token, None)
        except WebhookSyncError:
            # Webhook 可能被用户从 GitHub 页面删除；重新查找或新建即可。
            hook = None

    if hook is None:
        hooks = api_call("GET", endpoint, token, None)
        hook = find_existing_hook(hooks)

    payload = {
        "active": True,
        "events": ["pull_request"],
        "config": {
            "url": webhook_url,
            "content_type": "json",
            "secret": secret,
            "insecure_ssl": "0",
        },
    }
    if hook is None:
        hook = api_call("POST", endpoint, token, payload)
        action = "已创建"
    else:
        hook = api_call("PATCH", f"{endpoint}/{hook['id']}", token, payload)
        action = "已更新"

    save_state(state_path, repository, int(hook["id"]))
    return {"action": action, "hook_id": hook["id"], "repository": repository, "url": webhook_url}


def main() -> int:
    parser = argparse.ArgumentParser(description="同步 CodeGuard 临时 Tunnel 地址到 GitHub Webhook")
    parser.add_argument("--url", required=True, help="Cloudflare 输出的 https://*.trycloudflare.com 地址")
    parser.add_argument("--repository", help="目标仓库，默认 huoyu48/Trademall-")
    args = parser.parse_args()

    values = {**load_env_file(Path(".env")), **os.environ}
    try:
        result = sync_webhook(
            public_url=args.url,
            token=values.get("GITHUB_TOKEN", ""),
            secret=values.get("GITHUB_WEBHOOK_SECRET", ""),
            repository=args.repository or values.get("CODEGUARD_TARGET_REPO", DEFAULT_REPOSITORY),
        )
    except WebhookSyncError as exc:
        print(f"❌ Webhook 同步失败：{exc}", file=sys.stderr)
        return 1

    print(f"✅ {result['action']} GitHub Webhook（ID：{result['hook_id']}）")
    print(f"   仓库：{result['repository']}")
    print(f"   地址：{result['url']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
