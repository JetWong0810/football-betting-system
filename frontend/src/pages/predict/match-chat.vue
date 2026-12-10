<template>
  <view class="mc-page">
    <!-- 比赛信息条:对话时始终可见 -->
    <view class="mc-head">
      <view class="mc-teams">
        <text class="mc-team">{{ home || '主队' }}</text>
        <text class="mc-vs">vs</text>
        <text class="mc-team">{{ away || '客队' }}</text>
        <view class="mc-clear" :class="{ off: !messages.length || streaming }" @tap="confirmClear">
          <view class="ico ico-trash"></view>
        </view>
      </view>
      <view class="mc-meta">
        <text v-if="league" class="mc-tag">{{ league }}</text>
        <text v-if="time" class="mc-tag">{{ time }}</text>
        <text v-if="ahText" class="mc-tag strong">亚盘 {{ ahText }}</text>
        <text v-if="f6Text" class="mc-tag" :class="f6dir">{{ f6Text }}</text>
      </view>
    </view>

    <scroll-view
      class="mc-list"
      scroll-y
      :scroll-top="scrollTop"
      :scroll-with-animation="false"
      @scroll="onScroll"
    >
      <view class="mc-inner">
        <view v-if="loadingHistory" class="mc-state">读取会话…</view>
        <view v-else-if="storeError" class="mc-state">{{ storeError }}</view>

        <view v-else-if="!messages.length && !streaming" class="cx">
          <text class="cx-title">AI 分析</text>
          <text class="cx-sub">默认和普通 AI 聊天一样,可联网搜索,不带入本场数据。需要时直接说"请关联本场的某某数据"。</text>
          <view class="cx-list">
            <view v-for="r in ctxRows" :key="r.k" class="cx-row" :class="{ off: !r.ok }">
              <text class="cx-k">{{ r.k }}</text>
              <text class="cx-v">{{ r.v }}</text>
            </view>
          </view>
          <text v-if="ctxText" class="cx-view" @tap="showCtx = !showCtx">{{ showCtx ? '收起' : '查看本场全部数据原文' }}</text>
          <text v-if="showCtx" class="cx-raw">{{ ctxText }}</text>
          <text class="cx-lbl">试试</text>
          <view class="cx-ex">
            <text v-for="q in examples" :key="q" class="cx-q" @tap="send(q)">{{ q }}</text>
          </view>
        </view>

        <view v-for="m in messages" :key="m.id || m.tmp" class="mc-msg" :class="m.role">
          <view v-if="m.role === 'user'" class="mc-user">
            <text class="mc-user-text">{{ m.content }}</text>
            <text v-if="m.attachments" class="mc-user-att">含 {{ m.attachments }} 张图片</text>
          </view>
          <view v-else class="mc-ai">
            <text v-if="(m.attached || []).length" class="mc-att">已关联: {{ m.attached.join(' · ') }}</text>
            <view class="mc-body">
              <view class="mc-md" v-html="renderMd(splitNext(m.content).body)"></view>
            </view>
          </view>
        </view>

        <!-- 正在生成 -->
        <view v-if="streaming" class="mc-msg assistant">
          <view class="mc-ai">
            <view class="mc-steps">
              <text v-for="(s, i) in steps" :key="i" class="mc-step" :class="{ last: i === steps.length - 1 }">{{ s }}</text>
            </view>
            <text v-if="liveAttached.length" class="mc-att">已关联: {{ liveAttached.join(' · ') }}</text>
            <view v-if="liveText" class="mc-md" v-html="renderMd(liveBody)"></view>
            <view v-if="!liveText" class="mc-wait">
              <view class="mc-dot"></view><view class="mc-dot"></view><view class="mc-dot"></view>
            </view>
          </view>
        </view>

        <view v-if="nextQs.length && !streaming" class="mc-next">
          <text class="mc-next-l">下一步可以问</text>
          <text v-for="q in nextQs" :key="q" class="mc-next-q" @tap="send(q)">{{ q }}</text>
        </view>
        <view v-if="notice" class="mc-notice">{{ notice }}</view>
        <view v-if="errText" class="mc-error">{{ errText }}</view>
        <view class="mc-tail"></view>
      </view>
    </scroll-view>

    <view class="mc-bottom">
      <view v-if="quickOpen" class="mc-qpanel">
        <scroll-view scroll-y class="mc-qscroll">
          <view v-for="g in quickGroupsV" :key="g.name" class="mc-qgroup">
            <text class="mc-qname">{{ g.name }}<text v-if="g.web" class="mc-qweb">联网</text></text>
            <view class="mc-qitems">
              <text v-for="q in g.items" :key="q.t" class="mc-chip" :class="{ off: streaming, web: q.web }" @tap="quickSend(q)">{{ q.t }}</text>
            </view>
          </view>
        </scroll-view>
      </view>
      <scroll-view class="mc-quick" scroll-x :show-scrollbar="false">
        <view class="mc-quick-in">
          <text class="mc-chip all" :class="{ on: quickOpen }" @tap="quickOpen = !quickOpen">{{ quickOpen ? '收起' : '全部提问' }}</text>
          <text v-for="q in quickV" :key="q.t" class="mc-chip" :class="{ off: streaming }" @tap="quickSend(q)">{{ q.t }}</text>
        </view>
      </scroll-view>
      <view class="mc-composer" :class="{ focus: focused, busy: streaming }">
        <view v-if="images.length" class="mc-previews">
          <view v-for="(im, i) in images" :key="i" class="mc-prev">
            <image class="mc-prev-img" :src="im.preview" mode="aspectFill" />
            <view class="mc-prev-x" @tap="images.splice(i, 1)"><view class="ico ico-x"></view></view>
          </view>
        </view>
        <textarea
          v-model="draft"
          class="mc-ta"
          :disabled="streaming"
          placeholder="就本场数据提问,或粘贴文章内容"
          placeholder-class="mc-ph"
          auto-height
          :maxlength="4000"
          :show-confirm-bar="false"
          cursor-spacing="20"
          @focus="focused = true"
          @blur="focused = false"
        />
        <view class="mc-tools">
          <view class="mc-tool" :class="{ off: streaming || images.length >= 3 }" @tap="pickImage">
            <view class="ico ico-image"></view>
            <text>图片</text>
          </view>
          <view class="mc-tool" :class="{ on: web }" @tap="web = !web">
            <view class="ico ico-globe"></view>
            <text>联网{{ web ? '开' : '关' }}</text>
          </view>
          <view class="mc-grow"></view>
          <view v-if="streaming" class="mc-send stop" @tap="stop">
            <view class="ico ico-stop"></view><text>停止</text>
          </view>
          <view v-else class="mc-send" :class="{ off: !canSend }" @tap="send()">
            <text>发送</text><view class="ico ico-send"></view>
          </view>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, reactive, ref } from 'vue'
import { onLoad, onReady } from '@dcloudio/uni-app'
import { requireAuth } from '@/utils/auth'
import { renderMarkdown } from '@/utils/miniMarkdown'
import { fetchHistory, clearHistory, streamChat, compressImage, fetchContext } from '@/utils/matchChat'

const matchId = ref('')
const home = ref('')
const away = ref('')
const league = ref('')
const time = ref('')
const ahOpen = ref('')
const ahClose = ref('')
const f6dir = ref('')
const f6score = ref('')

const messages = ref([])
const loadingHistory = ref(true)
const storeError = ref('')
const draft = ref('')
const images = ref([])
const web = ref(true)
const liveAttached = ref([])
const streaming = ref(false)
const liveText = ref('')
const steps = ref([])
const notice = ref('')
const errText = ref('')
const scrollTop = ref(0)
const focused = ref(false)

let ctrl = null
let stick = true
let listH = 0
let tmpSeq = 0

const ctx = ref(null)
const ctxText = ref('')
const showCtx = ref(false)
// 快捷提问:点击直接发送(q 为完整问题)。关联类问题会按关键词自动带入对应数据
// 快捷提问: 点击直接发送。web=true 的需要联网搜索(点击时自动打开联网)。
// 含"关联…数据"的会按关键词自动带入本场对应数据; 联网类要求标注来源, 查不到就明说,不得编造。
const WEB_TAIL = ',标注来源网站和发布时间,多个来源冲突要说明,查不到就明说"没查到",不要编造数字'
const quickGroups = [
  { name: '盘口与数据', items: [
    { t: '抓取最新盘口', q: '请抓取本场最新的盘口赔率数据,并分析最新变化和各家公司的态度' },
    { t: '投注建议', web: true, q: '请关联本场盘口、首发、伤停和同赔数据,结合当前时间点(距开赛多久、首发是否公布、盘口是否临近终盘),给出投注建议:让球和大小球各有哪些候选方案(含主线和次盘口),哪个是当前最好的方案,买哪边、哪条线、最低可接受水位、水位最高的公司;如果当前没有值得投注的方案,说明要等什么条件再买' + WEB_TAIL },
    { t: '实时分析', q: '请关联本场实时数据,说明当前比分、分钟、场上形势(射门、xG、控球、红牌)和关键事件,以及滚球亚盘和大小球的当前线与水位,分析比赛走势与赛前判断是否一致' },
    { t: '赛后复盘', q: '请关联本场赛后复盘数据,复盘我们赛前给出的让球和大小球倾向:结果对错、比赛过程(xG、射门、红牌点球等意外)是否支持当初的判断,错的话是数据没及时拿到、判断逻辑有问题、还是随机因素,最后给出可以落实到分析流程的改进建议' },
    { t: '临场更新', q: '请抓取本场最新的盘口赔率数据,并关联首发、伤停和盘口数据,对照你之前在本会话里给出的结论和改判条件:哪些改判信号已经出现、盘口水位和首发有什么新变化,最后明确说是否改判,并给出最新的让球和大小球倾向(带强度)。控制在 400 字以内' },
    { t: '盘口赔率分析', q: '请关联本场盘口和赔率数据,分析各家公司的盘口、水位和欧赔有什么矛盾或异常' },
    { t: '盘口变动解读', q: '请关联本场盘口赔率变动数据,解读开盘至今的变动路径,资金流向和庄家态度是什么' },
    { t: '香港马会', q: '请关联本场盘口赔率变动数据,重点分析香港马会的亚盘、大小球和欧赔变动,并与其他公司对比是否一致' },
    { t: '同赔盘路', q: '请关联本场历史同赔数据,说明样本盘路统计偏向上盘还是下盘,可信度如何' },
    { t: '北单盘口', q: '请关联本场北单盘口数据,对比北单让球线、竞彩让球和亚盘终盘的方向与差距,说明这场是否北单反向,以及这对让球方向意味着什么(区分有数据依据的和没有依据的)' },
    { t: '七因子预测', q: '请关联本场七因子预测数据,解释各因子的方向和强弱,以及是否与当前盘口冲突' },
  ] },
  { name: '阵容与战术', web: true, items: [
    { t: '首发伤停', web: true, q: '请关联本场首发和伤停数据,说明双方首发阵容(标注发布时间)和缺阵球员,以及对本场的影响。官方首发还没公布时,再联网查预计首发并标注来源和日期' },
    { t: '同赛事阵容对比', web: true, q: '请关联本场首发和同赛事阵容对比数据,对照两队在同类赛事里最近几场的阵型和首发(阵型变化、换人幅度、新面孔、缺席的常规首发),明确说出每队本场比之前是更偏进攻、更偏防守还是基本一致,并说明两队的进攻和防守能力怎么样;再结合战意(积分形势、轮次、赛程密度,以及联网查到的主帅发言、下一场赛事优先级)分析这场阵容安排透露了什么,对让球和总进球分别意味着什么(只给方向,区分有数据的和没有依据的)' + WEB_TAIL },
    { t: '进攻或防守', web: true, q: '请关联本场首发、同赛事阵容对比和进攻防守能力数据,分别回答:①两队本场的首发和阵型比之前同类赛事是更偏进攻、更偏防守还是基本一致(给出阵型结构、位置人数、新面孔和缺席球员的依据);②两队的进攻能力和防守能力怎么样(场均进失球、xG、射门相对联赛均值,标明样本数);③综合战意(积分形势、轮次、主帅发言),谁更可能压上、谁更可能收缩,对总进球和让球分别意味着什么(只给方向,区分有数据的和没有依据的)' + WEB_TAIL },
    { t: '阵型与打法', web: true, q: '请联网查双方本赛季常用阵型、预计或已公布首发的阵型,分析各自的攻防特点、出球方式和边路/中路倾向,以及两队阵型的对位关系' + WEB_TAIL },
    { t: '核心球员状态', web: true, q: '请联网查双方核心球员(主力前锋、中场组织者、门将、中卫)最近的表现和数据,以及他们缺阵或复出对本场的影响' + WEB_TAIL },
    { t: '定位球与高空', web: true, q: '请联网查双方定位球进球/失球情况、高空球对抗特点,分析定位球在本场的作用' + WEB_TAIL },
  ] },
  { name: '战意与情报', web: true, items: [
    { t: '战意分析', web: true, q: '请联网查本场双方的积分形势和目标(争冠/欧战资格/保级/无欲无求)、主帅赛前发布会对轮换和主力出战的原话、下一场赛事的优先级(欧战/杯赛/德比)以及特殊背景(新帅首战、主帅压力、纪念日、球迷抗议等),分析双方的战意强弱,以及这对总进球和让球分别意味着什么(只给方向,区分主帅原话和媒体猜测)' + WEB_TAIL },
    { t: '赛前新闻情报', web: true, q: '请联网搜集本场赛前新闻情报:球队内部消息、伤病细节、停赛、各类传闻、争议事件、重要动态' + WEB_TAIL },
    { t: '主帅与球员发言', web: true, q: '请联网查本场双方主帅和主要球员赛前发布会的发言,提炼对阵容、战术、伤病和战意的有效信息(排除套话)' + WEB_TAIL },
    { t: '裁判风格与倾向', web: true, q: '请关联本场裁判信息,并联网查本场当值裁判(未公布就查官方指派)的资料:近 1~3 个赛季场均黄牌/红牌/点球/犯规(写明样本场次)、执法尺度(对身体对抗和犯规的宽松程度、补时习惯)、对主客队的判罚差异、执法过本场两队的历史场次(两队战绩、点球和红牌判罚)、争议判罚记录;如果有人说他偏向某队,必须给出具体场次和数据,没有证据就明说没有。最后说明这些对总进球和让球分别可能意味着什么(只给方向和强度,区分有数据支持和只是传闻)' + WEB_TAIL },
    { t: '关联文章', q: '请关联本场相关公众号文章,列出各文章的核心观点,并用盘口数据核实它们是否站得住' },
  ] },
  { name: '体能与赛程', web: true, items: [
    { t: '赛程与疲劳', web: true, q: '请联网查双方近 14 天的赛程(含杯赛和欧战)、两场比赛的间隔天数、客场旅途距离,评估体能疲劳和轮换风险' + WEB_TAIL },
    { t: '跑动与体能数据', web: true, q: '请联网查双方球员近期的跑动距离、高强度跑动、冲刺次数、压迫强度等体能数据,以及两队下半场的进球/失球分布,判断体能对后段比赛的影响;查不到具体跑动数据就明说' + WEB_TAIL },
    { t: '天气场地', web: true, q: '请联网查本场的天气(气温、降水、风)、场地草皮情况和球场氛围' + WEB_TAIL },
    { t: '大小球分析', web: true, q: '请关联本场大小球相关数据(盘口、伤停、首发、近期战绩),并联网查双方主帅赛前发布会对轮换和目标的表态、赛程优先级和战意背景,判断总进球偏大还是偏小,给出强度、你认为相对市场预期总进球偏离多少球,以及主线、次盘口、滚球哪种买法的保本水位更合适' + WEB_TAIL },
    { t: '官方首发', q: '请关联本场首发数据,说明两队阵型和首发名单、较上一场的轮换情况,以及首发是否改变你对盘口的判断' },
    { t: '伤停影响', q: '请关联本场伤停数据,说明两队缺阵球员在各位置上的集中程度,哪些可能影响盘口,哪些盘口应该已经反映' },
    { t: '近期状态', q: '请关联交锋历史和近期战绩,分析双方状态和对位关系' },
  ] },
  { name: '进球与盘口玩法', items: [
    { t: '进球数分析', web: true, q: '请关联本场盘口数据,并联网查双方最近预期进球(xG)、场均进球/失球和上下半场进球分布,分析大小球走向,给出总进球的大致分布' + WEB_TAIL },
    { t: '让球与不败', q: '请关联本场盘口和历史同赔数据,分析让球盘的上盘/下盘与"强队不败/弱队不败"哪个更站得住,按盘口读法的结算说明风险' },
    { t: '风险点复盘', q: '请关联本场全部数据,站在反方向挑刺:列出最可能让当前判断出错的 3~5 个因素,并给出各自的信号和占比' },
  ] },
  { name: '收口', items: [
    { t: '综合分析', q: '请关联本场全部数据,综合给出倾向(让球/大小球)、理由、风险点和信心高低' },
    { t: '三句话总结', q: '把上面的分析总结成三句话,给出最终倾向' },
    { t: '继续', q: '请继续' },
  ] },
]
// 底部常驻的高频入口
const quick = [
  quickGroups[0].items[0], quickGroups[0].items[1], quickGroups[1].items[0],
  quickGroups[2].items[0], quickGroups[5].items[0], quickGroups[5].items[1], quickGroups[5].items[2],
]
// 模型回复末尾的 "[[NEXT]] 问题一 || 问题二" 是给界面解析的下一步建议: 从正文剥离, 渲染成可点击问题
function splitNext(text) {
  let t = String(text || '')
  const cuts = ['[[V]]', '[[R]]'].map((k) => t.indexOf(k)).filter((i) => i >= 0)
  if (cuts.length) t = t.slice(0, Math.min(...cuts)).trimEnd()          // 结构化倾向/复盘行是给后台统计用的, 不展示
  const i = t.indexOf('[[NEXT]]')
  if (i < 0) return { body: t, next: [] }
  const qs = t.slice(i + 8).split(/\|\||\n/).map((x) => x.trim().replace(/^[-\d.、\s]+/, '')).filter((x) => x.length >= 4).slice(0, 3)
  return { body: t.slice(0, i).trimEnd(), next: qs }
}
// 流式输出中标记可能只到一半("[[NE"), 先截掉避免闪现
function stripLive(text) {
  const t = String(text || '')
  if (t.indexOf('[[NEXT]]') >= 0 || t.indexOf('[[V]]') >= 0 || t.indexOf('[[R]]') >= 0) return splitNext(t).body
  const i = t.lastIndexOf('[[')
  if (i >= 0 && ('[[NEXT]]'.startsWith(t.slice(i)) || '[[V]]'.startsWith(t.slice(i)) || '[[R]]'.startsWith(t.slice(i)))) return t.slice(0, i).trimEnd()
  if (t.endsWith('[')) return t.slice(0, -1)
  return t
}
const liveBody = computed(() => stripLive(liveText.value))
const nextQs = computed(() => {
  const last = messages.value[messages.value.length - 1]
  return last && last.role === 'assistant' ? splitNext(last.content).next : []
})

// 自选比赛(编号 af_ 开头)没有历史同赔、七因子预测、关联文章和北单数据, 这几个快捷提问不显示
const isAf = computed(() => String(matchId.value || '').startsWith('af_'))
const JCZQ_ONLY = ['同赔盘路', '七因子预测', '关联文章', '北单盘口']
const quickGroupsV = computed(() => (isAf.value ? quickGroups.map((g) => ({ ...g, items: g.items.filter((i) => !JCZQ_ONLY.includes(i.t)) })).filter((g) => g.items.length) : quickGroups))
const quickV = computed(() => (isAf.value ? quick.filter((i) => !JCZQ_ONLY.includes(i.t)) : quick))
const quickOpen = ref(false)
const quickSend = (q) => {
  if (streaming.value) return
  if (q.web && !web.value) { web.value = true; uni.showToast({ title: '已开启联网', icon: 'none' }) }
  quickOpen.value = false
  send(q.q)
}
const examples = ['双方首发阵容出来了吗?', '请关联本场盘口和赔率数据,分析有什么矛盾', '请关联交锋和近期战绩,分析双方状态', '请关联本场全部数据,综合分析']
const ctxRows = computed(() => {
  const c = ctx.value
  if (!c) return []
  if (c.af) {
    return [
      { k: '盘口赔率', ok: c.asian + c.euro > 0, v: c.asian + c.euro > 0 ? `API-Football 多家公司当前赔率:亚盘 ${c.asian} 家 / 欧赔 ${c.euro} 家 / 大小球 ${c.ou} 家(无开盘变动)` : '接口没有这场的赛前赔率' },
      { k: '交锋/战绩', ok: c.homeRecent + c.awayRecent > 0, v: `交锋 ${c.h2h} 场,主 ${c.homeRecent} / 客 ${c.awayRecent} 场近期战绩(含所有赛事)` },
      { k: '阵容/伤停/裁判', ok: true, v: '提问时按需从 API-Football 获取(官方首发开赛前约 1 小时公布)' },
    ]
  }
  if (c.bd) {
    return [
      { k: '盘口赔率', ok: c.asian + c.euro > 0, v: c.asian + c.euro > 0 ? `亚盘 ${c.asian} 家 / 欧赔 ${c.euro} 家 / 大小球 ${c.ou} 家,Bet365 亚盘变动 ${c.ticks} 次` : '尚未抓取,说"抓取本场最新的盘口赔率数据"' },
      { k: '交锋/战绩', ok: c.homeRecent + c.awayRecent > 0, v: c.homeRecent + c.awayRecent > 0 ? `交锋 ${c.h2h} 场,主 ${c.homeRecent} / 客 ${c.awayRecent} 场近期战绩(抓取于 ${c.fenxiAt})` : '尚未抓取,说"请关联本场交锋和近期战绩"' },
      { k: '阵容/伤停', ok: false, v: '不抓取,提问时联网搜索' },
    ]
  }
  return [
    { k: '盘口赔率', ok: c.asian + c.euro > 0, v: `亚盘 ${c.asian} 家 / 欧赔 ${c.euro} 家 / 大小球 ${c.ou} 家,Bet365 亚盘变动 ${c.ticks} 次` },
    { k: '历史同赔', ok: c.f6 > 0, v: c.f6 > 0 ? `${c.f6} 场样本及盘路统计` : '无匹配样本' },
    { k: '七因子预测', ok: c.prediction, v: c.prediction ? '已存预测' : '暂无' },
    { k: '交锋历史', ok: c.h2h > 0, v: c.h2h > 0 ? `共 ${c.h2h} 场,取最近 10 场` : '暂无' },
    { k: '近期战绩', ok: c.homeRecent + c.awayRecent > 0, v: `主 ${c.homeRecent} / 客 ${c.awayRecent} 场,取最近 10 场及未来赛程` },
    { k: '关联文章', ok: c.articles > 0, v: c.articles > 0 ? `${c.articles} 篇公众号文章` : '无' },
  ]
})

const ahText = computed(() => {
  const f = (v) => {
    if (v === '' || v === null || v === undefined || v === 'null') return ''
    const n = Number(v)
    return Number.isNaN(n) ? '' : (n > 0 ? `+${n}` : String(n))
  }
  const o = f(ahOpen.value)
  const c = f(ahClose.value)
  if (!o && !c) return ''
  return o && c && o !== c ? `${o} → ${c}` : (c || o)
})
const f6Text = computed(() => {
  const m = { upper: '同赔偏上盘', lower: '同赔偏下盘', neutral: '同赔中性' }
  if (!f6dir.value) return ''
  return m[f6dir.value] + (f6score.value ? ` ${f6score.value}` : '')
})
const canSend = computed(() => !streaming.value && (draft.value.trim() || images.value.length))

async function loadCtx() {
  try {
    const r = await fetchContext(matchId.value)
    ctx.value = r.summary || null
    ctxText.value = r.text || ''
  } catch (e) { /* 概览失败不影响提问 */ }
}

function renderMd(t) {
  return renderMarkdown(t)
}

function toBottom(force = false) {
  if (!force && !stick) return
  nextTick(() => { scrollTop.value = scrollTop.value + 100000 })
}

function onScroll(e) {
  const d = e.detail || {}
  stick = d.scrollHeight - d.scrollTop - (listH || 600) < 140
}

function toggleSrc(m) {
  m._open = !m._open
}

function openLink(u) {
  if (!u) return
  // #ifdef H5
  window.open(u, '_blank', 'noopener')
  // #endif
  // #ifndef H5
  uni.setClipboardData({ data: u })
  // #endif
}

async function loadHistory() {
  loadingHistory.value = true
  storeError.value = ''
  try {
    const res = await fetchHistory(matchId.value)
    messages.value = (res.messages || []).map((m) => reactive({ ...m, _open: false }))
  } catch (e) {
    if (e?.statusCode === 503) storeError.value = '会话功能尚未初始化'
    else if (e?.statusCode !== 401) storeError.value = e?.message || '读取会话失败'
  } finally {
    loadingHistory.value = false
    toBottom(true)
  }
}

async function pickImage() {
  if (streaming.value || images.value.length >= 3) return
  uni.chooseImage({
    count: 3 - images.value.length,
    sizeType: ['compressed'],
    success: async (res) => {
      const files = res.tempFiles || []
      for (const f of files) {
        try {
          images.value.push(await compressImage(f))
        } catch (e) {
          uni.showToast({ title: e.message || '图片处理失败', icon: 'none' })
        }
      }
    },
  })
}

async function send(preset) {
  if (streaming.value) return
  const text = (typeof preset === 'string' ? preset : draft.value).trim()
  if (!text && !images.value.length) return
  if (!requireAuth()) return

  const imgs = images.value.map((i) => ({ media_type: i.media_type, data: i.data }))
  messages.value.push(reactive({ tmp: ++tmpSeq, role: 'user', content: text || '(仅图片)', attachments: imgs.length }))
  draft.value = ''
  images.value = []
  streaming.value = true
  liveText.value = ''
  steps.value = []
  liveAttached.value = []
  notice.value = ''
  errText.value = ''
  stick = true
  toBottom(true)

  let sources = []
  let finalText = ''
  let failed = false
  ctrl = new AbortController()
  try {
    await streamChat(matchId.value, { message: text, images: imgs, web: web.value }, (ev) => {
      if (ev.type === 'delta') {
        liveText.value += ev.text
        toBottom()
      } else if (ev.type === 'status') {
        if (steps.value[steps.value.length - 1] !== ev.text) steps.value.push(ev.text)
        if (steps.value.length > 6) steps.value.shift()
        toBottom()
      } else if (ev.type === 'attached') {
        liveAttached.value = ev.sections || []
      } else if (ev.type === 'sources') {
        sources = ev.items || []
      } else if (ev.type === 'notice') {
        notice.value = ev.text
      } else if (ev.type === 'done') {
        finalText = ev.text || ''
      } else if (ev.type === 'error') {
        failed = true
        errText.value = ev.text || '分析失败'
      }
    }, ctrl.signal)
  } catch (e) {
    if (e?.name === 'AbortError') {
      notice.value = '已停止'
    } else {
      failed = true
      if (e?.statusCode === 401) requireAuth()
      const m = String(e?.message || '')
      errText.value = /Failed to fetch|NetworkError|network|Load failed|terminated/i.test(m)
        ? '网络连接中断,请重试(已生成的内容会保留)' : (m || '网络异常')
    }
  }
  // 出错时保留已流出的部分内容,避免整段回答凭空消失
  const body = finalText || (failed && liveText.value ? liveText.value + '\n\n(回答被中断)' : liveText.value)
  if (body) {
    messages.value.push(reactive({ tmp: ++tmpSeq, role: 'assistant', content: body, sources, attached: liveAttached.value.slice(), _open: false }))
  }
  streaming.value = false
  liveText.value = ''
  steps.value = []
  ctrl = null
  toBottom()
}

function stop() {
  if (ctrl) ctrl.abort()
}

function confirmClear() {
  if (streaming.value || !messages.value.length) return
  uni.showModal({
    title: '清空会话',
    content: '清空后本场的对话记录将删除,无法恢复。',
    confirmText: '清空',
    success: async (r) => {
      if (!r.confirm) return
      try {
        await clearHistory(matchId.value)
        messages.value = []
        notice.value = ''
        errText.value = ''
      } catch (e) {
        uni.showToast({ title: e?.message || '清空失败', icon: 'none' })
      }
    },
  })
}

onLoad((q) => {
  matchId.value = q.matchId || ''
  home.value = decodeURIComponent(q.home || '')
  away.value = decodeURIComponent(q.away || '')
  league.value = decodeURIComponent(q.league || '')
  time.value = decodeURIComponent(q.time || '')
  ahOpen.value = q.ahOpen ?? ''
  ahClose.value = q.ahClose ?? ''
  f6dir.value = q.f6dir || ''
  f6score.value = q.f6score || ''
  if (home.value && away.value) {
    uni.setNavigationBarTitle({ title: 'AI分析' })
  }
  if (!requireAuth()) return
  loadHistory()
  loadCtx()
})

onReady(() => {
  uni.createSelectorQuery().select('.mc-list').boundingClientRect((r) => {
    if (r) listH = r.height
  }).exec()
})

onBeforeUnmount(() => { if (ctrl) ctrl.abort() })
</script>

<style lang="scss" scoped>
.mc-page {
  display: flex;
  flex-direction: column;
  height: calc(100vh - var(--window-top, 0px) - var(--window-bottom, 0px));
  background: #f0fdf9;
}

/* ===== SVG 图标(mask,颜色跟随 currentColor) ===== */
.ico {
  display: inline-block; flex-shrink: 0;
  width: 32rpx; height: 32rpx;
  background-color: currentColor;
  -webkit-mask: var(--ico) center / contain no-repeat;
  mask: var(--ico) center / contain no-repeat;
}
.ico-trash { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v6M14 11v6'/%3E%3C/svg%3E"); }
.ico-image { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Crect x='3' y='4' width='18' height='16' rx='2'/%3E%3Ccircle cx='9' cy='10' r='1.6'/%3E%3Cpath d='m21 16-5-5-8 8'/%3E%3C/svg%3E"); }
.ico-globe { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Ccircle cx='12' cy='12' r='9'/%3E%3Cpath d='M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18'/%3E%3C/svg%3E"); }
.ico-send { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M22 2 11 13M22 2l-7 20-4-9-9-4Z'/%3E%3C/svg%3E"); }
.ico-stop { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Crect x='6' y='6' width='12' height='12' rx='2' fill='%23000'/%3E%3C/svg%3E"); }
.ico-spark { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linejoin='round' stroke-linecap='round'%3E%3Cpath d='M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z'/%3E%3Cpath d='M19 3v4M17 5h4'/%3E%3C/svg%3E"); }
.ico-x { --ico: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='3' stroke-linecap='round'%3E%3Cpath d='M6 6l12 12M18 6 6 18'/%3E%3C/svg%3E"); }

/* ===== 顶部比赛条 ===== */
.mc-head {
  flex-shrink: 0;
  padding: 18rpx 24rpx 16rpx;
  background: #fff;
  border-bottom: 1rpx solid #e2e8f0;
  box-shadow: 0 2rpx 10rpx rgba(15, 23, 42, 0.04);
}
.mc-teams { display: flex; align-items: center; gap: 14rpx; }
.mc-team { font-size: 30rpx; font-weight: 700; color: #0f172a; }
.mc-vs { font-size: 20rpx; color: #94a3b8; }
.mc-clear {
  margin-left: auto; width: 52rpx; height: 52rpx; border-radius: 6rpx;
  border: 1rpx solid #cbd5e1; color: #64748b;
  display: flex; align-items: center; justify-content: center;
  &.off { opacity: 0.35; }
}
.mc-meta { display: flex; flex-wrap: wrap; gap: 10rpx; margin-top: 10rpx; }
.mc-tag {
  font-size: 20rpx; color: #475569; background: #f1f5f9;
  padding: 2rpx 12rpx; border-radius: 6rpx;
  &.strong { color: #0f172a; font-weight: 600; }
  &.upper { color: #dc2626; background: #fef2f2; }
  &.lower { color: #059669; background: #ecfdf5; }
}

/* ===== 消息列表 ===== */
.mc-list { flex: 1; min-height: 0; }
.mc-inner { padding: 20rpx 24rpx 12rpx; }
.mc-state { text-align: center; color: #94a3b8; font-size: 24rpx; padding: 60rpx 0; }
.mc-msg { margin-bottom: 22rpx; display: flex; }
.mc-msg.user { justify-content: flex-end; }
.mc-user {
  max-width: 82%; background: #0d9488; color: #fff;
  border-radius: 6rpx; padding: 16rpx 20rpx;
  display: flex; flex-direction: column; gap: 6rpx;
}
.mc-user-text { font-size: 26rpx; line-height: 1.6; word-break: break-all; }
.mc-user-att { font-size: 20rpx; opacity: 0.85; }
.mc-ai {
  width: 100%; background: #fff; border: 1rpx solid #e2e8f0; border-radius: 6rpx;
  padding: 18rpx 22rpx; box-shadow: 0 2rpx 10rpx rgba(15, 23, 42, 0.04);
}

/* markdown */
.mc-md {
  font-size: 25rpx; color: #1e293b; line-height: 1.75; word-break: break-word;
  :deep(.md-p) { margin: 0 0 10rpx; display: block; }
  :deep(.md-h) { font-weight: 700; color: #0f172a; margin: 16rpx 0 8rpx; }
  :deep(.md-h2) { font-size: 28rpx; color: #0f766e; }
  :deep(.md-h3) { font-size: 26rpx; }
  :deep(.md-h4) { font-size: 25rpx; }
  :deep(.md-list) { margin: 0 0 10rpx; padding-left: 34rpx; }
  :deep(.md-list li) { margin-bottom: 4rpx; }
  :deep(.md-hr) { height: 1rpx; background: #e2e8f0; margin: 14rpx 0; }
  :deep(.md-code) { background: #f1f5f9; padding: 0 8rpx; border-radius: 6rpx; font-size: 23rpx; }
  :deep(.md-a) { color: #0d9488; text-decoration: underline; }
  :deep(.md-table-wrap) { overflow-x: auto; margin: 6rpx 0 12rpx; }
  :deep(.md-table) { border-collapse: collapse; font-size: 22rpx; min-width: 100%; }
  :deep(.md-table th), :deep(.md-table td) { border: 1rpx solid #e2e8f0; padding: 8rpx 12rpx; text-align: left; vertical-align: top; }
  :deep(.md-table th) { background: #f8fafc; font-weight: 600; }
}

/* 生成中 */
.mc-steps { display: flex; flex-direction: column; gap: 4rpx; margin-bottom: 10rpx; }
.mc-step { font-size: 21rpx; color: #94a3b8; &.last { color: #0d9488; } }
.mc-wait { display: flex; gap: 8rpx; padding: 8rpx 0; }
.mc-dot {
  width: 10rpx; height: 10rpx; border-radius: 50%; background: #94a3b8;
  animation: mc-blink 1.2s infinite ease-in-out;
  &:nth-child(2) { animation-delay: 0.2s; }
  &:nth-child(3) { animation-delay: 0.4s; }
}
@keyframes mc-blink { 0%, 80%, 100% { opacity: 0.25; } 40% { opacity: 1; } }

.mc-notice { font-size: 22rpx; color: #b45309; background: #fffbeb; border-radius: 6rpx; padding: 10rpx 16rpx; margin-bottom: 14rpx; }
.mc-quick { white-space: nowrap; padding: 10rpx 0 4rpx; }
.mc-quick-in { display: inline-flex; gap: 12rpx; padding: 0 24rpx; }
.mc-chip { flex: none; font-size: 22rpx; color: #0f766e; background: #f0fdfa; border: 1rpx solid #99f6e4; border-radius: 6rpx; padding: 8rpx 18rpx; &:active { background: #ccfbf1; } &.off { opacity: 0.45; } }
.mc-chip.all { color: #fff; background: #0d9488; border-color: #0d9488; &.on { background: #0f766e; } }
.mc-chip.web { border-style: dashed; }
.mc-qpanel { border-bottom: 1rpx solid #e2e8f0; background: #f8fafc; }
.mc-qscroll { max-height: 520rpx; padding: 8rpx 24rpx 12rpx; box-sizing: border-box; }
.mc-qgroup { padding: 10rpx 0 6rpx; }
.mc-qname { display: block; font-size: 21rpx; font-weight: 700; color: #475569; margin-bottom: 8rpx; }
.mc-qweb { margin-left: 10rpx; font-size: 18rpx; font-weight: 500; color: #0d9488; border: 1rpx solid #99f6e4; border-radius: 6rpx; padding: 0 8rpx; }
.mc-qitems { display: flex; flex-wrap: wrap; gap: 12rpx; }
.mc-next { margin: 16rpx 0 6rpx; display: flex; flex-direction: column; gap: 10rpx; }
.mc-next-l { font-size: 20rpx; color: #64748b; font-weight: 600; }
.mc-next-q { font-size: 23rpx; line-height: 1.55; color: #0f766e; background: #f0fdfa; border: 1rpx solid #99f6e4; border-radius: 6rpx; padding: 10rpx 16rpx; &:active { background: #ccfbf1; } }
.mc-error { font-size: 22rpx; color: #dc2626; background: #fef2f2; border-radius: 6rpx; padding: 10rpx 16rpx; margin-bottom: 14rpx; }
.mc-tail { height: 8rpx; }

/* ===== 底部输入区 ===== */
.mc-bottom { flex-shrink: 0; background: #fff; border-top: 1rpx solid #e2e8f0; padding-bottom: env(safe-area-inset-bottom); }

/* ===== 底部输入区 ===== */
.mc-composer {
  margin: 14rpx 24rpx 16rpx; background: #f8fafc;
  border: 1rpx solid #cbd5e1; border-radius: 6rpx; overflow: hidden;
  transition: border-color 0.15s, background 0.15s;
  &.focus { border-color: #14b8a6; background: #fff; }
  &.busy { opacity: 0.85; }
}
.mc-previews { display: flex; gap: 12rpx; padding: 14rpx 18rpx 0; }
.mc-prev { position: relative; width: 96rpx; height: 96rpx; border-radius: 6rpx; overflow: hidden; border: 1rpx solid #e2e8f0; }
.mc-prev-img { width: 100%; height: 100%; }
.mc-prev-x {
  position: absolute; top: 0; right: 0; width: 34rpx; height: 34rpx;
  background: rgba(15, 23, 42, 0.65); color: #fff;
  display: flex; align-items: center; justify-content: center;
  .ico { width: 18rpx; height: 18rpx; }
}
.mc-ta {
  display: block; width: 100%; min-height: 56rpx; max-height: 240rpx;
  padding: 18rpx 20rpx 6rpx; box-sizing: border-box;
  font-size: 26rpx; line-height: 1.5; color: #0f172a; background: transparent;
}
.mc-ph { color: #94a3b8; }
.mc-tools { display: flex; align-items: center; gap: 10rpx; padding: 8rpx 14rpx 12rpx; }
.mc-grow { flex: 1; }
.mc-tool {
  height: 52rpx; padding: 0 14rpx; border-radius: 6rpx;
  display: flex; align-items: center; gap: 6rpx;
  font-size: 21rpx; color: #64748b; border: 1rpx solid #e2e8f0; background: #fff;
  .ico { width: 24rpx; height: 24rpx; }
  &.on { color: #0f766e; background: #f0fdfa; border-color: #5eead4; font-weight: 600; }
  &.off { opacity: 0.4; }
}
.mc-send {
  height: 52rpx; padding: 0 22rpx; border-radius: 6rpx;
  display: flex; align-items: center; gap: 8rpx;
  background: linear-gradient(135deg, #0d9488, #14b8a6); color: #fff;
  font-size: 23rpx; font-weight: 600;
  .ico { width: 24rpx; height: 24rpx; }
  &.off { opacity: 0.4; }
  &.stop { background: #475569; }
}

/* ===== 已载入数据 ===== */
.cx { background: #fff; border: 1rpx solid #d9ece8; border-radius: 6rpx; padding: 26rpx 24rpx 22rpx; }
.cx-title { display: block; font-size: 30rpx; font-weight: 700; color: #0f172a; }
.cx-sub { display: block; font-size: 22rpx; color: #64748b; margin-top: 4rpx; }
.cx-list { margin-top: 16rpx; }
.cx-row { display: flex; gap: 16rpx; padding: 10rpx 0; border-top: 1rpx solid #f1f5f9; &.off { opacity: 0.45; } }
.cx-k { flex-shrink: 0; width: 140rpx; font-size: 23rpx; font-weight: 600; color: #0f766e; }
.cx-v { flex: 1; min-width: 0; font-size: 23rpx; color: #475569; line-height: 1.5; }
.cx-view { display: block; font-size: 22rpx; color: #0d9488; margin-top: 12rpx; }
.cx-raw { display: block; margin-top: 10rpx; padding: 14rpx 16rpx; background: #f8fafc; border-radius: 6rpx; font-size: 20rpx; color: #475569; line-height: 1.6; white-space: pre-wrap; word-break: break-all; }
.cx-ex { display: flex; flex-wrap: wrap; gap: 12rpx; margin-top: 18rpx; }
.cx-q { font-size: 22rpx; color: #0f766e; background: #f0fdfa; border: 1rpx solid #99f6e4; border-radius: 6rpx; padding: 8rpx 16rpx; }
.cx-lbl { display: block; font-size: 21rpx; color: #94a3b8; margin-top: 18rpx; }
.cx-ex { margin-top: 10rpx !important; }
.mc-att { display: inline-block; font-size: 20rpx; color: #0f766e; background: #f0fdfa; border: 1rpx solid #99f6e4; border-radius: 6rpx; padding: 2rpx 12rpx; margin-bottom: 10rpx; }
</style>
