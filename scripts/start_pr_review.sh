#!/usr/bin/env bash
# 一条命令启动 CodeGuard，并把本次临时公网地址同步到 Trademall 的 GitHub Webhook。
set -euo pipefail

script_dir="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
project_dir="$(CDPATH= cd -- "$script_dir/.." && pwd)"
cd "$project_dir"

echo "▶ 启动 CodeGuard、Redis、PostgreSQL、Worker 与临时 Tunnel..."
docker compose up -d --build

echo "▶ 等待 CodeGuard API 就绪..."
api_ready=false
for _ in $(seq 1 30); do
  if curl --fail --silent --show-error http://127.0.0.1:8000/health >/dev/null 2>&1; then
    api_ready=true
    break
  fi
  sleep 2
done

if [ "$api_ready" != "true" ]; then
  echo "❌ CodeGuard API 在 60 秒内未就绪。请执行：docker compose logs --tail=100 api" >&2
  exit 1
fi

echo "▶ 等待 Cloudflare 生成临时公网地址..."
tunnel_url=""
for _ in $(seq 1 30); do
  tunnel_url="$(docker compose logs --no-color cloudflared 2>&1 | grep -Eo 'https://[-a-zA-Z0-9]+\.trycloudflare\.com' | tail -n 1 || true)"
  if [ -n "$tunnel_url" ]; then
    break
  fi
  sleep 2
done

if [ -z "$tunnel_url" ]; then
  echo "❌ 未读取到 Cloudflare 临时地址。请执行：docker compose logs --tail=100 cloudflared" >&2
  exit 1
fi

echo "▶ 同步 GitHub Webhook 地址..."
python_bin="python3"
if [ -x ".venv/bin/python" ]; then
  python_bin=".venv/bin/python"
fi
"$python_bin" scripts/sync_github_webhook.py --url "$tunnel_url"

printf "\n✅ CodeGuard 已可接收 PR 审查事件。\n"
echo "   本次公网入口：$tunnel_url"
echo "   查看运行状态：docker compose ps"
