"""V站文章赛后结算。结果口径: hit|half_hit|push|half_miss|miss(无 void,缺数据保持 pending)。

复用 wx_articles.settle 的盘路算法,映射 hhit/hmiss -> half_hit/half_miss。
nspf 按竞彩让球胜平负(整数 line)结算,与 spf 分开。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def _wx_settle(market, line, selection, hs, as_):
    from wx_articles.settle import settle_pick
    return settle_pick(market, line, selection, hs, as_)

_RESULT_MAP = {
    "hit": "hit",
    "hhit": "half_hit",
    "half_hit": "half_hit",
    "push": "push",
    "hmiss": "half_miss",
    "half_miss": "half_miss",
    "miss": "miss",
    "void": None,  # 保持 pending,不写 void
}


def settle_article(market: str, line, selection: str, hs: int, as_: int) -> Optional[str]:
    """返回标准 result 或 None(无法结算)。"""
    mk = (market or "").strip().lower()
    # nspf = 竞彩让球胜平负,算法同 rqspf
    if mk == "nspf":
        mk = "rqspf"
    raw = _wx_settle(mk, line, selection, hs, as_)
    return _RESULT_MAP.get(raw)


def settle_pending(vzhan_match_id: Optional[str] = None, match_id: Optional[str] = None) -> Dict[str, Any]:
    """结算已完赛且仍 pending 的文章。优先用 article.match_id,否则 vzhan_match.match_id。"""
    from database import get_db

    n = 0
    skipped = 0
    with get_db() as conn:
        cur = conn.cursor()
        where = ["a.result='pending'"]
        params: List[Any] = []
        if vzhan_match_id:
            where.append("a.vzhan_match_id=%s")
            params.append(vzhan_match_id)
        if match_id:
            where.append("(a.match_id=%s OR m.match_id=%s)")
            params.extend([match_id, match_id])
        cur.execute(
            f"""
            SELECT a.id, a.article_id, a.market, a.line, a.selection,
                   COALESCE(a.match_id, vm.match_id) AS mid
            FROM vzhan_article a
            LEFT JOIN vzhan_match vm ON vm.vzhan_match_id=a.vzhan_match_id
            WHERE {' AND '.join(where)}
            """,
            params,
        )
        rows = list(cur.fetchall() or [])
        for r in rows:
            mid = r.get("mid")
            if not mid or not r.get("selection"):
                skipped += 1
                continue
            cur.execute(
                "SELECT home_score, away_score FROM matches WHERE match_id=%s "
                "AND home_score IS NOT NULL AND away_score IS NOT NULL",
                (mid,),
            )
            sc = cur.fetchone()
            if not sc:
                skipped += 1
                continue
            res = settle_article(r["market"], r["line"], r["selection"],
                                 int(sc["home_score"]), int(sc["away_score"]))
            if not res:
                skipped += 1
                continue
            cur.execute(
                "UPDATE vzhan_article SET result=%s, settled_at=NOW() "
                "WHERE id=%s AND result='pending'",
                (res, r["id"]),
            )
            n += cur.rowcount
    if n:
        logger.info("vzhan settle: %s articles", n)
    return {"settled": n, "skipped": skipped}
