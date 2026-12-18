# 前端项目结构

`frontend/` 是 uni-app / Vue 3 小程序；FastAPI 服务位于 `backend/`。

## 目录与职责

```text
config/                  环境和 API 基地址
services/request.js      统一请求、认证头和错误处理
services/modules/        按业务拆分的 API 调用
mixins/                  可复用的页面行为（OCR、附件上传等）
store/                   登录态与本地 UI 状态
constants/               路由和枚举
utils/                   安全导航等通用逻辑
components/              共享组件
pages/                   主包页面
pages-sub/               OCR、AI、药品表单/详情、诊疗表单等分包页面
static/                  图标与静态资源
tests/                   Node 内置测试
```

## 主要页面流

- 首页读取当前账号的档案、报告、记录、药箱提醒和趋势。
- “我的”新增家庭档案入口：单账号管理多个成员，选择成员后重新进入首页；统一请求及私有下载带 `X-Health-Member`，账号切换清空成员选择。此界面尚未构建发布。
- 报告库打开独立电子报告详情页；详情显示 OCR 字段并支持 Excel 导出。
- 诊疗时间线进入独立录入/编辑页。
- 药品表单读取域名筛选后的说明书来源；允许 HTML/文本 PDF 时显示本地模型生成的简短摘要。摘要可编辑，必须明确确认后才保存为待审核草稿。
- AI 对话将当前页面最近 12 条消息随请求发送，显示来源引用卡片；历史不跨页面持久化。
- OCR 页面路由仍使用 `pages.json` 注册的现有页面；健康信息页的源码路径为 `pages-sub/health_info/health_info.vue`。调整业务界面不要顺带改识别流程。

## API 接入

API 地址和路由常量在 `config/api.config.js`；业务调用放在 `services/modules/*.service.js`，页面不直接构造 `uni.request`。附件下载使用登录态。AI 来源卡可跳转到报告/记录或复制来源链接。

开发构建默认使用 `127.0.0.1:18000`；生产构建使用配置的后端地址。修改前检查本机网络地址与 `frontend/config/api.config.js`，不要把访问令牌或密钥写进代码。

## 验证与构建

```bash
node --test tests/*.test.cjs
```

模板编译、小程序包和设备验收使用 HBuilderX / 微信开发者工具；Node 行为测试不能替代真机验证。移动、重命名页面时同步更新 `pages.json`、分包配置、全部路由引用和测试中的源码路径。`pages-sub/ocr_scan/ocr_scan.vue` 的附件上传行为在 `mixins/reportAttachments.js`，页面样式在同目录 `ocr_scan/ocr_scan.css`。