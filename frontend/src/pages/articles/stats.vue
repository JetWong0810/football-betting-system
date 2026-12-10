<template>
  <view class="st-page">
    <scroll-view class="st-scroll" scroll-y>
      <view class="st-inner">
        <view class="st-tip" @tap="showNote = !showNote">
          <text class="st-tip-t">按作者赛前倾向的实际赛果统计。弱倾向不计入,不足 {{ minSample }} 条仅供参考。</text>
          <text class="st-tip-a">{{ showNote ? '收起' : '口径' }}</text>
        </view>
        <text v-if="showNote" class="st-note">微信不允许明说结果,多数倾向由 AI 根据文意推测,所以分"作者明说"和"AI 推测"两种口径。倾向入库后不可修改,发布晚于开赛的不计入。命中含赢半,未中含输半。</text>

        <view v-if="loading" class="st-state">加载中…</view>
        <view v-else-if="errText" class="st-state">{{ errText }}</view>
        <view v-else-if="!items.length" class="st-state">暂无公众号数据</view>

        <view v-for="(a, idx) in items" :key="a.wxid" class="st-card" :class="tier(a)">
          <view class="st-head">
            <text class="st-rank" :class="{ top: idx < 3 && a.rate !== null }">{{ idx + 1 }}</text>
            <text class="st-name">{{ a.name || a.wxid }}</text>
            <text class="st-n">{{ a.articles }} 篇文章</text>
          </view>

          <view class="st-main">
            <view class="st-big">
              <text class="st-rate">{{ a.rate === null ? '--' : a.rate }}<text v-if="a.rate !== null" class="st-pc">%</text></text>
              <text class="st-big-l">倾向命中率</text>
            </view>
            <view class="st-side">
              <view class="st-kpis">
                <view class="st-kpi"><text class="st-kv">{{ a.picks.decided }}</text><text class="st-kl">已结算</text></view>
                <view class="st-kpi"><text class="st-kv up">{{ a.picks.hit + a.picks.hhit }}</text><text class="st-kl">命中</text></view>
                <view class="st-kpi"><text class="st-kv down">{{ a.picks.miss + a.picks.hmiss }}</text><text class="st-kl">未中</text></view>
                <view v-if="a.picks.pending" class="st-kpi"><text class="st-kv mute">{{ a.picks.pending }}</text><text class="st-kl">待结算</text></view>
              </view>
              <view v-if="a.picks.decided" class="st-bar">
                <view class="st-bar-h" :style="{ width: pctOf(a, a.picks.hit + a.picks.hhit) + '%' }"></view>
                <view class="st-bar-p" :style="{ width: pctOf(a, a.picks.push) + '%' }"></view>
                <view class="st-bar-m" :style="{ width: pctOf(a, a.picks.miss + a.picks.hmiss) + '%' }"></view>
              </view>
            </view>
          </view>

          <view class="st-split">
            <view class="st-sp">
              <text class="st-sp-l">作者明说</text>
              <text class="st-sp-v">{{ a.split.explicit.rate === null ? '--' : a.split.explicit.rate + '%' }}</text>
              <text class="st-sp-n">{{ a.split.explicit.decided }} 条</text>
            </view>
            <view class="st-sp">
              <text class="st-sp-l">AI 推测</text>
              <text class="st-sp-v">{{ a.split.inferred.rate === null ? '--' : a.split.inferred.rate + '%' }}</text>
              <text class="st-sp-n">{{ a.split.inferred.decided }} 条</text>
            </view>
          </view>

          <view v-if="a.byMarket.length" class="st-mk">
            <text v-for="m in a.byMarket" :key="m.market" class="st-mk-i">{{ MARKET[m.market] || m.market }} <text class="st-mk-v">{{ m.rate === null ? '--' : m.rate + '%' }}</text> {{ m.decided }}</text>
          </view>

          <view class="st-foot">
            <text v-if="!a.enough" class="st-warn">样本 {{ a.picks.decided }}/{{ minSample }},仅供参考</text>
            <text v-else-if="a.ci" class="st-warn ok">区间 {{ a.ci[0] }}% - {{ a.ci[1] }}%</text>
            <text v-if="a.weakExcluded" class="st-wk">{{ a.weakExcluded }} 条弱倾向未计入</text>
            <text class="st-go" @tap="goReport(a)">逐场明细</text>
          </view>
        </view>
      </view>
    </scroll-view>
  </view>
</template>

<script setup>
import { ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { requireAuth } from '@/utils/auth'
import { getStats, MARKET_NAME } from '@/utils/wxArticles'

const MARKET = MARKET_NAME
const items = ref([])
const minSample = ref(30)
const loading = ref(true)
const errText = ref('')
const showNote = ref(false)

const pctOf = (a, n) => {
  const t = a.picks.decided + a.picks.push
  return t ? (n * 100) / t : 0
}
const tier = (a) => (a.rate === null ? 't-none' : a.rate >= 65 ? 't-hi' : a.rate >= 50 ? 't-mid' : 't-lo')
const goReport = (a) => uni.navigateTo({ url: `/pages/articles/report?wxid=${encodeURIComponent(a.wxid)}&name=${encodeURIComponent(a.name || '')}` })

onLoad(async () => {
  if (!requireAuth()) return
  try {
    const res = await getStats()
    items.value = (res.items || []).slice().sort((x, y) => {
      const rx = x.rate === null ? -1 : x.rate
      const ry = y.rate === null ? -1 : y.rate
      return ry - rx || (y.picks?.decided || 0) - (x.picks?.decided || 0)
    })
    minSample.value = res.minSample || 30
  } catch (e) {
    if (e?.statusCode !== 401) errText.value = e?.message || '加载失败'
  } finally {
    loading.value = false
  }
})
</script>

<style lang="scss" scoped>
.st-page { display: flex; flex-direction: column; height: calc(100vh - var(--window-top, 0px) - var(--window-bottom, 0px)); background: #f0fdf9; }
.st-scroll { flex: 1; min-height: 0; height: 0; }
.st-inner { padding: 20rpx 24rpx 60rpx; }
.st-state { text-align: center; color: #94a3b8; font-size: 24rpx; padding: 70rpx 0; }
.st-tip { display: flex; justify-content: space-between; align-items: center; gap: 16rpx; padding: 6rpx 4rpx 14rpx; }
.st-tip-t { font-size: 21rpx; color: #64748b; line-height: 1.6; flex: 1; }
.st-tip-a { font-size: 21rpx; color: #0d9488; font-weight: 600; }
.st-note { display: block; font-size: 20rpx; color: #92400e; background: #fffbeb; border-radius: 6rpx; padding: 12rpx 16rpx; line-height: 1.7; margin-bottom: 14rpx; }

.st-card { --c: #94a3b8; --cb: #f1f5f9; position: relative; background: #fff; border-radius: 6rpx; padding: 24rpx 24rpx 22rpx 30rpx; margin-bottom: 18rpx; box-shadow: 0 2rpx 12rpx rgba(15, 23, 42, 0.06); overflow: hidden;
  &::before { content: ''; position: absolute; left: 0; top: 0; bottom: 0; width: 8rpx; background: var(--c); }
  &.t-hi { --c: #dc2626; --cb: #fef2f2; }
  &.t-mid { --c: #d97706; --cb: #fffbeb; }
  &.t-lo { --c: #059669; --cb: #ecfdf5; }
}
.st-head { display: flex; align-items: center; gap: 14rpx; }
.st-rank { min-width: 38rpx; height: 38rpx; line-height: 38rpx; text-align: center; font-size: 22rpx; font-weight: 700; color: #94a3b8; background: #f1f5f9; border-radius: 6rpx; &.top { color: #fff; background: #f59e0b; } }
.st-name { font-size: 30rpx; font-weight: 700; color: #0f172a; }
.st-n { margin-left: auto; font-size: 20rpx; color: #94a3b8; }

.st-main { display: flex; align-items: center; gap: 28rpx; margin-top: 18rpx; }
.st-big { display: flex; flex-direction: column; align-items: center; justify-content: center; min-width: 200rpx; padding: 14rpx 0; background: var(--cb); border-radius: 6rpx; }
.st-rate { font-size: 68rpx; line-height: 1.05; font-weight: 800; color: var(--c); font-variant-numeric: tabular-nums; }
.st-pc { font-size: 28rpx; font-weight: 700; margin-left: 2rpx; }
.st-big-l { font-size: 20rpx; color: #94a3b8; margin-top: 4rpx; }
.st-side { flex: 1; min-width: 0; }
.st-kpis { display: flex; gap: 10rpx; }
.st-kpi { flex: 1; display: flex; flex-direction: column; align-items: flex-start; }
.st-kv { font-size: 34rpx; font-weight: 700; color: #0f172a; font-variant-numeric: tabular-nums; &.up { color: #dc2626; } &.down { color: #059669; } &.mute { color: #94a3b8; } }
.st-kl { font-size: 19rpx; color: #94a3b8; }
.st-bar { display: flex; height: 10rpx; border-radius: 6rpx; overflow: hidden; background: #e2e8f0; margin-top: 14rpx; }
.st-bar-h { background: #f87171; }
.st-bar-p { background: #cbd5e1; }
.st-bar-m { background: #34d399; }

.st-split { display: flex; gap: 14rpx; margin-top: 20rpx; }
.st-sp { flex: 1; display: flex; align-items: baseline; gap: 10rpx; background: #f8fafc; border: 1rpx solid #eef2f6; border-radius: 6rpx; padding: 12rpx 16rpx; }
.st-sp-l { font-size: 20rpx; color: #64748b; }
.st-sp-v { font-size: 28rpx; font-weight: 700; color: #0f172a; }
.st-sp-n { margin-left: auto; font-size: 19rpx; color: #94a3b8; }

.st-mk { display: flex; flex-wrap: wrap; gap: 10rpx; margin-top: 16rpx; }
.st-mk-i { font-size: 20rpx; color: #64748b; background: #f1f5f9; padding: 3rpx 12rpx; border-radius: 6rpx; }
.st-mk-v { color: #0f172a; font-weight: 700; }

.st-foot { display: flex; align-items: center; gap: 14rpx; margin-top: 20rpx; padding-top: 16rpx; border-top: 1rpx solid #f1f5f9; }
.st-warn { font-size: 20rpx; color: #b45309; background: #fffbeb; padding: 2rpx 10rpx; border-radius: 6rpx; &.ok { color: #64748b; background: #f1f5f9; } }
.st-wk { font-size: 20rpx; color: #94a3b8; }
.st-go { margin-left: auto; font-size: 22rpx; color: #0d9488; border: 1rpx solid #0d9488; padding: 6rpx 22rpx; border-radius: 6rpx; font-weight: 600; &:active { background: #f0fdfa; } }
</style>
