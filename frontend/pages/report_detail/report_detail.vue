<template>
  <view class="page-container watercolor-page page-records">
    <app-header title="电子报告" back action="删除" danger @back="goBack" @action="removeReport" />

    <view class="page-content">
      <view v-if="loading" class="state-card watercolor-card art-notice">正在加载报告…</view>
      <view v-else-if="loadError" class="state-card watercolor-card art-notice">
        <text>{{ loadError }}</text>
        <button @click="load">重试</button>
      </view>
      <template v-else-if="report">
        <view class="report-heading watercolor-card art-list">
          <view class="report-title-row">
            <view class="report-title-copy">
              <text class="report-title">{{ report.name }}</text>
              <text class="report-meta">{{ report.category }} · {{ report.reportTime || report.report_time }}</text>
            </view>
            <button class="download-button" :disabled="exporting || !report.items?.length" @click="downloadReport">{{ exporting ? '生成中…' : '下载 Excel' }}</button>
          </view>
          <text v-if="report.remark" class="report-remark">{{ report.remark }}</text>
        </view>

        <view class="section-card watercolor-card art-list">
          <view class="section-heading"><text class="section-title">识别结果</text><text class="result-count">{{ report.items?.length || 0 }} 项</text></view>
          <scroll-view v-if="report.items && report.items.length" class="table-scroll" scroll-x="true" show-scrollbar="false">
            <view class="report-table">
              <view class="table-row table-head">
                <text class="table-cell item-name">识别项目</text>
                <text class="table-cell item-value">识别结果</text>
                <text class="table-cell item-unit">单位</text>
                <text class="table-cell item-reference">参考范围</text>
                <text class="table-cell item-status">状态</text>
              </view>
              <view v-for="(item, index) in report.items" :key="item.id || item.label + index" class="table-row">
                <text class="table-cell item-name">{{ item.label }}</text>
                <text class="table-cell item-value">{{ item.value || '未识别' }}</text>
                <text class="table-cell item-unit">{{ item.unit || '—' }}</text>
                <text class="table-cell item-reference">{{ item.reference || '未标注' }}</text>
                <text class="table-cell item-status" :class="{ warning: item.status === 'warning' }">{{ item.status === 'warning' ? '待核对' : item.status === 'normal' ? '已核对' : '待确认' }}</text>
              </view>
            </view>
          </scroll-view>
          <text v-else class="empty-copy">这份报告没有结构化识别结果，请查看原始附件或重新识别。</text>
        </view>

        <view v-if="images.length" class="section-card watercolor-card art-list">
          <text class="section-title">报告原图</text>
          <view class="attachment-grid">
            <image v-for="(image, index) in images" :key="image.url || index" class="report-image" :src="image.localPath || image.url" mode="aspectFill" @click="previewImage(index)" />
          </view>
        </view>

        <view v-if="files.length" class="section-card watercolor-card art-list">
          <text class="section-title">报告附件</text>
          <view v-for="(file, index) in files" :key="file.url || index" class="file-row" @click="openFile(file)">
            <text>{{ file.name || '报告附件' }}</text>
            <text class="file-action">打开</text>
          </view>
        </view>
      </template>
    </view>
  </view>
</template>

<script>
import { deleteReport, downloadPrivateFile, downloadReportExport, getReport } from '@/services/modules/health.service.js'

export default {
  data() { return { id: '', report: null, loading: false, exporting: false, loadError: '' } },
  computed: {
    images() { return this.report?.images || [] },
    files() { return this.report?.files || [] }
  },
  onLoad(options = {}) { this.id = options.id || '' },
  onShow() { if (this.id) this.load() },
  methods: {
    async load() {
      this.loading = true
      this.loadError = ''
      try {
        const report = await getReport(this.id)
        report.images = await Promise.all((report.images || []).map(async image => {
          try { return { ...image, localPath: await downloadPrivateFile(image.url) } }
          catch (_) { return { ...image, localPath: '' } }
        }))
        this.report = report
      } catch (error) { this.report = null; this.loadError = error?.message || '报告详情加载失败' }
      finally { this.loading = false }
    },
    async downloadReport() {
      if (this.exporting || !this.report?.items?.length) return
      this.exporting = true
      try {
        const tempFilePath = await downloadReportExport(this.id)
        const fileName = `${this.report.name || '健康报告'}.xlsx`
        // #ifdef H5
        if (typeof document !== 'undefined') {
          const link = document.createElement('a')
          link.href = tempFilePath
          link.download = fileName
          link.click()
          uni.showToast({ title: '报告已下载', icon: 'success' })
        }
        // #endif
        // #ifndef H5
        const saved = await new Promise((resolve, reject) => uni.saveFile({
          tempFilePath,
          success: resolve,
          fail: reject
        }))
        uni.openDocument({
          filePath: saved.savedFilePath,
          fileType: 'xlsx',
          showMenu: true,
          fail: () => uni.showToast({ title: '文件已保存，但当前设备无法预览 Excel', icon: 'none' })
        })
        // #endif
      } catch (error) {
        uni.showToast({ title: error?.message || '报告下载失败', icon: 'none' })
      } finally {
        this.exporting = false
      }
    },
    goBack() {
      const pages = typeof getCurrentPages === 'function' ? getCurrentPages() : []
      if (pages.length > 1) {
        uni.navigateBack({ delta: 1, fail: () => this.goToReportLibrary() })
      } else this.goToReportLibrary()
    },
    goToReportLibrary() {
      uni.redirectTo({ url: '/pages/report_library/report_library', fail: () => uni.switchTab({ url: '/pages/index/index' }) })
    },
    previewImage(index) {
      const urls = this.images.map(image => image.localPath || image.url).filter(Boolean)
      uni.previewImage({ urls, current: this.images[index]?.localPath || this.images[index]?.url })
    },
    async openFile(file) {
      try {
        const tempFilePath = await downloadPrivateFile(file.url)
        uni.openDocument({ filePath: tempFilePath, showMenu: true, fail: () => uni.showToast({ title: '当前环境不支持预览此文件', icon: 'none' }) })
      } catch (error) {
        uni.showToast({ title: error?.message || '附件下载失败', icon: 'none' })
      }
    },
    removeReport() {
      uni.showModal({ title: '删除报告', content: '删除后，关联的趋势记录也会一并移除。确定删除吗？', success: async result => {
        if (!result.confirm) return
        try {
          await deleteReport(this.id)
          uni.showToast({ title: '报告已删除', icon: 'success' })
          setTimeout(() => this.goToReportLibrary(), 300)
        } catch (error) { uni.showToast({ title: error?.message || '删除失败', icon: 'none' }) }
      } })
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
.nav-action { position: absolute; right: 28rpx; padding: 18rpx 12rpx; color: #B9473E; font-size: 25rpx; }
.page-content { padding: 20rpx 28rpx 48rpx; }
.report-heading, .section-card, .state-card { margin-bottom: 22rpx; padding: 28rpx; border-radius: 20rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; }
.report-title-row { display: flex; align-items: center; justify-content: space-between; gap: 16rpx; }
.report-title-copy { flex: 1; min-width: 0; }
.report-title { display: block; font-size: 34rpx; line-height: 1.4; color: #17231F; font-weight: 700; word-break: break-all; }
.report-meta, .report-remark, .empty-copy { display: block; margin-top: 12rpx; color: #71817A; font-size: 24rpx; line-height: 1.6; }
.download-button { flex-shrink: 0; margin: 0; padding: 0 18rpx; height: 68rpx; line-height: 68rpx; border-radius: 12rpx; background: #0E9F8E; color: #FFFFFF; font-size: 23rpx; }
.download-button[disabled] { opacity: .55; }
.section-heading { display: flex; align-items: center; justify-content: space-between; }
.section-title { display: block; margin-bottom: 16rpx; font-size: 29rpx; font-weight: 700; color: #17231F; }
.result-count { margin-bottom: 16rpx; color: #71817A; font-size: 22rpx; }
.table-scroll { width: 100%; }
.report-table { min-width: 1050rpx; border: 1rpx solid #DDE7E1; border-radius: 12rpx; overflow: hidden; }
.table-row { display: flex; min-height: 76rpx; border-top: 1rpx solid #E8F1ED; }
.table-head { min-height: 70rpx; border-top: 0; background: #EAF6F1; }
.table-cell { display: flex; flex-shrink: 0; align-items: center; min-width: 0; padding: 16rpx 14rpx; box-sizing: border-box; color: #42524C; font-size: 22rpx; line-height: 1.45; word-break: break-word; border-right: 1rpx solid #E8F1ED; }
.item-name { width: 260rpx; }
.item-value { width: 190rpx; }
.item-unit { width: 130rpx; }
.item-reference { width: 280rpx; }
.item-status { width: 140rpx; }
.table-cell:last-child { border-right: 0; }
.table-head .table-cell { color: #0E7F72; font-weight: 700; }
.item-value { justify-content: flex-end; color: #17231F; font-weight: 600; }
.item-status { justify-content: center; color: #71817A; }
.item-status.warning { color: #B96B25; font-weight: 700; }
.attachment-grid { display: flex; flex-wrap: wrap; gap: 14rpx; }
.report-image { width: 200rpx; height: 200rpx; border-radius: 12rpx; background: #F4F7F5; }
.file-row { display: flex; justify-content: space-between; padding: 20rpx 0; border-top: 1rpx solid #E8F1ED; color: #42524C; font-size: 24rpx; }
.file-action { color: #0E7F72; }
.state-card { color: #71817A; text-align: center; }
.report-heading, .section-card, .state-card { border-radius: 22rpx; box-shadow: 0 12rpx 28rpx rgba(23, 63, 53, 0.05); }
</style>
