<template>
  <view class="page-container glass-tab watercolor-page page-cabinet">
    <app-header title="智慧药箱" dark />
    
    <view class="page-content">
    <view class="cabinet-summary watercolor-card art-metric">
      <view class="summary-main">
        <text class="summary-label">药箱库存</text>
        <text class="summary-count">{{ medicines.length }}<text class="summary-unit">种药品</text></text>
      </view>
      <view class="summary-divider"></view>
      <view class="summary-risk" @click="setFilter('expiry_risk')">
        <text class="summary-label">过期 / 临期</text>
        <text class="summary-count risk-count">{{ riskCount }}</text>
      </view>
      <view class="summary-divider"></view>
      <view class="summary-risk" @click="setFilter('stock_unverified')">
        <text class="summary-label">待核对</text>
        <text class="summary-count pending-count">{{ unverifiedCount }}</text>
      </view>
    </view>
    <view v-if="cabinetFindings.length" class="risk-summary watercolor-card art-notice">
      <view class="risk-summary-title"><image class="risk-summary-icon" src="/static/icons/dashboard/alert.png" mode="aspectFit" /><text>需要留意</text></view>
      <view v-for="(finding, index) in cabinetFindings.slice(0, 3)" :key="index" class="risk-summary-row">{{ finding.name }}：{{ finding.message }}</view>
      <text v-if="cabinetFindings.length > 3" class="risk-summary-more">另有 {{ cabinetFindings.length - 3 }} 项提醒</text>
    </view>
    <view v-else-if="inspectionError" class="risk-summary unavailable watercolor-card art-notice">{{ inspectionError }}</view>
    <view class="search-box watercolor-card art-form">
      <image class="search-icon" src="/static/icons/dashboard/search.png" mode="aspectFit" />
      <input v-model="query" class="search-input" placeholder="搜索药箱 / 查已审核说明书" @input="invalidateSearch" @confirm="searchKnowledge" />
      <button class="search-button" size="mini" :disabled="searching || !query.trim()" @click="searchKnowledge">检索</button>
    </view>

    <view class="med-entry-grid">
      <view class="entry-card primary watercolor-card art-entry" @click="goAdd">
        <image class="entry-icon" src="/static/icons/dashboard/camera.png" mode="aspectFit" />
        <text class="entry-title">录入药品</text>
        <text class="entry-desc">手动填写或拍照识别</text>
      </view>
      <view class="entry-card entry-ai watercolor-card art-metric" @click="goAiChat">
        <image class="entry-icon" src="/static/icons/dashboard/robot.png" mode="aspectFit" />
        <text class="entry-title">问 AI 用药</text>
        <text class="entry-desc">禁忌与相互作用</text>
      </view>
      <view class="entry-card entry-plan watercolor-card art-amber" @click="goManagement">
        <image class="entry-icon" src="/static/icons/dashboard/calendar.png" mode="aspectFit" />
        <text class="entry-title">批次与计划</text>
        <text class="entry-desc">库存流水和服药提醒</text>
      </view>
    </view>

    <view v-if="searchState" class="section-card watercolor-card art-list">
      <text class="section-title">已审核药品知识 · RAG 检索</text>
      <text class="med-desc">{{ searchMessage }}</text>
      <view v-for="(result, index) in searchResults" :key="result.id + '-' + index" class="knowledge-result">
        <text class="med-name">{{ result.name }} · {{ result.section_name }}</text>
        <text class="med-desc">已审核（不代表监管机构认证）</text>
        <text class="med-desc">{{ result.content }}</text>
        <text selectable class="med-desc">来源：{{ result.source_url }}</text>
      </view>
      <text class="med-desc">仅展示检索原文，不构成个体用药建议。</text>
    </view>
    <view class="inventory-toolbar">
      <scroll-view class="filter-scroll" scroll-x :show-scrollbar="false">
        <view class="filter-options">
          <view v-for="item in filterOptions" :key="item.value" class="filter-pill" :class="{ selected: filter === item.value }" @click="setFilter(item.value)">{{ item.label }}</view>
        </view>
      </scroll-view>
      <picker :range="sortOptions" range-key="label" :value="sortIndex" @change="sort = sortOptions[Number($event.detail.value)].value"><view class="sort-trigger"><text>{{ sortOptions[sortIndex].label }}</text><image class="sort-chevron" src="/static/icons/dashboard/chevron.png" mode="aspectFit" /></view></picker>
    </view>
    <view class="section-head list-head">
      <text class="section-title">药品库存（按批次）</text>
      <text class="section-subtitle">共 {{ medicines.length }} 种 · 筛选 {{ filteredMedicines.length }} 种</text>
    </view>
    <view v-if="loading" class="section-card watercolor-card art-list">正在加载药箱…</view>
    <view v-else-if="loadError" class="section-card watercolor-card art-list">{{ loadError }}<button @click="loadMedicines">重新加载</button></view>
    <view v-else-if="!filteredMedicines.length" class="section-card watercolor-card art-list">{{ medicines.length ? '药箱内没有匹配药品，可点击检索查询已审核知识。' : '药箱为空，请手动录入或拍照识别。' }}</view>
    <view v-if="inspectionError" class="section-card watercolor-card art-list">{{ inspectionError }}<button @click="loadMedicines">重试核查</button></view>
    <view class="medicine-card watercolor-card art-list" v-for="item in filteredMedicines" :key="item.id">
      <view class="med-thumbnail"><MedicinePhoto :src="item.imagePath || item.image_path || ''" compact /></view>
      <view class="med-body">
        <view class="med-title-row"><text class="med-name">{{ item.name }}</text><text class="stock-tag" :class="item.stock_verified && item.stock_unit ? 'green' : 'amber'">{{ stockLabel(item) }}</text></view>
        <text class="med-desc">{{ item.specification || item.dose || '规格／用法用量未填写' }}</text>
        <view class="expire-date" :class="{ 'expiry-warning': !item.expire || hasExpiryRisk(item) }"><image class="expiry-icon" :src="!item.expire || hasExpiryRisk(item) ? '/static/icons/dashboard/clock.png' : '/static/icons/dashboard/clock-neutral.png'" mode="aspectFit" /><text>有效期至：{{ item.expire || '未填写，待核对' }}</text></view>
        <text v-if="item.stock_verified === false || !item.stock_unit" class="verify-hint">库存数量尚未核实</text>
        <view v-for="(finding, index) in findingsFor(item)" :key="index" class="risk-row"><text class="risk-text">{{ finding.message }}</text></view>
        <text v-if="!inspectionError && !loading && !findingsFor(item).length" class="med-desc">库存与有效期核查未发现提醒</text>
        <text v-if="inspectionError" class="verify-hint">核查状态未知，请重试</text>
        <view class="med-actions">
          <button class="med-action" @click="goDetail(item)">说明书资料</button>
          <button class="med-action primary" @click="goDetail(item)">补库存</button>
        </view>
      </view>
    </view>

    <FloatingAction />
    </view>
  </view>
</template>

<script>
import FloatingAction from '@/components/FloatingAction/FloatingAction.vue'
import MedicinePhoto from '@/components/MedicinePhoto.vue'
import { smoothNavigateTo } from '@/utils/router.js'
import { inspectCabinet } from '@/services/modules/workflow.service.js'
import { getMedicines, searchMedicineKnowledge } from '@/services/modules/medicine.service.js'

export default {
  components: { FloatingAction, MedicinePhoto },
  onShow() {
    this.loadMedicines()
  },
  data() {
    return {
      cabinetFindings: [], medicines: [], loading: false, loadError: '', inspectionError: '',
      query: '', searching: false, searchState: '', searchMessage: '', searchResults: [], searchVersion: 0,
      filter: 'all', sort: 'expiry',
      filterOptions: [{ value: 'all', label: '全部' }, { value: 'expiry_risk', label: '临期/过期' }, { value: 'low_stock', label: '低库存' }, { value: 'stock_unverified', label: '待核对' }],
      sortOptions: [{ value: 'expiry', label: '按有效期' }, { value: 'name', label: '按药名' }, { value: 'stock', label: '按库存' }]
    }
  },
  computed: {
    riskCount() {
      return this.cabinetFindings.filter(finding => ['expired', 'expiring'].includes(finding.code)).length
    },
    unverifiedCount() {
      return this.medicines.filter(item => item.stock_verified === false || !item.stock_unit).length
    },
    filteredMedicines() {
      const q = this.query.trim().toLowerCase()
      const items = this.medicines.filter(item => (!q || [item.name, item.specification, item.manufacturer].some(value => (value || '').toLowerCase().includes(q))) && this.matchesFilter(item))
      return items.sort((a, b) => this.sort === 'name' ? a.name.localeCompare(b.name) : this.sort === 'stock' ? a.stock - b.stock : (a.expire || '9999').localeCompare(b.expire || '9999'))
    },
    sortIndex() { return this.sortOptions.findIndex(item => item.value === this.sort) }
  },
  methods: {
    setFilter(value) {
      this.filter = value
    },
    hasExpiryRisk(item) {
      return this.findingsFor(item).some(finding => ['expired', 'expiring'].includes(finding.code))
    },
    matchesFilter(item) {
      if (this.filter === 'all') return true
      if (this.filter === 'expiry_risk') return this.hasExpiryRisk(item)
      if (this.filter === 'stock_unverified') return item.stock_verified === false || !item.stock_unit
      return this.findingsFor(item).some(finding => finding.code === this.filter)
    },
    stockLabel(item) {
      return item.stock_verified && item.stock_unit ? `${item.stock} ${item.stock_unit}` : '库存待核对（旧比例不可换算）'
    },
    findingsFor(item) {
      return this.cabinetFindings.filter(finding => finding.id === item.id)
    },
    invalidateSearch() {
      this.searchVersion += 1
      this.searching = false
      this.searchState = ''
      this.searchResults = []
    },
    async searchKnowledge() {
      const q = this.query.trim()
      if (!q || this.searching) return
      const version = ++this.searchVersion
      this.searching = true
      this.searchState = 'loading'
      this.searchMessage = '正在检索已审核资料…'
      this.searchResults = []
      try {
        const result = await searchMedicineKnowledge(q)
        if (version !== this.searchVersion) return
        this.searchState = result.status
        this.searchResults = result.results || []
        this.searchMessage = result.message || (this.searchResults.length ? '以下为资料原文及来源' : '没有匹配的已审核资料')
      } catch (error) {
        if (version !== this.searchVersion) return
        this.searchState = 'error'
        this.searchMessage = error?.message || '检索失败，请重试'
      } finally {
        if (version === this.searchVersion) this.searching = false
      }
    },
    async loadMedicines() {
      if (this.loading) return
      this.loading = true
      this.loadError = ''
      this.inspectionError = ''
      this.cabinetFindings = []
      try {
        const items = await getMedicines()
        if (!Array.isArray(items)) throw new Error('药品列表格式异常')
        this.medicines = items
        try {
          const inspection = await inspectCabinet(items)
          this.cabinetFindings = inspection.findings || []
        } catch (error) {
          this.inspectionError = '药品已加载，但库存／有效期核查失败，不能据此判断无风险。'
        }
      } catch (error) {
        this.medicines = []
        this.loadError = error?.message || '药品加载失败'
      } finally {
        this.loading = false
      }
    },
    goManagement() { smoothNavigateTo('/pages-sub/medicine_manage/medicine_manage') },
    goDetail(item) {
      smoothNavigateTo(`/pages-sub/medicine_detail/medicine_detail?id=${encodeURIComponent(item.id)}`)
    },
    goAdd() {
      smoothNavigateTo('/pages-sub/ocr_scan/ocr_scan?mode=medicine')
    },
    goOcrScan() {
      smoothNavigateTo('/pages-sub/ocr_scan/ocr_scan?mode=medicine')
    },
    goAiChat() {
      smoothNavigateTo('/pages-sub/ai_chat/ai_chat')
    },

  }
}
</script>

<style scoped>
.knowledge-result { margin-top: 24rpx; padding-top: 20rpx; border-top: 1rpx solid #DDE7E1; }
.page-container { min-height: 100vh; }
.custom-nav { position: fixed; top: 0; left: 0; right: 0; z-index: 999; background: rgba(244, 247, 245, 0.92); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); border-bottom: 1rpx solid #DDE7E1; }
.status-bar { height: var(--status-bar-height); }
.nav-content { height: 100rpx; padding: 0 32rpx; display: flex; align-items: center; justify-content: center; position: relative; }
.nav-title { position: absolute; left: 50%; transform: translateX(-50%); font-size: 36rpx; font-weight: 700; color: #17231F; }
.nav-actions { display: flex; gap: 20rpx; align-items: center; }
.nav-icon { width: 68rpx; height: 68rpx; border-radius: 50%; background: rgba(56, 189, 248, 0.12); display: flex; align-items: center; justify-content: center; font-size: 32rpx; border: 1rpx solid rgba(56, 189, 248, 0.2); }
.page-content { padding: 32rpx; padding-top: 20rpx; padding-bottom: 170rpx; }
.cabinet-summary { display: flex; align-items: center; justify-content: space-between; padding: 28rpx 24rpx; margin-bottom: 24rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; border-radius: 16rpx; }
.summary-main, .summary-risk { display: flex; flex-direction: column; gap: 8rpx; }
.summary-risk { min-width: 100rpx; }
.summary-label { font-size: 22rpx; color: #71817A; }
.summary-count { font-size: 36rpx; line-height: 1.1; font-weight: 700; color: #17231F; }
.summary-unit { margin-left: 8rpx; font-size: 22rpx; font-weight: 400; }
.risk-count { color: #C65C35; }
.pending-count { color: #B96B25; }
.summary-divider { height: 62rpx; border-left: 1rpx solid #DDE7E1; }
.risk-summary { padding: 22rpx 24rpx; margin-bottom: 24rpx; border-left: 6rpx solid #D88936; background: #FFF7EB; color: #805019; font-size: 23rpx; line-height: 1.5; }
.risk-summary-title { display: flex; align-items: center; gap: 8rpx; margin-bottom: 8rpx; font-size: 25rpx; font-weight: 700; }
.risk-summary-icon { width: 32rpx; height: 32rpx; flex-shrink: 0; }
.risk-summary-row { margin-top: 4rpx; }
.risk-summary-more { display: block; margin-top: 8rpx; color: #986B37; }
.risk-summary.unavailable { border-color: #B96B25; }
.search-box { margin-top: 32rpx; height: 92rpx; padding: 0 28rpx; display: flex; align-items: center; gap: 16rpx; border-radius: 18rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 8rpx 20rpx rgba(31, 72, 55, 0.04); }
.search-input { flex: 1; font-size: 28rpx; color: #17231F; }
.med-entry-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16rpx; margin-top: 28rpx; }
.entry-card { min-height: 140rpx; padding: 24rpx 16rpx; border-radius: 18rpx; background: #FFFFFF; box-sizing: border-box; border: 1rpx solid #DDE7E1; box-shadow: 0 8rpx 20rpx rgba(31, 72, 55, 0.04); }.entry-card.primary { background: #F0FAF6; border-color: #BFE3D6; }.entry-icon { display: block; width: 36rpx; height: 36rpx; }.entry-title { display: block; margin-top: 12rpx; font-size: 24rpx; line-height: 1.3; color: #17231F; font-weight: 700; }.entry-desc { display: block; margin-top: 10rpx; font-size: 22rpx; color: #71817A; line-height: 1.3; }
.section-card, .medicine-card { margin-top: 32rpx; padding: 32rpx; border-radius: 22rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 10rpx 24rpx rgba(31, 72, 55, 0.05); }
.section-head { display: flex; justify-content: space-between; align-items: center; }
.section-title { font-size: 32rpx; font-weight: 700; color: #17231F; }
.section-subtitle { font-size: 24rpx; color: #71817A; }
.rate-value { color: #0E9F8E; font-size: 40rpx; font-weight: 700; }
.week-row { display: flex; justify-content: space-between; margin-top: 32rpx; }
.day-item { display: flex; flex-direction: column; align-items: center; gap: 10rpx; }
.day-circle { width: 64rpx; height: 64rpx; border-radius: 50%; display: flex; align-items: center; justify-content: center; background: #E8F1ED; color: #71817A; font-size: 24rpx; font-weight: 700; }
.day-circle.done { background: #0E9F8E; color: #FFFFFF; }
.day-circle.today { background: #E1F3ED; color: #0E9F8E; }
.day-mark { font-size: 22rpx; color: #9AA8A1; }
.list-head { margin: 48rpx 4rpx 0; }
.medicine-card { display: flex; gap: 24rpx; }
.med-icon-bg { width: 96rpx; height: 96rpx; border-radius: 16rpx; display: flex; align-items: center; justify-content: center; flex-shrink: 0; }
.med-icon-bg.blue { background: rgba(56, 189, 248, 0.1); } .med-icon-bg.teal { background: rgba(34, 211, 238, 0.1); } .med-icon-bg.indigo { background: rgba(129, 140, 248, 0.1); }
.med-icon { width: 48rpx; height: 48rpx; }
.med-body { flex: 1; }
.med-title-row { display: flex; justify-content: space-between; gap: 16rpx; }
.med-name { font-size: 30rpx; font-weight: 700; color: #17231F; }
.stock-tag { flex-shrink: 0; padding: 8rpx 14rpx; border-radius: 999rpx; font-size: 22rpx; }
.stock-tag.amber { color: #B96B25; background: #FFF0DF; } .stock-tag.green { color: #0E9F8E; background: #E1F3ED; }
.med-desc, .expire-date { display: block; margin-top: 10rpx; font-size: 24rpx; color: #71817A; }
.verify-hint { display: block; margin-top: 10rpx; color: #9A5B16; font-size: 23rpx; }
.progress-bar { height: 8rpx; margin-top: 20rpx; border-radius: 999rpx; background: #E8F1ED; overflow: hidden; }
.progress-fill { height: 100%; border-radius: 999rpx; } .progress-fill.amber { background: #E58A3A; } .progress-fill.green { background: #36B37E; }
.risk-row { display: flex; align-items: center; gap: 10rpx; margin-top: 16rpx; }
.risk-dot { width: 28rpx; height: 28rpx; border-radius: 50%; background: rgba(239, 68, 68, 0.15); color: #EF4444; text-align: center; line-height: 28rpx; font-size: 20rpx; font-weight: 700; }
.risk-text { font-size: 24rpx; color: #EF4444; font-weight: 600; }
.med-actions { display: flex; gap: 16rpx; margin-top: 24rpx; }
.med-action { flex: 1; height: 68rpx; line-height: 68rpx; border-radius: 14rpx; border: none; background: #F4F7F5; color: #50605A; font-size: 24rpx; border: 1rpx solid #DDE7E1; }
.med-action.primary { background: #E1F3ED; color: #0E9F8E; font-weight: 700; border-color: #BFE3D6; }

.custom-nav { background: rgba(247, 248, 244, 0.94); border-color: #E6E8DF; }
.nav-title, .section-title, .med-name { color: #173F35; }
.page-content { padding-left: 28rpx; padding-right: 28rpx; }
.cabinet-summary { padding: 30rpx 22rpx; border-color: #EBECE6; border-radius: 24rpx; box-shadow: 0 8rpx 22rpx rgba(24, 57, 47, 0.045); }
.risk-count { color: #C47A30; }
.risk-summary { border-left-color: #D89B45; background: #FBF2E2; color: #765728; border-radius: 0 18rpx 18rpx 0; }
.search-box { border-color: #E8E9E2; border-radius: 999rpx; box-shadow: none; }
.entry-card, .section-card, .medicine-card { border-color: #EBECE6; box-shadow: 0 8rpx 22rpx rgba(24, 57, 47, 0.045); }
.entry-card.primary { background: #EAF5EF; border-color: #D7E9DE; }
.entry-title { color: #173F35; }
.section-card, .medicine-card { border-radius: 24rpx; }
.medicine-photo { margin: 0 0 18rpx; }
.medicine-photo .photo { height: 150rpx; background: #F8F9F5; }
.stock-tag.green { color: #347C63; background: #E7F2EA; }
.stock-tag.amber { color: #9A6922; background: #F9EBCF; }
.med-action.primary { color: #FFFFFF; background: #1E7765; border-color: #1E7765; }
.custom-nav { background: linear-gradient(115deg, #0B594F, #14796E); border: 0; }
.nav-title { color: #FFFFFF; }
.page-content { padding: 20rpx 24rpx 150rpx; }
.page-content { padding-top: 20rpx; }
.cabinet-summary { padding: 20rpx 12rpx; margin-bottom: 16rpx; }
.summary-main, .summary-risk { flex: 1; text-align: center; }
.summary-label { color: #233D36; font-size: 23rpx; font-weight: 600; }
.summary-count { color: #0D786D; font-size: 46rpx; }
.risk-count { color: #B64E14; }
.pending-count { color: #996008; }
.risk-summary { padding: 16rpx 22rpx; margin-bottom: 18rpx; border: 0; border-radius: 22rpx; background: #FCEAC9; color: #754612; }
.search-box { height: 76rpx; margin: 0; padding: 0 8rpx 0 26rpx; gap: 14rpx; }
.search-icon { width: 34rpx; height: 34rpx; flex-shrink: 0; }
.search-input { min-width: 0; font-size: 24rpx; }
.search-button { flex-shrink: 0; margin: 0; background: #117A6F; color: #FFFFFF; border-radius: 999rpx; }
.search-button[disabled] { background: #E4F0EB; color: #496960; }
.med-entry-grid { gap: 12rpx; margin-top: 16rpx; }
.entry-card { min-height: 128rpx; padding: 16rpx 8rpx; text-align: center; }
.entry-card.primary { background: #D9EFE9; }
.entry-icon { width: 44rpx; height: 44rpx; margin: 0 auto; }
.entry-title { margin-top: 7rpx; }
.entry-desc { margin-top: 4rpx; color: #50645D; }
.inventory-toolbar { display: flex; align-items: center; gap: 10rpx; margin-top: 18rpx; }
.filter-scroll { flex: 1; min-width: 0; width: 0; white-space: nowrap; }
.filter-options { display: inline-flex; gap: 4rpx; }
.filter-pill, .sort-trigger { padding: 14rpx 12rpx; font-size: 23rpx; color: #405850; white-space: nowrap; }
.filter-pill.selected { border-radius: 999rpx; background: #0D665A; color: #FFFFFF; font-weight: 700; }
.sort-trigger { border-left: 1rpx solid #DDE7E1; }
.list-head { margin: 16rpx 4rpx 0; flex-wrap: wrap; gap: 4rpx 12rpx; }
.list-head .section-title { font-size: 25rpx; }
.section-subtitle { font-size: 21rpx; }
.medicine-card { align-items: flex-start; gap: 18rpx; margin-top: 14rpx; padding: 16rpx; }
.med-thumbnail { flex: 0 0 154rpx; }
.med-body { min-width: 0; }
.med-title-row { flex-wrap: wrap; justify-content: flex-start; align-items: center; gap: 5rpx 9rpx; }
.med-name { font-size: 28rpx; overflow-wrap: anywhere; }
.stock-tag { max-width: 100%; box-sizing: border-box; padding: 4rpx 10rpx; font-size: 20rpx; }
.med-desc, .expire-date, .verify-hint, .risk-text { font-size: 22rpx; line-height: 1.45; }
.expire-date, .sort-trigger { display: flex; align-items: center; gap: 6rpx; }
.expiry-icon, .sort-chevron { width: 24rpx; height: 24rpx; flex-shrink: 0; }
.sort-chevron { transform: rotate(90deg); }
.expiry-warning, .risk-text { color: #9A4E0C; }
.med-actions { justify-content: flex-end; flex-wrap: wrap; gap: 10rpx; margin-top: 14rpx; }
.med-action { flex: none; margin: 0; padding: 0 18rpx; height: 60rpx; line-height: 58rpx; border-radius: 999rpx; background: #FFFFFF; color: #166D5D; border: 1rpx solid #166D5D; font-size: 22rpx; }
.cabinet-summary, .risk-summary, .search-box, .entry-card, .entry-card.primary, .section-card, .medicine-card {
  background: #FFFFFF;
  border: 1rpx solid var(--glass-edge);
  box-shadow: var(--glass-shadow);
}
.risk-summary { background: #FFF0E6; color: var(--glass-coral); }
.risk-count { color: var(--glass-coral); }
.pending-count { color: #1A6C9B; }
.entry-card.primary { background: #E6F4EE; }
.entry-ai { background: #E6F2F8; }
.entry-plan { background: #FFF0DC; }
.entry-ai .entry-title { color: #16567D; }
.entry-plan .entry-title { color: #8D4719; }
.search-button, .filter-pill.selected, .med-action.primary { background: var(--glass-teal); }
.filter-pill:not(.selected) { background: #FFFFFF; border-radius: 999rpx; }
.med-action { color: var(--glass-teal); border-color: var(--glass-teal); background: #FFFFFF; }
.med-action.primary { color: #FFF; border-color: var(--glass-teal); }
</style>
