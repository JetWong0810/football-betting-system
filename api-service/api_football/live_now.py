"""聊天里按需抓取比赛实时数据: 一场 2 个请求(/fixtures?ids= 取比分/分钟/事件/技术统计, /odds/live?fixture= 取滚球亚盘与大小球)。

- 只在用户问到实时/滚球、或本场正在进行时才抓; 20 秒内重复提问复用上一次结果。
- 抓到的结果同时写进 af_live_snapshots / af_live_events(与后台每分钟记录同一张表, 去重), 只会让记录更多。
- 文字块只依据这次抓到的数据生成, 并写明抓取时间和盘口更新时间; 盘口过期或明显失衡时直接标出, 不让模型据此算公平价。
亚盘线口径: 接口给的是对整场最终比分的让球(已含当前比分), 负=主让, 与系统标准一致。
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database import get_db

from .client import AfClient
from .live import DONE, parse_odds, parse_stats, save_one

logger = logging.getLogger(__name__)

CACHE_TTL = 20
ODDS_STALE_SEC = 180
IMBALANCE_RATIO = 1.35          # 亚盘主线两边水位之比超过它, 说明盘口没刷新或选线有问题(正常主线在 1.0~1.3 之间)
POST_SEC = 3 * 3600 + 15 * 60
_BJ = timezone(timedelta(hours=8))
_CACHE: Dict[str, Dict[str, Any]] = {}
STATUS_ZH = {"1H": "上半场", "HT": "半场休息", "2H": "下半场", "ET": "加时赛", "BT": "加时赛间歇", "P": "点球大战", "SUSP": "比赛中断",
             "INT": "比赛暂停", "LIVE": "进行中", "NS": "尚未开赛", "TBD": "时间待定", "FT": "已完赛", "AET": "加时后完赛", "PEN": "点球大战后完赛",
             "PST": "已推迟", "CANC": "已取消", "ABD": "已中止"}


def in_progress(match_id: str, now: Optional[float] = None) -> bool:
    """已开球、且没超过开球后 3 小时 15 分钟(含加时/点球)。只看开球时间, 不请求接口。"""
    from .injuries import _kickoff
    ko = _kickoff(match_id)
    now = now or time.time()
    return bool(ko and ko <= now <= ko + POST_SEC)


def fetch(match_id: str, force: bool = False) -> Dict[str, Any]:
    """返回 {ok, cached, fetchedAt, fx, odds} 或 {ok: False, reason}。"""
    from .injuries import _mapping
    hit = _CACHE.get(match_id)
    if hit and not force and time.time() - hit["fetchedAt"] < CACHE_TTL:
        return dict(hit, cached=True)
    mp = _mapping(match_id)
    if not mp:
        return {"ok": False, "reason": "no_mapping"}
    fid = int(mp["af_fixture_id"])
    c = AfClient()
    try:
        resp = c.get("/fixtures", {"ids": str(fid)}).get("response", [])
        if not resp:
            return {"ok": False, "reason": "no_fixture"}
        fx = resp[0]
        short = fx["fixture"]["status"]["short"]
        o = None
        if short not in DONE | {"NS", "TBD"}:
            for e in c.get("/odds/live", {"fixture": fid}).get("response", []):
                if int(e["fixture"]["id"]) == fid:
                    o = parse_odds(e)
                    break
    except Exception as e:  # noqa: BLE001
        logger.warning("实时数据抓取失败 %s: %s", match_id, e)
        return {"ok": False, "reason": "error"}
    finally:
        c.close()
    if short not in ("NS", "TBD"):
        try:
            with get_db() as conn:
                save_one(conn.cursor(), match_id, fid, fx, o)
            if short in ("FT", "AET", "PEN"):                       # 完赛顺手存一份完整过程数据, 复盘要用
                from .hist import parse_detail, save_detail
                save_detail(parse_detail(fx))
        except Exception:  # noqa: BLE001  存档失败不影响本次回答
            logger.exception("实时数据存档失败 %s", match_id)
    out = {"ok": True, "cached": False, "fetchedAt": time.time(), "fx": fx, "odds": o}
    _CACHE[match_id] = out
    return out


def _hhmmss(ts: float) -> str:
    return datetime.fromtimestamp(ts, _BJ).strftime("%H:%M:%S")


def _event_lines(fx: Dict[str, Any], home: str, away: str) -> List[str]:
    hid = fx["teams"]["home"]["id"]
    out = []
    for e in fx.get("events") or []:
        t = e.get("time") or {}
        mn = t.get("elapsed") or 0
        ex = t.get("extra") or 0
        tm = (e.get("team") or {}).get("id")
        who = f"{'主' if tm == hid else '客'}{home if tm == hid else away} {(e.get('player') or {}).get('name') or ''}".strip()
        typ, det = e.get("type"), e.get("detail") or ""
        label = None
        if typ == "Goal":
            label = {"Penalty": "点球进球", "Own Goal": "乌龙球", "Missed Penalty": "点球罚失"}.get(det, "进球")
            if mn >= 120 and ex >= 1:
                label = "点球大战 " + label
        elif typ == "Card":
            label = {"Yellow Card": "黄牌", "Red Card": "红牌", "Second Yellow card": "两黄变红"}.get(det, det)
        elif typ == "Var":
            label = "VAR " + det
        if label:
            out.append(f"- {mn}{('+' + str(ex)) if ex else ''}' {label} {who}")
    return out


def _odds_lines(o: Optional[Dict[str, Any]], now: float) -> List[str]:
    if not o:
        return ["滚球盘口: 本次没有取到(盘口暂停、没有报价,或接口暂无该场)。没有的不要编造,也不要拿赛前盘口当作现在的盘口。"]
    out = []
    upd = o.get("update") or ""
    age = None
    try:
        age = now - datetime.fromisoformat(upd.replace("Z", "+00:00")).timestamp()
    except ValueError:
        pass
    when = f"(盘口更新于 {_hhmmss(now - age)}, 约 {int(age)} 秒前)" if age is not None else "(盘口更新时间未知)"
    stale = age is not None and age > ODDS_STALE_SEC
    ah, ou = o.get("ah"), o.get("ou")
    if ah:
        out.append(f"滚球亚盘{when}: 线 {ah[0]:+g}(对整场最终比分的让球,负=主让),主水 {ah[1]:g} / 客水 {ah[2]:g}")
        if max(ah[1], ah[2]) / min(ah[1], ah[2]) > IMBALANCE_RATIO:
            out.append("  注意: 两边水位明显失衡,更像是进球/红牌后盘口还没刷新或接口选线有问题,只供参考,不要据此算公平价或买点。")
    else:
        out.append(f"滚球亚盘{when}: 暂无(暂停或没有报价)")
    if ou:
        out.append(f"滚球大小球: 线 {ou[0]:g}(整场总进球线,含已进球数),大 {ou[1]:g} / 小 {ou[2]:g}")
    else:
        out.append("滚球大小球: 暂无(暂停或没有报价)")
    if o.get("stopped"):
        out.append("  接口标记该场盘口当前暂停(stopped)。")
    if stale:
        out.append("  注意: 盘口已超过 3 分钟没有更新,可能已暂停或不是当前盘口,不要据此给出买点。")
    return out


def render(res: Dict[str, Any], home: str, away: str) -> str:
    if not res or not res.get("ok"):
        why = {"no_mapping": "本场还没有对应到 API-Football", "no_fixture": "接口里没有找到这场比赛", "error": "接口请求失败"}.get((res or {}).get("reason"), "未知原因")
        return f"\n【实时数据】没有取到:{why}。不要编造比分、分钟、技术统计和滚球盘口;可以建议用户打开联网搜索看直播比分。"
    fx, o, at = res["fx"], res.get("odds"), res["fetchedAt"]
    st = fx["fixture"]["status"]
    short = st.get("short")
    g = fx.get("goals") or {}
    ht = (fx.get("score") or {}).get("halftime") or {}
    head = (f"\n【实时数据】(来源 API-Football,抓取于北京时间 {_hhmmss(at)}"
            + ("(20 秒内的缓存)" if res.get("cached") else "") + ";比赛进行中以这里为准,【盘口】等赛前块不含开赛后的滚球变动)")
    if short in ("NS", "TBD"):
        return head + "\n本场尚未开赛,没有实时数据。"
    L = [head]
    el = st.get("elapsed")
    L.append(f"状态: {STATUS_ZH.get(short, short)}" + (f" 第 {el} 分钟" if el and short in ("1H", "2H", "ET", "LIVE") else "")
             + f";比分 主{home} {g.get('home')}-{g.get('away')} 客{away}"
             + (f"(半场 {ht.get('home')}-{ht.get('away')})" if ht.get("home") is not None else ""))
    stats = parse_stats(fx)
    if stats:
        def one(side, lab, nm):
            s = stats.get(side) or {}
            v = lambda k: s.get(k) if s.get(k) is not None else "-"
            return (f"{lab}{nm}: 射门 {v('Total Shots')}(射正 {v('Shots on Goal')}) xG {v('expected_goals')} 控球 {v('Ball Possession')} "
                    f"角球 {v('Corner Kicks')} 犯规 {v('Fouls')} 黄牌 {v('Yellow Cards')} 红牌 {v('Red Cards')}")
        L += ["技术统计(累计,\"-\"表示接口没有给):", one("home", "主队", home), one("away", "客队", away)]
    else:
        L.append("技术统计: 接口没有给这场的统计数据")
    ev = _event_lines(fx, home, away)
    L += ["关键事件(进球/牌/VAR,换人未列):"] + (ev if ev else ["- 暂无"])
    if short in DONE:
        L.append("本场已经完赛,以上为最终数据。")
    else:
        L += _odds_lines(o, at)
    L.append("说明: 技术统计和盘口都是接口当前值,不是逐分钟历史;事件是从开球到现在的完整列表。")
    return "\n".join(L)
