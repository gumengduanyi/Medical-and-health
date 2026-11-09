# Python FastAPI 后端

FastAPI 服务为 uni-app 前端提供登录、健康档案、药箱、报告、诊疗、上传/OCR、说明书、通知和 AI 接口。

业务数据保存在 MySQL，并按认证用户 ID 隔离。AI 使用本地 Qwen、RAG 和固定 allowlist 的只读工具检索当前用户可见的数据及公共来源；模型不能执行写操作。答案返回本轮可核验的来源引用和安全提示，不替代医生诊断。

## RAG 配置

本地开发通过 `.env` 配置 MySQL、Qdrant、本地模型和 SearXNG。搜索摘要仅作为带来源的候选线索，不能冒充已核验的官方原文。

```bash
# Keep real values in a local .env or deployment secret store; never commit them.
DATABASE_URL=mysql+pymysql://<user>:<password>@localhost:3306/health_assistant
UPLOAD_DIR=./uploads
AUTH_TOKEN_SECRET=<long-random-secret>
AUTH_TOKEN_TTL_SECONDS=604800
WECHAT_APP_ID=<mini-program-app-id>
WECHAT_APP_SECRET=<mini-program-app-secret>
VECTOR_DB_URL=http://localhost:6333
LOCAL_LLM_BASE_URL=http://localhost:11434
LOCAL_LLM_MODEL=qwen2.5:7b
LOCAL_LLM_ENABLED=true
EMBEDDING_MODEL=bge-m3
RERANKER_ENABLED=false
RAG_TOP_K=4
RAG_CANDIDATE_K=20
WEB_SEARCH_ENABLED=true
WEB_SEARCH_URL=http://127.0.0.1:8080/search
```

AI 请求必须使用登录令牌；个人语料始终按认证用户 ID 查询，客户端提交的 `profile_id` 不决定数据范围。后端用固定白名单调度最多 4 个只读工具（公共知识、当前用户资料、已审核说明书、允许域名的来源读取/本地搜索），没有写入工具。每条事实用结构化来源编号返回，后端只展示本轮实际提供的来源；来源未读或身份不匹配时不得当作说明书结论。AI 无法验证来源时会提示不足，急症关键词会建议及时线下就医。对话历史由前端提供，仅保留当前页面最近 12 条，不持久化。

模型由环境变量配置。`Settings` 默认使用 `qwen3:14b`，仓库 Docker Compose 将服务覆盖为本地 `qwen2.5:7b`；上线环境应按实际已安装的 Ollama 模型设置 `LOCAL_LLM_MODEL`。向量检索在 `VECTOR_DB_URL` 配置后使用 Ollama Embedding；无可用向量服务时回退本地关键词检索。Reranker 可通过 `RERANKER_ENABLED` 和本地缓存目录启用，不要求聊天请求时联网下载。

Reranker 模型不会在聊天请求链路里联网下载；如果本地缓存不存在，系统会自动跳过重排序，避免接口被 Hugging Face 网络超时拖慢。首次准备模型可单独执行：

```bash
HF_HUB_DOWNLOAD_TIMEOUT=120 HF_HUB_ETAG_TIMEOUT=120 .venv/bin/python - <<'PY'
from sentence_transformers import CrossEncoder
from app.core.config import settings
CrossEncoder(settings.reranker_model, cache_folder=settings.reranker_cache_dir)
PY
```

### 本地启动 MySQL + Qdrant

项目根目录提供了 `docker-compose.yml`：

```bash
docker compose up -d mysql qdrant
```

对应 `.env` 示例：

```bash
DATABASE_URL=mysql+pymysql://<user>:<password>@localhost:3306/health_assistant
VECTOR_DB_URL=http://localhost:6333
VECTOR_COLLECTION=health_documents_bge_m3
```

如果 `VECTOR_DB_URL` 为空或 Qdrant 未启动，系统会自动回退到本地检索，不影响接口启动。

## 启动

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-leaflet-pdf.txt
cp .env.example .env
uvicorn app.main:app --host 0.0.0.0 --port 8000 --loop asyncio --http h11 --workers 1
```

macOS + Python 3.14 的本地环境可用单进程 `asyncio + h11` 配置；生产请使用容器或进程管理器。

## OCR 配置

报告 OCR 使用 PaddleOCR PPStructureV3，保留表格识别、版面分析、文档方向分类和矫正。药品 OCR 单独使用 PaddleOCR PP-OCRv5 中文文本识别，仅执行文字检测与识别，关闭文档方向分类、文档矫正和行方向分类，不运行 PPStructureV3 版面分析或表格识别。两条流程均通过配置的 `OCR_PYTHON` 子进程调用 PaddleOCR 环境：

```bash
OCR_PYTHON=/path/to/ocr-venv/bin/python
OCR_OUTPUT_DIR=./uploads/ocr
OCR_TIMEOUT_SECONDS=600
OCR_MEDICINE_TIMEOUT_SECONDS=300
OCR_MAX_SIDE=2400
OCR_MAX_IMAGE_PIXELS=40000000
OCR_MAX_PENDING_JOBS=2
```

OCR 会在解码前检查图像像素上限，并把输入缩放到配置的最长边；药品 OCR 与报告 OCR 共用单线程执行器，默认最多接受 1 个运行任务和 1 个排队任务，过载时返回 HTTP 503 和 `Retry-After`。药品任务使用较短的专用超时，历史终态任务只保留最近 500 条。Docker Compose 将 PaddleX 模型缓存保存在 `paddlex_data` 卷中，容器重建后无需重新下载模型。

接口：

- `POST /api/ocr/reports/scan`：上传报告、化验单、诊断记录图片，创建 OCR 异步任务并返回 `jobId`。
- `POST /api/ocr/medicines/scan`：上传药盒或药品图片，创建 OCR 异步任务并返回 `jobId`。
- `GET /api/ocr/jobs/{job_id}`：仅任务创建者可查询 OCR 状态及识别字段；内部磁盘路径不会返回。`storedFile` 为当前账号受保护的附件地址。
- `POST /api/upload/photo`：保存手机上传的图片并记录上传资产。
- 上传文件和 OCR 任务都要求登录；上传附件通过 `GET /api/upload/assets/{filename}` 下载，服务不会公开挂载整个 uploads 目录。

药箱 OCR 只识别包装字段，不自动查找或保存说明书。用户可单独搜索 allowlist 来源，再预览网页/文本 PDF 中 `作用功效`、`用法用量`、`禁忌` 章节的简短 AI 转述摘要。药品身份未确认、规格冲突或页面无法提取时不会给出可保存摘要。用户可编辑摘要并显式确认，草稿以 `official_source_ai_summary` 保存到 `drug_leaflets` / `drug_leaflet_sections`，状态为 `pending_review`；审核前不会进入 RAG。页面原文只在内存中处理，不写入附件目录或数据库。

## 药品说明书自动采集

新说明书来源预览使用受限 HTTPS 抓取和 `pypdf`，不需要启动 Playwright。只允许配置的企业/监管域名及同一 allowlist 内的 HTTPS 重定向，并限制文件大小、超时和格式；遇到登录、验证码、禁止访问、不可提取文本的 PDF 或来源身份冲突时停止读取。旧 Playwright/百科采集代码仅为兼容保留，不再参与新的自动发现流程，也不绕过网站安全验证。

说明书发现通过本地 SearXNG 搜索药名和规格，只返回域名筛选后的企业/监管来源链接；无结果时不回退百科。药箱表单可对候选链接调用 `POST /api/leaflets/source-preview`：服务端只读取 allowlist HTTPS 域名下的 HTML 或可提取文本 PDF，限制重定向与文件大小，核对药品身份后由本地模型生成简短转述摘要。整段来源原文不会返回给客户端或写入磁盘；身份冲突、未识别文本或来源不可读时不会生成可保存摘要。

用户在前端核对药名、规格、身份差异和摘要并明确确认后，调用 `POST /api/leaflets/source-confirm` 保存编辑后的摘要为 `pending_review`。它不会自动批准或进入 RAG；只有管理员审核后才可供 AI 检索。搜索结果链接仍可由用户打开查看原文。上游搜索引擎可能无结果、限流或来源页面不可读取，系统不会绕过限制。

例如：

```bash
curl -X POST http://localhost:8000/api/leaflets/auto-discover \
	-H 'Authorization: Bearer YOUR_LOGIN_TOKEN' \
	-H 'Content-Type: application/json' \
	-d '{
		"generic_name": "阿托伐他汀钙片",
		"manufacturer": "生产企业名称",
		"approval_number": "国药准字H00000000",
		"specification": "20mg"
	}'
```

当前只收录三个知识类别：`作用功效`、`用法用量`、`禁忌`。正式说明书的“适应症”“作用与功效”和“药品禁忌”等标题会归一化；其他章节不会写入知识库。

新流程先读取指定来源并核验身份，返回章节的简短 AI 转述摘要（不是原文）：

```bash
curl -X POST http://localhost:8000/api/leaflets/source-preview \
	-H 'Authorization: Bearer YOUR_LOGIN_TOKEN' \
	-H 'Content-Type: application/json' \
	-d '{
		"genericName": "Panadol",
		"specification": "500mg",
		"sourceUrl": "https://www.medicines.org.uk/emc/product/100367/pil"
	}'
```

核对并可编辑摘要后，使用返回的 `previewId`、`contentHash` 和 `confirmed: true` 调用 `POST /api/leaflets/source-confirm`。确认仅创建 `pending_review` 草稿，不直接进入 RAG；管理员审核后才发布。来源原文只在服务端内存处理，不返回或持久化。已审核说明书会记录审核人、审核时间和审核备注。

OCR 返回结果仍需要用户确认后再入库；未确认内容不要直接进入 RAG 证据池。

## 主要接口

除 `GET /api/ping` 外，个人数据、AI、上传和 OCR 接口都要求 Bearer 登录令牌。读写按当前认证用户隔离；空 owner 的历史资料不会自动归属给新用户。附件由 `/api/upload/assets/{filename}` 经过 owner 校验后读取，不公开挂载 uploads 目录。

- `/api/auth`：微信登录、当前用户、退出。
- `/api/health`：档案、当前账号记录和指标、`GET /score` 报告参考范围内率。
- `/api/reports`：报告 CRUD 与 `/{id}/export` Excel 下载。
- `/api/visits`：诊疗记录 CRUD。
- `/api/medicines`：药品和批次、库存流水、提醒及服药计划。
- `/api/ocr`：异步报告/药品识别、任务状态与用户确认归档；任务状态仍在内存中，重启会丢失。
- `/api/upload`：认证上传和私有附件下载。
- `/api/leaflets`：`auto-discover` 域名筛选来源，`source-preview` HTML/PDF摘要预览，`source-confirm` 用户确认后保存为待审核草稿，审核队列和批准接口。
- `/api/ai/chat`：当前页面连续对话、owner-scoped RAG、固定只读工具和可校验引用；不暴露模型可调用的写工具。
- `/api/notifications`：订阅状态与通知记录，实际推送另需微信模板/授权及 worker 配置。
- `/api/workflows`：输入字段核查、药箱和趋势分析。

完整路由以 `app/api/` 与 OpenAPI (`/docs`) 为准。
