<template>
  <view class="page-container glass-tab watercolor-page page-mine">
    <app-header title="我的" />
    
    <view class="page-content">
      <view class="profile-hero watercolor-card art-entry art-dark">
        <view class="hero-topline"><text class="hero-kicker">HEALTH SPACE</text><text class="hero-status">{{ auth.isLoggedIn ? '资料已同步' : '访客模式' }}</text></view>
        <view class="hero-main">
          <view class="avatar-wrap"><image class="avatar-img" src="/static/icons/dashboard/person.png" mode="aspectFit" /></view>
          <view class="user-info"><text class="user-name">{{ (auth.user && auth.user.nickname) || '尚未登录' }}</text><text class="user-desc">{{ auth.isLoggedIn ? '你的健康资料都在这里' : '登录后查看你的健康资料' }}</text></view>
          <view v-if="auth.isLoggedIn" class="auth-action" @click="signOut">退出</view>
          <view class="profile-mark"><ProgressRing :value="profileCompletion" theme="dark" /></view>
        </view>
        <view v-if="auth.isLoggedIn" class="member-row">
          <scroll-view v-if="members.length" class="member-scroll" scroll-x :show-scrollbar="false">
            <view class="member-options">
              <button v-for="member in members" :key="member.id" class="member-chip" :class="{ selected: member.id === selectedMemberId || (!selectedMemberId && member.is_self) }" :disabled="switchingMember" @click="chooseMember(member)">{{ member.is_self ? '本人' : member.display_name }}</button>
            </view>
          </scroll-view>
          <button class="member-chip member-manage" :disabled="switchingMember" @click="goFamily"><image class="member-icon" src="/static/icons/dashboard/family.png" mode="aspectFit" /><text>{{ members.length ? '切换' : '家庭档案' }}</text></button>
          <text v-if="memberError" class="member-error">{{ memberError }}</text>
        </view>
        <view class="hero-bottom"><text>健康档案完整度</text><text>{{ summaryLoading ? '正在加载账户资料…' : summaryError || (profileCompletion ? '仅按已填写项目计算' : '补充资料以完善档案') }}</text></view>
        <view class="progress-track"><view class="progress-value" :style="{ width: `${profileCompletion}%` }"></view></view>
      </view>

      <view v-if="!auth.isLoggedIn" class="login-actions">
        <button class="login-button" :disabled="loggingIn" @click="signInWithWechat">微信登录</button>
        <button v-if="isDevelopment" class="test-login-button" :disabled="loggingIn" @click="signInWithTestAccount">登录测试账号</button>
      </view>

      <view class="stats-strip watercolor-card art-metric">
        <view class="stat-item"><text class="stat-value">{{ summaryLoading ? '—' : summaryError ? '—' : reportCount }}</text><text class="stat-label">报告入库</text></view>
        <view class="stat-divider"></view>
        <view class="stat-item"><text class="stat-value">{{ summaryLoading ? '—' : summaryError ? '—' : medicineCount }}</text><text class="stat-label">药品管理</text></view>
        <view class="stat-divider"></view>
        <view class="stat-item"><text class="stat-value warning">{{ summaryLoading ? '—' : summaryError ? '—' : riskCount }}</text><text class="stat-label">药箱提醒</text></view>
      </view>

      <view class="completion-row watercolor-card art-notice" @click="goHealthInfo"><view class="completion-icon"><image src="/static/icons/dashboard/shield.png" mode="aspectFit" /></view><view class="completion-copy"><text class="completion-title">完善个人健康信息</text><text class="completion-desc">补全过敏史和家族史，减少用药风险</text></view><view class="completion-action"><text>去完善</text><image class="arrow" src="/static/icons/dashboard/chevron.png" mode="aspectFit" /></view></view>

      <view class="shortcut-grid">
        <view class="shortcut-card shortcut-report watercolor-card art-entry" @click="goOcrScan"><view class="shortcut-icon-wrap"><image class="shortcut-icon" src="/static/icons/dashboard/scan.png" mode="aspectFit" /></view><text class="shortcut-title">档案识别</text><text class="shortcut-desc">报告与指标</text></view>
        <view class="shortcut-card shortcut-medicine watercolor-card art-amber" @click="goMedicineForm"><view class="shortcut-icon-wrap"><image class="shortcut-icon" src="/static/icons/dashboard/capsule.png" mode="aspectFit" /></view><text class="shortcut-title">药品录入</text><text class="shortcut-desc">管理药箱</text></view>
        <view class="shortcut-card shortcut-ai watercolor-card art-metric" @click="goAiChat"><view class="shortcut-icon-wrap"><image class="shortcut-icon" src="/static/icons/dashboard/chat.png" mode="aspectFit" /></view><text class="shortcut-title">AI 问答</text><text class="shortcut-desc">获得健康建议</text></view>
      </view>

      <view class="menu-list watercolor-card art-list">
        <view class="menu-item" v-for="item in menus" :key="item.title" @click="handleMenu(item)">
          <view class="menu-icon-wrap" :class="item.theme"><image class="menu-icon" :src="item.icon" mode="aspectFit" /></view>
          <view class="menu-body"><text class="menu-title">{{ item.title }}</text><text class="menu-desc">{{ item.desc }}</text></view>
          <image class="arrow" src="/static/icons/dashboard/chevron.png" mode="aspectFit" />
        </view>
      </view>

      <FloatingAction />
    </view>
  </view>
</template>

<script>
import FloatingAction from '@/components/FloatingAction/FloatingAction.vue'
import ProgressRing from '@/components/ProgressRing.vue'
import { smoothNavigateTo } from '@/utils/router.js'
import { IS_DEVELOPMENT } from '@/config/api.config.js'
import { fetchCurrentUser, loginWithTestAccount, loginWithWechat, logout } from '@/services/modules/auth.service.js'
import { getActiveMemberId, getAuthSessionRevision, getUserState, selectHealthMember, subscribeUser } from '@/store/user.js'
import { getHealthProfile, getReports } from '@/services/modules/health.service.js'
import { getCabinetOverview } from '@/services/modules/cabinet.service.js'
import { getFamilyMembers } from '@/services/modules/member.service.js'

const familyRoute = '/pages-sub/family_members/family_members'

export default {
  components: { FloatingAction, ProgressRing },
  data() {
    return {
      auth: getUserState(),
      isDevelopment: IS_DEVELOPMENT,
      loggingIn: false,
      summaryLoading: false,
      summaryError: '',
      profile: {},
      reportCount: 0,
      medicineCount: 0,
      riskCount: 0,
      members: [],
      selectedMemberId: '',
      memberError: '',
      switchingMember: false,
      menus: [
        { title: '家庭档案管理', desc: '切换与管理家人健康资料', icon: '/static/icons/dashboard/family.png', theme: 'green', route: familyRoute },
        { title: '个人健康信息', desc: '身高体重、病史、过敏史与 AI 个性化依据', icon: '/static/icons/dashboard/kit.png', theme: 'green', route: '/pages-sub/health_info/health_info' },
        { title: '拍照上传', desc: '用手机拍摄并上传健康资料', icon: '/static/icons/dashboard/camera.png', theme: 'blue', route: '/pages/scan_upload/scan_upload' },
      ]
    }
  },
  computed: {
    profileCompletion() {
      const keys = ['name', 'age', 'height', 'weight', 'allergy', 'disease', 'familyHistory']
      return Math.round(keys.filter(key => this.profile[key] !== '' && this.profile[key] !== 0 && this.profile[key] != null).length * 100 / keys.length)
    }
  },
  onShow() {
    this.unsubscribeUser = subscribeUser((auth) => {
      const changed = this.auth.isLoggedIn !== auth.isLoggedIn || this.auth.user?.id !== auth.user?.id
      this.auth = auth
      if (changed) this.refreshMemberView()
    })
    if (this.auth.isLoggedIn) {
      fetchCurrentUser().catch(() => {})
    }
    this.refreshMemberView()
  },
  onHide() {
    if (this.unsubscribeUser) this.unsubscribeUser()
    this.unsubscribeUser = null
  },
  onUnload() {
    if (this.unsubscribeUser) this.unsubscribeUser()
    this.unsubscribeUser = null
  },
  methods: {
    refreshMemberView() {
      this.members = []
      this.memberError = ''
      this.selectedMemberId = getActiveMemberId()
      this.summaryLoading = false
      this.summaryError = ''
      this.profile = {}
      this.reportCount = 0
      this.medicineCount = 0
      this.riskCount = 0
      if (this.auth.isLoggedIn) {
        this.loadMembers()
        this.loadSummary()
      }
    },
    async loadMembers() {
      const revision = getAuthSessionRevision()
      try {
        const members = await getFamilyMembers()
        if (revision === getAuthSessionRevision()) this.members = members
      } catch (error) {
        if (revision === getAuthSessionRevision()) this.memberError = error?.message || '家庭档案加载失败'
      }
    },
    chooseMember(member) {
      if (this.switchingMember || !this.auth.isLoggedIn) return
      const previous = getActiveMemberId()
      if (previous === member.id || (!previous && member.is_self)) return
      const revision = getAuthSessionRevision()
      selectHealthMember(member.id)
      this.switchingMember = true
      uni.reLaunch({ url: '/pages/index/index', fail: () => {
        if (revision === getAuthSessionRevision() && getActiveMemberId() === member.id) selectHealthMember(previous)
        this.switchingMember = false
        this.memberError = '页面切换失败，未更改当前档案，请重试'
      } })
    },
    async loadSummary() {
      const revision = getAuthSessionRevision()
      const memberId = getActiveMemberId()
      const isCurrent = () => revision === getAuthSessionRevision() && memberId === getActiveMemberId()
      this.summaryLoading = true
      this.summaryError = ''
      try {
        const [profile, reports, cabinet] = await Promise.all([getHealthProfile(), getReports(), getCabinetOverview()])
        if (!isCurrent()) return
        this.profile = profile || {}
        this.reportCount = Array.isArray(reports) ? reports.length : 0
        this.medicineCount = cabinet?.stats?.batches || 0
        this.riskCount = Array.isArray(cabinet?.reminders) ? cabinet.reminders.length : 0
      } catch (_) {
        if (!isCurrent()) return
        this.profile = {}
        this.reportCount = 0
        this.medicineCount = 0
        this.riskCount = 0
        this.summaryError = '资料暂时不可用'
      } finally {
        if (isCurrent()) this.summaryLoading = false
      }
    },
    async signIn(login) {
      if (this.loggingIn) return
      this.loggingIn = true
      try {
        await login()
        uni.showToast({ title: '登录成功', icon: 'success' })
      } catch (error) {
        uni.showToast({ title: error.message || '登录失败', icon: 'none' })
      } finally {
        this.loggingIn = false
      }
    },
    signInWithWechat() { this.signIn(loginWithWechat) },
    signInWithTestAccount() { this.signIn(loginWithTestAccount) },
    async signOut() {
      try {
        await logout()
      } catch (error) {
        uni.showToast({ title: error.message || '退出失败', icon: 'none' })
      }
    },
    goHealthInfo() { smoothNavigateTo('/pages-sub/health_info/health_info') },
    goFamily() { smoothNavigateTo(familyRoute) },
    goOcrScan() { smoothNavigateTo('/pages-sub/ocr_scan/ocr_scan') },
    goMedicineForm() { smoothNavigateTo('/pages-sub/ocr_scan/ocr_scan?mode=medicine') },
    goAiChat() { smoothNavigateTo('/pages-sub/ai_chat/ai_chat') },
    handleMenu(item) {
      if (item.route) smoothNavigateTo(item.route)
    }
  }
}
</script>

<style scoped>
.login-actions { display: flex; gap: 16rpx; margin: 20rpx 0; }
.login-button, .test-login-button { flex: 1; margin: 0; border-radius: 18rpx; font-size: 28rpx; }
.login-button { color: #fff; background: #0E9F8E; }
.test-login-button { color: #173F35; background: #E3F2EB; }
.auth-action { margin-left: auto; padding: 12rpx; font-size: 24rpx; color: #E8FFFA; }
.page-container { min-height: 100vh; }
.custom-nav { position: fixed; top: 0; left: 0; right: 0; z-index: 999; background: rgba(244, 247, 245, 0.92); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); border-bottom: 1rpx solid #DDE7E1; }
.status-bar { height: var(--status-bar-height); }
.nav-content { height: 100rpx; padding: 0 32rpx; display: flex; align-items: center; justify-content: center; position: relative; }
.nav-title { position: absolute; left: 50%; transform: translateX(-50%); font-size: 36rpx; font-weight: 700; color: #17231F; }
.nav-actions { display: flex; gap: 20rpx; align-items: center; }
.nav-icon { width: 68rpx; height: 68rpx; border-radius: 50%; background: rgba(56, 189, 248, 0.12); display: flex; align-items: center; justify-content: center; font-size: 32rpx; border: 1rpx solid rgba(56, 189, 248, 0.2); }
.page-content { padding: 28rpx; padding-top: 20rpx; padding-bottom: 170rpx; }
.profile-hero { padding: 32rpx; border-radius: 28rpx; color: #F8FFFC; background: linear-gradient(130deg, #0F524B, #117A6D 74%, #14A08E); box-shadow: 0 18rpx 36rpx rgba(15, 82, 75, 0.22); }.hero-topline, .hero-bottom { display: flex; align-items: center; justify-content: space-between; }.hero-kicker { color: #96D8BF; font-size: 21rpx; letter-spacing: 3rpx; font-weight: 700; }.hero-status { padding: 8rpx 14rpx; border-radius: 999rpx; background: rgba(224, 255, 239, 0.13); color: #C1F0DC; font-size: 21rpx; }.hero-main { display: flex; align-items: center; gap: 22rpx; margin-top: 40rpx; }.avatar-wrap { width: 112rpx; height: 112rpx; border-radius: 50%; background: #E1F3ED; display: flex; align-items: center; justify-content: center; flex-shrink: 0; border: 5rpx solid rgba(255, 255, 255, 0.24); }.avatar-img { width: 68rpx; height: 68rpx; }.user-info { flex: 1; }.user-name { display: block; font-size: 42rpx; font-weight: 700; }.user-desc { display: block; margin-top: 10rpx; font-size: 24rpx; color: #B4D4C8; }.profile-mark { width: 94rpx; height: 94rpx; display: flex; align-items: baseline; justify-content: center; color: #F4C86A; border: 2rpx solid rgba(244, 200, 106, 0.65); border-radius: 50%; }.profile-mark text:first-child { font-size: 34rpx; font-weight: 700; }.profile-mark text:last-child { font-size: 20rpx; }.hero-bottom { margin-top: 36rpx; color: #D7E9E2; font-size: 23rpx; }.hero-bottom text:last-child { color: #9BCBB9; }.progress-track { height: 10rpx; margin-top: 16rpx; border-radius: 999rpx; background: rgba(255, 255, 255, 0.14); overflow: hidden; }.progress-value { height: 100%; border-radius: inherit; background: #F4C86A; transition: width .2s ease; }
.stats-strip { display: flex; align-items: center; justify-content: space-around; margin: 22rpx 0 38rpx; padding: 24rpx 12rpx; border-radius: 20rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 8rpx 20rpx rgba(31, 72, 55, 0.04); }.stat-item { flex: 1; text-align: center; }.stat-value { display: block; font-size: 38rpx; color: #0E9F8E; font-weight: 700; }.stat-value.warning { color: #C97931; }.stat-label { display: block; margin-top: 8rpx; font-size: 22rpx; color: #71817A; }.stat-divider { width: 1rpx; height: 48rpx; background: #E4ECE8; }
.section-heading { display: flex; align-items: end; justify-content: space-between; margin: 0 4rpx 18rpx; }.section-eyebrow { display: block; color: #0E9F8E; font-size: 19rpx; letter-spacing: 2rpx; font-weight: 700; }.section-title { display: block; margin-top: 6rpx; color: #17231F; font-size: 32rpx; font-weight: 700; }.section-caption { color: #9AA9A3; font-size: 23rpx; }.shortcut-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14rpx; }.shortcut-card { min-height: 196rpx; padding: 22rpx 12rpx; border-radius: 20rpx; text-align: center; border: 1rpx solid transparent; }.shortcut-report { background: #EAF7F2; border-color: #CDEBDD; }.shortcut-medicine { background: #FFF4DF; border-color: #F4DEB5; }.shortcut-ai { background: #EFF0FB; border-color: #DCDCF2; }.shortcut-icon-wrap { width: 64rpx; height: 64rpx; margin: 0 auto 16rpx; display: flex; align-items: center; justify-content: center; border-radius: 18rpx; background: rgba(255, 255, 255, 0.72); }.shortcut-icon { width: 38rpx; height: 38rpx; }.shortcut-title { display: block; color: #17231F; font-size: 26rpx; font-weight: 700; }.shortcut-desc { display: block; margin-top: 8rpx; color: #6F8078; font-size: 20rpx; }
.shortcut-card { position: relative; overflow: hidden; }
.completion-row { display: flex; align-items: center; gap: 18rpx; margin: 34rpx 0 40rpx; padding: 24rpx; border-radius: 20rpx; background: #FFF9ED; border: 1rpx solid #F2E0B6; }.completion-icon { width: 62rpx; height: 62rpx; display: flex; align-items: center; justify-content: center; border-radius: 16rpx; background: #F7D783; }.completion-icon image { width: 36rpx; height: 36rpx; }.completion-copy { flex: 1; min-width: 0; }.completion-title { display: block; color: #493B20; font-size: 27rpx; font-weight: 700; }.completion-desc { display: block; margin-top: 7rpx; color: #8D7B54; font-size: 21rpx; line-height: 1.4; }.completion-action { color: #A36C1F; font-size: 23rpx; font-weight: 700; }.completion-action text { margin-left: 5rpx; font-size: 32rpx; font-weight: 400; }
.menu-heading { margin-bottom: 18rpx; }.menu-list { border-radius: 22rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; overflow: hidden; box-shadow: 0 10rpx 24rpx rgba(31, 72, 55, 0.05); }.menu-item { display: flex; align-items: center; gap: 20rpx; padding: 24rpx; border-bottom: 1rpx solid #E8F1ED; }.menu-item:last-child { border-bottom: none; }
.menu-icon-wrap { width: 76rpx; height: 76rpx; border-radius: 16rpx; display: flex; align-items: center; justify-content: center; flex-shrink: 0; }.menu-icon-wrap.green { background: #E1F3ED; }.menu-icon-wrap.blue { background: #E8F3F6; }.menu-icon-wrap.purple { background: #F0ECFA; }.menu-icon-wrap.amber { background: #FFF0DF; }.menu-icon-wrap.gray { background: #EEF2F0; }.menu-icon { width: 40rpx; height: 40rpx; }.menu-emoji { font-size: 36rpx; }.menu-body { flex: 1; min-width: 0; }.menu-title { display: block; font-size: 30rpx; color: #17231F; font-weight: 700; }.menu-desc { display: block; margin-top: 10rpx; font-size: 24rpx; line-height: 1.5; color: #71817A; }.arrow { width: 24rpx; height: 24rpx; opacity: 0.5; }

.custom-nav { background: rgba(247, 248, 244, 0.94); border-color: #E6E8DF; }
.nav-title, .section-title, .menu-title { color: #173F35; }
.page-content { padding-left: 28rpx; padding-right: 28rpx; }
.profile-hero { background: linear-gradient(145deg, #173F35 0%, #28634F 100%); border-radius: 30rpx; box-shadow: 0 18rpx 38rpx rgba(23, 63, 53, 0.17); }
.hero-kicker { color: #A6D8C2; }
.hero-status { background: rgba(221, 250, 235, 0.14); color: #D1F0E0; }
.profile-mark { color: #8BE0CA; border-color: rgba(139, 224, 202, 0.65); }
.hero-bottom { color: #E4F1EB; }
.hero-bottom text:last-child { color: #B9D9CA; }
.progress-value { background: #65D1B7; }
.stats-strip, .menu-list { border-color: #EBECE6; box-shadow: 0 8rpx 22rpx rgba(24, 57, 47, 0.045); }
.stat-value { color: #1E7765; }
.section-eyebrow { color: #4EAA91; }
.shortcut-card { border-radius: 22rpx; }
.shortcut-report { background: #EAF5EF; border-color: #D7E9DE; }
.shortcut-medicine { background: #F8F2E5; border-color: #EEE4CD; }
.shortcut-ai { background: #EDF4F3; border-color: #DCEAE7; }
.completion-row { background: #F8F2E5; border-color: #EEE4CD; border-radius: 22rpx; }
.completion-icon { background: #F0D99F; }
.completion-title { color: #493B20; }
.completion-desc { color: #806F4C; }
.completion-action { color: #89611F; }
.menu-list { border-radius: 24rpx; }
.menu-item { border-color: #ECEDE7; }
.menu-icon-wrap.green { background: #E7F2EA; }
.menu-icon-wrap.blue { background: #EDF4F3; }
.menu-icon-wrap.purple { background: #F0EFF6; }
.page-content { padding: 16rpx 24rpx 150rpx; }
.page-content { padding-top: 20rpx; }
.profile-hero { padding: 24rpx 28rpx; background: linear-gradient(135deg, #19514A, #104940 62%, #27756A); }
.hero-topline { justify-content: flex-start; gap: 12rpx; flex-wrap: wrap; }
.hero-kicker { color: #E5F8F3; letter-spacing: 1.8rpx; }
.hero-status { padding: 6rpx 12rpx; }
.hero-main { gap: 14rpx; margin-top: 16rpx; }
.avatar-wrap { width: 104rpx; height: 104rpx; box-sizing: border-box; }
.user-info { min-width: 0; overflow-wrap: anywhere; }
.user-name { font-size: 38rpx; }
.user-desc { margin-top: 5rpx; font-size: 22rpx; }
.auth-action { flex-shrink: 0; padding: 10rpx 0; }
.profile-mark { display: block; flex: 0 0 138rpx; height: 138rpx; width: auto; border: 0; }
.member-row { display: flex; align-items: center; flex-wrap: wrap; gap: 8rpx; margin-top: 10rpx; }
.member-scroll { flex: 1; width: 0; min-width: 0; white-space: nowrap; }
.member-options { display: inline-flex; gap: 8rpx; }
.member-chip { max-width: 220rpx; margin: 0; padding: 0 16rpx; border-radius: 999rpx; background: #2C695F; color: #F4FFFD; font-size: 22rpx; line-height: 56rpx; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.member-chip.selected { background: #BAF3E6; color: #124A40; font-weight: 700; }
.member-manage { flex-shrink: 0; }
.member-error { flex: 0 0 100%; color: #FFEAC5; font-size: 21rpx; }
.hero-bottom { margin-top: 16rpx; gap: 12rpx; font-size: 22rpx; }
.hero-bottom text:last-child { text-align: right; }
.progress-value { background: #72E6CE; }
.stats-strip { margin: 16rpx 0 0; padding: 18rpx 12rpx; border-radius: 24rpx; }
.stat-value { color: #173F35; font-size: 42rpx; }
.stat-value.warning { color: #9A510B; }
.stat-label { margin-top: 4rpx; color: #42584F; }
.completion-row { margin: 16rpx 0; padding: 16rpx; gap: 12rpx; background: linear-gradient(105deg, #FBE2BC, #FFF1DA); }
.completion-title { font-size: 26rpx; }
.completion-desc { margin-top: 4rpx; }
.completion-action { flex-shrink: 0; padding: 9rpx 12rpx; border-radius: 999rpx; background: #F6D19A; color: #6D4210; font-size: 21rpx; }
.shortcut-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12rpx; }
.shortcut-card { min-height: 128rpx; padding: 14rpx 8rpx; box-sizing: border-box; }
.shortcut-report { background: #DBF1ED; }
.shortcut-medicine { background: #FAEED9; }
.shortcut-ai { background: #E3F0F8; }
.shortcut-icon-wrap { width: 54rpx; height: 54rpx; margin-bottom: 6rpx; }
.shortcut-desc { margin-top: 4rpx; color: #50645D; }
.menu-list { margin-top: 16rpx; }
.menu-item { padding: 16rpx 20rpx; }
.menu-icon-wrap { width: 62rpx; height: 62rpx; }
.menu-title { font-size: 28rpx; }
.menu-desc { margin-top: 4rpx; }
.member-manage, .completion-action { display: flex; align-items: center; justify-content: center; gap: 5rpx; }
.member-icon { width: 24rpx; height: 24rpx; flex-shrink: 0; }
.profile-hero {
  background: linear-gradient(125deg, #084A61, #086D82 68%, #117D90);
  box-shadow: 0 16rpx 32rpx rgba(12, 90, 116, .21);
}
.member-chip { background: rgba(230, 250, 255, .17); }
.member-chip.selected { background: #E7F8F9; color: #105D68; }
.member-manage { border: 1rpx dashed rgba(255, 255, 255, .52); }
.progress-value { background: linear-gradient(90deg, #E7A74B, #FFE0A2); }
.stats-strip, .menu-list, .completion-row, .shortcut-card {
  border: 1rpx solid var(--glass-edge);
  box-shadow: var(--glass-shadow);
}
.stats-strip, .menu-list { background: #FFFFFF; }
.stat-value { color: #0B766F; }
.stat-item:nth-of-type(3) .stat-value { color: #176A96; }
.stat-value.warning { color: var(--glass-coral); }
.completion-row { background: #FFF3DE; }
.shortcut-medicine { background: #FAEED9; }
.shortcut-report { background: var(--glass-mint); }
.shortcut-ai { background: var(--glass-blue); }
</style>
