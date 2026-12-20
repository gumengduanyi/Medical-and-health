<template>
  <view class="page-container watercolor-page page-records">
    <app-header :title="editingId ? '编辑诊疗记录' : '录入诊疗记录'" back @back="goBack" />

    <view class="page-content">
      <view v-if="loading" class="state-card watercolor-card art-notice">正在加载诊疗记录…</view>
      <view v-else-if="loadError" class="state-card watercolor-card art-notice">
        <text>{{ loadError }}</text>
        <button @click="loadVisit">重试</button>
      </view>
      <view v-else class="form-card watercolor-card art-form">
        <text class="form-intro">填写本次就诊信息。请按病历或医生原话记录，涉及用药不会自动变更药箱。</text>
        <view class="form-field">
          <text class="field-label">就诊日期 <text class="required">*</text></text>
          <picker mode="date" :value="form.visit_date" @change="form.visit_date = $event.detail.value">
            <view class="form-input">{{ form.visit_date || '请选择日期' }}</view>
          </picker>
        </view>
        <view class="form-field"><text class="field-label">医院</text><input v-model="form.hospital" class="form-input" maxlength="255" placeholder="医院名称" /></view>
        <view class="form-field"><text class="field-label">科室</text><input v-model="form.department" class="form-input" maxlength="128" placeholder="如：心内科" /></view>
        <view class="form-field"><text class="field-label">诊断或就诊原因 <text class="required">*</text></text><input v-model="form.diagnosis" class="form-input" maxlength="512" placeholder="按病历记录" /></view>
        <view class="form-field"><text class="field-label">症状与主诉</text><textarea v-model="form.symptoms" class="form-input form-textarea" maxlength="5000" placeholder="记录主要症状" /></view>
        <view class="form-field"><text class="field-label">医生建议</text><textarea v-model="form.advice" class="form-input form-textarea" maxlength="5000" placeholder="按医生原话记录" /></view>
        <view class="form-field"><text class="field-label">涉及用药</text><textarea v-model="form.medications" class="form-input form-textarea" maxlength="3000" placeholder="记录医生提及的药品；不会自动修改药箱" /></view>
        <view class="form-field"><text class="field-label">备注</text><textarea v-model="form.notes" class="form-input form-textarea" maxlength="5000" placeholder="其他记录" /></view>
        <view class="form-actions">
          <button class="cancel-button" @click="goBack">取消</button>
          <button class="save-button" :disabled="saving" @click="saveVisit">{{ saving ? '保存中…' : '保存记录' }}</button>
        </view>
      </view>
    </view>
  </view>
</template>

<script>
import { createVisit, getVisit, updateVisit } from '@/services/modules/health.service.js'

function today() {
  const now = new Date()
  const pad = value => String(value).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

function emptyVisit() {
  return { visit_date: today(), hospital: '', department: '', diagnosis: '', symptoms: '', advice: '', medications: '', notes: '' }
}

export default {
  data() {
    return { editingId: '', form: emptyVisit(), loading: false, loadError: '', saving: false }
  },
  onLoad(options = {}) { this.editingId = options.id || '' },
  onShow() { if (this.editingId) this.loadVisit() },
  methods: {
    async loadVisit() {
      this.loading = true
      this.loadError = ''
      try {
        const visit = await getVisit(this.editingId)
        this.form = {
          visit_date: visit.visitDate || visit.visit_date || '',
          hospital: visit.hospital || '', department: visit.department || '', diagnosis: visit.diagnosis || '',
          symptoms: visit.symptoms || '', advice: visit.advice || '', medications: visit.medications || '', notes: visit.notes || ''
        }
      } catch (error) {
        this.loadError = error?.message || '诊疗记录加载失败'
      } finally {
        this.loading = false
      }
    },
    goBack() {
      const pages = typeof getCurrentPages === 'function' ? getCurrentPages() : []
      if (pages.length > 1) uni.navigateBack({ delta: 1, fail: () => this.goToList() })
      else this.goToList()
    },
    goToList() {
      uni.redirectTo({ url: '/pages/visit_records/visit_records', fail: () => uni.switchTab({ url: '/pages/index/index', fail: () => uni.reLaunch({ url: '/pages/index/index' }) }) })
    },
    async saveVisit() {
      if (this.saving) return
      if (!this.form.visit_date || !this.form.diagnosis.trim()) {
        uni.showToast({ title: '请填写就诊日期和诊断', icon: 'none' })
        return
      }
      this.saving = true
      try {
        if (this.editingId) await updateVisit(this.editingId, this.form)
        else await createVisit(this.form)
        uni.showToast({ title: '诊疗记录已保存', icon: 'success' })
        setTimeout(() => this.goBack(), 250)
      } catch (error) {
        uni.showToast({ title: error?.message || '保存失败', icon: 'none' })
      } finally {
        this.saving = false
      }
    }
  }
}
</script>

<style scoped>
.page-container { position: relative; min-height: 100vh; background: #F7F5EE; }
.page-container > app-header, .page-container > .page-content { position: relative; z-index: 1; }
.custom-nav { position: fixed; top: 0; left: 0; right: 0; z-index: 999; background: rgba(247,245,238,.32); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); border-bottom: 1rpx solid rgba(15,82,75,.08); }
.status-bar { height: var(--status-bar-height); }
.nav-content { position: relative; height: 100rpx; display: flex; align-items: center; justify-content: center; padding: 0 32rpx; }
.nav-back { position: absolute; left: 16rpx; z-index: 2; width: 88rpx; height: 88rpx; display: flex; align-items: center; justify-content: center; }
.nav-back-hover { opacity: .65; }
.nav-back-icon { font-size: 56rpx; color: #17231F; line-height: 1; }
.nav-title { font-size: 34rpx; color: #17231F; font-weight: 700; }
.page-content { padding: 20rpx 28rpx 56rpx; }
.form-card, .state-card { padding: 30rpx; border-radius: 20rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; }
.form-intro { display: block; margin-bottom: 24rpx; color: #71817A; font-size: 24rpx; line-height: 1.6; }
.form-field { margin-top: 22rpx; }
.field-label { display: block; color: #52615B; font-size: 25rpx; }
.required { color: #C56F20; }
.form-input { display: block; width: 100%; min-height: 74rpx; box-sizing: border-box; margin-top: 10rpx; padding: 18rpx; border-radius: 12rpx; background: #F4F7F5; color: #17231F; font-size: 27rpx; }
.form-textarea { min-height: 140rpx; }
.form-actions { display: flex; gap: 18rpx; margin-top: 34rpx; }
.form-actions button { flex: 1; font-size: 27rpx; }
.cancel-button { background: #F1F5F2; color: #52615B; }
.save-button { background: #0E9F8E; color: #FFFFFF; }
.state-card { text-align: center; color: #71817A; }
</style>
