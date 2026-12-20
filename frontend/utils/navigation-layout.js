export function navigationLayout(platform) {
  const info = typeof platform.getWindowInfo === 'function'
    ? platform.getWindowInfo() : platform.getSystemInfoSync()
  const systemInfo = info.statusBarHeight > 0 || typeof platform.getSystemInfoSync !== 'function'
    ? info : platform.getSystemInfoSync()
  const statusHeight = Number(systemInfo.statusBarHeight)
  const status = Number.isFinite(statusHeight) && statusHeight > 0 ? statusHeight : 20
  let menu
  // #ifdef MP-WEIXIN
  menu = platform.getMenuButtonBoundingClientRect?.()
  // #endif
  const valid = menu && menu.width > 0 && menu.height > 0 && menu.top >= status && menu.left > info.windowWidth / 2 && menu.right > menu.left && menu.right <= info.windowWidth
  const row = valid ? menu.height + 2 * (menu.top - status) : 44
  const reserve = valid ? info.windowWidth - menu.left + 8 : 0
  return { status, row, reserve }
}
