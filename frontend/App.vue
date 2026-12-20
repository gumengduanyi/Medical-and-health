<script>
import { startNetworkMonitoring } from '@/services/network.js'

export default {
  onLaunch() {
    startNetworkMonitoring()
    uni.$on('auth:expired', () => uni.showToast({ title: '登录已过期，请重新登录', icon: 'none' }))
  }
}
</script>

<style>
/* 每个页面公共 css */
page {
  background-color: #F7F5EE;
  color: #17231F;
  font-family: "Avenir Next", "PingFang SC", "Microsoft YaHei", sans-serif;
  --status-bar-height: 44px;
  --app-bg: #F6F5F0;
  --app-primary: #0F524B;
  --app-primary-light: #14A08E;
  --app-surface: #FFFFFF;
  --app-surface-mint: #E7F2EE;
  --app-surface-blue: #E6F3F6;
  --app-surface-amber: #FCEFD9;
  --app-accent-amber: #D9822B;
  --app-border: rgba(15, 82, 75, 0.08);
}

.glass-tab {
  position: relative;
  z-index: 0;
  background-color: #F7F5EE;
  --glass-white: rgba(255, 255, 255, .94);
  --glass-mint: rgba(196, 237, 225, .94);
  --glass-blue: rgba(192, 224, 246, .94);
  --glass-apricot: rgba(255, 224, 187, .94);
  --glass-lilac: rgba(223, 215, 247, .94);
  --glass-edge: rgba(255, 255, 255, .72);
  --glass-shadow: 0 8rpx 24rpx rgba(25, 76, 84, .09);
  --glass-teal: #0A6E80;
  --glass-coral: #A74532;
}

.watercolor-page.page-home { --page-art: url('./assets/watercolor/page-home.jpg'); }
.watercolor-page.page-cabinet { --page-art: url('./assets/watercolor/page-cabinet.jpg'); }
.watercolor-page.page-records { --page-art: url('./assets/watercolor/page-records.jpg'); }
.watercolor-page.page-mine { --page-art: url('./assets/watercolor/page-mine.jpg'); }

.watercolor-page {
  position: relative;
  z-index: 0;
  background: #F7F5EE !important;
}

.watercolor-page::before {
  content: '';
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  left: 0;
  z-index: -1;
  pointer-events: none;
  background: var(--page-art) center center / cover no-repeat;
}

.cabinet-summary,
.risk-summary,
.entry-card,
.medicine-card,
.score-banner,
.archive-link,
.record-entry,
.metric-pill,
.trend-card,
.report-card,
.card,
.summary-card,
.status-card,
.form-card,
.state-card,
.visit-card,
.chat-card,
.upload-section,
.steps-section {
  position: relative;
  overflow: hidden;
}

/* Keep the header above page content and floating actions. */
.glass-tab > .header-spacer {
  position: relative;
  z-index: 1000;
}

.glass-tab > .page-content {
  position: relative;
  z-index: 1;
}

/* Shared glass-card treatment for the main tabs and secondary pages. */
.form-card,
.card,
.section-card,
.medicine-card,
.chat-card,
.upload-section,
.steps-section,
.summary-card,
.status-card,
.trend-card,
.state-card,
.empty-state,
.report-card,
.report-heading,
.visit-card,
.score-banner,
.score-evidence,
.archive-link,
.cabinet-summary,
.search-box {
  background: rgba(255, 255, 255, 0.78) !important;
  border: 1rpx solid rgba(255, 255, 255, 0.88) !important;
  border-radius: 28rpx !important;
  box-shadow: 0 14rpx 30rpx rgba(31, 72, 55, 0.08), inset 0 1rpx 0 rgba(255, 255, 255, 0.8) !important;
  backdrop-filter: blur(14px);
  -webkit-backdrop-filter: blur(14px);
}

.watercolor-card.art-entry {
  --card-fill: #AFE4CF;
  --card-art: radial-gradient(circle at 105% 100%, #51B998 0 44rpx, transparent 45rpx), radial-gradient(circle at 105% 100%, #80CFAF 0 83rpx, transparent 84rpx);
}
.watercolor-card.art-form {
  --card-fill: #DCCAF1;
  --card-art: radial-gradient(ellipse at 108% 100%, #B69ADD 0 60rpx, transparent 61rpx), radial-gradient(ellipse at 108% 100%, #C6ADE8 0 104rpx, transparent 105rpx);
}
.watercolor-card.art-list {
  --card-fill: #C7E7D6;
  --card-art: linear-gradient(120deg, transparent 76%, #B1DDC8 76% 87%, #9CD3BF 87%);
}
.watercolor-card.art-metric {
  --card-fill: #B5DCF4;
  --card-art: radial-gradient(circle at 102% 100%, #77B5DC 0 44rpx, transparent 45rpx), radial-gradient(circle at 102% 100%, #98C8E8 0 83rpx, transparent 84rpx);
}
.watercolor-card.art-notice {
  --card-fill: #F8D795;
  --card-art: linear-gradient(135deg, transparent 76%, #F3BC68 76% 87%, #EDA554 87%);
}

.watercolor-card[class] {
  background-color: var(--card-fill) !important;
  background-image: var(--card-art) !important;
  background-position: right center !important;
  background-size: cover !important;
  background-repeat: no-repeat !important;
  border-color: rgba(25, 76, 84, .12) !important;
  box-shadow: 0 10rpx 24rpx rgba(31, 72, 55, .08) !important;
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
}

.watercolor-card.art-dark {
  background-color: #123D46 !important;
  background-image: repeating-radial-gradient(circle at 100% 105%, transparent 0 23rpx, rgba(144, 232, 213, .24) 24rpx 26rpx, transparent 27rpx 43rpx), linear-gradient(120deg, #123D46 24%, #096C73 76%, #14887E) !important;
}

.watercolor-card.art-amber {
  --card-fill: #F8D795;
  --card-art: linear-gradient(137deg, transparent 73%, #F2B66A 73% 79%, transparent 79% 85%, #EAA34E 85%);
}

.form-item,
.medicine-form-item,
.leaflet-options,
.batch,
.leaflet-section,
.source-item,
.chat-empty {
  background: rgba(241, 248, 245, 0.7) !important;
  border-color: rgba(255, 255, 255, 0.72) !important;
  border-radius: 18rpx;
}

button::after {
  border: none;
}

.tab-item,
.menu-item,
.quick-card,
.shortcut-card,
.entry-card,
button {
  transition: transform 120ms ease-out, opacity 120ms ease-out;
}

.tab-item:active,
.menu-item:active,
.quick-card:active,
.shortcut-card:active,
.entry-card:active,
button:active {
  transform: scale(0.96);
  opacity: 0.82;
}

.metric-value, .summary-count { font-variant-numeric: tabular-nums; }
</style>
