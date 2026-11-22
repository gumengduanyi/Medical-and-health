<template>
  <view class="page-container">
    <view class="custom-nav">
      <view class="status-bar"></view>
      <view class="nav-content">
        <view class="nav-back" @click="goBack"><text class="nav-back-icon">‹</text></view>
        <text class="nav-title">{{ medicineId ? '编辑药品' : batchOf ? '新建药品批次' : '药品录入' }}</text>
        <view class="nav-placeholder"></view>
      </view>
    </view>

    <view class="page-content">
    <view class="form-card">
      <text class="card-title">拍照识别或直接填写</text>
      <text class="batch-note">识别药名后自动按当前药名、规格和厂家查询说明书；三项均匹配且个人用药用法未填写时显示参考用法。请核对药盒，缺失身份项、个人医嘱、库存及有效期仍手动填写。</text>
      <button class="scan-btn" :disabled="isSubmitting" @click="scanMedicineImage">拍摄／选择药品图片</button>
      <view v-if="scanImagePath" class="scan-preview" @click="previewScanImage"><image class="scan-preview-image" :src="scanImagePath" mode="aspectFill" /><text>已选择图片，点击预览</text></view>
      <text v-if="scanMessage" class="form-message">{{ scanMessage }}</text>
      <text v-if="scanConfidence !== null" class="form-message">OCR 置信度：{{ Math.round(scanConfidence) }}%</text>
      <ocr-region-candidates :regions="localRecognition" />
    </view>

    <view class="form-card leaflet-card">
      <text class="card-title">说明书资料（可选）</text>
      <text class="batch-note">OCR 后自动查找并读取经域名筛选的企业或监管来源，核验身份后显示参考用法，不写入个人医嘱或服药计划。下方章节编辑与草稿保存需另行操作，审核通过前不会进入 AI 知识库；说明书用法用量不等于个人医嘱。</text>
      <button class="leaflet-lookup" :disabled="leafletLoading || !medicine.name.trim()" @click="findLeaflet">{{ leafletLoading ? '查找中…' : '查找说明书来源' }}</button>
      <view v-if="leafletSourceLinks.length" class="leaflet-options">
        <text class="batch-note">以下为域名筛选后的来源。可读取页面/PDF并生成简短摘要供核对；不会显示或保存整段原文。</text>
        <view v-for="link in leafletSourceLinks" :key="link.url" class="leaflet-option">
          <text class="leaflet-link-title">{{ link.title || '说明书来源候选' }}</text>
          <text selectable class="leaflet-link-url">{{ link.url }}</text>
          <view class="leaflet-link-actions">
            <text class="leaflet-link-action" @click="openLeafletSource(link.url)">复制链接</text>
            <text class="leaflet-link-action" @click="previewLeafletSource(link)">{{ leafletSourceLoading ? '读取中…' : '读取并预览摘要' }}</text>
          </view>
        </view>
      </view>
      <view v-if="leafletSourcePreview" class="leaflet-preview">
        <text class="leaflet-preview-title">来源摘要预览 · {{ identityStatusLabel }}</text>
        <text class="batch-note">{{ leafletSourcePreview.message }} 摘要为 AI 转述，不是原文；确认后只保存为待审核草稿。</text>
        <text selectable class="leaflet-link-url">来源：{{ leafletSourcePreview.sourceUrl }}</text>
        <text v-if="leafletSourcePreview.conflictingFields.length" class="error-message">身份冲突：{{ leafletSourcePreview.conflictingFields.join('、') }}</text>
        <text v-if="leafletSourcePreview.missingFields.length" class="batch-note">页面未找到：{{ leafletSourcePreview.missingFields.join('、') }}，请人工核对。</text>
        <button class="leaflet-confirm" :disabled="leafletSourceConfirming || !canConfirmLeafletSource || leafletDraftSaved" @click="confirmLeafletSourceDraft">{{ leafletSourceConfirming ? '保存中…' : leafletDraftSaved ? '已保存到待审核队列' : '核对摘要并保存为待审核草稿' }}</button>
        <text v-if="!leafletDraftSaved" class="leaflet-link-action discard-summary" @click="discardLeafletSourcePreview">放弃摘要，改为手动填写</text>
      </view>
      <text v-if="leafletError" class="form-message error-message">{{ leafletError }}</text>
      <view v-for="sectionName in leafletSectionNames" :key="sectionName" class="form-item leaflet-item">
        <text class="label">{{ sectionName }}{{ leafletSourcePreview && leafletSections[sectionName] ? '（AI摘要，可编辑）' : '' }}</text>
        <textarea v-model="leafletSections[sectionName]" class="leaflet-textarea" :disabled="Boolean(leafletSourcePreview && leafletDraftSaved)" maxlength="2000" auto-height :placeholder="'核对后手动填写或编辑摘要：' + sectionName" />
      </view>
    </view>

    <view v-if="loading || loadError" class="ai-card">{{ loadError || '正在加载…' }}<button v-if="loadError" @click="loadMedicine">重试</button></view>
    <view v-if="!loading && !loadError" class="form-card">
      <text class="card-title">{{ batchOf ? '新建批次信息' : '基础信息' }}</text>
      <text v-if="batchOf" class="batch-note">这是一个独立新批次，不会给当前批次补货。请填写与药品身份一致的名称、规格、厂家和批准文号，再填写本批次库存、有效期和批号。</text>
      <view class="form-item"><text class="label">药品名称</text><input v-model="medicine.name" placeholder="如：阿司匹林肠溶片" /></view>
      <view class="form-item"><text class="label">个人用药用法（按医嘱）</text><input v-model="medicine.dose" placeholder="如：0.1g × 1片，饭后" /></view>
      <leaflet-usage-fallback :personal-dose="medicine.dose" :usage="leafletUsageFallback" :loading="leafletUsageLoading" :error="leafletUsageError" @retry="lookupLeafletUsage" />
      <view class="form-item"><text class="label">库存数量（非百分比）</text><input v-model="medicine.stock" type="number" placeholder="清点实际数量，如：20" /></view>
      <view class="form-item"><text class="label">库存单位</text><input v-model="medicine.stock_unit" placeholder="如：片、瓶、袋；同一记录保持同一单位" /></view>
      <view class="form-item"><text class="label">规格</text><input v-model="medicine.specification" placeholder="按包装填写" /></view>
      <view class="form-item"><text class="label">生产厂家</text><input v-model="medicine.manufacturer" placeholder="按包装填写" /></view>
      <view class="form-item"><text class="label">批准文号</text><input v-model="medicine.approval_number" placeholder="按包装填写" /></view>
      <view class="form-item"><text class="label">批号</text><input v-model="medicine.batch_number" placeholder="按包装填写，不同有效期分批记录" /></view>
      <view class="form-item"><text class="label">低库存阈值（当前库存单位）</text><input v-model="medicine.low_stock_threshold" type="number" /></view>
      <view class="form-item"><text class="label">提前多少天提醒临期</text><input v-model="medicine.expiry_days" type="number" /></view>
      <view class="form-item"><text class="label">有效期</text><input v-model="medicine.expire" placeholder="如：2027-12-10" /></view>
    </view>

    <view class="ai-card">
      <text class="ai-title">库存与日期核查</text>
      <text class="ai-desc">保存表示已清点数量和单位。旧百分比不能换算为数量，必须重新填写。仅核查库存、有效期和身份资料，不执行过敏、禁忌或相互作用医学评估。</text>
      <view class="risk-tags">
        <text class="risk-tag">低库存提醒</text>
        <text class="risk-tag">有效期提醒</text>
        <text class="risk-tag">身份资料核对</text>
      </view>
    </view>

    <button class="save-btn" :disabled="isSubmitting || leafletLoading || loading || !!loadError" @click="saveMedicine">{{ isSubmitting ? '保存中…' : '核对并保存药品' }}</button>
    </view>
  </view>
</template>

<script>
import { createMedicine, getMedicine, updateMedicine, createMedicineBatch } from '@/services/modules/medicine.service.js'
import { discoverLeaflet, previewLeafletSource as previewLeafletSourceApi, confirmLeafletSource, saveLeafletDraft } from '@/services/modules/leaflet.service.js'
import { safeNavigateBack, smoothNavigateTo } from '@/utils/router.js'
import OcrRegionCandidates from '@/components/OcrRegionCandidates.vue'
import LeafletUsageFallback from '@/components/LeafletUsageFallback.vue'
import leafletUsage from '@/mixins/leafletUsage.js'

export default {
  components: { OcrRegionCandidates, LeafletUsageFallback },
  mixins: [leafletUsage],
  onLoad(options) {
    this.medicineId = options.id || ''
    this.batchOf = options.batchOf || ''
    if (this.medicineId) this.loadMedicine()
    else if (this.batchOf) this.loadBatchSource()
  },
  onShow() { this.applyOcrResult() },
  computed: {
    identityStatusLabel() {
      const labels = { verified: '药名匹配', partial: '部分身份信息未识别', conflict: '身份冲突', unverified: '身份未验证' }
      return labels[this.leafletSourcePreview?.identityStatus] || '待核对'
    },
    canConfirmLeafletSource() {
      return Boolean(this.leafletSourcePreview
        && ['verified', 'partial'].includes(this.leafletSourcePreview.identityStatus)
        && Object.values(this.leafletSections).some(value => String(value || '').trim()))
    }
  },
  data() {
    return {
      medicineId: '', batchOf: '', loading: false, loadError: '', isSubmitting: false,
      scanMessage: '', scanConfidence: null, scanImagePath: '',
      localRecognition: [],
      leafletLoading: false, leafletError: '', leafletSourceLinks: [], leafletSourcePreview: null,
      leafletSourceLoading: false, leafletSourceConfirming: false, leafletDraftSaved: false,
      leafletSectionNames: ['作用功效', '用法用量', '禁忌'],
      leafletSections: { 作用功效: '', 用法用量: '', 禁忌: '' },
      medicine: { name: '', dose: '', stock: '', stock_unit: '', expire: '', specification: '', manufacturer: '', approval_number: '', batch_number: '', low_stock_threshold: 3, expiry_days: 30 }
    }
  },
  methods: {
    scanMedicineImage() {
      if (this.isSubmitting) return
      smoothNavigateTo('/pages-sub/ocr_scan/medicine_ocr')
    },
    applyOcrResult() {
      const result = uni.getStorageSync('medicine_ocr_result')
      if (!result) return
      this.resetLeafletUsage()
      uni.removeStorageSync('medicine_ocr_result')
      this.scanImagePath = result.imagePath || ''
      this.scanConfidence = Number(result.confidence) || 0
      this.localRecognition = Array.isArray(result.localRecognition) ? result.localRecognition.slice(0, 3) : []
      if (result.reviewReason === 'multiple_medicine_names' || result.fields?.some(field => field.reviewReason === 'multiple_medicine_names')) {
        this.scanMessage = '检测到多个药品名称，未填入字段；请只拍摄一件药品并重新识别。'
        return
      }
      const values = {}
      const labelMap = {
        name: ['药品名称', '通用名称', '商品名称'],
        specification: ['规格'],
        manufacturer: ['生产企业', '生产厂家', '制造商', '委托生产企业']
      }
      for (const [key, labels] of Object.entries(labelMap)) {
        values[key] = result.fields?.find(field => labels.includes(field.label))?.value || ''
        if (values[key] && !String(this.medicine[key] || '').trim()) this.medicine[key] = values[key]
      }
      this.medicine.imagePath = result.storedFile || this.medicine.imagePath || ''
      this.medicine.ocrOutputDir = result.outputDir || this.medicine.ocrOutputDir || ''
      this.scanMessage = values.name ? '身份候选已填入空白项，正在自动查询说明书；请核对药盒信息。'
        : '未能可靠提取药名，请单独拍摄药盒正面或手动填写。'
      if (values.name) return this.lookupLeafletUsage()
    },
    previewScanImage() {
      if (this.scanImagePath) uni.previewImage({ urls: [this.scanImagePath], current: this.scanImagePath })
    },
    async findLeaflet() {
      const genericName = this.medicine.name.trim()
      if (!genericName || this.leafletLoading) return
      this.resetLeafletUsage()
      this.leafletLoading = true
      this.leafletError = ''
      this.leafletSourceLinks = []
      const lookupIdentity = {
        generic_name: genericName,
        manufacturer: (this.medicine.manufacturer || '').trim(),
        specification: (this.medicine.specification || '').trim(),
        approval_number: (this.medicine.approval_number || '').trim()
      }
      try {
        const result = await discoverLeaflet(lookupIdentity)
        this.leafletSourceLinks = Array.isArray(result.source_links) ? result.source_links : []
        if (!this.leafletSourceLinks.length) this.leafletError = '没有找到符合域名筛选的说明书来源链接；可核对药名和规格，或手动填写。'
      } catch (error) {
        this.leafletError = error?.message || '查找说明书失败，可在下方手动填写。'
      } finally {
        this.leafletLoading = false
      }
    },
    openLeafletSource(url) {
      if (!url) return
      uni.setClipboardData({
        data: url,
        success: () => uni.showToast({ title: '来源链接已复制，请打开核对', icon: 'none' })
      })
    },
    async previewLeafletSource(link) {
      if (!link?.url || this.leafletSourceLoading) return
      this.leafletSourceLoading = true
      this.leafletError = ''
      this.leafletSourcePreview = null
      this.leafletDraftSaved = false
      try {
        const preview = await previewLeafletSourceApi({
          genericName: this.medicine.name.trim(),
          sourceUrl: link.url,
          brandName: this.medicine.name.trim(),
          dosageForm: '',
          specification: (this.medicine.specification || '').trim(),
          manufacturer: (this.medicine.manufacturer || '').trim(),
          approvalNumber: (this.medicine.approval_number || '').trim()
        })
        this.leafletSourcePreview = preview
        for (const name of this.leafletSectionNames) {
          if (!this.leafletSections[name].trim() && preview.sections?.[name]) {
            this.leafletSections[name] = preview.sections[name]
          }
        }
      } catch (error) {
        this.leafletError = error?.message || '来源读取或摘要失败；可打开原链接核对。'
      } finally {
        this.leafletSourceLoading = false
      }
    },
    discardLeafletSourcePreview() {
      const preview = this.leafletSourcePreview
      if (!preview || this.leafletDraftSaved) return
      for (const [name, summary] of Object.entries(preview.sections || {})) {
        if (this.leafletSections[name] === summary) this.leafletSections[name] = ''
      }
      this.leafletSourcePreview = null
    },
    async confirmLeafletSourceDraft() {
      const preview = this.leafletSourcePreview
      if (!preview || !this.canConfirmLeafletSource || this.leafletSourceConfirming || this.leafletDraftSaved) return
      this.leafletSourceConfirming = true
      this.leafletError = ''
      try {
        await confirmLeafletSource({
          previewId: preview.previewId,
          contentHash: preview.contentHash,
          confirmed: true,
          genericName: this.medicine.name.trim(),
          brandName: this.medicine.name.trim(),
          dosageForm: '',
          specification: (this.medicine.specification || '').trim(),
          manufacturer: (this.medicine.manufacturer || '').trim(),
          approvalNumber: (this.medicine.approval_number || '').trim(),
          sections: Object.fromEntries(this.leafletSectionNames
            .map(name => [name, this.leafletSections[name].trim()])
            .filter(([, content]) => content))
        })
        this.leafletDraftSaved = true
        uni.showToast({ title: '摘要已保存为待审核草稿', icon: 'success' })
      } catch (error) {
        this.leafletError = error?.message || '待审核草稿保存失败，请重新读取并核对。'
      } finally {
        this.leafletSourceConfirming = false
      }
    },
    async saveLeafletDraft() {
      const sections = Object.fromEntries(this.leafletSectionNames
        .map(name => [name, this.leafletSections[name].trim()]))
      const filledSections = Object.fromEntries(Object.entries(sections).filter(([, content]) => content))
      if (!Object.keys(filledSections).length || this.leafletDraftSaved) return true
      if (this.leafletSourcePreview) return false
      const identity = {
        generic_name: this.medicine.name.trim(),
        manufacturer: (this.medicine.manufacturer || '').trim(),
        specification: (this.medicine.specification || '').trim(),
        approval_number: (this.medicine.approval_number || '').trim()
      }
      await saveLeafletDraft({ ...identity, sections: filledSections })
      this.leafletDraftSaved = true
      return true
    },
    async loadMedicine() {
      this.loading = true
      this.loadError = ''
      try {
        const item = await getMedicine(this.medicineId)
        this.medicine = { low_stock_threshold: 3, expiry_days: 30, ...item, stock: item.stock_verified && item.stock_unit ? String(item.stock) : '' }
      } catch (error) {
        this.loadError = error?.message || '加载失败'
      } finally { this.loading = false }
    },
    async loadBatchSource() {
      this.loading = true
      this.loadError = ''
      try {
        const item = await getMedicine(this.batchOf)
        this.medicine = {
          name: item.name, dose: item.dose, stock: '', stock_unit: item.stock_unit,
          expire: '', specification: item.specification, manufacturer: item.manufacturer,
          approval_number: item.approval_number, batch_number: '',
          low_stock_threshold: item.low_stock_threshold, expiry_days: item.expiry_days
        }
      } catch (error) {
        this.loadError = error?.message || '加载药品身份失败'
      } finally { this.loading = false }
    },
    goBack() { safeNavigateBack('/pages/medication/medication') },
    async saveMedicine() {
      if (this.isSubmitting || this.loading || this.loadError) return
      if (!this.medicine.name.trim()) {
        uni.showToast({ title: '请先填写药品名称', icon: 'none' })
        return
      }
      if (!/^\d+$/.test(String(this.medicine.stock)) || !Number.isSafeInteger(Number(this.medicine.stock)) || !this.medicine.stock_unit.trim()) {
        uni.showToast({ title: '请填写非负整数库存和单位', icon: 'none' })
        return
      }
      for (const field of ['low_stock_threshold', 'expiry_days']) {
        if (!/^\d+$/.test(String(this.medicine[field])) || !Number.isSafeInteger(Number(this.medicine[field]))) {
          uni.showToast({ title: '提醒阈值须为非负整数', icon: 'none' })
          return
        }
      }
      const expiry = this.medicine.expire.trim()
      if (expiry && (!/^\d{4}-\d{2}-\d{2}$/.test(expiry) || isNaN(Date.parse(expiry + 'T00:00:00Z')) || new Date(expiry + 'T00:00:00Z').toISOString().slice(0, 10) !== expiry)) {
        uni.showToast({ title: '有效期须为真实日期 YYYY-MM-DD', icon: 'none' })
        return
      }
      this.isSubmitting = true
      let medicineSaved = false
      uni.showLoading({ title: '保存中' })
      try {
        const payload = {
          ...this.medicine,
          name: this.medicine.name.trim(), dose: this.medicine.dose.trim(),
          stock: Number(this.medicine.stock), stock_unit: this.medicine.stock_unit.trim(), stock_verified: true,
          expire: expiry, low_stock_threshold: Number(this.medicine.low_stock_threshold), expiry_days: Number(this.medicine.expiry_days), risk: ''
        }
        let savedMedicine
        if (this.medicineId) savedMedicine = await updateMedicine(this.medicineId, payload)
        else if (this.batchOf) savedMedicine = await createMedicineBatch(this.batchOf, payload)
        else savedMedicine = await createMedicine(payload)
        if (!this.medicineId && !this.batchOf && savedMedicine?.id) this.medicineId = savedMedicine.id
        medicineSaved = true
        const leafletDraftSaved = !this.batchOf ? await this.saveLeafletDraft() : false
        const hasLeafletContent = this.leafletSectionNames.some(name => this.leafletSections[name].trim())
        const successMessage = this.batchOf ? '新批次已保存' : leafletDraftSaved && hasLeafletContent ? '药品与说明书草稿已保存' : hasLeafletContent && this.leafletSourcePreview && !leafletDraftSaved ? '药品已保存；摘要未确认，未保存草稿' : '药品已保存'
        uni.showToast({ title: successMessage, icon: 'success' })
        setTimeout(() => uni.navigateBack(), 500)
      } catch (error) {
        const message = medicineSaved
          ? `药品已保存，说明书待审核草稿保存失败：${error?.message || '请重试'}`
          : error?.message || '保存失败'
        uni.showToast({ title: message, icon: 'none' })
      } finally {
        this.isSubmitting = false
        uni.hideLoading()
      }
    }
  }
}
</script>

<style scoped>
.page-container { min-height: 100vh; background: #F4F7F5; }
.custom-nav { position: fixed; top: 0; left: 0; right: 0; z-index: 999; background: rgba(244, 247, 245, 0.92); backdrop-filter: blur(20px); -webkit-backdrop-filter: blur(20px); border-bottom: 1rpx solid #DDE7E1; }
.status-bar { height: var(--status-bar-height); }
.nav-content { height: 100rpx; padding: 0 32rpx; display: flex; align-items: center; justify-content: space-between; }
.nav-back { width: 60rpx; height: 60rpx; display: flex; align-items: center; justify-content: center; }
.nav-back-icon { font-size: 56rpx; color: #17231F; font-weight: 300; line-height: 1; }
.nav-placeholder { width: 60rpx; }
.nav-title { position: absolute; left: 50%; transform: translateX(-50%); font-size: 36rpx; font-weight: 700; color: #17231F; }
.page-content { padding: 32rpx; padding-top: calc(var(--status-bar-height) + 100rpx + 32rpx); padding-bottom: 80rpx; }

.form-card, .ai-card { padding: 32rpx; border-radius: 22rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 10rpx 24rpx rgba(31, 72, 55, 0.05); }.form-card + .form-card, .form-card + .ai-card { margin-top: 24rpx; }.batch-note { display: block; margin-top: 16rpx; color: #50605A; font-size: 25rpx; line-height: 1.55; }
.card-title, .ai-title { display: block; font-size: 30rpx; color: #17231F; font-weight: 700; }
.form-item { margin-top: 24rpx; padding: 24rpx; border-radius: 14rpx; background: #F4F7F5; }.label { display: block; margin-bottom: 12rpx; color: #71817A; font-size: 24rpx; }input { font-size: 28rpx; color: #17231F; background: transparent; }
.scan-btn, .leaflet-lookup { margin: 22rpx 0 0; height: 78rpx; display: flex; align-items: center; justify-content: center; border-radius: 14rpx; background: #0E9F8E; color: #FFFFFF; font-size: 26rpx; font-weight: 700; }.leaflet-lookup { background: #E1F3ED; color: #0E7F72; }
.scan-preview { display: flex; align-items: center; gap: 16rpx; margin-top: 20rpx; color: #71817A; font-size: 22rpx; }.scan-preview-image { width: 104rpx; height: 104rpx; border-radius: 12rpx; background: #F4F7F5; }
.form-message { display: block; margin-top: 16rpx; color: #50605A; font-size: 23rpx; line-height: 1.5; white-space: pre-wrap; }.leaflet-options { margin-top: 16rpx; padding: 18rpx; border-radius: 12rpx; background: #F4F7F5; }.leaflet-option { display: flex; flex-direction: column; gap: 8rpx; padding: 16rpx 0; border-top: 1rpx solid #DDE7E1; color: #0E8B7D; font-size: 23rpx; }.leaflet-link-title { color: #17231F; font-weight: 700; }.leaflet-link-url { color: #71817A; font-size: 20rpx; word-break: break-all; }.leaflet-link-actions { display: flex; justify-content: space-between; gap: 18rpx; }.leaflet-link-action { color: #0E8B7D; font-size: 20rpx; }.leaflet-preview { margin-top: 16rpx; padding: 18rpx; border: 1rpx solid #BFE3D6; border-radius: 12rpx; background: #F0FAF6; }.leaflet-preview-title { display: block; color: #0E7F72; font-size: 25rpx; font-weight: 700; }.leaflet-confirm { margin: 16rpx 0 0; height: 72rpx; display: flex; align-items: center; justify-content: center; border-radius: 12rpx; background: #0E9F8E; color: #FFFFFF; font-size: 23rpx; }.leaflet-confirm[disabled] { opacity: .45; }.discard-summary { display: block; margin-top: 12rpx; text-align: center; }.error-message { color: #B45309; }
.leaflet-item { background: #F7FAF8; }.leaflet-textarea { width: 100%; min-height: 120rpx; box-sizing: border-box; padding: 16rpx; border-radius: 10rpx; background: #FFFFFF; color: #17231F; font-size: 26rpx; line-height: 1.5; }
.ai-card { margin-top: 24rpx; background: #F0F7FA; border-color: #C9E3E8; }.ai-title { color: #187A83; }.ai-desc { display: block; margin-top: 12rpx; color: #50605A; font-size: 25rpx; line-height: 1.55; }.risk-tags { display: flex; flex-wrap: wrap; gap: 12rpx; margin-top: 20rpx; }.risk-tag { padding: 10rpx 16rpx; border-radius: 999rpx; background: #E8F3F6; color: #187A83; font-size: 22rpx; font-weight: 700; }
.save-btn { margin-top: 34rpx; width: 100%; height: 88rpx; display: flex; align-items: center; justify-content: center; border-radius: 14rpx; background: #0E9F8E; color: #FFFFFF; font-size: 30rpx; font-weight: 700; }
</style>
