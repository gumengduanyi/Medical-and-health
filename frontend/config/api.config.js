export const ENV = {
  DEV: 'development',
  PROD: 'production'
}

export const IS_DEVELOPMENT = process.env.NODE_ENV === 'development'

export const API_CONFIG = {
  baseURL: IS_DEVELOPMENT ? 'http://127.0.0.1:18000/api' : 'http://172.20.10.2:8000/api',
  timeout: 15000,
  aiTimeout: 180000,
  uploadTimeout: 600000,
  ocrMaxSide: 2400
}

export const API_ENDPOINTS = {
  ocr: {
    scanReport: '/ocr/reports/scan',
    scanMedicine: '/ocr/medicines/scan',
    job: '/ocr/jobs/:id',
    confirm: '/ocr/confirm'
  },
  upload: {
    photo: '/upload/photo',
    file: '/upload/file'
  },
  report: {
    list: '/reports',
    detail: '/reports/:id',
    export: '/reports/:id/export',
    create: '/reports',
    update: '/reports/:id',
    remove: '/reports/:id'
  },
  visit: {
    list: '/visits',
    detail: '/visits/:id',
    create: '/visits',
    update: '/visits/:id',
    remove: '/visits/:id'
  },
  health: {
    profile: '/health/profile',
    records: '/health/records',
    metrics: '/health/metrics',
    score: '/health/score'
  },
  medicine: {
    list: '/medicines',
    search: '/medicines/search',
    detail: '/medicines/:id',
    batches: '/medicines/:id/batches',
    restock: '/medicines/:id/restock',
    create: '/medicines',
    update: '/medicines/:id',
    remove: '/medicines/:id'
  },
  ai: {
    chat: '/ai/chat',
    advice: '/ai/advice'
  },
  workflow: {
    verify: '/workflows/verify',
    cabinet: '/workflows/cabinet',
    trends: '/workflows/trends'
  },
  leaflet: {
    discover: '/leaflets/auto-discover',
    drafts: '/leaflets/drafts',
    importBaike: '/leaflets/import-baike',
    list: '/leaflets',
    approve: '/leaflets/:id/approve'
  },
  auth: {
    wechatLogin: '/auth/wechat-login',
    me: '/auth/me',
    refresh: '/auth/refresh',
    logout: '/auth/logout'
  }
}
