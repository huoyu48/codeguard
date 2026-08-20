.PHONY: run stop restart status logs test

# 一键启动 CodeGuard、临时 Tunnel，并自动同步 Trademall Webhook。
run:
	@bash scripts/start_pr_review.sh

# 停止本项目全部容器；数据卷不会删除。
stop:
	@docker compose down

restart: stop run

# 查看 API、Worker、Redis、数据库和 Tunnel 是否正常运行。
status:
	@docker compose ps

# 实时查看 CodeGuard API 日志。
logs:
	@docker compose logs -f api worker cloudflared

# 运行项目测试。
test:
	@./.venv/bin/python -m pytest -q
