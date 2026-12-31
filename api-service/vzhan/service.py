"""V站查询组装:列表热度 / 详情 / 回测统计。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from database import get_db

from . import heat as H
from .repository import ensure_schema


def _ser_dt(v):
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def _match_row(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "vzhan_match_id": r["vzhan_match_id"],
        "match_id": r.get("match_id"),
        "issue_no": r.get("issue_no"),
        "match_date": _ser_dt(r.get("match_date")),
        "league_name": r.get("league_name"),
        "home_team": r.get("home_team"),
        "away_team": r.get("away_team"),
        "home_rank": r.get("home_rank"),
        "away_rank": r.get("away_rank"),
        "kickoff_time": _ser_dt(r.get("kickoff_time")),
        "match_url": r.get("match_url"),
        "total_tips": r.get("total_tips") or 0,
        "free_tips": r.get("free_tips") or 0,
        "last_scraped_at": _ser_dt(r.get("last_scraped_at")),
    }


def list_matches(date: str = "", match_id: str = "", vzhan_match_id: str = "",
                 limit: int = 50) -> Dict[str, Any]:
    ensure_schema()
    where, params = ["1=1"], []
    if date:
        where.append("match_date=%s")
        params.append(date)
    if match_id:
        where.append("match_id=%s")
        params.append(match_id)
    if vzhan_match_id:
        where.append("vzhan_match_id=%s")
        params.append(vzhan_match_id)
    limit = max(1, min(int(limit or 50), 200))
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            f"SELECT * FROM vzhan_match WHERE {' AND '.join(where)} "
            f"ORDER BY match_date DESC, kickoff_time DESC LIMIT %s",
            (*params, limit),
        )
        matches = list(cur.fetchall() or [])
        if not matches:
            return {"items": [], "total": 0}
        vids = [m["vzhan_match_id"] for m in matches]
        ph = ",".join(["%s"] * len(vids))
        cur.execute(
            f"SELECT vzhan_match_id, market, selection, is_free, is_off_topic "
            f"FROM vzhan_article WHERE vzhan_match_id IN ({ph})",
            vids,
        )
        arts_by: Dict[str, List[Dict]] = {v: [] for v in vids}
        for a in cur.fetchall() or []:
            arts_by[a["vzhan_match_id"]].append(a)
        cur.execute(
            f"SELECT * FROM vzhan_odds_ah WHERE vzhan_match_id IN ({ph})", vids
        )
        ah_by: Dict[str, List] = {v: [] for v in vids}
        for r in cur.fetchall() or []:
            ah_by[r["vzhan_match_id"]].append(r)
        cur.execute(
            f"SELECT * FROM vzhan_odds_eu WHERE vzhan_match_id IN ({ph})", vids
        )
        eu_by: Dict[str, List] = {v: [] for v in vids}
        for r in cur.fetchall() or []:
            eu_by[r["vzhan_match_id"]].append(r)

    items = []
    for m in matches:
        vid = m["vzhan_match_id"]
        heat = H.calc_market_heat(arts_by.get(vid) or [])
        items.append({
            **_match_row(m),
            "heat": {k: heat[k] for k in H.HEAT_MARKETS},
            "overheated": heat["any_overheated"],
            "one_sided_warning": heat["any_overheated"],
            "odds_ah_summary": H.odds_ah_movement(ah_by.get(vid) or []),
            "odds_eu_summary": H.odds_eu_movement(eu_by.get(vid) or []),
        })
    return {"items": items, "total": len(items)}


def match_detail(vzhan_match_id: str) -> Optional[Dict[str, Any]]:
    ensure_schema()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM vzhan_match WHERE vzhan_match_id=%s", (vzhan_match_id,))
        m = cur.fetchone()
        if not m:
            return None
        cur.execute(
            "SELECT section, side, tag, title, detail_json, scraped_at "
            "FROM vzhan_intel WHERE vzhan_match_id=%s ORDER BY section, side, id",
            (vzhan_match_id,),
        )
        intel = []
        for r in cur.fetchall() or []:
            intel.append({
                "section": r["section"], "side": r["side"], "tag": r.get("tag"),
                "title": r["title"], "detail": r.get("detail_json"),
                "scraped_at": _ser_dt(r.get("scraped_at")),
            })
        cur.execute(
            "SELECT article_id, author, title, url, is_free, market, line, line_text, "
            "selection, odds, key_intel, is_off_topic, result, settled_at, scraped_at "
            "FROM vzhan_article WHERE vzhan_match_id=%s ORDER BY is_free DESC, id",
            (vzhan_match_id,),
        )
        articles = []
        for r in cur.fetchall() or []:
            articles.append({
                "article_id": r["article_id"], "author": r.get("author"),
                "title": r["title"], "url": r.get("url"),
                "is_free": int(r.get("is_free") or 0),
                "market": r.get("market"), "line": float(r["line"]) if r.get("line") is not None else None,
                "line_text": r.get("line_text"), "selection": r.get("selection"),
                "odds": float(r["odds"]) if r.get("odds") is not None else None,
                "key_intel": r.get("key_intel"),
                "is_off_topic": int(r.get("is_off_topic") or 0),
                "result": r.get("result"), "settled_at": _ser_dt(r.get("settled_at")),
                "scraped_at": _ser_dt(r.get("scraped_at")),
            })
        cur.execute("SELECT * FROM vzhan_odds_ah WHERE vzhan_match_id=%s", (vzhan_match_id,))
        ah_rows = list(cur.fetchall() or [])
        cur.execute("SELECT * FROM vzhan_odds_eu WHERE vzhan_match_id=%s", (vzhan_match_id,))
        eu_rows = list(cur.fetchall() or [])

    heat = H.calc_market_heat(articles)
    free = [a for a in articles if a["is_free"] and not a["is_off_topic"]]
    return {
        "match": _match_row(m),
        "intel": intel,
        "injuries": [x for x in intel if x["section"] == "伤停名单"],
        "articles": articles,
        "free_articles": free,
        "heat": {k: heat[k] for k in H.HEAT_MARKETS},
        "overheated": heat["any_overheated"],
        "one_sided_warning": heat["any_overheated"],
        "odds_ah": H.odds_ah_movement(ah_rows),
        "odds_eu": H.odds_eu_movement(eu_rows),
    }


def backtest_stats(date_from: str = "", date_to: str = "") -> Dict[str, Any]:
    ensure_schema()
    where, params = ["a.result <> 'pending'"], []
    if date_from:
        where.append("vm.match_date>=%s")
        params.append(date_from)
    if date_to:
        where.append("vm.match_date<=%s")
        params.append(date_to)
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            f"""
            SELECT a.vzhan_match_id, a.market, a.selection, a.is_free, a.is_off_topic, a.result
            FROM vzhan_article a
            LEFT JOIN vzhan_match vm ON vm.vzhan_match_id=a.vzhan_match_id
            WHERE {' AND '.join(where)}
            """,
            params,
        )
        arts = list(cur.fetchall() or [])

    base = H.hit_rate_stats(arts)
    # 一边倒共识回测:按场次聚合热度,看共识方向是否命中
    by_vid: Dict[str, List] = {}
    for a in arts:
        if int(a.get("is_free") or 0) != 1 or int(a.get("is_off_topic") or 0) == 1:
            continue
        by_vid.setdefault(a["vzhan_match_id"], []).append(a)

    hot_n = hot_hit = 0
    for vid, rows in by_vid.items():
        h = H.calc_market_heat(rows)
        for mk in H.HEAT_MARKETS:
            info = h[mk]
            if not info["overheated"] or not info["consensus"]:
                continue
            # 该玩法下共识方向的结果
            for a in rows:
                if a.get("market") != mk or a.get("selection") != info["consensus"]:
                    continue
                if a.get("result") == "pending":
                    continue
                hot_n += 1
                if a["result"] in ("hit", "half_hit"):
                    hot_hit += 1
                break  # 每场每玩法计一次

    base["overheated_consensus"] = {
        "n": hot_n,
        "hit": hot_hit,
        "hit_rate": round(hot_hit / hot_n, 4) if hot_n else None,
        "note": "一边倒预警场次中,共识方向样本的命中率(每场每玩法计1)",
    }
    return base
