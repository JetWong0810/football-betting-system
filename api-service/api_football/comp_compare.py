"""同赛事阵容对比: 本场两队的首发/阵型, 对照这两队在"同类型赛事"里最近几场的首发和阵型。

同类型赛事: 亚冠(精英+二级)、欧战(欧冠/欧联/欧协联)按一类, 其余各自的联赛或杯赛单独一类。
读本赛季比赛库(af_match / af_match_lineup), 不联网; 官方首发没公布时只给"同赛事核心球员"(按首发频次, 不是官方预计)。
这里只做描述: 阵型变化、换人幅度、新面孔、缺席的常规首发、那几场的进球情况。阵型/轮换和进球的关系没有回测, 不是方向证据。
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database import get_db

logger = logging.getLogger(__name__)

N_MATCHES = 5
_BJ = timezone(timedelta(hours=8))
_KINDS = ([17, 18], [2, 3, 848])
_NAMES = {17: "亚冠精英", 18: "亚冠二", 2: "欧冠", 3: "欧联", 848: "欧协联"}


def same_kind(league_id: int) -> List[int]:
    for k in _KINDS:
        if league_id in k:
            return list(k)
    return [league_id]


def _label(lid: int) -> str:
    try:
        from .hist import LEAGUES
        inv = {v: k for k, v in LEAGUES.items()}
        return inv.get(lid) or _NAMES.get(lid) or f"赛事{lid}"
    except Exception:  # noqa: BLE001
        return _NAMES.get(lid) or f"赛事{lid}"


def team_family_matches(team_id: int, league_ids: List[int], before_ts: float, n: int = N_MATCHES) -> List[Dict[str, Any]]:
    """该队在同类赛事里本场之前最近 n 场已完赛(旧→新), 带首发、阵型、教练、对手、比分、轮次。"""
    ph = ",".join(["%s"] * len(league_ids))
    sql = ("SELECT m.af_fixture_id fid, m.match_ts ts, m.league_id lid, m.round rnd, (m.home_id=%s) is_home, m.home_goals hg, m.away_goals ag, "
           "l.formation, l.coach_name, l.xi_json, t.name opp "
           "FROM af_match m JOIN af_match_lineup l ON l.af_fixture_id=m.af_fixture_id AND l.team_id=%s "
           "JOIN af_team t ON t.af_team_id=IF(m.home_id=%s, m.away_id, m.home_id) "
           f"WHERE (m.home_id=%s OR m.away_id=%s) AND m.status IN ('FT','AET','PEN') AND m.league_id IN ({ph}) AND m.match_ts < %s "
           "ORDER BY m.match_ts DESC LIMIT %s")
    args = [team_id, team_id, team_id, team_id, team_id, *league_ids, before_ts, n]
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(sql, tuple(args))
        rows = list(cur.fetchall() or [])
    rows.reverse()
    out = []
    for r in rows:
        players = [p for p in json.loads(r["xi_json"] or "[]") if p.get("id")]
        gf, ga = (r["hg"], r["ag"]) if r["is_home"] else (r["ag"], r["hg"])
        out.append({"fid": r["fid"], "ts": float(r["ts"]), "lid": r["lid"], "round": r["rnd"], "is_home": bool(r["is_home"]), "opp": r["opp"],
                    "gf": gf, "ga": ga, "formation": r["formation"], "coach": r["coach_name"],
                    "xi": [p["id"] for p in players], "names": {p["id"]: p.get("name") for p in players},
                    "pos": {p["id"]: p.get("pos") for p in players}})
    return out


POS_ZH = {"G": "门将", "D": "后卫", "M": "中场", "F": "前锋"}


def formation_tilt(form: Optional[str]) -> Optional[Dict[str, int]]:
    """阵型字符串 -> {def: 偏防守人数(后卫+后腰), att: 偏进攻人数(前腰+前锋), tilt: att-def}。
    三段阵型(4-4-2)的中场一半算后腰、一半算前腰; 四段及以上(4-2-3-1)按排位: 第二段是后腰, 其余中场段是前腰。粗略指标, 边翼卫(3-5-2)只能近似。"""
    try:
        parts = [int(x) for x in str(form).split("-")]
    except (TypeError, ValueError):
        return None
    if len(parts) < 3 or sum(parts) not in (10, 11):
        return None
    d, f, mids = parts[0], parts[-1], parts[1:-1]
    if len(mids) == 1:
        dm, am = mids[0] // 2, mids[0] - mids[0] // 2
    else:
        dm, am = mids[0], sum(mids[1:])
    return {"def": d + dm, "att": am + f, "tilt": am + f - d - dm}


def _pos_counts(ids, pos: Dict[int, str]) -> Dict[str, int]:
    out = {"G": 0, "D": 0, "M": 0, "F": 0}
    for i in ids:
        if pos.get(i) in out:
            out[pos[i]] += 1
    return out


def lean_word(delta: Optional[float]) -> str:
    if delta is None:
        return "无法判断"
    return "更偏进攻" if delta >= 1 else "更偏防守" if delta <= -1 else "基本一致"


def analyze(ms: List[Dict[str, Any]], cur_xi: Optional[List[int]], cur_formation: Optional[str], cur_names: Dict[int, str],
            cur_pos: Optional[Dict[int, str]] = None) -> Dict[str, Any]:
    """纯函数: 同赛事近几场 + 本场首发(可无) -> 描述统计。"""
    out: Dict[str, Any] = {"n": len(ms)}
    if not ms:
        return out
    forms = [m["formation"] for m in ms if m.get("formation")]
    out["formations"] = Counter(forms).most_common()
    ch = [len(set(b["xi"]) - set(a["xi"])) for a, b in zip(ms, ms[1:]) if a["xi"] and b["xi"]]
    out["changes"] = ch
    out["change_mean"] = round(sum(ch) / len(ch), 1) if ch else None
    tot = [m["gf"] + m["ga"] for m in ms if m["gf"] is not None and m["ga"] is not None]
    out["goals_mean"] = round(sum(tot) / len(tot), 2) if tot else None
    out["over25"] = sum(1 for t in tot if t >= 3)
    out["games_goals"] = len(tot)
    starts = Counter(p for m in ms for p in m["xi"])
    names = {}
    for m in ms:
        names.update(m["names"])
    out["core"] = [names.get(p) for p, c in starts.most_common() if c >= max(2, (len(ms) + 1) // 2)][:11]
    if cur_xi:
        last = ms[-1]
        out["vs_last"] = len(set(cur_xi) - set(last["xi"]))
        out["formation_changed_vs_last"] = bool(cur_formation and last.get("formation") and cur_formation != last["formation"])
        out["formation_usual"] = out["formations"][0][0] if out["formations"] else None
        out["newcomers"] = [cur_names.get(p) or str(p) for p in cur_xi if p not in starts]
        need = max(2, (len(ms) + 1) // 2)
        out["regulars_missing"] = [names.get(p) for p, c in starts.most_common() if c >= need and p not in cur_xi][:6]
        # 进攻/防守倾向: 本场阵型结构 vs 同赛事近几场的平均, 以及新面孔和缺席的常规首发各在什么位置
        tilts = [t["tilt"] for t in (formation_tilt(m.get("formation")) for m in ms) if t]
        cur_t = formation_tilt(cur_formation)
        if tilts and cur_t:
            avg = sum(tilts) / len(tilts)
            out["tilt"] = {"cur": cur_t, "avg": round(avg, 1), "delta": round(cur_t["tilt"] - avg, 1), "word": lean_word(cur_t["tilt"] - avg)}
        allpos: Dict[int, str] = {}
        for m in ms:
            allpos.update({k: v for k, v in (m.get("pos") or {}).items() if v})
        cpos = {**allpos, **{k: v for k, v in (cur_pos or {}).items() if v}}
        new_ids = [p for p in cur_xi if p not in starts]
        miss_ids = [p for p, c in starts.most_common() if c >= need and p not in cur_xi]
        out["new_pos"], out["miss_pos"] = _pos_counts(new_ids, cpos), _pos_counts(miss_ids, cpos)
        out["cur_pos_counts"] = _pos_counts(cur_xi, cpos)
        last_pos = _pos_counts(ms[-1]["xi"], {**allpos})
        out["last_pos_counts"] = last_pos
    return out


def _fmt_date(ts: float) -> str:
    return datetime.fromtimestamp(ts, _BJ).strftime("%m-%d")


def _team_block(lab: str, name: str, ms: List[Dict[str, Any]], an: Dict[str, Any], has_cur: bool, cur_formation: Optional[str]) -> List[str]:
    if not ms:
        return [f"{lab}{name}: 本赛季库里没有这个赛事里的已完赛首发记录(样本为 0)"]
    L = [f"{lab}{name} 同赛事最近 {len(ms)} 场(旧→新):"]
    prev = None
    for m in ms:
        chg = f" 较上场换{len(set(m['xi']) - set(prev['xi']))}人" if prev and prev["xi"] and m["xi"] else ""
        rnd = f"[{m['round']}] " if m.get("round") else ""
        sc = f"{m['gf']}-{m['ga']}" if m["gf"] is not None else "?"
        L.append(f"- {_fmt_date(m['ts'])} {rnd}{'主' if m['is_home'] else '客'} {m['opp']} {sc}(总进球{(m['gf'] or 0) + (m['ga'] or 0)}) 阵型{m['formation'] or '?'}{chg}")
        prev = m
    parts = []
    if an.get("formations"):
        parts.append("阵型 " + "/".join(f"{f}×{c}" for f, c in an["formations"]))
    if an.get("change_mean") is not None:
        parts.append(f"相邻两场平均换 {an['change_mean']} 人(最多 {max(an['changes'])})")
    if an.get("goals_mean") is not None:
        parts.append(f"场均总进球 {an['goals_mean']}(3 球及以上 {an['over25']}/{an['games_goals']} 场)")
    L.append("  概况: " + ";".join(parts))
    if has_cur:
        bits = []
        if cur_formation:
            bits.append(f"本场阵型 {cur_formation}" + (f"(同赛事常用 {an['formation_usual']}" + (",与上一场不同" if an.get("formation_changed_vs_last") else ",与上一场相同") + ")" if an.get("formation_usual") else ""))
        if an.get("vs_last") is not None:
            base = f"(该赛事相邻两场平均 {an['change_mean']} 人)" if an.get("change_mean") is not None else ""
            bits.append(f"较上一场同赛事首发换 {an['vs_last']} 人{base}")
        if an.get("newcomers"):
            bits.append("本场首发里同赛事近几场没首发过: " + "、".join(an["newcomers"][:6]))
        if an.get("regulars_missing"):
            bits.append("同赛事常规首发本场没进首发: " + "、".join(an["regulars_missing"]))
        L.append("  对照本场: " + ";".join(bits))
        tl = an.get("tilt")
        if tl:
            c = tl["cur"]
            pc, lc = an.get("cur_pos_counts") or {}, an.get("last_pos_counts") or {}
            npos, mpos = an.get("new_pos") or {}, an.get("miss_pos") or {}
            z = lambda d: "/".join(f"{POS_ZH[k]}{d.get(k, 0)}" for k in ("D", "M", "F"))
            L.append(f"  进攻防守倾向(阵型结构,粗略): 本场 {cur_formation} 偏防守 {c['def']} 人/偏进攻 {c['att']} 人(进攻减防守 {c['tilt']:+d}),"
                     f"同赛事近几场平均 {tl['avg']:+.1f} → 差 {tl['delta']:+.1f},判断「{tl['word']}」(差 ≥1 算偏进攻,≤-1 算偏防守)"
                     f";首发位置人数 本场 {z(pc)} vs 上一场 {z(lc)};新面孔位置 {z(npos)};缺席常规首发位置 {z(mpos)}")
    elif an.get("core"):
        L.append("  同赛事近几场的首发核心(出场频次,不是官方预计首发): " + "、".join(an["core"]))
    return L


def render(match_id: str, home: str, away: str) -> str:
    from .injuries import _kickoff, _mapping
    mp = _mapping(match_id)
    if not mp or not mp.get("af_league_id"):
        return ""
    lid = int(mp["af_league_id"])
    kind = same_kind(lid)
    ko = _kickoff(match_id)
    if not ko:
        return ""
    try:
        from .lineups import load_cached
        lc = load_cached(match_id)
    except Exception:  # noqa: BLE001
        lc = None
    teams = ((lc or {}).get("data") or {}).get("teams") or {} if lc and lc.get("published") else {}
    lines = [f"\n【同赛事阵容对比】(来源 API-Football 本赛季比赛库;同类赛事 = {'、'.join(_label(x) for x in kind)};只比较本场开赛前的已完赛场次)"]
    rnd = _current_round(int(mp["af_fixture_id"]))
    if rnd:
        lines.append(f"本场轮次: {rnd}")
    for lab, nm, tid in (("主队", home, mp.get("af_home_id")), ("客队", away, mp.get("af_away_id"))):
        if not tid:
            continue
        ms = team_family_matches(int(tid), kind, ko)
        t = teams.get(str(tid)) or {}
        xi = [p["id"] for p in t.get("xi") or [] if p.get("id")]
        names = {p["id"]: p.get("name") for p in t.get("xi") or [] if p.get("id")}
        cur_pos = {p["id"]: p.get("pos") for p in t.get("xi") or [] if p.get("id")}
        an = analyze(ms, xi or None, t.get("formation"), names, cur_pos)
        lines += _team_block(lab, nm, ms, an, bool(xi), t.get("formation"))
        st = _standing_line(mp, int(tid))
        if st:
            lines.append("  " + st)
    lines.append("说明: 这是描述性的对照,阵型/换人幅度和进球、让球的关系没有回测,只作端倪;样本只有几场,单场轮换常由赛程和战意决定,"
                 "要和【战意】块、赛程密度以及赛前新闻一起读,不要把对照直接当作方向证据。")
    return "\n".join(lines)


def _current_round(fixture_id: int) -> Optional[str]:
    try:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute("SELECT round FROM af_match WHERE af_fixture_id=%s", (fixture_id,))
            r = cur.fetchone()
        return (r or {}).get("round")
    except Exception:  # noqa: BLE001
        return None


def _standing_line(mp: Dict[str, Any], team_id: int) -> str:
    """积分榜缓存里该队的位置(只读缓存; 缓存没有就不写)。"""
    try:
        from .standings import load_cached as load_table
        c = load_table(int(mp["af_league_id"]), int(mp["af_season"]))
        if not c:
            return ""
        for r in c["data"].get("table") or []:
            if int(r.get("team_id") or r.get("id") or 0) == team_id:
                return f"本赛事积分榜: 第 {r.get('rank')} 名, {r.get('points')} 分, 已赛 {r.get('played')} 场"
    except Exception:  # noqa: BLE001
        logger.debug("积分榜行读取失败", exc_info=True)
    return ""
