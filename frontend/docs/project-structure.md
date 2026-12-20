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
static/icons/dashboard/  四个主页面专用图标和底部导航图标
tests/                   Node 内置测试
```

自定义顶栏使用 `components/AppHeader.vue`。组件根据窗口状态栏和微信胶囊调整高度与右侧留白，并在页面流中占位；使用它的页面无需再为顶栏手动添加 `padding-top`。

## 主要页面流

- 首页将提醒和四个常用入口放在健康概览之前。首页与健康档案共享环形进度和趋势图组件；折线只使用已归档、可比较的实际数据。
- 药箱通过胶囊筛选和排序选择器查看库存，临期和过期共用一个筛选项。
- 健康档案首屏提供报告库、诊疗记录和拍照录入入口，趋势下方展示参考范围与评分依据。
- “我的”支持在个人卡片切换家庭成员，选择后重新进入首页。统一请求及私有下载带 `X-Health-Member`，账号切换清空成员选择。
- 报告库打开独立电子报告详情页；详情显示 OCR 字段并支持 Excel 导出。
- 诊疗时间线进入独立录入/编辑页。
- 药品表单读取域名筛选后的说明书来源；允许 HTML/文本 PDF 时显示本地模型生成的简短摘要。摘要可编辑，必须明确确认后才保存为待审核草稿。
- AI 对话将当前页面最近 12 条消息随请求发送，显示来源引用卡片；历史不跨页面持久化。
- OCR 页面路由仍使用 `pages.json` 注册的现有页面；健康信息页的源码路径为 `pages-sub/health_info/health_info.vue`。调整业务界面不要顺带改识别流程。

## API 接入

API 地址和路由常量在 `config/api.config.js`；业务调用放在 `services/modules/*.service.js`，页面不直接构造 `uni.request`。附件下载使用登录态。AI 来源卡可跳转到报告/记录或复制来源链接。

开发构建默认使用 `127.0.0.1:18000`，仅适用于后端运行在同一设备的模拟器调试。真机上的 `127.0.0.1` 指向手机本身，需要将 `config/api.config.js` 中的开发 API 地址改为运行后端电脑的局域网 IP 和端口，并确保手机与电脑可互通；生产构建使用配置的后端地址。不要把访问令牌或密钥写进代码。

## 验证与构建

页面容器使用 `watercolor-page` 和对应主题，卡片使用 `watercolor-card` 和对应的 `art-*` 类。整页使用水彩底图，卡片在 `App.vue` 中使用不透明配色和 CSS 渐变纹样，标题、图标和表单直接绘制在背景上。`assets/watercolor/` 内的页面 JPEG 保持低于 40 KiB，使 uni-app 能将它内联到微信小程序样式中。

页面底图固定在可视区域内，按屏幕宽高等比例覆盖，超出部分裁切。滚动长页面时底图尺寸保持不变。首页主内容区的卡片纹样在 `pages/index/index.vue` 中使用 CSS 渐变绘制。四张功能卡分别沿用 `mint`、`blue`、`amber` 和 `lilac` 主题。

```bash
node --test tests/*.test.cjs
```

模板编译、小程序包和设备验收使用 HBuilderX / 微信开发者工具；Node 行为测试不能替代真机验证。移动、重命名页面时同步更新 `pages.json`、分包配置、全部路由引用和测试中的源码路径。`pages-sub/ocr_scan/ocr_scan.vue` 的附件上传行为在 `mixins/reportAttachments.js`，页面样式在同目录 `ocr_scan/ocr_scan.css`。