"""自选比赛: 不在竞彩/北单里的任意一场比赛(API-Football fixture), 也能在聊天里分析。

- 比赛编号 af_<fixture id>; 打开时往 af_fixture_map 写一行(method='custom'), 这样伤停/首发/裁判/战意/实时/复盘等现有模块都不用改。
- 搜索: 中文队名先查 af_team_map(已学到的译名), 没有就让模型翻成英文, 再 /teams?search= 找球队, 列出该队未来和最近几场。
- 只写我们自己的 af_* 缓存表(af_match / af_team / af_fixture_map), 不碰竞彩/北单的业务表。
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database import get_db

from .client import AfClient

logger = logging.getLogger(__name__)

_BJ = timezone(timedelta(hours=8))
_CJK = re.compile(r"[一-鿿]")
_SEARCH_CACHE: Dict[str, Any] = {}
_FX_CACHE: Dict[int, Any] = {}
SEARCH_TTL = 300
FX_TTL = 120
MAX_TEAMS = 3
BAD_TEAM = re.compile(r"\b(W|U\d{2}|II|III|B|Women|Reserves?|Youth)\b$", re.I)


def match_id_of(fixture_id: int) -> str:
    return f"af_{int(fixture_id)}"


def is_af(match_id: str) -> bool:
    return str(match_id).startswith("af_")


def fixture_id_of(match_id: str) -> int:
    return int(str(match_id)[3:])


def _bj(ts: float) -> str:
    return datetime.fromtimestamp(ts, _BJ).strftime("%m-%d %H:%M")


def cn_names(team_ids: List[int]) -> Dict[int, str]:
    """已知的中文队名(af_team_map 里学到的译名; 同一队有多个别名时取最短的)。"""
    if not team_ids:
        return {}
    out: Dict[int, str] = {}
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT alias, af_team_id FROM af_team_map WHERE af_team_id IN (" + ",".join(["%s"] * len(team_ids)) + ")", tuple(team_ids))
        for r in cur.fetchall():
            k = int(r["af_team_id"])
            if k not in out or len(r["alias"]) < len(out[k]):
                out[k] = r["alias"]
    return out


def _complete(system: str, user: str) -> str:
    from match_chat.llm import stream_chat
    buf: List[str] = []
    for ev in stream_chat(system, [{"role": "user", "content": user}], web=False):
        if ev["type"] == "delta":
            buf.append(ev["text"])
        elif ev["type"] == "error":
            raise RuntimeError(ev.get("text") or "模型接口错误")
    return "".join(buf)


TRANSLATE_SYSTEM = """把用户输入的足球球队名(可能是中文、简称、"A vs B"、"A对B")翻译成 API-Football 里常用的英文队名。
只输出 JSON 数组,最多 3 个英文队名字符串,按可能性排序;输入有两支球队就各给一个;不确定就给最可能的写法,不要解释。
例: "浦项铁人" -> ["Pohang Steelers"]; "皇马对巴萨" -> ["Real Madrid", "Barcelona"]"""


def english_candidates(q: str) -> List[str]:
    try:
        text = _complete(TRANSLATE_SYSTEM, q)
        m = re.search(r"\[.*\]", text, re.S)
        arr = json.loads(m.group(0)) if m else []
        return [str(x).strip() for x in arr if str(x).strip()][:3]
    except Exception:  # noqa: BLE001
        logger.exception("队名翻译失败 %s", q)
        return []


def _find_teams(c: AfClient, q: str) -> List[Dict[str, Any]]:
    """-> [{id, name, country}], 最多 MAX_TEAMS 支。"""
    q = q.strip()
    teams: List[Dict[str, Any]] = []
    seen = set()

    def add(tid: int, name: str, country: Optional[str]) -> None:
        if tid not in seen and len(teams) < MAX_TEAMS:
            seen.add(tid)
            teams.append({"id": tid, "name": name, "country": country})

    if _CJK.search(q):
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute("SELECT alias, af_team_id, af_name FROM af_team_map WHERE alias=%s OR alias LIKE %s ORDER BY (alias=%s) DESC, CHAR_LENGTH(alias) LIMIT 4",
                        (q, f"%{q}%", q))
            for r in cur.fetchall():
                add(int(r["af_team_id"]), r["af_name"], None)
        words = english_candidates(q) if len(teams) < 1 else []
    else:
        words = [w for w in re.split(r"\s+(?:vs\.?|v|对|VS)\s+", q) if w.strip()] or [q]
    for w in words:
        if len(w.strip()) < 3:
            continue
        try:
            r = c.get("/teams", {"search": w.strip()})
        except Exception as e:  # noqa: BLE001
            logger.warning("球队搜索失败 %s: %s", w, e)
            continue
        cands = [x["team"] for x in r.get("response", []) if x.get("team") and not BAD_TEAM.search(x["team"].get("name") or "")]
        cands.sort(key=lambda t: (not (t["name"].lower() == w.lower()), not t["name"].lower().startswith(w.lower()), len(t["name"])))
        for t in cands[:2]:
            add(int(t["id"]), t["name"], t.get("country"))
    return teams


def _fx_row(f: Dict[str, Any], cn: Dict[int, str]) -> Dict[str, Any]:
    hid, aid = f["teams"]["home"]["id"], f["teams"]["away"]["id"]
    g = f.get("goals") or {}
    return {"fixtureId": f["fixture"]["id"], "leagueId": f["league"]["id"], "league": f["league"].get("name"), "country": f["league"].get("country"),
            "round": f["league"].get("round"), "home": f["teams"]["home"]["name"], "away": f["teams"]["away"]["name"],
            "homeCn": cn.get(hid), "awayCn": cn.get(aid), "ts": f["fixture"]["timestamp"], "kickoff": _bj(f["fixture"]["timestamp"]),
            "status": f["fixture"]["status"]["short"],
            "score": f"{g.get('home')}-{g.get('away')}" if g.get("home") is not None else None}


def search(q: str) -> Dict[str, Any]:
    q = (q or "").strip()
    if len(q) < 2:
        return {"teams": []}
    hit = _SEARCH_CACHE.get(q)
    if hit and time.time() - hit[0] < SEARCH_TTL:
        return hit[1]
    c = AfClient()
    try:
        teams = _find_teams(c, q)
        out = []
        for t in teams:
            fx: Dict[int, Dict[str, Any]] = {}
            for params in ({"team": t["id"], "next": 4}, {"team": t["id"], "last": 3}):
                try:
                    for f in c.get("/fixtures", params).get("response", []):
                        fx[f["fixture"]["id"]] = f
                except Exception as e:  # noqa: BLE001
                    logger.warning("球队赛程失败 %s: %s", params, e)
            ids = {t["id"]} | {f["teams"][s]["id"] for f in fx.values() for s in ("home", "away")}
            cn = cn_names(list(ids))
            rows = sorted((_fx_row(f, cn) for f in fx.values()), key=lambda r: r["ts"])
            out.append({"teamId": t["id"], "name": t["name"], "cn": cn.get(t["id"]), "country": t.get("country"), "fixtures": rows})
        res = {"teams": out}
    finally:
        c.close()
    _SEARCH_CACHE[q] = (time.time(), res)
    return res


def remember_teams(cur, fx: Dict[str, Any]) -> None:
    for side in ("home", "away"):
        t = fx["teams"][side]
        cur.execute("INSERT IGNORE INTO af_team (af_team_id, name, country) VALUES (%s,%s,%s)", (t["id"], t["name"], fx["league"].get("country")))


def fixture_payload(fixture_id: int, force: bool = False) -> Optional[Dict[str, Any]]:
    """/fixtures?ids= 的单场原始数据(比赛信息、事件、统计、首发), 缓存 2 分钟。"""
    hit = _FX_CACHE.get(fixture_id)
    if hit and not force and time.time() - hit[0] < FX_TTL:
        return hit[1]
    c = AfClient()
    try:
        resp = c.get("/fixtures", {"ids": str(fixture_id)}).get("response", [])
    finally:
        c.close()
    fx = resp[0] if resp else None
    if fx:
        _FX_CACHE[fixture_id] = (time.time(), fx)
    return fx


def ensure(fixture_id: int) -> Optional[Dict[str, Any]]:
    """打开一场: 取最新 fixture 并写入 af_match/af_team/af_fixture_map。返回 {matchId, home, away, league, kickoff, ts, status}。"""
    from .hist import parse_detail, save_detail
    fx = fixture_payload(int(fixture_id), force=True)
    if not fx:
        return None
    mid = match_id_of(fixture_id)
    try:
        save_detail(parse_detail(fx))
        with get_db() as conn:
            cur = conn.cursor()
            remember_teams(cur, fx)
            cur.execute(
                """INSERT INTO af_fixture_map (match_id, af_fixture_id, af_league_id, af_season, af_home_id, af_away_id, method, confidence)
                   VALUES (%s,%s,%s,%s,%s,%s,'custom',1.0)
                   ON DUPLICATE KEY UPDATE af_fixture_id=VALUES(af_fixture_id), af_league_id=VALUES(af_league_id), af_season=VALUES(af_season),
                     af_home_id=VALUES(af_home_id), af_away_id=VALUES(af_away_id)""",
                (mid, fx["fixture"]["id"], fx["league"]["id"], fx["league"].get("season"), fx["teams"]["home"]["id"], fx["teams"]["away"]["id"]))
    except Exception:  # noqa: BLE001
        logger.exception("自选比赛入库失败 %s", fixture_id)
        return None
    cn = cn_names([fx["teams"]["home"]["id"], fx["teams"]["away"]["id"]])
    row = _fx_row(fx, cn)
    return {"matchId": mid, **row}


def list_for_user(user_id: int, limit: int = 40) -> List[Dict[str, Any]]:
    """聊过的自选比赛(最近的在前), 附比赛信息和最近一次让球/大小球倾向(含赛后结算)。"""
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT match_id, MAX(id) mx, COUNT(*) n, MAX(created_at) at FROM match_chat_messages WHERE user_id=%s AND match_id LIKE 'af\\_%%' "
                    "GROUP BY match_id ORDER BY mx DESC LIMIT %s", (user_id, limit))
        rows = list(cur.fetchall() or [])
    if not rows:
        return []
    ids = [fixture_id_of(r["match_id"]) for r in rows]
    c = AfClient()
    fx: Dict[int, Dict[str, Any]] = {}
    try:
        for i in range(0, len(ids), 20):
            for f in c.get("/fixtures", {"ids": "-".join(str(x) for x in ids[i:i + 20])}).get("response", []):
                fx[f["fixture"]["id"]] = f
    finally:
        c.close()
    team_ids = list({f["teams"][s]["id"] for f in fx.values() for s in ("home", "away")})
    cn = cn_names(team_ids)
    try:                                   # 已完赛的顺手把最终比分/事件存进 af_match, 倾向结算要用
        from .hist import parse_detail, save_detail
        for f in fx.values():
            if f["fixture"]["status"]["short"] in ("FT", "AET", "PEN"):
                save_detail(parse_detail(f))
    except Exception:  # noqa: BLE001
        logger.exception("自选比赛赛果存档失败")
    try:
        from match_chat.report import verdict_cards
        cards = verdict_cards(user_id, [r["match_id"] for r in rows])
    except Exception:  # noqa: BLE001
        logger.exception("自选比赛倾向读取失败")
        cards = {}
    out = []
    for r in rows:
        f = fx.get(fixture_id_of(r["match_id"]))
        if not f:
            continue
        out.append({"matchId": r["match_id"], "turns": int(r["n"]), **_fx_row(f, cn), "verdict": cards.get(r["match_id"])})
    return out
