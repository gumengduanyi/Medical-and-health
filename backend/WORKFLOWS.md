# 资料工作流

本轮提供确定性核查流程，由后端规则执行；不要求额外的多智能体框架或模型。

## 接口

以下接口均要求登录，并只处理本次请求明确提交的资料，不会自行查询全库个人资料。

| 接口 | 请求 | 返回 |
| --- | --- | --- |
| POST /api/workflows/verify | fields 数组 | 缺失、重复、无效日期、低置信度核对项 |
| POST /api/workflows/cabinet | medicines 数组；可选 as_of、low_stock、expiry_days | 库存、临期、过期、身份缺失及可能重复记录 |
| POST /api/workflows/trends | records 数组 | 按同名指标和相同单位分组的已确认结果、变化量、参考范围变化和排除原因 |
| GET /api/workflows/sources | 无 | 监管查询和企业说明书来源的实际接入状态 |
| POST /api/leaflets/auto-discover | 药名、可选规格/厂家/批准文号 | 只返回域名筛选后的企业/监管来源链接 |
| POST /api/leaflets/source-preview | 药品身份字段、候选链接 | 读取允许的 HTML/PDF，返回身份核对和简短 AI 转述摘要，不返回原文 |
| POST /api/leaflets/source-confirm | previewId、contentHash、人工确认及编辑后摘要 | 保存为 `pending_review` 草稿，需管理员审核后进入 RAG |

默认低库存阈值为 3，临期阈值为 30 天；前端药箱显示这些默认值，接口允许指定阈值。药品库存由非负整数 `stock`、单位 `stock_unit` 和核实标记 `stock_verified` 组成；历史数量未经核验且单位为空。只有已核实且有单位的库存才参加低库存比较和原子补货。新增/编辑要求非空药名、库存为非负整数，有效期为空或真实有效的 `YYYY-MM-DD` 日期。初始化不会自动创建演示药品，也不会删除已有记录。

药品接口：`GET /api/medicines` 列表；`GET /api/medicines/{id}` 详情；`POST /api/medicines` 和 `PUT /api/medicines/{id}` 写入包含 `stock_unit`、`stock_verified` 的记录；`POST /api/medicines/{id}/restock` 接受 `{ "quantity": 正整数 }`，只在库存已核实且单位非空时执行数据库原子加法；`GET /api/medicines/search?q=...` 只按说明书审核 chunks 做相关性检索，不返回个人档案、药箱或通用知识，返回 `ready/empty/unavailable` 状态、内容、来源链接及章节。检索结果是相关已审核知识，不代表已确认药品身份，也不是生成的用药建议。说明书列表仅向调用者展示已审核记录。重复检查依赖批准文号、规格和厂家，不能替代成分重复检查；现有药品模型没有结构化成分，因此尚不输出重复成分结论。

报告只处理 `status=已确认`、有效检查日期、明确有限数值且带单位的结果。不同单位分别展示，不自动换算；同一指标同日多条结果不计算变化量，参考范围变化单独提示。结果保留报告 ID 和日期作为证据。检查方法不同的同名指标仍需人工核对，不能据此诊断。

## OCR 归档

前端支持编辑识别值、单位和检查日期。归档前调用资料核对接口，显示核对清单和确认弹窗；`POST /api/ocr/confirm` 必须带 `confirmed=true`，报告还需要 `recordDate=YYYY-MM-DD`。缺少日期不会用上传日期冒充检查日期。药品有效期不再用生产日期填充。

报告录入支持多张图片和报告附件，通过登录后的 `POST /api/reports` 保存；`GET /api/reports` 列表，`GET /api/reports/{id}` 详情，`PUT /api/reports/{id}` 编辑，`DELETE /api/reports/{id}` 删除。创建和编辑要求 `confirmed=true` 和有效的 `reportTime`，同步 OCR 指标和当前用户拥有的趋势记录。前端提交用户编辑后的字段，并在提交前执行资料核对。多张图片作为附件保存，目前只自动识别首张图片，不代表已完成所有附件的 OCR。

诊疗时间线页面使用 `/api/visits` 的 GET/POST 和 `/{id}` GET/PUT/DELETE 完成列表、创建、查看、修改、删除。新增与编辑表单单独打开页面，保存或取消后返回时间线。记录包含就诊日期、医院、科室、诊断、症状、医生建议、涉及用药和备注；按当前登录用户隔离。记录中的用药建议不会自动更新药箱。

识别图片和 OCR 输出仍由后端文件目录保存；上传附件 owner、OCR 任务 owner 和报告/药品关联 owner 必须匹配当前登录账号。对外不公开挂载 uploads 目录，不在 OCR 响应中返回容器磁盘路径。确认操作仍有审计和附件到期清理等后续工作。

## 说明书拆分和确认

- `leaflet_browser.py`：独占工作线程持有 Playwright，跨请求只在该线程创建、读取和释放浏览器；每次访问创建新页面。
- `leaflet_parser.py`：章节边界、别名归一化和目标章节提取。
- `leaflet_identity.py`：匹配、未提供、明确冲突分开表示。
- `leaflet_candidates.py`：按用户保存短期内存快照，默认 30 分钟到期、最多 100 份；重启/多进程会丢失候选，需要重新发现。
- `leaflet_service.py`：工作流编排、用户确认后归档、管理员审核和向量同步状态。

先调用 `/api/leaflets/auto-discover` 获取经域名筛选的来源链接，再将所选 URL 和药品身份提交到 `/api/leaflets/source-preview`。来源 URL 和重定向必须保持 HTTPS 且落在 allowlist 域名内；限制响应体积与可解析类型，只支持可提取文本的 HTML/PDF。系统在内存中处理源文档，调用本地模型生成简短转述摘要，不向客户端返回或持久化整段原文。页面抽取不到目标章节或药品通用名身份不匹配时，不提供可保存摘要。

用户核对身份和编辑摘要后，需显式确认并调用 `/api/leaflets/source-confirm`；服务端验证用户归属、preview token、内容 hash 和药品身份，再保存摘要为 `pending_review`。该记录不会自动批准或进入 RAG；管理员审核后才可检索。预览 token 短时有效并绑定用户身份。无法读取的链接仅作为核对线索；无来源链接时可由用户手动填写 `/api/leaflets/drafts`，也需审核。新自动发现流程不再回退百科。

确认人和确认时间存入说明书表，归档状态为 `pending_review`；管理员审核后为 `approved`，RAG 只读取已审核内容。索引状态为 `pending/synced/failed/disabled`；失败时管理员可再次审核同一记录重试。数据库初始化为既有表添加确认和索引状态字段。历史未记录确认人的待审资料必须重新发现和确认。

说明书来源读取仅服务于候选预览；AI摘要不是官方原文，也不是已审核医学知识。遇到登录、验证码、访问限制、非文本 PDF 或身份冲突时停止读取，不绕过限制。百科候选不再参与新的自动发现流程。

## 正式来源调查与限制

来源域名 allowlist 位于 `app/services/leaflet_search.py`，当前包含国家药监、部分药品说明书站点和已配置的生产企业域名。域名通过筛选只说明来源网站符合 allowlist，不保证具体页面与药品身份完全一致；预览仍需逐项核对药名、规格、厂家和批准文号。

`source-preview` 仅接受 HTTPS allowlist URL 与同一 allowlist 内的安全重定向，文件大小上限 15 MB，支持 HTML 和可提取文本的 PDF。原始页面只在后端内存处理；本地模型输出目标章节的简短转述摘要，不向前端返回或持久化长段原文。AI摘要仍可能出错，应与原始链接核对。扫描图像型/加密 PDF、验证码、登录或来源不可达时会停止，不绕过站点限制。自动发现不再回退百度百科。

## 后端测试隔离

`backend/tests/conftest.py` 在收集测试、导入业务模块之前强制设置 `DATABASE_URL=sqlite://`，避免 `data_store` 的导入初始化迁移或填充真实数据库。需要持久化或并发的测试自行创建独立数据库并清理。运行测试时可指定项目内的 `--basetemp=runtime/pytest`，避免使用系统临时目录。

## 后续验收与技术债

- OCR job 状态仍在内存中，服务重启后不能恢复；需要持久化、过期清理及异常恢复策略。
- 旧 owner 为空的数据保留且不自动认领；显式认领流程尚未实现。
- 微信真实登录、通知模板订阅和发送需要生产 AppID/AppSecret、模板审核、用户授权及真机验证。
- 说明书来源摘要需继续用不同供应商 HTML/PDF 做身份匹配与准确性评估；来源不可读或匹配不完整时应保持候选/失败状态，不自动进入 RAG。
- AI 来源编号验证能证明引用 ID 对应本轮返回来源，但不是独立医学语义蕴含验证；需要扩充医学安全与拒答评测。
- 多档案/家庭成员授权、成分级重复药物识别、OCR 修改审计和生产监控仍需后续设计。

前端药箱通过管理页显示库存/有效期核查，支持同药多批次、库存流水、提醒阈值和服药计划。库存扣减仅在实际打卡后进行；旧库存百分比不自动换算。无提醒不代表医学安全。

详情中的说明书入口对药名、厂家、规格和批准文号逐项匹配，区分完全匹配、部分匹配、身份冲突和资料不足；匹配一致不意味着百科成为正式说明书。候选仍通过查找→用户核对→提交人工审核流程；未审核资料不进入检索。访问受限、找不到和失败状态均需人工处理。

药箱管理中心提供同药多批次、库存流水、逐记录提醒阈值和每日服药计划。只有身份字段和库存单位一致的记录才归组，默认服用按有效期由早到晚扣减，排除过期、日期缺失及待核实库存，也可手动指定批次。丢弃与盘点针对所选批次；变动写入账本，通过操作标识避免重复扣减，撤销由后端检查能否安全回退。不同单位不自动换算。

计划由用户按医嘱填写每日时间、每次数量及起止日期，采用北京时间；打卡成功后才扣库存，当日过时未打卡待处理，跨日未打卡记为漏服，不自动补服或扣减。执行率依据实际计划和打卡计算。库存提醒与服药待办均可在应用内查看；微信消息还依赖有效小程序身份、模板、订阅授权与 Docker 提醒工作进程，配置缺失不能视为已启用。历史无主记录保留，需管理员明确认领，不自动分配给首个登录账户。

### Docker 微信提醒配置

通过部署环境设置 `WECHAT_APP_ID`、`WECHAT_APP_SECRET`、`NOTIFICATIONS_ENABLED=true`，不要将真实密钥提交到仓库。`NOTIFICATION_TEMPLATES` 是事件到模板 ID 的 JSON 映射，例如 `{"dose":"模板ID","low_stock":"模板ID","expiry":"模板ID"}`；`NOTIFICATION_FIELD_MAPPING` 将各模板的真实字段名映射到 `title`、`time` 或 `message`，例如 `{"dose":{"thing1":"title","time2":"time","thing3":"message"}}`，每个启用的事件都必须配置对应字段。字段须与微信后台审核模板一致。

API 与 `notification-worker` 必须连接同一个数据库并共享微信配置。用 `docker compose up -d --build backend notification-worker` 启动，`docker compose logs notification-worker` 检查任务；默认每 30 秒轮询。`NOTIFICATION_PAGE` 默认指向小程序药箱管理中心。计划、打卡与扣减日期统一按 Asia/Shanghai 计算，不依赖容器系统时区。

用户需在微信小程序内主动点击订阅，授权不是永久授权，也不保证最终送达。无配置或开发环境模拟身份时通知明确禁用；生产登录通过微信 `jscode2session` 获取真实身份，不回退到模拟登录。发送结果不确定的消息不会自动重发，以避免重复通知。上线仍需使用真实模板、微信授权和真机验证。

回归测试命令：`cd backend && .venv/bin/python -m pytest -q tests` 和 `node --test frontend/tests/*.test.cjs`。Vue 模板编译及真机交互仍需使用 uni-app/HBuilderX 环境；行为测试不替代小程序构建或真机验收。
