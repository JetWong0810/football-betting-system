"""推特账号排行榜: 把推荐项合成"投注", 统计命中率、盘路、连输连赢、盈亏。

投注(bet)的口径:
- 一张投注单里有多场(串关)=一次投注, 全部猜中才算赢; 文字帖里点名的不同比赛各算一次投注。
- 同一场比赛在同一个帖子里推了几个玩法=一次"且"的投注, 全部猜中才算赢。
- 手动判定整条帖子(卡片上的"结算")=这条帖子算一次投注, 以手动结果为准; 榜单里也可以对单次投注手动结算(优先于自动判定)。
- 含系统判不了的玩法(角球、球员数据等)或没对上比赛的投注 => "待结算", 不计入统计, 等手动结算。
- 被作者删除的帖子照常保留并计入统计(账号常会删掉没中的), 榜单里单独标注; 同一账号重复发布的同一投注(连续重复帖、赛后转发)只留一次; 赛后发布的不进榜单。赢半算赢, 输半算输; 走水不计入命中率, 也不打断连赢连输。
阿闯不参与。
"""
from __future__ import annotations

import calendar
import json
import math
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from database import get_db
from tweet_picks import SKIP_ACCOUNTS, pick_text

DDL = """CREATE TABLE IF NOT EXISTS tweet_bet_manual (
  post_id VARCHAR(32) NOT NULL,
  bet_key VARCHAR(80) NOT NULL,
  result VARCHAR(8) NOT NULL COMMENT 'hit/hhit/push/hmiss/miss',
  manual_at DATETIME NOT NULL,
  PRIMARY KEY (post_id, bet_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""
_ready = False
RESULTS = ("hit", "hhit", "push", "hmiss", "miss")
VALID_MANUAL = RESULTS + ("void",)       # void=作废: 手动作废的投注不参与任何统计
WIN, LOSS = ("hit", "hhit"), ("miss", "hmiss")
DEFAULT_ODDS = 1.9            # 没写赔率按 0.9 水位
_ZH = {"hit": "赢", "hhit": "赢半", "push": "和", "hmiss": "输半", "miss": "输", "pending": "待结果", "manual": "待结算", "late": "赛后发布", "void": "作废"}


def ensure_tables() -> None:
    global _ready
    if _ready:
        return
    import tweet_picks
    tweet_picks.ensure_tables()
    with get_db() as conn:
        conn.cursor().execute(DDL)
    _ready = True


def set_bet_manual(post_id: str, bet_key: str, result: Optional[str]) -> bool:
    """榜单里对单次投注手动结算; bet_key=='POST' 表示整条帖子(与卡片上的结算同一个)。result 为 None 取消。帖子不存在返回 False。"""
    ensure_tables()
    if result is not None and result not in VALID_MANUAL:
        raise ValueError("result 无效")
    if bet_key == "POST":
        import tweet_feed
        return tweet_feed.set_manual_result(post_id, result)
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM tweet_posts WHERE post_id=%s", (post_id,))
        if not cur.fetchone():
            return False
        if result is None:
            keys = {bet_key[:80]}
            cur.execute("SELECT * FROM tweet_picks WHERE post_id=%s", (post_id,))
            for p in cur.fetchall() or []:                         # 早期的记录可能挂在对上比赛后的标识上, 一并取消
                if _name_key(p) == bet_key and _fix_key(p):
                    keys.add(_fix_key(p)[:80])
            cur.execute("DELETE FROM tweet_bet_manual WHERE post_id=%s AND bet_key IN (%s)" % ("%s", ",".join(["%s"] * len(keys))), (post_id, *keys))
        else:
            cur.execute("INSERT INTO tweet_bet_manual (post_id, bet_key, result, manual_at) VALUES (%s,%s,%s,UTC_TIMESTAMP()) "
                        "ON DUPLICATE KEY UPDATE result=VALUES(result), manual_at=UTC_TIMESTAMP()", (post_id, bet_key[:80], result))
    return True


# ---------------------------------------------------------------- 合成投注
def _num(x: Any) -> Optional[float]:
    try:
        return float(x) if x is not None else None
    except (TypeError, ValueError):
        return None


def _slip_info(image_zh: Optional[str]) -> Tuple[int, Optional[float]]:
    """(投注单里最多的场数, 该单的总赔率)。"""
    best_n, odds = 0, None
    try:
        for x in (json.loads(image_zh) if image_zh else []):
            sl = x.get("slip") if isinstance(x, dict) else None
            if sl:
                n = len(sl.get("legs") or [])
                if n > best_n:
                    best_n, odds = n, _num(sl.get("totalOdds"))
    except json.JSONDecodeError:
        pass
    return best_n, odds


def _leg_state(p: Dict[str, Any]) -> str:
    if p["status"] == "unsupported" and p["pre_match"] == 0:           # 判不了的玩法, 但对上了比赛, 发帖时已开赛 => 赛后发布
        return "late"
    if p["status"] in ("unsupported", "unmatched"):
        return "manual"
    if p["status"] == "new":
        return "pending"
    if p["pre_match"] == 0:
        return "late"
    if p["result"] == "pending":
        return "pending"
    return "void" if p["result"] == "void" else p["result"]


def _sane_odds(o: Optional[float], market: str) -> Optional[float]:
    """模型读票面时会把 1.35 读成 135。普通玩法(胜平负/大小/让球/双方进球)赔率不会超过 20, 超过的当作小数点丢了(>=100 就除 100), 还不合理就不用。组合玩法放宽到 100。"""
    if not o or o <= 1:
        return None
    cap = 100 if market in ("combo", "other") else 20
    if o <= cap:
        return o
    if o >= 100 and 1 < o / 100 <= cap:
        return round(o / 100, 3)
    return None


def _multiplier(res: str, odds: Optional[float]) -> float:
    o = odds if odds and odds > 1 else DEFAULT_ODDS
    return {"hit": o, "hhit": 1 + 0.5 * (o - 1), "push": 1.0, "hmiss": 0.5, "miss": 0.0}[res]


def _combine(legs: List[Dict[str, Any]], slip_odds: Optional[float]) -> Tuple[str, float]:
    """已全部出结果的各腿 -> (结果, 倍数)。void 的腿当作不存在, push 的腿倍数 1。"""
    live = [l for l in legs if l["state"] in RESULTS]
    if not live:
        return "void", 1.0
    m = 1.0
    for l in live:
        m *= _multiplier(l["state"], l["odds"])
    states = [l["state"] for l in live]
    if len(legs) == 2 and len(live) == 2 and any(x in WIN for x in states) and any(x in LOSS for x in states):
        return "push", 1.0                              # 一张投注单/一条推荐里只有 2 个选择, 一赢一输 -> 算和(用户的规则)
    if "miss" in states:
        res = "miss"
    elif "hmiss" in states:
        res = "hmiss"
    elif all(s == "push" for s in states):
        res = "push"
    elif "hhit" in states:
        res = "hhit"
    else:
        res = "hit"
    if res == "hit" and slip_odds and len(live) == len(legs) and len(legs) > 1:
        m = slip_odds                                   # 全中的串关, 倍数以票面总赔率为准
    return res, m


def _load(account: Optional[str]) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[Dict[str, Any]]], Dict[Tuple[str, str], str]]:
    ensure_tables()
    ph = ",".join(["%s"] * len(SKIP_ACCOUNTS))
    args: List[Any] = list(sorted(SKIP_ACCOUNTS))
    acct_sql = ""
    if account:
        acct_sql = " AND p.account=%s"
        args.append(account)
    else:                                                           # 不指定账号时只统计当前在抓取的账号(已移除的账号不再出现在榜单和汇总里, 数据保留在库里)
        import tweet_feed
        act = [a for a in tweet_feed.accounts() if a not in SKIP_ACCOUNTS]
        if not act:
            return {}, {}, {}
        acct_sql = " AND p.account IN (%s)" % ",".join(["%s"] * len(act))
        args.extend(act)
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(f"SELECT p.post_id, p.account, p.posted_at, p.image_zh, p.manual_result, p.deleted_at FROM tweet_posts p "
                    f"WHERE p.is_bet=1 AND p.account NOT IN ({ph}){acct_sql} AND (p.manual_result IS NOT NULL OR EXISTS (SELECT 1 FROM tweet_picks t WHERE t.post_id=p.post_id))", tuple(args))
        posts = {r["post_id"]: r for r in (cur.fetchall() or [])}
        picks: Dict[str, List[Dict[str, Any]]] = {}
        if posts:
            ids = list(posts)
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                cur.execute("SELECT * FROM tweet_picks WHERE post_id IN (%s) ORDER BY post_id, idx" % ",".join(["%s"] * len(chunk)), tuple(chunk))
                for r in cur.fetchall() or []:
                    picks.setdefault(r["post_id"], []).append(r)
        cur.execute("SELECT post_id, bet_key, result FROM tweet_bet_manual")
        man = {(r["post_id"], r["bet_key"]): r["result"] for r in (cur.fetchall() or [])}
    return posts, picks, man


def _name_key(p: Dict[str, Any]) -> str:
    """一场比赛的稳定标识(用中文队名)。投注的 bet_key 用它, 手动结算的记录挂在它上面, 不会因为后来对上了真实比赛而变掉。
    英文名是模型猜的, 同一场不同帖子里常常拼法不一样, 所以不用。"""
    return "M:" + re.sub(r"\s+", "", f"{p.get('home') or p.get('home_en') or ''}|{p.get('away') or p.get('away_en') or ''}").lower()


def _fix_key(p: Dict[str, Any]) -> Optional[str]:
    """对上真实比赛后的标识; 只用来认"同一场"(去重、合并), 以及兼容早期挂在它上面的手动结算记录。"""
    return f"M:{p.get('fixture_src') or ''}{p['fixture_id']}" if p.get("fixture_id") else None


def _leg_dict(p: Dict[str, Any]) -> Dict[str, Any]:
    sc = p["score_h1"] if p["period"] == "h1" else p["score_full"]
    st = _leg_state(p)
    line = None if p["line"] is None else float(p["line"])
    desc = (p.get("play_desc") or "").strip()
    nk, fk = _name_key(p), _fix_key(p)

    def sig(mk: Optional[str]) -> Optional[tuple]:
        if mk is None:
            return None
        if p["status"] != "unsupported" and p["market"] != "combo":
            return (mk, p["market"], p["scope"], p["period"], p["side"], line)
        return (mk, "other", _num(p["odds"]) or re.sub(r"\s+", "", desc))     # 说明文字是模型写的, 同一注可能措辞不同, 所以有赔率时按赔率认重复
    return {"match": f"{p['home']} vs {p['away']}", "text": pick_text(p) if p["status"] != "unsupported" else (desc or "其他玩法"), "odds": _sane_odds(_num(p["odds"]), p["market"]),
            "score": sc, "state": st, "stateZh": ("比赛无效" if st == "void" else _ZH.get(st, st)), "sport": p["sport"], "ko": p["kickoff"], "koBj": __import__("tweet_picks").ko_bj(p),
            "_key": nk, "_fx": fk, "_sig": sig(nk), "_sigfx": sig(fk)}


def build_bets(account: Optional[str] = None) -> List[Dict[str, Any]]:
    posts, picks, man = _load(account)
    bets: List[Dict[str, Any]] = []

    def finish(post: Dict[str, Any], key: str, legs: List[Dict[str, Any]], slip_odds: Optional[float], manual: Optional[str], source: str) -> None:
        kos = [l["ko"] for l in legs if l.get("ko")]
        ts = max(kos) if kos else post["posted_at"]
        if manual == "void":
            state, mult = "void", 0.0                                  # 手动作废: 不参与统计
        elif manual:
            state, mult = manual, _multiplier(manual, slip_odds if len(legs) > 1 else (legs[0]["odds"] if legs else None))
            if slip_odds and manual == "hit" and len(legs) > 1:
                mult = slip_odds
        else:
            sts = [l["state"] for l in legs]
            if "late" in sts:
                state, mult = "late", 0.0
            elif "manual" in sts:
                state, mult = "manual", 0.0
            elif "pending" in sts:
                state, mult = "pending", 0.0
            else:
                state, mult = _combine(legs, slip_odds)
        sports = {l["sport"] for l in legs}
        odds_list = [l["odds"] for l in legs if l["odds"]]
        total = slip_odds if (slip_odds and len(legs) > 1) else (None if not odds_list else (odds_list[0] if len(legs) == 1 or len(odds_list) == 1 else round(math.prod(odds_list), 2)))
        match_names = list(dict.fromkeys(l["match"] for l in legs))
        sig_name = tuple(sorted((repr(l["_sig"]) for l in legs))) or (("POST", post["post_id"]),)
        sig_fx = tuple(sorted((repr(l["_sigfx"]) for l in legs))) if legs and all(l["_sigfx"] for l in legs) else None      # 每一腿都对上了真实比赛才有
        bets.append({"postId": post["post_id"], "betKey": key, "account": post["account"], "ts": ts, "posted": post["posted_at"], "sig_name": sig_name, "sig_fx": sig_fx,
                     "sport": (sports.pop() if len(sports) == 1 else "mixed"),
                     "title": match_names[0] if len(match_names) == 1 else f"{len(match_names)}场串关", "legs": [{k: v for k, v in l.items() if not k.startswith("_") and k != "ko"} for l in legs],
                     "odds": total, "state": state, "stateZh": _ZH.get(state, state), "mult": mult, "source": source, "deleted": bool(post.get("deleted_at"))})

    def lookup(pid: str, key: str, legs: List[Dict[str, Any]]) -> Optional[str]:
        for k in [key] + sorted({l["_fx"] for l in legs if l["_fx"]}):      # 早期的手动结算记录可能挂在对上比赛后的标识上, 都认
            if (pid, k) in man:
                return man[(pid, k)]
        return None

    for pid, post in posts.items():
        legs = [_leg_dict(p) for p in picks.get(pid, [])]
        slip_n, slip_odds = _slip_info(post["image_zh"])
        if post["manual_result"]:                                   # 整条帖子手动判定: 这条帖子算一次投注
            finish(post, "POST", legs, slip_odds, post["manual_result"], "post")
            continue
        groups: Dict[str, List[Dict[str, Any]]] = {}
        fx_first: Dict[str, str] = {}
        for lg in legs:
            k = lg["_key"]
            if lg["_fx"]:                                           # 同一张帖子里中文队名写法不同、但对上了同一场真实比赛的, 并成一组
                k = fx_first.setdefault(lg["_fx"], k)
            groups.setdefault(k, []).append(lg)
        if slip_n >= 2 and len(groups) >= 2:                        # 一张投注单里的多场: 串关, 一次投注
            m = lookup(pid, "P", legs)
            finish(post, "P", legs, slip_odds, m, "bet" if m else "auto")
        else:
            for key, g in groups.items():
                m = lookup(pid, key, g)
                finish(post, key, g, slip_odds if len(groups) == 1 and slip_n >= 1 else None, m, "bet" if m else "auto")
    bets = _dedupe(bets)
    return [b for b in bets if b["state"] != "late"]                  # 赛后发布的(没被手动结算的)不进榜单


def _dedupe(bets: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """同一账号对同一场(组)比赛、同样选项的重复投注只留一次: 连续发的重复帖、赛后转发/重发都算重复。
    "同样"有两种认法, 任一相同就算重复: 中文队名+选项相同; 或者都对上了同一场真实比赛、选项相同(队名写法不一样也能认出来)。
    留哪一条: 有手动结算的优先(别丢掉你已经判过的), 其次最早发的。"""
    parent = list(range(len(bets)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    seen: Dict[Tuple[str, str, Tuple[str, ...]], int] = {}
    for i, b in enumerate(bets):
        for kind, sg in (("n", b["sig_name"]), ("f", b["sig_fx"])):
            if sg is None:
                continue
            k = (b["account"], kind, sg)
            if k in seen:
                parent[find(i)] = find(seen[k])
            else:
                seen[k] = i
    comps: Dict[int, List[Dict[str, Any]]] = {}
    for i, b in enumerate(bets):
        comps.setdefault(find(i), []).append(b)
    return [min(g, key=lambda b: (0 if b["source"] != "auto" else 1, b["posted"])) for g in comps.values()]


# ---------------------------------------------------------------- 统计
def _streaks(seq: List[str]) -> Dict[str, Any]:
    """seq: 按时间升序的 'W'/'L'。返回当前连续、最长连输、最长连赢。"""
    max_l = max_w = run = 0
    prev = None
    for s in seq:
        run = run + 1 if s == prev else 1
        prev = s
        if s == "L":
            max_l = max(max_l, run)
        else:
            max_w = max(max_w, run)
    return {"cur": ({"type": prev, "len": run} if seq else None), "maxLoss": max_l, "maxWin": max_w}


def _rate(win: int, loss: int) -> Optional[float]:
    return round(win * 100.0 / (win + loss), 1) if win + loss else None


def stats(bets: List[Dict[str, Any]], stake: float = 100.0, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or datetime.utcnow()
    done = sorted([b for b in bets if b["state"] in RESULTS], key=lambda b: b["ts"])
    nopush = [b for b in done if b["state"] != "push"]

    def win_loss(items: List[Dict[str, Any]]) -> Tuple[int, int]:
        return sum(1 for b in items if b["state"] in WIN), sum(1 for b in items if b["state"] in LOSS)

    def window(days: int) -> Dict[str, Any]:
        items = [b for b in done if b["ts"] >= now - timedelta(days=days)] if days else done
        w, l = win_loss(items)
        pnl = sum(b["mult"] - 1 for b in items)
        return {"decided": w + l, "win": w, "loss": l, "push": sum(1 for b in items if b["state"] == "push"), "rate": _rate(w, l), "profit": round(pnl * stake, 1)}

    dels = [b for b in bets if b["deleted"]]                       # 作者已删除的帖子: 照常计入上面的统计, 这里单独列出来
    seq = ["W" if b["state"] in WIN else "L" for b in nopush]
    s = _streaks(seq)
    return {"d7": window(7), "d30": window(30), "all": window(0), "stake": stake,
            "sequence": [{"r": ("W" if b["state"] in WIN else ("L" if b["state"] in LOSS else "P")), "half": b["state"] in ("hhit", "hmiss")} for b in done][-15:],
            "cur": s["cur"], "maxLoss": s["maxLoss"], "maxWin": s["maxWin"],
            "del": {"n": len(dels), "win": sum(1 for b in dels if b["state"] in WIN), "loss": sum(1 for b in dels if b["state"] in LOSS),
                    "wait": sum(1 for b in dels if b["state"] in ("pending", "manual"))},
            "pending": sum(1 for b in bets if b["state"] == "pending"), "needManual": sum(1 for b in bets if b["state"] == "manual"),
            "manual": sum(1 for b in bets if b["source"] in ("bet", "post"))}


def _bj(ts: datetime) -> str:
    return (ts + timedelta(hours=8)).strftime("%m-%d %H:%M")


_POST_ZH = {"hit": "全中", "miss": "有失", "pending": "待定", "push": "和", "void": "作废"}


def _post_state(win: int, loss: int, push: int, pend: int, man: int) -> str:
    if loss:
        return "miss"
    if pend or man:
        return "pending"
    if win:
        return "hit"
    if push:
        return "push"
    return "void"


def _post_item(pid: str, g: List[Dict[str, Any]]) -> Dict[str, Any]:
    w = sum(1 for b in g if b["state"] in WIN)
    l = sum(1 for b in g if b["state"] in LOSS)
    ps = sum(1 for b in g if b["state"] == "push")
    pe = sum(1 for b in g if b["state"] == "pending")
    mn = sum(1 for b in g if b["state"] == "manual")
    vd = sum(1 for b in g if b["state"] == "void")
    st = _post_state(w, l, ps, pe, mn)
    post_dt = g[0]["posted"]
    return {"postId": pid, "time": _bj(post_dt), "ts": calendar.timegm(post_dt.timetuple()), "n": len(g) - vd,
            "win": w, "loss": l, "push": ps, "pending": pe, "manual": mn, "state": st, "stateZh": _POST_ZH[st],
            "deleted": any(b["deleted"] for b in g)}


def _post_rollup(rows: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """按帖子(同一条帖子的多场比赛)聚合: 每条帖子命中/未中几场, 整帖是全中/有失/待定。"""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for b in rows:
        groups.setdefault(b["postId"], []).append(b)
    items = [_post_item(pid, g) for pid, g in groups.items()]
    items.sort(key=lambda x: x["ts"], reverse=True)
    out = {"n": len(items), "multi": sum(1 for x in items if x["n"] > 1),
           "hit": sum(1 for x in items if x["state"] == "hit"), "miss": sum(1 for x in items if x["state"] == "miss"),
           "pending": sum(1 for x in items if x["state"] == "pending"), "push": sum(1 for x in items if x["state"] == "push"),
           "win": sum(x["win"] for x in items), "loss": sum(x["loss"] for x in items),
           "legPush": sum(x["push"] for x in items), "legPending": sum(x["pending"] for x in items),
           "legManual": sum(x["manual"] for x in items)}
    out["rate"] = _rate(out["hit"], out["miss"])
    out["avg"] = round(sum(x["n"] for x in items) / out["n"], 1) if out["n"] else 0
    return out, items


def rank(stake: float = 100.0) -> List[Dict[str, Any]]:
    """各账号一张卡: 7 天命中率排序(没有判定的排后面, 同率按判定场数多的在前)。"""
    import tweet_feed
    by: Dict[str, List[Dict[str, Any]]] = {a: [] for a in tweet_feed.accounts() if a not in SKIP_ACCOUNTS}
    for b in build_bets(None):
        by.setdefault(b["account"], []).append(b)
    out = [{"account": a, **stats(bs, stake)} for a, bs in by.items()]
    out.sort(key=lambda x: (x["d7"]["rate"] is None, -(x["d7"]["rate"] or 0), -x["d7"]["decided"], x["account"]))
    return out


def account_detail(account: str, days: int = 0, sport: str = "", deleted: bool = False, stake: float = 100.0) -> Dict[str, Any]:
    bets = build_bets(account)
    st = stats(bets, stake)
    now = datetime.utcnow()
    rows = [b for b in bets if (not days or b["ts"] >= now - timedelta(days=days)) and (not sport or b["sport"] == sport) and (not deleted or b["deleted"])]
    rows.sort(key=lambda b: b["ts"], reverse=True)
    # 盘路/连胜连输/命中率按当前筛选(时间范围+项目)重新算, 顶部大数字仍是整体的 7天/30天/全部
    done = sorted([b for b in rows if b["state"] in RESULTS], key=lambda b: b["ts"])
    nopush = [b for b in done if b["state"] != "push"]
    w, l = sum(1 for b in nopush if b["state"] in WIN), sum(1 for b in nopush if b["state"] in LOSS)
    sq = _streaks(["W" if b["state"] in WIN else "L" for b in nopush])
    post_sum, _ = _post_rollup(rows)
    _, post_items = _post_rollup(rows[:300])
    st = {**st, "sequence": [{"r": ("W" if b["state"] in WIN else ("L" if b["state"] in LOSS else "P")), "half": b["state"] in ("hhit", "hmiss"), "t": _bj(b["ts"])} for b in done][-100:],
          "cur": sq["cur"], "maxLoss": sq["maxLoss"], "maxWin": sq["maxWin"], "post": post_sum,
          "view": {"decided": w + l, "win": w, "loss": l, "rate": _rate(w, l), "profit": round(sum(b["mult"] - 1 for b in done) * stake, 1), "n": len(rows), "seqTotal": len(done)}}
    return {"account": account, "stats": st, "posts": post_items,
            "bets": [{**{k: v for k, v in b.items() if k not in ("ts", "mult", "sig_name", "sig_fx", "posted")}, "time": _bj(b["ts"]), "ts": calendar.timegm(b["ts"].timetuple())} for b in rows[:300]]}


def account_summary(account: Optional[str] = None, stake: float = 100.0) -> Dict[str, Any]:
    """帖子页顶部汇总条(与榜单同一套口径, 全部时间)。"""
    bets = build_bets(account)
    st = stats(bets, stake)["all"]
    return {"decided": st["decided"], "hit": st["win"], "miss": st["loss"], "push": st["push"], "rate": st["rate"], "profit": st["profit"], "stake": stake,
            "manual": sum(1 for b in bets if b["source"] in ("bet", "post"))}
