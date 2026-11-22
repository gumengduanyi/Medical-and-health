# 前端 API 契约

更新：2026-11-22。本文记录前端使用的接口分组；文件名保留以兼容原链接，不表示仍是旧草案。服务端保留 `/api/*` 并提供兼容别名 `/api/v1/*`。字段以服务端 OpenAPI (`/docs`)、[业务 schema](../../backend/app/schemas/models.py) 和 [AI schema](../../backend/app/schemas/ai.py) 为准，接口环境由 [api.config.js](../config/api.config.js) 决定。

AI v2 后端已部署，新版前端尚未构建发布；下列新字段是已提供的接口能力，不表示对应页面已通过真机验收。

除 `GET /api/ping` 和公开来源搜索外，用户资料、药品、报告、诊疗、AI、附件、OCR 和说明书操作均需登录。owner 由后端令牌决定，客户端提交的 `profile_id` 不可用于选择其他用户数据。

## 接口分组

- `/api/auth`：微信登录、当前用户、刷新 access token、退出。刷新令牌单次轮换，认证会话可吊销；部署切换后旧 token 需要重新登录。生产环境需要配置微信 AppID/AppSecret。
- `/api/members`：当前账号成员列表/新增；`/{member_id}` 支持 PUT 编辑、DELETE 归档。只支持单账号管理，不跨账号共享，不能归档本人。
- `/api/health`：档案、已确认记录、指标、`GET /score` 报告参考范围内率；不代表整体健康或医学诊断。
- `/api/reports`：报告 CRUD；`/{id}/export` 下载 Excel。
- `/api/visits`：诊疗记录 CRUD。
- `/api/medicines`：药品、批次、库存流水、提醒和服药计划。
- `/api/ocr`：报告/药品异步任务、状态查询和用户确认归档；任务状态只允许创建者查询。前端提交后轮询 `jobId`，报告识别可能持续数分钟；客户端等待上限约 30 分钟，超时或网络中断时会保留任务 ID，并在同账号/成员重新进入对应页面时恢复轮询。
- `/api/upload`：认证上传；`/assets/{filename}` 仅允许文件所属用户读取。
- `/api/leaflets`：`auto-discover` 返回域名筛选来源；`source-preview` 读取 allowlist HTML/可提取文本 PDF 并返回身份匹配和简短摘要；`source-confirm` 需 `confirmed=true`，保存为 `pending_review`；审核接口需管理员权限。
- `POST /api/ai/chat`：本轮消息、最多 20 条历史和可选 context；兼容文本响应，另提供状态、卡片、追问和短期会话。只读工具不可写业务数据。
- `GET /api/ai/advice`：当前账号的资料完善提醒。
- `GET /api/metrics` 不属于业务 API，是默认关闭且由独立 Bearer 指标令牌保护的 Prometheus 抓取端点。
- `DELETE /api/ai/sessions/{session_id}`：认证账号清空其短期 AI 会话。
- `/api/notifications`：订阅授权状态和提醒；真实微信推送还依赖模板、用户授权与 worker 配置。
- `/api/workflows`：字段核查、药箱风险和趋势分析。

## 登录刷新与通用错误

登录结果继续返回 `token`、`accessToken`、`user`、`expiresIn`，新增 `refreshToken`。`POST /api/auth/refresh` 仅提交 `refreshToken`，不附个人成员头，成功返回轮换后的同形响应；同一个 refresh token 只允许一次成功。`POST /api/auth/logout` 要求 Bearer access token，服务端吊销同会话的 access/refresh。原 HMAC token 格式沿用，但旧 token 缺少新会话声明，需重新登录。

统一请求、上传与私有下载遇到 401 时共享单次刷新并只重试一次。临时网络/503 失败保留会话；refresh 被拒绝才清理登录态。换账号/退出期间到达的刷新结果不能恢复旧账号；仅 token 轮换不清除家庭成员选择。429 错误保留 `retryAfter` 秒，其他失败继续以拒绝 Promise 返回页面处理，不自动重复写操作。

应用启动监听网络状态，断网时明确提示。OCR 识别前将大于 2400px 的图片等比缩小为质量 90 的临时副本；附件上传仍保留原图。平台不支持或预处理失败时明确提示使用原图，服务端原有体积/像素限制继续有效。

## 家庭成员与未知状态

个人档案、报告、诊疗、药箱、附件、OCR 和 AI 请求通过 `X-Health-Member` 指定成员，后端核验属于当前账号且未归档；省略时默认本人，兼容旧客户端。`owner_id` 仍来自令牌，AI context 中的 `profile_id` 不授予权限。切换成员须清理旧页面上下文，不能将另一成员的 `session_id` 继续用于聊天。

前端源码在统一请求、上传和私有下载中附带成员头，并拒绝切换后的迟到响应；成员选择在退出/换账号时清空。归档成员保留资料但禁止后续访问，不等同删除。

健康档案新增 `allergy_status`、`disease_status`、`family_history_status`（`unknown/none/known`）；旧默认“无”不自动视为明确否认。新增可空 `age_years`、`height_cm`、`weight_kg`，已知年龄 0 与未知 NULL 分开，旧整数兼容字段保留。详见 [数据库迁移](../../backend/docs/MIGRATIONS.md)。

## 说明书预览与确认

1. `POST /api/leaflets/auto-discover` 提交药名及可选规格/厂家/批准文号，返回经域名筛选的候选链接。没有来源时返回空结果，不回退百科。
2. `POST /api/leaflets/source-preview` 提交 `genericName`、`sourceUrl` 及已知身份字段。服务端限制 HTTPS allowlist 域名、安全重定向、响应体积和格式；返回身份状态、章节简短 AI 转述、`previewId` 和 `contentHash`。整段源文不返回或持久化。
3. 用户核对并可编辑摘要后，调用 `POST /api/leaflets/source-confirm`，提交预览 token/hash、药品身份、摘要章节和 `confirmed: true`。创建结果仅为待审核草稿，不会自动进入 RAG。

扫描型或加密 PDF、读取失败、身份冲突或没有目标章节时不生成可保存摘要。用户可打开来源链接核对原文。

## AI v2 连续对话与引用

前端源码发送当前页面最近 12 条 user/assistant 消息；请求 schema 最多接受 20 条。收到 `session_id` 后，在后续请求 `context.session_id` 原样回传。服务端不接受客户端选择其他账号的授权范围，`profile_id` 不能替代认证。

| 响应字段 | 含义 |
| --- | --- |
| `content`、`sources` | 保留旧客户端文本及来源兼容 |
| `safety_notice`、`requires_clinician` | 边界提示及是否提示专业医疗评估 |
| `status` | `ready`、`empty`、`needs_clarification`、`unavailable`、`limited`，不可将服务失败显示成无记录 |
| `intent` | `conversation`、`personal_query`、`symptom_consult`、`medicine_knowledge`、`product_leaflet`、`public_knowledge`、`clarify` |
| `cards` | 卡片数组，每项 `kind`、`title`、`text`、`source_ids`；类型含事实、趋势、照护、警告、选择、状态 |
| `questions` | 追问数组，每项 `id`、`text`、`choices`；无选择时可文本补充 |
| `session_id` | 当前账号绑定的短期会话标识；不可当永久记录 ID |

清空会话成功返回 204，未登录返回 401，其他账号会话返回 404；前端等待成功后才清空页面，失败保留原内容并提示。客户端页面聊天不持久化，服务端仅保存有界症状事实及选定查询参数；数据库会话跨 API worker 共享，空闲 30 分钟失效并在后续访问时清理，不建立个人向量记忆。私人会话状态可能出现在数据库备份中，应纳入备份留存/销毁策略。

个人档案、报告和药箱使用账号限定 MySQL 查询，公共知识和已审核说明书才用文档检索。引用绑定本轮提供的来源；数值与来源检查不是独立医学语义审核。具体产品身份不完整、来源未读或不匹配时必须显示相应状态，不将参考用法保存为个人医嘱。详见 [AI 策略](../../backend/docs/AI.md)。
