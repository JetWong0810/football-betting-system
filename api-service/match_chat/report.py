"""AI 倾向的事后结算: 把聊天里存下的倾向(含当时的盘口与水位快照)对上比赛结果, 统计命中率、盈亏和盘口走向。
只读库。每场取最后一次带倾向的回复; 以倾向发出时的盘口/水位结算(不是终盘)。"""
from __future__ import annotations

import calendar
import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from database import get_db

from . import edge
from .edge import _f

_BJ = timezone(timedelta(hours=8))


def _score(cur, match_id: str) -> Optional[Tuple[int, int]]:
    if match_id.startswith("bd_"):
        cur.execute("SELECT score FROM bd_matches WHERE match_id=%s", (match_id,))
        r = cur.fetchone()
        sc = (r or {}).get("score")
        if sc and ":" in str(sc):
            a, b = str(sc).split(":", 1)
            if a.strip().isdigit() and b.strip().isdigit():
                return int(a), int(b)
        return None
    if match_id.startswith("af_"):               # 自选比赛: af_match 的常规时间比分(加时/点球大战的比赛亚盘按 90 分钟结算, 这里取不到, 不结算)
        cur.execute("SELECT m.home_goals hs, m.away_goals a, m.status st FROM af_fixture_map f JOIN af_match m ON m.af_fixture_id=f.af_fixture_id "
                    "WHERE f.match_id=%s", (match_id,))
        r = cur.fetchone()
        if r and r.get("st") == "FT" and r.get("hs") is not None and r.get("a") is not None:
            return int(r["hs"]), int(r["a"])
        return None
    cur.execute("SELECT home_score hs, away_score a FROM matches WHERE match_id=%s", (match_id,))
    r = cur.fetchone()
    if r and r.get("hs") is not None and r.get("a") is not None:
        return int(r["hs"]), int(r["a"])
    return None


def _closing_line(cur, match_id: str) -> Optional[float]:
    """终盘亚盘(原值 正=主让)。优先 500.com Bet365 最后一条, 其次足彩网历史(标准符号取反)。"""
    try:
        cur.execute("SELECT handicap h FROM odds500_ah_ticks WHERE match_id=%s AND company='Bet365' ORDER BY tick_time DESC LIMIT 1", (match_id,))
        r = cur.fetchone()
        if r and r.get("h") is not None:
            return float(r["h"])
    except Exception:  # noqa: BLE001
        pass
    try:
        cur.execute("SELECT close_handicap h FROM jczq_ah_history WHERE match_id=%s AND company IN ('Bet365','bet365','365') LIMIT 1", (match_id,))
        r = cur.fetchone()
        if r and r.get("h") is not None:
            return -float(r["h"])
    except Exception:  # noqa: BLE001
        pass
    return None


def _ev_bucket(acc: Dict[str, List[Dict[str, Any]]], label: str, v: Dict[str, Any], key: str, res: Dict[str, Any]) -> None:
    e = (v.get("ev") or {}).get(key)
    k = f"{label} {e['for']}类一致/{e['against']}类相反" if e and "for" in e else f"{label} 无证据清单"
    acc.setdefault(k, []).append(res)


def verdict_report(days: int = 30) -> Dict[str, Any]:
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, match_id, verdict_json, created_at FROM match_chat_messages WHERE role='assistant' AND verdict_json IS NOT NULL "
            "AND created_at >= NOW() - INTERVAL %s DAY ORDER BY id", (int(days),))
        rows = list(cur.fetchall() or [])
        last: Dict[str, Dict[str, Any]] = {}
        from api_football.injuries import _kickoff
        ko_cache: Dict[str, Optional[float]] = {}
        late_n = 0
        causes: Dict[str, int] = {}
        for r in rows:
            try:
                v = json.loads(r["verdict_json"])
            except (TypeError, json.JSONDecodeError):
                continue
            if v.get("review"):                      # 复盘记录不是倾向, 不能顶掉真正的倾向; 只统计原因标签
                for k_, c_ in v["review"].items():
                    causes[f"{'让球' if k_ == 'ah' else '大小球'}:{c_}"] = causes.get(f"{'让球' if k_ == 'ah' else '大小球'}:{c_}", 0) + 1
                continue
            mid_ = r["match_id"]
            if mid_ not in ko_cache:
                try:
                    ko_cache[mid_] = _kickoff(mid_)
                except Exception:  # noqa: BLE001
                    ko_cache[mid_] = None
            ko_ = ko_cache[mid_]
            if ko_ and r.get("created_at") and calendar.timegm(r["created_at"].timetuple()) >= ko_:
                late_n += 1                          # 开赛后才发出的结论不是预测, 不进命中率统计
                continue
            v["_at"] = (r["created_at"] + timedelta(hours=8)).strftime("%m-%d %H:%M") if r.get("created_at") else None
            last[mid_] = v
        dist = {"ah": {}, "ou": {}}
        ah_rows: List[Dict[str, Any]] = []
        ou_rows: List[Dict[str, Any]] = []
        by_strength: Dict[str, List[Dict[str, Any]]] = {}      # 强度 -> 已结算的让球倾向(看"微弱倾向"到底有没有用)
        by_ev: Dict[str, List[Dict[str, Any]]] = {}            # "让球 2类一致/0类相反" -> 已结算(验证"几类证据一致"是否真有区分度)
        clv = {"favorable": 0, "unfavorable": 0, "flat": 0}
        pending = no_snap = 0
        detail: List[Dict[str, Any]] = []
        for mid, v in last.items():
            for k in ("ah", "ou"):
                dist[k][v.get(k) or "无"] = dist[k].get(v.get(k) or "无", 0) + 1
            snap = v.get("snap") or {}
            if not snap:
                no_snap += 1
                continue
            sc = _score(cur, mid)
            if sc is None:
                pending += 1
                continue
            item: Dict[str, Any] = {"matchId": mid, "score": f"{sc[0]}-{sc[1]}", "at": v.get("_at")}
            ah, ahs = v.get("ah"), snap.get("ah") or {}
            if ah in ("上盘", "下盘") and ahs:
                res = edge.settle_ah(ah, ahs.get("line"), ahs.get("home"), ahs.get("away"), sc[0], sc[1])
                if res:
                    ah_rows.append(res)
                    by_strength.setdefault(v.get("ah_s") or "未标强度", []).append(res)
                    _ev_bucket(by_ev, "让球", v, "ah", res)
                    item["ah"] = {"pick": ah, "line": ahs.get("line"), **res}
                    close = _closing_line(cur, mid)
                    entry = ahs.get("line")
                    if close is not None and entry is not None and float(entry) != 0 and (float(close) > 0) == (float(entry) > 0):
                        d = abs(float(close)) - abs(float(entry))       # >0: 盘口向上盘方向加深
                        fav = d > 1e-9 if ah == "上盘" else d < -1e-9
                        unf = d < -1e-9 if ah == "上盘" else d > 1e-9
                        clv["favorable" if fav else "unfavorable" if unf else "flat"] += 1
            ou, ous = v.get("ou"), snap.get("ou") or {}
            if ou in ("大球", "小球") and ous:
                res = edge.settle_ou(ou, ous.get("line"), ous.get("over"), ous.get("under"), sc[0], sc[1])
                if res:
                    ou_rows.append(res)
                    _ev_bucket(by_ev, "大小球", v, "ou", res)
                    item["ou"] = {"pick": ou, "line": ous.get("line"), **res}
            detail.append(item)
    return {"days": days, "matches": len(last), "distribution": dist, "settledAh": edge.tally(ah_rows),
            "settledOu": edge.tally(ou_rows), "ahByStrength": {k: edge.tally(rs) for k, rs in by_strength.items()}, "byEvidence": {k: edge.tally(rs) for k, rs in sorted(by_ev.items())}, "lineMove": clv, "pending": pending, "noSnapshot": no_snap, "lateExcluded": late_n, "reviewCauses": causes,
            "note": "以倾向发出时的盘口/水位结算(半赢半输按 0.5 计命中,ROI 为每单位本金);lineMove=倾向发出后到终盘,盘口是否朝倾向方向走(favorable)。"
                    "只有部署该功能之后产生、带盘口快照的倾向才会被结算。", "detail": detail[-30:]}


_HIT = {"全赢": "命中", "赢半": "命中", "输半": "未中", "全输": "未中", "走水": "走水", "走": "走水"}


def _pick_entry(entries: List[Dict[str, Any]], ko: Optional[float]):
    """开赛前最后一次给出的结论; 开赛前没有就取最后一次并标记 late(开赛后才发出的不是预测, 不参与结算)。"""
    pre = [e for e in entries if ko is None or e.get("ts") is None or e["ts"] < ko]
    if pre:
        return pre[-1], False
    return entries[-1], True


def verdict_cards(user_id: int, match_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """同赔列表页用: 每场的让球/大小球结论, 取开赛前最后一次; 比赛有比分时按倾向发出时的盘口与水位结算。只读库。
    开赛后才发出的结论标记 late=True 且不结算(那时结果可能已经知道, 或是滚球中)。
    返回字段: pick, strength, at, line(倾向所在队的让球数或大小球线), pickHome(让球), result(命中/未中/走水), word, late。"""
    from . import repository as store
    from api_football.injuries import _kickoff
    latest = store.latest_verdicts(user_id, match_ids)
    out: Dict[str, Dict[str, Any]] = {}
    if not latest:
        return out
    with get_db() as conn:
        cur = conn.cursor()
        for mid, d in latest.items():
            sc = _score(cur, mid)
            try:
                ko = _kickoff(mid)
            except Exception:  # noqa: BLE001
                ko = None
            card: Dict[str, Any] = {}
            for k, entries in d.items():
                v, late = _pick_entry(entries, ko)
                snap = v.get("snap") or {}
                if k == "bet":
                    b = v["bet"]
                    item = {"pick": b["pick"], "market": b["market"], "line": b["line"], "water": b["water"], "level": b.get("level"),
                            "book": b.get("book"), "at": v.get("at")}
                    base_ = _f((snap.get("ah") or {}).get("line"))
                    if b["market"] == "让球" and base_:
                        item["pickHome"] = (b["pick"] == "上盘") == (base_ > 0)
                    if late:
                        item["late"] = True
                    elif sc is not None:
                        res = edge.settle_bet(b, (snap.get("ah") or {}).get("line"), sc[0], sc[1])
                        if res:
                            item["word"], item["result"], item["units"] = res["word"], _HIT.get(res["word"]), res["units"]
                    card[k] = item
                    continue
                item: Dict[str, Any] = {"pick": v["pick"], "strength": v.get("strength"), "at": v.get("at")}
                if late:
                    item["late"] = True
                line = _f(snap.get("line"))
                if k == "ah" and v["pick"] in ("上盘", "下盘") and line is not None and line != 0:
                    pick_home = (v["pick"] == "上盘") == (line > 0)          # snap 盘口正=主让
                    item["pickHome"] = pick_home
                    item["line"] = -line if pick_home else line             # 倾向所在队的让球数(负=让球, 正=受让)
                    if sc is not None and not late:
                        res = edge.settle_ah(v["pick"], line, snap.get("home"), snap.get("away"), sc[0], sc[1])
                        if res:
                            item["word"], item["result"] = res["word"], _HIT.get(res["word"])
                elif k == "ou" and v["pick"] in ("大球", "小球") and line is not None:
                    item["line"] = line
                    if sc is not None and not late:
                        res = edge.settle_ou(v["pick"], line, snap.get("over"), snap.get("under"), sc[0], sc[1])
                        if res:
                            item["word"], item["result"] = res["word"], _HIT.get(res["word"])
                card[k] = item
            if sc is not None:
                card["score"] = f"{sc[0]}-{sc[1]}"
            out[mid] = card
    return out
