"""API-Football 赛前赔率(自选比赛用): /odds?fixture= 取多家公司的亚盘、大小球、胜平负, 整理成与竞彩比赛盘口块相同的结构。

接口特点(实测): 一家公司一条亚盘"阶梯"(主线上下很多条线, 每条线给两边赔率), 大小球同样; 只有当前值, 没有开盘到即时的变动。
- 亚盘 values 形如 "Home -1.25"/"Away -1.25": 数字是主队视角的让球线, "Away -1.25" 是同一条线的客队一侧(客队受让 1.25), 两边赔率成对。
- 赔率是欧洲小数赔率; 港式水位 = 赔率 - 1。
- 主线 = 两边赔率最接近的那条线。
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from .client import AfClient

logger = logging.getLogger(__name__)

CACHE_TTL = 60
PREFERRED = ("Pinnacle", "Bet365", "SBO", "1xBet", "Marathonbet", "Betfair", "William Hill", "BetVictor", "Betano")
_CACHE: Dict[int, Dict[str, Any]] = {}
_AH_RE = re.compile(r"^(Home|Away)\s*([+-]?\d+(?:\.\d+)?)$")
_OU_RE = re.compile(r"^(Over|Under)\s*(\d+(?:\.\d+)?)$")


def _f(x) -> Optional[float]:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_books(resp: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """/odds 的 response -> {公司: {ah: {raw线: (主赔率, 客赔率)}, ou: {线: (大赔率, 小赔率)}, x12: (胜, 平, 负)}}。raw 线: 正=主让(系统标准)。"""
    out: Dict[str, Dict[str, Any]] = {}
    for item in resp or []:
        for b in item.get("bookmakers") or []:
            rec: Dict[str, Any] = {"ah": {}, "ou": {}, "x12": None}
            for bet in b.get("bets") or []:
                name = bet.get("name")
                if name == "Asian Handicap":
                    pair: Dict[float, Dict[str, float]] = {}
                    for v in bet.get("values") or []:
                        m = _AH_RE.match(str(v.get("value") or "").strip())
                        o = _f(v.get("odd"))
                        if m and o and o > 1:
                            pair.setdefault(-float(m.group(2)), {})[m.group(1)] = o         # 主队视角让球线取反 -> 正=主让
                    rec["ah"] = {ln: (d["Home"], d["Away"]) for ln, d in pair.items() if "Home" in d and "Away" in d}
                elif name == "Goals Over/Under":
                    pair = {}
                    for v in bet.get("values") or []:
                        m = _OU_RE.match(str(v.get("value") or "").strip())
                        o = _f(v.get("odd"))
                        if m and o and o > 1:
                            pair.setdefault(float(m.group(2)), {})[m.group(1)] = o
                    rec["ou"] = {ln: (d["Over"], d["Under"]) for ln, d in pair.items() if "Over" in d and "Under" in d}
                elif name == "Match Winner":
                    d = {v.get("value"): _f(v.get("odd")) for v in bet.get("values") or []}
                    if all(d.get(k) for k in ("Home", "Draw", "Away")):
                        rec["x12"] = (d["Home"], d["Draw"], d["Away"])
            if rec["ah"] or rec["ou"] or rec["x12"]:
                out[b.get("name") or str(b.get("id"))] = rec
    return out


def main_line(ladder: Dict[float, Tuple[float, float]]) -> Optional[Tuple[float, float, float]]:
    """阶梯里两边赔率最接近的一条 -> (线, 第一边赔率, 第二边赔率)。"""
    if not ladder:
        return None
    ln = min(ladder, key=lambda k: (abs(ladder[k][0] - ladder[k][1]), abs(k)))
    return ln, ladder[ln][0], ladder[ln][1]


def fetch(fixture_id: int, force: bool = False) -> Dict[str, Any]:
    hit = _CACHE.get(fixture_id)
    if hit and not force and time.time() - hit["fetchedAt"] < CACHE_TTL:
        return dict(hit, cached=True)
    c = AfClient()
    try:
        r = c.get("/odds", {"fixture": fixture_id})
    except Exception as e:  # noqa: BLE001
        logger.warning("赔率抓取失败 %s: %s", fixture_id, e)
        return {"ok": False, "reason": "error"}
    finally:
        c.close()
    resp = r.get("response") or []
    books = parse_books(resp)
    out = {"ok": bool(books), "reason": None if books else "no_odds", "fetchedAt": time.time(), "books": books,
           "update": (resp[0].get("update") if resp else None)}
    if books:
        _CACHE[fixture_id] = out
    return out


def ordered(books: Dict[str, Dict[str, Any]], key: str) -> List[str]:
    names = [n for n in PREFERRED if n in books and books[n].get(key)]
    names += [n for n in books if n not in names and books[n].get(key)]
    return names


_AH_WORDS = {0.25: "平手/半球", 0.5: "半球", 0.75: "半球/一球", 1.0: "一球", 1.25: "一球/球半", 1.5: "球半", 1.75: "球半/两球", 2.0: "两球",
             2.25: "两球/两球半", 2.5: "两球半", 2.75: "两球半/三球", 3.0: "三球"}


def _ah_text(raw: float) -> str:
    return "平手" if raw == 0 else _AH_WORDS.get(abs(raw), "")


IMBALANCE = 1.6          # 一条线两边赔率之比超过它, 多半是该公司这条线没有正常报价(如交易所的异常价), 不拿来当主线


def _line_for(ladder: Dict[float, Tuple[float, float]], ref: Optional[float]) -> Optional[Tuple[float, float, float]]:
    """优先取与参考线(Pinnacle 主线)相同的那条, 没有再取两边赔率最接近的; 这样各家公司比的是同一条线。两边赔率严重失衡的返回 None。"""
    if ref is not None and ref in ladder:
        got = (ref, ladder[ref][0], ladder[ref][1])
    else:
        got = main_line(ladder)
    if got and max(got[1], got[2]) / min(got[1], got[2]) > IMBALANCE:
        return None
    return got


def to_market_inputs(books: Dict[str, Dict[str, Any]], limit: int = 7) -> Dict[str, List[Dict[str, Any]]]:
    """转成竞彩盘口块用的结构: asian / euro / ou 公司列表(初=即时, 因为接口没有开盘)。水位 = 赔率 - 1(港式)。"""
    asian, euro, ou = [], [], []
    ref_ah = (main_line(books["Pinnacle"]["ah"]) or (None,))[0] if "Pinnacle" in books and books["Pinnacle"].get("ah") else None
    ref_ou = (main_line(books["Pinnacle"]["ou"]) or (None,))[0] if "Pinnacle" in books and books["Pinnacle"].get("ou") else None
    for n in ordered(books, "ah")[:limit]:
        got = _line_for(books[n]["ah"], ref_ah)
        if not got:
            continue
        ln, h, a = got
        cur = {"home": round(h - 1, 3), "handicap": ln, "handicapText": _ah_text(ln), "away": round(a - 1, 3)}
        asian.append({"bookmaker": n, "initial": dict(cur), "current": dict(cur), "src_af": True})
    for n in [n for n in PREFERRED if n in books and books[n].get("x12")][:limit]:
        w, d, l = books[n]["x12"]
        cur = {"win": w, "draw": d, "lose": l}
        euro.append({"bookmaker": n, "initial": dict(cur), "current": dict(cur), "src_af": True})
    for n in ordered(books, "ou")[:limit]:
        got = _line_for(books[n]["ou"], ref_ou)
        if not got:
            continue
        ln, o, u = got
        cur = {"line": ln, "over": round(o - 1, 3), "under": round(u - 1, 3)}
        ou.append({"bookmaker": n, "initial": dict(cur), "current": dict(cur), "src_af": True})
    return {"asian": asian, "euro": euro, "ou": ou, "primary": "Pinnacle" if "Pinnacle" in books else (asian[0]["bookmaker"] if asian else "Bet365")}


def _fair_pair(a: float, b: float) -> Tuple[float, float]:
    ia, ib = 1 / a, 1 / b
    return ia / (ia + ib), ib / (ia + ib)


def ladder_text(books: Dict[str, Dict[str, Any]], home: str, away: str, span: float = 0.75) -> str:
    """【各线实际水位】: 以 Pinnacle 每条线两边赔率去水后的概率为公平价, 列出主线上下 span 球内各线、各家公司里最好的价格和相对 Pinnacle 的期望。
    和【最优价】同一口径(粗估, 忽略半赢半输/走水), 区别是这里每条线都有实际水位, 次盘口(如 0 与 +0.25)可以直接比较。"""
    pin = books.get("Pinnacle")
    if not pin:
        return ""
    out: List[str] = []

    def best(kind: str, ln: float, idx: int) -> Optional[Tuple[float, str]]:
        cands = [(b[kind][ln][idx], n) for n, b in books.items() if ln in b.get(kind, {})]
        return max(cands) if cands else None

    ref = main_line(pin["ah"]) if pin.get("ah") else None
    if ref:
        rows = []
        for ln in sorted(pin["ah"]):
            if abs(ln - ref[0]) > span + 1e-9:
                continue
            ph, pa = _fair_pair(*pin["ah"][ln])
            bh, ba = best("ah", ln, 0), best("ah", ln, 1)
            nm = f"{home}让{ln:g}" if ln > 0 else ("平手" if ln == 0 else f"{home}受{abs(ln):g}")
            rows.append(f"  {nm}{'(主线)' if ln == ref[0] else ''}: 买{home}最优 {bh[0] - 1:.2f}({bh[1]}) 期望 {ph * bh[0] * 100 - 100:+.1f}%"
                        f" | 买{away}最优 {ba[0] - 1:.2f}({ba[1]}) 期望 {pa * ba[0] * 100 - 100:+.1f}%")
        out.append("【各线实际水位·亚盘】(港式水位;期望以 Pinnacle 该线去水概率为公平价粗估,忽略半赢半输/走水;只有这个接口里有的公司)\n" + "\n".join(rows))
    ref = main_line(pin["ou"]) if pin.get("ou") else None
    if ref:
        rows = []
        for ln in sorted(pin["ou"]):
            if abs(ln - ref[0]) > span + 1e-9:
                continue
            po, pu = _fair_pair(*pin["ou"][ln])
            bo, bu = best("ou", ln, 0), best("ou", ln, 1)
            rows.append(f"  {ln:g} 线{'(主线)' if ln == ref[0] else ''}: 买大最优 {bo[0] - 1:.2f}({bo[1]}) 期望 {po * bo[0] * 100 - 100:+.1f}%"
                        f" | 买小最优 {bu[0] - 1:.2f}({bu[1]}) 期望 {pu * bu[0] * 100 - 100:+.1f}%")
        out.append("【各线实际水位·大小球】(同上口径)\n" + "\n".join(rows))
    return "\n".join(out)
