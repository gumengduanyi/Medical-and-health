# 前端 API 契约

本文记录 `frontend/` 使用的当前接口分组。字段级契约以服务端 OpenAPI (`/docs`) 和 `backend/app/schemas/models.py` 为准；基地址由 `frontend/config/api.config.js` 的开发/生产配置决定。

除 `GET /api/ping` 和公开来源搜索外，用户资料、药品、报告、诊疗、AI、附件、OCR 和说明书操作均需登录。owner 由后端令牌决定，客户端提交的 `profile_id` 不可用于选择其他用户数据。

## 接口分组

- `/api/auth`：微信登录、当前用户、退出。生产环境需要配置微信 AppID/AppSecret。
- `/api/health`：档案、已确认记录、指标、`GET /score` 报告参考范围内率；不代表整体健康或医学诊断。
- `/api/reports`：报告 CRUD；`/{id}/export` 下载 Excel。
- `/api/visits`：诊疗记录 CRUD。
- `/api/medicines`：药品、批次、库存流水、提醒和服药计划。
- `/api/ocr`：报告/药品异步任务、状态查询和用户确认归档；任务状态只允许创建者查询。
- `/api/upload`：认证上传；`/assets/{filename}` 仅允许文件所属用户读取。
- `/api/leaflets`：`auto-discover` 返回域名筛选来源；`source-preview` 读取 allowlist HTML/可提取文本 PDF 并返回身份匹配和简短摘要；`source-confirm` 需 `confirmed=true`，保存为 `pending_review`；审核接口需管理员权限。
- `/api/ai/chat`：本轮消息、最多 20 条历史和可选 context；响应含回答、来源卡片与安全提示。固定只读工具不可写业务数据。
- `/api/notifications`：订阅授权状态和提醒；真实微信推送还依赖模板、用户授权与 worker 配置。
- `/api/workflows`：字段核查、药箱风险和趋势分析。

## 说明书预览与确认

1. `POST /api/leaflets/auto-discover` 提交药名及可选规格/厂家/批准文号，返回经域名筛选的候选链接。没有来源时返回空结果，不回退百科。
2. `POST /api/leaflets/source-preview` 提交 `genericName`、`sourceUrl` 及已知身份字段。服务端限制 HTTPS allowlist 域名、安全重定向、响应体积和格式；返回身份状态、章节简短 AI 转述、`previewId` 和 `contentHash`。整段源文不返回或持久化。
3. 用户核对并可编辑摘要后，调用 `POST /api/leaflets/source-confirm`，提交预览 token/hash、药品身份、摘要章节和 `confirmed: true`。创建结果仅为待审核草稿，不会自动进入 RAG。

扫描型或加密 PDF、读取失败、身份冲突或没有目标章节时不生成可保存摘要。用户可打开来源链接核对原文。

## AI 连续对话与引用

前端发送当前页面最近 12 条 user/assistant 消息；离开页面后不持久化聊天记录。回答引用只绑定后端本轮实际提供的来源。该检查验证引用编号与来源对应，不等同独立医学语义审核；来源未读或身份不完整时必须显示对应状态。
