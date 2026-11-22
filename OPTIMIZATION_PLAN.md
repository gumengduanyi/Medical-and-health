# 健康助手系统优化实施方案

> 记录日期：2026-11-22。此文区分源码改动、自动化验证和生产部署状态。源码已落地不代表正式数据库、镜像或小程序已升级。

## 总结

本轮在保留原有家庭成员隔离、OCR 持久化作业、通知 outbox 和旧客户端路径的前提下，完成配置安全、认证刷新与撤销、AI 限流、指标/日志、独立 OCR consumer、数据库仓储、通知并发保护、RAG 共享缓存、请求网络体验和 CI 的代码实现。

已在本机验证：后端 593 项测试通过（默认全量命令跳过 2 项需外部服务的测试），另在本机临时 MySQL 9.6 / Redis 7.4.2 完成这 2 项真实集成测试；前端 113 项行为测试通过。独立 OCR consumer 就绪/退出、ASGI lifespan、真实数据库刷新/退出和指标抓取均通过隔离冒烟。Compose 配置与高严重度 Bandit 检查通过。HBuilderX 编译、真机、生产同版本 MySQL 8.4 及生产部署尚未验收。

## 现状与架构判断

### 已有基础

- AI 的个人数据走 MySQL 精确查询；公开知识及已审核说明书使用文档检索。模型没有写入业务数据的工具。
- 个人资料按账号及选定家庭成员隔离；OCR 已有数据库作业、租约恢复、成员归属和用户确认后归档。
- 通知已有授权额度和持久化 outbox；CI 与 API 行为测试已存在。
- 报告、药箱和诊疗有共同使用的 repository 与 owner/member 范围约束。

### 已修正的判断

- FastAPI 普通 `def` 路由在外部线程池运行，不能笼统说它会阻塞 ASGI 事件循环。同步 CPU 密集/OCR 和同步上传文件写入需隔离；现有异步路由的阻塞式 OCR 服务调用已从 HTTP 请求路径移除，上传写盘移入线程池。
- OCR 队列和通知 outbox 已存在，不再新造第二套队列表。通知仍需周期计算到期项，但发送领取采用数据库条件更新；不是无索引全表扫描方案。
- API 版本化采用 `/api/v1/*` 兼容别名，保留现有 `/api/*`，不强迫旧客户端切换。
- 前端图片压缩仅用于 OCR 临时副本，归档的附件原图不被替换；预处理失败明确提示并退回原图。

## 已实施方案

### 1. 安全与运行配置

- Compose 正式 MySQL 凭证、数据库连接串和 `AUTH_TOKEN_SECRET` 改为必填环境变量，默认不再使用弱口令；根目录 `.env` 被 Git 忽略，并提供根目录 [.env.example](.env.example)。
- 数据库、Qdrant、SearXNG 发布端口绑定到本机；服务添加可配置 CPU/内存限制。SearXNG 镜像固定到运行环境已解析的 digest。
- 生产启动校验 token secret 至少 32 个字符、拒绝通配 CORS；CORS 默认无来源、凭证模式关闭，显式配置时开放最少必需请求头。
- `backend/.env.example` 增补新配置项。Compose 接受 `REDIS_URL`，Redis 用可选 `cache` profile，不配置 Redis 时仍使用本地缓存。

### 2. 登录、速率限制与 API 兼容

- Access token 默认 1 小时，refresh token 7 天；refresh token 只保存哈希并单次轮换，退出吊销会话，access token 检查会话状态。刷新不会延长原会话绝对过期时间。
- 沿用项目既有 HMAC 签名 token 格式并加入服务端会话，没有将自定义格式误称为标准 JWT。通过数据库而非单进程 `slowapi` 存储实现账号配额；结构化日志使用标准库，避免额外引入 `structlog`。
- 原 `/api/*` 继续可用，同时暴露 `/api/v1/*`；两条路由共享同一持久化 AI 配额。
- AI 聊天按认证账号使用数据库滑动窗口限流，超额返回 429 和 `Retry-After`；限流存储不可用则拒绝调用并返回 503，不静默放行。

### 3. OCR、通知与数据访问

- API 与 OCR consumer 分离部署，但继续消费现有 `ocr_jobs` 数据库队列；API 可设 `OCR_WORKER_ENABLED=false`，OCR worker 复用同一卷和数据库，带健康检查及资源上限。
- 报告详情仅查询目标报告；报告、药品和诊疗的 owner 限定查询抽入 repository。药箱计划通过 join 批量读取，避免逐计划查药品；业务服务继续持有事务和库存/幂等校验，未引入泛型 CRUD 或跨事务自动提交。
- 上传内容读取有大小上限，文件写盘和同步成员解析不占用异步请求事件循环。
- 通知 outbox 批量大小可配置，待处理检索同时约束到期时间；并发 worker 仅能结束自己领取的 attempt，过期/被回收 worker 不再扣额度或发送。

### 4. 文档检索、日志和指标

- Redis 为可选公共文档查询结果二级缓存；cache key 对用户问题做 HMAC，不保存原始问题。缓存内容会重新验证结构、成员字段和文档准入；Redis 出错时记录去敏日志并走既有 Qdrant 查询，业务数据库出错仍返回明确失败，不当作空资料。
- 缓存键包含当前已审核语料内容摘要，文档变更后不会由其他 API worker 返回旧语料结果。私人资料及私人查询不缓存到共享 Redis。
- 请求增加 `X-Request-ID`、JSON 日志和限量、归一化路由标签的 Prometheus HTTP 指标；敏感异常只记录异常类型，不序列化完整异常内容。
- `/api/metrics` 和 `/api/v1/metrics` 默认关闭；配置不少于 32 个字符的 `METRICS_TOKEN` 后，以 Bearer 校验并输出 OCR、AI 会话、通知队列、DB pool 与 HTTP 统计。

### 5. 前端与持续集成

- 普通 API、上传和私有下载共享单次自动刷新逻辑；并发 401 共享同一次 refresh。账号/成员切换后的迟到结果继续拒绝；refresh 失败 401 才清会话，网络或 503 故障不误登出。
- 登录凭证写入存储失败不会在内存中伪装成持久登录；401、403、429 统一映射友好错误，保留重试时间，禁止向非 API origin 发送 Bearer token。
- 网络断开仅提示状态变化，不虚报请求成功。OCR 图片超过 2400 px 时压缩识别副本；压缩失败保留原图处理。
- [.github/workflows/tests.yml](.github/workflows/tests.yml) 运行前后端测试、独立 MySQL/Redis 集成检查、Compose 校验和高置信高严重度 Bandit 扫描。

## 数据库迁移与上线前事项

当前已部署正式库仍为 `0004_ocr_jobs`。本轮新增迁移 `0005_runtime_controls`，创建 `auth_sessions` 和 `rate_limit_buckets`，并为 outbox 增加 stale-claim 索引；API 启动会拒绝版本不是 `0005_runtime_controls` 的数据库。

部署前必须完成：

1. 用目标镜像在全新隔离 MySQL 和当前版本备份副本上执行迁移、重复迁移、回归、刷新竞争和回滚恢复演练。迁移函数对 MySQL DDL 的隐式提交不作自动回滚承诺。
2. 计划一次维护窗口：停止所有共享正式库 API 和 worker 写入，生成并验证可恢复的完整备份，再应用 `0005_runtime_controls`。启动新 API/OCR worker 并核对健康、日志、401/refresh/logout、限流、家庭成员边界和 OCR 租约。
3. 新 token 需 `sid` 会话声明，旧版 token 不会被新后端接受；升级前安排用户重新登录，提供明确的客户端升级/登录体验。
4. 本次 Docker 内部数据库文件系统只读，隔离容器未创建；Redis 镜像拉取被本机凭据助手阻断。随后改用允许的临时目录启动独立 MySQL 9.6，并编译官方 Redis 7.4.2，两个真实存储集成测试通过；它们不接触生产数据。不要重置 Docker 数据目录或改动现网容器，生产同版本 MySQL 8.4 与目标镜像仍须以 CI/隔离环境验证。
5. 配置与实测可用内存后才选择 Compose 默认 OCR/后端资源上限。HBuilderX CLI 实测被沙箱禁止调用 `/bin/ps`，需更新对应沙箱策略后编译，再完成微信开发者工具和真机验收；本轮未发布前端。
6. 既有 MySQL 数据卷不会因改 `.env` 自动轮换数据库用户密码；须在维护窗口按数据库账号管理流程更新密码、授权及连接串，先验证新连接，不能删除卷重新初始化。

具体迁移步骤见 [数据库迁移手册](backend/docs/MIGRATIONS.md)，运行配置见 [后端运维说明](backend/README.md)。

## 分批实施与验收清单

### 源码与本机自动化

- [x] 凭证/CORS/容器端口、镜像摘要和资源边界。
- [x] 短期 access、可吊销 refresh、持久化账号限流。
- [x] 数据库 `0005_runtime_controls` 迁移与双路由兼容。
- [x] 独立 OCR consumer、Repository 查询收敛、通知 stale attempt 防护。
- [x] 可选 Redis 公共结果缓存、结构化日志、受控 Prometheus 指标。
- [x] 前端刷新、离线状态、上传保护和识别图像预处理。
- [x] CI workflow、迁移/并发/成员隔离/缓存测试、静态检查。
- [x] 本地后端 593 项回归、前端 113 项行为测试；另两项独立 MySQL 9.6 / Redis 7.4.2 集成、ASGI 启动/认证/指标、OCR consumer 就绪/关闭冒烟、Compose 配置和 Bandit 高严重度检查通过。

### 尚未完成的发布验收

- [ ] 远端 GitHub Actions 的 MySQL 8.4/Redis 集成 job 通过。
- [ ] 正式数据库 `0005_runtime_controls` 迁移演练、停写备份与部署窗口执行。
- [ ] 正式容器重建、OCR 独立 consumer 健康、Prometheus 抓取与告警配置。
- [ ] HBuilderX 编译、新前端发布、微信开发者工具和真机验收。
- [ ] 生产凭证轮换与安全存储、微信登录、临床审核、OCR 独立数据集/压力测试。

## 参数与验收口径

| 配置 | 默认或要求 | 验收方法 |
| --- | --- | --- |
| `AUTH_TOKEN_SECRET` | 生产必填，至少 32 字符随机值 | 未配置/弱值不能启动；不要打印实际值 |
| `AUTH_TOKEN_TTL_SECONDS` / `AUTH_REFRESH_TTL_SECONDS` | 3600 / 604800 | 并发刷新只有一个成功；旧 refresh 不可重放；退出后 access 与 refresh 都失效 |
| `AI_RATE_LIMIT_REQUESTS` / `AI_RATE_LIMIT_WINDOW_SECONDS` | 20 / 60 | 同账号并发与两套 API 路径共享配额；不同账号独立；存储故障返回 503 |
| `OCR_WORKER_ENABLED` | 本机 true，Compose API false、consumer true | API 立即返回 202；consumer 重启能恢复租约；生产模型 RSS 需重新测量 |
| `REDIS_URL` / `RAG_SHARED_CACHE_SECONDS` | 空 / 600 | 不设 Redis 时可用；不可用有明确日志；新语料 revision 不使用旧缓存 |
| `METRICS_TOKEN` | 空时关闭，生产启用至少 32 字符 | 无 token 不暴露数据；计数标签无账号 ID、报告 ID 或原始请求路径 |
| `LOG_JSON` / `LOG_LEVEL` | true / INFO | 关联 `X-Request-ID`，不记录原始问题、令牌、SQL 参数和健康原文 |

本轮没有以单元测试代替吞吐、真实 OCR 准确率、临床审查或微信真机验收；没有声称时延或内存已达到未经实测的目标。
