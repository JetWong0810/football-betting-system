"""公众号盘路报表: 把每场比赛的推荐折成"推荐方向的亚盘结果 + 大小球结果", 并按固定注额/水位算盈亏。

只读计算, 不写库(现算, 不存):
- 亚盘线: Bet365 终盘(标准: 负=主让); 作者/推测给了亚盘线(market=ah 且有 line)时用推荐里的线。
- 推荐方向: spf/dc/ah 的主客方(home/home_draw=主, away/away_draw=客); 平局推荐没有方向, 不算亚盘。
- 大小球线: 库内 Bet365 最后一档(缺则澳门/Pinnacle); 没有线的比赛不算。大球列只看"大"那一边。
- 大小球盈亏只算推荐了大/小球的比赛(按推荐方向), 亚盘盈亏算所有有方向且有线的比赛。
- 发布晚于开赛(pre_match=0)的不计入。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from database import get_db
from .settle import settle_pick

SIDE = {"home": "home", "home_draw": "home", "away": "away", "away_draw": "away"}
LBL = {"hit": "赢", "hhit": "赢半", "push": "走水", "hmiss": "输半", "miss": "输", "void": "-", "pending": "待结算"}
ORIG = {"hit": "命中", "hhit": "赢半", "push": "走水", "hmiss": "输半", "miss": "未中", "void": "无法结算", "pending": "待结算"}
PNL = {"hit": 1.0, "hhit": 0.5, "push": 0.0, "hmiss": -0.5, "miss": -1.0}   # 单位: 赢=+水位, 输=-1
MARKET = {"spf": "", "dc": "", "rqspf": "竞彩让球 ", "ah": "亚盘 ", "ou": "", "score": "比分 "}
SEL = {"home": "主胜", "away": "客胜", "draw": "平", "home_draw": "主或平", "away_draw": "客或平", "over": "大球", "under": "小球"}


def _f(x) -> Optional[float]:
    return None if x is None else float(x)


def _pnl(res: str, stake: float, water: float) -> float:
    u = PNL.get(res)
    if u is None:
        return 0.0
    return round(stake * (u * water if u > 0 else u), 2)


def _pick_text(p: Dict[str, Any]) -> str:
    base = SEL.get(p["selection"], p["selection"])
    if p["market"] == "ah":
        return f"{'主' if p['selection'] == 'home' else '客'} {p['line'] or ''}".strip()
    if p["market"] == "ou":
        return f"{base} {p['line'] or ''}".strip()
    return MARKET.get(p["market"], "") + base


def _ou_line(cur, match_id: str) -> Optional[float]:
    for t, co in (("jczq_ou_ticks", "Bet365"), ("odds500_ou_ticks", "Pinnacle"), ("odds500_ou_ticks", "澳门"),
                  ("jczq_ou_ticks", "Pinnacle")):
        cur.execute(f"SELECT line FROM {t} WHERE match_id=%s AND company=%s ORDER BY tick_time DESC LIMIT 1", (match_id, co))
        r = cur.fetchone()
        if r and r.get("line") is not None:
            return float(r["line"])
    return None


def account_report(wxid: str, stake: float = 1000.0, water: float = 0.9) -> Dict[str, Any]:
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT p.article_id, p.match_id, p.market, p.line, p.selection, p.explicit, p.strength, p.result, "
            "a.publish_time, m.league_name, m.home_team_name h, m.away_team_name aw, m.home_score hs, m.away_score s2, "
            "m.match_timestamp FROM wx_article_pick p JOIN wx_article a ON a.id=p.article_id "
            "JOIN matches m ON m.match_id=p.match_id WHERE p.wxid=%s AND p.pre_match=1 "
            "AND m.home_score IS NOT NULL AND m.away_score IS NOT NULL ORDER BY m.match_timestamp, p.id", (wxid,))
        rows = list(cur.fetchall() or [])
        by: Dict[str, Dict[str, Any]] = {}
        for r in rows:
            by.setdefault(r["match_id"], {"r": r, "picks": []})["picks"].append(r)
        out: List[Dict[str, Any]] = []
        for mid, g in by.items():
            r0, picks = g["r"], g["picks"]
            hs, aws = int(r0["hs"]), int(r0["s2"])
            cur.execute("SELECT close_handicap FROM jczq_ah_history WHERE match_id=%s AND company LIKE 'Bet365%%' "
                        "AND close_handicap IS NOT NULL LIMIT 1", (mid,))
            ar = cur.fetchone()
            ah_line = float(ar["close_handicap"]) if ar else None
            side = None
            for p in picks:
                if p["market"] == "ah" and p["line"] not in (None, ""):
                    try:
                        ah_line = float(str(p["line"]).replace("＋", "+").replace("－", "-"))
                    except ValueError:
                        pass
                if side is None and SIDE.get(p["selection"]) and p["market"] in ("spf", "dc", "ah"):
                    side = SIDE[p["selection"]]
            ah_res = settle_pick("ah", ah_line, side, hs, aws) if side and ah_line is not None else None
            ou_line = _ou_line(cur, mid)
            over_res = settle_pick("ou", ou_line, "over", hs, aws) if ou_line is not None else None
            ou_pick = next((p for p in picks if p["market"] == "ou"), None)
            ou_pick_res = settle_pick("ou", ou_line, ou_pick["selection"], hs, aws) if ou_pick and ou_line is not None else None
            def _orig(p):
                if p["market"] == "ou" and ou_line is not None and p["result"] in ("void", "pending"):
                    return ORIG.get(settle_pick("ou", ou_line, p["selection"], hs, aws), "-")   # 作者没给线: 用库内终盘线补算
                return ORIG.get(p["result"], p["result"])
            out.append({
                "matchId": mid, "date": r0["publish_time"].strftime("%m-%d"), "league": r0["league_name"],
                "home": r0["h"], "away": r0["aw"], "score": f"{hs}-{aws}",
                "picks": [{"text": _pick_text(p), "result": _orig(p),
                           "explicit": bool(p["explicit"]), "strength": p["strength"]} for p in picks],
                "side": side, "ahLine": ah_line, "ahResult": LBL.get(ah_res) if ah_res else None, "ahCode": ah_res,
                "ahPnl": _pnl(ah_res, stake, water) if ah_res else None,
                "ouLine": ou_line, "overResult": LBL.get(over_res) if over_res else None,
                "ouPickResult": LBL.get(ou_pick_res) if ou_pick_res else None,
                "ouPnl": _pnl(ou_pick_res, stake, water) if ou_pick_res else None,
            })

    def agg(key_code, key_pnl, items):
        sel = [x for x in items if x.get(key_code)]
        cnt: Dict[str, int] = {}
        for x in sel:
            cnt[x[key_code]] = cnt.get(x[key_code], 0) + 1
        pnl = round(sum(x[key_pnl] for x in sel), 2)
        n = len(sel)
        return {"n": n, "counts": {LBL[k]: cnt.get(k, 0) for k in ("hit", "hhit", "push", "hmiss", "miss")},
                "pnl": pnl, "staked": stake * n, "roi": round(pnl * 100 / (stake * n), 1) if n else None}

    for x in out:
        x["ouCode"] = None
    ou_items = []
    for x in out:
        if x["ouPnl"] is not None:
            code = {v: k for k, v in LBL.items()}.get(x["ouPickResult"])
            ou_items.append({"c": code, "p": x["ouPnl"]})
    ah = agg("ahCode", "ahPnl", out)
    cnt: Dict[str, int] = {}
    for it in ou_items:
        cnt[it["c"]] = cnt.get(it["c"], 0) + 1
    ou_n = len(ou_items)
    ou_pnl = round(sum(i["p"] for i in ou_items), 2)
    ou = {"n": ou_n, "counts": {LBL[k]: cnt.get(k, 0) for k in ("hit", "hhit", "push", "hmiss", "miss")}, "pnl": ou_pnl,
          "staked": stake * ou_n, "roi": round(ou_pnl * 100 / (stake * ou_n), 1) if ou_n else None}
    explicit_only = [x for x in out if any(p["explicit"] for p in x["picks"])]
    return {"wxid": wxid, "stake": stake, "water": water, "matches": len(out), "ah": ah, "ou": ou,
            "ahExplicit": agg("ahCode", "ahPnl", explicit_only), "rows": out}
