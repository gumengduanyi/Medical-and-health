<template>
  <view class="page-container watercolor-page" :class="isMedicineMode ? 'medicine-page page-cabinet' : 'page-records'">
    <app-header :title="pageTitle" back @back="goBack" />

    <view class="page-content with-action-bar">
      <!-- 档案智能录入 -->
      <template v-if="!isMedicineMode">
        <text class="page-desc">填写报告信息并上传图片，识别后核对再入库。</text>

        <view class="form-card watercolor-card art-form">
          <text class="section-title">基本信息</text>
          <view class="form-row">
            <text class="form-label">名称</text>
            <input class="form-input" v-model="form.name" maxlength="50" placeholder="例：医院+原因" placeholder-class="form-placeholder" />
          </view>
          <view class="form-row">
            <text class="form-label">类别</text>
            <picker :range="categories" :value="categoryIndex" @change="onCategoryChange">
              <view class="form-value-wrap">
                <text class="form-value">{{ categories[categoryIndex] }}</text>
                <text class="form-arrow">›</text>
              </view>
            </picker>
          </view>
          <view class="form-row">
            <text class="form-label">录入时间</text>
            <view class="datetime-row">
              <picker mode="date" :value="form.entryDate" @change="form.entryDate = $event.detail.value">
                <view class="datetime-pill">{{ form.entryDate }}</view>
              </picker>
              <picker mode="time" :value="form.entryTime" @change="form.entryTime = $event.detail.value">
                <view class="datetime-pill">{{ form.entryTime }}</view>
              </picker>
            </view>
          </view>
          <view class="form-row">
            <text class="form-label">报告时间</text>
            <view class="datetime-row">
              <picker mode="date" :value="form.reportDate" @change="form.reportDate = $event.detail.value">
                <view class="datetime-pill">{{ form.reportDate || '请选择报告日期' }}</view>
              </picker>
              <picker mode="time" :value="form.reportTime" @change="form.reportTime = $event.detail.value">
                <view class="datetime-pill">{{ form.reportTime }}</view>
              </picker>
            </view>
          </view>
        </view>

        <view class="form-card watercolor-card art-form">
          <view class="section-head">
            <text class="section-title">图片</text>
            <text class="section-tip">支持拍照或从相册选择</text>
          </view>
          <view class="pick-grid">
            <view class="pick-block" hover-class="pick-block-hover" @click="pickImage('camera')">
              <view class="anim-icon cam">
                <view class="cam-body">
                  <view class="cam-top"></view>
                  <view class="cam-lens"></view>
                  <view class="cam-flash"></view>
                </view>
              </view>
              <text class="pick-label">拍摄</text>
            </view>
            <view class="pick-block" hover-class="pick-block-hover" @click="pickImage('album')">
              <view class="anim-icon photo">
                <view class="photo-frame">
                  <view class="photo-sun"></view>
                  <view class="photo-hill"></view>
                  <view class="photo-hill second"></view>
                </view>
              </view>
              <text class="pick-label">上传图片</text>
            </view>
          </view>
          <view v-if="images.length" class="image-grid">
            <view v-for="(item, index) in images" :key="item.key" class="image-item">
              <image class="image-thumb" :src="item.preview" mode="aspectFill" @click="previewImage(index)" />
              <view v-if="item.uploading" class="image-mask"><text class="image-mask-text">上传中</text></view>
              <view class="image-remove" @click.stop="removeImage(index)">×</view>
            </view>
          </view>
        </view>

        <view class="form-card watercolor-card art-form">
          <view class="section-head">
            <text class="section-title">报告文件</text>
            <text class="add-file-btn" @click="pickFile">+ 添加文件</text>
          </view>
          <view v-if="files.length" class="file-list">
            <view v-for="(item, index) in files" :key="item.key" class="file-item">
              <view class="file-main" @click="openFile(item)">
                <text class="file-name">{{ item.name }}</text>
                <text class="file-meta">{{ item.uploading ? '上传中...' : item.sizeText }}</text>
              </view>
              <text class="file-delete" @click.stop="removeFile(index)">删除</text>
            </view>
          </view>
          <text v-else class="empty-tip">暂未添加报告文件</text>
        </view>
      </template>

      <!-- 药箱智能录入 -->
      <template v-else>
        <text class="page-desc">{{ pageDesc }}</text>

        <view class="form-card watercolor-card art-form">
          <view class="section-head">
            <text class="section-title">药品图片</text>
            <text class="section-tip">支持拍照或从相册选择</text>
          </view>
          <view class="pick-grid">
            <view class="pick-block" hover-class="pick-block-hover" @click="chooseAndScan('medicine', '药品信息', ['camera'])">
              <view class="anim-icon cam">
                <view class="cam-body">
                  <view class="cam-top"></view>
                  <view class="cam-lens"></view>
                  <view class="cam-flash"></view>
                </view>
              </view>
              <text class="pick-label">拍摄药盒</text>
            </view>
            <view class="pick-block" hover-class="pick-block-hover" @click="chooseAndScan('medicine', '药品信息', ['album'])">
              <view class="anim-icon photo">
                <view class="photo-frame">
                  <view class="photo-sun"></view>
                  <view class="photo-hill"></view>
                  <view class="photo-hill second"></view>
                </view>
              </view>
              <text class="pick-label">上传图片</text>
            </view>
          </view>
          <text class="medicine-scan-hint">{{ scanDesc }}</text>
          <text v-if="scanMessage" class="medicine-scan-hint">{{ scanMessage }}</text>
          <ocr-region-candidates :regions="localRecognition" />
          <view v-if="scanImagePath" class="image-grid">
            <view class="image-item">
              <image class="image-thumb" :src="scanImagePath" mode="aspectFill" @click="previewScanImage" />
              <view class="image-remove" @click="clearMedicineScan">×</view>
            </view>
          </view>
        </view>
      </template>

      <view class="result-card watercolor-card art-list" v-if="scanResult && !isMedicineMode">
        <view class="section-head">
          <text class="section-title">识别预览</text>
          <text class="confidence">置信度 {{ confidence }}%</text>
        </view>
        <view class="result-meta">
          <text class="result-meta-label">资料类型</text>
          <text class="result-meta-value">{{ sourceLabel }}</text>
        </view>
        <scroll-view class="table-scroll" scroll-x="true" show-scrollbar="false">
          <view class="ocr-table">
            <view class="table-row table-head">
              <text class="table-cell name">指标名称</text>
              <text class="table-cell value">检测值</text>
              <text class="table-cell unit">单位</text>
              <text class="table-cell reference">参考范围</text>
              <text class="table-cell status">状态</text>
            </view>
            <view class="table-row" :class="{ warning: item.status === 'warning' }" v-for="(item, index) in scanResult" :key="item.label + index">
              <text class="table-cell name">{{ item.label }}</text>
              <input class="table-cell value" v-model="item.value" />
              <input class="table-cell unit" v-model="item.unit" />
              <text class="table-cell reference">{{ item.reference || '-' }}</text>
              <text class="table-cell status" :class="item.status">{{ item.status === 'warning' ? '需关注' : item.status === 'pending' ? '待确认' : '正常' }}</text>
            </view>
          </view>
        </scroll-view>
        <view class="notice-box watercolor-card art-notice">请重点核对异常指标、日期和医院名称。确认后会同步到健康档案。</view>
      </view>

      <template v-if="isMedicineMode">
        <view v-if="loading || loadError" class="form-card load-card watercolor-card art-notice">
          <text>{{ loadError || '正在加载药品…' }}</text>
          <button v-if="loadError" @click="loadMedicine">重试</button>
        </view>
        <view v-else class="form-card watercolor-card art-form">
          <text class="section-title">{{ batchOf ? '新建批次信息' : medicineId ? '药品信息' : '基础信息' }}</text>
          <text v-if="batchOf" class="form-hint">新批次不会覆盖当前批次；请填写对应有效期和库存。</text>
          <view class="medicine-form-item"><text class="medicine-form-label">药品名称</text><input v-model="medicine.name" placeholder="如：阿司匹林肠溶片" /></view>
          <view class="medicine-form-item"><text class="medicine-form-label">个人用药用法（按医嘱）</text><input v-model="medicine.dose" placeholder="如：0.1g × 1片，饭后" /></view>
          <leaflet-usage-fallback :personal-dose="medicine.dose" :usage="leafletUsageFallback" :loading="leafletUsageLoading" :error="leafletUsageError" @retry="lookupLeafletUsage" />
          <view class="medicine-form-item"><text class="medicine-form-label">库存数量和单位（非百分比）</text><view class="stock-input-row"><input v-model="medicine.stock" type="number" placeholder="实际数量，如：20" /><picker class="stock-unit-picker" :range="stockUnitOptions" @change="selectStockUnit"><view :class="{ 'stock-unit-placeholder': !medicine.stock_unit }">{{ medicine.stock_unit || '选择单位' }} <text class="stock-unit-arrow">▾</text></view></picker></view></view>
          <view class="medicine-form-item"><text class="medicine-form-label">规格</text><input v-model="medicine.specification" placeholder="按包装填写" /></view>
          <view class="medicine-form-item"><text class="medicine-form-label">生产厂家</text><input v-model="medicine.manufacturer" placeholder="按包装填写" /></view>
          <view class="medicine-form-item"><text class="medicine-form-label">低库存阈值（当前库存单位）</text><input v-model="medicine.low_stock_threshold" type="number" /></view>
          <view class="medicine-form-item"><text class="medicine-form-label">提前多少天提醒临期</text><input v-model="medicine.expiry_days" type="number" /></view>
          <view class="medicine-form-item"><text class="medicine-form-label">有效期</text><input v-model="medicine.expire" placeholder="如：2027-12-10" /></view>
        </view>

        <view class="form-card leaflet-card watercolor-card art-form">
          <text class="section-title">说明书资料（可选）</text>
          <text class="form-hint">OCR 后自动按药名、规格和厂家查找并读取来源；身份匹配且个人用法为空时显示参考用法，不写入个人医嘱或服药计划。下方手动填写的资料保存后仍需审核。</text>
          <button class="leaflet-lookup" :disabled="leafletLoading || !medicine.name.trim()" @click="findLeaflet">{{ leafletLoading ? '查找中…' : '按药名、规格和厂家查找说明书来源' }}</button>
          <view v-if="leafletSourceLinks.length" class="leaflet-options">
            <text class="form-hint">以下为可能相关的企业或监管来源，请打开核对具体剂型和规格；不会自动导入内容。</text>
            <view v-for="link in leafletSourceLinks" :key="link.url" class="leaflet-option" @click="openLeafletSource(link.url)">
              <text>{{ link.title }}</text>
              <text selectable class="form-hint">{{ link.url }}</text>
            </view>
          </view>
          <view v-for="sectionName in leafletSectionNames" :key="sectionName" class="medicine-form-item leaflet-item">
            <text class="medicine-form-label">{{ sectionName }}</text>
            <textarea v-model="leafletSections[sectionName]" class="leaflet-textarea" maxlength="20000" auto-height :placeholder="'请核对来源后手动填写' + sectionName" />
          </view>
        </view>
        <view class="notice-box medicine-safety-note watercolor-card art-notice">保存前核对药品身份和库存数量；旧百分比库存不能换算为实际数量。系统仅核查库存、有效期与身份资料，不执行医学风险评估。</view>
      </template>

    </view>

    <view class="result-action-bar">
      <template v-if="isMedicineMode">
        <view v-if="scanImagePath" class="action-btn secondary" @click="chooseAndScan('medicine', '药品信息')">重新识别</view>
        <view class="action-btn primary" :class="{ disabled: isSubmitting || loading || !!loadError || leafletLoading }" @click="saveMedicine">{{ isSubmitting ? '保存中…' : medicineId ? '核对并保存' : batchOf ? '保存新批次' : '核对并保存药品' }}</view>
      </template>
      <view v-else class="action-btn primary" @click="submitReport">{{ isSubmitting ? '提交中...' : '确认上传' }}</view>
    </view>
  </view>
</template>

<script>
import { verifyFields } from '@/services/modules/workflow.service.js'
import OcrRegionCandidates from '@/components/OcrRegionCandidates.vue'
import LeafletUsageFallback from '@/components/LeafletUsageFallback.vue'
import leafletUsage from '@/mixins/leafletUsage.js'
import reportAttachments from '@/mixins/reportAttachments.js'
import { hasPendingOcr, resumePendingOcr, scanMedicine, scanReport } from '@/services/modules/ocr.service.js'
import { submitReport as submitReportApi } from '@/services/modules/health.service.js'
import { createMedicine, getMedicine, updateMedicine, createMedicineBatch } from '@/services/modules/medicine.service.js'
import { discoverLeaflet, saveLeafletDraft } from '@/services/modules/leaflet.service.js'
import { safeNavigateBack } from '@/utils/router.js'

const CATEGORIES = ['体检报告', '门诊报告', '住院报告', '急诊报告', '其他报告']

function pad(value) {
  return String(value).padStart(2, '0')
}

function nowParts() {
  const now = new Date()
  return {
    date: `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`,
    time: `${pad(now.getHours())}:${pad(now.getMinutes())}`
  }
}

export default {
  components: { OcrRegionCandidates, LeafletUsageFallback },
  mixins: [leafletUsage, reportAttachments],
  props: {
    mode: { type: String, default: 'report' }
  },
  data() {
    const now = nowParts()
    return {
      recordDate: '',
      pageMode: this.mode === 'medicine' ? 'medicine' : 'report',
      medicineId: '',
      batchOf: '',
      loading: false,
      loadError: '',
      isSubmitting: false,
      leafletLoading: false,
      leafletSourceLinks: [],
      leafletDraftSaved: false,
      leafletSectionNames: ['作用功效', '用法用量', '禁忌'],
      leafletSections: { 作用功效: '', 用法用量: '', 禁忌: '' },
      medicine: { name: '', dose: '', stock: '', stock_unit: '', expire: '', specification: '', manufacturer: '', approval_number: '', batch_number: '', low_stock_threshold: 3, expiry_days: 30 },
      stockUnitOptions: ['片', '粒', '板', '盒', '瓶', '支', '袋', '包', '贴', '管', '丸', '滴', '毫升'],
      sourceType: this.mode === 'medicine' ? 'medicine' : 'report',
      sourceLabel: this.mode === 'medicine' ? '药品信息' : CATEGORIES[0],
      confidence: 0,
      scanResult: null,
      rawFields: [],
      rawTexts: [],
      localRecognition: [],
      medicineReviewReason: '',
      scanImagePath: '',
      scanMessage: '',
      storedFile: '',
      outputDir: '',
      categories: CATEGORIES,
      categoryIndex: 0,
      form: {
        name: '',
        entryDate: now.date,
        entryTime: now.time,
        reportDate: '',
        reportTime: now.time
      },
      images: [],
      files: []
    }
  },
  onLoad(options = {}) {
    const requestedMode = options.mode || this.mode
    this.pageMode = requestedMode === 'medicine' ? 'medicine' : 'report'
    this.sourceType = this.isMedicineMode ? 'medicine' : 'report'
    this.sourceLabel = this.isMedicineMode ? '药品信息' : this.categories[this.categoryIndex]
    if (this.isMedicineMode) {
      this.medicineId = options.id || ''
      this.batchOf = options.batchOf || ''
      if (this.medicineId) this.loadMedicine()
      else if (this.batchOf) this.loadBatchSource()
    } else {
      const now = nowParts()
      this.form.entryDate = now.date
      this.form.entryTime = now.time
    }
    if (!this.isMedicineMode || !this.medicineId && !this.batchOf) this.resumePendingOcr()
  },
  computed: {
    isMedicineMode() { return this.mode === 'medicine' || this.pageMode === 'medicine' },
    pageTitle() { return this.isMedicineMode ? (this.medicineId ? '编辑药品' : this.batchOf ? '新建药品批次' : '药箱智能录入') : '档案智能录入' },
    pageDesc() { return this.isMedicineMode ? '识别药盒身份后自动查询说明书；药名、规格和厂家均匹配且个人用法为空时显示参考用法。请核对识别信息。' : '拍摄体检报告、诊断证明或化验单，识别后先核对再入库。' },
    scanDesc() { return '请只拍摄一个药盒，尽量使药名、规格及厂家清晰可见；未识别的侧面信息可核对后手动补充。不使用裸片、货架或招牌照片。' }
  },
  methods: {
    goBack() { safeNavigateBack(this.isMedicineMode ? '/pages/medication/medication' : '/pages/health_records/health_records') },
    async resumePendingOcr() {
      if (!hasPendingOcr(this.sourceType)) return
      uni.showLoading({ title: '恢复识别' })
      try {
        const result = await resumePendingOcr(this.sourceType)
        if (!result) return
        this.applyScanResult(result)
        if (this.isMedicineMode) this.fillMedicineFromOcr(this.rawFields)
        uni.showToast({ title: '识别完成', icon: 'success' })
      } catch (error) {
        uni.showToast({ title: error?.message || '恢复识别失败', icon: 'none' })
      } finally {
        uni.hideLoading()
      }
    },
    selectStockUnit(event) {
      const index = Number(event.detail.value)
      if (Number.isInteger(index) && index >= 0 && index < this.stockUnitOptions.length) {
        this.medicine.stock_unit = this.stockUnitOptions[index]
      }
    },
    async loadMedicine() {
      this.loading = true
      this.loadError = ''
      try {
        const item = await getMedicine(this.medicineId)
        this.medicine = { low_stock_threshold: 3, expiry_days: 30, ...item, stock: item.stock_verified && item.stock_unit ? String(item.stock) : '' }
      } catch (error) {
        this.loadError = error?.message || '加载失败'
      } finally {
        this.loading = false
      }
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
      } finally {
        this.loading = false
      }
    },
    fillMedicineFromOcr(fields) {
      this.resetLeafletUsage()
      if (this.medicineReviewReason === 'multiple_medicine_names' || fields.some(field => field.reviewReason === 'multiple_medicine_names')) {
        this.scanMessage = '检测到多个药品名称，未填入字段；请只拍摄一件药品并重新识别。'
        return
      }
      const labelMap = {
        name: ['药品名称', '通用名称', '商品名称'],
        specification: ['规格'],
        manufacturer: ['生产企业', '生产厂家', '制造商', '委托生产企业']
      }
      for (const [key, labels] of Object.entries(labelMap)) {
        const value = fields.find(field => labels.includes(field.label))?.value || ''
        if (value && !String(this.medicine[key] || '').trim()) this.medicine[key] = value
      }
      this.medicine.imagePath = this.storedFile || this.medicine.imagePath || ''
      this.medicine.ocrOutputDir = this.outputDir || this.medicine.ocrOutputDir || ''
      this.scanMessage = fields.some(field => labelMap.name.includes(field.label) && field.value)
        ? '身份候选已填入空白项，正在自动查询说明书；请核对药盒信息。'
        : '未能可靠提取药名，请单独拍摄药盒正面或手动填写。'
      if (fields.some(field => labelMap.name.includes(field.label) && field.value)) return this.lookupLeafletUsage()
    },
    async findLeaflet() {
      const genericName = this.medicine.name.trim()
      if (!genericName || this.leafletLoading) return
      this.resetLeafletUsage()
      this.leafletLoading = true
      this.leafletSourceLinks = []
      const identity = {
        generic_name: genericName,
        manufacturer: (this.medicine.manufacturer || '').trim(),
        specification: (this.medicine.specification || '').trim(),
        approval_number: (this.medicine.approval_number || '').trim()
      }
      try {
        const result = await discoverLeaflet(identity)
        this.leafletSourceLinks = result.source_links || []
        if (!this.leafletSourceLinks.length) {
          uni.showModal({ title: '查找失败', content: '未找到可核对的说明书资料，请检查药名、规格后重试。', showCancel: false })
        }
      } catch (error) {
        uni.showModal({ title: '查找失败', content: error?.message || '说明书查找失败，请稍后重试。', showCancel: false })
      } finally {
        this.leafletLoading = false
      }
    },
    openLeafletSource(url) {
      uni.setClipboardData({ data: url, success: () => uni.showToast({ title: '链接已复制，请在浏览器核对', icon: 'none' }) })
    },
    async saveLeafletDraft() {
      const sections = Object.fromEntries(this.leafletSectionNames.map(name => [name, this.leafletSections[name].trim()]))
      const filledSections = Object.fromEntries(Object.entries(sections).filter(([, content]) => content))
      if (!Object.keys(filledSections).length || this.leafletDraftSaved) return
      const identity = {
        generic_name: this.medicine.name.trim(),
        manufacturer: (this.medicine.manufacturer || '').trim(),
        specification: (this.medicine.specification || '').trim(),
        approval_number: (this.medicine.approval_number || '').trim()
      }
      await saveLeafletDraft({ ...identity, sections: filledSections })
      this.leafletDraftSaved = true
    },
    async saveMedicine() {
      if (this.isSubmitting || this.loading || this.loadError || this.leafletLoading) return
      if (!this.medicine.name.trim()) {
        uni.showToast({ title: '请先填写药品名称', icon: 'none' })
        return
      }
      if (!/^\d+$/.test(String(this.medicine.stock)) || !Number.isSafeInteger(Number(this.medicine.stock)) || !String(this.medicine.stock_unit || '').trim()) {
        uni.showToast({ title: '请填写非负整数库存和单位', icon: 'none' })
        return
      }
      for (const field of ['low_stock_threshold', 'expiry_days']) {
        if (!/^\d+$/.test(String(this.medicine[field])) || !Number.isSafeInteger(Number(this.medicine[field]))) {
          uni.showToast({ title: '提醒阈值须为非负整数', icon: 'none' })
          return
        }
      }
      const expiry = String(this.medicine.expire || '').trim()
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
          name: this.medicine.name.trim(), dose: String(this.medicine.dose || '').trim(),
          stock: Number(this.medicine.stock), stock_unit: String(this.medicine.stock_unit).trim(), stock_verified: true,
          expire: expiry, low_stock_threshold: Number(this.medicine.low_stock_threshold), expiry_days: Number(this.medicine.expiry_days), risk: ''
        }
        let savedMedicine
        if (this.medicineId) savedMedicine = await updateMedicine(this.medicineId, payload)
        else if (this.batchOf) savedMedicine = await createMedicineBatch(this.batchOf, payload)
        else savedMedicine = await createMedicine(payload)
        if (!this.medicineId && !this.batchOf && savedMedicine?.id) this.medicineId = savedMedicine.id
        medicineSaved = true
        if (!this.batchOf) await this.saveLeafletDraft()
        const hasLeafletContent = this.leafletSectionNames.some(name => this.leafletSections[name].trim())
        const successMessage = this.batchOf ? '新批次已保存' : hasLeafletContent ? '药品与说明书草稿已保存' : '药品已保存'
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
    },
    onCategoryChange(event) {
      this.categoryIndex = Number(event.detail.value)
      this.sourceLabel = this.categories[this.categoryIndex]
    },
    async runReportScan(filePath) {
      uni.showLoading({ title: '识别中' })
      try {
        const result = await scanReport(filePath, { source_type: this.sourceType })
        this.applyScanResult(result)
        uni.showToast({ title: '识别完成', icon: 'success' })
      } catch (error) {
        uni.showToast({ title: (error && error.message) || '识别失败', icon: 'none' })
      } finally {
        uni.hideLoading()
      }
    },
    async submitReport() {
      if (this.isSubmitting) return
      const name = this.form.name.trim()
      if (!name) {
        uni.showToast({ title: '请填写报告名称', icon: 'none' })
        return
      }
      if (!this.images.length) {
        uni.showToast({ title: '请至少上传一张图片', icon: 'none' })
        return
      }
      if ([...this.images, ...this.files].some((item) => item.uploading)) {
        uni.showToast({ title: '附件正在上传，请稍候', icon: 'none' })
        return
      }
      if (!this.form.reportDate) {
        uni.showToast({ title: '请按原件填写报告日期', icon: 'none' })
        return
      }
      if (!await this.confirmFields()) return
      this.isSubmitting = true
      uni.showLoading({ title: '提交中' })
      try {
        await submitReportApi({
          confirmed: true,
          name,
          category: this.categories[this.categoryIndex],
          entryTime: `${this.form.entryDate} ${this.form.entryTime}`,
          reportTime: `${this.form.reportDate} ${this.form.reportTime}`,
          images: this.images.map((item) => ({ name: this.fileNameFromPath(item.preview), url: item.url })),
          files: this.files.map((item) => ({ name: item.name, url: item.url, size: item.size })),
          ocr: {
            fields: this.scanResult || [],
            texts: this.rawTexts,
            storedFile: this.storedFile,
            outputDir: this.outputDir
          }
        })
        uni.showToast({ title: '上传成功', icon: 'success' })
        setTimeout(() => uni.navigateBack(), 600)
      } catch (error) {
        uni.showToast({ title: (error && error.message) || '提交失败', icon: 'none' })
      } finally {
        this.isSubmitting = false
        uni.hideLoading()
      }
    },
    chooseAndScan(type, label, sourceTypes = ['album', 'camera']) {
      this.sourceType = type
      this.sourceLabel = label
      uni.chooseImage({
        count: 1,
        sourceType: sourceTypes,
        success: async (res) => {
          const filePath = res.tempFilePaths[0]
          if (!filePath) return
          this.scanImagePath = filePath
          this.resetLeafletUsage()
          this.scanResult = null
          this.localRecognition = []
          this.medicineReviewReason = ''
          this.leafletSourceLinks = []
          uni.showLoading({ title: '识别中' })
          try {
            const result = type === 'medicine'
              ? await scanMedicine(filePath, { source_type: type })
              : await scanReport(filePath, { source_type: type })
            this.applyScanResult(result)
            if (this.isMedicineMode) {
              this.fillMedicineFromOcr(this.rawFields)
              const conflict = this.medicineReviewReason === 'multiple_medicine_names' || this.rawFields.some(field => field.reviewReason === 'multiple_medicine_names')
              const found = this.rawFields.some(field => ['药品名称', '通用名称', '商品名称'].includes(field.label) && field.value)
              uni.showToast({ title: conflict ? '检测到多个药品，请重新拍摄' : found ? '身份候选已识别，请核对' : '未提取到药名，请重新拍摄', icon: conflict || !found ? 'none' : 'success' })
            } else {
              uni.showToast({ title: '识别完成', icon: 'success' })
            }
            uni.hideLoading()
          } catch (error) {
            uni.showToast({ title: error?.message || '识别失败', icon: 'none' })
          } finally {
            uni.hideLoading()
          }
        }
      })
    },
    previewScanImage() {
      if (this.scanImagePath) uni.previewImage({ urls: [this.scanImagePath], current: this.scanImagePath })
    },
    clearMedicineScan() {
      this.resetLeafletUsage()
      this.scanImagePath = ''
      this.scanResult = null
      this.confidence = 0
      this.rawFields = []
      this.rawTexts = []
      this.localRecognition = []
      this.storedFile = ''
      this.medicineReviewReason = ''
      this.outputDir = ''
    },
    applyScanResult(result) {
      this.medicineReviewReason = result.reviewReason || ''
      this.localRecognition = Array.isArray(result.localRecognition) ? result.localRecognition.slice(0, 3) : []
      this.confidence = result.confidence || 0
      this.rawFields = Array.isArray(result.fields) ? result.fields : []
      this.rawTexts = Array.isArray(result.texts) ? result.texts : []
      this.storedFile = result.storedFile || ''
      this.outputDir = result.outputDir || ''
      this.recordDate = this.rawFields.find(field => ['检查日期', '报告日期', '检测日期'].includes(field.label))?.value || ''
      this.scanResult = this.rawFields.map((item) => ({
        label: item.label || item.name || '字段',
        value: item.value || '',
        unit: item.unit || '',
        reference: item.reference || '',
        status: item.status || 'normal'
      }))
      if (!this.scanResult.length && this.rawTexts.length) {
        this.scanResult = this.rawTexts.slice(0, 8).map((value, index) => ({
          label: `文本 ${index + 1}`,
          value,
          unit: '',
          reference: '',
          status: 'pending'
        }))
      }
    },
    async confirmFields() {
      try {
        const check = await verifyFields(this.scanResult || [])
        const content = check.issues.length
          ? check.issues.map(issue => `第 ${issue.index + 1} 项：${issue.message}`).join('\n') + '\n确认以上内容无误后归档？'
          : '请确认字段、单位和检查日期与原件一致。'
        const accepted = await new Promise(resolve => uni.showModal({ title: '核对归档资料', content, success: result => resolve(result.confirm), fail: () => resolve(false) }))
        return accepted
      } catch (error) {
        uni.showToast({ title: error?.message || '资料核对失败', icon: 'none' })
        return false
      }
    },
  }
}
</script>

<style scoped src="./ocr_scan.css"></style>
