<template>
  <view class="rp-page">
    <scroll-view class="rp-scroll" scroll-y>
      <view class="rp-inner">
        <view v-if="loading" class="rp-state">加载中…</view>
        <view v-else-if="errText" class="rp-state">{{ errText }}</view>
        <template v-else-if="data">
          <view class="rp-top">
            <text class="rp-name">{{ name || data.wxid }}</text>
            <text class="rp-n">{{ data.matches }} 场</text>
          </view>

          <view class="rp-kpis">
            <view class="rp-k">
              <text class="rp-k-t">亚盘(推荐方向)</text>
              <text class="rp-k-v" :class="cls(data.ah.pnl)">{{ money(data.ah.pnl) }}</text>
              <text class="rp-k-d">{{ data.ah.n }} 场 · 回报 {{ pct(data.ah.roi) }}</text>
              <text class="rp-k-d">{{ cnt(data.ah.counts) }}</text>
            </view>
            <view class="rp-k">
              <text class="rp-k-t">大小球推荐</text>
              <text class="rp-k-v" :class="cls(data.ou.pnl)">{{ money(data.ou.pnl) }}</text>
              <text class="rp-k-d">{{ data.ou.n }} 场 · 回报 {{ pct(data.ou.roi) }}</text>
              <text class="rp-k-d">{{ cnt(data.ou.counts) }}</text>
            </view>
          </view>

          <view class="rp-cfg">
            <text class="rp-cfg-l">每场</text>
            <input class="rp-in" type="number" v-model="stakeStr" @blur="reload" />
            <text class="rp-cfg-l">水位</text>
            <input class="rp-in sm" type="digit" v-model="waterStr" @blur="reload" />
            <text class="rp-cfg-x" @tap="showNote = !showNote">{{ showNote ? '收起说明' : '口径说明' }}</text>
          </view>
          <text v-if="showNote" class="rp-note">作者明说的亚盘推荐:{{ data.ahExplicit.n }} 场,{{ money(data.ahExplicit.pnl) }},回报 {{ pct(data.ahExplicit.roi) }}。亚盘线取 Bet365 终盘,没有盘口的比赛不计;大球一列只看"大"这一边,不代表推荐;虚线框为 AI 推测的倾向。盈亏按固定注额和统一水位估算。</text>

          <scroll-view class="rp-tw" scroll-x>
            <view class="rp-table">
              <view class="rp-tr rp-th">
                <view class="rp-td c-match sticky"><text>比赛</text></view>
                <view class="rp-td c-pick"><text>推荐</text></view>
                <view class="rp-td c-s"><text>亚盘线</text></view>
                <view class="rp-td c-s"><text>亚盘</text></view>
                <view class="rp-td c-s"><text>盈亏</text></view>
                <view class="rp-td c-s"><text>大小线</text></view>
                <view class="rp-td c-s"><text>大球</text></view>
              </view>
              <view v-for="(r, i) in data.rows" :key="r.matchId" class="rp-tr" :class="{ zebra: i % 2 }">
                <view class="rp-td c-match sticky" :class="{ zebra: i % 2 }">
                  <text class="rp-m">{{ r.home }} <text class="rp-sc">{{ r.score }}</text> {{ r.away }}</text>
                  <text class="rp-m2">{{ r.date }} {{ r.league }}</text>
                </view>
                <view class="rp-td c-pick">
                  <text v-for="(p, k) in r.picks" :key="k" class="rp-pk" :class="[pkCls(p.result), p.explicit ? '' : 'inf']">{{ p.text }} {{ p.result }}</text>
                </view>
                <view class="rp-td c-s"><text>{{ r.ahLine === null ? '-' : lineText(r.ahLine) }}</text></view>
                <view class="rp-td c-s"><text class="rp-res" :class="resCls(r.ahResult)">{{ r.ahResult || '-' }}</text></view>
                <view class="rp-td c-s"><text class="rp-pnl" :class="cls(r.ahPnl)">{{ r.ahPnl == null ? '-' : money(r.ahPnl) }}</text></view>
                <view class="rp-td c-s"><text>{{ r.ouLine === null ? '-' : r.ouLine }}</text></view>
                <view class="rp-td c-s"><text class="rp-res" :class="resCls(r.overResult)">{{ r.overResult || '-' }}</text></view>
              </view>
            </view>
          </scroll-view>
          <text class="rp-hint">表格可左右滑动;亚盘线为主队视角,负数为主让</text>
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
const showNote = ref(false)
const stakeStr = ref('1000')
const waterStr = ref('0.9')

const money = (v) => (v == null ? '--' : (v > 0 ? '+' : '') + Math.round(v).toLocaleString())
const pct = (v) => (v == null ? '--' : v + '%')
const cls = (v) => (v > 0 ? 'up' : v < 0 ? 'down' : '')
const cnt = (c) => ['赢', '赢半', '走水', '输半', '输'].filter(k => c[k]).map(k => `${k}${c[k]}`).join(' ') || '无'
const lineText = (v) => (v === 0 ? '平手' : (v > 0 ? '+' : '') + v)
const resCls = (t) => (t === '赢' || t === '赢半' ? 'up' : t === '输' || t === '输半' ? 'down' : '')
const pkCls = (t) => (t === '命中' || t === '赢半' ? 'hit' : t === '未中' || t === '输半' ? 'miss' : '')

async function reload() {
  loading.value = !data.value
  errText.value = ''
  try {
    data.value = await getReport(wxid.value, Number(stakeStr.value) || 1000, Number(waterStr.value) || 0.9)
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
.rp-inner { padding: 20rpx 0 60rpx; }
.rp-state { text-align: center; color: #94a3b8; font-size: 24rpx; padding: 70rpx 0; }
.rp-top { display: flex; justify-content: space-between; align-items: baseline; padding: 0 24rpx; }
.rp-name { font-size: 32rpx; font-weight: 700; color: #0f172a; }
.rp-n { font-size: 21rpx; color: #94a3b8; }

.rp-kpis { display: flex; gap: 14rpx; padding: 0 24rpx; margin-top: 16rpx; }
.rp-k { flex: 1; background: #fff; border-radius: 6rpx; padding: 18rpx 20rpx; box-shadow: 0 2rpx 10rpx rgba(15, 23, 42, 0.05); display: flex; flex-direction: column; gap: 4rpx; }
.rp-k-t { font-size: 21rpx; color: #64748b; }
.rp-k-v { font-size: 44rpx; font-weight: 800; color: #475569; font-variant-numeric: tabular-nums; line-height: 1.2; &.up { color: #dc2626; } &.down { color: #059669; } }
.rp-k-d { font-size: 19rpx; color: #94a3b8; }

.rp-cfg { display: flex; align-items: center; gap: 12rpx; padding: 0 24rpx; margin-top: 18rpx; }
.rp-cfg-l { font-size: 21rpx; color: #64748b; }
.rp-in { width: 130rpx; height: 48rpx; border: 1rpx solid #cbd5e1; border-radius: 6rpx; padding: 0 12rpx; font-size: 23rpx; background: #fff; &.sm { width: 90rpx; } }
.rp-cfg-x { margin-left: auto; font-size: 21rpx; color: #0d9488; font-weight: 600; }
.rp-note { display: block; font-size: 20rpx; color: #64748b; line-height: 1.7; padding: 10rpx 24rpx 0; }

.rp-tw { margin-top: 18rpx; white-space: nowrap; }
.rp-table { display: inline-block; min-width: 100%; background: #fff; border-top: 1rpx solid #e2e8f0; border-bottom: 1rpx solid #e2e8f0; }
.rp-tr { display: flex; align-items: stretch; border-bottom: 1rpx solid #f1f5f9; &.zebra { background: #fafcfb; } }
.rp-th { background: #ecfdf5; .rp-td { font-size: 20rpx; color: #0f766e; font-weight: 700; padding: 14rpx 10rpx; } }
.rp-td { display: flex; flex-direction: column; justify-content: center; padding: 16rpx 10rpx; font-size: 24rpx; color: #1e293b; white-space: normal; box-sizing: border-box; }
.c-match { width: 330rpx; align-items: flex-start; padding-left: 24rpx; flex-shrink: 0; }
.c-pick { width: 270rpx; align-items: flex-start; gap: 6rpx; flex-shrink: 0; }
.c-s { width: 118rpx; align-items: center; text-align: center; flex-shrink: 0; }
.sticky { position: sticky; left: 0; z-index: 2; background: #fff; box-shadow: 2rpx 0 6rpx rgba(15, 23, 42, 0.05); &.zebra { background: #fafcfb; } }
.rp-th .sticky { background: #ecfdf5; }

.rp-m { font-size: 25rpx; font-weight: 700; color: #0f172a; line-height: 1.4; }
.rp-sc { color: #0f766e; margin: 0 4rpx; }
.rp-m2 { font-size: 19rpx; color: #94a3b8; margin-top: 2rpx; }
.rp-pk { font-size: 20rpx; color: #475569; background: #f1f5f9; padding: 2rpx 10rpx; border-radius: 6rpx; line-height: 1.5; &.hit { color: #b91c1c; background: #fee2e2; } &.miss { color: #047857; background: #d1fae5; } &.inf { border: 1rpx dashed #a78bfa; } }
.rp-res { font-weight: 700; &.up { color: #dc2626; } &.down { color: #059669; } }
.rp-pnl { font-size: 22rpx; font-variant-numeric: tabular-nums; color: #64748b; &.up { color: #dc2626; } &.down { color: #059669; } }
.rp-hint { display: block; font-size: 19rpx; color: #94a3b8; text-align: center; margin-top: 14rpx; }
</style>
