# 数据库结构与数据保留

> 核对：2026-11-19，正式运行库版本 `0004_ocr_jobs`。迁移以既有列、行数和内容摘要验证数据保留，不在文档展示个人原文。字段定义见 [业务 ORM](../app/db/models.py)、[通知 ORM](../app/db/notification_models.py)，操作流程见 [迁移说明](MIGRATIONS.md)。

## 存储分工

| 存储 | 职责 | 不承担的职责 |
| --- | --- | --- |
| MySQL 8.4：`health_assistant` | 用户、档案、报告指标、药箱、诊疗、说明书、通知等业务事实 | 不依赖相似度确定个人记录 |
| Qdrant：`health_documents_bge_m3` | 公共知识/已审核说明书的检索索引 | 不是私人档案库，不替代 MySQL |
| `backend/uploads/` | 上传附件和 OCR 等文件；下载需账号权限 | 不是公开静态目录 |
| `backend/runtime/` | 运行产物、实验、备份与部署审计 | 不应提交 Git 或打入镜像 |
| 进程内存 | OCR 模型运行状态及有限缓存 | 不是持久聊天/任务状态存储 |

正式库已通过 `0003_ai_sessions`、`0004_ocr_jobs` 将短期 AI 会话状态和 OCR 任务/结果保存到数据库。OCR 租约、保留及验证范围见 [OCR 说明](OCR.md)。

**AI v2 查个人档案、报告和药箱走 MySQL 精确查询；查公共知识、已审核说明书才使用文档检索。删除旧私人向量没有删除 MySQL 中的原始健康数据。**

## MySQL：业务/队列表与版本元数据

以下为关键字段摘要，不是完整 DDL。业务 ID 主要使用字符串；记录日期、库存单位和数值文本按现有模型保存，不应在读取时自动改写或猜补。

| 表 | 作用与关键字段 |
| --- | --- |
| `users` | 微信账号：`id`、唯一 `openid`、`nickname`、`avatar_url`、创建/更新时间 |
| `family_members` | 家庭成员：`owner_id`、称呼、关系、可选出生日期、本人唯一标识、归档状态；一个账号管理多个成员，不跨账号共享 |
| `health_profiles` | 成员档案：`owner_id` / `member_id`、姓名、性别、年龄、身高体重、三类病史原文及 `unknown/none/known` 状态，可空类型化测量值 |
| `reports` | 报告：`owner_id`、名称/分类、录入和报告时间、图片/文件引用、`record_id`、OCR 输出目录 |
| `medical_records` | 归档健康记录：`owner_id`、标题、日期、状态、内容 |
| `medical_record_items` | 指标行：`record_id`、顺序、`label`、原始 `value`、`unit`、`reference`、状态 |
| `visit_records` | 就诊记录：`owner_id`、日期、医院、科室、已记录诊断、症状、建议、用药、备注 |
| `medicines` | 药品批次：`owner_id`、药名、规格、厂家、批准文号、个人用法 `dose`、库存/单位/核实标记、有效期、分组和批号、提醒阈值、版本及软删除标记 |
| `medicine_plans` | 用药计划：`owner_id`、`medicine_id`、每日时间、每次数量、起止日期、启用状态 |
| `medicine_checkins` | 打卡：`owner_id`、`plan_id`、日期/时间、`ledger_id`、数量和单位 |
| `medicine_movements` | 库存流水：`owner_id`、`medicine_id`、幂等 `request_id`、操作类型/数量/变更、撤销关联和时间 |
| `drug_leaflets` | 说明书：产品身份、来源 URL/类型、内容 hash、抓取时间、确认人、审核状态/审核人、索引状态、解析版本 |
| `drug_leaflet_sections` | 说明书章节：`leaflet_id`、章节名、顺序、内容、hash |
| `upload_assets` | 附件：`owner_id` / `member_id`、唯一文件名、URL、大小、内容类型、创建时间；`0006` 增加可空二进制 `content`（MySQL MEDIUMBLOB），保存药品图片内容 |
| `notification_budgets` | 用户/模板的剩余订阅额度 |
| `notification_consents` | 用户订阅授权请求、模板、接受状态及时间 |
| `notification_outbox` | 待发通知：账号、模板、类型、关联对象、到期时间、发送状态、重试和错误码 |
| `auth_sessions`（`0005`） | 刷新会话：账号、refresh token 的单向哈希、固定过期时间及吊销状态；数据库不保存原始 refresh token |
| `rate_limit_buckets`（`0005`） | 账号 AI 请求滑动窗口事件时间和过期时间；键为账号标识的 SHA-256，不保存用户问题 |
| `ocr_jobs` / `ocr_queue_lock` | 持久化 OCR 队列、租约、结果与数据库领取锁 |
| `alembic_version`（非业务表） | 当前数据库迁移版本；API 启动只检查，结构升级须显式执行 |

`0004_ocr_jobs` 正式库暂时没有 `auth_sessions` 和 `rate_limit_buckets`；该两表由尚未部署的 `0005_runtime_controls` 新增。不要仅依据当前源码判断生产库已具备这些表。

档案、药品、健康记录、报告、诊疗、附件、库存流水、用药计划和打卡均有 `member_id`。原日期字符串保留，并增加 `DATE` 与解析状态；指标保留原 `value`、单位、范围，旁路保存 `numeric_value DECIMAL(30,10)`、比较符和数值类型。限定值不冒充精确值，缺失/无效不猜填。详见 [数据保留与类型](MIGRATIONS.md#数据保留与类型)。

## 药品图片（二进制入库，源码版本 `0006_medicine_images`）

- 药品 OCR 上传时，原图字节同时写入 `upload_assets.content`。普通图片上传后，在保存药品或编辑药品时校验账号、成员及图片格式，并将原图写入同一资产行；药品的 `image_path` 保留私有附件 URL。
- 图片不作为 Base64 混入药品列表 JSON。`content` 延迟加载，药箱列表和详情页通过带 Bearer 及成员头的下载请求获取图片，展示本地临时文件，支持点击预览和失败重试。
- 下载优先从数据库返回图片字节。已经入库的照片不依赖磁盘文件；OCR 处理仍需磁盘工作副本。旧的磁盘照片在再次保存对应药品时入库，迁移本身不批量读取或删除历史照片。数据库无字节时仍兼容原上传目录及 OCR 图片目录。
- 单张图片上限 15MB；MySQL 使用 MEDIUMBLOB，部署时检查 `max_allowed_packet` 大于图片和 SQL 协议开销（例如 32MB），备份需包含二进制列。账号和成员隔离与原附件接口一致。
- 升级顺序：备份、停止 API/worker 写入，使用新镜像执行迁移并确认版本为 `0006_medicine_images`，再启动新服务。迁移仅增加可空列，不丢弃旧 URL、文件或业务数据；没有对现有运行数据库自动执行升级。

```bash
python -m scripts.migrate_database
python -m scripts.migrate_database --apply --confirm-backup
```

## 关联与约束

- `owner_id` 绑定认证账号；`member_id` 选择账号内资料所属人。`X-Health-Member` 经服务端验证后生效，缺省为本人；不能用客户端 owner/profile 字段越权。空 owner 的旧数据不自动认领，保留空成员以隔离。
- `reports.record_id` 对应归档记录；指标挂在 `medical_records` 下。子表 `medical_record_items` 本身没有 owner，访问时需要经父记录校验归属。
- 成员以外键关联账号；九类成员业务表用 `(owner_id, member_id)` 复合外键关联成员，已归属账号的数据必须有成员。
- 报告→记录、计划→药品、流水→药品、打卡→计划及打卡→流水均增加包含账号/成员的复合外键，防止跨成员挂接，删除采用 `RESTRICT`；报告和指标在同一业务事务写入。库存账本不级联删除。
- 原有指标→记录、说明书章节→说明书外键保留；指标 ORM 访问还通过父记录限制成员。流水内部 JSON 批次、撤销关联等仍需应用校验，不宣称所有逻辑关联均已数据库化。
- 主要唯一约束包括 `users.openid`、每账号本人成员、每成员一份健康档案、`drug_leaflets.content_hash`、`upload_assets.filename`，以及库存流水 `(owner_id, member_id, request_id)`、打卡 `(plan_id, day, time)`、订阅额度 `(owner_id, template_id)`、授权请求 `(owner_id, request_id)`。

2026-11-14 迁移已补齐实库 `medicines.owner_id`、`group_id` 缺失索引，并加入成员药箱分组、成员日期、指标顺序、账本时间和通知待发等复合索引。结构变更由 Alembic 记录，不能仅改 ORM 后假设旧库已同步。未知/明确否认状态、新生儿年龄 0 与缺失，以及原值和类型化投影分别保存。

## Qdrant：文档型索引

| 项目 | 配置或验收快照 |
| --- | --- |
| 集合 | `health_documents_bge_m3` |
| embedding | Ollama `bge-m3`，1024 维 |
| 距离 | Cosine |
| 2026-11-14 部署验收 | 4 条 `knowledge`，0 条私人点；不是固定容量 |
| 当前 payload | `chunk_id`、`title`、`content`、`source_type`、`knowledge_id`、`tags`、`document_digest` |

准入为不带 `owner_id` / `profile_id` 的公共知识和已审核说明书章节。说明书可附产品、章节和审核元数据；未审核草稿、个人记录、聊天、临时来源摘要不入索引。向量候选按当前文档回读，增量更新使用摘要哈希；索引并非匿名化或去标识措施。

## 清理、备份与恢复边界

2026-11-14 删除在线集合中的 12 条旧私人点，原有 4 条公共点被保留，随后由 v2 同步公共文档摘要。操作没有删除 MySQL 健康记录、原始附件、模型缓存或业务数据卷。

清理前备份为 `backend/runtime/backups/private-vectors-20261114-020036/`，含 Qdrant 原生快照、点/向量导出、MySQL 转储和清理审计。**备份仍含私人数据**，在线索引没有私人点不等于备份已擦除；保留期限和受控销毁需另行决定。

不要直接用旧快照覆盖在线集合，否则会带回私人向量；不要启动开启向量通道的旧版 AI，否则会重建私人索引。正式和测试 API 共用此业务库及目录；恢复、迁移或破坏性测试必须先停相关写入者并备份。操作命令见 [索引维护与安全回滚](../README.md#索引维护)。

家庭 schema 迁移前最终备份及审计保存在 `backend/runtime/deployments/db-v3-20261114-030705/`；已验证恢复和新镜像迁移，原始字段与行数完整保留，无主记录未认领。该目录仍含私人健康数据。**升级后旧版本不识别成员，不能直接回滚旧 API；关闭向量也不够。** 按 [恢复限制](MIGRATIONS.md#恢复限制) 处理，优先兼容新 schema 的向前修复。
