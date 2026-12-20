<template>
  <view class="page watercolor-page page-cabinet">
    <app-header title="药箱管理" back @back="goBack" />
    <view class="page-content">
    <view class="card watercolor-card art-list"><text class="title">药箱管理中心</text><text>按医嘱手动建计划。未打卡不自动扣库存，不自动补服；已过期和待核对库存不参与默认扣减。</text></view>
    <view v-if="loading" class="card watercolor-card art-list">加载中…</view>
    <view v-else-if="error" class="card watercolor-card art-list">{{ error }}<button @click="load">重试</button></view>
    <template v-else>
      <view class="card watercolor-card art-list">
        <text class="title">提醒中心</text>
        <text>{{ notificationMessage }}</text>
        <button size="mini" @click="load">刷新提醒与状态</button>
        <button :disabled="busy || !notificationsEnabled" @click="subscribe">授权微信订阅提醒</button>
        <text>订阅消息需要微信内主动授权；一次性授权不代表永久推送权限。未授权、未配置或额度耗尽时仍可查看应用内待办。</text>
        <view v-for="(reminder, index) in overview.reminders || []" :key="index"><text>{{ reminder.name }}：{{ reminder.message || reminderLabel(reminder) }}</text></view>
        <text v-if="!(overview.reminders || []).length">当前没有库存或有效期提醒。</text>
      </view>
      <view class="card watercolor-card art-list">
        <text class="title">服药待办与真实执行率</text>
        <view class="row"><input v-model="taskDate" placeholder="YYYY-MM-DD" /><button size="mini" @click="load">查询日期</button></view>
        <text>已打卡 {{ adherence.taken || 0 }}／应打卡 {{ adherence.total || 0 }}；漏服 {{ adherence.missed || 0 }}；执行率 {{ rateLabel }}</text>
        <text>当日过时未打卡为待处理，跨日未打卡为漏服；未到服药时间不提前打卡。</text>
        <view v-for="task in overview.tasks || []" :key="task.id || task.plan_id + task.date + task.time" class="entry">
          <text>{{ task.name }} · {{ task.date }} {{ task.time }} · {{ task.quantity }} {{ task.unit }}</text>
          <text>{{ taskStatus(task.status) }}</text>
          <picker v-if="taskBatches(task).length" :range="batchOptions(task)" range-key="label" @change="selectTaskBatch(task, Number($event.detail.value))"><view>扣减批次：{{ selectedBatchLabel(task) }}</view></picker>
          <button v-if="['pending', 'due', 'overdue'].includes(task.status)" :disabled="busy" @click="checkIn(task)">核对并打卡（按临期优先扣库存）</button>
        </view>
        <text v-if="!(overview.tasks || []).length">此日期没有服药计划。</text>
      </view>
      <view class="card watercolor-card art-list">
        <text class="title">说明书人工审核</text>
        <text>{{ leafletReviewMessage }}</text>
        <button size="mini" :disabled="leafletReviewLoading || busy" @click="loadLeafletReviews">刷新待审核列表</button>
        <view v-for="leaflet in pendingLeaflets" :key="leaflet.id" class="entry">
          <text class="title">{{ leaflet.generic_name }}{{ leaflet.brand_name ? ` · ${leaflet.brand_name}` : '' }}</text>
          <text>厂家：{{ leaflet.manufacturer || '未提供' }} · 规格：{{ leaflet.specification || '未提供' }}</text>
          <text>批准文号：{{ leaflet.approval_number || '未提供' }}</text>
          <text>来源：{{ leaflet.source_type }} · {{ leaflet.source_url || '用户填写' }}</text>
          <view v-for="section in leaflet.sections || []" :key="section.id" class="leaflet-section">
            <text>{{ section.section_name }}</text>
            <text>{{ section.content }}</text>
          </view>
          <input v-model="reviewNotes[leaflet.id]" placeholder="审核备注（选填）" />
          <button :disabled="busy" @click="approveLeafletItem(leaflet)">核对身份与内容并批准入库</button>
        </view>
        <text v-if="!leafletReviewLoading && !pendingLeaflets.length">暂无待审核说明书。</text>
      </view>
      <view class="card watercolor-card art-list">
        <text class="title">同药多批次</text>
        <text>只有药名、厂家、规格、批准文号及库存单位一致的记录才按同药管理；资料不足时不自动合并。</text>
        <view v-for="group in overview.groups || []" :key="group.id" class="entry">
          <text class="title">{{ group.name }} · {{ group.stock }} {{ group.stock_unit }}</text>
          <view v-for="batch in group.batches || []" :key="batch.id" class="batch">
            <text>{{ batch.batch_number || '未填批号' }} · 有效期 {{ batch.expire || '待核对' }} · {{ batch.stock_verified ? batch.stock + ' ' + batch.stock_unit : '库存待核对' }}</text>
            <button size="mini" @click="detail(batch)">批次详情／库存流水／建计划</button>
          </view>
        </view>
        <text v-if="!(overview.groups || []).length">暂无药品，返回药箱录入。</text>
      </view>
      <view class="card watercolor-card art-list">
        <text class="title">已有计划</text>
        <view v-for="plan in overview.plans || []" :key="plan.id" class="entry">
          <text>{{ plan.name }} · {{ (plan.times || []).join('、') }} · 每次 {{ plan.quantity }} {{ plan.unit }}</text>
          <text>{{ plan.start_date }} 至 {{ plan.end_date || '长期' }} · {{ plan.active ? '启用中' : '已暂停' }}</text>
          <button :disabled="busy" @click="togglePlan(plan)">{{ plan.active ? '暂停计划' : '恢复计划' }}</button>
        </view>
      </view>
      <view class="card watercolor-card art-list">
        <text class="title">历史无主数据认领</text>
        <text>仅管理员可查看并明确认领未归属记录，不会把旧数据自动分配给任意登录用户。</text>
        <button :disabled="busy" @click="loadLegacy">查询可认领记录</button>
        <text>{{ legacyMessage }}</text>
        <view v-for="item in legacy" :key="item.id" class="entry"><text>{{ item.name }} · {{ item.expire }}</text><button :disabled="busy" @click="claim(item)">确认认领到当前账户</button></view>
      </view>
    </template>
    </view>
  </view>
</template>

<script>
import { getCabinetOverview, updatePlan, checkInPlan, getLegacyMedicines, claimMedicine, operationId } from '@/services/modules/cabinet.service.js'
import { getNotificationStatus, subscribeNotifications } from '@/services/modules/notification.service.js'
import { approveLeaflet, getLeafletReviewQueue } from '@/services/modules/leaflet.service.js'
import { safeNavigateBack, smoothNavigateTo } from '@/utils/router.js'

function today() {
  const date = new Date()
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}
function confirm(title, content) {
  return new Promise(resolve => uni.showModal({ title, content, success: result => resolve(result.confirm), fail: () => resolve(false) }))
}
export default {
  data() {
    return { loading: false, error: '', busy: false, overview: {}, taskDate: today(), notificationMessage: '正在查询通知配置…', notificationsEnabled: false, legacy: [], legacyMessage: '', requestKeys: {}, selectedBatches: {}, pendingLeaflets: [], leafletReviewLoading: false, leafletReviewMessage: '仅管理员可查看待审核说明书。', reviewNotes: {} }
  },
  onShow() { this.load() },
  computed: {
    adherence() { return this.overview.adherence || {} },
    rateLabel() { return this.adherence.total ? `${Math.round((this.adherence.taken || 0) / this.adherence.total * 100)}%` : '暂无应打卡记录' }
  },
  methods: {
    goBack() { safeNavigateBack('/pages/medication/medication') },
    taskKey(task) { return `${task.plan_id}-${task.date}-${task.time}` },
    taskBatches(task) {
      const plan = (this.overview.plans || []).find(item => item.id === task.plan_id)
      const group = (this.overview.groups || []).find(item => item.id === task.group_id || (item.batches || []).some(batch => batch.id === (task.medicine_id || plan?.medicine_id)))
      return (group?.batches || []).filter(batch => batch.stock_verified && batch.stock_unit && batch.stock > 0 && batch.expire && batch.expire >= today())
    },
    batchOptions(task) { return [{ id: '', label: '自动按最早有效期扣减' }, ...this.taskBatches(task).map(batch => ({ id: batch.id, label: `${batch.batch_number || batch.id} · ${batch.expire} · ${batch.stock} ${batch.stock_unit}` }))] },
    selectTaskBatch(task, index) { this.selectedBatches = { ...this.selectedBatches, [this.taskKey(task)]: this.batchOptions(task)[index].id } },
    selectedBatchLabel(task) { return this.batchOptions(task).find(item => item.id === (this.selectedBatches[this.taskKey(task)] || ''))?.label || '自动按最早有效期扣减' },
    reminderLabel(reminder) {
      if (reminder.kind === 'low_stock') return `库存偏低（${reminder.quantity ?? ''} ${reminder.unit || ''}）`
      if (reminder.kind === 'expiry') return `临期（${reminder.days} 天）`
      if (reminder.kind === 'expired') return `已过期 ${Math.abs(reminder.days)} 天`
      if (reminder.kind === 'unverified' || reminder.kind === 'unknown_expiry') return '库存或有效期待核对'
      return '需要核查'
    },
    taskStatus(status) { return { pending: '待处理', due: '待打卡', upcoming: '未到时间', overdue: '待处理', taken: '已打卡', missed: '漏服', skipped: '已跳过' }[status] || status },
    detail(batch) { smoothNavigateTo(`/pages-sub/medicine_detail/medicine_detail?id=${encodeURIComponent(batch.id)}`) },
    async load() {
      if (this.loading) return
      if (!/^\d{4}-\d{2}-\d{2}$/.test(this.taskDate)) { uni.showToast({ title: '日期格式须为 YYYY-MM-DD', icon: 'none' }); return }
      this.loading = true
      this.error = ''
      try { this.overview = await getCabinetOverview(this.taskDate) }
      catch (error) { this.error = error?.message || '管理数据加载失败，请登录后重试' }
      finally { this.loading = false }
      try {
        const status = await getNotificationStatus()
        this.notificationsEnabled = !!status.enabled
        this.notificationMessage = status.message || (status.enabled ? '微信提醒已配置，仍需订阅授权' : '微信提醒未启用')
      } catch (error) { this.notificationMessage = error?.message || '通知状态查询失败' }
    },
    async subscribe() {
      if (this.busy) return
      this.busy = true
      try { const result = await subscribeNotifications(); this.notificationMessage = result.message || '授权结果已记录；发送仍受微信一次性授权限制。' }
      catch (error) { this.notificationMessage = error?.message || '授权失败，可继续查看应用内提醒' }
      finally { this.busy = false }
    },
    async loadLeafletReviews() {
      if (this.leafletReviewLoading) return
      this.leafletReviewLoading = true
      try {
        this.pendingLeaflets = await getLeafletReviewQueue()
        this.leafletReviewMessage = `待审核 ${this.pendingLeaflets.length} 份；请核对厂家、规格、批准文号、来源和正文后再批准。`
      } catch (error) {
        this.pendingLeaflets = []
        this.leafletReviewMessage = error?.message || '当前账户无审核权限或待审核列表加载失败。'
      } finally { this.leafletReviewLoading = false }
    },
    async approveLeafletItem(leaflet) {
      if (this.busy) return
      if (!await confirm('批准说明书入库', `确认已核对“${leaflet.generic_name}”的厂家、规格、批准文号及正文？批准后将进入健康知识库检索。`)) return
      this.busy = true
      try {
        await approveLeaflet(leaflet.id, this.reviewNotes[leaflet.id] || '')
        this.pendingLeaflets = this.pendingLeaflets.filter(item => item.id !== leaflet.id)
        this.leafletReviewMessage = `待审核 ${this.pendingLeaflets.length} 份。`
      } catch (error) { uni.showToast({ title: error?.message || '审核失败', icon: 'none' }) }
      finally { this.busy = false }
    },
    async checkIn(task) {
      if (this.busy) return
      this.busy = true
      const key = `${task.plan_id}-${task.date}-${task.time}`
      try {
        if (!await confirm('确认服药打卡', `确认已按医嘱服用 ${task.name} ${task.quantity} ${task.unit}？扣减方式：${this.selectedBatchLabel(task)}；库存不足不会记为成功。`)) return
        if (!this.requestKeys[key]) this.requestKeys[key] = operationId()
        await checkInPlan(task.plan_id, { date: task.date, time: task.time, request_id: this.requestKeys[key], batch_id: this.selectedBatches[key] || undefined })
        delete this.requestKeys[key]
        await this.load()
      } catch (error) { uni.showToast({ title: error?.message || '打卡失败，未确认前不要重复操作', icon: 'none' }) }
      finally { this.busy = false }
    },
    async togglePlan(plan) {
      if (this.busy) return
      this.busy = true
      try { await updatePlan(plan.id, { ...plan, active: !plan.active }); await this.load() }
      catch (error) { uni.showToast({ title: error?.message || '计划更新失败', icon: 'none' }) }
      finally { this.busy = false }
    },
    async loadLegacy() {
      if (this.busy) return
      this.busy = true
      try { this.legacy = await getLegacyMedicines(); this.legacyMessage = this.legacy.length ? '' : '没有可认领记录' }
      catch (error) { this.legacyMessage = error?.message || '仅管理员可查询历史记录' }
      finally { this.busy = false }
    },
    async claim(item) {
      if (this.busy) return
      this.busy = true
      try {
        if (!await confirm('认领历史记录', `确认“${item.name}”属于当前账户？认领后其他账户不可见。`)) return
        await claimMedicine(item.id)
        this.legacy = this.legacy.filter(record => record.id !== item.id)
        await this.load()
      } catch (error) { uni.showToast({ title: error?.message || '认领失败', icon: 'none' }) }
      finally { this.busy = false }
    }
  }
}
</script>
<style scoped>
.page { position: relative; min-height: 100vh; background: #F7F5EE; }
.page-content { padding: 0 28rpx 48rpx; }
.card { box-shadow: 0 12rpx 28rpx rgba(23, 63, 53, 0.05); }
.card { padding: 28rpx; margin-top: 24rpx; background: rgba(255, 255, 255, 0.88); border: 1rpx solid rgba(255, 255, 255, 0.9); border-radius: 24rpx; box-shadow: 0 10rpx 24rpx rgba(31, 72, 55, 0.07); }
text { display: block; line-height: 1.6; margin-bottom: 14rpx; }
.title { font-size: 32rpx; font-weight: bold; }
.entry { margin-top: 24rpx; padding-top: 20rpx; border-top: 1rpx solid #DDE7E1; }
.batch { margin: 16rpx 0; padding: 16rpx; background: #F4F7F5; }
.leaflet-section { margin: 16rpx 0; padding: 16rpx; background: #F4F7F5; }
button { margin-top: 14rpx; font-size: 27rpx; }
.row { display: flex; align-items: center; }
input { padding: 18rpx; background: #F4F7F5; flex: 1; }
</style>
