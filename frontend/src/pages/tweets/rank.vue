<template>
  <view class="rk-page">
    <view class="rk-top">
      <text class="rk-title">账号排行榜</text>
      <text class="rk-sub">按 7 天命中率排序 · 赢半算赢、输半算输 · 走水不计入、赛后发布和重复发布不算</text>
    </view>
    <scroll-view class="rk-list" scroll-y refresher-enabled :refresher-triggered="refreshing" @refresherrefresh="onRefresh">
      <view class="rk-inner">
        <view v-if="loading && !items.length" class="rk-state">加载中…</view>
        <view v-else-if="errText" class="rk-state">{{ errText }}</view>
        <view v-else-if="!items.length" class="rk-state">暂无账号数据</view>

        <view v-for="(a, i) in items" :key="a.account" class="rk-card" @tap="go(a)">
          <view class="rk-head">
            <text class="rk-no" :class="'n' + Math.min(i + 1, 4)">{{ i + 1 }}</text>
            <text class="rk-name">@{{ a.account }}</text>
            <text v-if="a.d7.decided > 0 && a.d7.decided < 5" class="rk-few">样本少</text>
            <text class="rk-more">明细 ›</text>
          </view>

          <view class="rk-main">
            <view class="rk-big" :style="{ '--c': tier(a.d7.rate).c }">
              <text class="rk-big-v">{{ a.d7.rate === null ? '-' : a.d7.rate + '%' }}</text>
              <text class="rk-big-k">7 天命中率</text>
              <text class="rk-big-s">{{ a.d7.decided ? a.d7.win + '赢 ' + a.d7.loss + '输' : '暂无判定' }}</text>
            </view>
            <view class="rk-kpis">
              <view class="rk-kpi"><text class="rk-kv">{{ a.d30.rate === null ? '-' : a.d30.rate + '%' }}</text><text class="rk-kk">30 天({{ a.d30.decided }}场)</text></view>
              <view class="rk-kpi"><text class="rk-kv">{{ a.all.rate === null ? '-' : a.all.rate + '%' }}</text><text class="rk-kk">全部({{ a.all.decided }}场)</text></view>
              <view class="rk-kpi"><text class="rk-kv" :class="a.all.profit >= 0 ? 'up' : 'down'">{{ money(a.all.profit) }}</text><text class="rk-kk">每注{{ a.stake }}盈亏</text></view>
            </view>
          </view>

          <view v-if="a.sequence.length" class="rk-seq">
            <text v-for="(s, k) in a.sequence" :key="k" class="rk-dot" :class="[s.r, { half: s.half }]">{{ SEQ[s.r] }}</text>
          </view>
          <text v-else class="rk-seq-empty">盘路:还没有已出结果的投注,数据积累中</text>

          <view class="rk-foot">
            <text class="rk-f">当前 <text class="rk-fb" :class="a.cur && a.cur.type === 'W' ? 'up' : 'down'">{{ curText(a.cur) }}</text></text>
            <text class="rk-f">最长连输 <text class="rk-fb down">{{ a.maxLoss }}</text></text>
            <text class="rk-f">最长连赢 <text class="rk-fb up">{{ a.maxWin }}</text></text>
            <text v-if="a.needManual" class="rk-f warn">待结算 {{ a.needManual }}</text>
            <text v-if="a.del && a.del.n" class="rk-f delt">已删帖 {{ a.del.n }}(赢 {{ a.del.win }} 输 {{ a.del.loss }}<text v-if="a.del.wait"> 待 {{ a.del.wait }}</text>)</text>
          </view>
        </view>

        <view class="rk-note">盘路为最近 15 次已出结果的投注,右边最新;虚线框表示赢半或输半。一张投注单的多场算一次投注;被作者删除的帖子照常保留并计入(红字标注已删帖数),同一投注重复发布只算最早一次;含系统判不了的玩法的投注先不计入,在账号明细里可手动结算。</view>
      </view>
    </scroll-view>
  </view>
</template>

<script setup>
import { ref } from 'vue'
import { onLoad, onShow } from '@dcloudio/uni-app'
import { requireAuth } from '@/utils/auth'
import { request } from '@/utils/http'

const items = ref([])
const loading = ref(false)
const refreshing = ref(false)
const errText = ref('')
const SEQ = { W: '赢', L: '输', P: '和' }

// 与公众号榜同一套色阶: >=65 红, 50-65 琥珀, <50 绿, 无数据灰
const tier = (r) => (r === null || r === undefined ? { c: '#94a3b8' } : r >= 65 ? { c: '#dc2626' } : r >= 50 ? { c: '#d97706' } : { c: '#16a34a' })
const money = (v) => (v > 0 ? '+' : '') + v
const curText = (c) => (c ? (c.type === 'W' ? '连赢 ' : '连输 ') + c.len : '-')

async function load() {
  if (loading.value) return
  loading.value = true
  errText.value = ''
  try {
    const r = await request({ url: '/api/tweets/rank', timeout: 30000 })
    items.value = r.items || []
  } catch (e) {
    errText.value = '加载失败,稍后再试'
  } finally {
    loading.value = false
  }
}
async function onRefresh() { refreshing.value = true; await load(); refreshing.value = false }
const go = (a) => uni.navigateTo({ url: `/pages/tweets/account?account=${encodeURIComponent(a.account)}` })

let first = true
onLoad(() => { if (requireAuth()) load() })
onShow(() => { if (first) { first = false; return } load() })   // 从明细页手动结算回来, 榜单要刷新
</script>

<style lang="scss" scoped>
.rk-page { display: flex; flex-direction: column; height: calc(100vh - var(--window-top, 0px) - var(--window-bottom, 0px)); background: #f0fdf9; }
.rk-top { flex-shrink: 0; background: #fff; border-bottom: 1rpx solid #e2e8f0; padding: 16rpx 24rpx 14rpx; }
.rk-title { display: block; font-size: 32rpx; font-weight: 700; color: #0f172a; }
.rk-sub { display: block; font-size: 20rpx; color: #94a3b8; margin-top: 4rpx; }
.rk-list { flex: 1; min-height: 0; }
.rk-inner { padding: 16rpx 24rpx 60rpx; }
.rk-state { text-align: center; color: #94a3b8; font-size: 24rpx; padding: 80rpx 0; }
.rk-card { background: #fff; border: 1rpx solid #e2e8f0; border-radius: 6rpx; padding: 22rpx 22rpx 18rpx; margin-bottom: 16rpx; box-shadow: 0 2rpx 10rpx rgba(15, 23, 42, 0.04); }
.rk-head { display: flex; align-items: center; gap: 12rpx; }
.rk-no { width: 40rpx; height: 40rpx; line-height: 40rpx; text-align: center; border-radius: 6rpx; font-size: 24rpx; font-weight: 700; color: #64748b; background: #f1f5f9; flex-shrink: 0;
  &.n1 { color: #fff; background: #dc2626; } &.n2 { color: #fff; background: #ea580c; } &.n3 { color: #fff; background: #d97706; } }
.rk-name { font-size: 28rpx; font-weight: 700; color: #0f172a; flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rk-few { font-size: 18rpx; color: #b45309; background: #fffbeb; border: 1rpx solid #fde68a; border-radius: 6rpx; padding: 0 10rpx; }
.rk-more { font-size: 22rpx; color: #0d9488; flex-shrink: 0; }
.rk-main { display: flex; align-items: center; gap: 20rpx; margin-top: 16rpx; }
.rk-big { width: 200rpx; flex-shrink: 0; display: flex; flex-direction: column; align-items: center; padding: 12rpx 0; border-radius: 6rpx; background: #f8fafc; border-left: 6rpx solid var(--c); }
.rk-big-v { font-size: 48rpx; font-weight: 800; color: var(--c); line-height: 1.1; }
.rk-big-k { font-size: 20rpx; color: #64748b; margin-top: 4rpx; }
.rk-big-s { font-size: 19rpx; color: #94a3b8; margin-top: 2rpx; }
.rk-kpis { flex: 1; display: flex; }
.rk-kpi { flex: 1; display: flex; flex-direction: column; align-items: center; }
.rk-kv { font-size: 28rpx; font-weight: 700; color: #0f172a; &.up { color: #dc2626; } &.down { color: #16a34a; } }
.rk-kk { font-size: 18rpx; color: #94a3b8; margin-top: 4rpx; text-align: center; }
.rk-seq { display: flex; flex-wrap: wrap; gap: 6rpx; margin-top: 16rpx; }
.rk-dot { width: 40rpx; height: 40rpx; line-height: 40rpx; text-align: center; border-radius: 6rpx; font-size: 20rpx; font-weight: 700; color: #fff; border: 2rpx solid transparent;
  &.W { background: #dc2626; } &.L { background: #16a34a; } &.P { background: #94a3b8; }
  &.half { border: 2rpx dashed #fff; box-shadow: 0 0 0 2rpx currentColor; opacity: 0.8; } }
.rk-seq-empty { display: block; margin-top: 16rpx; font-size: 21rpx; color: #94a3b8; }
.rk-foot { display: flex; flex-wrap: wrap; gap: 8rpx 24rpx; margin-top: 14rpx; padding-top: 12rpx; border-top: 1rpx solid #f1f5f9; }
.rk-f { font-size: 21rpx; color: #64748b; &.warn { color: #b45309; font-weight: 600; } &.delt { color: #dc2626; font-weight: 600; } }
.rk-fb { font-weight: 700; &.up { color: #dc2626; } &.down { color: #16a34a; } }
.rk-note { margin-top: 8rpx; font-size: 19rpx; color: #94a3b8; line-height: 1.6; }
</style>
