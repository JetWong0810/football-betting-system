"""V站五表幂等 upsert + 已归档 article_id 查询。"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

from database import get_db

from .handicap import parse_chinese_handicap
from .match_link import find_match_id

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
_SCHEMA_READY = False

SECTIONS = ("极品爆料", "精品爆料", "伤停名单")
SIDES = ("home", "away", "neutral")
MARKETS = ("spf", "ah", "ou", "nspf", "other")
SELECTIONS = ("home", "draw", "away", "over", "under")


def ensure_schema(apply: bool = True) -> None:
    """幂等 CREATE TABLE IF NOT EXISTS。不改现有生产表。"""
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    if not apply:
        logger.info("dry-run: skip CREATE TABLE (%s)", SCHEMA_PATH.name)
        return
    with get_db() as conn:
        cur = conn.cursor()
        buf: List[str] = []
        for line in sql.splitlines():
            s = line.strip()
            if not s or s.startswith("--"):
                continue
            buf.append(line)
            if s.endswith(";"):
                stmt = "\n".join(buf).strip().rstrip(";")
                buf = []
                if stmt:
                    cur.execute(stmt)
    _SCHEMA_READY = True
    logger.info("vzhan_* schema ready")


def _dt(v: Any) -> Optional[datetime]:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v
    s = str(v).strip().replace("T", " ")[:19]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt)
        except ValueError:
            continue
    return None


def _f(v: Any) -> Optional[float]:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _i(v: Any) -> Optional[int]:
    if v is None or v == "":
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _bool01(v: Any) -> int:
    if isinstance(v, bool):
        return 1 if v else 0
    if isinstance(v, (int, float)):
        return 1 if v else 0
    s = str(v or "").strip().lower()
    return 1 if s in ("1", "true", "yes", "y", "免费", "free") else 0


def _resolve_ah(line: Any = None, line_text: Any = None) -> tuple:
    """-> (decimal_or_None, text)。优先中文文本。"""
    text = (str(line_text).strip() if line_text not in (None, "") else "") or ""
    if text:
        val, cleaned = parse_chinese_handicap(text)
        return val, cleaned or text
    if line is not None and line != "":
        # 已是数字: 按标准(负=主让)入库
        return _f(line), text
    return None, text


def upsert_match(cur, m: Dict[str, Any], *, auto_link: bool = True) -> Dict[str, Any]:
    vid = str(m.get("vzhan_match_id") or m.get("id") or "").strip()
    if not vid:
        raise ValueError("缺少 vzhan_match_id")
    home = str(m.get("home_team") or m.get("home") or "")[:80]
    away = str(m.get("away_team") or m.get("away") or "")[:80]
    match_id = (str(m["match_id"]).strip() if m.get("match_id") else None) or None
    match_date = m.get("match_date")
    kickoff = _dt(m.get("kickoff_time") or m.get("kickoff"))
    if match_date is None and kickoff:
        match_date = kickoff.date().isoformat()
    if auto_link and not match_id:
        match_id = find_match_id(cur, home, away, match_date or kickoff)

    cur.execute(
        """
        INSERT INTO vzhan_match (
            vzhan_match_id, match_id, issue_no, match_date, league_name,
            home_team, away_team, home_rank, away_rank, kickoff_time, match_url,
            total_tips, free_tips, last_scraped_at
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
            match_id=COALESCE(VALUES(match_id), match_id),
            issue_no=COALESCE(VALUES(issue_no), issue_no),
            match_date=COALESCE(VALUES(match_date), match_date),
            league_name=COALESCE(VALUES(league_name), league_name),
            home_team=VALUES(home_team),
            away_team=VALUES(away_team),
            home_rank=COALESCE(VALUES(home_rank), home_rank),
            away_rank=COALESCE(VALUES(away_rank), away_rank),
            kickoff_time=COALESCE(VALUES(kickoff_time), kickoff_time),
            match_url=COALESCE(VALUES(match_url), match_url),
            total_tips=VALUES(total_tips),
            free_tips=VALUES(free_tips),
            last_scraped_at=VALUES(last_scraped_at)
        """,
        (
            vid[:32],
            match_id[:64] if match_id else None,
            (str(m["issue_no"])[:32] if m.get("issue_no") else None),
            match_date,
            (str(m["league_name"])[:64] if m.get("league_name") else None),
            home,
            away,
            _i(m.get("home_rank")),
            _i(m.get("away_rank")),
            kickoff,
            (str(m["match_url"])[:512] if m.get("match_url") or m.get("url") else None),
            _i(m.get("total_tips")) or 0,
            _i(m.get("free_tips")) or 0,
            _dt(m.get("last_scraped_at") or m.get("scraped_at")) or datetime.now(),
        ),
    )
    return {"vzhan_match_id": vid, "match_id": match_id}


def upsert_intel(cur, row: Dict[str, Any], *, default_vid: str = "", default_mid: Optional[str] = None) -> None:
    vid = str(row.get("vzhan_match_id") or default_vid).strip()
    section = str(row.get("section") or "").strip()
    side = str(row.get("side") or "neutral").strip().lower()
    title = str(row.get("title") or "")[:255]
    if not vid or not section or not title:
        return
    if side not in SIDES:
        side = "neutral"
    detail = row.get("detail_json") if "detail_json" in row else row.get("detail")
    if detail is not None and not isinstance(detail, str):
        detail = json.dumps(detail, ensure_ascii=False)
    mid = (str(row["match_id"]).strip() if row.get("match_id") else None) or default_mid
    cur.execute(
        """
        INSERT INTO vzhan_intel (
            vzhan_match_id, match_id, section, side, tag, title, detail_json, scraped_at
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
            match_id=COALESCE(VALUES(match_id), match_id),
            tag=COALESCE(VALUES(tag), tag),
            detail_json=COALESCE(VALUES(detail_json), detail_json),
            scraped_at=VALUES(scraped_at)
        """,
        (
            vid[:32], mid[:64] if mid else None, section[:32], side,
            (str(row["tag"])[:64] if row.get("tag") else None),
            title, detail,
            _dt(row.get("scraped_at")) or datetime.now(),
        ),
    )


def upsert_article(cur, row: Dict[str, Any], *, default_vid: str = "", default_mid: Optional[str] = None) -> None:
    aid = str(row.get("article_id") or row.get("id") or "").strip()
    vid = str(row.get("vzhan_match_id") or default_vid).strip()
    if not aid or not vid:
        return
    market = str(row.get("market") or "other").strip().lower()
    if market not in MARKETS:
        market = "other"
    sel = str(row.get("selection") or "").strip().lower() or None
    if sel and sel not in SELECTIONS:
        sel = None
    line_val, line_text = _resolve_ah(row.get("line"), row.get("line_text"))
    # ou/spf/nspf 的 line 若是纯数字保持原值(大小球线不为「主让」语义)
    if market in ("ou", "spf", "nspf") and row.get("line") is not None:
        line_val = _f(row.get("line"))
        if not line_text and row.get("line_text"):
            line_text = str(row.get("line_text"))[:32]
    elif market == "ah" and line_val is None and row.get("line") is not None:
        line_val = _f(row.get("line"))
    mid = (str(row["match_id"]).strip() if row.get("match_id") else None) or default_mid
    cur.execute(
        """
        INSERT INTO vzhan_article (
            article_id, vzhan_match_id, match_id, author, title, url, is_free,
            market, line, line_text, selection, odds, content, key_intel,
            is_off_topic, scraped_at
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
            vzhan_match_id=VALUES(vzhan_match_id),
            match_id=COALESCE(VALUES(match_id), match_id),
            author=COALESCE(VALUES(author), author),
            title=VALUES(title),
            url=COALESCE(VALUES(url), url),
            is_free=VALUES(is_free),
            market=VALUES(market),
            line=COALESCE(VALUES(line), line),
            line_text=COALESCE(VALUES(line_text), line_text),
            selection=COALESCE(VALUES(selection), selection),
            odds=COALESCE(VALUES(odds), odds),
            content=COALESCE(VALUES(content), content),
            key_intel=COALESCE(VALUES(key_intel), key_intel),
            is_off_topic=VALUES(is_off_topic),
            scraped_at=VALUES(scraped_at)
        """,
        (
            aid[:64], vid[:32], mid[:64] if mid else None,
            (str(row["author"])[:64] if row.get("author") else None),
            str(row.get("title") or "")[:255],
            (str(row.get("url") or "")[:512] or None),
            _bool01(row.get("is_free")),
            market, line_val,
            (line_text[:32] if line_text else None),
            sel, _f(row.get("odds")),
            row.get("content"),
            (str(row["key_intel"])[:1000] if row.get("key_intel") else None),
            _bool01(row.get("is_off_topic")),
            _dt(row.get("scraped_at")) or datetime.now(),
        ),
    )


def upsert_odds_ah(cur, row: Dict[str, Any], *, default_vid: str = "", default_mid: Optional[str] = None) -> None:
    vid = str(row.get("vzhan_match_id") or default_vid).strip()
    company = str(row.get("company") or "").strip()
    if not vid or not company:
        return
    oh, oht = _resolve_ah(row.get("open_handicap"), row.get("open_handicap_text"))
    ch, cht = _resolve_ah(row.get("close_handicap"), row.get("close_handicap_text"))
    mid = (str(row["match_id"]).strip() if row.get("match_id") else None) or default_mid
    cur.execute(
        """
        INSERT INTO vzhan_odds_ah (
            vzhan_match_id, match_id, company,
            open_handicap, open_handicap_text, open_home_odds, open_away_odds,
            close_handicap, close_handicap_text, close_home_odds, close_away_odds,
            scraped_at
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
            match_id=COALESCE(VALUES(match_id), match_id),
            open_handicap=COALESCE(VALUES(open_handicap), open_handicap),
            open_handicap_text=COALESCE(VALUES(open_handicap_text), open_handicap_text),
            open_home_odds=COALESCE(VALUES(open_home_odds), open_home_odds),
            open_away_odds=COALESCE(VALUES(open_away_odds), open_away_odds),
            close_handicap=COALESCE(VALUES(close_handicap), close_handicap),
            close_handicap_text=COALESCE(VALUES(close_handicap_text), close_handicap_text),
            close_home_odds=COALESCE(VALUES(close_home_odds), close_home_odds),
            close_away_odds=COALESCE(VALUES(close_away_odds), close_away_odds),
            scraped_at=VALUES(scraped_at)
        """,
        (
            vid[:32], mid[:64] if mid else None, company[:64],
            oh, (oht[:32] if oht else None), _f(row.get("open_home_odds")), _f(row.get("open_away_odds")),
            ch, (cht[:32] if cht else None), _f(row.get("close_home_odds")), _f(row.get("close_away_odds")),
            _dt(row.get("scraped_at")) or datetime.now(),
        ),
    )


def upsert_odds_eu(cur, row: Dict[str, Any], *, default_vid: str = "", default_mid: Optional[str] = None) -> None:
    vid = str(row.get("vzhan_match_id") or default_vid).strip()
    company = str(row.get("company") or "").strip()
    if not vid or not company:
        return
    mid = (str(row["match_id"]).strip() if row.get("match_id") else None) or default_mid
    cur.execute(
        """
        INSERT INTO vzhan_odds_eu (
            vzhan_match_id, match_id, company,
            open_win, open_draw, open_lose, close_win, close_draw, close_lose, scraped_at
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE
            match_id=COALESCE(VALUES(match_id), match_id),
            open_win=COALESCE(VALUES(open_win), open_win),
            open_draw=COALESCE(VALUES(open_draw), open_draw),
            open_lose=COALESCE(VALUES(open_lose), open_lose),
            close_win=COALESCE(VALUES(close_win), close_win),
            close_draw=COALESCE(VALUES(close_draw), close_draw),
            close_lose=COALESCE(VALUES(close_lose), close_lose),
            scraped_at=VALUES(scraped_at)
        """,
        (
            vid[:32], mid[:64] if mid else None, company[:64],
            _f(row.get("open_win")), _f(row.get("open_draw")), _f(row.get("open_lose")),
            _f(row.get("close_win")), _f(row.get("close_draw")), _f(row.get("close_lose")),
            _dt(row.get("scraped_at")) or datetime.now(),
        ),
    )


def ingest_payload(payload: Union[Dict[str, Any], List[Dict[str, Any]]], *, auto_link: bool = True) -> Dict[str, int]:
    """幂等批量入库。payload 可以是单场 dict 或 list[dict]。

    单场结构示例:
    {
      "match": {...},          # 或顶层字段即 match
      "intel": [...],
      "articles": [...],
      "odds_ah": [...],
      "odds_eu": [...]
    }
    """
    ensure_schema()
    items = payload if isinstance(payload, list) else [payload]
    stats = {"matches": 0, "intel": 0, "articles": 0, "odds_ah": 0, "odds_eu": 0}
    with get_db() as conn:
        cur = conn.cursor()
        for item in items:
            if not isinstance(item, dict):
                continue
            m = item.get("match") if isinstance(item.get("match"), dict) else item
            # 顶层若已是 match 字段集
            if not (m.get("vzhan_match_id") or m.get("id")) and item.get("vzhan_match_id"):
                m = item
            info = upsert_match(cur, m, auto_link=auto_link)
            stats["matches"] += 1
            vid, mid = info["vzhan_match_id"], info.get("match_id")
            for r in item.get("intel") or []:
                upsert_intel(cur, r, default_vid=vid, default_mid=mid)
                stats["intel"] += 1
            for r in item.get("articles") or []:
                upsert_article(cur, r, default_vid=vid, default_mid=mid)
                stats["articles"] += 1
            for r in item.get("odds_ah") or item.get("ah_odds") or []:
                upsert_odds_ah(cur, r, default_vid=vid, default_mid=mid)
                stats["odds_ah"] += 1
            for r in item.get("odds_eu") or item.get("eu_odds") or []:
                upsert_odds_eu(cur, r, default_vid=vid, default_mid=mid)
                stats["odds_eu"] += 1
    return stats


def existing_article_ids(vzhan_match_ids: Sequence[str]) -> Dict[str, List[str]]:
    """返回 {vzhan_match_id: [article_id,...]},供定时抓取跳过已归档文章。"""
    ids = [str(x).strip() for x in vzhan_match_ids if str(x).strip()]
    if not ids:
        return {}
    ensure_schema()
    out: Dict[str, List[str]] = {i: [] for i in ids}
    with get_db() as conn:
        cur = conn.cursor()
        ph = ",".join(["%s"] * len(ids))
        cur.execute(
            f"SELECT vzhan_match_id, article_id FROM vzhan_article WHERE vzhan_match_id IN ({ph})",
            ids,
        )
        for r in cur.fetchall() or []:
            out.setdefault(r["vzhan_match_id"], []).append(r["article_id"])
    return out
