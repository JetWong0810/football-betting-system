<template>
  <view class="rp-page">
    <scroll-view class="rp-scroll" scroll-y>
      <view class="rp-inner">
        <view v-if="loading" class="rp-state">加载中…</view>
        <view v-else-if="errText" class="rp-state">{{ errText }}</view>
        <template v-else-if="data">
          <view class="rp-card">
            <view class="rp-head">
              <text class="rp-name">{{ name || data.wxid }}</text>
              <text class="rp-n">{{ data.matches }} 场</text>
            </view>
            <view class="rp-cfg">
              <text class="rp-cfg-l">每场注额</text>
              <input class="rp-in" type="number" v-model="stakeStr" @blur="reload" />
              <text class="rp-cfg-l">水位</text>
              <input class="rp-in sm" type="digit" v-model="waterStr" @blur="reload" />
            </view>

            <view class="rp-sum">
              <view class="rp-box">
                <text class="rp-box-t">推荐方向亚盘</text>
                <text class="rp-pnl" :class="cls(data.ah.pnl)">{{ money(data.ah.pnl) }}</text>
                <text class="rp-box-d">{{ data.ah.n }} 场 · 回报率 {{ pct(data.ah.roi) }}</text>
                <text class="rp-box-d">{{ cnt(data.ah.counts) }}</text>
              </view>
              <view class="rp-box">
                <text class="rp-box-t">大小球推荐</text>
                <text class="rp-pnl" :class="cls(data.ou.pnl)">{{ money(data.ou.pnl) }}</text>
                <text class="rp-box-d">{{ data.ou.n }} 场 · 回报率 {{ pct(data.ou.roi) }}</text>
                <text class="rp-box-d">{{ cnt(data.ou.counts) }}</text>
              </view>
            </view>
            <text class="rp-note">作者明说的推荐(亚盘):{{ data.ahExplicit.n }} 场,{{ money(data.ahExplicit.pnl) }},回报率 {{ pct(data.ahExplicit.roi) }}。亚盘线取 Bet365 终盘,没有盘口的比赛不计;大球一列只看"大"这一边,不代表推荐。盈亏按固定注额和统一水位估算,实际水位会有差异。</text>
          </view>

          <view v-for="r in data.rows" :key="r.matchId" class="rp-row">
            <view class="rp-r1">
              <text class="rp-date">{{ r.date }}</text>
              <text class="rp-lg">{{ r.league }}</text>
            </view>
            <text class="rp-m">{{ r.home }} {{ r.score }} {{ r.away }}</text>
            <view class="rp-picks">
              <text v-for="(p, i) in r.picks" :key="i" class="rp-pk" :class="[p.result === '命中' || p.result === '赢半' ? 'hit' : (p.result === '未中' || p.result === '输半' ? 'miss' : ''), p.explicit ? '' : 'inf']">{{ p.text }} {{ p.result }}</text>
            </view>
            <view class="rp-grid">
              <view class="rp-g">
                <text class="rp-g-l">亚盘线</text>
                <text class="rp-g-v">{{ r.ahLine === null ? '无' : '主 ' + lineText(r.ahLine) }}</text>
              </view>
              <view class="rp-g">
                <text class="rp-g-l">推荐方亚盘</text>
                <text class="rp-g-v" :class="resCls(r.ahResult)">{{ r.ahResult || '-' }}</text>
              </view>
              <view class="rp-g">
                <text class="rp-g-l">大小球线</text>
                <text class="rp-g-v">{{ r.ouLine === null ? '无' : r.ouLine }}</text>
              </view>
              <view class="rp-g">
                <text class="rp-g-l">大球</text>
                <text class="rp-g-v" :class="resCls(r.overResult)">{{ r.overResult || '-' }}</text>
              </view>
            </view>
          </view>
          <view v-if="!data.rows.length" class="rp-state">暂无已完赛的推荐</view>
        </template>
      </view>
    </scroll-view>
  </view>
</template>

<script setup>
import { ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { requireAuth } from '@/utils/auth'
import { getReport } from '@/utils/wxArticles'

const wxid = ref('')
const name = ref('')
const data = ref(null)
const loading = ref(true)
const errText = ref('')
const stakeStr = ref('1000')
const waterStr = ref('0.9')

const money = (v) => (v == null ? '--' : (v > 0 ? '+' : '') + Math.round(v).toLocaleString())
const pct = (v) => (v == null ? '--' : v + '%')
const cls = (v) => (v > 0 ? 'up' : v < 0 ? 'down' : '')
const cnt = (c) => ['赢', '赢半', '走水', '输半', '输'].filter(k => c[k]).map(k => `${k} ${c[k]}`).join(' · ') || '无'
const lineText = (v) => (v === 0 ? '平手' : (v > 0 ? '+' : '') + v)
const resCls = (t) => (t === '赢' || t === '赢半' ? 'up' : t === '输' || t === '输半' ? 'down' : '')

async function reload() {
  loading.value = !data.value
  errText.value = ''
  const stake = Number(stakeStr.value) || 1000
  const water = Number(waterStr.value) || 0.9
  try {
    data.value = await getReport(wxid.value, stake, water)
  } catch (e) {
    if (e?.statusCode !== 401) errText.value = e?.message || '加载失败'
  } finally {
    loading.value = false
  }
}

onLoad((q) => {
  if (!requireAuth()) return
  wxid.value = decodeURIComponent(q?.wxid || '')
  name.value = decodeURIComponent(q?.name || '')
  reload()
})
</script>

<style lang="scss" scoped>
.rp-page { display: flex; flex-direction: column; height: calc(100vh - var(--window-top, 0px) - var(--window-bottom, 0px)); background: #f0fdf9; }
.rp-scroll { flex: 1; min-height: 0; height: 0; }
.rp-inner { padding: 20rpx 24rpx 60rpx; }
.rp-state { text-align: center; color: #94a3b8; font-size: 24rpx; padding: 70rpx 0; }
.rp-card { background: #fff; border: 1rpx solid #e2e8f0; border-radius: 6rpx; padding: 22rpx; margin-bottom: 18rpx; }
.rp-head { display: flex; justify-content: space-between; align-items: baseline; }
.rp-name { font-size: 30rpx; font-weight: 700; color: #0f172a; }
.rp-n { font-size: 21rpx; color: #94a3b8; }
.rp-cfg { display: flex; align-items: center; gap: 12rpx; margin-top: 14rpx; }
.rp-cfg-l { font-size: 21rpx; color: #64748b; }
.rp-in { width: 150rpx; height: 52rpx; border: 1rpx solid #cbd5e1; border-radius: 6rpx; padding: 0 12rpx; font-size: 24rpx; &.sm { width: 100rpx; } }
.rp-sum { display: flex; gap: 14rpx; margin-top: 16rpx; }
.rp-box { flex: 1; background: #f8fafc; border-radius: 6rpx; padding: 14rpx; display: flex; flex-direction: column; gap: 4rpx; }
.rp-box-t { font-size: 21rpx; color: #64748b; }
.rp-pnl { font-size: 40rpx; font-weight: 800; color: #475569; font-variant-numeric: tabular-nums; &.up { color: #dc2626; } &.down { color: #059669; } }
.rp-box-d { font-size: 20rpx; color: #64748b; }
.rp-note { display: block; font-size: 20rpx; color: #94a3b8; line-height: 1.7; margin-top: 14rpx; }
.rp-row { background: #fff; border: 1rpx solid #e2e8f0; border-radius: 6rpx; padding: 18rpx 20rpx; margin-bottom: 12rpx; }
.rp-r1 { display: flex; gap: 14rpx; align-items: baseline; }
.rp-date { font-size: 22rpx; color: #0f766e; font-weight: 700; }
.rp-lg { font-size: 20rpx; color: #94a3b8; }
.rp-m { display: block; font-size: 27rpx; font-weight: 700; color: #0f172a; margin-top: 6rpx; }
.rp-picks { display: flex; flex-wrap: wrap; gap: 8rpx; margin-top: 10rpx; }
.rp-pk { font-size: 21rpx; color: #475569; background: #f1f5f9; padding: 3rpx 12rpx; border-radius: 6rpx; &.hit { color: #b91c1c; background: #fee2e2; } &.miss { color: #047857; background: #d1fae5; } &.inf { border: 1rpx dashed #a78bfa; } }
.rp-grid { display: flex; margin-top: 12rpx; padding-top: 12rpx; border-top: 1rpx dashed #e2e8f0; }
.rp-g { flex: 1; display: flex; flex-direction: column; gap: 2rpx; }
.rp-g-l { font-size: 19rpx; color: #94a3b8; }
.rp-g-v { font-size: 24rpx; font-weight: 700; color: #1e293b; &.up { color: #dc2626; } &.down { color: #059669; } }
</style>
