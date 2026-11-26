# 健康助手

uni-app / Vue 3 前端与 FastAPI 后端，提供账号隔离的健康档案、药箱、报告和诊疗记录，支持 OCR 核对归档、说明书来源核验及受控 AI 问答。后端服务按 `ai`、`auth`、`health`、`leaflets`、`medicines`、`notifications`、`ocr`、`platform`、`reports` 领域拆分，公共入口仍在 `app/api`。

## 当前状态

> 更新：2026-11-22。正式部署记录截至 2026-11-19；当前源码优化尚未部署，不表示实时监控结果。

- **后端已部署**：正式 API 8000、测试 API 18000 已升级家庭档案；正式数据库部署版本为 `0004_ocr_jobs`，保留 AI v2 和 OCR 数据库队列。
- **数据分流**：个人档案、报告和药箱走 MySQL 精确查询；公共知识和已审核说明书使用文档检索。删除旧私人向量没有删除 MySQL 原始健康数据。
- **验证记录**：后端 553 项、前端 95 项测试通过；独立 MySQL 迁移及最终备份恢复验收通过，原有字段与行数保留；向量集合为 4 条公共知识、0 条私人点。
- **源码未部署**：2026-11-22 增加迁移 `0005_runtime_controls`、短期可撤销登录、限流、指标、独立 OCR worker 和请求体验；正式库仍为 `0004`，不得直接重建为要求 `0005` 的源码镜像。
- **未完成事项**：正式停写备份/迁移、生产容器重建、远端 Actions、HBuilderX 构建发布、独立临床审核、生产微信登录和真机验收仍待完成。测试通过不等于这些验收完成。

## 文档导航

| 文档 | 阅读目的 |
| --- | --- |
| [项目状态](PROJECT_STATUS.md) | 已完成、已部署、待验收与下一步 |
| [后端使用与运维](backend/README.md) | 启动配置、当前镜像、索引维护、备份和安全回滚 |
| [AI v2](backend/docs/AI.md) | 查询分流、只读工具、会话、来源和能力边界 |
| [数据库结构](backend/docs/DATABASE.md) | MySQL 17 张业务表及版本表、成员关联、向量与数据保留 |
| [数据库迁移](backend/docs/MIGRATIONS.md) | 版本管理、家庭档案、类型化字段和恢复限制 |
| [OCR](backend/docs/OCR.md) | 当前识别范围、模型常驻、配置与评测口径 |
| [业务工作流](backend/WORKFLOWS.md) | 人工确认、说明书审核、库存与提醒 |
| [前端结构](frontend/docs/project-structure.md) / [API 契约](frontend/docs/backend-api-draft.md) | 前端开发与接口对接 |
| [历史记录](backend/docs/HISTORY.md) | 旧轮次实验、样本来源和部署证据，不作当前操作手册 |

## 快速启动

### Docker 后端

从仓库根目录执行。先通过根目录本地 `.env` 或部署环境配置凭证，勿提交密钥、令牌或数据库转储；完整配置见 [后端说明](backend/README.md#启动与配置)。

```bash
docker compose build backend ocr-worker notification-worker
docker compose up -d mysql qdrant searxng ocr-worker backend
docker compose ps
curl --fail http://127.0.0.1:8000/api/ping
```

首次配置先复制根目录 [.env.example](.env.example) 为 `.env`，生成真实随机密钥并设置数据库连接串。API 文档：`http://127.0.0.1:8000/docs`。生产源码要求数据库先迁移到 `0005_runtime_controls`；正式库目前仍是 `0004_ocr_jobs`，不要直接用当前源码重建线上 API。OCR worker 在 Compose 中独立运行。可选测试 API 仅绑定本机 18000：

```bash
docker compose --profile test build test-backend
docker compose --profile test up -d --wait test-mysql
docker compose --profile test run --rm --no-deps test-backend python -m scripts.migrate_database --apply --confirm-backup
docker compose --profile test up -d --wait --no-build test-backend
docker compose --profile test ps --all
```

新的 Compose 配置为测试 API 使用独立数据库和数据卷，关闭向量检索和微信通知；首次启动需先构建镜像并迁移空测试库。已运行的旧容器不会自动隔离，重建前仍须视作共享正式数据。通知 worker 另行启用，真实推送需微信模板和用户授权。正式库升级先执行版本迁移；当前库不能直接回滚到不识别成员的旧 API。按 [恢复限制](backend/docs/MIGRATIONS.md#恢复限制) 操作。

### 前端

用 HBuilderX 打开 `frontend/`，运行到微信开发者工具或构建目标平台；不要将源码目录当作小程序产物目录。接口环境由 [api.config.js](frontend/config/api.config.js) 配置。新版构建曾被沙箱禁止调用 `/bin/ps`，需调整对应策略或人工构建后验收。

## 功能与边界

- 健康档案、报告、诊疗、药箱、附件和 OCR 任务按认证账号隔离；OCR 经用户核对后才归档。
- 药箱支持产品身份、批次、核实库存、有效期、流水、计划和打卡；参考说明书不覆盖个人医嘱。
- AI v2 使用本地 Qwen、白名单只读工具和来源核验，支持有限呼吸道咨询及短期会话；不自动诊断、荐药、计算个人剂量或写业务记录。
- 说明书流程为来源发现、身份核验、简短转述、人工确认、待审及管理员批准；未审核内容不进入知识检索。
- 指标“参考范围内率”仅基于已确认数值和报告范围，不是整体健康评分或医学诊断。

## 本地验证

在仓库根目录执行；单元测试不替代编译、临床审核或真机验收：

```bash
(cd backend && .venv/bin/pip install -r requirements.txt -r requirements-migrations.txt -r requirements-leaflet-pdf.txt -r requirements-dev.txt)
(cd backend && .venv/bin/python -m pytest -q tests)
node --test frontend/tests/*.test.cjs
git diff --check
```

API 镜像只安装核心、向量检索和说明书浏览依赖；OCR worker 单独使用 `requirements-ocr.txt`，可选 reranker 使用 `requirements-reranker.txt`。本地运行 OCR 前需使用对应 worker 依赖环境，不要把 OCR 模型包安装进轻量 API 环境。
