<template>
  <view class="ac-page">
    <view class="ac-top">
      <text class="ac-title">@{{ account }}</text>
      <view v-if="st" class="ac-sum">
        <view class="ac-cell"><text class="ac-v" :style="{ color: tier(st.d7.rate).c }">{{ st.d7.rate === null ? '-' : st.d7.rate + '%' }}</text><text class="ac-k">7 天命中率</text></view>
        <view class="ac-cell"><text class="ac-v">{{ st.d30.rate === null ? '-' : st.d30.rate + '%' }}</text><text class="ac-k">30 天</text></view>
        <view class="ac-cell"><text class="ac-v">{{ st.all.rate === null ? '-' : st.all.rate + '%' }}</text><text class="ac-k">全部 {{ st.all.decided }} 场</text></view>
        <view class="ac-cell"><text class="ac-v" :class="st.all.profit >= 0 ? 'up' : 'down'">{{ (st.all.profit > 0 ? '+' : '') + st.all.profit }}</text><text class="ac-k">每注{{ st.stake }}盈亏</text></view>
      </view>
      <view v-if="st && st.sequence.length" class="ac-seq">
        <text v-for="(s, k) in st.sequence" :key="k" class="ac-dot" :class="[s.r, { half: s.half }]">{{ SEQ[s.r] }}</text>
      </view>
      <view v-if="st" class="ac-strk">
        <text class="ac-f">当前 <text class="ac-fb" :class="st.cur && st.cur.type === 'W' ? 'up' : 'down'">{{ curText(st.cur) }}</text></text>
        <text class="ac-f">最长连输 <text class="ac-fb down">{{ st.maxLoss }}</text></text>
        <text class="ac-f">最长连赢 <text class="ac-fb up">{{ st.maxWin }}</text></text>
        <text v-if="st.needManual" class="ac-f warn">待结算 {{ st.needManual }}</text>
        <text v-if="st.del && st.del.n" class="ac-f delt">已删帖 {{ st.del.n }}(赢 {{ st.del.win }} 输 {{ st.del.loss }}<text v-if="st.del.wait"> 待 {{ st.del.wait }}</text>)</text>
      </view>
      <view class="ac-tabs">
        <text v-for="t in RANGES" :key="t.d" class="ac-tab" :class="{ on: days === t.d }" @tap="setDays(t.d)">{{ t.n }}</text>
        <text class="ac-gap"></text>
        <text v-for="t in SPORTS" :key="t.s" class="ac-tab" :class="{ on: sport === t.s }" @tap="setSport(t.s)">{{ t.n }}</text>
        <text class="ac-gap"></text>
        <text class="ac-tab" :class="{ on: onlyDel }" @tap="toggleDel">只看已删除</text>
      </view>
    </view>

    <scroll-view class="ac-list" scroll-y refresher-enabled :refresher-triggered="refreshing" @refresherrefresh="onRefresh">
      <view class="ac-inner">
        <view v-if="loading && !bets.length" class="ac-state">加载中…</view>
        <view v-else-if="errText" class="ac-state">{{ errText }}</view>
        <view v-else-if="!bets.length" class="ac-state">这个范围内还没有投注</view>

        <view v-for="b in bets" :key="b.postId + b.betKey" class="ac-card" :class="{ warn: b.state === 'manual', gone: b.deleted, void: b.state === 'void' }">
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
            <text v-if="l.score && done(l.state)" class="ac-leg-s">比分 {{ l.score }}</text>
            <text class="ac-leg-c" :class="'st-' + l.state">{{ l.stateZh }}</text>
          </view>
          <view class="ac-act">
            <text class="ac-btn" :class="{ pri: b.state === 'manual' }" @tap="settle(b)">{{ b.state === 'manual' ? '手动结算' : '结算' }}</text>
          </view>
        </view>
        <view class="ac-note">一张投注单的多场算一次投注;同一场的多个玩法是"且",全部猜中才算赢。被作者删除的帖子照常保留、计入统计并标"已删除";同一投注重复发布、赛后转发只算最早一次;赛后发布的不显示。手动结算优先于自动判定;作废的投注不参与任何统计。</view>
      </view>
    </scroll-view>
  </view>
</template>

<script setup>
import { ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { requireAuth } from '@/utils/auth'
import { request } from '@/utils/http'

const account = ref('')
const st = ref(null)
const bets = ref([])
const days = ref(0)
const sport = ref('')
const onlyDel = ref(false)
const loading = ref(false)
const refreshing = ref(false)
const errText = ref('')
const SEQ = { W: '赢', L: '输', P: '和' }
const RANGES = [{ d: 7, n: '7天' }, { d: 30, n: '30天' }, { d: 0, n: '全部' }]
const SPORTS = [{ s: '', n: '全部' }, { s: 'football', n: '足球' }, { s: 'basketball', n: '篮球' }]
const RES_KEYS = ['hit', 'hhit', 'push', 'hmiss', 'miss']
const PICK_KEYS = [...RES_KEYS, 'void']

const tier = (r) => (r === null || r === undefined ? { c: '#94a3b8' } : r >= 65 ? { c: '#dc2626' } : r >= 50 ? { c: '#d97706' } : { c: '#16a34a' })
const curText = (c) => (c ? (c.type === 'W' ? '连赢 ' : '连输 ') + c.len : '-')
const done = (s) => RES_KEYS.includes(s)

async function load() {
  if (loading.value) return
  loading.value = true
  errText.value = ''
  try {
    const r = await request({ url: `/api/tweets/rank/${encodeURIComponent(account.value)}`, data: { days: days.value, sport: sport.value, deleted: onlyDel.value ? 1 : 0 }, timeout: 30000 })
    st.value = r.stats
    bets.value = r.bets || []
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
.ac-page { display: flex; flex-direction: column; height: calc(100vh - var(--window-top, 0px) - var(--window-bottom, 0px)); background: #f0fdf9; }
.ac-top { flex-shrink: 0; background: #fff; border-bottom: 1rpx solid #e2e8f0; padding: 16rpx 24rpx 14rpx; }
.ac-title { display: block; font-size: 32rpx; font-weight: 700; color: #0f172a; }
.ac-sum { display: flex; margin-top: 12rpx; padding: 12rpx 0; background: #f8fafc; border-radius: 6rpx; }
.ac-cell { flex: 1; display: flex; flex-direction: column; align-items: center; }
.ac-v { font-size: 30rpx; font-weight: 700; color: #0f172a; &.up { color: #dc2626; } &.down { color: #16a34a; } }
.ac-k { font-size: 18rpx; color: #94a3b8; margin-top: 2rpx; }
.ac-seq { display: flex; flex-wrap: wrap; gap: 6rpx; margin-top: 12rpx; }
.ac-dot { width: 38rpx; height: 38rpx; line-height: 38rpx; text-align: center; border-radius: 6rpx; font-size: 19rpx; font-weight: 700; color: #fff;
  &.W { background: #dc2626; } &.L { background: #16a34a; } &.P { background: #94a3b8; }
  &.half { border: 2rpx dashed #fff; box-shadow: 0 0 0 2rpx currentColor; opacity: 0.8; } }
.ac-strk { display: flex; flex-wrap: wrap; gap: 6rpx 24rpx; margin-top: 10rpx; }
.ac-f { font-size: 21rpx; color: #64748b; &.warn { color: #b45309; font-weight: 600; } &.delt { color: #dc2626; font-weight: 600; } }
.ac-fb { font-weight: 700; &.up { color: #dc2626; } &.down { color: #16a34a; } }
.ac-tabs { display: flex; align-items: center; gap: 8rpx; margin-top: 12rpx; }
.ac-gap { width: 16rpx; }
.ac-tab { font-size: 22rpx; color: #475569; padding: 6rpx 18rpx; border-radius: 6rpx; background: #f1f5f9; border: 1rpx solid transparent; &.on { color: #0f766e; background: #f0fdfa; border-color: #5eead4; font-weight: 600; } }
.ac-list { flex: 1; min-height: 0; }
.ac-inner { padding: 14rpx 24rpx 60rpx; }
.ac-state { text-align: center; color: #94a3b8; font-size: 24rpx; padding: 60rpx 0; }
.ac-card.void { opacity: 0.6; }
.ac-card.gone { border-color: #fecaca; background: #fffafa; }
.ac-card { background: #fff; border: 1rpx solid #e2e8f0; border-radius: 6rpx; padding: 18rpx 22rpx 14rpx; margin-bottom: 14rpx; &.warn { border-color: #fde68a; background: #fffdf5; } }
.ac-row1 { display: flex; align-items: center; gap: 10rpx; }
.ac-time { font-size: 21rpx; color: #94a3b8; margin-right: auto; }
.ac-tag { font-size: 18rpx; padding: 0 10rpx; border-radius: 6rpx; color: #0f766e; background: #f0fdfa; border: 1rpx solid #99f6e4; &.man { color: #475569; background: #f1f5f9; border-color: #e2e8f0; } &.del { color: #dc2626; background: #fff; border-color: #fca5a5; } }
.ac-chip { font-size: 22rpx; font-weight: 700; padding: 4rpx 16rpx; border-radius: 6rpx; color: #64748b; background: #f1f5f9;
  &.st-hit, &.st-hhit { color: #dc2626; background: #fee2e2; }
  &.st-miss, &.st-hmiss { color: #16a34a; background: #dcfce7; }
  &.st-push { color: #475569; background: #e2e8f0; }
  &.st-pending { color: #b45309; background: #fffbeb; border: 1rpx solid #fde68a; }
  &.st-manual { color: #b45309; background: #fef3c7; }
  &.st-void { color: #94a3b8; background: #f1f5f9; text-decoration: line-through; } }
.ac-name { display: block; margin-top: 8rpx; font-size: 28rpx; font-weight: 700; color: #0f172a; }
.ac-odds { font-size: 23rpx; font-weight: 600; color: #b45309; }
.ac-leg { display: flex; align-items: center; flex-wrap: wrap; gap: 4rpx 12rpx; margin-top: 8rpx; padding: 8rpx 12rpx; background: #f8fafc; border-radius: 6rpx; }
.ac-leg-m { font-size: 21rpx; color: #64748b; }
.ac-leg-t { font-size: 25rpx; font-weight: 600; color: #0f172a; }
.ac-leg-s { font-size: 20rpx; color: #64748b; }
.ac-leg-c { margin-left: auto; font-size: 20rpx; font-weight: 700; color: #94a3b8; &.st-hit, &.st-hhit { color: #dc2626; } &.st-miss, &.st-hmiss { color: #16a34a; } &.st-manual, &.st-pending { color: #b45309; } }
.ac-act { display: flex; justify-content: flex-end; margin-top: 10rpx; }
.ac-btn { font-size: 21rpx; font-weight: 600; color: #0f766e; padding: 4rpx 18rpx; border-radius: 6rpx; border: 1rpx solid #99f6e4; background: #f0fdfa; &.pri { color: #fff; background: #0d9488; border-color: #0d9488; } }
.ac-note { margin-top: 8rpx; font-size: 19rpx; color: #94a3b8; line-height: 1.6; }
</style>
