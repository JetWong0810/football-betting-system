"""赛后复盘数据: 比赛过程(API-Football: 事件、射门、xG、控球、红牌/点球等)+ 当时的倾向、盘口快照与之后的盘口走向。

作用: 让复盘能回答"错在数据、还是错在判断、还是随机":
- 过程数据: 结果和过程是否一致(比分与 xG/射门的差距)、有没有红牌/点球/乌龙/早早领先之类的意外。
- 当时的倾向: 发出时间(距开赛多久)、证据清单、盘口水位快照、结算结果。
- 之后的盘口: 倾向发出后到终盘,盘口往哪边走(走向对手方 = 当时的判断被市场后来的信息否定)。
只读库(过程数据没入库时会请求一次 API-Football 并存入本赛季比赛库)。
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database import get_db

logger = logging.getLogger(__name__)

_BJ = timezone(timedelta(hours=8))
FINISHED = ("FT", "AET", "PEN")
CAUSES = ("数据", "逻辑", "随机", "不可得", "无误")


def ensure_detail(match_id: str) -> Dict[str, Any]:
    """已完赛且过程数据缺失时, 请求一次 /fixtures?ids= 并入库。返回 {ok, reason}。"""
    from .injuries import _mapping
    mp = _mapping(match_id)
    if not mp:
        return {"ok": False, "reason": "no_mapping"}
    fid = int(mp["af_fixture_id"])
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT status, has_stats FROM af_match WHERE af_fixture_id=%s", (fid,))
        r = cur.fetchone()
        cur.execute("SELECT COUNT(*) n FROM af_match_event WHERE af_fixture_id=%s", (fid,))
        n_ev = (cur.fetchone() or {}).get("n") or 0
    if r and r["status"] in FINISHED and (r.get("has_stats") or n_ev):
        return {"ok": True, "cached": True}
    from .client import AfClient
    from .hist import fetch_details
    c = AfClient()
    try:
        n = fetch_details(c, [fid])
    finally:
        c.close()
    return {"ok": bool(n), "reason": None if n else "not_finished"}


def _stat(d: Dict[str, Any], k: str) -> Any:
    v = d.get(k)
    return v if v is not None else "-"


def process_text(match_id: str, home: str, away: str) -> str:
    from .injuries import _mapping
    mp = _mapping(match_id)
    if not mp:
        return "【赛后过程数据】本场没有对应到 API-Football,没有比赛过程数据;复盘只能依据比分、盘口走向和当时的倾向。"
    fid, hid, aid = int(mp["af_fixture_id"]), int(mp["af_home_id"]), int(mp["af_away_id"])
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT status, home_goals hg, away_goals ag, ht_home hth, ht_away hta, referee, round FROM af_match WHERE af_fixture_id=%s", (fid,))
        m = cur.fetchone()
        cur.execute("SELECT team_id, stats_json FROM af_match_stats WHERE af_fixture_id=%s", (fid,))
        stats = {int(r["team_id"]): json.loads(r["stats_json"] or "{}") for r in cur.fetchall()}
        cur.execute("SELECT minute, extra_minute x, type, detail, team_id, player, assist FROM af_match_event WHERE af_fixture_id=%s ORDER BY minute, extra_minute, id", (fid,))
        evs = list(cur.fetchall() or [])
    if not m or m["status"] not in FINISHED:
        return "【赛后过程数据】本场还没有完赛或过程数据没取到,不要编造比赛过程。"
    side = {hid: "主", aid: "客"}
    name = {hid: home, aid: away}
    L = [f"【赛后过程数据】(来源 API-Football;常规时间+补时,点球大战不计)",
         f"比分 {m['hg']}-{m['ag']}" + (f"(半场 {m['hth']}-{m['hta']})" if m["hth"] is not None else "")
         + (f";当值裁判 {m['referee']}" if m.get("referee") else "") + (f";{m['round']}" if m.get("round") else "")]
    goals = [e for e in evs if e["type"] == "Goal" and not (e["minute"] >= 120 and e["x"] >= 1)]
    if goals:
        parts = []
        for e in goals:
            tag = {"Penalty": "点球", "Own Goal": "乌龙", "Missed Penalty": "罚失"}.get(e["detail"], "")
            mn = f"{e['minute']}+{e['x']}'" if e["x"] else f"{e['minute']}'"
            parts.append(f"{mn} {side.get(int(e['team_id']), '?')}{name.get(int(e['team_id']), '')} {e['player']}{('(' + tag + ')') if tag else ''}")
        L.append("进球: " + ";".join(parts))
        first = goals[0]
        L.append(f"先进球: {side.get(int(first['team_id']), '?')}队,第 {first['minute']} 分钟;"
                 f"后 15 分钟(75'后)进球 {sum(1 for e in goals if e['minute'] > 75)} 个")
    else:
        L.append("没有进球")
    odd = []
    for e in evs:
        if e["minute"] >= 120 and e["x"] >= 1:
            continue
        mn = f"{e['minute']}+{e['x']}'" if e["x"] else f"{e['minute']}'"
        who = f"{side.get(int(e['team_id']), '?')}{name.get(int(e['team_id']), '')} {e['player']}"
        if e["type"] == "Card" and e["detail"] in ("Red Card", "Second Yellow card"):
            odd.append(f"{mn} 红牌 {who}")
        elif e["type"] == "Goal" and e["detail"] == "Missed Penalty":
            odd.append(f"{mn} 点球罚失 {who}")
        elif e["type"] == "Var":
            odd.append(f"{mn} VAR {e['detail']} {who}")
    pens = [e for e in goals if e["detail"] == "Penalty"]
    if pens and not any("点球" in o for o in odd):
        odd.append(f"点球进球 {len(pens)} 个")
    L.append("意外事件(红牌/点球/VAR): " + (";".join(odd) if odd else "没有"))
    if stats:
        def line(tid, lab, nm):
            s = stats.get(tid) or {}
            return (f"{lab}{nm}: xG {_stat(s, 'expected_goals')} 射门 {_stat(s, 'Total Shots')}(射正 {_stat(s, 'Shots on Goal')}) "
                    f"控球 {_stat(s, 'Ball Possession')} 角球 {_stat(s, 'Corner Kicks')} 犯规 {_stat(s, 'Fouls')} 黄牌 {_stat(s, 'Yellow Cards')} 红牌 {_stat(s, 'Red Cards')}")
        L += [line(hid, "主队", home), line(aid, "客队", away)]
        try:
            xh, xa = float((stats.get(hid) or {}).get("expected_goals")), float((stats.get(aid) or {}).get("expected_goals"))
            L.append(f"过程与比分: xG 差 {xh - xa:+.2f}(主-客),实际净胜 {m['hg'] - m['ag']:+d};总 xG {xh + xa:.2f},实际总进球 {m['hg'] + m['ag']}")
        except (TypeError, ValueError):
            L.append("(本场没有 xG 数据)")
    else:
        L.append("(本场没有技术统计数据)")
    return "\n".join(L)


def _ko(match_id: str) -> Optional[float]:
    from .injuries import _kickoff
    return _kickoff(match_id)


def verdict_text(user_id: int, match_id: str) -> str:
    """当时的倾向(每项最近一次)+ 发出时的上下文 + 之后盘口走向 + 结算结果。"""
    from match_chat import repository as store
    from match_chat.report import verdict_cards
    rows = store.list_messages(user_id, match_id, limit=400)
    vs = [(r["createdAt"], r["verdict"]) for r in rows if r.get("verdict") and not (r["verdict"] or {}).get("review")]
    if not vs:
        return "【当时的倾向】这场没有留下让球/大小球倾向记录。"
    cards = verdict_cards(user_id, [match_id]).get(match_id, {})
    ko = _ko(match_id)

    def at_of(item) -> str:
        return item.get("at") or "?"

    L = ["【当时的倾向与结算】(每项取最近一次给出方向的回复;时间为北京时间)"]
    for key, lab in (("ah", "让球"), ("ou", "大小球")):
        c = cards.get(key)
        if not c:
            continue
        last_v = next((v for _t, v in reversed(vs) if v.get(key) == c["pick"]), None) or {}
        ev = ((last_v.get("ev") or {}).get(key) or {})
        mk = minutes_to_ko(match_id, c.get("at"))
        when = "" if mk is None else (f",距开赛 {mk} 分钟" if mk >= 0 else f",开赛后 {-mk} 分钟(已在比赛进行中,盘口快照是开赛前最后的盘口,不是当时的滚球盘)")
        s = f"{lab}: {c['pick']}" + (f"/{c['strength']}" if c.get("strength") else "") + f"(发出于 {at_of(c)}{when})"
        if c.get("line") is not None:
            if key == "ah" and c.get("pickHome") is not None:
                s += f";倾向所在队让球 {c['line']:+g}(倾向发出时的盘口)"
            elif key == "ou":
                s += f";线 {c['line']:g}"
        if c.get("word"):
            s += f";结算 {c['word']}({c.get('result')})"
        elif cards.get("score") is None:
            s += ";比赛未结算"
        L.append(s)
        if ev.get("items"):
            L.append("  证据清单: " + "、".join(f"{a}→{b}" for a, b in ev["items"])
                     + (f"(一致 {ev['for']} 类,相反 {ev['against']} 类)" if "for" in ev else ""))
        meta = last_v.get("ctx") or {}
        if meta:
            bits = []
            if meta.get("min_to_ko") is not None:
                bits.append(f"发出时距开赛 {meta['min_to_ko']} 分钟")
            bits.append("已对应 API-Football" if meta.get("mapped") else "未对应 API-Football(没有首发/伤停库数据)")
            if meta.get("mapped"):
                bits.append("官方首发已公布" if meta.get("lineup_published") else "官方首发尚未公布")
            bits.append("联网" if meta.get("web") else "未联网")
            if meta.get("sections"):
                bits.append("载入数据: " + "、".join(meta["sections"]))
            L.append("  当时的信息状态: " + ";".join(bits))
        else:
            L.append("  当时的信息状态: 该条倾向发出时没有记录上下文(更早的版本不存)")
    pts = _pre_ko_ticks(match_id)
    if pts:
        L.append(f"开赛前最后一条 Bet365 亚盘线(正=主让,不含开赛后的滚球盘): {pts[-1][1]:+g}")
    mv = _ticks_after(match_id, cards.get("ah", {}).get("at"))
    if mv:
        L.append(mv)
    if ko:
        L.append("说明: 官方首发通常在开赛前约 1 小时公布;倾向发出时距开赛远于 75 分钟的,当时一定没有首发信息。")
    return "\n".join(L)


def _pre_ko_ticks(match_id: str) -> List[Any]:
    """开赛前的 Bet365 亚盘逐次变动 [(北京时间, 线)]。tick_time 存的是北京时间(无时区); 开赛后的是滚球盘, 剔除。"""
    ko = _ko(match_id)
    if not ko:
        return []
    ko_bj = datetime.utcfromtimestamp(ko + 8 * 3600)
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT handicap h, tick_time t FROM odds500_ah_ticks WHERE match_id=%s AND company='Bet365' ORDER BY tick_time", (match_id,))
        rows = [(r["t"], float(r["h"])) for r in (cur.fetchall() or []) if isinstance(r["t"], datetime) and r["h"] is not None]
    return [(t, h) for t, h in rows if t < ko_bj]


def minutes_to_ko(match_id: str, at_bj: Optional[str]) -> Optional[int]:
    """'MM-DD HH:MM'(北京时间) 距开赛的分钟数, 负数表示已开赛。"""
    ko = _ko(match_id)
    if not ko or not at_bj:
        return None
    ko_bj = datetime.utcfromtimestamp(ko + 8 * 3600)
    try:
        t = datetime.strptime(f"{ko_bj.year}-{at_bj}", "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    return int((ko_bj - t).total_seconds() / 60)


def _ticks_after(match_id: str, verdict_at_bj: Optional[str]) -> str:
    """倾向发出之后到开赛前 Bet365 亚盘线的变动。"""
    if not verdict_at_bj:
        return ""
    ko = _ko(match_id)
    if not ko:
        return ""
    ko_bj = datetime.utcfromtimestamp(ko + 8 * 3600)
    try:
        t0 = datetime.strptime(f"{ko_bj.year}-{verdict_at_bj}", "%Y-%m-%d %H:%M")
    except ValueError:
        return ""
    pts = _pre_ko_ticks(match_id)
    if not pts:
        return ""
    if t0 >= ko_bj:
        return "倾向发出时本场已经开赛,没有\"发出后到开赛前\"的盘口走向。"
    before = [h for t, h in pts if t <= t0]
    after = [h for t, h in pts if t > t0]
    start = before[-1] if before else pts[0][1]
    if not after:
        return f"倾向发出后到开赛前,Bet365 亚盘线没有变动记录(停在 {start:+g})。"
    seq = [start] + after
    changes = [seq[0]] + [h for a, h in zip(seq, seq[1:]) if h != a]
    if len(changes) == 1:
        return f"倾向发出后到开赛前 Bet365 亚盘线没有变动({start:+g})。"
    return "倾向发出后到开赛前 Bet365 亚盘线(正=主让): " + " → ".join(f"{x:+g}" for x in changes)


def render(user_id: int, match_id: str, home: str, away: str) -> str:
    return "\n\n".join([process_text(match_id, home, away), verdict_text(user_id, match_id)])
