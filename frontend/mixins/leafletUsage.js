import { discoverLeaflet, previewLeafletSource as previewLeafletSourceApi } from '@/services/modules/leaflet.service.js'

function identity(medicine) {
  return {
    generic_name: String(medicine.name || '').trim(),
    specification: String(medicine.specification || '').trim(),
    manufacturer: String(medicine.manufacturer || '').trim(),
    approval_number: String(medicine.approval_number || '').trim()
  }
}

export default {
  data() {
    return { leafletUsage: null, leafletUsageLoading: false, leafletUsageError: '', leafletUsageRequest: 0, leafletUsageLookupKey: '' }
  },
  computed: {
    leafletUsageIdentityKey() { return JSON.stringify(identity(this.medicine)) },
    leafletUsageFallback() {
      if (String(this.medicine.dose || '').trim() || !this.leafletUsage
        || this.leafletUsage.identityKey !== this.leafletUsageIdentityKey) return null
      return this.leafletUsage
    }
  },
  watch: {
    leafletUsageIdentityKey(value) {
      if (value !== this.leafletUsageLookupKey) this.resetLeafletUsage()
    }
  },
  onUnload() { this.resetLeafletUsage() },
  methods: {
    resetLeafletUsage() {
      this.leafletUsageRequest += 1
      this.leafletUsage = null
      this.leafletUsageLoading = false
      this.leafletUsageError = ''
      this.leafletUsageLookupKey = ''
    },
    async lookupLeafletUsage() {
      this.resetLeafletUsage()
      const request = this.leafletUsageRequest
      const expected = identity(this.medicine)
      const key = JSON.stringify(expected)
      this.leafletUsageLookupKey = key
      const current = () => request === this.leafletUsageRequest && key === this.leafletUsageIdentityKey
      if (!expected.generic_name) return
      this.leafletSourceLinks = []
      this.leafletUsageLoading = true
      try {
        const discovery = await discoverLeaflet(expected)
        if (!current()) return
        const links = Array.isArray(discovery.source_links) ? discovery.source_links : []
        this.leafletSourceLinks = links
        if (!expected.specification || !expected.manufacturer) {
          this.leafletUsageError = '已自动查找来源；请补全并核对规格和厂家后重新查询，暂不显示未核实的用法用量。'
          return
        }
        const sources = [...new Map(links.filter(link => link && typeof link.url === 'string'
          && link.url.startsWith('https://')).map(link => [link.url, link])).values()].slice(0, 3)
        if (!sources.length) {
          this.leafletUsageError = '未找到可核对的说明书来源，未生成用法；请手动查询原说明书。'
          return
        }
        let failures = 0
        for (const source of sources) {
          let preview
          try {
            preview = await previewLeafletSourceApi({
              genericName: expected.generic_name, specification: expected.specification,
              manufacturer: expected.manufacturer, approvalNumber: expected.approval_number,
              sourceUrl: source.url
            })
          } catch (error) {
            if (!current()) return
            failures += 1
            continue
          }
          if (!current()) return
          if (!preview || typeof preview !== 'object') continue
          const matched = Array.isArray(preview.matchedFields) ? preview.matchedFields : []
          const missing = Array.isArray(preview.missingFields) ? preview.missingFields : []
          const required = ['通用名', '规格', '厂家', ...(expected.approval_number ? ['批准文号'] : [])]
          const usage = typeof preview.sections?.['用法用量'] === 'string' ? preview.sections['用法用量'].trim() : ''
          if (!['verified', 'partial'].includes(preview.identityStatus)
            || !Array.isArray(preview.missingFields)
            || !Array.isArray(preview.conflictingFields) || preview.conflictingFields.length
            || !required.every(field => matched.includes(field) && !missing.includes(field)) || !usage
            || preview.genericName !== expected.generic_name
            || typeof preview.sourceUrl !== 'string' || !preview.sourceUrl.startsWith('https://')) continue
          this.leafletUsage = {
            text: usage, sourceUrl: preview.sourceUrl, sourceTitle: preview.sourceTitle || source.title || '说明书来源',
            identityKey: key, specification: expected.specification, manufacturer: expected.manufacturer,
            identityStatus: preview.identityStatus
          }
          return
        }
        this.leafletUsageError = failures === sources.length
          ? '说明书来源读取失败，未生成用法；请稍后重试或手动核对原文。'
          : '未找到药名、规格、厂家均匹配且包含用法用量的来源；未自动显示未核实用法。'
      } catch (error) {
        if (current()) this.leafletUsageError = error?.message || '自动查询说明书失败，请稍后重试。'
      } finally {
        if (current()) this.leafletUsageLoading = false
      }
    }
  }
}
