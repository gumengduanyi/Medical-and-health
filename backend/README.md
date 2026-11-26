# FastAPI 后端说明

> 更新：2026-11-22。正式部署记录截至 2026-11-19；当前源码新增运行治理及 `0005` 迁移尚未发布。本文为配置和操作入口。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [项目状态](../PROJECT_STATUS.md) | 已部署、源码完成、待验收的边界 |
| [AI v2](docs/AI.md) | 数据查询分流、工具、会话、来源和能力限制 |
| [数据库结构](docs/DATABASE.md) | MySQL 表、关联、Qdrant 和原始数据保留 |
| [数据库版本迁移](docs/MIGRATIONS.md) | 家庭成员、类型化字段、停写备份和恢复约束 |
| [OCR](docs/OCR.md) | 当前识别范围、常驻模型、配置和评测口径 |
| [业务工作流](WORKFLOWS.md) | OCR 确认、药箱操作、说明书审核和通知 |
| [前端 API 契约](../frontend/docs/backend-api-draft.md) | 接口分组及 AI v2 响应字段 |
| [历史记录](docs/HISTORY.md) | 历次开发实验、来源、部署证据和旧统计 |

## 当前部署

2026-11-14 已将家庭档案与版本化数据库升级发布到正式 API 8000 和测试 API 18000，保留 AI v2 与 OCR 模型常驻。2026-11-19 正式环境再次升级至 `0004_ocr_jobs` 并部署 RAG/OCR 优化源码，正式 API 8000 健康；新版前端尚未构建发布。

2026-11-19 本机测试 API 已迁移至独立测试库，使用 `health-assistant-backend:test-local`。正式停写备份在隔离 MySQL 恢复并演练 `0002_family_types` 至 `0004_ocr_jobs` 迁移，确认既有数据摘要和行数不变后执行；迁移细节与备份路径见 [历史记录](docs/HISTORY.md)。

| 项目 | 部署验收记录 |
| --- | --- |
| 当前镜像标签 | `health-assistant-backend:rag-20261119-1905` |
| 当前镜像 ID | `sha256:0330697214d0c4bf66ae33d30713cb558d8c84e502c3f216f2d22601691d77bf` |
| 历史镜像 | `health-assistant-backend:pre-db-v3-20261114-030705`，仅供恢复分析，不能直接对新库回滚 |
| 正式数据库版本 | `0004_ocr_jobs`；API 启动检查版本，不自动迁移 MySQL |
| 部署记录 | 最新验收见 [部署历史](docs/HISTORY.md#正式部署-ocr-队列与-rag-优化-2026-11-19)；`backend/runtime/deployments/db-v3-20261114-030705/release.json` 为上一版本归档 |
| 最新回归 | 后端 578 项、前端 101 项通过；不是临床或真机验收 |
| 向量集合 | 4 个公共知识点、0 个账号/成员数据点；向量检索实测可用 |

**新版前端未构建发布，独立临床审核和真机验收尚未完成。** 旧客户端未指定成员时使用本人档案；新源码增加家庭档案管理、未知状态、卡片和追问等交互，需另行发布。前端构建曾被沙箱禁止调用 `/bin/ps`，需调整对应策略或人工构建，不绕过权限限制。

## 启动与配置

### Docker Compose

以下命令在仓库根目录执行。Compose 的环境替换读取根目录本地 `.env` 或终端环境；后端本机运行时使用的 `backend/.env` 不会自动替代 Compose 配置。复制根目录 `.env.example` 为 `.env` 并生成真实随机凭证；Compose 对正式数据库凭证、连接串和认证 secret 缺值会拒绝启动。真实密钥不得提交。

既有 MySQL 数据卷不会因环境变量变化自动轮换用户密码。升级现网时需在维护窗口显式调整数据库账号凭证并验证新连接串，不能删除卷重新初始化。`DATABASE_URL` 的密码部分须按 URL 编码，与 MySQL 实际密码相符。

**首次建库或旧库升级应先按 [迁移流程](docs/MIGRATIONS.md#执行流程) 显式迁移，再启动 API。** 普通 `up` 不会替代数据库升级；共享数据库的服务必须一起停写、一起兼容升级。

```bash
docker compose build backend ocr-worker notification-worker
docker compose up -d mysql qdrant searxng ocr-worker backend
docker compose ps
curl --fail http://127.0.0.1:8000/api/ping
```

- `backend`：正式 API，端口 8000；`mysql`：业务库；`qdrant`：文档向量库；`searxng`：来源发现。
- `test-backend`：可选 `test` profile，仅绑定本机 18000；使用独立 `test-mysql`、网络、数据卷和镜像标签，禁用向量检索及微信通知。其他机器上的旧容器重建前仍可能共享正式数据。
- `notification-worker`：另行启用；真实微信通知需要凭证、模板、用户授权及验收，不能把应用内提醒等同推送成功。
- `ocr-worker`：当前源码配置为独立消费已有数据库作业队列；API 与 worker 共享上传卷和模型卷。Compose 为其分配 8 GiB 默认上限，需先迁移数据库并按实际主机内存压测调节，正式现网尚未采用该拓扑。
- `redis`：可选；先用 `docker compose --profile cache up -d redis` 启动，然后将 `REDIS_URL=redis://redis:6379/0` 配入根目录 `.env`。缓存不可用会退回当前文档检索，不应将 Redis 当作业务数据存储。
- `/api/metrics`：默认关闭；仅配置独立 `METRICS_TOKEN` 后可用，抓取端通过 Authorization Bearer 传入。API 同时保留 `/api/*` 与 `/api/v1/*` 路径。
- OCR 缓存保存在 `health-assistant_paddlex_data` 卷；上传和运行目录绑定 `backend/uploads/`、`backend/runtime/`。它们被镜像构建上下文排除。

```bash
docker compose --profile test build test-backend
docker compose --profile test up -d --wait test-mysql
docker compose --profile test run --rm --no-deps test-backend python -m scripts.migrate_database --apply --confirm-backup
docker compose --profile test up -d --wait --no-build test-backend
docker compose --profile test ps --all
```

先构建当前后端镜像；上述迁移仅用于新建的独立测试库。运行前核对目标，禁止将此步骤用于正式库。旧测试容器迁移至新配置时不会自动复制原有数据。

### 本机 Python

从仓库根目录执行；先按本机数据库及已安装模型编辑 `backend/.env`，不要直接使用占位凭证启动。

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-leaflet-pdf.txt -r requirements-migrations.txt
cp .env.example .env
# 配置 .env 后启动
uvicorn app.main:app --host 0.0.0.0 --port 8000 --loop asyncio --http h11 --workers 1 --no-access-log
```

本机 PaddleOCR 使用单独环境：`pip install -r requirements-ocr.txt` 后，将 `OCR_PYTHON` 指向该环境；仅安装 API 依赖不代表已具备 OCR 模型和运行库。Compose 使用 `ocr-worker` 构建目标承载 OCR，API 使用 `api` 目标，不再把 PaddleOCR 和 `sentence-transformers` 装进 API 镜像。可选 reranker 需额外安装 `requirements-reranker.txt` 并预置模型缓存。正式环境已迁移至 `0004_ocr_jobs`；当前源码要求 `0005_runtime_controls` 才能启动，但迁移前不能启动新镜像。

### AI 配置要点

| 变量 | 使用说明 |
| --- | --- |
| `DATABASE_URL` | MySQL 连接串；本机配置主机端口，容器使用 Compose 服务名 |
| `LOCAL_LLM_ENABLED` | Compose 为 `true`；本机示例默认关闭，需按需启用 |
| `LOCAL_LLM_BASE_URL` | 容器为 `http://host.docker.internal:11434`，本机为 `http://127.0.0.1:11434` |
| `LOCAL_LLM_MODEL` / `FAST_LLM_MODEL` | Compose 使用 `qwen2.5:7b`；代码中主模型默认值为 `qwen3:14b`，以运行配置和已安装模型为准 |
| `EMBEDDING_MODEL` | `bge-m3`，当前集合 1024 维；不要把不同维度模型写入同一集合 |
| `VECTOR_COLLECTION` | 当前为 `health_documents_bge_m3`；本机 `.env.example` 的旧集合名需按当前配置覆盖 |
| `VECTOR_DB_URL` | API 使用的 Qdrant 地址；本机通常为 `http://127.0.0.1:6333`，显式空值关闭向量通道 |
| `AI_DOCUMENT_VECTOR_DB_URL` | Compose 的覆盖变量，未设置时为 `http://qdrant:6333`，显式空值关闭；仅允许文档专用策略的 v2 API 启用 |
| `RERANKER_ENABLED` | 默认 `false`；只重排文档，不代替数据库精确查询；不在聊天时下载模型 |
| `WEB_SEARCH_ENABLED` / `WEB_SEARCH_URL` | 来源发现开关及 SearXNG 地址，容器使用 `http://searxng:8080/search` |

向量不可用时文档查询明确降级到当前文档的关键词检索；个人查询仍使用数据库，不以向量或猜测替代。

## 数据查询与保留

**AI v2 查个人档案、报告和药箱时走 MySQL 精确查询；查公共知识、已审核说明书时才使用文档检索。删除旧私人向量没有删除 MySQL 中的原始健康数据。**

原始附件、业务记录、向量索引和备份是不同存储对象。在线索引清理不等于备份擦除；业务数据不能通过重置卷或清空集合来“修复”。详见 [数据库结构与数据保留](docs/DATABASE.md)。

## 索引维护

聊天不写入索引。说明书审核可同步相应文档，其他同步/清理使用受控维护命令，不向模型开放。先备份并确认没有旧策略写入者，再运行：

```bash
# 默认只读；数据库失败不会冒充空文档执行清理
docker exec health-assistant-backend python -m scripts.sync_ai_documents

# 仅在已备份且所有旧策略 API 已停止或升级后执行
docker exec health-assistant-backend python -m scripts.sync_ai_documents \
  --apply --confirm-legacy-writers-stopped
```

应用模式先同步当前文档成功，再定向移除识别出的私人旧点和过期文档点；保留未知类型，不删除集合或业务记录。2026-11-14 已完成私人点清理及 v2 文档同步，无需为常规启动重复清理。

## 安全回滚

**当前数据库已升级，不能直接回滚为 AI v2 或更早镜像。** 旧代码不识别 `member_id`，可能混合成员记录；显式关闭向量只能防止私人索引重建，不能修复成员权限或新约束。历史镜像的保留不代表可以安全直接使用。

优先使用兼容当前数据库版本、保留成员隔离的向前修复版本。灾难恢复须先停写并保留当前完整备份，在独立环境演练恢复点、数据增量和镜像匹配；不能自动删除新字段、合并家庭档案或清空正式库。恢复点之后的数据可能丢失，须明确审核。完整规则见 [迁移恢复限制](docs/MIGRATIONS.md#恢复限制)。当前正式 `0004` 已将短期 AI 会话与 OCR 作业状态保存在 MySQL；恢复到旧备份会失去备份点之后的状态。

## 运维与备份记录

- 2026-11-14 检查时 Docker 已恢复可写，容器 `fsync`、镜像构建/导出、Qdrant 快照、MySQL InnoDB 临时表写入均通过；此前只读错误的根因未确认，没有重置磁盘或删除持久卷。
- 清理前的本地备份在 `backend/runtime/backups/private-vectors-20261114-020036/`，包括 Qdrant 快照、含向量点导出、MySQL 转储和清理审计；**仍含私人数据**，不得上传或提交，应单独管理保留期限。
- v2 发布时保留认证配置、目录和模型卷；两套 API 的源码哈希、健康、认证 401、文档边界和真实本地模型/向量检索已验证。业务库表结构指纹及所有表行数发布前后相同；有限冒烟不等于全用户或临床验收。
- 发布记录只保存环境值哈希，不保存明文密钥；详情及旧轮次证据见 [历史记录](docs/HISTORY.md#2026-11-14-ai-v2-后端部署)。
- 家庭档案升级先经独立 MySQL 演练，再停写生成 `backend/runtime/deployments/db-v3-20261114-030705/mysql-before-migration.sql` 和 Qdrant 快照；最终备份恢复后用确切新镜像迁移验证通过，随后迁移正式库。原始字段摘要及行数未变，2 个账号各建立本人档案，无主的 1 条档案、2 条记录、2 条药品继续隔离。备份仍含私人资料。
- 新镜像在隔离 MySQL 验证成员档案、药品/流水/打卡外键、成员局部幂等键、报告原子 CRUD、会话隔离及归档；两套在线 API 核对源码哈希、认证、成员请求头、配置和挂载。不在正式库创建合成业务记录。前端仍需单独发布。

## 接口与验证

2026-11-22 源码新增运行控制：默认 1 小时 access token 与 7 天固定会话，`POST /api/auth/refresh` 提交 `refreshToken` 单次轮换，`POST /api/auth/logout` 吊销当前会话。旧 token 不带 `sid`，新版本启用后须重新登录。AI 配额默认按账号每 60 秒 20 次，跨成员、跨 API worker 和 `/api/v1` 别名共享；达到配额返回 429 / `Retry-After`。

生产 `METRICS_TOKEN` 为空时指标路由返回 404；设置独立随机值后通过 `Authorization: Bearer ...` 获取 Prometheus 文本。HTTP 统计是单 API 进程级，队列/会话 gauges 来自共享数据库。多 API worker 需按进程/实例抓取聚合，不能把轮询同一端口的计数误作全局单调计数。

共享缓存仅保存公开知识及已审核说明书候选，键包含 HMAC 查询指纹和当前语料 revision。默认本地缓存 60 秒；显式配置 Redis 后二级缓存 600 秒，失败记录类型化日志后回源，不保存用户原始问题。需要 Redis 时启动 `cache` profile，并按受信任网络配置 ACL/TLS；默认 Redis 不发布宿主机端口。

OpenAPI：`http://127.0.0.1:8000/docs`。除健康检查等明确公开接口外，个人数据、AI、OCR、上传和说明书操作要求 Bearer 令牌；后台审核另需管理员权限。客户端 `profile_id` 不能决定账号归属，空 owner 的旧记录不会自动认领。

接口分组：`/api/auth`、`/api/members`、`/api/health`、`/api/reports`、`/api/visits`、`/api/medicines`、`/api/ocr`、`/api/upload`、`/api/leaflets`、`/api/ai`、`/api/notifications`、`/api/workflows`。个人业务由认证账号和经验证的 `X-Health-Member` 限定，省略成员头时使用本人。字段以 OpenAPI 和 [模型 schema](app/schemas/models.py) 为准，AI 类型另见 [AI schema](app/schemas/ai.py)。

从仓库根目录执行测试，命令不会改变后续 shell 的工作目录：

```bash
(cd backend && .venv/bin/python -m pytest -q tests)
node --test frontend/tests/*.test.cjs
git diff --check
```

测试会覆盖 `backend/app/services/<domain>/` 的领域包路径。移动服务文件或前端页面时，必须同步更新测试、`pages.json`、路由常量和文档；本地运行数据位于 `backend/runtime`、`backend/uploads`，已在 Git 和 VS Code 搜索中排除。

后端测试在导入业务服务前使用独立 SQLite；使用 Compose 测试 API 前确认容器已按当前配置重建。VM 行为测试不替代 HBuilderX 编译、微信登录或真机验收。
