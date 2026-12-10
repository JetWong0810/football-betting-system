"""两队的进攻与防守能力(本赛季): 场均进/失球、xG、射门、射正, 并和同赛事的联赛均值比。

读本赛季比赛库(af_match / af_match_stats); 库里没有这个赛事时(自选比赛里的小联赛)回退到 /teams/statistics(只有场均进/失球, 没有联赛均值)。
这是描述性的能力画像, 不是预测; 样本不足(<6 场)会标出, 进攻防守和让球/总进球的关系没有回测。
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional

from database import get_db

logger = logging.getLogger(__name__)

MIN_N = 6
HI, LO = 1.15, 0.85
_API_CACHE: Dict[tuple, Any] = {}


def _num(x) -> Optional[float]:
    try:
        return float(str(x).rstrip("%")) if x is not None else None
    except (TypeError, ValueError):
        return None


def team_rows(team_id: int, league_ids: Optional[List[int]], season: int, before_ts: float) -> List[Dict[str, Any]]:
    """球队本赛季已完赛场次(可限定赛事), 每场带己方/对手的射门、射正、xG。"""
    sql = ("SELECT m.af_fixture_id fid, m.home_id, m.away_id, m.home_goals hg, m.away_goals ag, a.stats_json mine, b.stats_json opp "
           "FROM af_match m LEFT JOIN af_match_stats a ON a.af_fixture_id=m.af_fixture_id AND a.team_id=%s "
           "LEFT JOIN af_match_stats b ON b.af_fixture_id=m.af_fixture_id AND b.team_id=IF(m.home_id=%s, m.away_id, m.home_id) "
           "WHERE (m.home_id=%s OR m.away_id=%s) AND m.status IN ('FT','AET','PEN') AND m.season=%s AND m.match_ts<%s")
    args: List[Any] = [team_id, team_id, team_id, team_id, season, before_ts]
    if league_ids:
        sql += " AND m.league_id IN (" + ",".join(["%s"] * len(league_ids)) + ")"
        args += league_ids
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(sql, tuple(args))
        rows = list(cur.fetchall() or [])
    out = []
    for r in rows:
        home = r["home_id"] == team_id
        gf, ga = (r["hg"], r["ag"]) if home else (r["ag"], r["hg"])
        if gf is None or ga is None:
            continue
        my = json.loads(r["mine"]) if r.get("mine") else {}
        op = json.loads(r["opp"]) if r.get("opp") else {}
        out.append({"gf": gf, "ga": ga, "xgf": _num(my.get("expected_goals")), "xga": _num(op.get("expected_goals")),
                    "sf": _num(my.get("Total Shots")), "sa": _num(op.get("Total Shots")),
                    "tf": _num(my.get("Shots on Goal")), "ta": _num(op.get("Shots on Goal"))})
    return out


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(rows)
    if not n:
        return {"n": 0}
    avg = lambda k: (lambda v: round(sum(v) / len(v), 2) if v else None)([r[k] for r in rows if r.get(k) is not None])
    return {"n": n, "gf": avg("gf"), "ga": avg("ga"), "xgf": avg("xgf"), "xga": avg("xga"), "sf": avg("sf"), "sa": avg("sa"), "tf": avg("tf"), "ta": avg("ta"),
            "n_xg": sum(1 for r in rows if r.get("xgf") is not None)}


def league_baseline(league_ids: List[int], season: int, before_ts: float) -> Dict[str, Any]:
    """同赛事本赛季每队每场的平均(进球、xG、射门、射正)。"""
    ph = ",".join(["%s"] * len(league_ids))
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(f"SELECT COUNT(*) n, AVG((home_goals+away_goals)/2) g FROM af_match WHERE league_id IN ({ph}) AND season=%s "
                    "AND status IN ('FT','AET','PEN') AND match_ts<%s AND home_goals IS NOT NULL", (*league_ids, season, before_ts))
        r = cur.fetchone() or {}
        cur.execute(f"SELECT s.stats_json j FROM af_match_stats s JOIN af_match m ON m.af_fixture_id=s.af_fixture_id WHERE m.league_id IN ({ph}) "
                    "AND m.season=%s AND m.status IN ('FT','AET','PEN') AND m.match_ts<%s LIMIT 3000", (*league_ids, season, before_ts))
        js = [json.loads(x["j"]) for x in cur.fetchall() if x.get("j")]
    def mean(key):
        v = [_num(j.get(key)) for j in js if _num(j.get(key)) is not None]
        return round(sum(v) / len(v), 2) if len(v) >= 30 else None
    return {"n": int(r.get("n") or 0), "g": round(float(r["g"]), 2) if r.get("g") is not None else None,
            "xg": mean("expected_goals"), "shots": mean("Total Shots"), "sot": mean("Shots on Goal")}


def _word(ratio: Optional[float], attack: bool) -> str:
    if ratio is None:
        return "-"
    if attack:
        return "强" if ratio >= HI else "弱" if ratio <= LO else "中等"
    return "强" if ratio <= LO else "弱" if ratio >= HI else "中等"          # 防守: 失球越少越强


def _api_stats(team_id: int, league_id: int, season: int) -> Optional[Dict[str, Any]]:
    key = (team_id, league_id, season)
    hit = _API_CACHE.get(key)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    from .client import AfClient
    c = AfClient()
    try:
        r = c.get("/teams/statistics", {"team": team_id, "league": league_id, "season": season}).get("response") or {}
    except Exception as e:  # noqa: BLE001
        logger.warning("球队统计失败 %s: %s", key, e)
        return None
    finally:
        c.close()
    try:
        out = {"n": int(r["fixtures"]["played"]["total"]), "gf": float(r["goals"]["for"]["average"]["total"]),
               "ga": float(r["goals"]["against"]["average"]["total"])}
    except (KeyError, TypeError, ValueError):
        return None
    _API_CACHE[key] = (time.time(), out)
    return out


def team_line(name: str, s: Dict[str, Any], base: Optional[Dict[str, Any]], label: str) -> str:
    if not s.get("n"):
        return f"{name}: {label}没有已完赛记录"
    small = f"(样本仅 {s['n']} 场)" if s["n"] < MIN_N else ""
    parts = [f"场均进 {s['gf']} 失 {s['ga']}"]
    if s.get("xgf") is not None and s.get("n_xg", 0) >= max(3, s["n"] // 2):
        parts.append(f"xG 进 {s['xgf']} 失 {s['xga']}")
    if s.get("sf") is not None:
        parts.append(f"射门 {s['sf']}(射正 {s['tf']})/对手 {s['sa']}(射正 {s['ta']})")
    line = f"{name} {label} {s['n']} 场{small}: " + ",".join(parts)
    if base and base.get("g"):
        ar, dr = s["gf"] / base["g"], s["ga"] / base["g"]
        tag = f";相对同赛事均值({base['g']}/队/场): 进攻 {ar:.2f} 倍→{_word(ar, True)},防守 {dr:.2f} 倍→{_word(dr, False)}(失球越少越强)"
        if s.get("xgf") is not None and base.get("xg"):
            xa, xd = s["xgf"] / base["xg"], s["xga"] / base["xg"]
            tag += f";按 xG 进攻 {xa:.2f} 倍→{_word(xa, True)},防守 {xd:.2f} 倍→{_word(xd, False)}"
        line += tag
    return line


def render(match_id: str, home: str, away: str) -> str:
    from .comp_compare import same_kind
    from .injuries import _kickoff, _mapping
    mp = _mapping(match_id)
    if not mp or not mp.get("af_league_id") or not mp.get("af_season"):
        return ""
    lid, season = int(mp["af_league_id"]), int(mp["af_season"])
    ko = _kickoff(match_id)
    if not ko:
        return ""
    kind = same_kind(lid)
    base = league_baseline(kind, season, ko)
    L = ["\n【进攻防守能力】(本赛季,来源 API-Football;描述性画像,不是预测;相对均值 ≥1.15 倍算偏强/偏弱,≤0.85 倍反之)"]
    got = False
    for lab, nm, tid in (("主队", home, mp.get("af_home_id")), ("客队", away, mp.get("af_away_id"))):
        if not tid:
            continue
        same = summarize(team_rows(int(tid), kind, season, ko))
        if same["n"]:
            got = True
            L.append(team_line(f"{lab}{nm}", same, base if base.get("n", 0) >= 30 else None, "同赛事"))
        allc = summarize(team_rows(int(tid), None, season, ko))
        if allc["n"] and allc["n"] != same["n"]:
            L.append("  " + team_line("", allc, None, "本赛季全部赛事").strip())
        if not same["n"] and not allc["n"]:
            api = _api_stats(int(tid), lid, season)
            if api:
                got = True
                L.append(f"{lab}{nm}: 本赛季库里没有记录,接口统计 {api['n']} 场,场均进 {api['gf']} 失 {api['ga']}(没有 xG、射门和联赛均值可比;全球场均约 1.3 球/队/场)")
            else:
                L.append(f"{lab}{nm}: 没有可用的本赛季统计")
    if not got:
        return "\n【进攻防守能力】本赛季库里和接口都没有这两队的统计数据,不要编造进攻防守能力。"
    L.append("说明: 联赛间进球水平不同,跨赛事数字不能直接比;xG 不是每个联赛都有;进攻防守能力只描述过去,和本场让球、总进球的关系没有回测。")
    return "\n".join(L)
