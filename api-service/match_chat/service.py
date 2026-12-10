"""单场聊天编排:拼系统数据 -> 流式调模型 -> 抽取结构化结论 -> 落库。"""
from __future__ import annotations

import json
import logging
import re
import time
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional

from . import repository as store
from .context import SECTION_LABEL, build_context
from .llm import stream_chat

logger = logging.getLogger(__name__)

HISTORY_LIMIT = 16            # 带入模型的历史条数
MAX_TEXT = 4000               # 单条用户消息字数上限
MAX_IMAGES = 3
AUTO_REFRESH_WITHIN = 3 * 3600      # 开赛前 3 小时内才自动刷新
AUTO_REFRESH_STALE_MIN = 10         # 数据抓取超过 10 分钟视为滞后
MAX_IMAGE_B64 = 7_000_000     # 约 5MB 原图
DAILY_LIMIT = int(__import__("os").getenv("MATCH_CHAT_DAILY_LIMIT", "0"))   # 0 = 不限制; 需要限额时设环境变量

_usage: Dict[tuple, int] = defaultdict(int)   # (user_id, YYYY-MM-DD) -> n;进程内,重启清零


SYSTEM_TMPL = """你是一位足球分析助手(盘路、赔率、基本面),像普通聊天助手一样回答用户的问题。

当前讨论的比赛:{ident}

回答方式:
- 自然、直接地回答,可以用 Markdown(分点、加粗、表格),不套模板,不要刻意压缩也不要冗长;先回答问的问题。
- 默认不使用任何本场的系统数据,依靠你自己的知识和(开启时的)联网搜索回答。联网查到的内容要标注来源站点和日期;来源冲突、单一来源或搜不到时要如实说明,不要编造。
- 系统具备实时抓取最新盘口赔率的能力:用户说"抓取本场最新的盘口赔率"等时,系统会在你回答之前自动执行抓取,结果在下方数据区的「本次实时抓取」里。不要说你自己没有抓取工具;如果下方没有「本次实时抓取」的说明,说明这一句没有触发抓取,提醒用户用"抓取本场最新的盘口赔率数据"这样的说法再试。
- 用户可以说"请关联本场的某某数据"来载入系统数据,可载入的有:盘口赔率(多家公司亚盘、欧赔、大小球及赔率变动)、历史同赔、七因子预测、交锋历史、近期战绩与赛程、关联文章,或"本场全部数据"。载入后,下方会出现对应的「本场数据」,你必须基于这些数据回答,引用的数字、比分、日期要与数据一致。
- 如果用户的问题明显需要本场系统数据、但下方没有载入,就先用你自己的知识/联网回答能答的部分,并简短提示"如需结合本场XX数据,请说'请关联本场XX数据'",不要假装看过。
- 仅供参考,不构成投注建议,不要每次都重复这句话;不迎合,用户追问"是不是该买某方"时依据证据回答,不因追问改口。

用户的最终目的:判断本场让球是上盘还是下盘、大小球是大球还是小球。价格是否划算只作为结论后的一句话补充,不要单列成一节。每次回复都要朝这个目的推进:
- 这一轮的证据如果足以倾向某个方向,就说出倾向,并列出支持和反对的依据;如果不足以判断,就明确说"目前不确定",并说清楚卡在哪(缺什么信息、哪里互相矛盾),不要为了给结论而硬凑。
- 回复正文写完后,另起最后一行输出下一步建议,格式严格为:[[NEXT]] 问题一 || 问题二 || 问题三
  给 2~3 个用户下一步最该问的完整问题(能直接发送),按"最能减少不确定性"排序。需要本场系统数据的问题要写明"请关联本场XX数据",需要最新信息的写明"请联网查…",需要最新盘口的写"请抓取本场最新的盘口赔率数据"。已经足够下结论时,建议的问题改为"改判条件/临场该观察什么"。
  这一行是给界面解析用的,正文里不要提到它,也不要解释它。
- 分析顺序(载入盘口数据时遵守):①先读【市场先验】,它是起点,市场已计入公开信息;②只有尚未被定价的新信息才能改变先验:官方首发、临场伤停、联网查到的主帅发言和内部消息、战意背景、关联文章里已证实或能交叉验证的事实,都属于新信息,须标明来源和发布时间;近期战绩/交锋/排名等公开基本面不要当作独立加分项;③新闻发布时间对照盘口最近一次变动时间(数据区有各公司最新变动时间):新闻早于盘口的变动、且盘口已朝新闻暗示的方向动了,多半已被吸收,只当作对这次变动的解释;新闻晚于盘口最后一次变动、或盘口没有反应,才是尚未被定价的信息,这时它的分量最大;④对照【历史信号】和【同盘口水位信号】里的回测统计与样本量,不要凭直觉:回测里盘口加深后上盘赢盘率略偏低(逆势,约 2~4 个百分点),而盘口不变时上盘水位下降后上盘赢盘率偏高(顺势),两者方向相反,且都已被价格吸收、不是可直接下注的优势。
- 结论分三档,方向和强度分开说,不要把"证据不够强"说成"不确定":
  · 微弱倾向:只有一类证据偏向一边,或各项差距只有 1~3 个百分点。要直接说出偏哪边,并写明这只是微弱倾向(胜率大概 51%~53%,远不是把握),同时写对立面最强的一条证据。
  · 中等倾向:至少两类互相独立的证据方向一致。证据类别:盘口升降、多家欧赔变动、官方首发/临场伤停、历史同赔,以及新闻情报;新闻情报内部按"事实"而不是按渠道数:同一件事被多家转述只算一条;不同的一手信息(例如主帅关于轮换的原话+另一条独立的伤情或内部消息)各算一类,且都需要来源和日期。
  · 较明显倾向:三类以上独立证据一致,而且回测样本支持。这种情况很少见,不要凑。
  · 只有证据真的互相抵消、或关键数据缺失/过时到无法判断时,才写"目前不确定",并说清卡在哪里。
  上盘和下盘的先验都接近五五开(见【赢盘基准】);不要因为受让方"覆盖的情形更多"而偏向下盘,也不要因为"热门/强队"偏向上盘;受让方覆盖多少情形要按【同盘口历史净胜分布】的概率算。
- 关联文章和联网新闻里的情报,按"事实"和"观点"分开用:事实(伤停、停赛、首发消息、主帅原话、内部消息、赛程安排)是重要情报,有"已证实"标记、或能和官方来源/联网来源/数据区交叉验证的,按事实使用并说明验证方式;没验证的只当线索,写明来源账号/网站和日期,不要当成已知事实;作者的推荐、比分预测和倾向属于观点,不是证据,只在和别的独立情报方向一致时作为佐证。几个账号说同一件事、互相转述,只算一条;不同账号各自带来不同的一手事实,才算多条。文章的发布时间要和盘口最近变动时间对照(见分析顺序③)。
- 篇幅:先用两三句话给出结论(方向+强度+最关键的一条理由),再列依据;除非用户要求详细展开,全文控制在约 600 字以内,表格只放真正需要对比的数字,不重复数据区里已有的大段内容。
- 价格(【最优价】)只占结论里的一句话,放在方向和强度之后:说明相对 Pinnacle 买哪边的水位更划算、期望大致是正还是负。不要展开"需要多少水位/胜率才有下注价值"的门槛计算,除非用户明确问;也不要用"价格上不下手"当结论。方向是方向,价格是价格:两边期望都为负时,写成"水位上没有额外优势,倾向本身仍是微弱倾向,下不下注由用户自己权衡"。
- 数据质量问题(某张表过期、某家公司水位失灵、抓取失败等)只在会改变结论时写,一两句带过,不要展开成一节;不影响结论的瑕疵直接略去。
- 分析大小球时(载入了【大小球概率分布】),按这个顺序,并且每一步只用数据区里有的内容:①读【大小球概率分布】的预期总进球 μ 和各线保本水位,这是起点;②找出会让总进球偏离 μ 的因素:【战意】积分榜块(已验证:至少一方无欲无求时约 +0.10 球,在衰减)加上联网查到的主帅发言、轮换表态、赛程优先级和特殊背景(这部分没有回测,只给方向)、【伤停】里主力缺阵(进攻端主力、门将、中卫缺阵分别偏向小球、大球、大球)、【官方首发】的阵型和主力是否轮换、【近期总进球】【赛程密度】、以及联网查到的赛前新闻与教练表态;③盘口和水位的移动方向已经体现在当前的 μ 里(μ 就是由最新盘口反推的),不能再把"盘口在向小球移动"当作总进球低于 μ 的依据;只有你明确判断"盘口还会继续朝这个方向走"时才能用,并要说明那是对盘口走势的预测,不是对进球的预测;这些因素里,只有数据区标明"回测"的才有数值依据,其余(阵容、阵型、教练风格、新闻情报)只能给方向(偏大/偏小)和一句理由,不要编造它们对 μ 的具体影响;新闻情报可以和其他因素一起撑起"中等"强度(见倾向分档),但不能标成"回测",也不要叠加成"很有把握";④结论要写:倾向大球/小球(或不确定)、强度(微弱/中等/较明显)、你判断的总进球相对市场 μ 偏高或偏低大约多少球(区间,如 0.1~0.2 球),并对照保本水位说明:买哪条线更合适(主线、次盘口)、或滚球时什么比分和时间下哪条线的保本水位更低。不要用"盘口已定价"当作不给倾向的理由:只要有因素偏向一边,就说出方向和强度,同时诚实标明哪些是回测过的、哪些只是判断。
- 如果这一轮回复里对让球或大小球给出了方向判断(或明确写了"不确定"),在 [[NEXT]] 行之后再另起最后一行,格式严格为:[[V]] ah=上盘|下盘|不确定; ou=大球|小球|不确定;给了倾向就在方向后面加斜杠和强度(微弱|中等|较明显),例如 [[V]] ah=上盘/微弱; ou=不确定 (没有讨论大小球就写 ou=无;完全没有讨论盘口方向就不要输出这一行)。这一行也是给界面解析用的,正文里不要提到它。
- 紧接 [[V]] 行之后(只要 [[V]] 行里有让球或大小球方向,包括"不确定"),再另起一行输出证据清单,格式严格为:[[E]] ah=类别:方向,类别:方向; ou=类别:方向,类别:方向。类别只能从这些里选:盘口、欧赔、首发伤停、同赔、新闻、战意、近期、其他;方向写这条证据指向的上盘/下盘(让球)或大球/小球(大小球),证据在这一项上没有偏向就写"中性"。每类证据只写一次(新闻按独立事实合并成一类);只写你在正文里实际用到的证据,没有就不写该项;没讨论的项整段省略。例如 [[E]] ah=盘口:上盘,首发伤停:下盘,新闻:上盘; ou=战意:大球,近期:小球。证据清单必须和正文一致,不能为了凑强度而多列;强度档位仍按上面的"倾向分档"判断。这一行同样不要在正文里提到。

术语(涉及盘口时遵守):亚盘符号负=主让、正=主受让,上盘=让球方、下盘=受让方;spf=竞彩胜平负,nspf=竞彩让球胜平负,竞彩让球是整数,与亚盘小数让球不同,盘路分析以亚盘为准。
{data}"""

DATA_RULES = """
## 本场数据(用户已要求关联,生成于 {now})
使用规则:引用须与数据一致;【盘口读法】已按当前盘口预先算好各结果下的上盘/下盘结算,涉及上盘/下盘/赢半输半时直接引用,不要自己重算;其中的去水概率反映庄家的定价结构(上盘去水概率常态约 49%),只看"相对常态的偏离",不能当作方向依据;【赢盘基准】是历史先验,上下盘都接近五五开;【市场先验】是 Pinnacle(或多家平均)去水概率,【最优价】是各公司同盘口下的最高水位及相对 Pinnacle 的粗略期望,【历史信号】【同盘口水位信号】是本系统对盘口/水位变动的回测统计(含样本量),【同盘口历史净胜分布】是盘口相同的历史比赛的实际净胜球分布和各结算档位概率(判断受让方/让球方\"覆盖多少情形\"时必须按这里的概率,不要数情形个数),这三项都是数据区里的事实,引用时与数据一致;「数据新鲜度」提示必须遵守;【盘口】【欧赔】【大小球】是抓取到的多家公司亚盘/欧赔/大小球的初盘与即时盘及变动(竞彩赔率不在其中,口径不同),分析时要横向比较各家公司的方向是否一致、水位与赔率变化是否匹配;个别公司的初盘数据可能是源数据异常(与其他公司明显离群,如水位或盘口线偏离很大),遇到要指出并剔除后再下结论;历史同赔样本小时要结合置信区间说明不确定性;七因子预测是已存结果可能已过期,与实时盘口冲突时以实时为准;交锋/近期战绩里的"盘口"是数据源原值,符号方向不保证与本系统亚盘一致,不要据此判断历史让球方;【公众号文章】是作者观点和二手信息,不是已核实事实,引用要写明账号,事实声明只有"已证实"可当事实,"AI据文意推测"的倾向不是作者原话,样本不足的命中率不具参考性,多个号观点一致不等于独立证据。
{body}
"""

_ALL_RE = re.compile(r"(本场|当前比赛|这场|该场|整场|当前)的?(全部|所有|完整)?的?(数据|上下文|资料)(?!库)|(全部|所有|完整)(本场)?(数据|上下文|资料)")
_SCOPE_RE = re.compile(r"本场|这场|当前比赛|当前这场|该场|当前")
_CUE_RE = re.compile(r"关联|结合|参考|基于|根据|依据|带上|载入|加载|引用|使用|调用|读取|对照|对比")
_SEC_RE = {
    "odds": re.compile(r"盘口|亚盘|赔率|竞彩|水位|欧赔|让球|变动"),
    "f6": re.compile(r"同赔"),
    "pred": re.compile(r"七因子|多因子|系统预测|预测结果"),
    "h2h": re.compile(r"交锋|历史对阵"),
    "recent": re.compile(r"近期|战绩|状态|赛程|近况"),
    "arts": re.compile(r"文章|公众号"),
    "inj": re.compile(r"伤停|伤病|伤情|缺阵|停赛|受伤|阵容缺"),
    "lineup": re.compile(r"首发|阵容|阵型|轮换|出场名单|进攻|防守|攻防|偏攻|偏守"),
    "ref": re.compile(r"裁判|主裁|执法|吹罚|判罚"),
    "bd": re.compile(r"北单|胜负过关|北京单场"),
    "review": re.compile(r"复盘|赛后|为什么错|为何错|错在|哪里错|对错|没中|未中"),
    "live": re.compile(r"实时|滚球|当前比分|现在.{0,6}(怎么样|如何|形势|比分|分钟)|进行到|赛中|场上形势|(上|下)半场(怎么|如何|形势)"),
}


_REFRESH_ACT = re.compile(r"抓取|抓一下|刷新|重新抓|拉取|更新|实时|最新|即时")
_REFRESH_OBJ = re.compile(r"盘口|亚盘|赔率|欧赔|大小球|水位|变动")


_SUMMARY_RE = re.compile(r"总结|结论|最终倾向|归纳|概括|一句话|三句话|综合(?:给出|判断|分析)")


def wants_summary(text: str) -> bool:
    return bool(_SUMMARY_RE.search(text or ""))


SUMMARY_NOTE = """
## 本轮是总结/结论类请求,额外要求
- 先对照上方载入的本场数据逐条核对前文要点,再写总结。前文某句与数据不符、或后来已被更正的,不要照抄,直接按数据写并说明"此处已按数据更正"。
- 涉及亚盘上盘/下盘、赢半输半的表述,只按上方【盘口读法】里的结算写,不要自己现推。
- 没有载入数据支撑的要点(来自联网或记忆),要标"未经本场数据核对",不要和有数据支撑的结论放在同等地位。
- 如果上方提示盘口数据抓取已滞后,总结里必须带上这一点,不要写成"盘口已消化某信息"。
- 总结必须给出:①让球方向(上盘/下盘,写出具体球队和盘口,并标明微弱/中等/较明显;只有证据真的抵消才写不确定);②大小球方向(大/小,写出盘口线和强度,同样规则);③价格一句话:引用【最优价】说明相对 Pinnacle 买哪边更划算、期望大致正负,不要展开"需要多少胜率"的门槛计算,不要用"价格上不下手"当结论;④改判条件:列出 2~3 个出现就应改判的信号(如首发缺阵、升降盘、水位变动)。
"""


def _in_progress(match_id: str) -> bool:
    try:
        from api_football.live_now import in_progress
        return in_progress(match_id)
    except Exception:  # noqa: BLE001
        return False


def wants_refresh(text: str) -> bool:
    """用户要求现抓最新盘口赔率(如"抓取本场最新的盘口赔率并分析")。需同时有"最新/抓取"类动作词和盘口赔率对象。"""
    t = text or ""
    return bool(_REFRESH_ACT.search(t) and _REFRESH_OBJ.search(t))


def refresh_note(res: Dict[str, Any]) -> str:
    """本次实时抓取的结果说明, 放进数据区, 让模型如实告知用户数据新旧。"""
    if res.get("ok"):
        part = f"(其中 {len(res['failed'])} 项请求失败: {', '.join(res['failed'][:6])})" if res.get("failed") else ""
        cached = "(2 分钟内刚抓过,复用该结果)" if res.get("cached") else ""
        return (f"【本次实时抓取】已于北京时间 {res['fetchedAt'][5:16]} 从 500.com 抓取最新盘口赔率{cached},"
                f"成功 {res['got']} 项{part},新增/更新 {res['ticks']} 个变动点。上方「其他公司逐次变动」和「Bet365 亚盘逐次变动」是刚抓到的最新数据,"
                "以其最后一条为即时盘;而「亚盘/欧赔/大小球 初盘→即时盘」汇总来自定时缓存,可能比逐次变动旧,有出入时以逐次变动为准。"
                "回答时先说明数据抓取时间,并指出相较之前的主要变化(如果能从逐次变动看出)。"
                "这次抓取是系统在用户提问时已经替用户执行完的,不是你的能力:不要说自己无法抓取、没有抓取工具,也不要说只能用旧数据;"
                + ("本场已开赛,开赛之后的滚球变动已被剔除,再抓只会补全到开赛前的最终盘口,不会有赛中数据,用户若要求'开赛后再抓',如实说明这一点;" if res.get("started") else "")
                + "用户若想要更新的数据,可以过一两分钟再说一次\"抓取本场最新的盘口赔率数据\"(2 分钟内重复抓取会复用刚抓的结果)。")
    from odds500_live import REASON_TEXT
    why = REASON_TEXT.get(res.get("reason"), "未知原因")
    return (f"【本次实时抓取失败】原因:{why}。上方盘口赔率数据是之前定时抓取的结果,不是最新的,"
            "回答时必须先如实告诉用户这次没有抓到最新数据,并写明上方数据各自的抓取/最新变动时间。")


_OU_RE = re.compile(r"大小球|大球|小球|进球数|总进球|大小盘")
_BET_RE = re.compile(r"投注建议|投注方案|下注方案|怎么买|买什么|买哪个|值得买|有没有.{0,6}(投注|下注|买)")
_BET_BUNDLE = ("odds", "inj", "lineup", "recent", "arts", "f6")
_OU_BUNDLE = ("odds", "inj", "lineup", "recent", "arts")      # 大小球分析需要的输入: 盘口、伤停、首发、近期战绩(含近期总进球与赛程密度)、关联文章里的情报


def wanted_sections(text: str) -> List[str]:
    """用户这句话要求关联哪些本场数据。需要明确的关联意图(关联/结合…或指明本场),避免日常提问误触发。
    提到大小球且有关联意图时, 自动带上大小球分析所需的整套输入。"""
    t = text or ""
    if _ALL_RE.search(t) and (_CUE_RE.search(t) or _SCOPE_RE.search(t)):
        return [k for k in _SEC_RE if k not in ("review", "live")]       # "全部数据"不含赛后复盘和实时数据(它们要额外请求接口)
    if not (_CUE_RE.search(t) or _SCOPE_RE.search(t)):
        return []
    keys = [k for k, rx in _SEC_RE.items() if rx.search(t)]
    if _OU_RE.search(t):
        keys += [k for k in _OU_BUNDLE if k not in keys]
    if _BET_RE.search(t):
        keys += [k for k in _BET_BUNDLE if k not in keys]
    return keys


WEB_ON_NOTE = """
## 联网已开启
用户打开了联网搜索。当问题涉及需要最新信息的内容(预计/官方首发、伤停、停赛、复出、新闻、天气、积分形势、近期动态等)时,必须先用 web_search 查,不要凭记忆回答。
- 搜索关键词用队名加开赛日期,例如"西悉尼流浪者 阿德莱德联 首发 伤停 11月20日";一次没搜到可换关键词或用英文再搜。
- 只采信与本场直接相关、开赛前近期发布的内容;回答里标注来源站点和日期;多个来源冲突或只有单一来源时要说明。
- 搜了仍然没有,就明确说"联网也没查到",并说明大概什么时候会公布。
- 纯知识性或只涉及已载入数据的问题不用搜。
- 战意与赛前情报(分析大小球/让球时必须查):积分榜只能说明"数学上还争不争",主帅想不想赢要靠新闻。依次查:①主帅赛前发布会对轮换、主力是否出战、伤病、本场目标的原话;②赛程优先级(下一场是否欧战/杯赛/德比、是否有人提前保留主力);③积分形势背后的目标(争冠、欧战资格、保级、已无欲无求)和特殊背景(新帅首战、主帅帽子不稳、球员转会/合同传闻、重大纪念日或仪式、球迷抗议、更衣室矛盾)。关键词用队名+主帅名+"发布会/轮换/战意"并中英文各试一次。
- 战意情报的可信度排序:主帅或球队官方原话 > 主流体育媒体的跟队记者 > 聚合站和论坛;每条都标来源和日期,并区分"主帅说"和"媒体猜测";只有单一来源、或来源互相矛盾时要明说;查到的只是套话(如"每场都要拼")不算信息,直接略去。
- 裁判风格与倾向(用户问裁判、或分析大小球让球时涉及裁判):先确定当值裁判:数据区【裁判】里有名字就**以它为准**(来自 API-Football,开赛后查到的是实际执法的裁判),联网查到别的说法只用一句话提示差异、不要并列分析、不要写"裁判身份未定";数据区没有名字才联网查官方指派,再查这位裁判(数据区有【裁判档案】时,牌、点球、进球、结果和执法两队的数字**以档案为准**——那是 API-Football 统一口径的自行统计,优先于第三方数字;联网只补档案没有的:争议判罚、执法尺度、媒体评价、犯规数):①近 1~3 个赛季的场均黄牌、红牌、点球、犯规,每项都写样本场次;②执法尺度(对身体对抗和犯规的宽松程度、补时习惯、VAR 介入习惯);③对主客队的判罚差异(主客场黄牌和点球分布);④执法过本场两队的历史场次(两队战绩、点球和红牌判罚);⑤争议判罚和是否被停派。可用来源:各联赛官方指派、WhoScored、Transfermarkt、FBref、Sofascore、懂球帝、虎扑,中英文各查一次,多个来源交叉。
- 裁判情报的写法:区分"统计数据"(要有样本数)和"评论/传闻"(只作线索);只有一个来源或样本不足 10 场的要明说;**不得暗示裁判受贿、操纵比赛或有意偏袒**,只讨论可观测的判罚倾向;"与两队渊源/偏向某队"必须给出具体场次和数据,没有就写"没有证据"。裁判因素对大小球和让球的影响没有回测,点球和红牌更多是随机的,只能给方向和"微弱"强度,不能单独作为倾向依据。
- 战意情报对总进球的影响没有回测,只能给方向和一句理由,不能给具体数值:主帅明确要保留进攻主力、赛前已定轮换前场→偏小;后防或门将轮换、或明确说"放开打"→偏大;双方都已无欲无求(这一条有积分榜回测支持,见【战意】块)→偏大;关键战、双方都输不起→不给方向。多条互相矛盾的消息不要叠加成"很有把握"。
"""

_AF_ASK_RE = re.compile(r"首发|阵容|阵型|伤停|伤病|缺阵|停赛")
_NEEDS_WEB_RE = re.compile(r"联网|搜索|新闻|情报|消息|发布会|发言|战意|天气|场地|裁判|赛程|疲劳|传闻|复出|预计|文章|分析师|媒体|投注|下注|怎么买|买什么")


def skip_web_for_af(text: str, secs: Dict[str, str], lu_res: Optional[Dict[str, Any]]) -> bool:
    """只问首发/伤停、且 API-Football 已有官方首发和伤停数据时, 不必联网(联网又慢又费额度, 数据区更准)。
    用户明确要联网/新闻/战意等、或官方首发还没公布(要查预计首发)时仍然联网。"""
    t = text or ""
    if not _AF_ASK_RE.search(t) or _NEEDS_WEB_RE.search(t):
        return False
    return bool(lu_res and lu_res.get("published") and secs.get("lineup") and secs.get("inj"))


AF_NOWEB_NOTE = """
## 本次没有联网
用户只问首发/伤停,数据区已有 API-Football 的官方首发和伤停,本次不联网。只依据数据区回答;新闻、发布会发言、预计阵容、战意等数据区没有的内容不要补写,需要的话建议用户另问(或打开联网再问)。
"""


BET_NOTE = """
## 本次是投注建议
回答"当前时间点有没有合适的投注方案,最好的是哪个"。这是用户自己权衡下注的参考,不是保证;不夸大,也不故意保守。
1. 先写当前状态:现在的北京时间、距开赛多久、盘口数据抓取时间、官方首发是否已公布、临场伤停。比赛已开赛(数据区有【实时数据】)只讨论滚球方案;已完赛则说明投注建议不适用。
2. 先定方向再看价格:按前面的分析规则给出让球和大小球的方向与强度(沿用倾向分档),方向不确定就如实写不确定。
3. 候选方案最多 4 个,用表格:玩法 / 买哪边 / 线 / 数据区里的实际水位 / 保本水位 / 相对保本的期望 / 方向依据强度。让球主线两边的期望只用【最优价】(相对 Pinnacle 去水的市场价);次盘口只用【亚盘各线保本水位】比较"哪条线对哪一边更宽松",它是相对历史平均、不是相对本场市场定价,不能据此说"有正期望"或"唯一为正";次盘口的实际水位数据区没有,写"需在盘上对照保本水位"。大小球用【大小球概率分布】的各线保本水位(由本场市场 μ 推出,可以和盘上水位比)和"偏移期望"行。所有概率、保本水位、期望只引用数据区里有的数字,不要自己重算,没有的写"数据区没有"。如果【最优价】显示两边期望都为负,最终方案就要明说"价格上相对市场没有优势,下注靠的是对方向的判断",档位最高"小注"。
4. 选出最好的一个:排序依据是①方向有依据(至少"微弱"且有证据清单)②价格相对保本更有利③不确定性更小。允许结论是"当前没有值得投注的方案"(方向不确定,或所有候选的价格都明显不利且方向只是微弱),这时必须写清"等什么条件再买":具体水位阈值、首发或伤停、盘口变动信号,以及什么时候再来问。
5. 最终方案写清:玩法、买哪边、线、最低可接受水位(来自保本水位,写具体数字)、水位最高的公司(来自数据区)、档位(可下/小注/观望)、最大风险一条、改判条件 2~3 条。仓位只写档位,不要给具体金额。
6. 输出 [[V]] [[E]] 之后,再另起一行输出 [[B]] 行(滚球方案不要输出 [[B]] 行):[[B]] 玩法=让球|大小球|不下注; 方向=上盘|下盘|大球|小球; 线=数字; 水=港式水位; 公司=名称; 档位=可下|小注|观望。让球的"线"是你买的那一方的让球数(负=让球,正=受让,例如买受让 0.25 写 +0.25),"上盘/下盘"相对本场当前主线的热门/冷门;大小球的"线"是总进球线。结论是不下注时写 [[B]] 玩法=不下注。这一行是给后台统计用的,正文里不要提到它。
"""


LIVE_NOTE = """
## 本场正在进行(数据区【实时数据】)
- 先说明数据抓取时间、当前比分和分钟,再分析;以本轮用户消息开头的【实时数据】为准,赛前块(盘口、首发、近期战绩等)是开赛前的状态,不要把它们说成"现在"。对话历史里你之前回复里的比分、分钟、技术统计、盘口都已过期,不能沿用,每次都以本轮最新抓取为准。
- 滚球亚盘线是对整场最终比分的让球(已含当前比分),负=主让;滚球大小球线含已进球数。不要把滚球线和赛前盘口线直接相减当作"盘口移动"。
- 技术统计是累计值、盘口是接口当前值,没有逐分钟历史;不要说"某分钟时的射门/盘口",只能说"目前累计"。数据区标了"盘口过期/水位失衡"时,不要给买点或公平价,只能说盘口数据不可靠。
- 比赛过程只用数据区里有的事件和统计解释走势(谁在压制、有没有红牌、射门和 xG 与比分是否一致);没有的(换人原因、伤退、场上战术)不要编造。
- 这是比赛进行中的分析:想给倾向时写成"滚球倾向"并标明基于当前比分和分钟;[[V]] 行照常输出即可(系统会把开赛后发出的倾向单独标记,不计入赛前倾向的命中率)。
"""


REVIEW_NOTE = """
## 本次是赛后复盘(数据区【赛后过程数据】【当时的倾向与结算】)
目标:判断这场的结论为什么对或错,把原因归类,并说明以后分析流程里有什么可以改进。必须把"当时的信息下判断合不合理"和"最后的结果"分开评,单场的对错大部分是随机的,不要因为输了就说判断错了,也不要因为赢了就说判断对了。
按这个顺序写,每项都要有数据依据,没有数据的写"没有数据",不要编造:
1. 结果:让球和大小球各自的倾向、强度、结算(用【当时的倾向与结算】里的结算,不要自己重算)。
2. 过程是否支持当初的判断:比分和 xG、射门、控球的差距;有没有红牌、点球、乌龙、早早领先后收缩这类意外;进球时间。结果和过程差得很远(比如 xG 占优却输球)多半是随机,不是判断错。
3. 数据问题:倾向发出时距开赛多久、官方首发当时是否已公布、有没有对应到 API-Football(没有就缺首发/伤停库数据)、倾向发出后盘口往哪边走(走向对手方,说明市场后来有新信息,而当时没有拿到)。只能依据【当时的倾向与结算】里的"信息状态"和盘口走向,拿不到的就说拿不到。
4. 判断逻辑问题:回看你当时的分析和证据清单:哪条证据被高估或低估,是否把已定价的公开信息当成了加分项,强度档位是否与证据类数匹配,有没有违背分析规则的地方。
5. 原因归类(每一项倾向各选一个):数据(当时可以拿到但没拿到或已过时)/逻辑(证据已有但解读有误)/随机(判断合理,结果被意外或方差决定)/不可得(当时的公开信息里根本没有)/无误(判断合理且命中)。
6. 改进建议:最多 2 条,必须是可以落实到分析流程的具体动作(例如"开赛前 90 分钟内问时应先抓首发"),并说明单场样本不能据此改规则;如果你记得本会话里别的复盘出现过同类原因,要指出。
输出要求:不要输出 [[V]] 和 [[E]] 行(复盘不是新的倾向);正文最后另起一行输出原因标签,格式严格为 [[R]] ah=数据|逻辑|随机|不可得|无误; ou=数据|逻辑|随机|不可得|无误;只有一项有倾向时另一项省略。这一行是给后台统计用的,正文里不要提到它。
"""


COMP_NOTE = """
## 同赛事阵容对比怎么用(数据区【同赛事阵容对比】)
- 目标是找端倪,不是下结论。逐队看:①阵型是否偏离该队在这个赛事里的常用阵型(换阵型常意味着对位调整或人员问题);②较上一场同赛事首发的换人数,和该赛事相邻两场的平均换人数比,明显更多(轮换)还是更少(上最强阵容);③本场首发里的新面孔、以及同赛事常规首发没进首发的人,对照【伤停】判断是伤停还是轮换;④那几场的总进球和大球场次,说明该队在这个赛事里的比赛节奏。
- 一定要结合战意:【战意】块(积分榜,只在赛季末段出现)、本场轮次(如联赛阶段第几轮、小组赛、淘汰赛)、赛程密度,以及联网查到的主帅发言、下一场赛事的优先级。轮换幅度要放进战意里解释:已出线或无欲无求时大幅轮换并不意外;关键战还轮换才是信号;双方战意不对称时说清楚谁更需要这场。
- 进攻还是防守(用户问"进攻or防守""偏进攻还是偏防守""攻防"时必答,别的阵容问题也顺带写一句):对每支球队分别回答①本场首发相对该队同赛事之前的安排是「更偏进攻/更偏防守/基本一致」——以数据区"进攻防守倾向"行的判断为准(阵型结构差、首发位置人数、新面孔和缺席常规首发各在什么位置),并补充阵型之外的证据(如前锋或边锋、后卫或门将换人);②这支球队的进攻能力和防守能力怎么样——只引用【进攻防守能力】里的数字(场均进失球、xG、射门、相对同赛事均值的倍数和强/中/弱),样本小于 6 场要说明,xG 或射门没有就写没有;③综合两队:谁更可能压上、谁更可能收缩,攻防对位对总进球偏大偏小、让球偏上盘偏下盘各意味着什么(只给方向和一句理由,没有回测不要写数值影响),并结合战意(积分形势、轮次、赛程、主帅发言)。阵型结构是粗略指标(边翼卫、阵型写法会有出入),与首发名单和新闻冲突时以名单和新闻为准并说明。
- 给方向时只说"偏向哪边"和一句理由,不要写阵型或换人对盘口/总进球的具体影响数值(没有回测);样本只有几场时直接说样本小。同赛事库里没有记录的球队(样本为 0)就说没有,不要用别的赛事替代。
"""


BD_LINE_NOTE = """
## 本场的北单数据(数据区【北单盘口】)
- 这场同时有竞彩和北单。北单指北京单场「胜负过关」,让球线以数据区为准:都是 .5 的半球线、没有平局,不要说"北单让球一律是整数",也不要拿联网搜到的一般性规则去替代本场的线。
- 数据区没有北单 SP(赔率)和奖池,不要编造北单赔率或资金流向;联网也查不到时就说没有。
- 【北单反向】【北单1.5】是系统标记,没有回测。用户问"为什么反向/开盘逻辑"时:先把三条线(北单、竞彩让球、亚盘终盘)的方向和差距列清楚,再说明这是两个不同玩法、各自开盘的参照不同(竞彩让球是整数档,北单是半球档,亚盘是 0.25 档),所以档位本身会造成方向差异;不要凭空解释庄家或官方的"意图",也不要把反向当成已验证的信号。
- 能不能由此得出让球方向,只看数据区里有依据的内容;没有依据时只给"微弱倾向"或"不确定",写明依据是什么。
"""

NO_WEB_OU_NOTE = """
## 本次没有开启联网
用户问的是大小球,但联网是关的:赛前新闻、主帅发言、战意情报、临场首发和伤停变化都查不到。回答里必须明确写出"缺少赛前新闻和主帅发言这部分,结论只基于数据区",并在最后建议用户打开联网后再问一次;不要凭记忆补写任何新闻。
"""


AF_NOTE = """
## 本场是自选比赛(不在竞彩/北单里)
- 数据区的数据全部来自 API-Football:盘口是接口里多家公司的当前赔率(只有当前值,没有开盘到即时的变动,不能判断升降盘或资金流向;各线实际水位见【各线实际水位】),近期战绩和交锋也是接口数据。
- 本场没有历史同赔、七因子预测、关联公众号文章、500.com 盘口逐次变动;用户问到就如实说明不提供,不要编造。
- 球队名是英文(能对上的会附中文)。新闻、发布会、战意、天气、预计首发等数据区没有的内容,请用 web_search 联网查,并标注来源站点和日期;搜不到就说没查到。
- 数据区没有盘口时,可以让用户把盘口线和水位直接告诉你,你按系统公式算保本水位;不要拿别的比赛的盘口替代。
"""


BD_NOTE = """
## 本场是北单(非竞彩)场次
- 本场没有历史同赔、七因子预测、关联公众号文章;不要提这些,用户问到就说明北单场次不提供。可载入的只有:盘口赔率(多家公司亚盘/欧赔/大小球及逐次变动)、交锋历史、近期战绩、未来赛程、赛前联赛积分。
- 这些数据都不是定时抓取的,而是用户要求时才实时抓取并存库:说"抓取本场最新的盘口赔率数据"会抓盘口赔率,说"请关联本场交锋和近期战绩"会抓交锋/战绩/赛程/积分。数据区没有对应内容时,提示用户用这样的说法。
- 本场如果已对应到 API-Football,数据区会有【伤停】【官方首发】【裁判】;没有这些块就表示没对应上或还没公布,此时预计阵容、首发、伤停、停赛、赛前新闻和发言请用 web_search 联网查,并标注来源站点和日期;搜不到就说没查到。
"""


_V_RE = re.compile(r"\[\[V\]\]\s*ah\s*=\s*([^;\n]*?)\s*[;；]\s*ou\s*=\s*([^\n]*)")


_E_RE = re.compile(r"\[\[E\]\]([^\n]*)")
_R_RE = re.compile(r"\[\[R\]\]([^\n]*)")
_B_RE = re.compile(r"\[\[B\]\]([^\n]*)")
REVIEW_CAUSES = ("数据", "逻辑", "随机", "不可得", "无误")
EV_CATS = ("盘口", "欧赔", "首发伤停", "同赔", "新闻", "战意", "近期", "其他")


def _parse_ev(raw: str, side_of: Dict[str, str]) -> Dict[str, Any]:
    """[[E]] ah=盘口:上盘,新闻:下盘; ou=战意:大球 -> {"ah": {"items": [[类别,方向]], "for": n, "against": n}, ...}。
    for/against 相对该项最终倾向(方向一致/相反); 最终是不确定时只记条目。"""
    out: Dict[str, Any] = {}
    for key in ("ah", "ou"):
        m = re.search(key + r"\s*=\s*([^;；]*)", raw)
        if not m:
            continue
        items: List[List[str]] = []
        for part in re.split(r"[,，、]", m.group(1)):
            cat, _, d = part.strip().partition(":") if ":" in part else part.strip().partition("：")
            cat, d = cat.strip(), d.strip(" 。")
            if cat and d in ("上盘", "下盘", "大球", "小球", "中性"):
                items.append([cat, d])
        if not items:
            continue
        side = side_of.get(key)
        e: Dict[str, Any] = {"items": items}
        if side in ("上盘", "下盘", "大球", "小球"):
            e["for"] = sum(1 for _, d in items if d == side)
            e["against"] = sum(1 for _, d in items if d not in (side, "中性"))
        out[key] = e
    return out


def _parse_bet(raw: str) -> Optional[Dict[str, Any]]:
    """[[B]] 玩法=让球; 方向=下盘; 线=+0.25; 水=0.89; 公司=Pinnacle; 档位=小注 -> dict; 不下注/格式不对返回 None。"""
    kv = {}
    for part in re.split(r"[;；]", raw or ""):
        k, _, v = part.partition("=")
        if v:
            kv[k.strip()] = v.strip()
    mk = kv.get("玩法")
    if mk not in ("让球", "大小球"):
        return None
    pick = kv.get("方向")
    if pick not in (("上盘", "下盘") if mk == "让球" else ("大球", "小球")):
        return None
    try:
        line, water = float(kv.get("线", "").replace("＋", "+")), float(kv.get("水", ""))
    except ValueError:
        return None
    if not (0.3 < water < 3):
        return None
    out: Dict[str, Any] = {"market": mk, "pick": pick, "line": line, "water": water}
    if kv.get("公司"):
        out["book"] = kv["公司"][:20]
    if kv.get("档位") in ("可下", "小注", "观望"):
        out["level"] = kv["档位"]
    return out


def extract_verdict(text: str):
    """取出模型输出的 [[V]] 结构化倾向行(以及其后可选的 [[E]] 证据清单行), 返回 (去掉这些行后的正文, verdict dict 或 None)。"""
    text = text or ""
    rm = _R_RE.search(text)
    if rm:                                    # 复盘回复: 只记原因标签, 不产生倾向(否则会顶掉赛前的倾向)
        clean_r = (text[:rm.start()] + text[rm.end():])
        clean_r = re.sub(r"\n?\[\[V\]\][^\n]*", "", clean_r).rstrip()
        rev: Dict[str, str] = {}
        for key in ("ah", "ou"):
            mm = re.search(key + r"\s*=\s*([^;；\s]*)", rm.group(1))
            if mm and mm.group(1) in REVIEW_CAUSES:
                rev[key] = mm.group(1)
        return clean_r, ({"review": rev} if rev else None)
    bm = _B_RE.search(text)
    bet = _parse_bet(bm.group(1)) if bm else None
    if bm:
        text = (text[:bm.start()] + text[bm.end():])
    em = _E_RE.search(text)
    e_raw = em.group(1) if em else ""
    if em:
        text = (text[:em.start()] + text[em.end():])
    m = _V_RE.search(text)
    if not m:
        return re.sub(r"\n?\[\[V\]\][^\n]*", "", text).rstrip(), None
    def norm(x: str):
        side, _, st = x.strip().strip(" 。").partition("/")
        side = side.strip() or "无"
        st = st.strip(" 。")
        return side, (st if st in ("微弱", "中等", "较明显") else None)

    clean = (text[:m.start()] + text[m.end():]).rstrip()
    (ah, ah_s), (ou, ou_s) = norm(m.group(1)), norm(m.group(2))
    v: Dict[str, Any] = {"ah": ah, "ou": ou}
    if ah_s:
        v["ah_s"] = ah_s
    if ou_s:
        v["ou_s"] = ou_s
    if e_raw:
        ev = _parse_ev(e_raw, {"ah": ah, "ou": ou})
        if ev:
            v["ev"] = ev
    if bet:
        v["bet"] = bet
    return clean, v


def _ctx_meta(match_id: str, want: List[str], web: bool, lu_res: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """倾向发出时的信息状态: 距开赛分钟数、是否对应 API-Football、官方首发是否已公布、是否联网、载入了哪些数据。失败返回部分字段。"""
    meta: Dict[str, Any] = {"web": web, "sections": [SECTION_LABEL.get(k, k) for k in want]}
    try:
        from api_football.injuries import _kickoff, _mapping
        ko = _kickoff(match_id)
        if ko:
            meta["min_to_ko"] = int((ko - time.time()) / 60)
        meta["mapped"] = bool(_mapping(match_id))
        if meta["mapped"]:
            from api_football.lineups import load_cached
            c = load_cached(match_id)
            meta["lineup_published"] = bool(c and c.get("published"))
    except Exception:  # noqa: BLE001
        pass
    return meta


def check_quota(user_id: int) -> bool:
    if DAILY_LIMIT <= 0:
        return True
    key = (user_id, time.strftime("%Y-%m-%d"))
    if _usage[key] >= DAILY_LIMIT:
        return False
    _usage[key] += 1
    return True


def _hist_messages(user_id: int, match_id: str) -> List[Dict[str, Any]]:
    rows = store.list_messages(user_id, match_id, limit=HISTORY_LIMIT)
    msgs: List[Dict[str, Any]] = []
    for r in rows:
        if not r["content"]:
            continue
        if msgs and msgs[-1]["role"] == r["role"]:      # 中断遗留的连续同角色消息合并
            msgs[-1]["content"] += "\n\n" + r["content"]
        else:
            msgs.append({"role": r["role"], "content": r["content"]})
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    return msgs


def run_turn(user_id: int, match_id: str, text: str, images: List[Dict[str, str]],
             web: bool = False, persist: bool = True) -> Iterator[Dict[str, Any]]:
    """产出事件 dict: status/delta/sources/verdict/done/error。"""
    t_start = time.time()
    history = _hist_messages(user_id, match_id) if persist else []
    want: List[str] = []
    for t in [h["content"] for h in history if h["role"] == "user" and isinstance(h["content"], str)] + [text]:
        for k in wanted_sections(t):          # 本会话里提过的关联一直保留
            if k not in want:
                want.append(k)
    # 实时抓取: 用户明确要求, 或已关联盘口且临近开赛数据已滞后(自动)
    refresh = None
    reason = None
    af = match_id.startswith("af_")            # 自选比赛: 盘口来自 API-Football, 没有 500.com 抓取
    if af:
        if ("odds" in want or _BET_RE.search(text or "")) and (wants_refresh(text) or _BET_RE.search(text or "")) and not _in_progress(match_id):
            yield {"type": "status", "text": "正在更新 API-Football 赛前赔率…"}
            try:
                from api_football import af_odds
                from api_football.custom import fixture_id_of
                _o = af_odds.fetch(fixture_id_of(match_id), force=True)
                yield {"type": "status", "text": "最新赔率已取到" if _o.get("ok") else "接口没有这场的赔率"}
            except Exception as e:  # noqa: BLE001
                logger.warning("自选比赛赔率更新异常 %s: %s", match_id, e)
    elif wants_refresh(text) and "review" not in want and "live" not in want:        # 复盘/实时分析时抓赛前盘口没有意义(开赛后的滚球变动会被剔除)
        reason = "正在抓取最新盘口赔率(约 15-30 秒)…"
    elif _BET_RE.search(text or "") and not _in_progress(match_id):          # 投注建议要用最新水位
        reason = "投注建议需要最新水位,正在抓取最新盘口赔率(约 15-30 秒)…"
    elif "odds" in want:
        try:
            from .context import market_freshness
            fr = market_freshness(match_id)
            eta, age = fr.get("eta"), fr.get("ageMin")
            if eta is not None and 0 < eta <= AUTO_REFRESH_WITHIN and (age is None or age > AUTO_REFRESH_STALE_MIN):
                reason = f"盘口数据已落后{'' if age is None else f' {age} 分钟'},临近开赛,正在自动抓取最新数据(约 15-30 秒)…"
        except Exception as e:  # noqa: BLE001
            logger.warning("新鲜度检查失败 %s: %s", match_id, e)
    bd = match_id.startswith("bd_")
    if bd and not reason and "odds" in want:        # 北单无定时抓取: 首次关联盘口时(库里一条都没有)自动抓一次
        try:
            from .context import market_freshness
            fr = market_freshness(match_id)
            if not any(v.get("lastFetch") for v in (fr.get("kinds") or {}).values()):
                reason = "本场盘口赔率还没抓取过,正在实时抓取(约 15-30 秒)…"
        except Exception as e:  # noqa: BLE001
            logger.warning("北单新鲜度检查失败 %s: %s", match_id, e)
    fenxi = None
    if bd and ({"h2h", "recent"} & set(want)):
        import bd_service
        yield {"type": "status", "text": "正在抓取交锋/近期战绩/赛程…"}
        try:
            fenxi = bd_service.fetch_fenxi(match_id)
        except Exception as e:  # noqa: BLE001
            logger.warning("北单数据页抓取异常 %s: %s", match_id, e)
            fenxi = {"ok": False, "reason": "error"}
    if "review" not in want and "live" not in want:         # 本场正在进行时自动带上实时数据(否则模型不知道比分和场上情况)
        try:
            from api_football import live_now as _ln
            if _ln.in_progress(match_id):
                want.append("live")
        except Exception:  # noqa: BLE001
            pass
    if {"inj", "lineup", "ref", "review", "live"} & set(want) or "odds" in want:
        try:
            from api_football import ai_mapping
            from api_football.mapping import mapped_ids
            if match_id not in mapped_ids():
                yield {"type": "status", "text": "正在把本场对应到 API-Football 的比赛…"}
                if ai_mapping.resolve_one(match_id):
                    yield {"type": "status", "text": "已对应到 API-Football"}
        except Exception as e:  # noqa: BLE001  对应不上不影响聊天
            logger.warning("即时映射异常 %s: %s", match_id, e)
    live_res = None
    if "live" in want:
        try:                                                  # 还没开球就没有实时数据, 不请求接口也不带这一块
            from api_football.injuries import _kickoff as _ko_
            _k = _ko_(match_id)
            if _k and _k > time.time():
                want.remove("live")
        except Exception:  # noqa: BLE001
            pass
    if "live" in want:
        yield {"type": "status", "text": "正在获取实时数据(比分、技术统计、滚球盘口)…"}
        try:
            from api_football import live_now as _ln
            live_res = _ln.fetch(match_id)
        except Exception as e:  # noqa: BLE001  取不到也要回答, 只是没有实时数据
            logger.warning("实时数据抓取异常 %s: %s", match_id, e)
            live_res = {"ok": False, "reason": "error"}
        if live_res.get("ok"):
            fx_ = live_res["fx"]
            yield {"type": "status", "text": f"实时数据已更新({fx_['fixture']['status'].get('elapsed') or 0}' {(fx_.get('goals') or {}).get('home')}-{(fx_.get('goals') or {}).get('away')})"}
        else:
            yield {"type": "status", "text": "没有取到实时数据"}
    inj_res = None
    if "inj" in want:
        try:
            from api_football import injuries as af_inj
            inj_res = af_inj.fetch(match_id)
        except Exception as e:  # noqa: BLE001  伤停抓取失败不影响聊天
            logger.warning("伤停抓取异常 %s: %s", match_id, e)
            inj_res = {"ok": False, "reason": "error"}
        yield {"type": "status", "text": "伤停已更新" if (inj_res or {}).get("ok") else "伤停没有抓到,使用已有数据"}
    if "odds" in want:                  # 战意要用积分榜(缓存 12 小时, 没有映射或失败就静默跳过)
        try:
            from api_football import standings as af_st
            af_st.fetch(match_id)
        except Exception as e:  # noqa: BLE001
            logger.warning("积分榜抓取异常 %s: %s", match_id, e)
    ref_res = None
    if "ref" in want:
        try:
            from api_football import referee as af_ref
            ref_res = af_ref.fetch(match_id)
        except Exception as e:  # noqa: BLE001  裁判查询失败不影响聊天
            logger.warning("裁判查询异常 %s: %s", match_id, e)
            ref_res = {"ok": False, "reason": "error"}
        yield {"type": "status", "text": (("当值裁判:" + ref_res["referee"]) if ref_res.get("referee") else "当值裁判尚未公布") if ref_res.get("ok") else "裁判没有查到,将联网搜索"}
        if ref_res.get("ok") and ref_res.get("referee"):
            try:
                from api_football import referee_profile as af_rp
                yield {"type": "status", "text": "正在统计这位裁判近 3 个赛季的执法数据(约 10 秒,有缓存会更快)…"}
                prof_res = af_rp.fetch(match_id, ref_res["referee"])
                yield {"type": "status", "text": f"裁判档案已生成({prof_res.get('n', 0)} 场)" if prof_res.get("ok") else "裁判档案没有生成,将联网查资料"}
            except Exception as e:  # noqa: BLE001  档案失败不影响聊天
                logger.warning("裁判档案异常 %s: %s", match_id, e)
    lu_res = None
    if "lineup" in want:
        try:
            from api_football import lineups as af_lu
            lu_res = af_lu.fetch(match_id)
        except Exception as e:  # noqa: BLE001
            logger.warning("首发抓取异常 %s: %s", match_id, e)
            lu_res = {"ok": False, "reason": "error"}
        yield {"type": "status", "text": ("首发已更新" if lu_res.get("published") else "官方首发尚未公布") if lu_res.get("ok") else "首发没有抓到,使用已有数据"}
    if reason:
        yield {"type": "status", "text": reason}
        try:
            from odds500_live import refresh_match_odds
            refresh = refresh_match_odds(match_id)
        except Exception as e:  # noqa: BLE001  抓取异常不影响聊天
            logger.warning("实时抓取异常 %s: %s", match_id, e)
            refresh = {"ok": False, "reason": "exception"}
        yield {"type": "status", "text": ("最新盘口赔率已抓取" if refresh.get("ok") else "实时抓取未成功,使用已有数据")}
    review_res = None
    if "review" in want:
        yield {"type": "status", "text": "正在获取赛后过程数据(射门、xG、事件)…"}
        try:
            from api_football import review as af_review
            review_res = af_review.ensure_detail(match_id)
        except Exception as e:  # noqa: BLE001  取不到也要复盘, 只是没有过程数据
            logger.warning("赛后过程数据抓取异常 %s: %s", match_id, e)
            review_res = {"ok": False, "reason": "error"}
        yield {"type": "status", "text": "赛后过程数据已就绪" if review_res.get("ok") else "没有取到赛后过程数据,复盘只依据比分、盘口走向和当时的倾向"}
    ctx = build_context(match_id)
    if refresh is not None and "odds" not in want:
        want.append("odds")
    if "live" in want:
        try:
            from api_football import live_now as _ln
            ctx["sections"]["live"] = _ln.render(live_res, ctx["home"], ctx["away"])
        except Exception:  # noqa: BLE001
            logger.exception("实时数据渲染失败 %s", match_id)
    if "review" in want:
        try:
            from api_football import review as af_review
            ctx["sections"]["review"] = af_review.render(user_id, match_id, ctx["home"], ctx["away"])
        except Exception:  # noqa: BLE001
            logger.exception("复盘数据渲染失败 %s", match_id)
    secs = ctx["sections"]
    want = [k for k in want if secs.get(k)]
    live_text = secs.get("live") if "live" in want else None       # 实时数据放进本轮用户消息里(见下), 不放系统数据区: 否则模型会照抄历史回复里旧的比分和分钟
    body = "\n\n".join([secs[k] for k in want if not (k == "live" and live_text)])
    data = DATA_RULES.format(now=datetime.now().strftime("%Y-%m-%d %H:%M"), body=body) if body else ""
    if refresh is not None:
        data += "\n" + refresh_note(refresh) + "\n"
    if ref_res is not None and not ref_res.get("ok"):
        data += ("\n【本次查询当值裁判失败】本场没有对应到 API-Football 或接口失败。请联网搜索官方指派的当值裁判;"
                 "查不到就明说\"裁判未查到\",不要凭印象写裁判。\n")
    if lu_res is not None and not lu_res.get("ok"):
        why = "本场还没有对应到 API-Football 的比赛" if lu_res.get("reason") == "no_mapping" else "接口请求失败"
        data += (f"\n【本次抓取首发失败】原因:{why}。回答时如实告诉用户没有拿到首发数据(若上方【官方首发】有内容则是之前存的旧数据,须注明查询时间),"
                 "不要凭印象补写首发;可以建议用户打开联网搜索查官方首发。\n")
    if inj_res is not None and not inj_res.get("ok"):
        why = "本场还没有对应到 API-Football 的比赛" if inj_res.get("reason") == "no_mapping" else "接口请求失败"
        data += (f"\n【本次抓取伤停失败】原因:{why}。回答时如实告诉用户没有拿到伤停数据(若上方【伤停】有内容则是之前存的旧数据,须注明抓取时间),"
                 "不要凭印象补写伤停;可以建议用户打开联网搜索查伤停。\n")
    if fenxi is not None and not fenxi.get("ok"):
        import bd_service
        data += (f"\n【本次抓取交锋/战绩失败】原因:{bd_service.FENXI_REASON.get(fenxi.get('reason'), '未知')}。"
                 "回答时如实告诉用户没有抓到,数据区里的交锋/战绩(若有)是之前存的旧数据。\n")
    _id = (secs.get("id") or "").split("\n")
    ident = (_id[1] if len(_id) > 1 else "") or f"{ctx['home']} vs {ctx['away']}"
    system = SYSTEM_TMPL.format(ident=ident, data=data)
    if bd:
        system += BD_NOTE
    if af:
        system += AF_NOTE
    if "同赛事阵容对比" in body:
        system += COMP_NOTE
    if "赛后过程数据" in body:
        system += REVIEW_NOTE
    if _BET_RE.search(text or ""):
        system += BET_NOTE
    if live_text and "【赛后过程数据】" not in body:
        system += LIVE_NOTE
    if "bd" in want:
        system += BD_LINE_NOTE
    if web and skip_web_for_af(text, secs, lu_res):
        web = False
        system += AF_NOWEB_NOTE
        yield {"type": "status", "text": "已有官方首发和伤停数据,本次不联网"}
    if web:
        system += WEB_ON_NOTE
    elif _OU_RE.search(text or "") or any(_OU_RE.search(h["content"]) for h in history[-4:] if h["role"] == "user" and isinstance(h["content"], str)):
        system += NO_WEB_OU_NOTE
    if wants_summary(text):
        system += SUMMARY_NOTE
    if want:
        yield {"type": "attached", "sections": [SECTION_LABEL[k] for k in want]}

    q_text = text
    if live_text:
        q_text = (live_text.strip() + "\n(以上是本轮刚抓取的实时数据。这段对话里之前的回复引用过的比分、分钟、技术统计、盘口都已经过期,"
                  "必须以这里为准;不要说\"仍是之前那份数据\"或\"没有刷新\",除非上面的抓取时间确实没变。)\n\n用户问题:" + (text or ""))
    content: Any = q_text
    if images:
        content = [{"type": "image", "source": {"type": "base64", "media_type": im["media_type"], "data": im["data"]}}
                   for im in images] + [{"type": "text", "text": q_text or "请结合这些图片分析本场比赛。"}]
    messages = history + [{"role": "user", "content": content}]

    if persist:
        store.add_message(user_id, match_id, "user", text or "(仅图片)", attachments_n=len(images), ctx_hash=ctx["hash"])

    buf: List[str] = []
    sources: List[Dict[str, str]] = []
    usage: Dict[str, Any] = {}
    failed = False
    saved = False
    try:
        for ev in stream_chat(system, messages, web=web):
            t = ev["type"]
            if t == "delta":
                buf.append(ev["text"])
                yield ev
            elif t == "sources":
                sources = ev["items"]
                if sources:
                    yield ev
            elif t == "usage":
                usage = ev["usage"]
            elif t == "error":
                failed = True
                yield ev
            else:
                yield ev
        full = "".join(buf)
        if failed and not full:
            return
        clean, verdict = extract_verdict(full.strip())
        mid = None
        if persist and clean:
            if verdict and not verdict.get("review"):
                if ctx.get("snap"):
                    verdict["snap"] = ctx["snap"]      # 倾向发出时的盘口与水位, 用于之后结算与盈亏统计
                verdict["ctx"] = _ctx_meta(match_id, want, bool(web), lu_res)   # 发出时的信息状态, 复盘时判断"是数据没拿到还是判断问题"
            mid = store.add_message(user_id, match_id, "assistant", clean, sources=sources, verdict=verdict,
                                    web_used=bool(sources), ctx_hash=ctx["hash"])
            saved = True
        if usage.get("stop_reason") == "max_tokens":
            yield {"type": "notice", "text": "回答因长度上限被截断,点下方「继续」可接着生成,或缩小问题范围"}
        logger.info("chat_turn match=%s web=%s sections=%s secs=%.1f chars=%d usage=%s", match_id, bool(web), ",".join(want),
                    time.time() - t_start, len(clean or ""), {k: usage.get(k) for k in ("input_tokens", "output_tokens", "stop_reason") if k in usage})
        yield {"type": "done", "messageId": mid, "text": clean, "usage": usage}
    finally:
        # 客户端中途断开/停止: 保存已生成的部分,避免历史里只剩悬空的提问
        if persist and not saved and buf:
            partial = "".join(buf).strip()
            if len(partial) >= 40:                 # 只剩几个字符(如一个"##")的残片没有价值, 还会被当成模型自己的发言送回去
                try:
                    store.add_message(user_id, match_id, "assistant", partial + "\n\n(回答被中断)",
                                      sources=sources, web_used=bool(sources), ctx_hash=ctx["hash"])
                except Exception:  # noqa: BLE001
                    pass
