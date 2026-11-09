# 健康助手

健康助手由 uni-app 前端和 FastAPI 后端组成，提供健康档案、药品管理、报告与诊疗记录、OCR 归档、受控 AI 问答和说明书来源核对。

- 当前状态与已知限制：[PROJECT_STATUS.md](PROJECT_STATUS.md)
- 后端部署、配置和 API 说明：[backend/README.md](backend/README.md)
- 业务数据流与安全边界：[backend/WORKFLOWS.md](backend/WORKFLOWS.md)
- 前端目录结构：[frontend/docs/project-structure.md](frontend/docs/project-structure.md)
- 当前 API 接口契约：[frontend/docs/backend-api-draft.md](frontend/docs/backend-api-draft.md)

## 目录

```text
frontend/    uni-app / Vue 3 小程序
backend/     FastAPI、SQLAlchemy、MySQL、OCR、RAG 与受控只读工具
```

## 本地启动

### Docker 服务

在仓库根目录启动 MySQL、Qdrant、SearXNG、API 和通知 worker：

```bash
docker compose up -d --build
```

检查容器和 API：

```bash
docker compose ps
curl http://127.0.0.1:8000/api/ping
```

API 文档：`http://127.0.0.1:8000/docs`。配置须放在本地 `.env` 或部署环境中；不要提交真实密钥、令牌或数据库转储。

### 前端

使用 HBuilderX 打开 `frontend/`，运行到微信开发者工具或构建目标平台。不要把源码目录直接当作微信小程序产物目录打开。接口地址和开发/生产环境选择位于 [frontend/config/api.config.js](frontend/config/api.config.js)。

## 主要能力

- 登录后按用户隔离健康档案、报告、诊疗记录、药箱、上传附件和 OCR 任务。
- 报告 OCR 需用户核对确认后归档；报告详情支持结构化展示和 Excel 导出。
- AI 使用本地 Qwen，支持本页连续对话、当前用户资料检索、来源编号校验和固定 allowlist 的只读工具。
- 药品说明书查找只返回筛选域名的企业/监管候选。HTML 或可提取文本 PDF 可在药箱页生成简短转述摘要；用户核对确认后仅进入待审核队列。
- 健康指标“参考范围内率”只基于最新已确认数值、单位和报告参考范围，不是整体健康评分或医学诊断。

## 验证

```bash
cd backend && .venv/bin/python -m pytest -q tests
node --test frontend/tests/*.test.cjs
```

HBuilderX / 微信开发者工具 / 真机运行仍需单独构建与验收。
