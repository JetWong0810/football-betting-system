// 投注贴"已读"记录: 每个账号单独记到哪条帖子(发帖时间戳)。本机浏览器存储, 读写失败就当没读过/不记。
const KEY = 'tweets_seen_map'
const LEGACY_KEY = 'tweets_seen_ts'   // 旧版整体已读时间戳, 升级后沿用, 免得所有账号都冒红点

function readMap() {
  try {
    const v = uni.getStorageSync(KEY)
    return v && typeof v === 'object' ? v : {}
  } catch (e) { return {} }
}
function legacySeen() {
  try { return Number(uni.getStorageSync(LEGACY_KEY)) || 0 } catch (e) { return 0 }
}

export function seenOf(account) {
  const m = readMap()
  return account in m ? Number(m[account]) || 0 : legacySeen()
}

export function markSeen(account, ts) {
  if (!account || !ts) return
  const m = readMap()
  const cur = account in m ? Number(m[account]) || 0 : legacySeen()
  if (ts <= cur) return
  m[account] = ts
  try { uni.setStorageSync(KEY, m) } catch (e) { /* ignore */ }
}

// latest: { 账号: 最新投注贴时间戳 } -> { 账号: 是否有没看过的新帖 }
export function unseenMap(latest) {
  const out = {}
  for (const [a, ts] of Object.entries(latest || {})) out[a] = Number(ts) > seenOf(a)
  return out
}
