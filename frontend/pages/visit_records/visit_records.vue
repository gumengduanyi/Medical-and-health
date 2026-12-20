<template>
  <view class="page-container watercolor-page page-records">
    <app-header title="诊疗记录" back @back="goBack" />

    <view class="page-content">
      <view class="page-intro watercolor-card art-entry">
        <view>
          <text class="page-title">就诊时间线</text>
          <text class="page-subtitle">记录每次就诊、诊断和医生建议</text>
        </view>
        <text class="record-count">{{ visits.length }} 次</text>
      </view>

      <view class="add-visit watercolor-card art-entry" @click="openForm()"><text>＋ 新增诊疗记录</text></view>

      <view v-if="loadError" class="empty-state watercolor-card art-notice"><text>{{ loadError }}</text><button @click="loadVisits">重试</button></view>

      <view class="filter-block watercolor-card art-form">
        <text class="filter-label">时间范围</text>
        <view class="filter-row">
          <view
            v-for="option in timeOptions"
            :key="option.value"
            class="filter-option"
            :class="{ active: timeFilter === option.value }"
            @click="timeFilter = option.value"
          >{{ option.label }}</view>
        </view>
      </view>

      <view v-if="loading" class="empty-state watercolor-card art-notice"><text class="empty-title">正在加载诊疗记录…</text></view>
      <view v-else-if="filteredVisits.length" class="timeline">
        <view class="timeline-item" v-for="(item, index) in filteredVisits" :key="item.id">
          <view class="timeline-track">
            <view class="timeline-dot"></view>
            <view v-if="index < filteredVisits.length - 1" class="timeline-line"></view>
          </view>
          <view class="visit-card watercolor-card art-list">
            <text class="visit-date">{{ item.visit_date || item.visitDate }}</text>
            <text class="visit-title">{{ item.diagnosis }}</text>
            <text v-if="item.symptoms" class="visit-desc">主诉：{{ item.symptoms }}</text>
            <text v-if="item.advice" class="visit-desc">建议：{{ item.advice }}</text>
            <text v-if="item.medications" class="visit-desc">涉及用药：{{ item.medications }}</text>
            <text v-if="item.notes" class="visit-desc">备注：{{ item.notes }}</text>
            <text class="visit-hospital">{{ [item.hospital, item.department].filter(Boolean).join(' · ') }}</text>
            <view class="visit-actions"><text @click.stop="openForm(item)">编辑</text><text @click.stop="removeVisit(item)">删除</text></view>
          </view>
        </view>
      </view>
      <view v-else-if="!loadError" class="empty-state watercolor-card art-notice">
        <text class="empty-title">当前账号暂无诊疗记录</text>
        <text class="empty-desc">可新增就诊信息；示例演示数据仅在测试账号下显示。</text>
      </view>

      <FloatingAction />
    </view>
  </view>
</template>

<script>
import FloatingAction from '@/components/FloatingAction/FloatingAction.vue'
import { smoothNavigateTo } from '@/utils/router.js'
import { deleteVisit, getVisits } from '@/services/modules/health.service.js'

export default {
  components: { FloatingAction },
  data() {
    return {
      visits: [],
      timeFilter: 'all',
      loading: false,
      loadError: '',
      timeOptions: [
        { label: '全部', value: 'all' },
        { label: '近3个月', value: '3m' },
        { label: '近6个月', value: '6m' },
        { label: '今年', value: 'year' }
      ]
    }
  },
  computed: {
    filteredVisits() {
      return this.visits.filter(item => this.isWithinTimeRange(item.visit_date))
    }
  },
  onShow() { this.loadVisits() },
  methods: {
    goBack() {
      const pages = typeof getCurrentPages === 'function' ? getCurrentPages() : []
      if (pages.length > 1) {
        uni.navigateBack({ delta: 1, fail: () => this.goHome() })
      } else this.goHome()
    },
    goHome() {
      uni.switchTab({ url: '/pages/index/index', fail: () => uni.reLaunch({ url: '/pages/index/index' }) })
    },
    async loadVisits() {
      this.loading = true
      this.loadError = ''
      try {
        const visits = await getVisits()
        this.visits = Array.isArray(visits) ? visits.map(item => ({ ...item, visit_date: item.visitDate || item.visit_date || '' })) : []
      } catch (error) {
        this.visits = []
        this.loadError = error?.message || '诊疗记录加载失败'
      } finally {
        this.loading = false
      }
    },
    openForm(item) {
      const query = item?.id ? `?id=${encodeURIComponent(item.id)}` : ''
      smoothNavigateTo(`/pages-sub/visit_form/visit_form${query}`)
    },
    removeVisit(item) {
      uni.showModal({ title: '删除诊疗记录', content: `确定删除“${item.diagnosis}”吗？`, success: async result => {
        if (!result.confirm) return
        try {
          await deleteVisit(item.id)
          await this.loadVisits()
          uni.showToast({ title: '记录已删除', icon: 'success' })
        } catch (error) {
          uni.showToast({ title: error?.message || '删除失败', icon: 'none' })
        }
      } })
    },
    isWithinTimeRange(dateText) {
      if (this.timeFilter === 'all' || !/^\d{4}-\d{2}-\d{2}$/.test(dateText)) return true
      const date = new Date(`${dateText}T00:00:00`)
      const now = new Date()
      if (this.timeFilter === 'year') return date.getFullYear() === now.getFullYear()
      const months = this.timeFilter === '3m' ? 3 : 6
      const start = new Date(now.getFullYear(), now.getMonth() - months, now.getDate())
      return date >= start && date <= now
    }
  }
}
</script>

<style scoped>
.page-container { position: relative; min-height: 100vh; background: #F7F5EE; }
.page-container > app-header, .page-container > .page-content { position: relative; z-index: 1; }
.custom-nav { position: fixed; top: 0; left: 0; right: 0; z-index: 999; background: rgba(247, 245, 238, 0.32); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); border-bottom: 1rpx solid rgba(15, 82, 75, 0.08); }
.status-bar { height: var(--status-bar-height); }
.nav-content { height: 100rpx; padding: 0 32rpx; display: flex; align-items: center; justify-content: center; position: relative; }
.nav-back { position: absolute; left: 20rpx; width: 88rpx; height: 88rpx; display: flex; align-items: center; justify-content: center; z-index: 2; }
.nav-back-hover { opacity: 0.65; }
.nav-back-icon { font-size: 56rpx; color: #17231F; font-weight: 300; line-height: 1; }
.nav-title { position: absolute; left: 50%; transform: translateX(-50%); font-size: 36rpx; font-weight: 700; color: #17231F; }
.page-content { padding: 24rpx 28rpx 170rpx; }
.page-intro { display: flex; align-items: flex-end; justify-content: space-between; gap: 20rpx; }
.page-title { display: block; font-size: 40rpx; font-weight: 700; color: #17231F; }
.page-subtitle { display: block; margin-top: 10rpx; font-size: 24rpx; line-height: 1.5; color: #71817A; }
.record-count { flex-shrink: 0; color: #0E9F8E; font-size: 26rpx; font-weight: 700; }
.add-visit { margin-top: 24rpx; padding: 24rpx; border-radius: 16rpx; background: #E1F3ED; color: #0E7F72; font-size: 28rpx; font-weight: 700; text-align: center; }
.visit-actions { display: flex; justify-content: flex-end; gap: 28rpx; margin-top: 18rpx; color: #0E7F72; font-size: 23rpx; }
.filter-block { margin-top: 30rpx; }
.filter-label { display: block; font-size: 24rpx; color: #71817A; }
.filter-row { display: flex; gap: 12rpx; margin-top: 14rpx; }
.filter-option { flex: 1; height: 64rpx; display: flex; align-items: center; justify-content: center; border-radius: 12rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; color: #71817A; font-size: 23rpx; }
.filter-option.active { background: #E8F3F6; border-color: #C9E3E8; color: #187A83; font-weight: 700; }
.timeline { margin-top: 36rpx; }
.timeline-item { display: flex; gap: 24rpx; min-height: 190rpx; }
.timeline-track { display: flex; flex-direction: column; align-items: center; width: 28rpx; flex-shrink: 0; }
.timeline-dot { width: 24rpx; height: 24rpx; border-radius: 50%; background: #0E9F8E; flex-shrink: 0; box-shadow: 0 0 0 6rpx rgba(14, 159, 142, 0.15); }
.timeline-line { flex: 1; width: 2rpx; background: #DDE7E1; margin: 8rpx 0; }
.visit-card { flex: 1; margin-bottom: 24rpx; padding: 28rpx; border-radius: 18rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 8rpx 20rpx rgba(31, 72, 55, 0.04); }
.visit-date { display: block; font-size: 24rpx; color: #9AA8A1; font-weight: 600; }
.visit-title { display: block; margin-top: 10rpx; font-size: 30rpx; font-weight: 700; color: #17231F; }
.visit-desc { display: block; margin-top: 10rpx; font-size: 26rpx; color: #71817A; line-height: 1.65; }
.visit-hospital { display: block; margin-top: 10rpx; font-size: 24rpx; color: #9AA8A1; }
.empty-state { margin-top: 28rpx; padding: 64rpx 32rpx; border-radius: 20rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; text-align: center; }
.empty-title { display: block; font-size: 30rpx; font-weight: 700; color: #17231F; }
.empty-desc { display: block; margin-top: 12rpx; color: #71817A; font-size: 24rpx; line-height: 1.5; }
.visit-card, .empty-state { box-shadow: 0 12rpx 28rpx rgba(23, 63, 53, 0.05); border-radius: 22rpx; }
</style>
