<template>
  <view class="tw-page">
    <view class="tw-top">
      <text class="tw-title">投注贴</text>
      <text class="tw-sub">近 30 天 · 每小时更新 · 已译成中文 · 所有时间均为北京时间</text>
      <scroll-view class="tw-acc" scroll-x>
        <view class="tw-acc-row">
          <text v-for="a in accounts" :key="a" class="tw-chip acc" :class="{ on: account === a }" @tap="pick(a)">@{{ a }}</text>
        </view>
      </scroll-view>
      <view class="tw-mode">
        <text class="tw-chip" :class="{ on: !showAll }" @tap="setMode(false)">只看投注/下单</text>
        <text class="tw-chip" :class="{ on: showAll }" @tap="setMode(true)">全部帖子</text>
      </view>
    </view>

    <scroll-view class="tw-list" scroll-y refresher-enabled :refresher-triggered="refreshing" @refresherrefresh="onRefresh" @scrolltolower="more">
      <view class="tw-inner">
        <view v-if="loading && !items.length" class="tw-state">加载中…</view>
        <view v-else-if="errText" class="tw-state">{{ errText }}</view>
        <view v-else-if="!items.length" class="tw-state">没有符合条件的帖子。抓取每小时进行,新账号首次补抓需要十几分钟;也可以切到「全部帖子」看看</view>

        <view v-for="g in groups" :key="g.day">
          <view class="tw-day"><text class="tw-day-t">{{ g.label }}</text><view class="tw-day-line"></view></view>
          <view v-for="p in g.items" :key="p.postId" class="tw-card">
            <view class="tw-head">
              <view class="tw-avatar"><text>{{ initial(p.account) }}</text></view>
              <view class="tw-who">
                <text class="tw-name">@{{ p.account }}</text>
                <text class="tw-time">{{ p.postedAt.slice(6) }} · {{ ago(p.ts) }}</text>
              </view>
              <text class="tw-link" @tap="copyLink(p)">复制链接</text>
            </view>

            <text v-if="p.textZh" class="tw-zh" user-select>{{ p.textZh }}</text>
            <text v-else-if="!p.translated" class="tw-zh pending">翻译中,稍后刷新</text>

            <scroll-view v-if="p.images.length" class="tw-imgs" scroll-x :show-scrollbar="false">
              <view class="tw-imgs-row">
                <image v-for="im in p.images" :key="im.idx" class="tw-pic" :src="imgUrl(p, im)" mode="heightFix" @tap="preview(p, im)" />
              </view>
            </scroll-view>
            <text v-if="p.images.length > 1" class="tw-imgs-tip">共 {{ p.images.length }} 张图,左右滑动查看,点图看大图</text>
            <view v-for="im in p.images" :key="'c' + im.idx">
              <view v-if="im.slip" class="slip">
                <view class="slip-head">
                  <text class="slip-st" :class="stClass(im.slip.status)">{{ im.slip.status }}</text>
                  <text class="slip-t">投注单</text>
                  <text v-if="im.slip.placedBj" class="slip-time">出票 {{ im.slip.placedBj }}(北京时间)</text>
                </view>
                <view v-for="(lg, i) in im.slip.legs" :key="i" class="slip-leg">
                  <view class="slip-teams">
                    <text class="slip-team">{{ lg.home }}</text>
                    <text class="slip-vs">vs</text>
                    <text class="slip-team r">{{ lg.away }}</text>
                  </view>
                  <view class="slip-line">
                    <text v-if="lg.kickoffBj" class="slip-ko">开球 {{ lg.kickoffBj }}</text>
                    <text v-if="lg.score" class="slip-score">比分 {{ lg.score }}</text>
                    <text v-if="lg.result && lg.result !== '待定'" class="slip-res" :class="lg.result === '赢' ? 'win' : 'lose'">{{ lg.result }}</text>
                  </view>
                  <view class="slip-pick">
                    <text class="slip-mk">{{ lg.market || '玩法未识别' }}</text>
                    <text class="slip-pk">{{ lg.pick }}</text>
                    <text v-if="lg.odds" class="slip-od">@ {{ lg.odds }}</text>
                  </view>
                </view>
                <view class="slip-foot">
                  <view class="slip-cell"><text class="slip-k">投注额</text><text class="slip-v">{{ im.slip.stake || '-' }}</text></view>
                  <view class="slip-cell"><text class="slip-k">总赔率</text><text class="slip-v">{{ im.slip.totalOdds || '-' }}</text></view>
                  <view class="slip-cell"><text class="slip-k">{{ im.slip.status === '已赢' ? '已赢' : '最高可赢' }}</text><text class="slip-v">{{ im.slip.payout || '-' }}</text></view>
                </view>
                <text v-if="im.slip.note" class="slip-note">{{ im.slip.note }}</text>
              </view>
              <text v-else-if="im.zh" class="tw-cap" user-select>{{ im.zh }}</text>
            </view>

            <view v-if="p.textOrig && p.textOrig !== p.textZh" class="tw-orig-bar" @tap="toggle(p.postId)">
              <text class="tw-orig-t">{{ open[p.postId] ? '收起原文' : '看原文' }}</text>
            </view>
            <text v-if="open[p.postId]" class="tw-orig" user-select>{{ p.textOrig }}</text>
          </view>
        </view>

        <view v-if="items.length" class="tw-state small">{{ done ? '已到最早的帖子' : (loading ? '加载中…' : '上滑加载更多') }}</view>
        <view class="tw-foot">投注单截图是账号自己发布的图片,无法验证真假,内容只作参考,不构成推荐。</view>
      </view>
    </scroll-view>
  </view>
</template>

<script setup>
import { computed, ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { requireAuth } from '@/utils/auth'
import { request, BASE_URL } from '@/utils/http'

const items = ref([])
const accounts = ref([])
const account = ref('')
const loading = ref(false)
const refreshing = ref(false)
const done = ref(false)
const errText = ref('')
const open = ref({})
const showAll = ref(false)

const WEEK = ['日', '一', '二', '三', '四', '五', '六']
const groups = computed(() => {
  const map = new Map()
  for (const p of items.value) {
    const d = (p.postedAt || '').slice(0, 5)
    if (!map.has(d)) map.set(d, [])
    map.get(d).push(p)
  }
  return [...map.entries()].map(([day, list]) => {
    const [m, d] = day.split('-').map(Number)
    const wk = new Date(new Date().getFullYear(), m - 1, d).getDay()
    return { day, label: `${m}月${d}日 周${WEEK[wk]}`, items: list }
  })
})

const stClass = (st) => (st === '已赢' ? 'win' : st === '未中' ? 'lose' : st === '待开赛' ? 'wait' : 'unk')
const initial = (a) => String(a || '?').slice(0, 1).toUpperCase()
function ago(ts) {
  const s = Math.floor(Date.now() / 1000) - ts
  if (s < 60) return '刚刚'
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`
  return `${Math.floor(s / 86400)} 天前`
}
const imgUrl = (p, im) => `${BASE_URL}/api/tweets/image/${p.postId}/${im.idx}`
const toggle = (id) => { open.value = { ...open.value, [id]: !open.value[id] } }
function preview(p, im) { uni.previewImage({ urls: p.images.map((x) => imgUrl(p, x)), current: imgUrl(p, im) }) }
function copyLink(p) { uni.setClipboardData({ data: p.url, success: () => uni.showToast({ title: '已复制', icon: 'none' }) }) }

async function load(reset) {
  if (loading.value || (done.value && !reset)) return
  loading.value = true
  errText.value = ''
  try {
    const before = !reset && items.value.length ? items.value[items.value.length - 1].postId : ''
    const r = await request({ url: '/api/tweets', data: { account: account.value, limit: 20, before, all: showAll.value ? 1 : 0 }, timeout: 30000 })
    accounts.value = r.accounts || []
    if (!account.value) account.value = r.account || ''
    const got = r.items || []
    items.value = reset ? got : [...items.value, ...got]
    done.value = got.length < 20
  } catch (e) {
    errText.value = '加载失败,稍后再试'
  } finally {
    loading.value = false
  }
}
function setMode(v) { if (showAll.value === v) return; showAll.value = v; done.value = false; load(true) }
function pick(a) { account.value = a; done.value = false; load(true) }
function more() { load(false) }
async function onRefresh() {
  refreshing.value = true
  done.value = false
  await load(true)
  refreshing.value = false
}

onLoad(() => { if (requireAuth()) load(true) })
</script>

<style lang="scss" scoped>
.tw-page { display: flex; flex-direction: column; height: calc(100vh - var(--window-top, 0px) - var(--window-bottom, 0px)); background: #f0fdf9; }
.tw-top { flex-shrink: 0; background: #fff; border-bottom: 1rpx solid #e2e8f0; padding: 16rpx 24rpx 14rpx; }
.tw-title { display: block; font-size: 32rpx; font-weight: 700; color: #0f172a; }
.tw-sub { display: block; font-size: 21rpx; color: #64748b; margin-top: 4rpx; }
.tw-mode { display: flex; gap: 10rpx; margin-top: 10rpx; }
.tw-acc { white-space: nowrap; margin-top: 10rpx; }
.tw-acc-row { display: inline-flex; gap: 10rpx; }
.tw-chip.acc { font-size: 24rpx; font-weight: 600; padding: 8rpx 22rpx; }
.tw-chip { font-size: 22rpx; color: #475569; padding: 6rpx 18rpx; border-radius: 6rpx; background: #f1f5f9; border: 1rpx solid transparent; &.on { color: #0f766e; background: #f0fdfa; border-color: #5eead4; font-weight: 600; } }
.tw-list { flex: 1; min-height: 0; }
.tw-inner { padding: 8rpx 24rpx 60rpx; }
.tw-state { text-align: center; color: #94a3b8; font-size: 24rpx; padding: 60rpx 0; &.small { padding: 24rpx 0 8rpx; font-size: 22rpx; } }
.tw-day { display: flex; align-items: center; gap: 14rpx; margin: 22rpx 0 12rpx; }
.tw-day-t { font-size: 23rpx; font-weight: 700; color: #0f766e; flex-shrink: 0; }
.tw-day-line { flex: 1; height: 1rpx; background: #cfe9e3; }
.tw-card { background: #fff; border: 1rpx solid #e2e8f0; border-radius: 6rpx; padding: 20rpx 22rpx; margin-bottom: 16rpx; box-shadow: 0 2rpx 10rpx rgba(15, 23, 42, 0.04); }
.tw-head { display: flex; align-items: center; gap: 16rpx; margin-bottom: 12rpx; }
.tw-avatar { width: 56rpx; height: 56rpx; border-radius: 6rpx; background: #0d9488; color: #fff; display: flex; align-items: center; justify-content: center; font-size: 26rpx; font-weight: 700; flex-shrink: 0; }
.tw-who { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.tw-name { font-size: 25rpx; font-weight: 700; color: #0f172a; }
.tw-time { font-size: 20rpx; color: #94a3b8; margin-top: 2rpx; }
.tw-link { font-size: 20rpx; color: #0d9488; flex-shrink: 0; }
.tw-zh { display: block; font-size: 28rpx; color: #0f172a; line-height: 1.65; white-space: pre-wrap; word-break: break-word; &.pending { color: #b45309; font-size: 23rpx; } }
.tw-imgs { margin-top: 14rpx; white-space: nowrap; }
.tw-imgs-row { display: inline-flex; gap: 10rpx; align-items: flex-start; }
.tw-pic { height: 320rpx; flex-shrink: 0; border-radius: 6rpx; border: 1rpx solid #e2e8f0; background: #f8fafc; }
.tw-imgs-tip { display: block; margin-top: 6rpx; font-size: 19rpx; color: #94a3b8; }
.tw-cap { display: block; margin-top: 10rpx; padding: 10rpx 14rpx; font-size: 24rpx; line-height: 1.55; color: #134e4a; background: #f0fdfa; border-radius: 6rpx; word-break: break-word; }
.slip { margin-top: 14rpx; border: 1rpx solid #99f6e4; border-radius: 6rpx; background: #fff; overflow: hidden; }
.slip-head { display: flex; align-items: center; gap: 12rpx; padding: 12rpx 16rpx; background: #f0fdfa; border-bottom: 1rpx solid #ccfbf1; }
.slip-t { font-size: 24rpx; font-weight: 700; color: #134e4a; }
.slip-time { margin-left: auto; font-size: 20rpx; color: #64748b; }
.slip-st { font-size: 21rpx; font-weight: 700; padding: 2rpx 12rpx; border-radius: 6rpx; color: #fff; &.win { background: #16a34a; } &.lose { background: #dc2626; } &.wait { background: #64748b; } &.unk { background: #94a3b8; } }
.slip-leg { padding: 14rpx 16rpx; border-bottom: 1rpx solid #f1f5f9; }
.slip-teams { display: flex; align-items: center; }
.slip-team { flex: 1; font-size: 28rpx; font-weight: 700; color: #0f172a; &.r { text-align: right; } }
.slip-vs { font-size: 21rpx; color: #94a3b8; margin: 0 14rpx; }
.slip-line { display: flex; align-items: center; justify-content: center; gap: 14rpx; margin-top: 6rpx; }
.slip-ko { font-size: 21rpx; color: #64748b; }
.slip-score { font-size: 22rpx; font-weight: 700; color: #b45309; }
.slip-res { font-size: 20rpx; font-weight: 700; padding: 0 10rpx; border-radius: 6rpx; &.win { color: #16a34a; background: #dcfce7; } &.lose { color: #dc2626; background: #fee2e2; } }
.slip-pick { display: flex; align-items: baseline; justify-content: center; gap: 12rpx; margin-top: 10rpx; padding: 10rpx 0; background: #f8fafc; border-radius: 6rpx; }
.slip-mk { font-size: 23rpx; color: #475569; }
.slip-pk { font-size: 28rpx; font-weight: 700; color: #0f766e; }
.slip-od { font-size: 25rpx; font-weight: 700; color: #dc2626; }
.slip-foot { display: flex; padding: 12rpx 8rpx; }
.slip-cell { flex: 1; display: flex; flex-direction: column; align-items: center; }
.slip-k { font-size: 20rpx; color: #94a3b8; }
.slip-v { font-size: 25rpx; font-weight: 700; color: #0f172a; margin-top: 2rpx; }
.slip-note { display: block; padding: 0 16rpx 12rpx; font-size: 19rpx; color: #94a3b8; text-align: center; }
.tw-orig-bar { margin-top: 12rpx; }
.tw-orig-t { font-size: 21rpx; color: #64748b; }
.tw-orig { display: block; margin-top: 8rpx; padding: 10rpx 14rpx; font-size: 22rpx; color: #64748b; line-height: 1.5; background: #f8fafc; border-radius: 6rpx; white-space: pre-wrap; word-break: break-word; }
.tw-foot { margin-top: 18rpx; font-size: 20rpx; color: #94a3b8; line-height: 1.5; text-align: center; }
</style>
