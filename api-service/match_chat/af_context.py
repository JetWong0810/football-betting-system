"""自选比赛(不在竞彩/北单, 编号 af_<fixture id>)的聊天上下文: 全部来自 API-Football + 本赛季比赛库。

有: 比赛信息、多家公司盘口(接口当前值, 无开盘变动)和各线实际水位、两队近期战绩与交锋、伤停、官方首发、同赛事阵容对比、裁判、战意。
没有: 历史同赔、七因子预测、关联公众号文章、500.com 的盘口逐次变动。
"""
from __future__ import annotations

import hashlib
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from database import get_db

from .context import MatchNotFound, render_market, split_sections

logger = logging.getLogger(__name__)
_BJ = timezone(timedelta(hours=8))
_FORM_CACHE: Dict[Tuple[int, str], Tuple[float, Any]] = {}
FORM_TTL = 1800


def _cached(key: Tuple[int, str], fn):
    hit = _FORM_CACHE.get(key)
    if hit and time.time() - hit[0] < FORM_TTL:
        return hit[1]
    v = fn()
    _FORM_CACHE[key] = (time.time(), v)
    return v


def _recent(team_id: int, before_ts: float, n: int = 8) -> List[Dict[str, Any]]:
    from api_football.client import AfClient
    def go():
        c = AfClient()
        try:
            return c.get("/fixtures", {"team": team_id, "last": n + 2}).get("response", [])
        finally:
            c.close()
    rows = _cached((team_id, "last"), go)
    rows = [f for f in rows if f["fixture"]["status"]["short"] in ("FT", "AET", "PEN") and f["fixture"]["timestamp"] < before_ts]
    rows.sort(key=lambda f: f["fixture"]["timestamp"], reverse=True)
    return rows[:n]


def _h2h(a: int, b: int, before_ts: float, n: int = 6) -> List[Dict[str, Any]]:
    from api_football.client import AfClient
    def go():
        c = AfClient()
        try:
            return c.get("/fixtures/headtohead", {"h2h": f"{a}-{b}", "last": n + 2}).get("response", [])
        finally:
            c.close()
    rows = _cached((a * 1000003 + b, "h2h"), go)
    rows = [f for f in rows if f["fixture"]["status"]["short"] in ("FT", "AET", "PEN") and f["fixture"]["timestamp"] < before_ts]
    rows.sort(key=lambda f: f["fixture"]["timestamp"], reverse=True)
    return rows[:n]


def _line(f: Dict[str, Any], team_id: Optional[int]) -> str:
    h, a = f["teams"]["home"], f["teams"]["away"]
    g = f.get("goals") or {}
    d = datetime.fromtimestamp(f["fixture"]["timestamp"], _BJ).strftime("%Y-%m-%d")
    res = ""
    if team_id is not None and g.get("home") is not None:
        mine, theirs = (g["home"], g["away"]) if h["id"] == team_id else (g["away"], g["home"])
        res = " | " + ("胜" if mine > theirs else "平" if mine == theirs else "负")
    return f"{d} {f['league'].get('name')} {h['name']} {g.get('home')}-{g.get('away')} {a['name']}{res}"


def _totals(rows: List[Dict[str, Any]]) -> List[int]:
    return [int((f["goals"] or {}).get("home") or 0) + int((f["goals"] or {}).get("away") or 0) for f in rows if (f.get("goals") or {}).get("home") is not None]


def form_text(home: str, away: str, hid: int, aid: int, ko: float) -> Tuple[str, Dict[str, int]]:
    L: List[str] = []
    hr, ar = _recent(hid, ko), _recent(aid, ko)
    h2h = _h2h(hid, aid, ko)
    def stat(rows, tid):
        w = d = l = gf = ga = 0
        for f in rows:
            g = f["goals"]
            mine, theirs = (g["home"], g["away"]) if f["teams"]["home"]["id"] == tid else (g["away"], g["home"])
            gf, ga = gf + mine, ga + theirs
            w, d, l = w + (mine > theirs), d + (mine == theirs), l + (mine < theirs)
        return f"{w}胜{d}平{l}负,进{gf}失{ga}" if rows else "无记录"
    L.append(f"\n【交锋历史】{home}(本场主队)与{away},共 {len(h2h)} 场(API-Football,含所有赛事,最近 6 场):")
    L.extend(f"- {_line(f, hid)}" for f in h2h) if h2h else L.append("(无交锋记录)")
    for tag, name, rows, tid in (("主队", home, hr, hid), ("客队", away, ar, aid)):
        L.append(f"\n【{tag}近期战绩】{name},该队视角,最近 {len(rows)} 场(含所有赛事): {stat(rows, tid)}")
        L.extend(f"- {_line(f, tid)}" for f in rows) if rows else L.append("(无记录)")
    try:
        from .ou_model import recent_goals_text
        rg = recent_goals_text(home, _totals(hr), away, _totals(ar))
        if rg:
            L.append(rg)
    except Exception:  # noqa: BLE001
        pass
    rest = []
    for tag, name, rows in (("主队", home, hr), ("客队", away, ar)):
        if rows:
            days = (ko - rows[0]["fixture"]["timestamp"]) / 86400
            rest.append(f"{tag}{name}距上一场 {days:.1f} 天({rows[0]['league'].get('name')})")
    if rest:
        L.append("\n【赛程密度】" + ";".join(rest) + "。休息天数差异本身对赛果的影响在回测里不显著,只作背景。")
    return "\n".join(L), {"h2h": len(h2h), "home": len(hr), "away": len(ar)}


def build_af_context(match_id: str) -> Dict[str, Any]:
    from api_football import af_odds, custom
    from api_football.injuries import _kickoff, _mapping
    mp = _mapping(match_id)
    if not mp:
        raise MatchNotFound(match_id)
    fid = int(mp["af_fixture_id"])
    fx = custom.fixture_payload(fid)
    if not fx:
        raise MatchNotFound(match_id)
    hid, aid = int(mp["af_home_id"]), int(mp["af_away_id"])
    home_en, away_en = fx["teams"]["home"]["name"], fx["teams"]["away"]["name"]
    cn = custom.cn_names([hid, aid])
    ht = f"{home_en}({cn[hid]})" if hid in cn else home_en
    at = f"{away_en}({cn[aid]})" if aid in cn else away_en
    ko = float(fx["fixture"]["timestamp"])
    lg = fx["league"]
    st = fx["fixture"]["status"]["short"]
    head = ["【比赛】", f"{lg.get('country')} {lg.get('name')}" + (f" {lg.get('round')}" if lg.get("round") else "")
            + f" | 主 {ht} vs 客 {at} | 开赛 {datetime.fromtimestamp(ko, _BJ).strftime('%Y-%m-%d %H:%M')}(北京时间)"
            + " | 自选比赛(不在竞彩/北单,没有历史同赔、七因子预测和关联文章)"]
    if st in ("FT", "AET", "PEN"):
        g = fx.get("goals") or {}
        head.append(f"已完赛: 比分 {g.get('home')}-{g.get('away')}")
    elif st not in ("NS", "TBD"):
        head.append("比赛已开始或进行中,见【实时数据】(提问时会按需抓取)")
    mk = {"asian": 0, "euro": 0, "ou": 0, "ticks": 0}
    market = ladder = ""
    snap = None
    if st in ("NS", "TBD"):
        o = af_odds.fetch(fid)
        if o.get("ok"):
            inp = af_odds.to_market_inputs(o["books"])
            at_s = datetime.fromtimestamp(o["fetchedAt"], _BJ).strftime("%m-%d %H:%M")
            inp["note"] = f"抓取于北京时间 {at_s},接口数据更新于 {str(o.get('update') or '')[5:16].replace('T', ' ')} UTC"
            try:
                market, mk = render_market(match_id, {"match_id": match_id, "home_team_name": ht, "away_team_name": at, "match_timestamp": ko}, override=inp)
                snap = mk.get("snap")
            except Exception:  # noqa: BLE001
                logger.exception("自选比赛盘口块失败 %s", match_id)
            try:
                ladder = "\n" + af_odds.ladder_text(o["books"], ht, at)
            except Exception:  # noqa: BLE001
                logger.exception("各线水位块失败 %s", match_id)
        else:
            market = ("\n【盘口】API-Football 没有这场的赛前赔率(小联赛或太早/太晚常见)。没有的不要编造,可以让用户把盘口线和水位直接告诉你,"
                      "你按系统公式算保本水位;也可以联网查盘口。")
    form = ""
    fn = {"h2h": 0, "home": 0, "away": 0}
    try:
        form, fn = form_text(ht, at, hid, aid, ko)
    except Exception:  # noqa: BLE001
        logger.exception("自选比赛战绩块失败 %s", match_id)
    extra = ""
    for mod in ("injuries", "lineups", "comp_compare", "attack_defense", "referee"):
        try:
            m_ = __import__(f"api_football.{mod}", fromlist=["render"])
            extra += m_.render(match_id, ht, at) or ""
        except Exception:  # noqa: BLE001
            logger.exception("自选比赛 %s 块失败 %s", mod, match_id)
    text = "\n".join(head) + market + ladder + form + extra
    summary = {"af": True, "asian": mk["asian"], "euro": mk["euro"], "ou": mk["ou"], "ticks": 0, "h2h": fn["h2h"],
               "homeRecent": fn["home"], "awayRecent": fn["away"], "f6": 0, "articles": 0, "prediction": False}
    return {"item": None, "prediction": None, "text": text, "summary": summary, "sections": split_sections(text),
            "hash": hashlib.sha1(text.encode()).hexdigest()[:16], "snap": snap, "home": ht, "away": at}
