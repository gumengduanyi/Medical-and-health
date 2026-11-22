<template>
  <view class="page-container">
    <view class="custom-nav">
      <view class="status-bar"></view>
      <view class="nav-content">
        <view class="nav-back" @click="goBack"><text class="nav-back-icon">‹</text></view>
        <text class="nav-title">{{ pageTitle }}</text>
        <view class="nav-placeholder"></view>
      </view>
    </view>

    <view class="page-content with-action-bar">
      <!-- 档案智能录入 -->
      <template v-if="!isMedicineMode">
        <text class="page-desc">填写报告信息并上传图片，识别后核对再入库。</text>

        <view class="form-card">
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

        <view class="form-card">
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

        <view class="form-card">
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

        <view class="form-card">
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

      <view class="result-card" v-if="scanResult && !isMedicineMode">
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
        <view class="notice-box">请重点核对异常指标、日期和医院名称。确认后会同步到健康档案。</view>
      </view>

      <template v-if="isMedicineMode">
        <view v-if="loading || loadError" class="form-card load-card">
          <text>{{ loadError || '正在加载药品…' }}</text>
          <button v-if="loadError" @click="loadMedicine">重试</button>
        </view>
        <view v-else class="form-card">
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

        <view class="form-card leaflet-card">
          <text class="section-title">说明书资料（可选）</text>
          <text class="form-hint">OCR 后自动按药名、规格和厂家查找并读取来源；身份匹配且个人用法为空时显示参考用法，不写入个人医嘱或服药计划。下方候选资料与待审核草稿需另行操作。</text>
          <button class="leaflet-lookup" :disabled="leafletLoading || !medicine.name.trim()" @click="findLeaflet">{{ leafletLoading ? '查找中…' : '按药名、规格和厂家查找说明书来源' }}</button>
          <view v-if="availableLeafletCandidates.length" class="leaflet-options">
            <text class="form-hint">请选择并核对候选词条；百科内容不是正式说明书。</text>
            <view v-for="(candidate, index) in availableLeafletCandidates" :key="candidate.source_url + index" class="leaflet-option" :class="{ selected: leafletCandidateIndex === index }" @click="selectLeafletCandidate(index)">
              <text>{{ candidate.title || '未知词条' }} · {{ candidate.status === 'candidate' ? '待审核候选' : candidate.status === 'identity_unverified' ? '身份待核对' : '不可读取' }}</text>
              <text class="form-hint">{{ candidate.reason }}</text>
              <text selectable class="form-hint">{{ candidate.source_url }}</text>
            </view>
          </view>
          <view v-if="leafletSourceLinks.length" class="leaflet-options">
            <text class="form-hint">以下为可能相关的企业或监管来源，请打开核对具体剂型和规格；不会自动导入内容。</text>
            <view v-for="link in leafletSourceLinks" :key="link.url" class="leaflet-option" @click="openLeafletSource(link.url)">
              <text>{{ link.title }}</text>
              <text selectable class="form-hint">{{ link.url }}</text>
            </view>
          </view>
          <view v-if="leafletCandidate && leafletCandidate.status === 'candidate'" class="leaflet-source">
            <text>{{ leafletStatusLabel }}</text>
            <text>{{ leafletCandidate.reason }}</text>
            <text selectable>来源：{{ leafletCandidate.source_url || '用户填写' }}</text>
          </view>
          <view v-for="sectionName in leafletSectionNames" :key="sectionName" class="medicine-form-item leaflet-item">
            <text class="medicine-form-label">{{ sectionName }}</text>
            <textarea v-model="leafletSections[sectionName]" class="leaflet-textarea" maxlength="20000" auto-height :placeholder="'候选内容可编辑，也可自行补充' + sectionName" />
          </view>
        </view>
        <view class="notice-box medicine-safety-note">保存前核对药品身份和库存数量；旧百分比库存不能换算为实际数量。系统仅核查库存、有效期与身份资料，不执行医学风险评估。</view>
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
import { API_CONFIG } from '@/config/api.config.js'
import { hasPendingOcr, resumePendingOcr, scanMedicine, scanReport } from '@/services/modules/ocr.service.js'
import { submitReport as submitReportApi } from '@/services/modules/health.service.js'
import { uploadPhoto, uploadReportFile } from '@/services/modules/upload.service.js'
import { createMedicine, getMedicine, updateMedicine, createMedicineBatch } from '@/services/modules/medicine.service.js'
import { discoverLeaflet, importBaikeLeaflet, saveLeafletDraft } from '@/services/modules/leaflet.service.js'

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
  mixins: [leafletUsage],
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
      leafletError: '',
      leafletCandidate: null,
      leafletCandidates: [],
      leafletSourceLinks: [],
      leafletCandidateIndex: -1,
      leafletLookupIdentity: null,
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
    scanDesc() { return '请只拍摄一个药盒，尽量使药名、规格及厂家清晰可见；未识别的侧面信息可核对后手动补充。不使用裸片、货架或招牌照片。' },
    leafletStatusLabel() { return '候选资料（未经审核）' },
    availableLeafletCandidates() { return this.leafletCandidates.filter(candidate => candidate.status === 'candidate') }
  },
  methods: {
    goBack() { uni.navigateBack() },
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
      this.leafletError = ''
      if (this.leafletCandidate) {
        for (const name of this.leafletSectionNames) this.leafletSections[name] = ''
      }
      this.leafletCandidate = null
      this.leafletCandidates = []
      this.leafletSourceLinks = []
      this.leafletCandidateIndex = -1
      this.leafletLookupIdentity = {
        generic_name: genericName,
        manufacturer: (this.medicine.manufacturer || '').trim(),
        specification: (this.medicine.specification || '').trim(),
        approval_number: (this.medicine.approval_number || '').trim()
      }
      try {
        const result = await discoverLeaflet(this.leafletLookupIdentity)
        this.leafletCandidates = (result.candidates || []).filter(candidate => candidate.status === 'candidate')
        this.leafletSourceLinks = result.source_links || []
        if (!this.leafletCandidates.length && !this.leafletSourceLinks.length) {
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
    selectLeafletCandidate(index) {
      const candidate = this.leafletCandidates[index]
      if (!candidate) return
      this.leafletCandidate = candidate
      this.leafletCandidateIndex = index
      for (const name of this.leafletSectionNames) {
        this.leafletSections[name] = candidate.status === 'candidate' ? candidate.sections?.[name] || '' : ''
      }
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
      const lookedUp = this.leafletCandidate?.status === 'candidate'
        && this.leafletCandidate.candidate_id
        && this.leafletCandidate.content_hash
        && this.leafletLookupIdentity
        && Object.keys(identity).every(key => identity[key] === this.leafletLookupIdentity[key])
      if (lookedUp) {
        await importBaikeLeaflet({
          ...identity,
          candidate_id: this.leafletCandidate.candidate_id,
          content_hash: this.leafletCandidate.content_hash,
          sections,
          confirmed: true
        })
      } else {
        await saveLeafletDraft({ ...identity, sections: filledSections })
      }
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
    pickImage(sourceType) {
      uni.chooseImage({
        count: sourceType === 'camera' ? 1 : 9,
        sourceType: [sourceType],
        success: (res) => this.handlePickedImages(res.tempFilePaths || []),
        fail: (error) => {
          if (/deny|permission/i.test((error && error.errMsg) || '')) {
            uni.showToast({ title: '请在系统设置中开启权限', icon: 'none' })
          }
        }
      })
    },
    async handlePickedImages(filePaths) {
      for (const filePath of filePaths) {
        await this.addImage(filePath)
      }
    },
    async addImage(filePath) {
      const item = {
        key: `${Date.now()}_${Math.random().toString(16).slice(2)}`,
        preview: filePath,
        url: '',
        uploading: true
      }
      this.images.push(item)
      try {
        const result = await uploadPhoto(filePath)
        item.url = this.toFullUrl(result && result.url)
      } catch (error) {
        this.images = this.images.filter((image) => image.key !== item.key)
        uni.showToast({ title: (error && error.message) || '图片上传失败', icon: 'none' })
        return
      } finally {
        item.uploading = false
      }
      if (!this.scanResult) this.runReportScan(filePath)
    },
    previewImage(index) {
      const urls = this.images.map((item) => item.preview)
      uni.previewImage({ urls, current: urls[index] })
    },
    removeImage(index) {
      this.images.splice(index, 1)
    },
    pickFile() {
      // #ifdef MP-WEIXIN
      wx.chooseMessageFile({
        count: 1,
        type: 'file',
        success: (res) => {
          const file = (res.tempFiles || [])[0]
          if (file) this.addFile(file.path, file.name, file.size)
        }
      })
      // #endif
      // #ifndef MP-WEIXIN
      uni.chooseFile({
        count: 1,
        success: (res) => {
          const file = (res.tempFiles || [])[0]
          const filePath = (res.tempFilePaths || [])[0]
          if (file || filePath) this.addFile((file && file.path) || filePath, file && file.name, file && file.size)
        },
        fail: () => uni.showToast({ title: '当前环境暂不支持选择文件', icon: 'none' })
      })
      // #endif
    },
    async addFile(filePath, name, size) {
      const item = {
        key: `${Date.now()}_${Math.random().toString(16).slice(2)}`,
        name: name || '报告文件',
        size: size || 0,
        sizeText: this.formatSize(size),
        url: '',
        uploading: true
      }
      this.files.push(item)
      try {
        const result = await uploadReportFile(filePath)
        item.url = this.toFullUrl(result && result.url)
      } catch (error) {
        this.files = this.files.filter((file) => file.key !== item.key)
        uni.showToast({ title: (error && error.message) || '文件上传失败', icon: 'none' })
      } finally {
        item.uploading = false
      }
    },
    removeFile(index) {
      this.files.splice(index, 1)
    },
    openFile(item) {
      if (!item.url) {
        uni.showToast({ title: '文件正在上传，请稍候', icon: 'none' })
        return
      }
      // #ifdef H5
      window.open(item.url)
      // #endif
      // #ifndef H5
      uni.downloadFile({
        url: item.url,
        success: (res) => {
          uni.openDocument({
            filePath: res.tempFilePath,
            showMenu: true,
            fail: () => uni.showToast({ title: '暂不支持预览该文件', icon: 'none' })
          })
        },
        fail: () => uni.showToast({ title: '文件下载失败', icon: 'none' })
      })
      // #endif
    },
    formatSize(size) {
      if (!size) return '未知大小'
      if (size < 1024) return `${size} B`
      if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
      return `${(size / 1024 / 1024).toFixed(1)} MB`
    },
    toFullUrl(url) {
      if (!url) return ''
      if (/^https?:\/\//.test(url)) return url
      return `${API_CONFIG.baseURL.replace(/\/api$/, '')}${url}`
    },
    fileNameFromPath(filePath) {
      const name = String(filePath || '').split('/').pop() || ''
      return name.split('?')[0] || '图片'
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
          this.leafletCandidate = null
          this.leafletCandidates = []
          this.leafletSourceLinks = []
          this.leafletCandidateIndex = -1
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
.page-content.with-action-bar { padding-bottom: 190rpx; }
.page-desc { display: block; font-size: 26rpx; color: #71817A; line-height: 1.6; }

.form-card, .result-card { margin-top: 28rpx; padding: 30rpx; border-radius: 22rpx; background: #FFFFFF; border: 1rpx solid #DDE7E1; box-shadow: 0 10rpx 24rpx rgba(31, 72, 55, 0.05); }
.form-card .section-title { display: block; }
.section-head { display: flex; justify-content: space-between; align-items: center; gap: 20rpx; }
.section-title { font-size: 30rpx; color: #17231F; font-weight: 700; }
.section-tip { color: #9AA8A1; font-size: 22rpx; }
.form-row { display: flex; align-items: center; justify-content: space-between; min-height: 88rpx; border-bottom: 1rpx solid #EEF4F1; }
.form-row:last-child { border-bottom: none; }
.form-label { color: #50605A; font-size: 27rpx; flex-shrink: 0; }
.form-input { flex: 1; height: 88rpx; margin-left: 24rpx; text-align: right; font-size: 27rpx; color: #17231F; }
.form-placeholder { color: #A8B4AE; }
.form-value-wrap { display: flex; align-items: center; gap: 8rpx; }
.form-value { font-size: 27rpx; color: #17231F; }
.form-arrow { color: #A8B4AE; font-size: 32rpx; line-height: 1; }
.datetime-row { display: flex; align-items: center; gap: 12rpx; }
.datetime-pill { padding: 10rpx 18rpx; border-radius: 12rpx; background: #F0FAF6; color: #0E7F72; font-size: 25rpx; }

.pick-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20rpx; margin-top: 24rpx; }
.pick-block { height: 180rpx; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 16rpx; border-radius: 16rpx; background: #F7FBF9; border: 1rpx dashed #BFDCD2; }
.pick-block-hover { background: #EAF6F1; }
.pick-label { color: #0E7F72; font-size: 26rpx; font-weight: 600; }

.anim-icon { position: relative; width: 96rpx; height: 96rpx; }
.cam { animation: float 2.4s ease-in-out infinite; }
.cam-body { position: absolute; left: 6rpx; right: 6rpx; top: 26rpx; bottom: 12rpx; border-radius: 14rpx; background: #0E9F8E; }
.cam-top { position: absolute; left: 26rpx; top: -12rpx; width: 34rpx; height: 14rpx; border-radius: 6rpx 6rpx 0 0; background: #0E9F8E; }
.cam-lens { position: absolute; left: 50%; top: 50%; width: 34rpx; height: 34rpx; margin: -17rpx 0 0 -17rpx; border-radius: 50%; background: #F0FAF6; border: 6rpx solid #0B8478; box-sizing: border-box; animation: lens 2.4s ease-in-out infinite; }
.cam-flash { position: absolute; right: 14rpx; top: 10rpx; width: 12rpx; height: 12rpx; border-radius: 50%; background: #FDE68A; animation: blink 1.6s ease-in-out infinite; }

.photo { animation: tilt 3s ease-in-out infinite; }
.photo-frame { position: absolute; left: 12rpx; right: 12rpx; top: 16rpx; bottom: 16rpx; border-radius: 12rpx; background: #0E9F8E; overflow: hidden; }
.photo-sun { position: absolute; left: 16rpx; top: 14rpx; width: 18rpx; height: 18rpx; border-radius: 50%; background: #FDE68A; animation: blink 2s ease-in-out infinite; }
.photo-hill { position: absolute; left: 12rpx; bottom: 10rpx; width: 0; height: 0; border-left: 24rpx solid transparent; border-right: 24rpx solid transparent; border-bottom: 28rpx solid #F0FAF6; }
.photo-hill.second { left: 48rpx; bottom: 10rpx; border-left-width: 18rpx; border-right-width: 18rpx; border-bottom-width: 22rpx; }

@keyframes float { 0%, 100% { transform: translateY(0); } 50% { transform: translateY(-8rpx); } }
@keyframes lens { 0%, 100% { transform: scale(1); } 50% { transform: scale(1.12); } }
@keyframes blink { 0%, 100% { opacity: 0.35; } 50% { opacity: 1; } }
@keyframes tilt { 0%, 100% { transform: rotate(-4deg); } 50% { transform: rotate(4deg); } }

.image-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16rpx; margin-top: 24rpx; }
.image-item { position: relative; width: 100%; height: 180rpx; border-radius: 14rpx; overflow: hidden; background: #F4F7F5; }
.image-thumb { width: 100%; height: 100%; }
.image-mask { position: absolute; left: 0; right: 0; top: 0; bottom: 0; display: flex; align-items: center; justify-content: center; background: rgba(23, 35, 31, 0.45); }
.image-mask-text { color: #FFFFFF; font-size: 22rpx; }
.image-remove { position: absolute; right: 8rpx; top: 8rpx; width: 40rpx; height: 40rpx; border-radius: 50%; background: rgba(23, 35, 31, 0.6); color: #FFFFFF; font-size: 28rpx; line-height: 38rpx; text-align: center; }

.add-file-btn { padding: 8rpx 18rpx; border-radius: 999rpx; background: #E1F3ED; color: #0E7F72; font-size: 24rpx; font-weight: 600; }
.file-list { margin-top: 16rpx; }
.file-item { display: flex; align-items: center; justify-content: space-between; padding: 22rpx 0; border-bottom: 1rpx solid #EEF4F1; }
.file-item:last-child { border-bottom: none; }
.file-main { flex: 1; min-width: 0; }
.file-name { display: block; color: #17231F; font-size: 26rpx; font-weight: 600; word-break: break-all; }
.file-meta { display: block; margin-top: 6rpx; color: #9AA8A1; font-size: 22rpx; }
.file-delete { flex-shrink: 0; margin-left: 20rpx; color: #B91C1C; font-size: 24rpx; }
.empty-tip { display: block; margin-top: 20rpx; color: #A8B4AE; font-size: 24rpx; }

.medicine-scan-hint { display: block; margin-top: 20rpx; color: #71817A; font-size: 23rpx; line-height: 1.5; }
.medicine-form-item { margin-top: 24rpx; padding: 24rpx; border-radius: 14rpx; background: #F4F7F5; }
.medicine-form-label { display: block; margin-bottom: 12rpx; color: #71817A; font-size: 24rpx; }
.medicine-form-item input { width: 100%; font-size: 28rpx; color: #17231F; background: transparent; }
.stock-input-row { display: flex; align-items: center; gap: 16rpx; }
.stock-input-row input:first-child { flex: 2; min-width: 0; }
.stock-unit-picker { flex: 1; min-width: 0; padding-left: 16rpx; border-left: 1rpx solid #DDE7E1; font-size: 28rpx; color: #17231F; }
.stock-unit-placeholder { color: #999; }
.stock-unit-arrow { margin-left: 6rpx; color: #71817A; }
.form-hint { display: block; margin-top: 14rpx; color: #50605A; font-size: 23rpx; line-height: 1.5; }
.leaflet-lookup { margin: 22rpx 0 0; height: 78rpx; display: flex; align-items: center; justify-content: center; border-radius: 14rpx; background: #E1F3ED; color: #0E7F72; font-size: 26rpx; font-weight: 700; }
.leaflet-item { background: #F7FAF8; }
.leaflet-textarea { width: 100%; min-height: 120rpx; box-sizing: border-box; padding: 16rpx; border-radius: 10rpx; background: #FFFFFF; color: #17231F; font-size: 26rpx; line-height: 1.5; }
.error-message { color: #B45309; }
.medicine-safety-note { margin-top: 22rpx; }
.action-btn.disabled { opacity: 0.55; }
.save-btn { height: 84rpx; display: flex; align-items: center; justify-content: center; border-radius: 14rpx; background: #0E9F8E; color: #FFFFFF; font-size: 28rpx; font-weight: 700; border: 1rpx solid #0E9F8E; }

.confidence { padding: 8rpx 14rpx; border-radius: 999rpx; background: #E1F3ED; color: #0E9F8E; font-size: 22rpx; font-weight: 700; }
.result-meta { display: flex; justify-content: space-between; align-items: center; margin-top: 24rpx; padding-bottom: 20rpx; border-bottom: 1rpx solid #E8F1ED; }.result-meta-label { color: #71817A; font-size: 25rpx; }.result-meta-value { color: #17231F; font-size: 25rpx; font-weight: 700; }
.table-scroll { width: 100%; margin-top: 12rpx; }
.ocr-table { min-width: 1080rpx; }
.table-row { display: flex; align-items: center; min-height: 82rpx; border-bottom: 1rpx solid #E8F1ED; }.table-row.warning { background: #FFF9F1; }.table-head { min-height: 68rpx; background: #F0FAF6; border-radius: 10rpx; border-bottom: none; }.table-cell { flex-shrink: 0; padding: 18rpx 14rpx; box-sizing: border-box; color: #50605A; font-size: 23rpx; line-height: 1.35; word-break: break-all; }.table-cell.name { width: 360rpx; color: #17231F; }.table-cell.value { width: 170rpx; font-weight: 700; color: #17231F; }.table-cell.unit { width: 160rpx; }.table-cell.reference { width: 230rpx; }.table-cell.status { width: 140rpx; text-align: center; color: #36B37E; font-weight: 600; }.table-head .table-cell { padding-top: 14rpx; padding-bottom: 14rpx; color: #0E9F8E; font-size: 22rpx; font-weight: 700; }.table-row.warning .table-cell.value, .table-cell.status.warning { color: #C56F20; }.table-cell.status.pending { color: #9A7A3A; }
.notice-box { margin-top: 22rpx; padding: 24rpx; border-radius: 14rpx; background: #FFF7ED; color: #B96B25; font-size: 24rpx; line-height: 1.5; border: 1rpx solid #F3D8B7; }
.leaflet-options { margin-top: 18rpx; }
.leaflet-option { padding: 18rpx; margin-top: 12rpx; border: 1rpx solid #DDE7E1; border-radius: 12rpx; color: #50605A; word-break: break-all; }
.leaflet-option.selected { border-color: #0E9F8E; background: #F0FAF6; color: #0E7F72; }
.leaflet-source { display: block; margin-top: 16rpx; color: #71817A; font-size: 23rpx; }
.leaflet-section { margin-top: 22rpx; padding-top: 20rpx; border-top: 1rpx solid #E8F1ED; }
.leaflet-section-title { display: block; color: #0E7F72; font-size: 27rpx; font-weight: 700; }
.leaflet-section-content { display: block; margin-top: 10rpx; color: #50605A; font-size: 25rpx; line-height: 1.6; white-space: pre-wrap; }
.leaflet-import-action { margin-top: 20rpx; height: 76rpx; display: flex; align-items: center; justify-content: center; border-radius: 14rpx; background: #0E9F8E; color: #FFFFFF; font-size: 26rpx; font-weight: 700; }
.leaflet-notice { margin-top: 22rpx; }.confidence.blocked { background: #FFF7ED; color: #B96B25; }
.result-action-bar { position: fixed; left: 0; right: 0; bottom: 0; z-index: 998; display: flex; gap: 16rpx; padding: 18rpx 32rpx calc(18rpx + env(safe-area-inset-bottom)); background: rgba(255, 255, 255, 0.96); border-top: 1rpx solid #DDE7E1; box-shadow: 0 -8rpx 24rpx rgba(31, 72, 55, 0.08); backdrop-filter: blur(18px); -webkit-backdrop-filter: blur(18px); }
.action-btn { flex: 1; height: 84rpx; display: flex; align-items: center; justify-content: center; border-radius: 14rpx; font-size: 28rpx; font-weight: 700; }.action-btn.secondary { color: #50605A; background: #F4F7F5; border: 1rpx solid #DDE7E1; }.action-btn.primary { color: #FFFFFF; background: #0E9F8E; border: 1rpx solid #0E9F8E; }
</style>
