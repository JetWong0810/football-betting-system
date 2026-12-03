<template>
  <view class="cm-page">
    <view class="cm-top">
      <view class="cm-note">不在竞彩和北单里的比赛也能分析:输入球队名(中文或英文都行,例如"浦项铁人""Al Ahly"),选一场开始聊天。数据来自 API-Football,盘口是接口里多家公司的当前赔率,新闻、战意等靠联网搜索。</view>
      <view class="cm-search">
        <input v-model="q" class="cm-input" placeholder="输入球队名,例如 浦项铁人 / Liverpool" confirm-type="search" @confirm="doSearch" />
        <text class="cm-go" :class="{ off: searching }" @tap="doSearch">{{ searching ? '搜索中…' : '搜索' }}</text>
      </view>
    </view>

    <scroll-view class="cm-list" scroll-y>
      <view class="cm-inner">
        <view v-if="searched">
          <text class="cm-sec">搜索结果</text>
          <view v-if="searching" class="cm-state">搜索中(约几秒)…</view>
          <view v-else-if="errText" class="cm-state">{{ errText }}</view>
          <view v-else-if="!teams.length" class="cm-state">没有找到这支球队,换个写法试试(英文名更准)</view>
          <view v-for="t in teams" :key="t.teamId" class="cm-team">
            <view class="cm-team-h">
              <text class="cm-team-n">{{ t.cn || t.name }}</text>
              <text v-if="t.cn" class="cm-team-e">{{ t.name }}</text>
              <text v-if="t.country" class="cm-team-c">{{ t.country }}</text>
            </view>
            <view v-if="!t.fixtures.length" class="cm-state small">没有查到近期和未来的比赛</view>
            <view v-for="f in orderFixtures(t.fixtures)" :key="f.fixtureId" class="cm-card" @tap="openFixture(f)">
              <view class="cm-row1">
                <text class="cm-lg">{{ f.league }}</text>
                <text class="cm-time">{{ f.kickoff }}</text>
                <text class="cm-st" :class="stClass(f.status)">{{ stText(f) }}</text>
              </view>
              <view class="cm-row2">
                <text class="cm-name">{{ f.homeCn || f.home }}</text>
                <text class="cm-vs">vs</text>
                <text class="cm-name r">{{ f.awayCn || f.away }}</text>
              </view>
            </view>
          </view>
        </view>

        <text class="cm-sec">我的自选比赛</text>
        <view v-if="loadingMine" class="cm-state">读取中…</view>
        <view v-else-if="!mine.length" class="cm-state">还没有聊过的自选比赛</view>
        <view v-for="m in mine" :key="m.matchId" class="cm-card" @tap="openMine(m)">
          <view class="cm-row1">
            <text class="cm-lg">{{ m.league }}</text>
            <text class="cm-time">{{ m.kickoff }}</text>
            <text class="cm-st" :class="stClass(m.status)">{{ stText(m) }}</text>
            <text class="cm-turn">聊过 {{ m.turns }} 条</text>
          </view>
          <view class="cm-row2">
            <text class="cm-name">{{ m.homeCn || m.home }}</text>
            <text class="cm-vs">vs</text>
            <text class="cm-name r">{{ m.awayCn || m.away }}</text>
          </view>
          <view v-if="verdictSegs(m).length" class="cm-ai">
            <text class="cm-ai-l">AI倾向</text>
            <view v-for="s in verdictSegs(m)" :key="s.k" class="cm-ai-seg">
              <text class="cm-ai-k">{{ s.k }}</text>
              <text class="cm-ai-v" :class="{ none: s.none }">{{ s.text }}</text>
              <text v-if="s.res" class="cm-ai-res" :class="s.cls">{{ s.res }}</text>
            </view>
          </view>
        </view>
      </view>
    </scroll-view>
  </view>
</template>

<script setup>
import { ref } from 'vue'
import { onLoad, onShow } from '@dcloudio/uni-app'
import { requireAuth } from '@/utils/auth'
import { request } from '@/utils/http'

const q = ref('')
const teams = ref([])
const searched = ref(false)
const searching = ref(false)
const errText = ref('')
const mine = ref([])
const loadingMine = ref(false)
const opening = ref(false)

async function doSearch() {
  const s = q.value.trim()
  if (s.length < 2 || searching.value) return
  searched.value = true
  searching.value = true
  errText.value = ''
  try {
    const r = await request({ url: '/api/custom-match/search', data: { q: s }, timeout: 60000 })
    teams.value = r.teams || []
  } catch (e) {
    teams.value = []
    errText.value = '搜索失败,稍后再试'
  } finally {
    searching.value = false
  }
}

// 未来的比赛在前(近的先), 已结束的放后面(新的先)
function orderFixtures(list) {
  const done = (f) => ['FT', 'AET', 'PEN', 'CANC', 'PST', 'ABD'].includes(f.status)
  const up = (list || []).filter((f) => !done(f)).sort((a, b) => a.ts - b.ts)
  const past = (list || []).filter(done).sort((a, b) => b.ts - a.ts)
  return [...up, ...past]
}
function stText(f) {
  if (f.status === 'NS' || f.status === 'TBD') return '未开赛'
  if (['FT', 'AET', 'PEN'].includes(f.status)) return f.score ? `完赛 ${f.score}` : '完赛'
  if (['PST', 'CANC', 'ABD'].includes(f.status)) return '延期/取消'
  return '进行中' + (f.score ? ` ${f.score}` : '')
}
function stClass(s) {
  if (['FT', 'AET', 'PEN'].includes(s)) return 'done'
  if (s === 'NS' || s === 'TBD') return 'todo'
  return 'live'
}

function goChat(m) {
  const qs = [
    `matchId=${encodeURIComponent(m.matchId)}`,
    `home=${encodeURIComponent(m.homeCn || m.home)}`,
    `away=${encodeURIComponent(m.awayCn || m.away)}`,
    `league=${encodeURIComponent(m.league || '')}`,
    `time=${encodeURIComponent(m.kickoff || '')}`,
  ].join('&')
  uni.navigateTo({ url: `/pages/predict/match-chat?${qs}` })
}

async function openFixture(f) {
  if (opening.value) return
  opening.value = true
  uni.showLoading({ title: '打开比赛…', mask: true })
  try {
    const m = await request({ url: '/api/custom-match/open', method: 'POST', data: { fixtureId: f.fixtureId }, timeout: 40000 })
    uni.hideLoading()
    goChat(m)
  } catch (e) {
    uni.hideLoading()
    uni.showToast({ title: '打开失败', icon: 'none' })
  } finally {
    opening.value = false
  }
}
function openMine(m) { goChat(m) }

const fmtHc = (n) => {
  if (n == null) return ''
  const v = Math.round(Number(n) * 100) / 100
  return v === 0 ? '0' : (v > 0 ? '+' : '') + v
}
function verdictSegs(m) {
  const c = m.verdict || {}
  const out = []
  const tail = (x) => (x.strength ? '·' + x.strength : '')
  const resOf = (x) => (x.late ? { res: '开赛后', cls: 'push' } : x.result ? { res: x.result, cls: x.result === '命中' ? 'hit' : x.result === '未中' ? 'miss' : 'push' } : {})
  if (c.ah) {
    const x = c.ah
    const team = x.pickHome == null ? '' : x.pickHome ? (m.homeCn || m.home) : (m.awayCn || m.away)
    out.push({ k: '让球', text: x.pickHome == null ? x.pick : `${x.pick} ${team} ${fmtHc(x.line)}${tail(x)}`, none: x.pick === '不确定', ...resOf(x) })
  }
  if (c.ou) {
    const x = c.ou
    out.push({ k: '大小球', text: x.line == null || x.pick === '不确定' ? x.pick : `${x.pick} ${x.line}${tail(x)}`, none: x.pick === '不确定', ...resOf(x) })
  }
  return out
}

async function loadMine() {
  loadingMine.value = true
  try {
    const r = await request({ url: '/api/custom-match/list', timeout: 40000 })
    mine.value = r.items || []
  } catch (e) {
    mine.value = []
  } finally {
    loadingMine.value = false
  }
}

onLoad(() => { if (!requireAuth()) return })
onShow(() => { if (requireAuth()) loadMine() })
</script>

<style lang="scss" scoped>
.cm-page { display: flex; flex-direction: column; height: calc(100vh - var(--window-top, 0px) - var(--window-bottom, 0px)); background: #f0fdf9; }
.cm-top { flex-shrink: 0; background: #fff; border-bottom: 1rpx solid #e2e8f0; padding: 14rpx 24rpx 16rpx; }
.cm-note { font-size: 21rpx; color: #64748b; line-height: 1.5; margin-bottom: 12rpx; }
.cm-search { display: flex; gap: 12rpx; align-items: center; }
.cm-input { flex: 1; height: 68rpx; padding: 0 20rpx; font-size: 26rpx; border: 1rpx solid #cbd5e1; border-radius: 6rpx; background: #f8fafc; }
.cm-go { font-size: 25rpx; color: #fff; background: #0d9488; padding: 14rpx 28rpx; border-radius: 6rpx; &.off { opacity: 0.6; } }
.cm-list { flex: 1; min-height: 0; }
.cm-inner { padding: 8rpx 24rpx 60rpx; }
.cm-sec { display: block; font-size: 24rpx; font-weight: 700; color: #0f766e; margin: 20rpx 0 12rpx; }
.cm-state { text-align: center; color: #94a3b8; font-size: 24rpx; padding: 36rpx 0; &.small { padding: 14rpx 0; font-size: 22rpx; text-align: left; } }
.cm-team { margin-bottom: 8rpx; }
.cm-team-h { display: flex; align-items: baseline; gap: 14rpx; margin: 8rpx 0 10rpx; }
.cm-team-n { font-size: 27rpx; font-weight: 700; color: #0f172a; }
.cm-team-e { font-size: 21rpx; color: #64748b; }
.cm-team-c { font-size: 20rpx; color: #94a3b8; }
.cm-card { background: #fff; border: 1rpx solid #e2e8f0; border-radius: 6rpx; padding: 18rpx 22rpx; margin-bottom: 14rpx; box-shadow: 0 2rpx 10rpx rgba(15, 23, 42, 0.04); &:active { background: #fafffe; } }
.cm-row1 { display: flex; align-items: center; gap: 14rpx; }
.cm-lg { font-size: 21rpx; color: #0f766e; font-weight: 600; max-width: 300rpx; }
.cm-time { font-size: 21rpx; color: #475569; }
.cm-st { font-size: 20rpx; padding: 0 10rpx; border-radius: 6rpx; &.todo { color: #0f766e; background: #f0fdfa; } &.live { color: #b45309; background: #fef3c7; } &.done { color: #64748b; background: #f1f5f9; } }
.cm-turn { margin-left: auto; font-size: 20rpx; color: #94a3b8; }
.cm-row2 { display: flex; align-items: center; margin: 10rpx 0 4rpx; }
.cm-name { flex: 1; font-size: 27rpx; color: #0f172a; font-weight: 600; &.r { text-align: right; } }
.cm-vs { font-size: 22rpx; color: #94a3b8; margin: 0 16rpx; }
.cm-ai { display: flex; align-items: center; flex-wrap: wrap; gap: 8rpx 16rpx; margin-top: 10rpx; padding: 8rpx 12rpx; background: #f0fdfa; border-radius: 6rpx; font-size: 22rpx; }
.cm-ai-l { font-size: 20rpx; color: #0f766e; font-weight: 700; }
.cm-ai-seg { display: flex; align-items: center; gap: 6rpx; }
.cm-ai-k { color: #94a3b8; }
.cm-ai-v { font-weight: 600; color: #0f172a; &.none { color: #94a3b8; font-weight: 500; } }
.cm-ai-res { padding: 0 8rpx; border-radius: 6rpx; font-size: 20rpx; font-weight: 600; &.hit { color: #059669; background: #d1fae5; } &.miss { color: #dc2626; background: #fee2e2; } &.push { color: #64748b; background: #e2e8f0; } }
</style>
