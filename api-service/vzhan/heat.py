"""免费文章方向热度分布 + 一边倒预警。

规则:
- 只统计 is_free=1 且 is_off_topic=0 且有 selection 的文章
- 按 market(spf/ah/ou/nspf) 分组计数
- 某玩法有效样本 >= min_n 且最大方向占比 >= ratio -> overheated / one_sided_warning
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional

HEAT_MARKETS = ("spf", "ah", "ou", "nspf")
DEFAULT_MIN_N = 3
DEFAULT_RATIO = 0.75


def _f(v) -> Optional[float]:
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def calc_market_heat(articles: Iterable[Dict[str, Any]],
                     *, min_n: int = DEFAULT_MIN_N,
                     ratio: float = DEFAULT_RATIO) -> Dict[str, Any]:
    """articles: 含 market/selection/is_free/is_off_topic。

    返回:
    {
      "spf": {"total": N, "counts": {...}, "consensus": "home", "consensus_ratio": 0.8,
              "overheated": true, "one_sided_warning": true},
      ...
      "any_overheated": bool
    }
    """
    by_m: Dict[str, Counter] = {m: Counter() for m in HEAT_MARKETS}
    for a in articles:
        if int(a.get("is_free") or 0) != 1:
            continue
        if int(a.get("is_off_topic") or 0) == 1:
            continue
        mk = str(a.get("market") or "").strip().lower()
        sel = str(a.get("selection") or "").strip().lower()
        if mk not in by_m or not sel:
            continue
        by_m[mk][sel] += 1

    out: Dict[str, Any] = {}
    any_hot = False
    for mk in HEAT_MARKETS:
        counts = dict(by_m[mk])
        total = sum(counts.values())
        consensus = None
        consensus_ratio = 0.0
        if total:
            consensus, top_n = max(counts.items(), key=lambda x: x[1])
            consensus_ratio = top_n / total
        hot = total >= min_n and consensus_ratio >= ratio
        any_hot = any_hot or hot
        out[mk] = {
            "total": total,
            "counts": counts,
            "consensus": consensus,
            "consensus_ratio": round(consensus_ratio, 4) if total else 0.0,
            "overheated": hot,
            "one_sided_warning": hot,
        }
    out["any_overheated"] = any_hot
    return out


def odds_ah_movement(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """亚盘升降摘要: open -> close。"""
    out = []
    for r in rows:
        oh, ch = _f(r.get("open_handicap")), _f(r.get("close_handicap"))
        move = None
        if oh is not None and ch is not None:
            # 标准负=主让: close 更负 = 主队更热/降盘
            delta = ch - oh
            if abs(delta) < 1e-9:
                move = "unchanged"
            elif delta < 0:
                move = "home_shortened"  # 主让加深或受让变浅
            else:
                move = "away_shortened"
        out.append({
            "company": r.get("company"),
            "open_handicap": oh,
            "open_handicap_text": r.get("open_handicap_text"),
            "close_handicap": ch,
            "close_handicap_text": r.get("close_handicap_text"),
            "open_home_odds": _f(r.get("open_home_odds")),
            "open_away_odds": _f(r.get("open_away_odds")),
            "close_home_odds": _f(r.get("close_home_odds")),
            "close_away_odds": _f(r.get("close_away_odds")),
            "move": move,
            "delta": (None if oh is None or ch is None else round(ch - oh, 3)),
        })
    return out


def odds_eu_movement(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for r in rows:
        ow, cw = _f(r.get("open_win")), _f(r.get("close_win"))
        od, cd = _f(r.get("open_draw")), _f(r.get("close_draw"))
        ol, cl = _f(r.get("open_lose")), _f(r.get("close_lose"))
        move = None
        if ow is not None and cw is not None:
            if abs(cw - ow) < 1e-9:
                move = "unchanged"
            elif cw < ow:
                move = "home_shortened"
            else:
                move = "home_drifted"
        out.append({
            "company": r.get("company"),
            "open": {"win": ow, "draw": od, "lose": ol},
            "close": {"win": cw, "draw": cd, "lose": cl},
            "move": move,
            "delta_win": (None if ow is None or cw is None else round(cw - ow, 3)),
        })
    return out


def hit_rate_stats(articles: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """命中率与一边倒回测。"""
    settled = [a for a in articles if a.get("result") and a["result"] != "pending"]
    by_m: Dict[str, List[str]] = defaultdict(list)
    hot_hits = hot_total = 0
    # 按场次+玩法重建热度再看共识是否打出 — 简化: 对已标 overheated 的文章侧统计
    for a in settled:
        mk = str(a.get("market") or "")
        by_m[mk].append(a["result"])

    def _rate(results: List[str]) -> Dict[str, Any]:
        n = len(results)
        hits = sum(1 for r in results if r in ("hit", "half_hit"))
        misses = sum(1 for r in results if r in ("miss", "half_miss"))
        pushes = sum(1 for r in results if r == "push")
        return {
            "n": n,
            "hit": hits,
            "miss": misses,
            "push": pushes,
            "hit_rate": round(hits / n, 4) if n else None,
        }

    markets = {m: _rate(rs) for m, rs in by_m.items()}
    overall = _rate([r for rs in by_m.values() for r in rs])
    return {"overall": overall, "markets": markets, "settled_n": len(settled)}
