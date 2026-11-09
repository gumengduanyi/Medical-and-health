<template>
  <view class="page">
    <button size="mini" @click="goBack">返回药箱</button>
    <view v-if="loading" class="card">正在加载…</view>
    <view v-else-if="error" class="card">{{ error }}<button @click="load">重试</button></view>
    <template v-else-if="medicine">
      <view class="card">
        <text class="title">{{ medicine.name }}</text>
        <text>用法用量：{{ medicine.dose || '未填写' }}</text>
        <text>规格：{{ medicine.specification || '未填写' }}</text>
        <text>生产厂家：{{ medicine.manufacturer || '未填写' }}</text>
        <text>批准文号：{{ medicine.approval_number || '未填写' }}</text>
        <text>库存：{{ verifiedStock ? medicine.stock + ' ' + medicine.stock_unit : '待核对，旧百分比不能换算为数量' }}</text>
        <text>有效期至：{{ medicine.expire || '未填写' }}</text>
        <text v-for="(finding, index) in findings" :key="index">{{ finding.message }}</text>
        <text>{{ inspectionError || '核查仅覆盖库存、日期与身份资料，不是医学风险评估。' }}</text>
        <button :disabled="busy" @click="edit">编辑／核对库存</button>
        <button :disabled="busy" @click="createBatch">新建批次</button>
        <button :disabled="busy" @click="deleteMedicine">删除药品</button>
      </view>
      <view class="card">
        <text class="title">当前批次补库存</text>
        <text>仅增加当前批次库存，必须使用相同单位、规格和有效期。要录入不同有效期或批号，请使用“新建批次”，不会覆盖当前批次。</text>
        <input v-model="quantity" type="number" :placeholder="verifiedStock ? '增加数量（' + medicine.stock_unit + '）' : '请先编辑核对库存和单位'" />
        <button :disabled="busy || !verifiedStock" @click="restock">确认累加库存</button>
      </view>
      <view class="card">
        <text class="title">库存流水与盘点</text>
        <picker :range="movementOptions" range-key="label" @change="movementKind = movementOptions[Number($event.detail.value)].value"><view>操作：{{ movementLabel }}</view></picker>
        <input v-model="movementQuantity" type="number" :placeholder="movementKind === 'stocktake' ? '盘点后实际剩余数量（允许0）' : '本次变动数量（正整数）'" />
        <switch :checked="explicitBatch" @change="explicitBatch = $event.detail.value" /><text>{{ explicitBatch ? '只操作当前批次' : '服用默认同药临期优先；丢弃／盘点仅当前批次' }}</text>
        <button :disabled="busy || !verifiedStock" @click="recordMovement">核对并记录</button>
        <text>{{ movementError }}</text>
        <view v-for="entry in movements" :key="entry.id" class="excerpt">
          <text>{{ entry.created_at }} · {{ movementType(entry.kind) }} · {{ entry.quantity }} {{ medicine.stock_unit }}</text>
          <text>{{ entry.undone ? '已撤销' : entry.note || '' }}</text>
          <button v-if="!entry.undone && entry.kind !== 'undo'" :disabled="busy" @click="undo(entry)">撤销该笔（后端校验能否安全撤销）</button>
        </view>
      </view>
      <view class="card">
        <text class="title">按医嘱建立每日服药计划</text>
        <input v-model="planTimes" placeholder="每日时间，如 08:00,20:00" />
        <input v-model="planQuantity" type="number" placeholder="每次数量（当前库存单位）" />
        <input v-model="planStart" placeholder="开始日期 YYYY-MM-DD" />
        <input v-model="planEnd" placeholder="结束日期 YYYY-MM-DD，可留空" />
        <text>打卡才扣库存；没有库存不会记为成功；不自动补服。计划时间采用北京时间。</text>
        <button :disabled="busy || !verifiedStock" @click="savePlan">保存计划</button>
        <button @click="goManagement">查看待办、执行率与微信订阅</button>
      </view>
      <view class="card">
        <text class="title">说明书与药品资料</text>
        <text>已审核资料按药名、厂家、规格、批准文号分别核对；“完全匹配”仅表示身份字段一致，不代表百科变成正式说明书。部分匹配或冲突资料不能当作本药依据。</text>
        <text>{{ knowledgeMessage }}</text>
        <button :disabled="knowledgeLoading" @click="loadKnowledge">{{ knowledgeLoading ? '查询中…' : '查询／刷新已审核资料' }}</button>
        <view v-for="(item, index) in knowledge" :key="item.id + '-' + index" class="excerpt">
          <text>{{ item.name }} · {{ item.section_name }} · 已审核</text>
          <text>身份匹配：{{ matchLabel(item.match_status) }}</text>
          <text>{{ (item.match_reasons || []).join('；') }}</text>
          <text selectable>{{ item.content }}</text>
          <text selectable>来源：{{ item.source_url }}</text>
        </view>
        <button :disabled="discovering || importing" @click="discover">{{ discovering ? '查找中…' : '查找百科候选资料' }}</button>
        <view v-if="candidate" class="excerpt">
          <text>{{ candidate.title }}</text>
          <text>状态：{{ candidateStatus }}</text>
          <text>{{ candidate.reason }}</text>
          <text selectable>来源：{{ candidate.source_url || '未获得来源' }}</text>
          <text selectable>身份核对：{{ candidateIdentity }}</text>
          <text v-for="(content, title) in candidate.sections || {}" :key="title">{{ title }}：{{ content }}</text>
          <text>请核对名称、厂家、规格、批准文号及来源。身份信息缺失或不匹配时不得作为本药依据。</text>
          <button v-if="candidate.status === 'candidate'" :disabled="importing" @click="importCandidate">{{ importing ? '提交中…' : '核对后提交人工审核' }}</button>
        </view>
      </view>
    </template>
  </view>
</template>

<script>
import { getMedicine, removeMedicine } from '@/services/modules/medicine.service.js'
import { inspectCabinet } from '@/services/modules/workflow.service.js'
import { discoverLeaflet, importBaikeLeaflet } from '@/services/modules/leaflet.service.js'
import { safeNavigateBack, smoothNavigateTo } from '@/utils/router.js'
import { getMovements, moveStock, undoMovement, createPlan, getMatchedLeaflets, operationId } from '@/services/modules/cabinet.service.js'

function confirm(title, content) {
  return new Promise(resolve => uni.showModal({ title, content, success: result => resolve(result.confirm), fail: () => resolve(false) }))
}

export default {
  data() {
    return { id: '', medicine: null, loading: false, error: '', busy: false, quantity: '', findings: [], inspectionError: '', knowledge: [], knowledgeMessage: '', knowledgeLoading: false, discovering: false, importing: false, candidate: null,
      movements: [], movementError: '', movementKind: 'consume', movementQuantity: '', explicitBatch: false, movementKey: '', restockKey: '', undoKeys: {},
      movementOptions: [{ value: 'consume', label: '服用扣减（非计划打卡）' }, { value: 'discard', label: '丢弃当前批次' }, { value: 'stocktake', label: '盘点当前批次' }],
      planTimes: '', planQuantity: '', planStart: '', planEnd: '' }
  },
  onLoad(options) { this.id = options.id || '' },
  onShow() { this.load() },
  computed: {
    movementLabel() { return this.movementOptions.find(item => item.value === this.movementKind).label },
    verifiedStock() { return !!(this.medicine?.stock_verified && this.medicine?.stock_unit) },
    candidateIdentity() { return this.candidate?.identity_match ? JSON.stringify(this.candidate.identity_match) : '请以包装身份信息人工核对' },
    candidateStatus() {
      return { candidate: '候选，未经审核', pending_review: '已提交，等待人工审核', manual_required: '需人工处理', blocked: '访问受限', not_found: '未找到' }[this.candidate?.status] || this.candidate?.status || '未知'
    }
  },
  methods: {
    goBack() { safeNavigateBack('/pages/medication/medication') },
    goManagement() { smoothNavigateTo('/pages-sub/medicine_manage/medicine_manage') },
    matchLabel(status) { return { exact: '身份字段完全一致', partial: '部分匹配，需核对缺失字段', conflict: '身份冲突，不可视为本药说明书', missing: '身份信息不足' }[status] || status || '尚未核对' },
    movementType(kind) { return { consume: '服用', discard: '丢弃', stocktake: '盘点', restock: '补货', undo: '撤销', initial: '初始入库', check_in: '计划打卡' }[kind] || kind },
    async loadMovements() {
      this.movementError = ''
      try { this.movements = await getMovements(this.id) }
      catch (error) { this.movementError = error?.message || '流水加载失败'; this.movements = [] }
    },
    async recordMovement() {
      if (this.busy || !this.verifiedStock) return
      const quantity = Number(this.movementQuantity)
      if (!/^\d+$/.test(String(this.movementQuantity)) || !Number.isSafeInteger(quantity) || (this.movementKind !== 'stocktake' && quantity <= 0)) {
        uni.showToast({ title: '请输入有效整数数量', icon: 'none' }); return
      }
      this.busy = true
      try {
        if (!await confirm('核对库存变动', `${this.movementLabel}：${quantity} ${this.medicine.stock_unit}。此操作写入库存流水；计划服药请从待办打卡，避免重复扣减。`)) return
        if (!this.movementKey) this.movementKey = operationId()
        await moveStock(this.id, { kind: this.movementKind, quantity, request_id: this.movementKey, batch_id: this.explicitBatch || this.movementKind !== 'consume' ? this.id : undefined })
        this.movementKey = ''
        this.movementQuantity = ''
        await this.load()
      } catch (error) { uni.showToast({ title: error?.message || '操作结果未确认，请刷新核对流水后再操作', icon: 'none' }) }
      finally { this.busy = false }
    },
    async undo(entry) {
      if (this.busy) return
      this.busy = true
      try {
        if (!await confirm('撤销库存流水', '后端将检查当前库存、后续变动和重复撤销，无法安全回退时拒绝。确认继续？')) return
        if (!this.undoKeys[entry.id]) this.undoKeys[entry.id] = operationId()
        await undoMovement(entry.id, this.undoKeys[entry.id])
        delete this.undoKeys[entry.id]
        await this.load()
      } catch (error) { uni.showToast({ title: error?.message || '无法撤销', icon: 'none' }) }
      finally { this.busy = false }
    },
    async savePlan() {
      if (this.busy || !this.verifiedStock) return
      const times = this.planTimes.split(/[,，、\s]+/).filter(Boolean)
      const quantity = Number(this.planQuantity)
      if (!times.length || times.some(time => !/^([01]\d|2[0-3]):[0-5]\d$/.test(time)) || !/^\d+$/.test(String(this.planQuantity)) || !Number.isSafeInteger(quantity) || quantity <= 0 || !/^\d{4}-\d{2}-\d{2}$/.test(this.planStart)) {
        uni.showToast({ title: '请填写每日时间、正整数剂量和开始日期', icon: 'none' }); return
      }
      this.busy = true
      try {
        if (!await confirm('确认按医嘱建计划', `每日 ${times.join('、')}，每次 ${quantity} ${this.medicine.stock_unit}。本功能不判断剂量合理性。`)) return
        await createPlan(this.id, { times: [...new Set(times)], quantity, start_date: this.planStart, end_date: this.planEnd || null })
        uni.showToast({ title: '计划已保存', icon: 'success' })
        this.planTimes = ''; this.planQuantity = ''
      } catch (error) { uni.showToast({ title: error?.message || '计划保存失败', icon: 'none' }) }
      finally { this.busy = false }
    },
    edit() { smoothNavigateTo(`/pages-sub/ocr_scan/ocr_scan?mode=medicine&id=${encodeURIComponent(this.id)}`) },
    createBatch() {
      smoothNavigateTo(`/pages-sub/ocr_scan/ocr_scan?mode=medicine&batchOf=${encodeURIComponent(this.id)}`)
    },
    async load() {
      if (this.loading) return
      this.loading = true
      this.error = ''
      this.findings = []
      this.inspectionError = ''
      try {
        const medicine = await getMedicine(this.id)
        if (JSON.stringify(medicine) !== JSON.stringify(this.medicine)) this.candidate = null
        this.medicine = medicine
        try { this.findings = (await inspectCabinet([medicine])).findings || [] }
        catch (error) { this.inspectionError = '核查失败，不能判断库存／有效期是否正常。' }
      } catch (error) { this.error = error?.message || '药品加载失败' }
      finally { this.loading = false }
      if (!this.error) { this.loadKnowledge(); this.loadMovements() }
    },
    async deleteMedicine() {
      if (this.busy) return
      this.busy = true
      try {
        if (!await confirm('删除药品', `确认删除“${this.medicine.name}”？此操作不可撤销。`)) return
        await removeMedicine(this.id)
        uni.navigateBack()
      } catch (error) { uni.showToast({ title: error?.message || '删除失败', icon: 'none' }) }
      finally { this.busy = false }
    },
    async restock() {
      if (this.busy || !this.verifiedStock) return
      const quantity = Number(this.quantity)
      if (!/^\d+$/.test(this.quantity) || !Number.isSafeInteger(quantity) || quantity <= 0) {
        uni.showToast({ title: '请输入正整数补货数量', icon: 'none' })
        return
      }
      this.busy = true
      try {
        if (!await confirm('核对补货批次', `确认新增 ${quantity} ${this.medicine.stock_unit}，且规格、厂家和有效期与本记录一致？不同有效期应另建记录。`)) return
        if (!this.restockKey) this.restockKey = operationId()
        await moveStock(this.id, { kind: 'restock', quantity, batch_id: this.id, request_id: this.restockKey })
        this.restockKey = ''
        this.quantity = ''
        await this.load()
      } catch (error) { uni.showToast({ title: error?.message || '补货失败，请核对库存后再操作', icon: 'none' }) }
      finally { this.busy = false }
    },
    async loadKnowledge() {
      if (this.knowledgeLoading || !this.medicine) return
      this.knowledgeLoading = true
      this.knowledge = []
      this.knowledgeMessage = '正在检索…'
      try {
        const result = await getMatchedLeaflets(this.id)
        this.knowledge = result.results || []
        this.knowledgeMessage = result.message || (this.knowledge.length ? '相关原文（已审核）' : '暂无已审核资料，可查找候选资料')
      } catch (error) { this.knowledgeMessage = error?.message || '资料检索失败，请重试' }
      finally { this.knowledgeLoading = false }
    },
    identity() {
      const m = this.medicine
      return { generic_name: m.name, manufacturer: m.manufacturer || '', specification: m.specification || '', approval_number: m.approval_number || '' }
    },
    async discover() {
      if (this.discovering || this.importing) return
      this.discovering = true
      this.candidate = null
      try {
        const result = await discoverLeaflet(this.identity())
        this.candidate = result.candidates?.[0] || { status: 'not_found', reason: '未找到候选资料，请人工核对正式说明书。' }
      } catch (error) { this.candidate = { status: 'manual_required', reason: error?.message || '查找失败，请重试或人工处理' } }
      finally { this.discovering = false }
    },
    async importCandidate() {
      if (this.importing || this.candidate?.status !== 'candidate') return
      this.importing = true
      try {
        if (!await confirm('提交人工审核', '确认已核对候选来源和药品身份？百科资料仅作辅助；提交后仍需管理员审核，审核前不进入 RAG。')) return
        await importBaikeLeaflet({ ...this.identity(), candidate_id: this.candidate.candidate_id, content_hash: this.candidate.content_hash, confirmed: true })
        this.candidate = { ...this.candidate, status: 'pending_review', reason: '已提交审核，尚未进入知识库；不要据此自行用药。' }
      } catch (error) { uni.showToast({ title: error?.message || '提交失败，请重新查找候选', icon: 'none' }) }
      finally { this.importing = false }
    }
  }
}
</script>

<style scoped>
.page { padding: 32rpx; padding-top: calc(var(--status-bar-height) + 32rpx); background: #F4F7F5; min-height: 100vh; }
.card { margin-top: 24rpx; padding: 28rpx; border-radius: 20rpx; background: white; border: 1rpx solid #DDE7E1; }
.title { font-size: 34rpx; font-weight: bold; color: #17231F; }
text { display: block; margin-bottom: 16rpx; line-height: 1.6; word-break: break-all; }
button { margin-top: 16rpx; font-size: 28rpx; }
input { padding: 24rpx; background: #F4F7F5; }
.excerpt { margin-top: 24rpx; padding-top: 20rpx; border-top: 1rpx solid #DDE7E1; }
</style>
