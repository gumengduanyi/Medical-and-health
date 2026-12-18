# OCR 当前能力与验证口径

> 更新：2026-11-22。正式后端 2026-11-19 部署了进程内药品/报告常驻工作进程和数据库任务队列；当前未部署源码新增独立 OCR 队列 consumer，正式 Compose/数据库仍需升级后才能启用。新版前端源码尚未构建发布。详细历次样本、模型和实验记录见 [历史记录](HISTORY.md#ocr-评测基线)。

## 识别范围

| 流程 | 当前行为 |
| --- | --- |
| 药品 | PP-OCRv5 中文文本检测/识别；单个药盒的 `药品名称`、`规格`、`生产厂家` 候选，`extractionScope=medicine_identity` |
| 报告 | PPStructureV3 版面/表格识别，保留几何关系并提取指标行，结果须用户核对 |

药品不识别或推断个人剂量、库存、批次、批准文号及有效期；这些由人工填写。名称冲突时不回填其他药品字段，规格/厂家不可靠时不猜补，已有手动输入不覆盖。生产厂家不能由持有人或经销商自动替代。原始文本仅供核对。

源码中的药盒录入页可自动发现并读取最多 3 个 HTTPS 说明书来源；参考用法只在药名、规格、完整厂家及已提供批准文号一致、且确有对应章节时显示。它是临时 AI 转述，不写个人医嘱/计划，也不自动生成已审核文档。该前端交互尚未构建发布；独立预览→用户确认→待审→管理员批准流程见 [工作流](../WORKFLOWS.md)。

## 常驻与资源

当前已部署版每个 API 进程最多保留药品、报告各一个工作进程，各类型内部串行，首次任务加载模型，后续任务复用；并非启动时预热，也不是重启后仍保留模型。新源码可将队列 consumer 移出 API 容器，OCR 子进程和模型由独立 consumer 持有。私有 JSON-lines 管道按请求 ID 匹配，日志独立排空；报告响应保留结构化坐标，不传整幅图像数组，上限 32 MiB。

超时、崩溃、无效结果或配置变化会回收对应工作进程，下次任务重新加载；失败明确返回失败，不重放旧结果。API 退出会清理工作进程。

异步任务和结果写入数据库，与上传资产在同一事务创建；任务按账号和当前成员授权读取，不公开内部路径、租约或尝试计数。持久队列在所有 API worker 间原子领取，过载返回 503 和 `Retry-After`。启动后自动处理旧队列，进程重启时仍有效的租约在该次领取的 OCR 执行时限加 60 秒后回收；每次执行使用独立中间目录，带租约令牌的完成写入会拒绝过期 worker 的结果。意外中断后可重新领取，总共最多执行 3 次，达到上限后明确失败；正常关闭会停止 OCR 子进程并将任务重新排队，退还本次尝试额度。数据库短暂故障会记录日志并重试。

`OCR_MAX_PENDING_JOBS` 是全数据库中的排队加执行任务上限，不是每个 API worker 的额度。终态记录按 24 小时和 500 条双重上限保留；超出 500 条时会优先清除最旧记录，即使不足 24 小时。过期结果由队列轮询清理。每个作业专有的中间结果目录在处理后清除；图片仍按上传资产原策略保留，清理结果任务不会删除可能被报告或其他业务引用的图片。结果 JSON 上限 8 MiB，异常对 API 返回不包含本机路径的通用失败说明。正式库已迁移至 `0004_ocr_jobs`。SQLite 覆盖了跨进程并发竞争、租约和恢复边界；正式 MySQL 的结构迁移已在停写后备份、独立恢复演练后完成，但未进行真实照片识别或生产并发压力验收。

每个 API 进程最多同时执行一个本地 OCR worker。多进程会按全局容量并行处理；它们仍分别持有模型副本，不能按单模型 RSS 估算整机内存。超时包含模型加载和识别，不含队列等待。报告默认仅生成 HTML 表格解析所需的临时文件，跳过识别结果不使用的图片和 XLSX 导出；设置 `OCR_SAVE_ENGINE_RESULT=true` 时保留完整调试导出。常驻进程仍复用 OCR 引擎。

源码前端每 2 秒轮询一次，最多 900 次，等待约 30 分钟（另加请求耗时），覆盖默认容量下普通排队加报告执行。等待超限或网络中断会保留本地任务 ID；重新进入相同 OCR 页面且当前账号/成员匹配时自动恢复轮询，成功或失败后清除本地任务记录。不同账号/成员不会查询该任务；服务端已不再保留的任务返回 404 并清除本地记录。极端排队、反复恢复或自定义超时仍可能超出等待上限。中间目录在 worker 返回后清理，进程突然崩溃可能留下目录。

## 配置

```bash
OCR_PYTHON=/path/to/ocr-venv/bin/python
OCR_OUTPUT_DIR=./uploads/ocr
OCR_TIMEOUT_SECONDS=600
OCR_MEDICINE_TIMEOUT_SECONDS=300
OCR_MEDICINE_USE_ORIENTATION=false
OCR_MEDICINE_CROP_MODEL=off
OCR_MAX_SIDE=2400
OCR_MAX_IMAGE_PIXELS=40000000
OCR_MAX_PENDING_JOBS=2
```

药品方向分类、局部模型实验默认关闭；报告保留自己的方向分类和矫正流程。容器中使用已配置的 OCR Python 和 `health-assistant_paddlex_data` 模型卷，重建不删除缓存。

## 接口与权限

- `POST /api/ocr/reports/scan`、`POST /api/ocr/medicines/scan`：创建异步任务并返回 `jobId`。
- `GET /api/ocr/jobs/{job_id}`：仅创建者读取任务；不公开内部磁盘路径。
- `POST /api/ocr/confirm`：核对后保存业务记录，不因识别成功自动归档。
- `POST /api/upload/photo`、`GET /api/upload/assets/{filename}`：认证上传/私有下载，不静态公开 uploads。

## 已验证与未验证

药品新常驻镜像隔离样本曾验证首次 24.255 秒、第二次 3.963 秒，同 PID、模型加载 1 次、输出一致。报告合成样本曾验证首次 467.475 秒、第二次 390.226 秒，同 PID；139 行、18 字段一致，峰值内存约 7.06 GiB。运行于 Apple Silicon 的 amd64 模拟环境，参数和完整证据见 [常驻历史记录](HISTORY.md#ocr-模型常驻2026-11-13-已部署)。

这些只证明指定样本的复用与稳定性，不是生产延迟或字段准确率。对原 22 张药品照片审计后仅 2 张暂列主测试候选、5 张挑战、15 张排除；繁体主测试候选为 0，且图片已参与调试。旧 `4/15 → 8/15` 统计已撤回，不能继续用作验收分数。独立、合法授权、覆盖三类文字的真实药盒测试及人工标注审核仍待补齐。

## 评测入口

授权图片、人工审核 JSONL 与产物置于被 Git 忽略的 `backend/runtime/ocr-benchmark/`，不要提交个人图片、结果或模型。清单中 `reviewed=true` 只能在人工核对后设置；开发样本、合成样本和盲测必须区分，并按产品分组避免重复计数。来源许可及历史标注格式见 [历史记录](HISTORY.md#数据来源与使用边界)。

从仓库根目录执行，需已有 PaddleOCR 环境；文件名仅示意，每次实验用新输出，不能覆盖旧基线：

```bash
backend/.venv/bin/python backend/scripts/run_ocr_benchmark.py \
  --manifest backend/runtime/ocr-benchmark/manifest.jsonl \
  --image-root backend/runtime/ocr-benchmark/images \
  --output backend/runtime/ocr-benchmark/run-predictions.jsonl \
  --split test --timeout 660

backend/.venv/bin/python backend/scripts/evaluate_ocr.py \
  --manifest backend/runtime/ocr-benchmark/manifest.jsonl \
  --predictions backend/runtime/ocr-benchmark/run-predictions.jsonl \
  --output backend/runtime/ocr-benchmark/run-score.json \
  --split test --run-label '填写实际版本和模型配置'
```

执行器不调用确认接口，使用隔离数据库，不写真实业务数据；OCR 可能在图片旁写中间产物，目录需可写。报告字段按原数值文本、单位、范围核对，缺失预测计为失败，不丢弃难例。图片授权与独立审核由使用者确认，脚本不能代替。
