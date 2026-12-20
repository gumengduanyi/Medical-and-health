<template>
  <view class="container watercolor-page page-mine">
    <app-header title="成员健康信息" back :action="isEdit ? '保存' : '修改'" @back="goBack" @action="toggleEdit" />

    <view class="page-content">
    <view v-if="loadError" class="state-card watercolor-card art-notice"><text>{{ loadError }}</text><button @click="loadProfile">重试</button></view>
    <view v-else-if="loading" class="state-card watercolor-card art-notice">正在加载健康档案…</view>
    <view class="summary-card watercolor-card art-metric">
      <view class="summary-item"><text class="summary-value">{{ bmi || '—' }}</text><text class="summary-label">BMI</text></view>
      <view class="summary-item"><text class="summary-value">{{ historySummary('disease') }}</text><text class="summary-label">重点病史</text></view>
      <view class="summary-item"><text class="summary-value">{{ historySummary('allergy') }}</text><text class="summary-label">药物过敏</text></view>
    </view>

    <view class="status-card watercolor-card art-metric">
      <text class="status-title">健康画像完成度 {{ completion }}%</text>
      <text class="status-desc">建议至少补全姓名、年龄、身高体重、过敏史和既往病史。</text>
      <view class="status-bar"><view class="status-fill" :style="{ width: completion + '%' }"></view></view>
    </view>

    <view class="form-card watercolor-card art-form">
      <view class="form-item" v-for="item in fields" :key="item.key">
        <text class="label">{{ item.label }}<text v-if="item.required" class="required">*</text></text>
        <picker v-if="item.stateKey" :disabled="!isEdit" :range="historyStates" range-key="label" :value="historyStateIndex(item.stateKey)" @change="setHistoryState(item.stateKey, $event)">
          <view class="input">{{ historyStates[historyStateIndex(item.stateKey)].label }}</view>
        </picker>
        <input v-if="!item.stateKey || formData[item.stateKey] === 'known'" class="input" v-model="formData[item.key]" :type="['age','height','weight'].includes(item.key) ? 'digit' : 'text'" :placeholder="item.placeholder" :disabled="!isEdit" />
      </view>
    </view>
    </view>
  </view>
</template>

<script>
import { safeNavigateBack } from '@/utils/router.js'
import { getHealthProfile, saveHealthProfile } from '@/services/modules/health.service.js'

function emptyProfile() {
  return { name: '', sex: '', age: '', height: '', weight: '', allergy: '', disease: '', familyHistory: '',
    allergy_status: 'unknown', disease_status: 'unknown', family_history_status: 'unknown' }
}

function profileForm(profile) {
  const measurement = (typed, legacy) => Object.prototype.hasOwnProperty.call(profile, typed)
    ? profile[typed] ?? '' : profile[legacy] || ''
  return { ...emptyProfile(), ...profile,
    age: measurement('age_years', 'age'),
    height: measurement('height_cm', 'height'), weight: measurement('weight_kg', 'weight') }
}

export default {
  data() {
    return {
      isEdit: false,
      loading: false,
      saving: false,
      loadError: '',
      historyStates: [{ value: 'unknown', label: '未知／未确认' }, { value: 'none', label: '明确否认' }, { value: 'known', label: '有，请填写详情' }],
      fields: [
        { key: 'name', label: '姓名', placeholder: '请输入姓名', required: true }, { key: 'sex', label: '性别', placeholder: '请输入性别' }, { key: 'age', label: '年龄', placeholder: '未知可留空，未满一岁可填0' }, { key: 'height', label: '身高(cm)', placeholder: '未知可留空' }, { key: 'weight', label: '体重(kg)', placeholder: '未知可留空' }, { key: 'allergy', stateKey: 'allergy_status', label: '药物过敏史', placeholder: '填写已知过敏详情' }, { key: 'disease', stateKey: 'disease_status', label: '既往病史', placeholder: '填写已知病史' }, { key: 'familyHistory', stateKey: 'family_history_status', label: '家族史', placeholder: '填写已知家族史' }
      ],
      formData: emptyProfile()
    }
  },
  computed: {
    bmi() {
      const height = Number(this.formData.height) / 100
      const weight = Number(this.formData.weight)
      if (!height || !weight) return ''
      return (weight / (height * height)).toFixed(1)
    },
    completion() {
      const keys = ['name', 'age', 'height', 'weight', 'allergy', 'disease', 'familyHistory']
      const filled = keys.filter((key) => this.formData[key]).length
      return Math.round(filled / keys.length * 100)
    }
  },
  onShow() { this.loadProfile() },
  methods: {
    historyStateIndex(key) { return Math.max(0, this.historyStates.findIndex(item => item.value === this.formData[key])) },
    setHistoryState(key, event) { this.formData[key] = this.historyStates[Number(event.detail.value)].value },
    historySummary(key) {
      if (this.formData[key + '_status'] === 'unknown') return '未知／未确认'
      return this.formData[key + '_status'] === 'none' ? '明确否认' : this.formData[key] || '未填写'
    },
    goBack() { safeNavigateBack('/pages/mine/mine') },
    async loadProfile() {
      this.loading = true
      this.loadError = ''
      try {
        const profile = await getHealthProfile()
        this.formData = profileForm(profile)
      } catch (error) {
        this.loadError = error?.message || '健康档案加载失败'
      } finally {
        this.loading = false
      }
    },
    toggleEdit() {
      if (this.isEdit) this.saveInfo()
      else this.isEdit = true
    },
    async saveInfo() {
      if (this.saving) return
      if (!this.formData.name.trim()) {
        uni.showToast({ title: '请填写姓名，未知健康资料可留空', icon: 'none' })
        return
      }
      this.saving = true
      try {
        const numberOrNull = value => value === '' || value == null ? null : Number(value)
        const age = numberOrNull(this.formData.age)
        const height = numberOrNull(this.formData.height)
        const weight = numberOrNull(this.formData.weight)
        const history = {}
        for (const [field, state] of [['allergy', 'allergy_status'], ['disease', 'disease_status'], ['familyHistory', 'family_history_status']]) {
          history[field] = this.formData[state] === 'none' ? '无' : this.formData[field]
        }
        const profile = await saveHealthProfile({
          ...this.formData, ...history,
          age: age ?? 0, height: height == null ? 0 : Math.trunc(height), weight: weight == null ? 0 : Math.trunc(weight),
          age_years: age, height_cm: height, weight_kg: weight
        })
        this.formData = profileForm(profile)
        this.isEdit = false
        uni.showToast({ title: '健康档案已保存', icon: 'success' })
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
.container { position: relative; min-height: 100vh; background: #F7F5EE; }
.container > app-header, .container > view { position: relative; z-index: 1; }
.custom-nav { position: fixed; top: 0; left: 0; right: 0; z-index: 999; background: rgba(247, 245, 238, 0.32); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); border-bottom: 1rpx solid rgba(15, 82, 75, 0.08); }
.status-bar { height: var(--status-bar-height); }
.nav-content { height: 100rpx; padding: 0 32rpx; display: flex; align-items: center; justify-content: space-between; position: relative; }
.nav-back { width: 60rpx; height: 60rpx; display: flex; align-items: center; justify-content: center; }
.nav-back-icon { font-size: 56rpx; color: #17231F; font-weight: 300; line-height: 1; }
.nav-title { position: absolute; left: 50%; transform: translateX(-50%); font-size: 36rpx; font-weight: 700; color: #17231F; }
.top-edit-btn { padding: 12rpx 24rpx; background: #E1F3ED; color: #0E9F8E; border-radius: 8rpx; font-size: 26rpx; font-weight: 600; border: 1rpx solid #BFE3D6; }
.page-content { padding: 24rpx 28rpx 80rpx; }

.summary-card { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16rpx; }.summary-item { padding: 28rpx 12rpx; text-align: center; border-radius: 18rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; }.summary-value { display: block; font-size: 32rpx; color: #0E9F8E; font-weight: 700; }.summary-label { display: block; margin-top: 10rpx; font-size: 22rpx; color: #71817A; }
.status-card { margin-top: 24rpx; padding: 32rpx; border-radius: 22rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 10rpx 24rpx rgba(31, 72, 55, 0.05); }
.status-title { display: block; font-size: 30rpx; color: #17231F; font-weight: 700; }.status-desc { display: block; margin-top: 10rpx; font-size: 24rpx; color: #71817A; line-height: 1.5; }.status-bar { height: 12rpx; margin-top: 20rpx; border-radius: 999rpx; background: #E8F1ED; overflow: hidden; }.status-fill { height: 100%; border-radius: 999rpx; background: #0E9F8E; }
.form-card { margin-top: 24rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; border-radius: 22rpx; padding: 32rpx; box-shadow: 0 10rpx 24rpx rgba(31, 72, 55, 0.05); }.form-item { display: flex; align-items: center; padding: 24rpx 0; border-bottom: 1rpx solid #E8F1ED; }.form-item:last-child { border-bottom: none; }.label { width: 180rpx; font-size: 26rpx; color: #71817A; }.input { flex: 1; font-size: 28rpx; color: #17231F; }.input[disabled] { color: #50605A; }
.required { color: #E58A3A; margin-left: 4rpx; }
.summary-item, .form-card { box-shadow: 0 12rpx 28rpx rgba(23, 63, 53, 0.05); }
</style>
