# CodeGuard - AI 代码审查自动化平台

> 团队成员提交 Pull Request，CodeGuard 在 9 秒内自动完成代码审查并将结构化报告写回 PR 评论区 —— 无需人工干预。

## 它解决什么问题？

在团队开发中，每一行代码合并进主分支前都需要经过 Code Review。但人工审查耗时且容易遗漏安全问题。CodeGuard 作为 CI 流水线的一环，在 PR 创建时自动触发，用三个 AI Agent 并行审查代码质量、安全漏洞和文档规范，让审查者拿到的不再是"裸代码"，而是一份附带分析报告的代码变更。

## 系统架构图

```mermaid
flowchart LR
    Dev[开发者提交 PR] --> GitHub[GitHub Pull Request]
    GitHub -->|Webhook: opened / synchronize| API[FastAPI Webhook API]
    API -->|HMAC-SHA256 签名校验| Queue[Celery + Redis 任务队列]
    Queue --> Worker[Review Worker]
    Worker --> Diff[GitHub API 获取 PR Diff]
    Worker --> RAG[ChromaDB RAG 知识库]
    Diff --> Pipeline[LangGraph Agent Pipeline]
    RAG --> Pipeline
    Pipeline --> Report[结构化 Review Report]
    Report --> Comment[GitHub API 回写 PR 评论]

    subgraph AgentPipeline[Plan-Execute-Cooperate]
        Planner[Planner 生成审查计划]
        CodeAgent[Code Reviewer]
        SecurityAgent[Security Scanner]
        DocsAgent[Doc Reviewer]
        Coordinator[Coordinator 汇总 / 去重 / 仲裁]
        Planner --> CodeAgent
        Planner --> SecurityAgent
        Planner --> DocsAgent
        CodeAgent --> Coordinator
        SecurityAgent --> Coordinator
        DocsAgent --> Coordinator
    end

    Pipeline --> AgentPipeline
```

## PR 审查流程图

```
开发者提交 PR
    │
    ▼
GitHub Webhook ──► CodeGuard API ──► Celery 任务队列
                    (签名验证)          │
                                        ▼
                              ┌─────────────────────┐
                              │   3 Agents 并行审查   │
                              │                     │
                              │  · Code Reviewer    │
                              │  · Security Scanner │
                              │  · Doc Reviewer     │
                              └─────────┬───────────┘
                                        │
                                        ▼
                              调用 GitHub API 回写评论
                                        │
                                        ▼
                              PR 评论区出现审查报告
```

1. GitHub 在 PR 创建或更新时触发 Webhook。
2. FastAPI 接收事件并通过 `X-Hub-Signature-256` 做 HMAC 校验，拒绝伪造请求。
3. Celery 将审查任务异步投递给 Worker，失败时按 10s → 20s → 40s 指数退避重试。
4. Worker 拉取 PR diff，并检索团队编码规范作为 RAG 上下文。
5. 根据 diff 风险路由审查器，生成结构化问题列表，再渲染为 Markdown 评论回写到 PR。

## 自适应审查与报告规则

CodeGuard 不再对每个 PR 固定运行 Planner、三个专家和 Coordinator。它会先根据变更文件和行数选择审查深度：

| PR 类型 | 审查方式 | 目的 |
|---|---|---|
| 文档或小范围普通代码改动 | 单次结构化审查 | 控制 token，避免小改动生成长报告 |
| 仅测试改动 | 单次审查 + 关联生产代码 | 先核对真实业务规则，避免只看断言就猜测线上逻辑 |
| 支付、退款、鉴权、SQL、数据访问等敏感改动 | 代码质量 + 安全审查 | 对高风险路径增加安全关注 |
| 大范围或复杂敏感改动 | 完整多 Agent 协作 | 保留 Planner、专家分工与汇总能力 |

审查评论统一采用短格式：`必须修改`、`可优化`、`已核查`、`待确认`。只有能从 diff 或关联源码直接定位的安全、数据正确性或运行故障，才会进入“必须修改”；模型无法证实的推断会降级为“待确认”，且最多保留 3 条建议。

可通过 `.env` 调整单次报告长度：

```bash
REVIEW_MAX_TOKENS=900
```

**真实效果演示**：[PR #1](https://github.com/huoyu48/codeguard/pull/1) · [PR #2](https://github.com/huoyu48/codeguard/pull/2)

## Multi-Agent 设计说明

CodeGuard 采用 **Plan-Execute-Cooperate** 三层协作架构，而不是让单个 Agent 一次性审完整个 diff。

| 阶段 | 模块 | 作用 |
|------|------|------|
| Plan | Planner | 先分析 diff 的风险点，生成审查计划，提醒后续专家重点关注安全、复杂度、文档等维度 |
| Execute | Code Reviewer | 关注逻辑错误、复杂度、资源释放、Pythonic 写法和可维护性 |
| Execute | Security Scanner | 关注 SQL 注入、命令注入、反序列化、硬编码密钥、危险函数调用 |
| Execute | Doc Reviewer | 关注 docstring、命名规范、注释完整性、魔法数字和可读性 |
| Cooperate | Coordinator | 汇总三份报告，去重、按严重度排序，并补上跨领域漏检问题 |

每个专家 Agent 都可以使用工具获取客观信息，再基于工具结果推理：

- `analyze_code_structure`：基于 AST 提取类、函数、导入信息
- `calculate_complexity`：计算分支复杂度，识别需要拆分的函数
- `scan_security_issues` / `check_injection_risks`：扫描危险调用、注入风险和硬编码密钥
- `check_docstrings` / `check_naming_conventions`：检查文档和命名规范

最终输出不再只是自由文本，而是先生成 `StructuredReviewReport` 和 `ReviewIssue[]`，再渲染为 GitHub PR 评论。这样后续可以继续做去重、排序、统计、评测和前端展示。

## RAG 知识库说明

CodeGuard 使用 ChromaDB 维护团队编码规范知识库，让审查结果不只依赖模型通用知识，也能贴合团队内部标准。

```mermaid
flowchart LR
    Docs[团队编码规范 / 最佳实践文档] --> Split[文本切分]
    Split --> Embed[Embedding]
    Embed --> Chroma[ChromaDB Collection]
    Diff[PR Diff] --> Query[相似规范检索]
    Chroma --> Query
    Query --> Context[Top-K 规范片段]
    Context --> Prompt[注入 Agent Prompt]
    Prompt --> Review[生成贴合团队标准的审查意见]
```

RAG 流程：

1. `KnowledgeBase.load_documents()` 将团队规范文档切分为小片段并写入 ChromaDB。
2. 每次审查 PR 时，用 diff 内容作为 query 检索最相关的 Top-K 规范。
3. 将检索到的规范注入审查上下文，帮助 Agent 判断“这段代码是否符合团队标准”。
4. RAG 上下文最终进入 Coordinator 汇总报告，方便开发者看到问题对应的规范依据。

## Eval / Demo / PR 评论效果

为了验证 Agent 是否真的审得准，项目内置了 LLM-as-Judge 评测体系，而不是只凭主观观察判断效果。

| 评测模式 | 架构 | 样本数 | 预期问题 | 召回率 | 误报率 |
|----------|------|--------|----------|--------|--------|
| solo | 三个专家 Agent 分别审查 | 15 | 75 | 90.7% | 0.0% |
| coop | Planner + 三专家 ReAct + Coordinator | 15 | 25 | 100.0% | 0.0% |

评测覆盖：

- 安全：SQL 注入、命令注入、pickle 反序列化、硬编码密钥、`yaml.load`、`eval`
- 代码质量：可变默认参数、裸 `except`、高圈复杂度、资源未关闭、异常吞没
- 文档可读性：缺少 docstring、命名不规范、魔法数字
- 对照样本：干净代码，用于检查误报

可复现实验：

```bash
# 验证样本集，不调用 LLM
python eval/run_eval.py --dry-run

# solo 模式：三个专家 Agent 分别评测
python eval/run_eval.py --mode solo

# coop 模式：Plan-Execute-Cooperate 协作架构
python eval/run_eval.py --mode coop

# 面试演示：逐步展示 Planner、三专家和 Coordinator 输出
python demo/run_demo.py --step
```

产物位置：

- 评测说明：`eval/README.md`
- solo 评测报告：`eval/results/report.md`
- coop 评测报告：`eval/results/report_coop.md`
- 演示脚本：`demo/run_demo.py`
- 真实 PR 评论效果：[PR #1](https://github.com/huoyu48/codeguard/pull/1) · [PR #2](https://github.com/huoyu48/codeguard/pull/2)

## 审查报告示例

以一段包含 `pickle.loads()` 和 `shell=True` 的 Flask 代码为例，CodeGuard 在 PR 中自动生成了以下报告：

```
## 审查总结

该代码存在多个严重安全漏洞，包括反序列化攻击、命令注入、
SQL 注入和配置注入风险，不符合生产环境安全标准。

## 发现的问题

- [严重] 不安全的反序列化：pickle.loads(data) 直接反序列化用户输入
- [严重] 命令注入漏洞：subprocess.check_output(cmd, shell=True)
- [严重] SQL 注入漏洞：f"SELECT * FROM users WHERE id = {user_id}"
- [严重] 不安全的 YAML 加载：yaml.load(raw) 未使用 SafeLoader
```

三个 Agent 分别覆盖：代码质量（逻辑错误、性能问题、Pythonic 规范）、安全漏洞（OWASP Top 10 对标）、文档可读性（docstring、命名、注释完整性）。

## 技术架构

| 层级 | 技术选型 | 作用 |
|------|---------|------|
| Web 框架 | FastAPI | 异步高性能 API 服务，自动生成 OpenAPI 文档 |
| Agent 编排 | LangChain + LangGraph | 三 Agent 并行审查，工具调用（AST 分析/复杂度计算/安全扫描） |
| 任务队列 | Celery + Redis | 异步解耦，支持指数退避重试（10s → 20s → 40s） |
| 向量数据库 | ChromaDB | RAG 知识库，检索团队编码规范注入审查上下文 |
| 安全 | HMAC-SHA256 | Webhook 签名验证，防止伪造请求 |
| 容错 | Circuit Breaker | 熔断器模式，LLM 服务不可用时自动降级 |
| 限流 | Sliding Window | 滑动窗口限流，防止 API 滥用 |
| 部署 | Docker Compose | 一键启动 API + Worker + Redis + PostgreSQL |

## 工程亮点（不只是调 API）

- **多 Agent 并行流水线**：三个 Agent 通过 `ThreadPoolExecutor` 并行执行，审查耗时从串行的 ~25 秒降至 ~9 秒
- **RAG 增强的上下文审查**：团队编码规范存入 ChromaDB，审查时自动检索相关规范注入 Prompt，使审查结果贴合团队标准
- **预跑工具 + LLM 推理**：先通过 AST 解析、圈复杂度计算等工具提取结构化指标，再将指标作为上下文送入 LLM，提升审查准确性
- **生产级容错设计**：Celery 指数退避重试 + 熔断器模式，API 调用失败不会导致任务丢失
- **HMAC 签名验证**：`hmac.compare_digest` 时序安全比较，防止 Webhook 伪造

## 快速开始

### 本地开发（无需 Docker）

```bash
# 1. 克隆项目
git clone https://github.com/huoyu48/codeguard.git
cd codeguard

# 2. 安装依赖
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# 3. 配置环境变量
cp .env.example .env
# 编辑 .env，填入：
#   DEEPSEEK_API_KEY  — DeepSeek API 密钥
#   GITHUB_TOKEN      — GitHub Personal Access Token (repo 权限)

# 4. 启动 Redis（需要已安装 Redis）
redis-server &

# 5. 启动 API 服务
uvicorn app.main:app --reload --port 8000

# 6. 启动 Celery Worker（新终端窗口）
celery -A app.tasks.celery_app worker --loglevel=info
```

启动后访问 `http://localhost:8000` 打开 Web UI，或访问 `http://localhost:8000/docs` 查看 API 文档。

### 接入 GitHub 仓库

1. 将 CodeGuard 部署到可公网访问的服务器（或使用 ngrok/cloudflared 做本地隧道）
2. 在 GitHub 仓库 Settings → Webhooks 中添加：
   - **Payload URL**: `https://your-server.com/api/webhook`
   - **Content type**: `application/json`
   - **Secret**: 与 `.env` 中的 `GITHUB_WEBHOOK_SECRET` 一致
   - **Events**: 勾选 `Pull requests`
3. 创建任意 PR，等待 ~9 秒，审查报告将自动出现在评论区

### Docker 一键部署

```bash
docker-compose up --build
```

### 本机一键接入 Trademall PR 审查（无需购买域名）

临时 Cloudflare Tunnel 每次重启都会生成新地址。项目提供启动脚本，会依次启动
CodeGuard、读取本次 Tunnel 地址，并通过 GitHub API 自动创建或更新 **CodeGuard 自己管理的**
Webhook。因此不需要每次手动进入 GitHub 粘贴 Payload URL。

前提：`.env` 已配置 `GITHUB_TOKEN`、`GITHUB_WEBHOOK_SECRET`；Token 需要目标仓库的
Webhook 读写权限。默认目标仓库是 `huoyu48/Trademall-`，也可在 `.env` 设置
`CODEGUARD_TARGET_REPO=owner/repository`。

```bash
bash scripts/start_pr_review.sh
```

首次运行时，脚本会创建 Webhook；之后会根据 `.codeguard/webhook.json` 保存的 Hook ID
精准更新同一个 Webhook。`.codeguard/` 已被 Git 忽略，不含 GitHub Token 或 Webhook Secret。
电脑关机、休眠或服务停止期间无法接收事件；重新执行上面的启动命令即可恢复。

## 项目结构

```
codeguard/
├── app/
│   ├── main.py                    # FastAPI 入口 + 路由注册
│   ├── config.py                  # Pydantic Settings 配置管理
│   ├── api/
│   │   ├── webhook.py             # GitHub Webhook 接收端点
│   │   └── review.py              # 手动审查 API 端点
│   ├── agent/
│   │   ├── code_reviewer.py       # Agent 1: 代码质量审查
│   │   ├── security_scanner.py    # Agent 2: 安全漏洞扫描
│   │   ├── doc_reviewer.py        # Agent 3: 文档与可读性审查
│   │   ├── pipeline.py            # LangGraph ReAct 编排
│   │   ├── reporting.py           # 结构化报告解析、去重、Markdown 渲染
│   │   └── tools.py               # 工具集（AST分析/复杂度/安全扫描）
│   ├── tasks/
│   │   ├── celery_app.py          # Celery 实例配置
│   │   └── review_task.py         # 异步审查任务（含重试逻辑）
│   ├── services/
│   │   ├── github.py              # GitHub API 封装（获取diff/回写评论）
│   │   ├── review_service.py      # 审查编排（RAG + 并行Agent + 汇总）
│   │   └── knowledge_base.py      # ChromaDB RAG 知识库
│   ├── middleware/
│   │   ├── webhook_auth.py        # HMAC-SHA256 签名验证
│   │   ├── circuit_breaker.py     # 熔断器
│   │   └── rate_limiter.py        # 滑动窗口限流
│   └── models/
│       ├── schemas.py             # Pydantic 数据模型
│       └── database.py            # SQLAlchemy ORM
├── examples/                      # 审查示例代码
├── tests/                         # 测试用例
├── docs/                          # 项目文档
├── monitoring/                    # Prometheus + Grafana 配置
├── Dockerfile
├── docker-compose.yml
└── pyproject.toml
```

## License

MIT
