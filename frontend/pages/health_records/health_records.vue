<template>
  <view class="page-container glass-tab watercolor-page page-records">
    <app-header title="健康档案" />

    <view class="page-content">
      <view v-if="loading" class="state-card watercolor-card art-notice">正在加载健康记录…</view>
      <view v-else-if="loadError" class="state-card watercolor-card art-notice"><text>{{ loadError }}</text><button @click="loadRecords">重试</button></view>
      <view class="score-banner watercolor-card art-metric">
        <view class="score-mark"><ProgressRing :value="healthScore && healthScore.available ? scoreValue : null" /></view>
        <view class="score-info">
          <text class="score-title">检查指标参考范围内率</text>
          <text class="score-desc">{{ scoreSummary }}</text>
          <text class="score-disclaimer">{{ healthScore?.disclaimer || '只反映报告参考范围内率，不代表整体健康状况或医学诊断。' }}</text>
        </view>
      </view>

      <view class="archive-links">
        <view class="archive-link watercolor-card art-entry" @click="goReportLibrary">
          <view class="archive-link-icon report-icon"><image src="/static/icons/dashboard/folder.png" mode="aspectFit" /></view>
          <view class="archive-link-copy"><text class="archive-link-title">报告库</text><text class="archive-link-desc">体检与化验资料</text></view>
          <image class="archive-link-arrow" src="/static/icons/dashboard/chevron.png" mode="aspectFit" />
        </view>
        <view class="archive-link watercolor-card art-metric" @click="goVisitRecords">
          <view class="archive-link-icon visit-icon"><image src="/static/icons/dashboard/stethoscope.png" mode="aspectFit" /></view>
          <view class="archive-link-copy"><text class="archive-link-title">诊疗记录</text><text class="archive-link-desc">就诊时间线</text></view>
          <image class="archive-link-arrow" src="/static/icons/dashboard/chevron.png" mode="aspectFit" />
        </view>
      </view>

      <view class="record-entry watercolor-card art-entry art-dark" @click="goOcrScan">
        <view class="record-entry-icon"><image src="/static/icons/dashboard/camera-light.png" mode="aspectFit" /></view>
        <view class="record-entry-copy"><text class="record-entry-title">拍照录入健康报告</text><text class="record-entry-desc">识别体检报告、诊断记录和化验单</text></view>
        <image class="record-entry-arrow" src="/static/icons/dashboard/chevron-light.png" mode="aspectFit" />
      </view>

      <view v-if="latestMetrics.length" class="metric-row">
        <view v-for="item in latestMetrics" :key="item.label + item.unit" class="metric-pill watercolor-card art-metric">
          <text class="metric-pill-label">{{ item.label }}</text>
          <text class="metric-pill-value">{{ item.value }}</text>
          <text class="metric-pill-unit">{{ item.unit || '单位未标注' }}</text>
          <text class="metric-pill-date">{{ item.date }}</text>
        </view>
      </view>
      <view v-else class="state-card watercolor-card art-notice">当前账号暂无可展示的已归档数值指标。</view>

      <view class="trend-card watercolor-card art-list">
        <view class="section-head trend-head"><image class="trend-icon" src="/static/icons/dashboard/chart.png" mode="aspectFit" /><text class="section-title">已归档指标趋势与评分依据</text></view>
        <view v-if="trendResult && trendResult.trends.length">
          <view v-for="(trend, index) in trendResult.trends" :key="trend.label + trend.unit" class="trend-row">
            <text class="trend-label">{{ trend.label }} · {{ trend.unit }}</text>
            <MetricSparkline v-if="index === chartTrendIndex" :trend="trend" />
            <text class="trend-points">{{ trend.points.map(point => `${point.date} ${point.value}`).join('  →  ') }}</text>
            <text class="trend-note">{{ trend.delta === null ? '数据不足或同日结果待核对' : `变化量 ${trend.delta}；仅展示数值变化，不代表诊断` }}{{ trend.reference_changed ? '；参考范围有变化，请核对' : '' }}</text>
          </view>
        </view>
        <text v-else class="score-desc">当前没有足够的已确认报告指标用于趋势比较。</text>

      <view v-if="healthScore && healthScore.items && healthScore.items.length" class="score-evidence watercolor-card art-list">
        <text class="section-title">评分依据</text>
        <view v-for="item in healthScore.items" :key="`${item.label}-${item.unit}`" class="score-evidence-row" :class="{ outOfRange: !item.within_range }">
          <view class="score-evidence-copy">
            <text class="score-evidence-label">{{ item.label }}</text>
            <text class="score-evidence-value">{{ item.value }} {{ item.unit }} · {{ item.date }}</text>
            <text class="score-evidence-reference">报告参考范围：{{ item.reference }}</text>
          </view>
          <view class="score-evidence-status"><image class="score-status-icon" :src="item.within_range ? '/static/icons/dashboard/check.png' : '/static/icons/dashboard/warning.png'" mode="aspectFit" /><text>{{ item.within_range ? '范围内' : '超出范围' }}</text></view>
        </view>
      </view>
      <view v-if="healthScore && healthScore.unscored_items && healthScore.unscored_items.length" class="score-evidence score-unscored watercolor-card art-list">
        <text class="section-title">未纳入评分</text>
        <view v-for="(item, index) in healthScore.unscored_items" :key="`${item.label}-${index}`" class="score-evidence-row">
          <view class="score-evidence-copy">
            <text class="score-evidence-label">{{ item.label }}</text>
            <text class="score-evidence-value">{{ item.date || '日期未填写' }}</text>
          </view>
          <text class="score-unscored-reason">{{ item.reason }}</text>
        </view>
      </view>

      </view>

      <FloatingAction />
    </view>
  </view>
</template>

<script>
import FloatingAction from '@/components/FloatingAction/FloatingAction.vue'
import MetricSparkline from '@/components/MetricSparkline.vue'
import ProgressRing from '@/components/ProgressRing.vue'
import { smoothNavigateTo } from '@/utils/router.js'
import { analyzeTrends } from '@/services/modules/workflow.service.js'
import { getHealthRecords, getHealthScore } from '@/services/modules/health.service.js'

export default {
  components: { FloatingAction, MetricSparkline, ProgressRing },
  data() {
    return { records: [], healthScore: null, trendResult: null, loading: false, loadError: '' }
  },
  computed: {
    scoreValue() {
      return this.healthScore && this.healthScore.available ? this.healthScore.score : '—'
    },
    chartTrendIndex() { return this.trendResult?.trends.findIndex(trend => trend.delta != null) ?? -1 },
    scoreSummary() {
      if (!this.healthScore) return '评分暂不可用，请稍后重试。'
      if (!this.healthScore.available) return this.healthScore.latest_count
        ? `最近 ${this.healthScore.latest_count} 项指标中，没有足够的完整数据可评分；缺失项不会按正常计算。`
        : '当前暂无已确认的检查指标，录入报告后再计算。'
      return `${this.healthScore.in_range_count}/${this.healthScore.scored_count} 项在报告参考范围内；另有 ${this.healthScore.unscored_count} 项未纳入。`
    },
    latestMetrics() {
      return (this.trendResult?.trends || []).map(trend => ({
        label: trend.label, unit: trend.unit, value: trend.points[trend.points.length - 1]?.value || '—',
        date: trend.points[trend.points.length - 1]?.date || ''
      })).slice(0, 3)
    }
  },
  onShow() { this.loadRecords() },
  methods: {
    async loadRecords() {
      this.loading = true
      this.loadError = ''
      try {
        const [records, score] = await Promise.all([
          getHealthRecords(),
          getHealthScore().catch(() => null)
        ])
        this.records = Array.isArray(records) ? records : []
        this.healthScore = score
        this.trendResult = await analyzeTrends(this.records)
      } catch (error) {
        this.loadError = error?.message || '健康记录加载失败'
      } finally {
        this.loading = false
      }
    },
    goOcrScan() { smoothNavigateTo('/pages-sub/ocr_scan/ocr_scan') },
    goAiChat() { smoothNavigateTo('/pages-sub/ai_chat/ai_chat') },
    goReportLibrary() { smoothNavigateTo('/pages/report_library/report_library') },
    goVisitRecords() { smoothNavigateTo('/pages/visit_records/visit_records') }
  }
}
</script>

<style scoped>
.page-container { min-height: 100vh; }
.custom-nav { position: fixed; top: 0; left: 0; right: 0; z-index: 999; background: rgba(244, 247, 245, 0.92); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); border-bottom: 1rpx solid #DDE7E1; }
.status-bar { height: var(--status-bar-height); }
.nav-content { height: 100rpx; padding: 0 32rpx; display: flex; align-items: center; justify-content: center; position: relative; }
.nav-title { position: absolute; left: 50%; transform: translateX(-50%); font-size: 36rpx; font-weight: 700; color: #17231F; }
.page-content { padding: 32rpx; padding-top: 20rpx; padding-bottom: 170rpx; }

.score-banner { display: flex; align-items: center; gap: 32rpx; padding: 32rpx; border-radius: 24rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 12rpx 28rpx rgba(31, 72, 55, 0.06); }
.score-mark { width: 132rpx; height: 132rpx; border-radius: 50%; background: #E1F3ED; color: #0E8B7D; display: flex; align-items: center; justify-content: center; gap: 4rpx; flex-shrink: 0; font-size: 26rpx; }
.score-mark.unavailable { background: #F0F4F1; color: #9AA8A1; }
.score-mark-value { font-size: 42rpx; font-weight: 700; }
.score-info { flex: 1; min-width: 0; }
.score-title { display: block; font-size: 32rpx; font-weight: 700; color: #17231F; }
.score-desc, .score-disclaimer { display: block; margin-top: 12rpx; font-size: 24rpx; line-height: 1.5; color: #71817A; }
.score-disclaimer { color: #9AA8A1; font-size: 21rpx; }
.score-evidence { margin-top: 24rpx; padding: 28rpx; border-radius: 22rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; }
.score-evidence-row { display: flex; align-items: center; justify-content: space-between; gap: 16rpx; padding: 20rpx 0; border-top: 1rpx solid #E8F1ED; }
.score-evidence-copy { display: flex; flex-direction: column; gap: 6rpx; min-width: 0; }
.score-evidence-label { font-size: 26rpx; font-weight: 700; color: #17231F; }
.score-evidence-value, .score-evidence-reference { font-size: 22rpx; color: #71817A; word-break: break-word; }
.score-evidence-status { flex-shrink: 0; font-size: 22rpx; color: #0E8B7D; }
.score-evidence-row.outOfRange .score-evidence-status, .score-unscored-reason { color: #B76B29; }
.score-unscored-reason { max-width: 45%; font-size: 21rpx; line-height: 1.4; text-align: right; }

.metric-row { display: flex; flex-wrap: wrap; gap: 16rpx; margin-top: 32rpx; }
.metric-pill { flex: 1 1 28%; min-width: 190rpx; padding: 28rpx 20rpx; border-radius: 18rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; display: flex; flex-direction: column; align-items: center; }
.metric-pill.warn { background: #FFF7ED; border-color: #F3D8B7; }
.metric-pill-label { font-size: 24rpx; color: #71817A; }
.metric-pill-value { margin-top: 12rpx; font-size: 40rpx; font-weight: 700; color: #17231F; line-height: 1; }
.metric-pill-unit { margin-top: 10rpx; font-size: 22rpx; color: #9AA8A1; text-align: center; }

.record-entry { display: flex; align-items: center; gap: 20rpx; margin-top: 24rpx; padding: 24rpx; border-radius: 18rpx; background: #F0FAF6; border: 1rpx solid #BFE3D6; }
.record-entry-icon { width: 64rpx; height: 64rpx; display: flex; align-items: center; justify-content: center; border-radius: 16rpx; background: #E1F3ED; flex-shrink: 0; }.record-entry-icon image { width: 36rpx; height: 36rpx; }
.record-entry-copy { flex: 1; min-width: 0; }.record-entry-title { display: block; color: #17231F; font-size: 28rpx; font-weight: 700; }.record-entry-desc { display: block; margin-top: 8rpx; color: #71817A; font-size: 23rpx; line-height: 1.4; }.record-entry-arrow { width: 28rpx; height: 28rpx; opacity: 0.55; flex-shrink: 0; }

.section-head { display: flex; justify-content: space-between; align-items: center; }
.trend-head { margin-top: 40rpx; }
.section-title { font-size: 32rpx; color: #17231F; font-weight: 700; }
.section-tag { font-size: 22rpx; color: #0E9F8E; background: #E1F3ED; padding: 8rpx 16rpx; border-radius: 999rpx; }

.trend-card, .state-card { margin-top: 24rpx; padding: 30rpx; border-radius: 22rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 10rpx 24rpx rgba(31, 72, 55, 0.05); }
.state-card { color: #71817A; }
.trend-row { display: flex; flex-direction: column; gap: 10rpx; padding: 20rpx 0; border-top: 1rpx solid #E8F1ED; }
.trend-points, .trend-note { color: #71817A; font-size: 23rpx; line-height: 1.5; word-break: break-word; }
.trend-label { font-size: 27rpx; font-weight: 700; color: #17231F; }


.archive-links { margin-top: 28rpx; }
.archive-link { display: flex; align-items: center; gap: 20rpx; margin-top: 16rpx; padding: 24rpx; border-radius: 18rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 8rpx 20rpx rgba(31, 72, 55, 0.04); }
.archive-link:first-child { margin-top: 0; }
.archive-link-icon { width: 64rpx; height: 64rpx; display: flex; align-items: center; justify-content: center; border-radius: 16rpx; flex-shrink: 0; }
.archive-link-icon image { width: 36rpx; height: 36rpx; }
.report-icon { background: #E1F3ED; }
.visit-icon { background: #E8F3F6; }
.archive-link-copy { flex: 1; min-width: 0; }
.archive-link-title { display: block; font-size: 30rpx; font-weight: 700; color: #17231F; }
.archive-link-desc { display: block; margin-top: 8rpx; font-size: 24rpx; line-height: 1.4; color: #71817A; }
.archive-link-arrow { width: 28rpx; height: 28rpx; opacity: 0.55; flex-shrink: 0; }

.custom-nav { background: rgba(247, 248, 244, 0.94); border-color: #E6E8DF; }
.nav-title, .section-title, .score-title { color: #173F35; }
.page-content { padding-left: 28rpx; padding-right: 28rpx; }
.score-banner { min-height: 210rpx; border-color: #EBECE6; border-radius: 26rpx; box-shadow: 0 10rpx 24rpx rgba(24, 57, 47, 0.05); }
.score-mark { color: #176C5A; background: #E5F2EB; }
.score-evidence, .trend-card, .state-card, .archive-link { border-color: #EBECE6; box-shadow: 0 8rpx 22rpx rgba(24, 57, 47, 0.045); }
.score-evidence, .trend-card, .state-card { border-radius: 24rpx; }
.score-evidence-status { color: #347C63; }
.metric-pill { border-color: #EBECE6; border-radius: 20rpx; }
.record-entry { background: #1E7765; border-color: #1E7765; border-radius: 20rpx; }
.record-entry-title, .record-entry-desc { color: #FFFFFF; }
.record-entry-icon { background: rgba(255, 255, 255, 0.16); }
.section-tag { color: #347C63; background: #E7F2EA; }
.archive-link { border-radius: 20rpx; }
.report-icon { background: #E7F2EA; }
.visit-icon { background: #EDF4F3; }
.page-content { padding: 16rpx 24rpx 150rpx; }
.page-content { padding-top: 20rpx; }
.score-banner { box-sizing: border-box; gap: 22rpx; min-height: 228rpx; padding: 22rpx; background: linear-gradient(140deg, #E7F6EF, #EDF9F5); }
.score-mark { flex: 0 0 172rpx; height: 172rpx; }
.score-title { font-size: 30rpx; }
.score-desc, .score-disclaimer { color: #465E55; }
.archive-links { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14rpx; margin-top: 16rpx; }
.archive-link { min-width: 0; gap: 12rpx; margin: 0; padding: 16rpx; }
.archive-link-icon { width: 58rpx; height: 58rpx; }
.archive-link-title { font-size: 27rpx; }
.archive-link-desc { font-size: 21rpx; }
.archive-link-arrow { width: 20rpx; height: 20rpx; }
.record-entry { margin-top: 16rpx; padding: 16rpx 20rpx; background: #0C624F; }
.record-entry-icon { width: 56rpx; height: 56rpx; }
.metric-row { flex-wrap: nowrap; gap: 12rpx; margin-top: 16rpx; }
.metric-pill { flex: 1; min-width: 0; padding: 18rpx 10rpx; background: #E9F6F0; text-align: center; overflow-wrap: anywhere; }
.metric-pill-value { color: #0D604F; }
.metric-pill-label, .metric-pill-unit, .metric-pill-date { color: #465E55; font-size: 22rpx; }
.metric-pill-date { margin-top: 4rpx; font-size: 19rpx; }
.trend-card { margin-top: 16rpx; padding: 22rpx; }
.trend-head { margin: 0 0 12rpx; justify-content: flex-start; gap: 8rpx; }
.trend-icon { width: 30rpx; height: 30rpx; flex-shrink: 0; }
.score-evidence { margin-top: 14rpx; padding: 16rpx 0 0; border: 0; border-top: 1rpx solid #E8F1ED; border-radius: 0; box-shadow: none; }
.score-evidence .section-title { display: block; margin-bottom: 12rpx; font-size: 26rpx; }
.score-evidence-status { display: flex; align-items: center; gap: 5rpx; padding: 6rpx 12rpx; border-radius: 999rpx; color: #14624E; background: #DEF3E9; }
.score-status-icon { width: 22rpx; height: 22rpx; flex-shrink: 0; }
.score-evidence-row.outOfRange .score-evidence-status { color: #874B10; background: #FCEBCD; }
.score-banner, .archive-link, .record-entry, .metric-pill, .trend-card, .state-card {
  border: 1rpx solid var(--glass-edge);
  box-shadow: var(--glass-shadow);
}
.score-banner { background: linear-gradient(135deg, #E5F3EC, #E8F3F8); }
.archive-link { background: #EAF5EF; }
.archive-link + .archive-link { background: #EAF3F8; }
.record-entry { background: linear-gradient(110deg, #0C786E, #176B9F); }
.metric-pill, .trend-card, .state-card { background: #FFFFFF; }
.metric-pill { border-bottom: 3rpx solid #399D93; }
.metric-pill:nth-child(3n+2) { border-bottom-color: #4293C5; }
.metric-pill:nth-child(3n+3) { border-bottom-color: #D9953B; }
.score-evidence { background: transparent; }
.score-evidence-row.outOfRange .score-evidence-status { background: #FCE3D7; color: var(--glass-coral); }
</style>
