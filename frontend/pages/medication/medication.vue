<template>
  <view class="page-container">
    <view class="custom-nav">
      <view class="status-bar"></view>
      <view class="nav-content">
        <text class="nav-title">智慧药箱</text>
      </view>
    </view>
    
    <view class="page-content">
    <view class="cabinet-summary">
      <view class="summary-main">
        <text class="summary-label">药箱库存</text>
        <text class="summary-count">{{ medicines.length }}<text class="summary-unit">种药品</text></text>
      </view>
      <view class="summary-divider"></view>
      <view class="summary-risk" @click="setFilter('expired')">
        <text class="summary-label">过期 / 临期</text>
        <text class="summary-count risk-count">{{ riskCount }}</text>
      </view>
      <view class="summary-divider"></view>
      <view class="summary-risk" @click="setFilter('stock_unverified')">
        <text class="summary-label">待核对</text>
        <text class="summary-count pending-count">{{ unverifiedCount }}</text>
      </view>
    </view>
    <view v-if="cabinetFindings.length" class="risk-summary">
      <text class="risk-summary-title">需要留意</text>
      <view v-for="(finding, index) in cabinetFindings.slice(0, 3)" :key="index" class="risk-summary-row">{{ finding.name }}：{{ finding.message }}</view>
      <text v-if="cabinetFindings.length > 3" class="risk-summary-more">另有 {{ cabinetFindings.length - 3 }} 项提醒</text>
    </view>
    <view v-else-if="inspectionError" class="risk-summary unavailable">{{ inspectionError }}</view>
    <view class="search-box">
      <text class="search-icon">🔍</text>
      <input v-model="query" class="search-input" placeholder="药箱筛选／已审核药品知识" @input="invalidateSearch" @confirm="searchKnowledge" />
      <button size="mini" :disabled="searching || !query.trim()" @click="searchKnowledge">检索</button>
    </view>

    <view class="med-entry-grid">
      <view class="entry-card primary" @click="goAdd">
        <image class="entry-icon" src="/static/icons/plus.png" mode="aspectFit" />
        <text class="entry-title">录入药品</text>
        <text class="entry-desc">手动填写或拍照识别</text>
      </view>
      <view class="entry-card" @click="goAiChat">
        <image class="entry-icon" src="/static/icons/sparkle.png" mode="aspectFit" />
        <text class="entry-title">问 AI 用药</text>
        <text class="entry-desc">禁忌与相互作用</text>
      </view>
      <view class="entry-card" @click="goManagement">
        <image class="entry-icon" src="/static/icons/report.png" mode="aspectFit" />
        <text class="entry-title">批次与计划</text>
        <text class="entry-desc">库存流水和服药提醒</text>
      </view>
    </view>

    <view v-if="searchState" class="section-card">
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
    <view class="section-card">
      <text class="section-title">分类与排序</text>
      <picker :range="filterOptions" range-key="label" @change="filter = filterOptions[Number($event.detail.value)].value"><view>分类：{{ filterLabel }}</view></picker>
      <picker :range="sortOptions" range-key="label" @change="sort = sortOptions[Number($event.detail.value)].value"><view>排序：{{ sortLabel }}</view></picker>
    </view>
    <view class="section-head list-head">
      <text class="section-title">药品库存（按批次）</text>
      <text class="section-subtitle">共 {{ medicines.length }} 种 · 筛选 {{ filteredMedicines.length }} 种</text>
    </view>
    <view v-if="loading" class="section-card">正在加载药箱…</view>
    <view v-else-if="loadError" class="section-card">{{ loadError }}<button @click="loadMedicines">重新加载</button></view>
    <view v-else-if="!filteredMedicines.length" class="section-card">{{ medicines.length ? '药箱内没有匹配药品，可点击检索查询已审核知识。' : '药箱为空，请手动录入或拍照识别。' }}</view>
    <view v-if="inspectionError" class="section-card">{{ inspectionError }}<button @click="loadMedicines">重试核查</button></view>
    <view class="medicine-card" v-for="item in filteredMedicines" :key="item.id">
      <view class="med-body">
        <MedicinePhoto :src="item.imagePath || item.image_path || ''" />
        <view class="med-title-row"><text class="med-name">{{ item.name }}</text><text class="stock-tag">{{ stockLabel(item) }}</text></view>
        <text class="med-desc">{{ item.specification || item.dose || '规格／用法用量未填写' }}</text>
        <text class="expire-date">有效期至：{{ item.expire || '未填写，待核对' }}</text>
        <text v-if="item.stock_verified === false || !item.stock_unit" class="verify-hint">库存数量尚未核实</text>
        <view v-for="(finding, index) in findingsFor(item)" :key="index" class="risk-row"><text class="risk-text">{{ finding.message }}</text></view>
        <text v-if="!inspectionError && !loading && !findingsFor(item).length" class="med-desc">库存与有效期核查未发现提醒</text>
        <text v-if="inspectionError" class="verify-hint">核查状态未知，请重试</text>
        <view class="med-actions">
          <button class="med-action primary" @click="goDetail(item)">详情／补库存</button>
          <button class="med-action" @click="goDetail(item)">说明书资料</button>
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
      filterOptions: [{ value: 'all', label: '全部' }, { value: 'expired', label: '已过期' }, { value: 'expiring', label: '临期' }, { value: 'low_stock', label: '低库存' }, { value: 'stock_unverified', label: '库存待核对' }],
      sortOptions: [{ value: 'expiry', label: '有效期从早到晚' }, { value: 'name', label: '药品名称' }, { value: 'stock', label: '库存从少到多' }]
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
      const items = this.medicines.filter(item => (!q || [item.name, item.specification, item.manufacturer].some(value => (value || '').toLowerCase().includes(q))) && (this.filter === 'all' || this.findingsFor(item).some(finding => finding.code === this.filter)))
      return items.sort((a, b) => this.sort === 'name' ? a.name.localeCompare(b.name) : this.sort === 'stock' ? a.stock - b.stock : (a.expire || '9999').localeCompare(b.expire || '9999'))
    },
    filterLabel() { return this.filterOptions.find(item => item.value === this.filter).label },
    sortLabel() { return this.sortOptions.find(item => item.value === this.sort).label }
  },
  methods: {
    setFilter(value) {
      this.filter = value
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
.page-container { min-height: 100vh; background: #F4F7F5; }
.custom-nav { position: fixed; top: 0; left: 0; right: 0; z-index: 999; background: rgba(244, 247, 245, 0.92); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); border-bottom: 1rpx solid #DDE7E1; }
.status-bar { height: var(--status-bar-height); }
.nav-content { height: 100rpx; padding: 0 32rpx; display: flex; align-items: center; justify-content: center; position: relative; }
.nav-title { position: absolute; left: 50%; transform: translateX(-50%); font-size: 36rpx; font-weight: 700; color: #17231F; }
.nav-actions { display: flex; gap: 20rpx; align-items: center; }
.nav-icon { width: 68rpx; height: 68rpx; border-radius: 50%; background: rgba(56, 189, 248, 0.12); display: flex; align-items: center; justify-content: center; font-size: 32rpx; border: 1rpx solid rgba(56, 189, 248, 0.2); }
.page-content { padding: 32rpx; padding-top: calc(var(--status-bar-height) + 100rpx + 16rpx); padding-bottom: 170rpx; }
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
.risk-summary-title { display: block; margin-bottom: 8rpx; font-size: 25rpx; font-weight: 700; }
.risk-summary-row { margin-top: 4rpx; }
.risk-summary-more { display: block; margin-top: 8rpx; color: #986B37; }
.risk-summary.unavailable { border-color: #B96B25; }
.search-box { margin-top: 32rpx; height: 92rpx; padding: 0 28rpx; display: flex; align-items: center; gap: 16rpx; border-radius: 18rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 8rpx 20rpx rgba(31, 72, 55, 0.04); }
.search-icon { font-size: 30rpx; opacity: 0.5; }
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

.page-container { background: #F7F8F4; }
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
</style>
