"""把 V站场次对齐到系统 matches.match_id(队名归一 + 开赛日期窗口)。"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

CST = timezone(timedelta(hours=8))

_STRIP_SUFFIX = (
    "足球俱乐部", "足球队", "俱乐部", "队",
    "FC", "cf", "SC", "AC", "AS", "FK", "SK", "BK",
)
_SPACE_RE = re.compile(r"[\s·・．.．\-_/／]+")


def normalize_team(name: Optional[str]) -> str:
    if not name:
        return ""
    s = str(name).strip()
    s = _SPACE_RE.sub("", s)
    # 去常见后缀(反复剥)
    changed = True
    while changed and s:
        changed = False
        for suf in _STRIP_SUFFIX:
            if len(s) > len(suf) + 1 and s.endswith(suf):
                s = s[: -len(suf)]
                changed = True
                break
    return s.casefold()


def team_score(a: str, b: str) -> int:
    """0=无关,1=弱,2=中,3=强(全等/互相包含)。"""
    na, nb = normalize_team(a), normalize_team(b)
    if not na or not nb:
        return 0
    if na == nb:
        return 3
    if na in nb or nb in na:
        return 2
    if len(na) >= 2 and len(nb) >= 2 and (na[:2] == nb[:2] or na[-2:] == nb[-2:]):
        return 1
    return 0


def _to_date(v: Any) -> Optional[date]:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def _kickoff_date(ts: Any) -> Optional[date]:
    try:
        return datetime.fromtimestamp(int(ts), CST).date()
    except (TypeError, ValueError, OSError):
        return None


def score_candidate(home: str, away: str, match_date: Optional[date],
                    row: Dict[str, Any], window_days: int = 1) -> int:
    """综合主客队名 + 日期窗口打分。日期不在窗口内直接 0。"""
    md = _to_date(match_date) if not isinstance(match_date, date) else match_date
    kd = _kickoff_date(row.get("match_timestamp"))
    if md and kd and abs((kd - md).days) > window_days:
        return 0
    hs = team_score(home, row.get("home_team_name") or "")
    as_ = team_score(away, row.get("away_team_name") or "")
    if hs == 0 or as_ == 0:
        # 允许主客写反时降级匹配(少数页面颠倒)
        hs2 = team_score(home, row.get("away_team_name") or "")
        as2 = team_score(away, row.get("home_team_name") or "")
        if hs2 and as2:
            return hs2 + as2 - 1  # 略降权
        return 0
    bonus = 1 if md and kd and md == kd else 0
    return hs + as_ + bonus


def find_match_id(cur, home_team: str, away_team: str, match_date: Any,
                  window_days: int = 1) -> Optional[str]:
    """在 matches 中找最佳 match_id。无合格候选返回 None。"""
    md = _to_date(match_date)
    if not home_team or not away_team:
        return None
    if md:
        start = datetime(md.year, md.month, md.day, tzinfo=CST) - timedelta(days=window_days)
        end = start + timedelta(days=2 * window_days + 1)
        cur.execute(
            "SELECT match_id, home_team_name, away_team_name, match_timestamp "
            "FROM matches WHERE project_type='football' "
            "AND match_timestamp >= %s AND match_timestamp < %s "
            "AND match_id NOT LIKE 'jczq%%' AND match_id NOT LIKE 'bd_%%'",
            (int(start.timestamp()), int(end.timestamp())),
        )
    else:
        cur.execute(
            "SELECT match_id, home_team_name, away_team_name, match_timestamp "
            "FROM matches WHERE project_type='football' "
            "AND match_id NOT LIKE 'jczq%%' AND match_id NOT LIKE 'bd_%%' "
            "AND match_timestamp >= UNIX_TIMESTAMP(DATE_SUB(NOW(), INTERVAL 3 DAY)) "
            "AND match_timestamp < UNIX_TIMESTAMP(DATE_ADD(NOW(), INTERVAL 7 DAY))"
        )
    rows = list(cur.fetchall() or [])
    best: Optional[Tuple[int, str]] = None
    for r in rows:
        sc = score_candidate(home_team, away_team, md, r, window_days)
        if sc < 4:  # 至少主客各中等以上
            continue
        if best is None or sc > best[0]:
            best = (sc, r["match_id"])
    return best[1] if best else None
