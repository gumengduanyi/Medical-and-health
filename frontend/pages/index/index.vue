<template>
  <view class="page-container glass-tab watercolor-page page-home">
    <app-header title="健康助手">
      <template #leading>
        <view class="notification-trigger" @click="toggleNotifications">
          <image class="notification-bell" src="/static/icons/dashboard/bell.png" mode="aspectFit" />
          <view v-if="notificationCount" class="notification-badge">{{ notificationCount }}</view>
        </view>
      </template>
      <template #overlay>
    <view v-if="notificationsOpen" class="notification-panel watercolor-card art-list">
      <view class="notification-panel-head">
        <view>
          <text class="notification-panel-title">通知与待办</text>
            <text class="notification-panel-subtitle">{{ pendingCount ? `还有 ${pendingCount} 项健康事项待处理` : '当前没有待处理事项' }}</text>
        </view>
          <view class="notification-head-actions">
            <text v-if="pendingCount" class="notification-clear" @click="completeAllNotifications">全部完成</text>
            <view class="notification-close" aria-label="关闭通知" @click="toggleNotifications"><image src="/static/icons/dashboard/close.png" mode="aspectFit" /></view>
          </view>
      </view>
      <view class="notification-list">
          <view v-if="!activeNotifications.length" class="notification-empty">
            <image class="notification-empty-icon" src="/static/icons/dashboard/check.png" mode="aspectFit" />
            <text class="notification-empty-title">今天安排得很好</text>
            <text class="notification-empty-desc">新的健康提醒会出现在这里</text>
          </view>
          <view class="notification-item" v-for="item in activeNotifications" :key="item.id" :class="{ unread: !item.read }" @click="handleNotification(item)">
          <view class="notification-dot" :class="item.theme"></view>
          <view class="notification-copy">
              <view class="notification-title-row"><text class="notification-title">{{ item.title }}</text><text class="notification-kind">{{ item.kind === 'todo' ? '待办' : '提醒' }}</text></view>
              <text class="notification-desc">{{ item.desc }}</text>
          </view>
            <view class="notification-action" @click.stop="completeNotification(item)">{{ item.kind === 'todo' ? '完成' : '知道了' }}</view>
            <image class="notification-arrow" src="/static/icons/dashboard/chevron.png" mode="aspectFit" />
        </view>
      </view>
    </view>

      </template>
    </app-header>
    <view class="page-content">
    <view v-if="dashboardError" class="dashboard-error watercolor-card art-notice"><text>{{ dashboardError }}</text><text @click="loadDashboard">重试</text></view>
    <view class="dashboard-hero">
      <view class="hero-copy">
        <text class="greet-date">{{ todayLabel }} · 智能健康管家</text>
        <text class="greet-title">{{ profile.name ? `你好，${profile.name}` : '你好' }}</text>
        <text class="hero-summary">{{ profileSummary }}</text>
      </view>
      <view class="greet-score"><ProgressRing :value="profileCompletion" label="档案完整度" theme="dark" /></view>
    </view>

    <view class="today-focus" :class="{ 'has-reminders': pendingCount > 0 }" @click="toggleNotifications">
      <image class="focus-icon" :src="pendingCount ? '/static/icons/dashboard/warning.png' : '/static/icons/dashboard/check.png'" mode="aspectFit" />
      <view class="focus-copy">      <text class="focus-title">{{ pendingCount ? `有 ${pendingCount} 项资料提醒` : '当前没有待处理提醒' }}</text><text class="focus-desc">{{ dashboardReminderSummary }}</text></view>
      <image class="focus-arrow" src="/static/icons/dashboard/chevron.png" mode="aspectFit" />
    </view>

    <view class="quick-grid" aria-label="常用功能">
      <view class="quick-card" v-for="item in quickActions" :key="item.title" :class="item.theme" @click="handleQuickAction(item.action)">
        <view class="quick-icon-wrap"><image class="quick-icon" :src="item.icon" mode="aspectFit" /></view>
        <view class="quick-copy"><text class="quick-title">{{ item.title }}</text><text class="quick-desc">{{ item.desc }}</text></view>
        <image class="quick-arrow" src="/static/icons/dashboard/chevron.png" mode="aspectFit" />
      </view>
    </view>

    <view class="section-head overview-head"><text class="section-title">健康概览</text><view class="section-link icon-line" @click="goRecord"><text>查看更多</text><image class="quick-arrow" src="/static/icons/dashboard/chevron.png" mode="aspectFit" /></view></view>
    <view v-if="latestMetrics.length" class="metric-strip">
      <view class="metric-item" v-for="metric in latestMetrics" :key="metric.label + metric.unit">
        <text class="metric-value">{{ metric.value }}</text><text class="metric-label">{{ metric.label }} {{ metric.unit }}</text><text class="metric-status">{{ metric.date }} · 已归档</text>
      </view>
    </view>
    <view v-else class="metric-strip empty-metrics"><text>当前账号暂无已归档指标</text></view>

    <view class="trend-card">
      <view class="section-head compact">
        <view class="icon-line"><image class="trend-icon" src="/static/icons/dashboard/chart.png" mode="aspectFit" /><text class="section-title">已归档指标趋势</text></view>
        <text class="section-link" @click="goRecord">查看详情</text>
      </view>
      <view v-if="recentTrends.length" class="trend-list">
        <view v-for="(trend, index) in recentTrends" :key="trend.label + trend.unit" class="trend-row">
          <text class="trend-name">{{ trend.label }} · {{ trend.unit }}</text>
          <MetricSparkline v-if="index === chartTrendIndex" :trend="trend" />
          <text class="trend-values">{{ trend.points.map(point => `${point.date} ${point.value}`).join('  →  ') }}</text>
          <text class="trend-note">{{ trend.delta === null ? '记录不足，暂不计算变化' : `变化量 ${trend.delta}；不代表诊断` }}</text>
        </view>
      </view>
      <text v-else class="trend-empty">暂无足够的已确认记录用于趋势比较</text>
    </view>

    <FloatingAction />
    </view>
  </view>
</template>

<script>
import FloatingAction from '@/components/FloatingAction/FloatingAction.vue'
import MetricSparkline from '@/components/MetricSparkline.vue'
import ProgressRing from '@/components/ProgressRing.vue'
import { smoothNavigateTo, smoothSwitchTab } from '@/utils/router.js'
import { getStorage, setStorage } from '@/store/storage.js'
import { getUserState } from '@/store/user.js'
import { analyzeTrends } from '@/services/modules/workflow.service.js'
import { getHealthProfile, getHealthRecords, getReports } from '@/services/modules/health.service.js'
import { getCabinetOverview } from '@/services/modules/cabinet.service.js'

const NOTIFICATION_STATE_KEY = 'health_notification_state'
const notificationStorageKey = ownerId => `${NOTIFICATION_STATE_KEY}:${ownerId}`

export default {
  components: { FloatingAction, MetricSparkline, ProgressRing },
  onShow() { this.loadDashboard() },
  data() {
    return {
      profile: {},
      reports: [],
      records: [],
      trendResult: null,
      dashboardLoading: false,
      dashboardError: '',
      cabinetDataAvailable: true,
      quickActions: [
        { icon: '/static/icons/dashboard/scan.png', title: '智能识别', desc: '体检/诊断/药盒', theme: 'mint', action: 'ocr' },
        { icon: '/static/icons/dashboard/chat.png', title: 'AI 问答', desc: '报告与健康问题', theme: 'blue', action: 'chat' },
        { icon: '/static/icons/dashboard/capsule.png', title: '药品管理', desc: '库存/有效期/提醒', theme: 'amber', action: 'medication' },
        { icon: '/static/icons/dashboard/kit.png', title: '健康信息', desc: '病史与过敏史', theme: 'lilac', action: 'profile' }
      ],
      notificationsOpen: false,
      notifications: []
    }
  },
  computed: {
    todayLabel() {
      const now = new Date()
      return `${now.getFullYear()}年${now.getMonth() + 1}月${now.getDate()}日`
    },
    profileCompletion() {
      const keys = ['name', 'age', 'height', 'weight', 'allergy', 'disease', 'familyHistory']
      const filled = keys.filter(key => this.profile[key] !== '' && this.profile[key] !== 0 && this.profile[key] != null).length
      return Math.round(filled * 100 / keys.length)
    },
    latestMetrics() {
      return (this.trendResult?.trends || []).map(trend => ({
        label: trend.label, unit: trend.unit, value: trend.points[trend.points.length - 1]?.value || '—',
        date: trend.points[trend.points.length - 1]?.date || ''
      })).slice(0, 3)
    },
    recentTrends() { return (this.trendResult?.trends || []).slice(0, 4) },
    chartTrendIndex() { return this.recentTrends.findIndex(trend => trend.delta != null) },
    profileSummary() {
      if (this.dashboardLoading) return '正在同步当前账号的健康资料。'
      return `已归档 ${this.reports.length} 份报告、${this.records.length} 条健康记录。`
    },
    dashboardReminderSummary() {
      if (this.dashboardLoading) return '正在同步当前账号的健康资料。'
      if (!this.pendingCount) return this.cabinetDataAvailable ? `已归档 ${this.records.length} 条记录；暂无药箱提醒。` : '药箱提醒暂时无法加载，请稍后重试。'
      return this.activeNotifications.slice(0, 2).map(item => item.desc).join('；')
    },
    activeNotifications() {
      return this.notifications.filter((item) => !item.completed)
    },
    notificationCount() {
      return this.notifications.filter((item) => !item.read && !item.completed).length
    },
    pendingCount() {
      return this.activeNotifications.length
    }
  },
  methods: {
    async loadDashboard() {
      this.dashboardLoading = true
      this.dashboardError = ''
      try {
        const [profileResult, reportsResult, recordsResult, cabinetResult] = await Promise.allSettled([
          getHealthProfile(), getReports(), getHealthRecords(), getCabinetOverview()
        ])
        if ([profileResult, reportsResult, recordsResult, cabinetResult].every(result => result.status === 'rejected')) {
          throw profileResult.reason
        }
        this.cabinetDataAvailable = cabinetResult.status === 'fulfilled'
        this.profile = profileResult.status === 'fulfilled' ? profileResult.value || {} : {}
        this.reports = reportsResult.status === 'fulfilled' && Array.isArray(reportsResult.value) ? reportsResult.value : []
        this.records = recordsResult.status === 'fulfilled' && Array.isArray(recordsResult.value) ? recordsResult.value : []
        try { this.trendResult = await analyzeTrends(this.records) } catch (_) { this.trendResult = { trends: [] } }
        const state = getStorage(notificationStorageKey(getUserState().user?.id || 'guest'), {})
        const reminders = []
        if (this.profileCompletion < 100) reminders.push({
          id: 'profile-incomplete', title: '健康档案待完善', desc: '补全健康信息，让个人资料更完整。',
          route: '/pages-sub/health_info/health_info', theme: 'amber', kind: 'todo'
        })
        for (const reminder of (cabinetResult.status === 'fulfilled' ? cabinetResult.value?.reminders || [] : [])) reminders.push({
          id: `medicine-${reminder.medicine_id}-${reminder.kind}`, title: reminder.name,
          desc: this.reminderDescription(reminder), route: '/pages/medication/medication',
          theme: reminder.kind === 'expired' ? 'red' : 'green', kind: 'alert'
        })
        this.notifications = reminders.map(item => ({
          ...item, read: Boolean(state[item.id]?.read), completed: Boolean(state[item.id]?.completed)
        }))
      } catch (error) {
        this.dashboardError = error?.message || '健康概览加载失败'
        this.notifications = []
      } finally {
        this.dashboardLoading = false
      }
    },
    reminderDescription(item) {
      const messages = {
        unverified: '库存尚未核实，请清点实际数量。',
        expired: '记录的有效期已过，请核对药品状态。',
        expiry: `记录显示 ${item.days} 天后到期，请核对包装日期。`,
        unknown_expiry: '有效期缺失，请查看药品包装。',
        low_stock: '库存达到或低于当前设置的提醒阈值。'
      }
      return messages[item.kind] || '请核对药箱记录。'
    },

    saveNotificationState() {
      const state = this.notifications.reduce((result, item) => {
        result[item.id] = { read: item.read, completed: item.completed }
        return result
      }, {})
      setStorage(notificationStorageKey(getUserState().user?.id || 'guest'), state)
    },
    toggleNotifications() {
      this.notificationsOpen = !this.notificationsOpen
    },
    goMedication() {
      smoothSwitchTab('/pages/medication/medication')
    },
    goRecord() {
      smoothSwitchTab('/pages/health_records/health_records')
    },
    goAdd() {
      smoothNavigateTo('/pages-sub/ocr_scan/ocr_scan')
    },
    goChat() {
      smoothNavigateTo('/pages-sub/ai_chat/ai_chat')
    },
    goHealthInfo() {
      smoothNavigateTo('/pages-sub/health_info/health_info')
    },
    handleQuickAction(action) {
      const handlers = {
        ocr: this.goAdd,
        chat: this.goChat,
        medication: this.goMedication,
        profile: this.goHealthInfo
      }
      if (handlers[action]) handlers[action]()
    },
    handleNotification(item) {
      item.read = true
      this.saveNotificationState()
      this.notificationsOpen = false
      if (item.route === '/pages/medication/medication' || item.route === '/pages/health_records/health_records') {
        smoothSwitchTab(item.route)
        return
      }
      smoothNavigateTo(item.route)
    },
    completeNotification(item) {
      item.read = true
      item.completed = true
      this.saveNotificationState()
      uni.showToast({ title: '已完成', icon: 'success' })
    },
    completeAllNotifications() {
      this.notifications.forEach((item) => {
        item.read = true
        item.completed = true
      })
      this.saveNotificationState()
      uni.showToast({ title: '待办已全部完成', icon: 'success' })
    }
  }
}
</script>

<style scoped>
.page-container { min-height: 100vh; }
.notification-trigger { position: relative; z-index: 1001; width: 64rpx; height: 64rpx; border-radius: 50%; background: #FFFFFF; border: 1rpx solid #DDE7E1; display: flex; align-items: center; justify-content: center; box-shadow: 0 8rpx 20rpx rgba(31, 72, 55, 0.08); }
.notification-bell { width: 38rpx; height: 38rpx; }
.notification-badge { position: absolute; top: -8rpx; right: -8rpx; min-width: 30rpx; height: 30rpx; padding: 0 7rpx; box-sizing: border-box; border-radius: 999rpx; background: #E85D4A; color: #FFFFFF; font-size: 18rpx; line-height: 30rpx; text-align: center; border: 3rpx solid #F4F7F5; }
.notification-panel { position: absolute; top: calc(100% + 4rpx); left: 24rpx; right: 24rpx; max-height: 70vh; overflow-y: auto; padding: 24rpx 28rpx; border-radius: 18rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 12rpx 28rpx rgba(31, 72, 55, 0.12); }
.notification-panel-head { display: flex; align-items: flex-start; justify-content: space-between; }
.notification-head-actions { display: flex; align-items: center; gap: 14rpx; }
.notification-panel-title { display: block; font-size: 32rpx; font-weight: 700; color: #17231F; }
.notification-panel-subtitle { display: block; margin-top: 8rpx; font-size: 23rpx; color: #71817A; }
.notification-clear { padding: 8rpx 12rpx; color: #0E9F8E; font-size: 22rpx; font-weight: 600; }
.notification-close { width: 48rpx; height: 48rpx; color: #71817A; font-size: 42rpx; font-weight: 300; line-height: 42rpx; text-align: center; }
.notification-list { margin-top: 20rpx; }
.notification-item { display: flex; align-items: center; gap: 16rpx; padding: 20rpx 0; border-top: 1rpx solid #E8F1ED; }
.notification-item:first-child { border-top: none; }
.notification-item:not(.unread) { opacity: 0.72; }
.notification-dot { width: 16rpx; height: 16rpx; border-radius: 50%; flex-shrink: 0; background: #0E9F8E; }
.notification-dot.blue { background: #3284A8; }.notification-dot.green { background: #0E9F8E; }.notification-dot.amber { background: #E58A3A; }.notification-dot.red { background: #E85D4A; }
.notification-copy { flex: 1; min-width: 0; }
.notification-title-row { display: flex; align-items: center; gap: 10rpx; }
.notification-title { display: block; font-size: 27rpx; font-weight: 600; color: #17231F; }
.notification-kind { flex-shrink: 0; padding: 4rpx 8rpx; border-radius: 6rpx; background: #E1F3ED; color: #0E9F8E; font-size: 18rpx; }
.notification-desc { display: block; margin-top: 6rpx; font-size: 23rpx; line-height: 1.4; color: #71817A; }
.notification-action { flex-shrink: 0; color: #0E9F8E; font-size: 21rpx; font-weight: 600; }
.notification-arrow { width: 22rpx; height: 22rpx; opacity: 0.45; flex-shrink: 0; }
.notification-empty { display: flex; flex-direction: column; align-items: center; padding: 36rpx 0 24rpx; }
.notification-empty-icon { width: 58rpx; height: 58rpx; }
.notification-close image { display: block; width: 28rpx; height: 28rpx; }
.notification-empty-title { margin-top: 16rpx; color: #17231F; font-size: 27rpx; font-weight: 700; }
.notification-empty-desc { margin-top: 8rpx; color: #71817A; font-size: 22rpx; }
.page-content { padding: 16rpx 24rpx 150rpx; }
.dashboard-hero { display: flex; align-items: center; gap: 18rpx; min-height: 230rpx; box-sizing: border-box; padding: 28rpx 32rpx; border-radius: 30rpx; color: #FFFFFF; background: linear-gradient(130deg, #0F524B, #117A6D 74%, #14A08E); }
.hero-copy { flex: 1; min-width: 0; }
.greet-date, .greet-title, .hero-summary { display: block; }
.greet-date, .hero-summary { color: #E2F5EF; font-size: 23rpx; line-height: 1.5; }
.greet-title { margin: 10rpx 0; font-size: 44rpx; font-weight: 750; overflow-wrap: anywhere; }
.greet-score { flex: 0 0 164rpx; height: 164rpx; }
.today-focus { display: flex; align-items: center; gap: 14rpx; margin-top: 16rpx; padding: 16rpx 24rpx; border-radius: 22rpx; background: #EAF5EF; color: #245348; }
.today-focus.has-reminders { background: #FCE9C6; color: #693D0C; }
.focus-icon { width: 36rpx; height: 36rpx; flex-shrink: 0; }
.focus-copy { flex: 1; min-width: 0; }
.focus-title, .focus-desc { display: block; }
.focus-title { font-size: 25rpx; font-weight: 700; }
.focus-desc { margin-top: 4rpx; font-size: 22rpx; line-height: 1.4; }
.focus-arrow, .quick-arrow { width: 24rpx; height: 24rpx; flex-shrink: 0; }
.icon-line { display: flex; align-items: center; gap: 8rpx; }
.trend-icon { width: 30rpx; height: 30rpx; flex-shrink: 0; }
.quick-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14rpx; margin-top: 16rpx; }
.quick-card { display: flex; align-items: center; gap: 12rpx; min-height: 114rpx; padding: 14rpx 16rpx; box-sizing: border-box; border-radius: 24rpx; background: #E8F1EB; color: #3D6559; }
.quick-card { position: relative; overflow: hidden; }
.quick-icon-wrap { width: 60rpx; height: 60rpx; flex-shrink: 0; border-radius: 50%; display: flex; align-items: center; justify-content: center; background: #B9DDD0; }
.quick-icon { width: 34rpx; height: 34rpx; }
.quick-copy { flex: 1; min-width: 0; }
.quick-title, .quick-desc { display: block; line-height: 1.35; }
.quick-title { font-size: 26rpx; font-weight: 700; color: #172D28; }
.quick-desc { margin-top: 4rpx; font-size: 21rpx; }
.section-head { display: flex; align-items: center; justify-content: space-between; gap: 12rpx; }
.overview-head { margin: 28rpx 0 14rpx; }
.overview-head .section-title { padding-left: 13rpx; border-left: 7rpx solid #0E9F8E; }
.section-title { font-size: 30rpx; font-weight: 700; color: #173F35; }
.section-link { flex-shrink: 0; font-size: 23rpx; color: #176E5E; }
.metric-strip { display: flex; gap: 12rpx; }
.metric-item, .empty-metrics { border-radius: 20rpx; padding: 16rpx; background: #ECF2F1; }
.metric-item { flex: 1; min-width: 0; }
.empty-metrics { color: #50645D; font-size: 23rpx; }
.metric-value, .metric-label, .metric-status { display: block; overflow-wrap: anywhere; }
.metric-value { color: #173F35; font-size: 34rpx; font-weight: 750; }
.metric-value::before { content: ''; display: inline-block; width: 11rpx; height: 11rpx; margin: 0 7rpx 5rpx 0; border-radius: 50%; background: #0E9F8E; }
.metric-label, .metric-status { margin-top: 5rpx; color: #50645D; font-size: 21rpx; }
.trend-card { margin-top: 16rpx; padding: 24rpx; border-radius: 24rpx; background: #FFFFFF; }
.trend-list { margin-top: 12rpx; }
.trend-row { display: flex; flex-direction: column; gap: 8rpx; padding: 14rpx 0; border-top: 1rpx solid #E8F1ED; }
.trend-name { color: #17231F; font-size: 25rpx; font-weight: 700; }
.trend-values, .trend-note, .trend-empty { color: #50645D; font-size: 22rpx; line-height: 1.5; overflow-wrap: anywhere; }
.trend-empty { display: block; margin-top: 16rpx; }
.dashboard-error { display: flex; justify-content: space-between; padding: 14rpx 20rpx; margin-bottom: 14rpx; border-radius: 12rpx; background: #FFF7ED; color: #9A5D18; font-size: 22rpx; }
.dashboard-hero {
  background: repeating-radial-gradient(circle at 100% 105%, transparent 0 23rpx, rgba(144, 232, 213, .24) 24rpx 26rpx, transparent 27rpx 43rpx), linear-gradient(120deg, #123D46 24%, #096C73 76%, #14887E);
  box-shadow: 0 12rpx 28rpx rgba(12, 104, 123, .20);
}
.today-focus, .quick-card, .metric-item, .empty-metrics, .trend-card {
  box-shadow: var(--glass-shadow);
}
.today-focus {
  background: linear-gradient(135deg, #B7E6CE 0 76%, #8ACFB1 76% 87%, #78C1A6 87%);
}
.today-focus.has-reminders {
  background: linear-gradient(135deg, #F8D992 0 76%, #F3BC68 76% 87%, #EDA554 87%);
  color: #693D0C;
}
.quick-card.mint {
  background: radial-gradient(circle at 108% 100%, #51B998 0 44rpx, transparent 45rpx), radial-gradient(circle at 108% 100%, #80CFAF 0 83rpx, transparent 84rpx), #AFE4CF;
  color: #204D42;
}
.quick-card.blue {
  background: radial-gradient(circle, #438EBC 2rpx, transparent 3rpx) right center / 15rpx 15rpx repeat-y, #B5DCF4;
  color: #20496A;
}
.quick-card.amber {
  background: linear-gradient(137deg, transparent 73%, #F2B66A 73% 79%, transparent 79% 85%, #EAA34E 85%), #F8D795;
  color: #66390E;
}
.quick-card.lilac {
  background: radial-gradient(ellipse at 108% 114%, #9C7BC8 0 56rpx, transparent 57rpx), radial-gradient(ellipse at 108% 114%, #B69ADD 0 95rpx, transparent 96rpx), #DCCAF1;
  color: #4A3164;
}
.quick-card .quick-icon-wrap { background: rgba(255, 255, 255, .68); }
.metric-item, .empty-metrics { background: linear-gradient(130deg, #D3EEE9 64%, #A7DACE); }
.empty-metrics, .metric-label, .metric-status { color: #34574E; }
.metric-item:nth-child(3n+2) .metric-value::before { background: #3094C6; }
.metric-item:nth-child(3n+3) .metric-value::before { background: #DC902F; }
.page-content .trend-card {
  background: linear-gradient(120deg, #C7E7D6 68%, #9CD3BF) !important;
  border-color: #A9D6C3 !important;
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
}
</style>
