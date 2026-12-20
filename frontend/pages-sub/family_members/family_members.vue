<template>
  <view class="page watercolor-page page-mine">
    <app-header title="家庭档案" back @back="goBack" />
    <view class="page-content">
    <text class="hint">一个账号管理多个成员，档案、报告和药箱分别保存。不支持跨账号共享。切换将返回首页，未保存的表单请先保存。</text>
    <view v-if="error" class="error">{{ error }}</view>
    <view v-for="member in members" :key="member.id" class="card watercolor-card art-list">
      <text>{{ member.display_name }} · {{ member.is_self ? '本人' : relationshipName(member.relationship) }}{{ selectedId === member.id || (!selectedId && member.is_self) ? '（当前）' : '' }}</text>
      <button size="mini" :disabled="busy" @click="choose(member)">切换</button>
      <button v-if="!member.is_self" size="mini" :disabled="busy" @click="archive(member)">归档</button>
    </view>
    <view class="card watercolor-card art-form">
      <text>新增成员</text>
      <input v-model="name" maxlength="64" placeholder="成员称呼，如妈妈、小明" :disabled="busy" />
      <picker :range="relationships" range-key="label" :value="relationshipIndex" @change="relationshipIndex = Number($event.detail.value)">
        <view class="relationship">关系：{{ relationships[relationshipIndex].label }}</view>
      </picker>
      <button :disabled="busy || !name.trim()" @click="create">新增档案</button>
    </view>
    <text class="hint">归档会停止访问和提醒，但保留原始记录，不会删除健康数据。出生日期可通过成员接口维护，未知时不猜填。</text>
    </view>
  </view>
</template>

<script>
import { getFamilyMembers, createFamilyMember, archiveFamilyMember } from '@/services/modules/member.service.js'
import { getActiveMemberId, selectHealthMember } from '@/store/user.js'
import { safeNavigateBack } from '@/utils/router.js'

export default {
  data() {
    return { members: [], selectedId: '', error: '', busy: false, name: '', relationshipIndex: 0,
      relationships: [{ value: 'child', label: '孩子' }, { value: 'parent', label: '父母' },
        { value: 'spouse', label: '配偶' }, { value: 'other', label: '其他' }] }
  },
  onShow() { this.load() },
  methods: {
    goBack() { safeNavigateBack('/pages/mine/mine') },
    relationshipName(value) { return this.relationships.find(item => item.value === value)?.label || '其他' },
    async load() {
      this.busy = true
      this.error = ''
      try {
        this.members = await getFamilyMembers()
        this.selectedId = getActiveMemberId()
      } catch (error) { this.error = error?.message || '家庭档案加载失败' }
      finally { this.busy = false }
    },
    choose(member) {
      if (this.busy) return
      const previous = getActiveMemberId()
      selectHealthMember(member.id)
      this.busy = true
      uni.reLaunch({ url: '/pages/index/index', fail: () => {
        selectHealthMember(previous)
        this.busy = false
        this.error = '页面切换失败，档案选择未改变，请重试'
      } })
    },
    async create() {
      if (this.busy || !this.name.trim()) return
      this.busy = true
      this.error = ''
      try {
        await createFamilyMember({ display_name: this.name.trim(), relationship: this.relationships[this.relationshipIndex].value })
        this.name = ''
        await this.load()
      } catch (error) { this.error = error?.message || '新增档案失败' }
      finally { this.busy = false }
    },
    archive(member) {
      if (this.busy) return
      if (member.id === getActiveMemberId()) { this.error = '请先切换到其他成员，再归档此档案'; return }
      uni.showModal({ title: '归档成员', content: '保留全部原始数据，停止该档案的访问和提醒。是否继续？',
        success: async result => {
          if (!result.confirm) return
          this.busy = true
          this.error = ''
          try { await archiveFamilyMember(member.id); await this.load() }
          catch (error) { this.error = error?.message || '归档失败' }
          finally { this.busy = false }
        } })
    }
  }
}
</script>

<style scoped>
.page { position: relative; background: #F7F5EE; min-height: 100vh; color: #17231F; }
.page-content { padding: 24rpx 32rpx 48rpx; }
.hint { display: block; color: #71817A; font-size: 25rpx; line-height: 1.7; margin-bottom: 24rpx; }
.card { background: rgba(255, 255, 255, 0.88); border: 1rpx solid rgba(255, 255, 255, 0.9); border-radius: 24rpx; padding: 28rpx; margin-bottom: 22rpx; box-shadow: 0 10rpx 24rpx rgba(31, 72, 55, 0.07); }
.card text { display: block; margin-bottom: 16rpx; }
.card button { margin: 12rpx 12rpx 0 0; }
.card input, .relationship { padding: 20rpx 0; }
.error { padding: 20rpx; color: #B33A3A; }
</style>
