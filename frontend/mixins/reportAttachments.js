import { API_CONFIG } from '@/config/api.config.js'
import { uploadPhoto, uploadReportFile } from '@/services/modules/upload.service.js'

export default {
  methods: {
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
    }
  }
}
