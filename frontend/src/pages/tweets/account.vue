<template>
  <view class="ac-page">
    <view class="ac-top">
      <text class="ac-title">@{{ account }}</text>
      <view v-if="st" class="ac-sum">
        <view class="ac-hero" :style="{ '--c': tier(st.d7.rate).c }">
          <text class="ac-hv">{{ st.d7.rate === null ? '-' : st.d7.rate }}<text v-if="st.d7.rate !== null" class="ac-hp">%</text></text>
          <text class="ac-hk">7 天命中率</text>
        </view>
        <view class="ac-cells">
          <view class="ac-cell"><text class="ac-v">{{ st.d30.rate === null ? '-' : st.d30.rate + '%' }}</text><text class="ac-k">30 天</text></view>
          <view class="ac-cell"><text class="ac-v">{{ st.all.rate === null ? '-' : st.all.rate + '%' }}</text><text class="ac-k">全部 {{ st.all.decided }} 场</text></view>
          <view class="ac-cell"><text class="ac-v" :class="st.all.profit >= 0 ? 'up' : 'down'">{{ (st.all.profit > 0 ? '+' : '') + st.all.profit }}</text><text class="ac-k">每注{{ st.stake }}盈亏</text></view>
        </view>
      </view>
      <view v-if="st && st.sequence.length" class="ac-seqwrap">
        <view class="ac-seq">
          <text v-for="(s, k) in seqShown" :key="k" class="ac-dot" :class="[s.r, { half: s.half, last: k === seqShown.length - 1 }]">{{ SEQ[s.r] }}</text>
        </view>
        <view v-if="st.sequence.length > SEQ_ROW" class="ac-seqtog" @tap="toggleSeq">
          <text>{{ seqOpen ? '收起' : '展开全部 ' + st.sequence.length + ' 场' }}</text>
        </view>
      </view>
      <view v-if="st && st.view" class="ac-view">
        <text class="ac-view-t">{{ rangeLabel }}</text>
        <text v-if="st.view.decided" class="ac-view-v">{{ st.view.win }}赢{{ st.view.loss }}输 · 命中率 <text :class="st.view.rate >= 50 ? 'up' : 'down'">{{ st.view.rate }}%</text> · 盈亏 <text :class="st.view.profit >= 0 ? 'up' : 'down'">{{ (st.view.profit > 0 ? '+' : '') + st.view.profit }}</text></text>
        <text v-else class="ac-view-v">这个范围内还没有已出结果的投注</text>
      </view>
      <view v-if="st && st.post && st.post.multi" class="ac-view">
        <text class="ac-view-t">按帖子</text>
        <text class="ac-view-v">{{ st.post.n }} 帖 · 全中 {{ st.post.hit }} · 有失 {{ st.post.miss }} · 待定 {{ st.post.pending }} · 全中率 <text :class="st.post.rate !== null && st.post.rate >= 50 ? 'up' : 'down'">{{ st.post.rate === null ? '-' : st.post.rate + '%' }}</text> · 场均 {{ st.post.avg }} 场</text>
      </view>
      <view v-if="st" class="ac-strk">
        <text class="ac-pill" :class="st.cur && st.cur.type === 'W' ? 'up' : 'down'">当前{{ curText(st.cur) }}</text>
        <text class="ac-pill down">最长连输 {{ st.maxLoss }}</text>
        <text class="ac-pill up">最长连赢 {{ st.maxWin }}</text>
        <text v-if="st.needManual" class="ac-pill warn">待结算 {{ st.needManual }}</text>
        <text v-if="st.pending" class="ac-pill warn">待结果 {{ st.pending }}</text>
        <text v-if="st.del && st.del.n" class="ac-pill delt">已删帖 {{ st.del.n }}(赢{{ st.del.win }} 输{{ st.del.loss }}<text v-if="st.del.wait"> 待{{ st.del.wait }}</text>)</text>
      </view>
      <view class="ac-tabs">
        <view class="ac-seg">
          <text v-for="t in RANGES" :key="t.d" class="ac-tab" :class="{ on: days === t.d }" @tap="setDays(t.d)">{{ t.n }}</text>
        </view>
        <view class="ac-seg">
          <text v-for="t in SPORTS" :key="t.s" class="ac-tab" :class="{ on: sport === t.s }" @tap="setSport(t.s)">{{ t.n }}</text>
        </view>
        <text class="ac-chk" :class="{ on: onlyDel }" @tap="toggleDel">已删除</text>
      </view>
      <view v-if="st && st.post && st.post.multi" class="ac-modes">
        <view class="ac-seg">
          <text class="ac-tab" :class="{ on: mode === 'bet' }" @tap="mode = 'bet'">按投注</text>
          <text class="ac-tab" :class="{ on: mode === 'post' }" @tap="mode = 'post'">按帖子</text>
        </view>
        <text class="ac-modes-hint">{{ mode === 'post' ? '一张帖子里每场分别计中/失' : '一场比赛算一次投注' }}</text>
      </view>
    </view>

    <scroll-view class="ac-list" scroll-y refresher-enabled :refresher-triggered="refreshing" @refresherrefresh="onRefresh">
      <view class="ac-inner">
        <view v-if="loading && !bets.length && !posts.length" class="ac-state">加载中…</view>
        <view v-else-if="errText" class="ac-state">{{ errText }}</view>
        <template v-else-if="mode === 'post'">
          <view v-if="!posts.length" class="ac-state">这个范围内还没有投注</view>
          <view v-for="p in posts" :key="p.postId" class="ac-card pc-card" :class="{ gone: p.deleted }" @tap="openPostId(p.postId)">
            <view class="ac-row1">
              <text class="ac-time">{{ p.time }}</text>
              <text v-if="p.n > 1" class="ac-tag">含 {{ p.n }} 场</text>
              <text v-if="p.deleted" class="ac-tag del">已删除</text>
              <text class="ac-chip" :class="postChip(p)">{{ p.stateZh }}</text>
            </view>
            <view class="pc-nums">
              <text class="pc-n win">中 {{ p.win }}</text>
              <text class="pc-n loss">失 {{ p.loss }}</text>
              <text v-if="p.push" class="pc-n push">和 {{ p.push }}</text>
              <text v-if="p.pending" class="pc-n pend">待结果 {{ p.pending }}</text>
              <text v-if="p.manual" class="pc-n pend">待结算 {{ p.manual }}</text>
              <text v-if="p.win + p.loss" class="pc-rate">命中 {{ p.win + '/' + (p.win + p.loss) }}</text>
            </view>
            <view v-for="bb in betsOf(p.postId)" :key="bb.betKey" class="pc-row">
              <text class="pc-row-t">{{ bb.title }}</text>
              <text class="pc-row-s" :class="'st-' + bb.state">{{ bb.stateZh }}</text>
            </view>
            <view class="ac-act">
              <text class="ac-btn go" @tap.stop="openPostId(p.postId)">查看帖子</text>
            </view>
          </view>
        </template>
        <template v-else>
        <view v-if="!bets.length" class="ac-state">这个范围内还没有投注</view>

        <view v-for="b in bets" :key="b.postId + b.betKey" class="ac-card" :class="{ warn: b.state === 'manual', gone: b.deleted, void: b.state === 'void' }" @tap="openPost(b)">
          <view class="ac-row1">
            <text class="ac-time">{{ b.time }}</text>
            <text v-if="b.legs.length > 1" class="ac-tag">串关</text>
            <text v-if="b.source !== 'auto'" class="ac-tag man">手动</text>
            <text v-if="b.deleted" class="ac-tag del">已删除</text>
            <text class="ac-chip" :class="'st-' + b.state">{{ b.stateZh }}</text>
          </view>
          <text class="ac-name">{{ b.title }}<text v-if="b.odds" class="ac-odds"> @{{ b.odds }}</text></text>
          <view v-for="(l, i) in b.legs" :key="i" class="ac-leg">
            <text class="ac-leg-m" v-if="b.legs.length > 1 || l.match !== b.title">{{ l.match }}</text>
            <text class="ac-leg-t">{{ l.text }}</text>
            <text v-if="l.koBj" class="ac-leg-ko">开赛 {{ l.koBj }}</text>
            <text v-if="l.score && done(l.state)" class="ac-leg-s">比分 {{ l.score }}</text>
            <text class="ac-leg-c" :class="'st-' + l.state">{{ l.stateZh }}</text>
          </view>
          <view class="ac-act">
            <text class="ac-btn go" @tap.stop="openPost(b)">查看帖子</text>
            <text class="ac-btn" :class="{ pri: needs(b) }" @tap.stop="settle(b)">{{ needs(b) ? '去结算' : '修改结算' }}</text>
          </view>
        </view>
        </template>
        <view class="ac-note">一张投注单的多场算一次投注;同一场的多个玩法是"且",全部猜中才算赢。被作者删除的帖子照常保留、计入统计并标"已删除";同一投注重复发布、赛后转发只算最早一次;赛后发布的不显示。手动结算优先于自动判定;作废的投注不参与任何统计。</view>
      </view>
    </scroll-view>
  </view>
</template>

<script setup>
import { computed, ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { requireAuth } from '@/utils/auth'
import { request } from '@/utils/http'

const account = ref('')
const st = ref(null)
const bets = ref([])
const posts = ref([])
const mode = ref('bet')
const days = ref(0)
const sport = ref('')
const onlyDel = ref(false)
const loading = ref(false)
const refreshing = ref(false)
const errText = ref('')
const SEQ = { W: '赢', L: '输', P: '和' }
const SEQ_ROW = 16
let seqPref = false
try { seqPref = uni.getStorageSync('ac_seq_open') === '1' } catch (e) { /* 取不到就用默认收起 */ }
const seqOpen = ref(seqPref)
const seqShown = computed(() => {
  const a = (st.value && st.value.sequence) || []
  return seqOpen.value ? a : a.slice(-SEQ_ROW)
})
function toggleSeq() {
  seqOpen.value = !seqOpen.value
  try { uni.setStorageSync('ac_seq_open', seqOpen.value ? '1' : '0') } catch (e) { /* ignore */ }
}
const RANGES = [{ d: 7, n: '7天' }, { d: 30, n: '30天' }, { d: 0, n: '全部' }]
const SPORTS = [{ s: '', n: '全部' }, { s: 'football', n: '足球' }, { s: 'basketball', n: '篮球' }]
const RES_KEYS = ['hit', 'hhit', 'push', 'hmiss', 'miss']
const PICK_KEYS = [...RES_KEYS, 'void']

const tier = (r) => (r === null || r === undefined ? { c: '#94a3b8' } : r >= 65 ? { c: '#dc2626' } : r >= 50 ? { c: '#d97706' } : { c: '#16a34a' })
const curText = (c) => (c ? (c.type === 'W' ? '连赢 ' : '连输 ') + c.len : ' -')
const needs = (b) => b.state === 'manual' || b.state === 'pending'
const rangeLabel = computed(() => (days.value ? `近${days.value}天` : '全部时间') + (sport.value === 'football' ? ' · 足球' : sport.value === 'basketball' ? ' · 篮球' : '') + (onlyDel.value ? ' · 已删除' : ''))
const openPost = (b) => uni.navigateTo({ url: `/pages/tweets/list?post=${encodeURIComponent(b.postId)}` })
const openPostId = (id) => uni.navigateTo({ url: `/pages/tweets/list?post=${encodeURIComponent(id)}` })
const betMap = computed(() => { const m = {}; for (const b of bets.value) (m[b.postId] || (m[b.postId] = [])).push(b); return m })
const betsOf = (id) => betMap.value[id] || []
const postChip = (p) => 'st-' + (p.state === 'hit' ? 'hit' : p.state === 'miss' ? 'miss' : p.state === 'pending' ? 'pending' : 'push')
const done = (s) => RES_KEYS.includes(s)

async function load() {
  if (loading.value) return
  loading.value = true
  errText.value = ''
  try {
    const r = await request({ url: `/api/tweets/rank/${encodeURIComponent(account.value)}`, data: { days: days.value, sport: sport.value, deleted: onlyDel.value ? 1 : 0 }, timeout: 30000 })
    st.value = r.stats
    bets.value = r.bets || []
    posts.value = r.posts || []
  } catch (e) {
    errText.value = '加载失败,稍后再试'
  } finally {
    loading.value = false
  }
}
function setDays(d) { if (days.value !== d) { days.value = d; load() } }
function toggleDel() { onlyDel.value = !onlyDel.value; load() }
function setSport(s) { if (sport.value !== s) { sport.value = s; load() } }
async function onRefresh() { refreshing.value = true; await load(); refreshing.value = false }

function settle(b) {
  const list = ['赢', '赢半', '和', '输半', '输', '作废(不参与统计)']
  if (b.source !== 'auto') list.push('取消手动判定')
  uni.showActionSheet({
    itemList: list,
    success: async ({ tapIndex }) => {
      const result = tapIndex < PICK_KEYS.length ? PICK_KEYS[tapIndex] : null
      try {
        await request({ url: '/api/tweets/bet-result', method: 'POST', data: { postId: b.postId, betKey: b.betKey, result }, timeout: 15000 })
        uni.showToast({ title: result ? '已判定' : '已取消', icon: 'none' })
        load()
      } catch (e) {
        uni.showToast({ title: '保存失败,稍后再试', icon: 'none' })
      }
    }
  })
}

onLoad((q) => {
  account.value = decodeURIComponent((q && q.account) || '')
  if (requireAuth() && account.value) load()
})
</script>

<style lang="scss" scoped>
.ac-page { display: flex; flex-direction: column; height: calc(100vh - var(--window-top, 0px) - var(--window-bottom, 0px)); background: #f5f7f9; }
.ac-top { flex-shrink: 0; background: #fff; padding: 20rpx 28rpx 18rpx; box-shadow: 0 1rpx 0 rgba(15, 23, 42, 0.06); }
.ac-title { display: block; font-size: 34rpx; font-weight: 800; color: #0f172a; }
.ac-sum { display: flex; align-items: center; margin-top: 20rpx; }
.ac-hero { width: 220rpx; flex-shrink: 0; display: flex; flex-direction: column; }
.ac-hv { font-size: 60rpx; font-weight: 800; line-height: 1; color: var(--c); letter-spacing: -1rpx; }
.ac-hp { font-size: 26rpx; font-weight: 700; margin-left: 2rpx; }
.ac-hk { font-size: 19rpx; color: #94a3b8; margin-top: 10rpx; }
.ac-cells { flex: 1; display: flex; border-left: 1rpx solid #eef2f6; }
.ac-cell { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center; }
.ac-v { font-size: 28rpx; font-weight: 700; color: #1e293b; &.up { color: #dc2626; } &.down { color: #16a34a; } }
.ac-k { font-size: 18rpx; color: #94a3b8; margin-top: 8rpx; white-space: nowrap; }
.ac-seq { display: flex; flex-wrap: wrap; gap: 8rpx; }
.ac-seqwrap { margin-top: 22rpx; }
.ac-seqtog { margin-top: 12rpx; font-size: 22rpx; color: #0f9488; font-weight: 600; text-align: center; padding: 8rpx 0; background: #f8fafc; border-radius: 6rpx; }
.ac-dot { width: 34rpx; height: 34rpx; line-height: 34rpx; text-align: center; border-radius: 6rpx; font-size: 19rpx; font-weight: 700; box-sizing: border-box;
  &.W { color: #dc2626; background: #fef2f2; } &.L { color: #16a34a; background: #f0fdf4; } &.P { color: #64748b; background: #f1f5f9; }
  &.last.W { color: #fff; background: #dc2626; } &.last.L { color: #fff; background: #16a34a; } &.last.P { color: #fff; background: #94a3b8; }
  &.half { border: 2rpx dashed currentColor; line-height: 30rpx; } }
.ac-strk { display: flex; flex-wrap: wrap; gap: 10rpx; margin-top: 18rpx; }
.ac-pill { font-size: 20rpx; font-weight: 600; color: #64748b; background: #f8fafc; border-radius: 6rpx; padding: 4rpx 14rpx;
  &.up { color: #dc2626; background: #fef2f2; } &.down { color: #16a34a; background: #f0fdf4; }
  &.warn { color: #b45309; background: #fffbeb; } &.delt { color: #dc2626; background: #fff; border: 1rpx solid #fecaca; } }
.ac-tabs { display: flex; align-items: center; gap: 16rpx; margin-top: 22rpx; }
.ac-seg { display: flex; background: #f1f5f9; border-radius: 6rpx; padding: 4rpx; flex-shrink: 0; }
.ac-tab { font-size: 22rpx; color: #64748b; padding: 6rpx 20rpx; border-radius: 6rpx; white-space: nowrap; &.on { color: #0f766e; background: #fff; font-weight: 700; box-shadow: 0 1rpx 4rpx rgba(15, 23, 42, 0.1); } }
.ac-chk { margin-left: auto; font-size: 22rpx; color: #64748b; padding: 10rpx 20rpx; border-radius: 6rpx; border: 1rpx solid #e2e8f0; white-space: nowrap; flex-shrink: 0; &.on { color: #dc2626; background: #fef2f2; border-color: #fecaca; font-weight: 700; } }

.ac-modes { display: flex; align-items: center; gap: 14rpx; margin-top: 12rpx; }
.ac-modes-hint { font-size: 19rpx; color: #94a3b8; }
.pc-nums { display: flex; flex-wrap: wrap; align-items: center; gap: 8rpx 14rpx; margin-top: 12rpx; }
.pc-n { font-size: 22rpx; font-weight: 700; border-radius: 6rpx; padding: 2rpx 12rpx; &.win { color: #dc2626; background: #fef2f2; } &.loss { color: #16a34a; background: #f0fdf4; } &.push { color: #64748b; background: #f1f5f9; } &.pend { color: #b45309; background: #fffbeb; } }
.pc-rate { margin-left: auto; font-size: 21rpx; color: #64748b; }
.pc-row { display: flex; align-items: center; gap: 12rpx; margin-top: 10rpx; padding: 10rpx 14rpx; background: #f8fafc; border-radius: 6rpx; }
.pc-row-t { flex: 1; font-size: 24rpx; color: #1e293b; font-weight: 600; }
.pc-row-s { font-size: 20rpx; font-weight: 700; color: #94a3b8; &.st-hit, &.st-hhit { color: #dc2626; } &.st-miss, &.st-hmiss { color: #16a34a; } &.st-manual, &.st-pending { color: #b45309; } }
.ac-list { flex: 1; min-height: 0; }
.ac-inner { padding: 20rpx 24rpx 60rpx; }
.ac-state { text-align: center; color: #94a3b8; font-size: 24rpx; padding: 60rpx 0; }
.ac-card { background: #fff; border-radius: 6rpx; border-left: 6rpx solid #e2e8f0; padding: 22rpx 24rpx 18rpx 22rpx; margin-bottom: 18rpx; box-shadow: 0 2rpx 12rpx rgba(15, 23, 42, 0.05);
  &.warn { border-left-color: #f59e0b; } &.gone { border-left-color: #fca5a5; background: #fffafa; } &.void { opacity: 0.55; } }
.ac-row1 { display: flex; align-items: center; gap: 10rpx; }
.ac-time { font-size: 21rpx; color: #94a3b8; margin-right: auto; }
.ac-tag { font-size: 18rpx; padding: 2rpx 10rpx; border-radius: 6rpx; color: #0f766e; background: #f0fdfa; &.man { color: #64748b; background: #f1f5f9; } &.del { color: #dc2626; background: #fef2f2; } }
.ac-chip { font-size: 22rpx; font-weight: 700; padding: 4rpx 18rpx; border-radius: 6rpx; color: #64748b; background: #f1f5f9;
  &.st-hit, &.st-hhit { color: #dc2626; background: #fef2f2; }
  &.st-miss, &.st-hmiss { color: #16a34a; background: #f0fdf4; }
  &.st-push { color: #475569; background: #e2e8f0; }
  &.st-pending, &.st-manual { color: #b45309; background: #fffbeb; }
  &.st-void { color: #94a3b8; background: #f1f5f9; text-decoration: line-through; } }
.ac-name { display: block; margin-top: 12rpx; font-size: 29rpx; font-weight: 700; color: #0f172a; }
.ac-odds { font-size: 23rpx; font-weight: 600; color: #b45309; }
.ac-leg { display: flex; align-items: center; flex-wrap: wrap; gap: 4rpx 14rpx; margin-top: 12rpx; padding: 12rpx 16rpx; background: #f8fafc; border-radius: 6rpx; }
.ac-leg-m { font-size: 21rpx; color: #64748b; }
.ac-leg-t { font-size: 25rpx; font-weight: 600; color: #1e293b; }
.ac-leg-ko { font-size: 20rpx; color: #0f766e; }
.ac-leg-s { font-size: 20rpx; color: #94a3b8; }
.ac-leg-c { margin-left: auto; font-size: 21rpx; font-weight: 700; color: #94a3b8; &.st-hit, &.st-hhit { color: #dc2626; } &.st-miss, &.st-hmiss { color: #16a34a; } &.st-manual, &.st-pending { color: #b45309; } }
.ac-act { display: flex; justify-content: flex-end; gap: 12rpx; margin-top: 12rpx; }
.ac-btn.go { color: #0f766e; border-color: #99f6e4; background: #f0fdfa; }
.ac-view { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4rpx 14rpx; margin-top: 16rpx; padding: 10rpx 16rpx; background: #f8fafc; border-radius: 6rpx; }
.ac-view-t { font-size: 20rpx; font-weight: 700; color: #0f766e; }
.ac-view-v { font-size: 21rpx; color: #64748b; .up { color: #dc2626; font-weight: 700; } .down { color: #16a34a; font-weight: 700; } }
.ac-btn { font-size: 21rpx; font-weight: 600; color: #64748b; padding: 5rpx 20rpx; border-radius: 6rpx; border: 1rpx solid #e2e8f0; background: #fff; &.pri { font-size: 24rpx; font-weight: 700; color: #fff; background: #0d9488; border-color: #0d9488; padding: 8rpx 34rpx; box-shadow: 0 2rpx 8rpx rgba(13, 148, 136, 0.35); } }
.ac-note { margin-top: 12rpx; padding: 0 6rpx; font-size: 19rpx; color: #94a3b8; line-height: 1.7; }
</style>
