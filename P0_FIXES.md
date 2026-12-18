# P0 功能逻辑问题修复

修复日期：2026-12-18

## 修复内容

### 1. 会话过期清理机制（auth_service.py）

**问题**：
- 过期会话清理只在创建新会话时被动触发
- `limit(100)` 可能累积大量过期记录

**修复**：
- 新增 `cleanup_expired_sessions()` 函数供定时任务调用
- 创建会话时只清理当前用户的过期会话（limit 50），避免全表扫描
- 独立清理函数支持批量清理（默认 500 条/次）

### 2. OCR 队列用户级限制（ocr_service.py）

**问题**：
- 全局 500 任务限制，单用户可占满队列
- 无用户级配额保护

**修复**：
- 新增 `MAX_USER_PENDING_JOBS = 5` 常量
- `_queue_capacity_available()` 增加 owner_id 参数，检查用户待处理任务数
- 超限时返回明确错误："OCR 任务队列已满或您有过多待处理任务"

### 3. 日志脱敏（sanitizer.py 新建）

**问题**：
- OCR 结果、AI 问题可能被完整记录到日志
- 敏感信息泄露风险

**修复**：
- 新建 `app/core/sanitizer.py` 模块
- `sanitize_message()`: 脱敏身份证号、手机号，截断长消息
- `sanitize_ocr_result()`: 只保留元数据，移除识别文本
- `sanitize_error_detail()`: 脱敏文件路径和 token
- AI orchestrator 记录日志前调用 `sanitize_message()`

### 4. 文件上传安全检查（file_security.py 新建）

**问题**：
- 直接保存用户上传文件，无病毒扫描或格式验证
- 可能上传恶意脚本

**修复**：
- 新建 `app/core/file_security.py` 模块
- `validate_image_file()`: 检查文件头签名、MIME 类型、可疑脚本标记
- 支持 python-magic 二次确认（可选依赖）
- OCR `_save_upload()` 调用安全检查后再保存文件

## 测试覆盖

新增 `tests/test_p0_fixes.py`：
- `test_sanitize_user_message`: 验证身份证、手机号脱敏和截断
- `test_sanitize_ocr_result`: 验证 OCR 结果元数据提取
- `test_sanitize_error_detail`: 验证路径和 token 脱敏
- `test_validate_safe_image`: 验证合法图片通过检查
- `test_validate_unsafe_file`: 验证恶意文件被拦截
- `test_cleanup_expired_sessions`: 验证过期会话清理逻辑
- `test_ocr_user_queue_limit`: 验证用户级队列限制

## 部署注意

1. **定时任务**：需要添加 cron 或 scheduler 定期调用 `cleanup_expired_sessions()`
   ```python
   # 示例：每小时清理一次
   from app.services.auth.auth_service import cleanup_expired_sessions
   deleted = cleanup_expired_sessions(batch_size=500)
   ```

2. **依赖安装**（可选）：
   ```bash
   pip install python-magic python-magic-bin  # Windows
   pip install python-magic  # Linux/macOS（需系统 libmagic）
   ```
   无 python-magic 时降级到文件头检查。

3. **监控指标**：
   - 监控用户 OCR 队列达到上限的频率
   - 监控会话清理数量，评估是否需要调整 TTL

## 影响范围

- **后端 API**：OCR 上传、认证接口
- **数据库**：auth_sessions、ocr_jobs 表查询增加用户过滤
- **日志**：AI 和 OCR 相关日志已脱敏
- **前端**：OCR 队列满时前端收到更明确的错误提示

## 未来改进

- P1: AI 会话持久化（当前仍在内存）
- P1: 限流改用 Redis（当前仍查数据库）
- P2: 集成 ClamAV 进行真实病毒扫描
- P2: 文件上传增加内容哈希去重
