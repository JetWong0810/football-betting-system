<template>
  <view class="batch-page" :class="{ 'sim-pad': simBet.hasLegs }">
    <view class="summary-bar">
      <view class="sum-row">
        <view class="date-nav">
          <text class="date-arr" :class="{ disabled: !prevSaleDate }" @tap.stop="goPrevDate">‹</text>
          <text class="sum-title date-tap" @tap="openCalendar">{{ dateLabel }} 同赔分析</text>
          <text class="date-arr" :class="{ disabled: !nextSaleDate }" @tap.stop="goNextDate">›</text>
        </view>
        <view class="sum-right">
          <view
            class="refresh-btn"
            :class="{ spinning: loading || refreshing }"
            @tap="refreshBatch"
          >
            <view class="ico ico-refresh"></view>
          </view>
          <view class="art-btn" @tap="goArticles">
            <view class="ico ico-doc"></view>
          </view>
          <view class="art-btn cm-entry" @tap="goCustom">
            <text class="cm-entry-t">自选</text>
          </view>
          <view
            class="sim-toggle"
            :class="{ on: simBet.simMode }"
            @tap="simBet.toggleSimMode()"
          >
            <view class="ico ico-ticket"></view>
          </view>
          <text class="sum-total">
            <template v-if="hasFilter">已筛 {{ filteredItems.length }}/{{ summary.total }}</template>
            <template v-else>{{ summary.total }} 场</template>
          </text>
        </view>
      </view>
      <view class="status-row">
        <view
          class="status-tab"
          :class="{ on: status === 'not_started' }"
          @tap="switchStatus('not_started')"
        >
          <view class="ico ico-live"></view>
          <text>在售</text>
        </view>
        <view
          class="status-tab"
          :class="{ on: status === 'finished' }"
          @tap="switchStatus('finished')"
        >
          <view class="ico ico-done"></view>
          <text>已结束</text>
        </view>
      </view>
      <view class="sum-stats">
        <text class="st upper">上盘 {{ summary.upper }}</text>
        <text class="st-sep">·</text>
        <text class="st lower">下盘 {{ summary.lower }}</text>
        <text class="st-sep">·</text>
        <text class="st neutral">中性 {{ summary.neutral }}</text>
        <template v-if="isFinished && summary.hitTotal">
          <text class="st-sep">·</text>
          <text class="st hit">命中 {{ summary.hitRate }}%</text>
        </template>
      </view>
      <view v-if="isFinished && summary.hitTotal" class="sum-stats single-split">
        <text class="st single-stat">单关 {{ summary.single?.hitRate ?? 0 }}%（{{ summary.single?.hits || 0 }}/{{ summary.single?.total || 0 }}）</text>
        <text class="st-sep">·</text>
        <text class="st">非单 {{ summary.nonSingle?.hitRate ?? 0 }}%（{{ summary.nonSingle?.hits || 0 }}/{{ summary.nonSingle?.total || 0 }}）</text>
        <text v-if="summary.singleCount" class="st-sep">·</text>
        <text v-if="summary.singleCount" class="st">单关场 {{ summary.singleCount }}</text>
      </view>
      <view v-if="simBet.simMode && dateConfirmed.length" class="sum-sim-hist">
        <text
          v-for="s in dateConfirmed.slice(0, 3)"
          :key="s.id"
          class="sim-hist-item"
          :class="[s.status, s.result]"
        >{{ s.parlayLabel }} {{ s.combinedSafety }} · {{ slipResultLabel(s) }}{{ slipStakeBrief(s) }}{{ slipLegSettleBrief(s) }}</text>
      </view>
    </view>

    <view class="ctrl-bar" v-if="!loading && items.length">
      <view class="ctrl-row">
        <text class="ctrl-lab">排序</text>
        <text class="ctrl-btn" :class="{ active: sortMode === 'default' }" @tap="sortMode = 'default'">默认</text>
        <text class="ctrl-btn" :class="{ active: sortMode === 'time' }" @tap="sortMode = 'time'">时间</text>
        <text class="ctrl-btn" :class="{ active: sortMode === 'hitPct' }" @tap="sortMode = 'hitPct'">赢盘率</text>
        <text class="ctrl-btn" :class="{ active: sortMode === 'homeWin' }" @tap="sortMode = 'homeWin'">主胜率</text>
        <text class="ctrl-btn" :class="{ active: sortMode === 'homeLoss' }" @tap="sortMode = 'homeLoss'">主负率</text>
        <text class="ctrl-btn" :class="{ active: sortMode === 'refScore' }" @tap="sortMode = 'refScore'">分数</text>
        <text class="ctrl-btn" :class="{ active: sortMode === 'stability' }" @tap="sortMode = 'stability'">稳度</text>
      </view>
      <view class="ctrl-row">
        <text class="ctrl-lab">筛选</text>
        <text class="ctrl-btn stable" :class="{ active: stablePick }" @tap="toggleStablePick">今日稳</text>
        <text class="ctrl-btn" :class="{ active: !dirFilters.length }" @tap="dirFilters = []">全部</text>
        <text class="ctrl-btn upper" :class="{ active: dirFilters.includes('upper') }" @tap="toggleFilter('upper')">上盘</text>
        <text class="ctrl-btn lower" :class="{ active: dirFilters.includes('lower') }" @tap="toggleFilter('lower')">下盘</text>
        <text class="ctrl-btn" :class="{ active: dirFilters.includes('neutral') }" @tap="toggleFilter('neutral')">中性</text>
        <text
          v-if="isFinished && summary.hitTotal"
          class="ctrl-btn hit"
          :class="{ active: dirFilters.includes('hit') }"
          @tap="toggleFilter('hit')"
        >命中</text>
        <text
          class="ctrl-btn sample"
          :class="{ active: dirFilters.includes('sample8') }"
          @tap="toggleFilter('sample8')"
        >同赔≥8</text>
        <text
          class="ctrl-btn hitpct"
          :class="{ active: dirFilters.includes('hitPct65') }"
          @tap="toggleFilter('hitPct65')"
        >赢盘≥65%</text>
        <text
          class="ctrl-btn score"
          :class="{ active: dirFilters.includes('score48') }"
          @tap="toggleFilter('score48')"
        >分数≥48</text>
        <text
          class="ctrl-btn single"
          :class="{ active: dirFilters.includes('single') }"
          @tap="toggleFilter('single')"
        >单关</text>
        <text
          class="ctrl-btn deep"
          :class="{ active: dirFilters.includes('deep') }"
          @tap="toggleFilter('deep')"
        >深盘≥0.75</text>
      </view>
      <view class="ctrl-row">
        <text class="ctrl-lab">变动</text>
        <text class="ctrl-btn" :class="{ active: !moveFilters.length }" @tap="moveFilters = []">全部</text>
        <text class="ctrl-btn move-up" :class="{ active: moveFilters.includes('up') }" @tap="toggleMoveFilter('up')">上升</text>
        <text class="ctrl-btn move-down" :class="{ active: moveFilters.includes('down') }" @tap="toggleMoveFilter('down')">下降</text>
        <text class="ctrl-btn" :class="{ active: moveFilters.includes('flat') }" @tap="toggleMoveFilter('flat')">不变</text>
      </view>
      <view class="filter-count" v-if="hasFilter">
        <text class="fc-main">已筛 {{ filteredItems.length }} 场</text>
        <text class="fc-sub">共 {{ summary.total }} 场</text>
        <text v-if="isFinished" class="fc-hit">命中 {{ filteredHitCount }}/{{ filteredItems.length }}</text>
        <text class="fc-clear" @tap="clearFilter">清除</text>
      </view>
      <view class="stable-banner" v-if="stablePick">
        <text v-if="stableRecs.length" class="sb-main">稳度推荐 {{ stableRecs.length }} 场</text>
        <text v-else class="sb-empty">无同赔≥8 的配对场（下盘+下降 / 上盘+上升）</text>
        <text
          v-for="(it, i) in stableRecs"
          :key="'rec-' + it.matchId"
          class="sb-item"
          :class="it.f6?.direction || 'neutral'"
        >稳{{ i + 1 }} {{ it.league || '' }} {{ dirLabel(it.f6?.direction) }} {{ stabilityOf(it).score }}</text>
      </view>
    </view>

    <view v-if="loading" class="state-hint"><text>分析中…</text></view>
    <view v-else-if="items.length === 0" class="state-hint">
      <text>该日无{{ isFinished ? '已结束' : '在售' }}竞彩比赛</text>
    </view>
    <view v-else-if="filteredItems.length === 0" class="state-hint">
      <text>{{ stablePick ? '无同赔≥8 的配对场（下盘+下降 / 上盘+上升）' : '当前筛选无场次' }}</text>
      <text class="state-clear" @tap="clearFilter">清除筛选</text>
    </view>

    <scroll-view v-else class="card-list" scroll-y>
      <view class="card-list-inner">
        <view
          v-for="it in filteredItems"
          :key="it.matchId"
          class="match-card"
          :class="{ pinned: isPinned(it.matchId), rec1: recRank(it) === 1, rec2: recRank(it) === 2 }"
          @touchstart="onCardPressStart($event, it)"
          @touchmove="onCardPressMove"
          @touchend="cancelCardPress"
          @touchcancel="cancelCardPress"
          @mousedown="onCardPressStart($event, it)"
          @mouseup="cancelCardPress"
          @mouseleave="cancelCardPress"
          @contextmenu.prevent
        >
          <view class="row-meta">
            <text class="league">{{ it.league || '-' }}</text>
            <text class="time">{{ (it.matchTime || '').slice(0, 5) }}</text>
            <text v-if="it.isSingle" class="single-tag">单关</text>
            <text v-if="it.beidanDeep" class="beidan-tag">北单1.5</text>
            <text v-if="it.beidanFlip" class="beidan-flip-tag">北单反向</text>
            <text v-if="recRank(it)" class="rec-tag" :class="'rec-' + recRank(it)">稳{{ recRank(it) }}</text>
            <view class="dir-wrap">
              <text class="dir" :class="[it.f6?.direction || 'neutral', refTier(it.f6)]">{{ dirLabel(it.f6?.direction) }}</text>
              <text
                v-if="it.f6?.refScore != null"
                class="ref-score"
                :class="[it.f6?.direction || 'neutral', refTier(it.f6)]"
              >{{ it.f6.refScore }}</text>
            </view>
            <view v-if="articleCount(it)" class="art-icon" @tap.stop="openArticles(it)">
              <view class="ico ico-doc"></view>
              <text class="art-n">{{ articleCount(it) }}</text>
            </view>
            <view class="chat-icon" :class="{ chatted: chattedSet[it.matchId] }" @tap.stop="openChat(it)">
              <view class="ico ico-chat"></view>
              <view v-if="chattedSet[it.matchId]" class="chat-dot"></view>
            </view>
            <view class="predict-icon" @tap.stop="goPredict(it)">
              <view class="ico ico-trend"></view>
            </view>
          </view>
          <view v-if="simBet.simMode" class="row-sim">
            <text
              class="sim-pick"
              :class="{ disabled: it.ahHandicap == null, active: !!simBet.findLeg(it.matchId) }"
              @tap.stop="openSimPick(it)"
            >{{ simPickLabel(it) }}</text>
          </view>

          <view class="row-teams">
            <text class="team home">{{ it.homeTeam?.name }}</text>
            <text class="vs">vs</text>
            <text class="team away">{{ it.awayTeam?.name }}</text>
          </view>
          <view class="row-stable" v-if="showStability">
            <text class="stb-score">稳度 {{ stabilityOf(it).score }}</text>
            <text
              v-for="r in stabilityOf(it).reasons"
              :key="r"
              class="stb-tag"
            >{{ r }}</text>
            <text v-if="stabilityOf(it).nspf" class="stb-miss">让球同赔</text>
            <text v-else-if="!stabilityOf(it).paired" class="stb-miss">未配对</text>
            <text v-else-if="stabilityOf(it).sampleThin" class="stb-miss">样本不足</text>
          </view>

          <!-- 核心结论 -->
          <view class="row-hit" v-if="ahStats(it.f6).total > 0">
            <view class="hit-top">
              <text class="pct" :class="focusSide(it.f6)">{{ focusPct(it.f6) }}%</text>
              <text class="pct-lab" :class="focusSide(it.f6)">{{ focusHitLabel(it.f6, it) }}</text>
              <text class="sample">{{ ahStats(it.f6).upper }}/{{ ahStats(it.f6).lower }}/{{ ahStats(it.f6).push }} · {{ ahStats(it.f6).total }}场</text>
            </view>
            <view class="bar">
              <view class="bar-u" :style="{ width: ahStats(it.f6).upperPct + '%' }"></view>
              <view class="bar-l" :style="{ width: ahStats(it.f6).lowerPct + '%' }"></view>
            </view>
            <view class="reason-row" v-if="unbeatenLabel(it.f6)">
              <text class="reason" :class="it.f6?.direction">{{ unbeatenLabel(it.f6) }}</text>
            </view>
          </view>
          <view class="row-hit empty" v-else>
            <text class="reason">{{ it.f6?.reason || '暂无同赔样本' }}</text>
          </view>

          <!-- 亚盘盘口: 初/终; 无数据时显示「无数据」 -->
          <view class="row-ah">
            <text class="ah-lab">亚盘</text>
            <template v-if="hasAh(it)">
              <text class="ah-muted">初</text>
              <text class="ah-num">{{ ahOpenOf(it) != null ? fmtAh(ahOpenOf(it)) : '-' }}</text>
              <text class="ah-muted">→</text>
              <text class="ah-muted">终</text>
              <text class="ah-num">{{ ahCloseOf(it) != null ? fmtAh(ahCloseOf(it)) : '-' }}</text>
              <text v-if="ahMoveLabel(it)" class="ah-move" :class="ahMoveClass(it)">{{ ahMoveLabel(it) }}</text>
            </template>
            <text v-else class="ah-miss">无数据</text>
            <template v-if="isFinished && it.actualScore">
              <text class="ac-sep">·</text>
              <text class="ac-score">{{ it.actualScore }}</text>
              <text class="ac-sep">·</text>
              <text :class="resultClass(it.actualResult)">{{ it.actualResult || '-' }}</text>
              <text class="ac-sep">·</text>
              <text :class="ahResultClass(it.actualAh)">{{ it.actualAh || '-' }}</text>
              <text v-if="it.hit === true" class="ac-hit">命中</text>
              <text v-else-if="it.hit === false" class="ac-miss">未中</text>
            </template>
          </view>

          <!-- 赔率一行: 有胜平负显示竞彩; 仅让球胜平负显示让球盘 -->
          <view class="row-odds" v-if="jcOdds(it)">
            <text class="ol-lab">{{ oddsLab(it) }}</text>
            <text class="ol-muted">初</text>
            <text :class="lowClass(jcOdds(it).initial, 'win')">{{ fmt(jcOdds(it).initial.win) }}</text>
            <text :class="lowClass(jcOdds(it).initial, 'draw')">{{ fmt(jcOdds(it).initial.draw) }}</text>
            <text :class="lowClass(jcOdds(it).initial, 'loss')">{{ fmt(jcOdds(it).initial.lose) }}</text>
            <text class="ol-muted">→</text>
            <text class="ol-muted">终</text>
            <text :class="lowClass(jcOdds(it).current, 'win')">{{ fmt(jcOdds(it).current.win) }}</text>
            <text :class="lowClass(jcOdds(it).current, 'draw')">{{ fmt(jcOdds(it).current.draw) }}</text>
            <text :class="lowClass(jcOdds(it).current, 'loss')">{{ fmt(jcOdds(it).current.lose) }}</text>
            <text class="ol-move" :class="moveClass(jcOdds(it))">{{ moveLabel(jcOdds(it)) }}</text>
          </view>

          <!-- 聊天里 AI 最近一次给出的让球/大小球倾向(比赛有比分后按倾向发出时的盘口结算) -->
          <view class="row-ai" v-if="aiCard(it)">
            <text class="ai-lab">AI倾向</text>
            <view v-for="seg in aiSegs(it)" :key="seg.k" class="ai-seg">
              <text class="ai-k">{{ seg.k }}</text>
              <text class="ai-v" :class="{ none: seg.none }">{{ seg.text }}</text>
              <text v-if="seg.res" class="ai-res" :class="seg.cls">{{ seg.res }}</text>
            </view>
            <text class="ai-at">{{ aiCard(it).at }}</text>
          </view>

          <view class="row-detail" @tap="openSimilar(it)">
            <view class="spf-stat" v-if="spfStats(it.f6).total">
              <text class="r-win">{{ spfCountLab(it).win }} {{ spfStats(it.f6).win }}</text>
              <text class="r-draw">{{ spfCountLab(it).draw }} {{ spfStats(it.f6).draw }}</text>
              <text class="r-loss">{{ spfCountLab(it).loss }} {{ spfStats(it.f6).loss }}</text>
            </view>
            <text class="detail-link">同赔详情 {{ it.f6?.matches?.length || 0 }} 场 ›</text>
          </view>
        </view>
      </view>
    </scroll-view>

    <SimBetLineSheet
      :visible="showSimSheet"
      :home-team="simTarget?.homeTeam?.name || ''"
      :away-team="simTarget?.awayTeam?.name || ''"
      :main-hc="simTarget?.ahHandicap"
      :matches="simTarget?.f6?.matches || []"
      :f6-direction="simTarget?.f6?.direction || 'neutral'"
      :ref-score="simTarget?.f6?.refScore"
      :low-key="lowKeyFromSpf(jcOdds(simTarget))"
      :selected-side="simBet.findLeg(simTarget?.matchId)?.side"
      :selected-line="simBet.findLeg(simTarget?.matchId)?.line"
      @close="closeSimPick"
      @pick="onSimPick"
    />
    <SimBetSlip />

    <SimilarOddsModal
      :visible="showSimilar"
      :match-id="similarMatchId"
      :league="similarLeagueName"
      :initial-matches="similarDefaultMatches"
      :initial-ref-score="similarDefaultRef"
      :initial-snapshots="similarDefaultSnapshots"
      :odds-kind="similarOddsKind"
      @close="closeSimilar"
      @same-event="onSimilarSameEvent"
    />

    <view v-if="showPinSheet" class="app-mask pin-sheet-mask" @tap="closePinSheet"></view>
    <view v-if="showPinSheet" class="pin-sheet show" @tap.stop>
      <view class="pin-sheet-bar"></view>
      <view class="pin-sheet-head">
        <view class="pin-sheet-titles">
          <text class="pin-sheet-teams">{{ pinSheetTeams }}</text>
          <text class="pin-sheet-hint">{{ pinSheetHint }}</text>
        </view>
        <text class="pin-sheet-close" @tap="closePinSheet">关闭</text>
      </view>
      <text
        class="pin-sheet-act"
        :class="{ off: pinSheetPinned }"
        @tap="confirmPinSheet"
      >{{ pinSheetPinned ? '取消置顶' : '置顶' }}</text>
    </view>

    <!-- 日期选择 -->
    <view class="cal-mask" v-if="showCalendar" @tap="showCalendar = false"></view>
    <view class="cal-panel" :class="{ visible: showCalendar }">
      <view class="cal-header">
        <text class="cal-cancel" @tap="showCalendar = false">取消</text>
        <text class="cal-title">选择日期</text>
        <text class="cal-confirm" @tap="confirmCalendar">确定</text>
      </view>
      <view class="cal-body">
        <view class="cal-nav">
          <text class="cal-arrow" @tap="calPrevMonth">&lt;</text>
          <text class="cal-month">{{ calYear }}年{{ calMonth }}月</text>
          <text class="cal-arrow" @tap="calNextMonth">&gt;</text>
        </view>
        <view class="cal-weekdays">
          <text class="cal-wd" v-for="w in ['日','一','二','三','四','五','六']" :key="w">{{ w }}</text>
        </view>
        <view class="cal-days">
          <text
            v-for="(d, i) in calDays"
            :key="i"
            class="cal-day"
            :class="{
              'cal-other': d.other,
              'cal-today': d.isToday,
              'cal-selected': d.dateStr === calSelected,
              'cal-has': !d.other && saleDateSet.has(d.dateStr),
            }"
            @tap="!d.other && (calSelected = d.dateStr)"
          >{{ d.day }}</text>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
import { ref, computed, reactive } from 'vue'
import { onLoad, onShow } from '@dcloudio/uni-app'
import { request } from '@/utils/http'
import { requireAuth, isLoggedIn } from '@/utils/auth'
import { getMatchCounts } from '@/utils/wxArticles'
import { useSimBetStore } from '@/stores/simBetStore'
import { lowKeyFromSpf, upperSideForHc } from '@/utils/simBet'
import { calcSimilarStats, filterSimilarWithAh } from '@/utils/similarStats'
import SimBetLineSheet from '@/components/SimBetLineSheet.vue'
import SimBetSlip from '@/components/SimBetSlip.vue'
import SimilarOddsModal from '@/components/SimilarOddsModal.vue'
import { hasNote, ratingFullLabel, cloneStructure, formatNoteContent, pickSimilarVerdict, pickSingleFitVerdict } from '@/utils/matchNote'
import { calcStability, cmpStability, pickStableRecs } from '@/utils/stabilityScore'

const simBet = useSimBetStore()
const date = ref('')
const status = ref('not_started')
const loading = ref(true)
const refreshing = ref(false)
const items = ref([])
const chattedSet = ref({})
const aiMap = ref({})
function aiCard(it) {
  const c = aiMap.value[it?.matchId]
  return c && (c.ah || c.ou || c.bet) ? { ...c, at: [c.ah, c.ou, c.bet].filter(Boolean).map((x) => x.at).sort().pop() } : null
}
function fmtHc(n) {
  if (n == null) return ''
  const v = Math.round(Number(n) * 100) / 100
  return v === 0 ? '0' : (v > 0 ? '+' : '') + v
}
function aiSegs(it) {
  const c = aiMap.value[it?.matchId] || {}
  const out = []
  const tail = (x) => (x.strength ? '·' + x.strength : '')
  const resOf = (x) => (x.late ? { res: '开赛后', cls: 'push' } : x.result ? { res: x.result, cls: x.result === '命中' ? 'hit' : x.result === '未中' ? 'miss' : 'push' } : {})
  if (c.ah) {
    const x = c.ah
    if (x.pickHome == null) out.push({ k: '让球', text: x.pick, none: x.pick === '不确定', ...resOf(x) })
    else out.push({ k: '让球', text: `${x.pick} ${x.pickHome ? it.homeTeam?.name : it.awayTeam?.name} ${fmtHc(x.line)}${tail(x)}`, ...resOf(x) })
  }
  if (c.ou) {
    const x = c.ou
    if (x.line == null || x.pick === '不确定') out.push({ k: '大小球', text: x.pick, none: x.pick === '不确定', ...resOf(x) })
    else out.push({ k: '大小球', text: `${x.pick} ${x.line}${tail(x)}`, ...resOf(x) })
  }
  if (c.bet) {
    const x = c.bet
    const where = x.market === '让球'
      ? `${x.pick} ${x.pickHome == null ? '' : x.pickHome ? it.homeTeam?.name : it.awayTeam?.name} ${fmtHc(x.line)}`
      : `${x.pick} ${x.line}`
    out.push({ k: '方案', text: `${where} @${x.water}${x.level ? '·' + x.level : ''}`, ...resOf(x) })
  }
  return out
}
async function loadChatted(list) {
  const ids = (list || []).map((x) => x.matchId).filter(Boolean)
  if (!ids.length) return
  try {
    const r = await request({ url: '/api/predict/chat-stats/chatted', data: { ids: ids.join(',') } })
    const m = {}
    ;(r?.ids || []).forEach((id) => { m[id] = true })
    chattedSet.value = m
    aiMap.value = r?.verdicts || {}
  } catch (e) { /* 标记失败不影响列表 */ }
}
const articleCounts = ref({})
const articleCount = (it) => articleCounts.value[it.matchId] || 0
async function loadArticleCounts(list) {
  articleCounts.value = {}
  if (!isLoggedIn() || !list?.length) return
  try {
    const res = await getMatchCounts(list.map((x) => x.matchId))
    articleCounts.value = res.counts || {}
  } catch (e) { /* 角标是锦上添花,失败不打扰 */ }
}
function goCustom() {
  if (!requireAuth()) return
  uni.navigateTo({ url: '/pages/custom/list' })
}
function goArticles() {
  if (!requireAuth()) return
  uni.navigateTo({ url: '/pages/articles/list' })
}
function openArticles(it) {
  if (cardTapBlocked()) return
  uni.navigateTo({ url: `/pages/articles/list?matchId=${encodeURIComponent(it.matchId)}` })
}
const summary = ref({ total: 0, upper: 0, lower: 0, neutral: 0 })
const saleDates = ref([])
/** 翻页用: 在售∪已结束售卖日, 避免「在售」稀疏日期导致跨大半个月 */
const navDates = ref([])
const showCalendar = ref(false)
const calYear = ref(2026)
const calMonth = ref(6)
const calSelected = ref('')
const showSimilar = ref(false)
const similarDefaultMatches = ref([])
const similarDefaultRef = ref(null)
const similarDefaultSnapshots = ref([])
const similarOddsKind = ref('spf')
const similarMatchId = ref('')
const similarLeagueName = ref('')

function applySimilarList(list) {
  const rows = list || []
  if (similarOddsKind.value === 'nspf') return rows
  return filterSimilarWithAh(rows)
}
const showSimSheet = ref(false)
const simTarget = ref(null)
/** matchId -> { content, rating, updatedAt } */
const noteMap = reactive({})
const showNoteEditor = ref(false)
const noteTarget = ref(null)
const noteSaving = ref(false)
const noteMaxLen = 5000
const noteHints = computed(() => {
  const it = noteTarget.value
  if (!it) return {}
  return {
    isSingle: !!it.isSingle,
    hc: it.ahHandicap,
    jcMove: lowMoveDir(jcOdds(it)),
  }
})
/** 多选: upper/lower/neutral/hit */
const dirFilters = ref([])
/** 多选: up/down/flat — 低赔方(让球方)初→终 */
const moveFilters = ref([])
/** 今日稳: 只保留方向-变动配对场, 并按稳度排、标 1–2 场推荐 */
const stablePick = ref(false)
/** default | time | hitPct | homeWin | homeLoss | refScore | stability */
const sortMode = ref('default')
const PIN_KEY = 'batch-similar-pins'
const pinnedIds = ref(loadPinnedIds())
const pinSheetItem = ref(null)
const showPinSheet = computed(() => !!pinSheetItem.value)
const pinSheetPinned = computed(() => isPinned(pinSheetItem.value?.matchId))
const pinSheetTeams = computed(() => {
  const it = pinSheetItem.value
  if (!it) return ''
  return `${it.homeTeam?.name || '主队'} vs ${it.awayTeam?.name || '客队'}`
})
const pinSheetHint = computed(() => (
  pinSheetPinned.value
    ? '已置顶，默认排序时固定在列表最前'
    : '置顶后，默认排序时排在列表最前'
))

const isFinished = computed(() => status.value === 'finished')
const hasFilter = computed(() => dirFilters.value.length > 0 || moveFilters.value.length > 0 || stablePick.value)
const showStability = computed(() => stablePick.value || sortMode.value === 'stability')
/** 默认排序且无筛选时置顶才浮到最上；有筛选/非默认排序则按条件排 */
const pinToTop = computed(() => sortMode.value === 'default' && !hasFilter.value)
const pinnedSet = computed(() => new Set(pinnedIds.value))
const dateLabel = computed(() => (date.value || '').slice(5) || '--')
/** 日历打点用全量售卖日, 方便从在售点进已结束期 */
const saleDateSet = computed(() => new Set(navDates.value.length ? navDates.value : saleDates.value))

/** 按日历早晚翻期; 用 navDates(双状态并集) */
const sortedNavDates = computed(() => [...navDates.value].sort())
const dateIndex = computed(() => sortedNavDates.value.indexOf(date.value))
const prevSaleDate = computed(() => {
  const i = dateIndex.value
  return i > 0 ? sortedNavDates.value[i - 1] : null
})
const nextSaleDate = computed(() => {
  const i = dateIndex.value
  const list = sortedNavDates.value
  return i >= 0 && i < list.length - 1 ? list[i + 1] : null
})

const calDays = computed(() => {
  const y = calYear.value
  const m = calMonth.value
  const firstDay = new Date(y, m - 1, 1).getDay()
  const daysInMonth = new Date(y, m, 0).getDate()
  const daysInPrev = new Date(y, m - 1, 0).getDate()
  const today = new Date().toISOString().slice(0, 10)
  const cells = []
  for (let i = firstDay - 1; i >= 0; i--) {
    const day = daysInPrev - i
    const pm = m - 1 < 1 ? 12 : m - 1
    const py = m - 1 < 1 ? y - 1 : y
    cells.push({
      day,
      other: true,
      dateStr: `${py}-${String(pm).padStart(2, '0')}-${String(day).padStart(2, '0')}`,
      isToday: false,
    })
  }
  for (let d = 1; d <= daysInMonth; d++) {
    const dateStr = `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`
    cells.push({ day: d, other: false, dateStr, isToday: dateStr === today })
  }
  const remaining = 42 - cells.length
  for (let d = 1; d <= remaining; d++) {
    const nm = m + 1 > 12 ? 1 : m + 1
    const ny = m + 1 > 12 ? y + 1 : y
    cells.push({
      day: d,
      other: true,
      dateStr: `${ny}-${String(nm).padStart(2, '0')}-${String(d).padStart(2, '0')}`,
      isToday: false,
    })
  }
  return cells
})

function calPrevMonth() {
  if (calMonth.value === 1) {
    calMonth.value = 12
    calYear.value--
  } else calMonth.value--
}
function calNextMonth() {
  if (calMonth.value === 12) {
    calMonth.value = 1
    calYear.value++
  } else calMonth.value++
}

function openCalendar() {
  const base = date.value || saleDates.value[0] || new Date().toISOString().slice(0, 10)
  const [y, m] = base.split('-').map(Number)
  calYear.value = y
  calMonth.value = m
  calSelected.value = base
  showCalendar.value = true
}

function confirmCalendar() {
  if (calSelected.value) switchDate(calSelected.value)
  showCalendar.value = false
}

function goPrevDate() {
  if (prevSaleDate.value) switchDate(prevSaleDate.value)
}
function goNextDate() {
  if (nextSaleDate.value) switchDate(nextSaleDate.value)
}

async function switchDate(next) {
  if (!next || next === date.value) return
  date.value = next
  if (!saleDates.value.includes(next)) {
    saleDates.value = [next, ...saleDates.value]
  }
  if (!navDates.value.includes(next)) {
    navDates.value = [...navDates.value, next].sort()
  }
  if (simBet.hasLegs) simBet.clearLegs()
  await loadBatch({ autoFlipStatus: true })
}

async function switchStatus(next) {
  if (!next || next === status.value) return
  status.value = next
  if (simBet.hasLegs) simBet.clearLegs()
  await loadSaleDates()
  // 当前日期若不在新状态的日期列表里, 落到最近一期
  if (saleDates.value.length && !saleDates.value.includes(date.value)) {
    date.value = status.value === 'finished'
      ? saleDates.value[0]
      : (saleDates.value[saleDates.value.length - 1] || saleDates.value[0])
  }
  await loadBatch()
}

async function loadSaleDates() {
  const otherStatus = status.value === 'not_started' ? 'finished' : 'not_started'
  try {
    const [cur, other] = await Promise.all([
      request({ url: '/api/predict/dates', data: { status: status.value } }),
      request({ url: '/api/predict/dates', data: { status: otherStatus } }),
    ])
    saleDates.value = cur?.dates || []
    if (date.value && !saleDates.value.includes(date.value)) {
      saleDates.value = [date.value, ...saleDates.value]
    }
    const merged = new Set([...(cur?.dates || []), ...(other?.dates || [])])
    if (date.value) merged.add(date.value)
    navDates.value = [...merged].sort()
  } catch {
    saleDates.value = date.value ? [date.value] : []
    navDates.value = [...saleDates.value]
  }
}

async function fetchBatch(forStatus) {
  return request({
    url: '/api/predict/batch-similar',
    data: { date: date.value, status: forStatus },
    timeout: 30000,
  })
}

function simPickLabel(it) {
  const leg = simBet.findLeg(it.matchId)
  if (leg) return `${leg.pickLabel} · ${leg.safetyScore}`
  if (it.ahHandicap == null) return '无亚盘'
  return '选盘'
}
function openSimPick(it) {
  if (cardTapBlocked()) return
  if (it.ahHandicap == null) {
    uni.showToast({ title: '该场无亚盘数据', icon: 'none' })
    return
  }
  simTarget.value = it
  showSimSheet.value = true
}
function closeSimPick() {
  showSimSheet.value = false
  simTarget.value = null
}
function onSimPick(cell) {
  const it = simTarget.value
  if (!it) return
  simBet.setLeg({
    matchId: it.matchId,
    homeTeam: it.homeTeam?.name || '',
    awayTeam: it.awayTeam?.name || '',
    league: it.league || '',
    matchTime: it.matchTime || '',
    mainHc: it.ahHandicap,
    side: cell.side,
    line: cell.line,
    safetyScore: cell.safetyScore,
    scoreSource: cell.scoreSource,
    sample: cell.sample,
    notLoseRate: cell.notLoseRate,
    expUnit: cell.expUnit,
    f6Direction: it.f6?.direction || 'neutral',
    date: date.value,
  })
  closeSimPick()
}
function applySimSettlement() {
  const map = {}
  for (const it of items.value) {
    const score = it.actualScore
    if (!score || typeof score !== 'string' || !score.includes('-')) continue
    const [hs, aws] = score.split('-').map(Number)
    if (Number.isNaN(hs) || Number.isNaN(aws)) continue
    map[it.matchId] = { homeScore: hs, awayScore: aws }
  }
  if (Object.keys(map).length) simBet.settleWithScores(map)
}

const dateConfirmed = computed(() =>
  simBet.confirmed.filter((s) => !s.date || s.date === date.value)
)
function slipResultLabel(s) {
  if (s.status !== 'settled') return '待结算'
  return ({ win: '赢', lose: '输', half: '半', push: '走水' })[s.result] || s.result || '-'
}
function slipLegSettleBrief(s) {
  if (!s?.legs?.length) return ''
  const parts = s.legs
    .filter((l) => l.settle?.label)
    .map((l) => l.settle.label)
  if (!parts.length) return ''
  return ` (${parts.join('/')})`
}
function slipStakeBrief(s) {
  if (s?.suggestedStake == null) return ''
  return ` · 建议¥${s.suggestedStake}`
}

const DIR_ORDER = { upper: 0, lower: 1, neutral: 2 }
function itemHitPct(it) {
  return focusPct(it?.f6) || 0
}
function itemHomeWinPct(it) {
  const s = spfStats(it?.f6)
  return s?.total ? s.winPct : -1
}
function itemHomeLossPct(it) {
  const s = spfStats(it?.f6)
  return s?.total ? s.lossPct : -1
}
function itemSpfTotal(it) {
  return spfStats(it?.f6)?.total || 0
}
function cmpSpfRate(a, b, pctOf) {
  const bigA = itemSpfTotal(a) > 4 ? 1 : 0
  const bigB = itemSpfTotal(b) > 4 ? 1 : 0
  if (bigA !== bigB) return bigB - bigA
  const d = pctOf(b) - pctOf(a)
  if (d !== 0) return d
  return itemRefScore(b) - itemRefScore(a)
}
function itemRefScore(it) {
  const s = it?.f6?.refScore
  return s == null ? -1 : Number(s)
}
function itemTimeValue(it) {
  const rawTime = String(it?.matchTime || '')
  const fullInTime = rawTime.match(/(\d{4})-(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?/)
  if (fullInTime) {
    const [, y, mo, d, h, mi, s = '0'] = fullInTime
    return new Date(Number(y), Number(mo) - 1, Number(d), Number(h), Number(mi), Number(s)).getTime()
  }

  const rawDate = String(it?.matchDate || '')
  const dateMatch = rawDate.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/)
  const timeMatch = rawTime.match(/(\d{1,2}):(\d{2})(?::(\d{2}))?/)
  if (!dateMatch || !timeMatch) return Number.MAX_SAFE_INTEGER

  const [, y, mo, d] = dateMatch
  const [, h, mi, s = '0'] = timeMatch
  const value = new Date(Number(y), Number(mo) - 1, Number(d), Number(h), Number(mi), Number(s)).getTime()
  return Number.isNaN(value) ? Number.MAX_SAFE_INTEGER : value
}
const sortedItems = computed(() => {
  const list = [...items.value]
  const mode = sortMode.value
  if (mode === 'time') {
    return list.sort((a, b) => {
      const d = itemTimeValue(a) - itemTimeValue(b)
      if (d !== 0) return d
      return itemRefScore(b) - itemRefScore(a)
    })
  }
  if (mode === 'hitPct') {
    return list.sort((a, b) => {
      const d = itemHitPct(b) - itemHitPct(a)
      if (d !== 0) return d
      return itemRefScore(b) - itemRefScore(a)
    })
  }
  if (mode === 'homeWin') {
    return list.sort((a, b) => cmpSpfRate(a, b, itemHomeWinPct))
  }
  if (mode === 'homeLoss') {
    return list.sort((a, b) => cmpSpfRate(a, b, itemHomeLossPct))
  }
  if (mode === 'refScore') {
    return list.sort((a, b) => {
      const d = itemRefScore(b) - itemRefScore(a)
      if (d !== 0) return d
      return itemHitPct(b) - itemHitPct(a)
    })
  }
  if (mode === 'stability') {
    return list.sort(cmpItemStability)
  }
  return list.sort((a, b) => {
    const da = DIR_ORDER[a.f6?.direction] ?? 2
    const db = DIR_ORDER[b.f6?.direction] ?? 2
    if (da !== db) return da - db
    return itemRefScore(b) - itemRefScore(a)
  })
})
const filteredItems = computed(() => {
  let list = sortedItems.value
  const dirs = dirFilters.value
  if (dirs.length) {
    const dirSet = dirs.filter(k => k !== 'hit' && k !== 'sample8' && k !== 'hitPct65' && k !== 'score48' && k !== 'single' && k !== 'deep' && k !== 'hasNote')
    const needHit = dirs.includes('hit')
    const needSample8 = dirs.includes('sample8')
    const needHitPct65 = dirs.includes('hitPct65')
    const needScore48 = dirs.includes('score48')
    const needSingle = dirs.includes('single')
    const needDeep = dirs.includes('deep')
    const needNote = dirs.includes('hasNote')
    list = list.filter(it => {
      const okDir = !dirSet.length || dirSet.includes(it.f6?.direction || 'neutral')
      const okHit = !needHit || it.hit === true
      const okSample = !needSample8 || similarHistCount(it) >= 8
      const okHitPct = !needHitPct65 || itemHitPct(it) >= 65
      const okScore = !needScore48 || itemRefScore(it) >= 48
      const okSingle = !needSingle || !!it.isSingle
      const okDeep = !needDeep || (handicapAbsOf(it) != null && Math.abs(handicapAbsOf(it)) >= 0.75)
      const okNote = !needNote || hasNote(noteMap[it.matchId])
      return okDir && okHit && okSample && okHitPct && okScore && okSingle && okDeep && okNote
    })
  }
  const moves = moveFilters.value
  if (moves.length) {
    list = list.filter(it => moves.includes(lowMoveDir(jcOdds(it))))
  }
  if (stablePick.value) {
    list = list.filter(it => stabilityOf(it).recommendable)
    const recs = pickStableRecs([...list].map(stabilityRow).sort(cmpStability)).map((x) => x.it)
    if (recs.length) {
      const recSet = new Set(recs.map((it) => String(it.matchId)))
      const rest = list.filter((it) => !recSet.has(String(it.matchId)))
      list = [...recs, ...rest]
    }
  }
  if (!pinToTop.value) return list
  const pinRank = new Map(pinnedIds.value.map((id, i) => [String(id), i]))
  const pinned = []
  const rest = []
  for (const it of list) {
    if (pinRank.has(String(it.matchId))) pinned.push(it)
    else rest.push(it)
  }
  pinned.sort((a, b) => pinRank.get(String(a.matchId)) - pinRank.get(String(b.matchId)))
  return [...pinned, ...rest]
})
const filteredHitCount = computed(() =>
  filteredItems.value.reduce((n, it) => n + (it.hit === true ? 1 : 0), 0)
)
const stableRecs = computed(() => {
  if (!stablePick.value) return []
  return pickStableRecs(
    filteredItems.value.map(stabilityRow).sort(cmpStability),
  ).map((x) => x.it)
})
const recIdRank = computed(() => {
  const m = {}
  stableRecs.value.forEach((it, i) => { m[String(it.matchId)] = i + 1 })
  return m
})
function recRank(it) {
  return recIdRank.value[String(it?.matchId)] || 0
}

function handicapAbsOf(it) {
  const v = it?.ahHandicapClose ?? it?.ahHandicap
  if (v == null) return null
  const n = Number(v)
  return Number.isNaN(n) ? null : n
}
function stabilityOf(it) {
  return calcStability({
    direction: it?.f6?.direction,
    move: lowMoveDir(jcOdds(it)),
    handicap: handicapAbsOf(it),
    isSingle: !!it?.isSingle,
    sample: similarHistCount(it),
    hitPct: itemHitPct(it),
    refScore: itemRefScore(it),
    oddsKind: it?.f6?.oddsKind,
  })
}
function cmpItemStability(a, b) {
  return cmpStability(
    {
      score: stabilityOf(a).score,
      hitPct: itemHitPct(a),
      sample: similarHistCount(a),
      refScore: itemRefScore(a),
    },
    {
      score: stabilityOf(b).score,
      hitPct: itemHitPct(b),
      sample: similarHistCount(b),
      refScore: itemRefScore(b),
    },
  )
}

function similarHistCount(it) {
  const n = it?.f6?.matches?.length
  return n == null ? 0 : Number(n)
}
function stabilityRow(it) {
  const st = stabilityOf(it)
  return {
    it,
    score: st.score,
    recommendable: st.recommendable,
    shallowUpper: st.shallowUpper,
    hitPct: itemHitPct(it),
    sample: similarHistCount(it),
    refScore: itemRefScore(it),
  }
}

function toggleInList(listRef, key) {
  const arr = listRef.value
  const i = arr.indexOf(key)
  if (i >= 0) listRef.value = arr.filter((_, idx) => idx !== i)
  else listRef.value = [...arr, key]
}
function loadPinnedIds() {
  try {
    const raw = uni.getStorageSync(PIN_KEY)
    const list = Array.isArray(raw) ? raw : (raw ? JSON.parse(raw) : [])
    return list.map(String).filter(Boolean)
  } catch {
    return []
  }
}
function persistPins() {
  uni.setStorageSync(PIN_KEY, pinnedIds.value)
}
function isPinned(matchId) {
  return !!matchId && pinnedSet.value.has(String(matchId))
}
function togglePin(it) {
  const id = it?.matchId != null ? String(it.matchId) : ''
  if (!id) return
  const i = pinnedIds.value.indexOf(id)
  const pinned = i < 0
  pinnedIds.value = pinned
    ? [id, ...pinnedIds.value]
    : pinnedIds.value.filter((x) => x !== id)
  persistPins()
  uni.showToast({ title: pinned ? '已置顶' : '已取消置顶', icon: 'none' })
}
let pinGestureUntil = 0
function suppressCardTap() {
  pinGestureUntil = Date.now() + 500
}
function cardTapBlocked() {
  return Date.now() < pinGestureUntil
}
/** 自定义长按:需按住 PIN_HOLD_MS 且手指移动不超过 PIN_MOVE_TOL,滑动列表不会误触 */
const PIN_HOLD_MS = 800
const PIN_MOVE_TOL = 8
let pressTimer = null
let pressX = 0
let pressY = 0
function cancelCardPress() {
  if (pressTimer) {
    clearTimeout(pressTimer)
    pressTimer = null
  }
}
function onCardPressStart(e, it) {
  cancelCardPress()
  const pt = (e.touches && e.touches[0]) || e
  pressX = pt.clientX || 0
  pressY = pt.clientY || 0
  pressTimer = setTimeout(() => {
    pressTimer = null
    onCardLongPress(it)
  }, PIN_HOLD_MS)
}
function onCardPressMove(e) {
  if (!pressTimer) return
  const pt = e.touches && e.touches[0]
  if (!pt) return
  if (Math.abs(pt.clientX - pressX) > PIN_MOVE_TOL || Math.abs(pt.clientY - pressY) > PIN_MOVE_TOL) {
    cancelCardPress()
  }
}
function onCardLongPress(it) {
  suppressCardTap()
  pinSheetItem.value = it
}
function closePinSheet() {
  if (cardTapBlocked()) return
  pinSheetItem.value = null
}
function confirmPinSheet() {
  const it = pinSheetItem.value
  pinSheetItem.value = null
  if (it) togglePin(it)
}
function toggleFilter(key) {
  toggleInList(dirFilters, key)
}
function toggleMoveFilter(key) {
  toggleInList(moveFilters, key)
}
function toggleStablePick() {
  stablePick.value = !stablePick.value
  if (stablePick.value) sortMode.value = 'stability'
}
function clearFilter() {
  dirFilters.value = []
  moveFilters.value = []
  stablePick.value = false
}

function dirLabel(dir) { return dir === 'upper' ? '上盘' : dir === 'lower' ? '下盘' : '中性' }
/** 同赔盘路口径: 终盘<0主上、>0客上、平手用 spf 低赔方 */
function sideTeamsOf(it) {
  const home = it?.homeTeam?.name || '主队'
  const away = it?.awayTeam?.name || '客队'
  const side = upperSideForHc(ahCloseOf(it), lowKeyFromSpf(it?.spf))
  const homeUpper = side !== 'away'
  return {
    upper: homeUpper ? home : away,
    lower: homeUpper ? away : home,
  }
}
/** 参考分档: weak <40 / mid 40–64 / strong ≥65 */
function refTier(f6) {
  const s = f6?.refScore
  if (s == null) return ''
  if (s < 40) return 'ref-weak'
  if (s < 65) return 'ref-mid'
  return 'ref-strong'
}
function fmt(v) { return v == null ? '-' : Number(v).toFixed(2) }
function jcOdds(it) { return it?.spf || it?.nspf || null }
function isNspf(it) { return it?.f6?.oddsKind === 'nspf' }
function fmtJcHc(h) {
  if (h == null || h === '') return ''
  const n = Number(h)
  if (Number.isNaN(n)) return ''
  if (Math.abs(n) < 1e-9) return '0'
  return n > 0 ? `+${n}` : String(n)
}
function oddsLab(it) {
  if (!isNspf(it)) return '竞彩'
  const hc = fmtJcHc(it?.f6?.jcHandicap != null ? it.f6.jcHandicap : it?.handicap)
  return hc ? `让球 ${hc}` : '让球'
}
function spfCountLab(it) {
  if (isNspf(it)) return { win: '让胜', draw: '让平', loss: '让负' }
  return { win: '胜', draw: '平', loss: '负' }
}
/** 亚盘展示: 标准约定负=主让, 保留常见四分盘精度 */
function fmtAh(h) {
  if (h == null || h === '') return '-'
  const n = Number(h)
  if (Number.isNaN(n)) return '-'
  if (Object.is(n, -0) || n === 0) return '0'
  const s = Math.abs(n) % 1 === 0 ? String(Math.abs(n)) : Math.abs(n).toFixed(2).replace(/0$/, '')
  return (n > 0 ? '+' : '-') + s
}
function ahOpenOf(it) {
  // 缺初盘时不要用终盘顶替, 否则永远显示「初=终」
  if (it?.ahHandicapOpen != null) return it.ahHandicapOpen
  return null
}
function ahCloseOf(it) {
  if (it?.ahHandicapClose != null) return it.ahHandicapClose
  return it?.ahHandicap
}
function hasAh(it) {
  return ahCloseOf(it) != null || ahOpenOf(it) != null
}
/** 亚盘初→终: 升盘(绝对值变深)/降盘/不变 */
function ahMoveDir(it) {
  const o = it?.ahHandicapOpen
  const c = ahCloseOf(it)
  if (o == null || c == null) return null
  const a = Number(o), b = Number(c)
  if (Number.isNaN(a) || Number.isNaN(b)) return null
  if (Math.abs(a - b) < 1e-9) return 'flat'
  if (Math.abs(b) > Math.abs(a) + 1e-9) return 'up'
  if (Math.abs(b) < Math.abs(a) - 1e-9) return 'down'
  return 'up'
}
function ahMoveLabel(it) {
  const d = ahMoveDir(it)
  if (d === 'up') return '升盘'
  if (d === 'down') return '降盘'
  if (d === 'flat') return '不变'
  return ''
}
function ahMoveClass(it) {
  const d = ahMoveDir(it)
  return d ? `ah-mv-${d}` : ''
}
function isLow(odds) {
  if (!odds) return ''
  const w = Number(odds.win), d = Number(odds.draw), l = Number(odds.lose)
  const m = Math.min(w, d, l)
  if (m === w) return 'win'
  if (m === l) return 'loss'
  return 'draw'
}
function lowClass(odds, key) {
  return isLow(odds) === key ? `low-${key}` : 'ol-n'
}
/** 低赔方(=让球方/强方)初→终: up上升 / down下降 / flat不变 */
function lowMoveDir(spf) {
  if (!spf?.initial || !spf?.current) return null
  const key = isLow(spf.initial)
  if (!key) return null
  const field = key === 'loss' ? 'lose' : key
  const o = Number(spf.initial[field])
  const c = Number(spf.current[field])
  if (Number.isNaN(o) || Number.isNaN(c)) return null
  // 与 scraper 变动阈值对齐: ≤0.005 视为不变
  if (c < o - 0.005) return 'down'
  if (c > o + 0.005) return 'up'
  return 'flat'
}
function moveLabel(spf) {
  const d = lowMoveDir(spf)
  if (d === 'up') return '上升'
  if (d === 'down') return '下降'
  if (d === 'flat') return '不变'
  return '-'
}
function moveClass(spf) {
  const d = lowMoveDir(spf)
  return d ? `mv-${d}` : ''
}
function parseHit(desc) {
  if (!desc) return null
  const m = String(desc).match(/(\d+(?:\.\d+)?)%\s*\((\d+)\/(\d+)\)/)
  if (!m) return null
  return { pct: Number(m[1]), n: Number(m[2]), total: Number(m[3]) }
}
function getDetail(f6, name) {
  const d = (f6?.details || []).find(x => x.name === name)
  return d ? d.desc : ''
}
function spfStats(f6) {
  return calcSimilarStats(f6?.matches)
}
function ahStats(f6) {
  const chart = (f6?.details || []).find(x => x.name === '盘路统计')?.chart
  if (chart?.items?.length) {
    const pick = (side) => Number((chart.items.find(i => i.side === side) || {}).value) || 0
    const upper = pick('upper')
    const lower = pick('lower')
    const push = pick('neutral')
    const total = Number(chart.total) || (upper + lower + push)
    const upperPct = total ? Math.round((upper / total) * 100) : 0
    const lowerPct = total ? Math.round((lower / total) * 100) : 0
    return { total, upper, lower, push, upperPct, lowerPct }
  }
  // 优先从盘路统计解析（新格式），兜底旧格式
  const statDesc = getDetail(f6, '盘路统计')
  if (statDesc && /上盘\d+/.test(statDesc)) {
    const s = String(statDesc)
    const upM = s.match(/上盘(\d+)/)
    const loM = s.match(/下盘(\d+)/)
    const pushM = s.match(/走水(\d+)/)
    const pctM = s.match(/(\d+(?:\.\d+)?)%\s*\((\d+)\/(\d+)\)/)
    const upper = upM ? Number(upM[1]) : 0
    const lower = loM ? Number(loM[1]) : 0
    const push = pushM ? Number(pushM[1]) : 0
    const total = pctM ? Number(pctM[3]) : (upper + lower + push)
    const upperPct = total ? Math.round((upper / total) * 100) : 0
    const lowerPct = total ? Math.round((lower / total) * 100) : 0
    return { total, upper, lower, push, upperPct, lowerPct }
  }
  // 旧格式兼容
  const up = parseHit(getDetail(f6, '上盘命中'))
  const lo = parseHit(getDetail(f6, '下盘命中'))
  const pushDesc = getDetail(f6, '走水')
  const pushM = pushDesc ? String(pushDesc).match(/^(\d+)/) : null
  const total = up?.total || lo?.total || 0
  const upper = up?.n || 0
  const lower = lo?.n || 0
  const push = pushM ? Number(pushM[1]) : 0
  const upperPct = total ? Math.round((upper / total) * 100) : 0
  const lowerPct = total ? Math.round((lower / total) * 100) : 0
  return { total, upper, lower, push, upperPct, lowerPct }
}
function focusSide(f6) {
  const dir = f6?.direction
  if (dir === 'upper' || dir === 'lower') return dir
  const s = ahStats(f6)
  // 比场次更稳: 百分比四舍五入后也可能相等(如 10/10/4 → 42/42)
  if (s.lower > s.upper) return 'lower'
  if (s.upper > s.lower) return 'upper'
  if (s.lowerPct > s.upperPct) return 'lower'
  if (s.upperPct > s.lowerPct) return 'upper'
  return 'neutral' // 上=下, 无领先侧
}
function focusPct(f6) {
  const s = ahStats(f6)
  const side = focusSide(f6)
  if (side === 'upper') return s.upperPct
  if (side === 'lower') return s.lowerPct
  return Math.max(s.upperPct, s.lowerPct)
}
function focusHitLabel(f6, it) {
  const side = focusSide(f6)
  const t = it ? sideTeamsOf(it) : null
  if (side === 'upper') return t ? `上盘命中(${t.upper})` : '上盘命中'
  if (side === 'lower') return t ? `下盘命中(${t.lower})` : '下盘命中'
  return '两侧持平'
}
function unbeatenLabel(f6) {
  const dir = f6?.direction
  if (dir !== 'upper' && dir !== 'lower') return ''
  const s = ahStats(f6)
  if (!s.total) return ''
  const n = dir === 'upper' ? s.upper + s.push : s.lower + s.push
  const pct = Math.round((n / s.total) * 100)
  return dir === 'upper' ? `上盘不败 ${pct}%` : `下盘不败 ${pct}%`
}
function resultClass(r) {
  if (r === '主胜' || r === '让胜') return 'r-win'
  if (r === '平局' || r === '让平') return 'r-draw'
  if (r === '客胜' || r === '让负') return 'r-loss'
  return ''
}
function ahResultClass(ah) {
  if (ah === '上盘' || ah === '半上') return 'ah-upper'
  if (ah === '下盘' || ah === '半下') return 'ah-lower'
  if (ah === '走水') return 'ah-push'
  return ''
}
function openSimilar(it) {
  if (cardTapBlocked()) return
  similarOddsKind.value = it?.f6?.oddsKind === 'nspf' ? 'nspf' : 'spf'
  similarDefaultMatches.value = applySimilarList(it?.f6?.matches || [])
  similarDefaultRef.value = it?.f6?.refScore != null ? it.f6.refScore : null
  similarDefaultSnapshots.value = Array.isArray(it?.f6?.snapshots) ? it.f6.snapshots : []
  similarMatchId.value = it?.matchId || ''
  similarLeagueName.value = it?.league || ''
  showSimilar.value = true
  writeSimilarAndFit(it?.matchId, it?.f6?.matches, it?.ahHandicap, 'similar', 3, !!it?.isSingle)
}
function closeSimilar() {
  showSimilar.value = false
}
function onSimilarSameEvent(payload) {
  const mid = similarMatchId.value
  const it = items.value.find((x) => x.matchId === mid)
  writeSimilarAndFit(mid, payload?.matches, it?.ahHandicap, 'sameEvent', 2, !!it?.isSingle)
}

function openChat(it) {
  if (cardTapBlocked()) return
  if (!it?.matchId) return
  if (!requireAuth()) return
  const q = {
    matchId: it.matchId,
    home: it.homeTeam?.name || '',
    away: it.awayTeam?.name || '',
    league: it.league || '',
    time: `${(it.matchDate || '').slice(5)} ${(it.matchTime || '').slice(0, 5)}`.trim(),
    ahOpen: it.ahHandicapOpen ?? '',
    ahClose: it.ahHandicapClose ?? '',
    f6dir: it.f6?.direction || '',
    f6score: it.f6?.refScore ?? '',
  }
  const qs = Object.keys(q).map((k) => `${k}=${encodeURIComponent(q[k])}`).join('&')
  uni.navigateTo({ url: `/pages/predict/match-chat?${qs}` })
}

function goPredict(it) {
  if (cardTapBlocked()) return
  if (!it?.matchId) {
    uni.showToast({ title: '比赛ID缺失', icon: 'none' })
    return
  }
  const isWorldCup = it.league && it.league.includes('世界杯')
  const qs = [`matchId=${encodeURIComponent(it.matchId)}`, 'auto=1']
  if (date.value) qs.push(`date=${encodeURIComponent(date.value)}`)
  // 传入当前状态，使 predict 页能正确加载已结束/未开始的比赛
  qs.push(`status=${encodeURIComponent(status.value)}`)
  const url = isWorldCup
    ? `/pages/worldcup/predict?${qs.join('&')}`
    : `/pages/predict/predict?${qs.join('&')}`
  uni.navigateTo({ url })
}

function applyNote(matchId, data) {
  const next = {
    content: data?.content || '',
    rating: data?.rating ?? null,
    structure: data?.structure || null,
    updatedAt: data?.updatedAt,
    createdAt: data?.createdAt,
  }
  if (data?.deleted || !hasNote(next)) {
    delete noteMap[matchId]
    return false
  }
  noteMap[matchId] = next
  return true
}

function openNoteEditor(it) {
  if (cardTapBlocked()) return
  if (!requireAuth()) return
  noteTarget.value = it
  showNoteEditor.value = true
}

function closeNoteEditor(force = false) {
  if (noteSaving.value && !force) return
  showNoteEditor.value = false
  noteTarget.value = null
}

async function persistNote(matchId, payload) {
  const data = await request({
    url: `/api/match-notes/${encodeURIComponent(matchId)}`,
    method: 'PUT',
    data: {
      content: payload.content || '',
      rating: payload.rating ?? null,
      structure: payload.structure || null,
    },
  })
  return applyNote(matchId, data)
}

async function mergeNotePatch(matchId, patch) {
  if (!matchId || !isLoggedIn()) return
  const prev = noteMap[matchId] || {}
  const structure = cloneStructure(prev.structure)
  Object.assign(structure, patch)
  delete structure.heat
  try {
    await persistNote(matchId, {
      content: formatNoteContent(structure),
      rating: prev.rating ?? null,
      structure,
    })
  } catch {
    // 回写失败不打断同赔弹窗
  }
}

function writeSimilarField(matchId, matches, hc, field, minTotal, opts = {}) {
  if (!matchId) return Promise.resolve()
  const hit = pickSimilarVerdict(matches, hc, minTotal)
  const pctField = field === 'sameEvent' ? 'sameEventPct' : 'similarPct'
  const prev = noteMap[matchId]?.structure || {}
  const prevId = prev[field] || null
  const engaged = !!opts.clicked || !!prevId
  const nextId = hit?.id || (engaged ? 'none' : null)
  const nextPct = hit ? hit.pct : null
  if ((prevId || null) === nextId && (prev[pctField] ?? null) === nextPct) {
    return Promise.resolve()
  }
  if (!nextId && !prevId && prev[pctField] == null) {
    return Promise.resolve()
  }
  return mergeNotePatch(matchId, { [field]: nextId, [pctField]: nextPct })
}

function writeSingleFitField(matchId, matches, hc, src, isSingle, opts = {}) {
  if (!matchId) return Promise.resolve()
  const hit = pickSingleFitVerdict(matches, hc, isSingle)
  const sideField = src === 'sameEvent' ? 'sameEventSingle' : 'similarSingle'
  const hitField = src === 'sameEvent' ? 'sameEventSingleHit' : 'similarSingleHit'
  const totalField = src === 'sameEvent' ? 'sameEventSingleTotal' : 'similarSingleTotal'
  const prev = noteMap[matchId]?.structure || {}
  const prevSide = prev[sideField] || null
  const engaged = !!opts.clicked || !!prevSide
  let nextSide = null
  let nextHit = null
  let nextTotal = null
  if (isSingle) {
    nextSide = hit?.id || (engaged ? 'none' : null)
    nextHit = hit ? hit.hit : null
    nextTotal = hit ? hit.total : null
  }
  const same = prevSide === nextSide
    && (prev[hitField] ?? null) === nextHit
    && (prev[totalField] ?? null) === nextTotal
  if (same) return Promise.resolve()
  if (!nextSide && !prevSide && prev[hitField] == null && prev[totalField] == null) {
    return Promise.resolve()
  }
  return mergeNotePatch(matchId, {
    [sideField]: nextSide,
    [hitField]: nextHit,
    [totalField]: nextTotal,
    singleFit: null,
    singleFitSide: null,
  })
}

function writeSimilarAndFit(matchId, matches, hc, field, minTotal, isSingle) {
  const src = field === 'sameEvent' ? 'sameEvent' : 'similar'
  return writeSimilarField(matchId, matches, hc, field, minTotal, { clicked: true })
    .then(() => writeSingleFitField(matchId, matches, hc, src, isSingle, { clicked: true }))
}

async function syncSimilarNotes(list) {
  if (!isLoggedIn()) return
  for (const it of list || []) {
    if (!it?.matchId || !hasNote(noteMap[it.matchId])) continue
    await writeSimilarField(it.matchId, it.f6?.matches, it.ahHandicap, 'similar', 3)
    await writeSingleFitField(it.matchId, it.f6?.matches, it.ahHandicap, 'similar', !!it.isSingle)
    await writeObjectiveFields(it)
  }
}

function writeObjectiveFields(it) {
  if (!it?.matchId) return Promise.resolve()
  const single = it.isSingle ? 'yes' : null
  const jcMove = lowMoveDir(jcOdds(it)) || null
  const prev = noteMap[it.matchId]?.structure || {}
  if ((prev.single || null) === single && (prev.jcMove || null) === jcMove) {
    return Promise.resolve()
  }
  return mergeNotePatch(it.matchId, { single, jcMove })
}

async function saveNote({ content, rating, structure }) {
  const it = noteTarget.value
  if (!it?.matchId || noteSaving.value) return
  if (!requireAuth()) return
  noteSaving.value = true
  try {
    const kept = await persistNote(it.matchId, { content, rating, structure })
    uni.showToast({ title: kept ? '已保存' : '已清空', icon: 'none' })
    noteSaving.value = false
    closeNoteEditor(true)
  } catch (e) {
    uni.showToast({ title: e?.message || '保存失败', icon: 'none' })
  } finally {
    noteSaving.value = false
  }
}

async function quickRate(it, rating) {
  if (cardTapBlocked()) return
  if (!it?.matchId || noteSaving.value) return
  if (!requireAuth()) return
  const prev = noteMap[it.matchId] || {}
  noteMap[it.matchId] = { ...prev, rating }
  try {
    const kept = await persistNote(it.matchId, {
      content: prev.content || '',
      rating,
      structure: prev.structure || null,
    })
    if (!kept && rating) {
      noteMap[it.matchId] = { ...prev, rating }
    }
    uni.showToast({ title: ratingLabelToast(rating, prev.structure?.ratingSide), icon: 'none' })
  } catch (e) {
    if (hasNote(prev)) noteMap[it.matchId] = prev
    else delete noteMap[it.matchId]
    uni.showToast({ title: e?.message || '打分失败', icon: 'none' })
  }
}

function ratingLabelToast(rating, side) {
  const lab = ratingFullLabel(rating, side)
  return lab ? `已评 ${rating}  ${lab}` : '已评分'
}

async function loadNotesForItems(list) {
  if (!isLoggedIn()) return
  const ids = (list || []).map((it) => it.matchId).filter(Boolean)
  if (!ids.length) return
  try {
    const data = await request({
      url: '/api/match-notes',
      data: { match_ids: ids.join(',') },
    })
    const notes = data?.notes || {}
    // 清掉本次列表以外的缓存以免串日残留误导; 仅保留仍在列表内的
    Object.keys(noteMap).forEach((k) => {
      if (!ids.includes(k)) delete noteMap[k]
    })
    Object.keys(notes).forEach((mid) => {
      noteMap[mid] = notes[mid]
    })
    await syncSimilarNotes(list)
  } catch {
    // 未登录/接口失败不阻断同赔列表
  }
}

async function clearNote() {
  const it = noteTarget.value
  if (!it?.matchId || noteSaving.value) return
  if (!requireAuth()) return
  noteSaving.value = true
  try {
    await request({
      url: `/api/match-notes/${encodeURIComponent(it.matchId)}`,
      method: 'DELETE',
    })
    delete noteMap[it.matchId]
    uni.showToast({ title: '已清空', icon: 'none' })
    noteSaving.value = false
    closeNoteEditor(true)
  } catch (e) {
    uni.showToast({ title: e?.message || '清空失败', icon: 'none' })
  } finally {
    noteSaving.value = false
  }
}

async function loadBatch(opts = {}) {
  const autoFlipStatus = !!opts.autoFlipStatus
  loading.value = true
  dirFilters.value = []
  moveFilters.value = []
  sortMode.value = 'default'
  try {
    let data = await fetchBatch(status.value)
    let list = data?.items || []
    // 换日时空列表: 在售↔已结束自动对侧补救(常见:翻到已完赛日仍停在「在售」)
    if (autoFlipStatus && list.length === 0) {
      const other = status.value === 'not_started' ? 'finished' : 'not_started'
      const otherData = await fetchBatch(other)
      const otherList = otherData?.items || []
      if (otherList.length > 0) {
        status.value = other
        data = otherData
        list = otherList
        await loadSaleDates()
        uni.showToast({
          title: other === 'finished' ? '已切到已结束' : '已切到在售',
          icon: 'none',
        })
      }
    }
    items.value = list
    loadChatted(list)
    loadArticleCounts(list)
    summary.value = data?.summary || { total: 0, upper: 0, lower: 0, neutral: 0 }
    if (status.value === 'finished') applySimSettlement()
    await loadNotesForItems(list)
  } catch (e) {
    uni.showToast({ title: '加载失败', icon: 'none' })
  } finally {
    loading.value = false
  }
}

/** 手动刷新: 保留排序/筛选与列表, 仅重拉数据 */
async function refreshBatch() {
  if (loading.value || refreshing.value) return
  refreshing.value = true
  try {
    const data = await fetchBatch(status.value)
    const list = data?.items || []
    items.value = list
    loadChatted(list)
    loadArticleCounts(list)
    summary.value = data?.summary || { total: 0, upper: 0, lower: 0, neutral: 0 }
    if (status.value === 'finished') applySimSettlement()
    await loadNotesForItems(list)
    uni.showToast({ title: '已刷新', icon: 'none' })
  } catch (e) {
    uni.showToast({ title: '刷新失败', icon: 'none' })
  } finally {
    refreshing.value = false
  }
}

onLoad(async (options) => {
  const today = new Date().toISOString().slice(0, 10)
  date.value = options?.date || today
  status.value = options?.status || 'not_started'
  await loadSaleDates()
  loadBatch()
})
onShow(() => {
  if (!items.value.length) return
  loadNotesForItems(items.value)
  loadChatted(items.value)
})
</script>

<style lang="scss" scoped>
@import '@/uni.scss';

.batch-page {
  min-height: 100vh;
  width: 100%;
  max-width: 100vw;
  overflow-x: hidden;
  background: #f7faf9;
  display: flex;
  flex-direction: column;

  &, view, text, scroll-view {
    box-sizing: border-box;
    max-width: 100%;
  }
}

/* 顶栏: 纯色 + 文字统计,无 chip 块 */
.summary-bar {
  background: $frbt-primary;
  padding: 22rpx 28rpx 20rpx;
  .sum-row {
    display: flex; align-items: center; justify-content: space-between;
    margin-bottom: 10rpx; gap: 12rpx;
  }
  .date-nav {
    display: flex; align-items: center; gap: 4rpx; min-width: 0;
  }
  .date-arr {
    font-size: 36rpx; color: rgba(255,255,255,0.9);
    padding: 4rpx 10rpx; line-height: 1;
    &.disabled { opacity: 0.28; pointer-events: none; }
  }
  .sum-title {
    font-size: 28rpx; font-weight: 600; color: #fff;
    &.date-tap {
      padding: 4rpx 8rpx;
      border-bottom: 1rpx dashed rgba(255,255,255,0.45);
    }
  }
  .sum-right { display: flex; align-items: center; gap: 12rpx; flex-shrink: 0; }
  .refresh-btn {
    width: 48rpx; height: 48rpx;
    border-radius: 6rpx;
    border: 1rpx solid rgba(255,255,255,0.35);
    display: flex; align-items: center; justify-content: center;
    flex-shrink: 0;
  }
  .status-row {
    display: flex; gap: 12rpx; margin-bottom: 10rpx;
  }
  .status-tab {
    font-size: 22rpx; color: rgba(255,255,255,0.75);
    padding: 4rpx 16rpx; border-radius: 6rpx;
    border: 1rpx solid rgba(255,255,255,0.28);
    &.on {
      color: #0f172a; background: #fff; border-color: #fff; font-weight: 600;
    }
  }
  .sim-toggle {
    font-size: 22rpx; color: rgba(255,255,255,0.85);
    padding: 6rpx 14rpx; border-radius: 6rpx;
    border: 1rpx solid rgba(255,255,255,0.35);
    &.on {
      color: #0f172a; background: #fff; border-color: #fff; font-weight: 600;
    }
  }
  .sum-total { font-size: 22rpx; color: rgba(255,255,255,0.7); }
  .sum-stats {
    display: flex; flex-wrap: wrap; align-items: center; gap: 8rpx;
    .st {
      font-size: 22rpx; color: rgba(255,255,255,0.85);
      &.upper { color: #fecaca; font-weight: 600; }
      &.lower { color: #a7f3d0; font-weight: 600; }
      &.neutral { color: rgba(255,255,255,0.85); font-weight: 500; }
      &.hit { color: #fde68a; font-weight: 600; }
      &.single-stat { color: #fdba74; font-weight: 600; }
    }
    .st-sep { font-size: 22rpx; color: rgba(255,255,255,0.35); }
    &.single-split { margin-top: 6rpx; opacity: 0.95; }
  }
  .sum-sim-hist {
    margin-top: 12rpx; display: flex; flex-wrap: wrap; gap: 8rpx;
    .sim-hist-item {
      font-size: 20rpx; color: rgba(255,255,255,0.8);
      padding: 4rpx 10rpx; border-radius: 6rpx;
      background: rgba(0,0,0,0.15);
      &.settled { color: #fde68a; }
    }
  }
}

.ctrl-bar {
  background: #fff;
  border-bottom: 1rpx solid #eef2f5;
  padding: 12rpx 28rpx 14rpx;
  .ctrl-row {
    display: flex; align-items: center; flex-wrap: wrap; gap: 12rpx;
    & + .ctrl-row { margin-top: 10rpx; }
  }
  .ctrl-lab { font-size: 22rpx; color: #94a3b8; margin-right: 4rpx; flex-shrink: 0; }
  .ctrl-btn {
    font-size: 22rpx; color: #64748b;
    padding: 6rpx 16rpx; border-radius: 6rpx;
    border: 1rpx solid #e2e8f0; background: #f8fafc;
    &.active {
      color: $frbt-primary; border-color: rgba($frbt-primary, 0.45);
      background: rgba($frbt-primary, 0.08); font-weight: 600;
    }
    &.upper.active { color: #dc2626; border-color: rgba(#dc2626, 0.4); background: rgba(#dc2626, 0.06); }
    &.lower.active { color: #059669; border-color: rgba(#059669, 0.4); background: rgba(#059669, 0.06); }
    &.hit.active { color: #d97706; border-color: rgba(#d97706, 0.4); background: rgba(#d97706, 0.08); }
    &.sample.active { color: #0369a1; border-color: rgba(#0369a1, 0.4); background: rgba(#0369a1, 0.06); }
    &.hitpct.active { color: #7c3aed; border-color: rgba(#7c3aed, 0.4); background: rgba(#7c3aed, 0.06); }
    &.score.active { color: #0f766e; border-color: rgba(#0f766e, 0.4); background: rgba(#0f766e, 0.06); }
    &.single.active { color: #dc2626; border-color: rgba(#dc2626, 0.4); background: rgba(#dc2626, 0.06); }
    &.note.active { color: #0891b2; border-color: rgba(#0891b2, 0.4); background: rgba(#0891b2, 0.06); }
    &.move-up.active { color: #dc2626; border-color: rgba(#dc2626, 0.4); background: rgba(#dc2626, 0.06); }
    &.move-down.active { color: #059669; border-color: rgba(#059669, 0.4); background: rgba(#059669, 0.06); }
    &.stable.active { color: #b45309; border-color: rgba(#b45309, 0.45); background: rgba(#b45309, 0.08); }
    &:active { opacity: 0.7; }
  }
  .filter-count {
    display: flex; align-items: baseline; gap: 12rpx;
    margin-top: 12rpx; padding-top: 10rpx;
    border-top: 1rpx solid #f1f5f9;
    .fc-main { font-size: 24rpx; font-weight: 600; color: #0f172a; }
    .fc-sub { font-size: 22rpx; color: #94a3b8; }
    .fc-hit { font-size: 22rpx; font-weight: 600; color: #d97706; }
    .fc-clear {
      margin-left: auto; font-size: 22rpx; color: $frbt-primary; padding: 4rpx 0;
      &:active { opacity: 0.6; }
    }
  }
  .stable-banner {
    display: flex; flex-wrap: wrap; align-items: center; gap: 10rpx;
    margin-top: 12rpx; padding-top: 10rpx;
    border-top: 1rpx solid #f1f5f9;
    .sb-main { font-size: 24rpx; font-weight: 600; color: #b45309; }
    .sb-empty { font-size: 22rpx; color: #94a3b8; }
    .sb-item {
      font-size: 20rpx; font-weight: 600;
      padding: 4rpx 10rpx; border-radius: 6rpx;
      background: #fff7ed; color: #c2410c;
      border: 1rpx solid rgba(#c2410c, 0.25);
      &.upper { color: #dc2626; background: rgba(#dc2626, 0.06); border-color: rgba(#dc2626, 0.3); }
      &.lower { color: #059669; background: rgba(#059669, 0.06); border-color: rgba(#059669, 0.3); }
    }
  }
}

.state-hint {
  padding: 120rpx 0; display: flex; flex-direction: column; align-items: center; gap: 16rpx;
  text { font-size: 26rpx; color: #94a3b8; }
  .state-clear { font-size: 24rpx; color: $frbt-primary; padding: 8rpx 16rpx; }
}

.card-list { flex: 1; width: 100%; height: 0; }
.card-list-inner { padding: 16rpx 24rpx 80rpx; width: 100%; }
.batch-page.sim-pad .card-list-inner { padding-bottom: 180rpx; }

/* 卡片: 白底 + 细分隔；置顶只用左边条+底色，不加文字按钮 */
.match-card {
  background: #fff;
  border-radius: 10rpx;
  padding: 22rpx 24rpx 16rpx;
  margin-bottom: 14rpx;
  border: 1rpx solid #e8eef0;
  width: 100%;
  user-select: none;
  -webkit-user-select: none;
  -webkit-touch-callout: none;
  &.pinned {
    background: #f3faf9;
    border-color: #9dd9d2;
    box-shadow: inset 8rpx 0 0 #0d9488;
  }
  &.rec1 {
    border-color: #f59e0b;
    box-shadow: inset 8rpx 0 0 #d97706;
  }
  &.rec2 {
    border-color: #fcd34d;
    box-shadow: inset 8rpx 0 0 #f59e0b;
  }
  &.pinned.rec1,
  &.pinned.rec2 {
    box-shadow: inset 8rpx 0 0 #0d9488;
  }
}

.row-sim {
  margin: -6rpx 0 12rpx;
  .sim-pick {
    display: inline-block;
    font-size: 22rpx; color: #0d9488; font-weight: 600;
    padding: 6rpx 16rpx; border-radius: 6rpx;
    border: 1rpx solid rgba(#0d9488, 0.45); background: rgba(#0d9488, 0.06);
    &.active { background: #0d9488; color: #fff; border-color: #0d9488; }
    &.disabled { color: #94a3b8; border-color: #e2e8f0; background: #f8fafc; font-weight: 500; }
  }
}

.row-meta {
  display: flex; align-items: center; gap: 12rpx; margin-bottom: 14rpx;
  .league { font-size: 22rpx; color: #64748b; font-weight: 500; }
  .time { font-size: 22rpx; color: #94a3b8; }
  .single-tag {
    font-size: 20rpx; color: #dc2626; font-weight: 600;
    padding: 2rpx 8rpx; border-radius: 6rpx;
    border: 1rpx solid rgba(#dc2626, 0.4); background: rgba(#dc2626, 0.06);
    flex-shrink: 0;
  }
  .beidan-tag {
    font-size: 20rpx; color: #0369a1; font-weight: 600;
    padding: 2rpx 8rpx; border-radius: 6rpx;
    border: 1rpx solid rgba(#0369a1, 0.4); background: rgba(#0369a1, 0.06);
    flex-shrink: 0;
  }
  .beidan-flip-tag {
    font-size: 20rpx; color: #7c3aed; font-weight: 600;
    padding: 2rpx 8rpx; border-radius: 6rpx;
    border: 1rpx solid rgba(#7c3aed, 0.4); background: rgba(#7c3aed, 0.06);
    flex-shrink: 0;
  }
  .rec-tag {
    font-size: 20rpx; font-weight: 700;
    padding: 2rpx 8rpx; border-radius: 6rpx;
    flex-shrink: 0;
    &.rec-1 { color: #b45309; border: 1rpx solid rgba(#b45309, 0.45); background: rgba(#b45309, 0.1); }
    &.rec-2 { color: #c2410c; border: 1rpx solid rgba(#c2410c, 0.3); background: rgba(#c2410c, 0.06); }
  }
  .dir-wrap {
    margin-left: auto; display: flex; align-items: baseline; gap: 8rpx; flex-shrink: 0;
  }
  .predict-icon {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 48rpx;
    height: 48rpx;
    border-radius: 6rpx;
    background: linear-gradient(135deg, #0d9488, #14b8a6);
    flex-shrink: 0;
    box-shadow: 0 2rpx 8rpx rgba(13, 148, 136, 0.3);
    &:active { opacity: 0.75; }
  }
  .dir {
    font-size: 24rpx; font-weight: 600;
    &.upper { color: #dc2626; }
    &.lower { color: #059669; }
    &.neutral { color: #94a3b8; }
    &.ref-weak { color: #94a3b8; font-weight: 500; }
    &.ref-strong { font-weight: 700; }
  }
  .ref-score {
    font-size: 24rpx; font-weight: 600; font-variant-numeric: tabular-nums;
    &.upper { color: #dc2626; }
    &.lower { color: #059669; }
    &.neutral { color: #94a3b8; }
    &.ref-weak { color: #94a3b8; font-weight: 500; }
    &.ref-strong { font-weight: 700; }
  }
}

.row-teams {
  display: flex; align-items: center; justify-content: center;
  gap: 16rpx; margin-bottom: 18rpx; width: 100%;
  .team {
    flex: 1; min-width: 0; font-size: 28rpx; font-weight: 600; color: #1e293b;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    &.home { text-align: right; }
    &.away { text-align: left; }
  }
  .vs { font-size: 20rpx; color: #cbd5e1; flex-shrink: 0; }
}
.row-stable {
  display: flex; flex-wrap: wrap; align-items: center; gap: 8rpx;
  margin: -8rpx 0 12rpx;
  .stb-score { font-size: 22rpx; font-weight: 700; color: #b45309; font-variant-numeric: tabular-nums; }
  .stb-tag {
    font-size: 20rpx; color: #57534e;
    padding: 2rpx 8rpx; border-radius: 6rpx;
    background: #f8fafc; border: 1rpx solid #e2e8f0;
  }
  .stb-miss { font-size: 20rpx; color: #94a3b8; }
}

.row-hit {
  margin-bottom: 14rpx;
  &.empty { padding: 4rpx 0; }
  .hit-top {
    display: flex; align-items: baseline; gap: 10rpx; margin-bottom: 10rpx;
  }
  .pct {
    font-size: 40rpx; font-weight: 700; line-height: 1;
    &.upper { color: #dc2626; }
    &.lower { color: #059669; }
    &.neutral { color: #64748b; }
  }
  .pct-lab {
    font-size: 24rpx; font-weight: 500;
    min-width: 0; overflow: hidden;
    text-overflow: ellipsis; white-space: nowrap;
    &.upper { color: #dc2626; }
    &.lower { color: #059669; }
    &.neutral { color: #64748b; }
  }
  .sample { margin-left: auto; font-size: 22rpx; color: #94a3b8; }
  .bar {
    display: flex; height: 6rpx; border-radius: 6rpx; overflow: hidden;
    background: #eef2f5; margin-bottom: 10rpx;
    .bar-u { background: #f87171; height: 100%; }
    .bar-l { background: #34d399; height: 100%; }
  }
  .reason-row {
    display: flex; align-items: baseline;
  }
  .reason {
    flex: 1; min-width: 0; font-size: 24rpx; color: #64748b; line-height: 1.45; word-break: break-word;
    font-weight: 500;
    &.upper { color: #dc2626; }
    &.lower { color: #059669; }
  }
}

.row-ah {
  display: flex; align-items: center; flex-wrap: wrap; gap: 8rpx;
  margin-bottom: 12rpx; padding: 10rpx 0;
  border-top: 1rpx solid #f1f5f9;
  font-size: 24rpx; color: #334155;
  .ah-lab { font-size: 22rpx; color: #94a3b8; }
  .ah-muted { font-size: 22rpx; color: #94a3b8; }
  .ah-num { font-size: 26rpx; font-weight: 700; color: #0f172a; font-variant-numeric: tabular-nums; }
  .ah-miss { font-size: 22rpx; color: #94a3b8; }
  .ah-move {
    margin-left: 4rpx; font-size: 20rpx; font-weight: 600;
    &.ah-mv-up { color: #dc2626; }
    &.ah-mv-down { color: #059669; }
    &.ah-mv-flat { color: #94a3b8; font-weight: 500; }
  }
  .ac-score { font-weight: 700; color: #1e293b; }
  .ac-sep { color: #cbd5e1; }
  .ac-hit { margin-left: auto; color: #059669; font-weight: 600; font-size: 22rpx; }
  .ac-miss { margin-left: auto; color: #dc2626; font-weight: 600; font-size: 22rpx; }
}

.row-ai {
  display: flex; align-items: center; flex-wrap: wrap; gap: 8rpx 16rpx;
  margin: 6rpx 0 4rpx; padding: 8rpx 12rpx;
  background: #f0fdfa; border-radius: 6rpx; font-size: 22rpx; color: #334155;
  .ai-lab { font-size: 20rpx; color: #0f766e; font-weight: 700; }
  .ai-seg { display: flex; align-items: center; gap: 6rpx; }
  .ai-k { color: #94a3b8; }
  .ai-v { font-weight: 600; color: #0f172a; &.none { color: #94a3b8; font-weight: 500; } }
  .ai-res {
    padding: 0 8rpx; border-radius: 6rpx; font-size: 20rpx; font-weight: 600;
    &.hit { color: #059669; background: #d1fae5; }
    &.miss { color: #dc2626; background: #fee2e2; }
    &.push { color: #64748b; background: #e2e8f0; }
  }
  .ai-at { margin-left: auto; font-size: 20rpx; color: #94a3b8; }
}

.row-odds {
  display: flex; align-items: center; flex-wrap: wrap; gap: 8rpx;
  font-size: 22rpx; color: #64748b; margin-bottom: 4rpx;
  .ol-lab { font-size: 22rpx; color: #64748b; font-weight: 500; }
  .ol-muted { color: #94a3b8; }
  .ol-n { color: #64748b; }
  .low-win { color: #dc2626; font-weight: 600; }
  .low-draw { color: #d97706; font-weight: 600; }
  .low-loss { color: #059669; font-weight: 600; }
  .ol-move {
    margin-left: auto; font-size: 20rpx; font-weight: 600;
    &.mv-up { color: #dc2626; }
    &.mv-down { color: #059669; }
    &.mv-flat { color: #94a3b8; font-weight: 500; }
  }
}

.row-detail {
  display: flex; align-items: center; padding: 10rpx 0 2rpx;
  &:active { opacity: 0.6; }
}
.spf-stat {
  flex-shrink: 0; display: flex; align-items: baseline; gap: 10rpx;
  font-size: 22rpx; font-weight: 600; font-variant-numeric: tabular-nums; white-space: nowrap;
}
.detail-link {
  margin-left: auto; font-size: 22rpx; color: $frbt-primary;
}

.pin-sheet-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.38);
  z-index: 240;
}
.pin-sheet {
  position: fixed;
  top: 50%;
  left: 50%;
  right: auto;
  width: min(320px, calc(100vw - 40px));
  background: #fff;
  border-radius: 12rpx;
  z-index: 241;
  padding: 22rpx 24rpx 24rpx;
  transform: translate(-50%, -50%);
  box-shadow: 0 16rpx 48rpx rgba(15, 23, 42, 0.18);
  overflow: hidden;
}
.pin-sheet-bar {
  position: absolute;
  left: 0;
  right: 0;
  top: 0;
  height: 6rpx;
  background: #0d9488;
}
.pin-sheet-head {
  display: flex;
  align-items: flex-start;
  gap: 12rpx;
  margin-bottom: 20rpx;
}
.pin-sheet-titles { flex: 1; min-width: 0; }
.pin-sheet-teams {
  display: block;
  font-size: 28rpx;
  font-weight: 600;
  color: #1e293b;
  line-height: 1.35;
  word-break: break-word;
}
.pin-sheet-hint {
  display: block;
  margin-top: 8rpx;
  font-size: 22rpx;
  color: #64748b;
  line-height: 1.45;
}
.pin-sheet-close {
  flex-shrink: 0;
  font-size: 22rpx;
  color: #64748b;
  padding: 2rpx 0 2rpx 8rpx;
  line-height: 1.3;
  &:active { opacity: 0.65; }
}
.pin-sheet-act {
  display: block;
  text-align: center;
  font-size: 26rpx;
  font-weight: 600;
  color: #fff;
  background: #0d9488;
  border-radius: 6rpx;
  padding: 18rpx 20rpx;
  line-height: 1.2;
  &:active { opacity: 0.86; }
  &.off {
    color: #0f766e;
    background: #f0fdfa;
    border: 1rpx solid rgba(#0d9488, 0.35);
  }
}

.similar-mask {
  position: fixed; inset: 0; background: rgba(15,23,42,0.4); z-index: 200;
}
.similar-header {
  display: flex; justify-content: space-between; align-items: center;
  padding: 20rpx 24rpx; border-bottom: 1rpx solid #e2e8f0; flex-shrink: 0;
  .similar-title-wrap { display: flex; align-items: center; gap: 12rpx; min-width: 0; flex-wrap: wrap; }
  .similar-title { font-size: 28rpx; font-weight: 600; color: #1e293b; }
  .similar-ref { font-size: 22rpx; color: #64748b; font-variant-numeric: tabular-nums; }
  .similar-close { font-size: 24rpx; color: $frbt-primary; padding: 8rpx 4rpx; }
}
.r-win { color: #dc2626; }
.r-draw { color: #d97706; }
.r-loss { color: #059669; }
.ah-upper { color: #dc2626; }
.ah-lower { color: #059669; }
.ah-push { color: #64748b; }

/* 日期日历 */
.cal-mask {
  position: fixed; inset: 0;
  background: rgba(0, 0, 0, 0.4);
  z-index: 400;
}
.cal-panel {
  position: fixed; left: 0; right: 0; bottom: 0;
  background: #fff;
  border-radius: 12rpx 12rpx 0 0;
  z-index: 401;
  transform: translateY(100%);
  transition: transform 0.25s ease;
  padding-bottom: env(safe-area-inset-bottom);
  &.visible { transform: translateY(0); }
}
.cal-header {
  display: flex; align-items: center; justify-content: space-between;
  padding: 24rpx 32rpx;
  border-bottom: 1rpx solid #f1f5f9;
}
.cal-cancel { font-size: 26rpx; color: #94a3b8; }
.cal-title { font-size: 28rpx; color: #0f172a; font-weight: 600; }
.cal-confirm { font-size: 26rpx; color: #0d9488; font-weight: 600; }
.cal-body { padding: 20rpx 24rpx 40rpx; }
.cal-nav {
  display: flex; align-items: center; justify-content: center;
  gap: 40rpx; margin-bottom: 20rpx;
}
.cal-arrow { font-size: 28rpx; color: #64748b; padding: 8rpx 16rpx; }
.cal-month { font-size: 26rpx; color: #0f172a; font-weight: 500; }
.cal-weekdays {
  display: grid; grid-template-columns: repeat(7, 1fr); margin-bottom: 12rpx;
}
.cal-wd { text-align: center; font-size: 22rpx; color: #94a3b8; line-height: 2; }
.cal-days {
  display: grid; grid-template-columns: repeat(7, 1fr); gap: 4rpx 0;
}
.cal-day {
  text-align: center; font-size: 26rpx; color: #334155;
  line-height: 2.4; border-radius: 6rpx;
  &.cal-other { color: #e2e8f0; }
  &.cal-today { color: #0d9488; font-weight: 600; }
  &.cal-has:not(.cal-selected) { color: #0f766e; font-weight: 600; }
  &.cal-selected { background: #0d9488; color: #fff; font-weight: 600; }
}

/* ===== SVG 图标(mask,颜色跟随 currentColor) ===== */
.ico {
  display: inline-block; flex-shrink: 0;
  width: 28rpx; height: 28rpx;
  background-color: currentColor;
  -webkit-mask: var(--ico) center / contain no-repeat;
  mask: var(--ico) center / contain no-repeat;
}
.ico-refresh { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M21 12a9 9 0 1 1-3-6.7'/%3E%3Cpath d='M21 3v6h-6'/%3E%3C/svg%3E"); }
.ico-ticket { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z'/%3E%3Cpath d='M13 5v2M13 11v2M13 17v2'/%3E%3C/svg%3E"); }
.ico-live { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Ccircle cx='12' cy='12' r='2'/%3E%3Cpath d='M16.2 7.8a6 6 0 0 1 0 8.4M7.8 16.2a6 6 0 0 1 0-8.4M19.1 4.9a10 10 0 0 1 0 14.2M4.9 19.1a10 10 0 0 1 0-14.2'/%3E%3C/svg%3E"); }
.ico-done { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Ccircle cx='12' cy='12' r='9'/%3E%3Cpath d='m8 12.5 3 3 5-6'/%3E%3C/svg%3E"); }
.ico-doc { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z'/%3E%3Cpath d='M14 3v5h5M9 13h6M9 17h6'/%3E%3C/svg%3E"); }
.ico-chat { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M21 12a8 8 0 0 1-11.6 7.1L3 21l1.9-5.4A8 8 0 1 1 21 12Z'/%3E%3Cpath d='M8.5 11h7M8.5 14.5h4'/%3E%3C/svg%3E"); }
.ico-trend { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M22 7l-8.5 8.5-5-5L2 17'/%3E%3Cpath d='M16 7h6v6'/%3E%3C/svg%3E"); }
.refresh-btn .ico { color: rgba(255,255,255,0.9); width: 28rpx; height: 28rpx; }
.refresh-btn.spinning .ico { animation: refresh-spin 0.7s linear infinite; }
.sim-toggle { display: inline-flex; align-items: center; justify-content: center; width: 48rpx; height: 48rpx; padding: 0; box-sizing: border-box; }
.sim-toggle .ico { width: 30rpx; height: 30rpx; }
.status-tab { display: inline-flex; align-items: center; gap: 8rpx; }
.status-tab .ico { width: 24rpx; height: 24rpx; }
.predict-icon .ico { width: 30rpx; height: 30rpx; color: #fff; }
.art-btn { display: flex; align-items: center; justify-content: center; width: 48rpx; height: 48rpx; border-radius: 6rpx; border: 1rpx solid rgba(255,255,255,0.35); color: rgba(255,255,255,0.9); flex-shrink: 0; }
.art-btn .ico { width: 28rpx; height: 28rpx; }
.cm-entry { width: auto; padding: 0 12rpx; }
.cm-entry-t { font-size: 22rpx; color: rgba(255,255,255,0.95); }
.art-icon { position: relative; display: flex; align-items: center; justify-content: center; width: 48rpx; height: 48rpx; margin-right: 10rpx; border-radius: 6rpx; border: 1rpx solid #ddd6fe; background: #f5f3ff; color: #7c3aed; flex-shrink: 0; }
.art-icon:active { opacity: 0.75; }
.art-icon .ico { width: 28rpx; height: 28rpx; }
.art-n { position: absolute; top: -10rpx; right: -10rpx; min-width: 26rpx; height: 26rpx; line-height: 26rpx; padding: 0 6rpx; box-sizing: border-box; text-align: center; border-radius: 13rpx; background: #7c3aed; color: #fff; font-size: 18rpx; font-weight: 600; }
.chat-icon { display: flex; align-items: center; justify-content: center; width: 48rpx; height: 48rpx; margin-right: 10rpx; border-radius: 6rpx; border: 1rpx solid #99f6e4; background: #f0fdfa; color: #0f766e; flex-shrink: 0; }
.chat-icon { position: relative; }
.chat-icon.chatted { background: #0d9488; border-color: #0d9488; color: #fff; }
.chat-dot { position: absolute; top: -6rpx; right: -6rpx; width: 14rpx; height: 14rpx; border-radius: 50%; background: #f59e0b; border: 2rpx solid #fff; }
.chat-icon:active { opacity: 0.75; }
.chat-icon .ico { width: 28rpx; height: 28rpx; }

@keyframes refresh-spin {
  to { transform: rotate(360deg); }
}
</style>
