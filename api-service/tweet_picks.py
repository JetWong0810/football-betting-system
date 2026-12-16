"""推特投注帖的推荐项: 抽取 -> 对上真实比赛 -> 赛后判定(命中/未中/走水)。

流程(都在 tweet_feed 的调度里跑, 每 10 分钟一轮):
1. 抽取: 对已判定"有投注内容"的帖子, 用模型把正文+图片识别结果整理成结构化推荐项(比赛/玩法/盘口/方向/赔率), 存 tweet_picks。
2. 对比赛: 足球用 API-Football, 篮球用 api-sports basketball(同一把 API_FOOTBALL_KEY), 按日期取当天全部比赛, 用球队英文名做模糊匹配, 拿不准时让模型从候选里挑。
3. 判定: 比赛完赛后用真实比分结算。足球按 90 分钟, 篮球含加时; 半场 = 足球半场比分 / 篮球第1+第2节。
只处理赛前发布的推荐(发帖时间早于开赛), 赛后发布的不计入统计。球员数据、单节、角球牌数、猜比分等不判定(标"无法判定")。
阿闯(竞彩方案海报)不在这里处理。
"""
from __future__ import annotations

import difflib
import json
import logging
import os
import re
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx

from database import get_db
from wx_articles.settle import settle_pick

logger = logging.getLogger(__name__)

SKIP_ACCOUNTS = {"achuangfctc"}
SPORTS = ("football", "basketball")
MARKETS = ("total", "handicap", "1x2", "btts")
FOOT_WAIT_MIN = 135          # 足球开赛后多久开始查赛果
BASK_WAIT_MIN = 165
MAX_MATCH_TRIES = 6

DDL = """CREATE TABLE IF NOT EXISTS tweet_picks (
  id BIGINT NOT NULL AUTO_INCREMENT,
  post_id VARCHAR(32) NOT NULL,
  account VARCHAR(64) NOT NULL,
  idx TINYINT NOT NULL,
  sport VARCHAR(16) NOT NULL,
  league VARCHAR(80) DEFAULT NULL,
  home VARCHAR(80) DEFAULT NULL,
  away VARCHAR(80) DEFAULT NULL,
  home_en VARCHAR(80) DEFAULT NULL,
  away_en VARCHAR(80) DEFAULT NULL,
  kickoff_hint VARCHAR(32) DEFAULT NULL COMMENT '帖子里写的开赛时间(北京时间)',
  market VARCHAR(16) NOT NULL,
  scope VARCHAR(8) NOT NULL DEFAULT 'match' COMMENT 'match/home/away(球队总分)',
  period VARCHAR(8) NOT NULL DEFAULT 'full' COMMENT 'full/h1',
  side VARCHAR(8) DEFAULT NULL,
  line DECIMAL(7,2) DEFAULT NULL COMMENT '总分线; 让球为主队让球(负=主让)',
  odds DECIMAL(7,3) DEFAULT NULL,
  play_desc VARCHAR(200) DEFAULT NULL COMMENT '系统判不了的玩法的中文说明(模型写的一句话)',
  status VARCHAR(12) NOT NULL DEFAULT 'new' COMMENT 'new/matched/unsupported/unmatched',
  tries TINYINT NOT NULL DEFAULT 0,
  fixture_src VARCHAR(8) DEFAULT NULL,
  fixture_id BIGINT DEFAULT NULL,
  fx_league VARCHAR(80) DEFAULT NULL,
  fx_home VARCHAR(80) DEFAULT NULL,
  fx_away VARCHAR(80) DEFAULT NULL,
  swapped TINYINT NOT NULL DEFAULT 0,
  kickoff DATETIME DEFAULT NULL COMMENT 'UTC',
  pre_match TINYINT DEFAULT NULL,
  result VARCHAR(8) NOT NULL DEFAULT 'pending' COMMENT 'hit/hhit/push/hmiss/miss/void/pending',
  score_full VARCHAR(16) DEFAULT NULL,
  score_h1 VARCHAR(16) DEFAULT NULL,
  next_check DATETIME DEFAULT NULL COMMENT 'UTC',
  settled_at DATETIME DEFAULT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uk_post_idx (post_id, idx),
  KEY idx_acct (account, result),
  KEY idx_status (status, next_check)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""
_ready = False


def ensure_tables() -> None:
    global _ready
    if _ready:
        return
    import tweet_feed
    tweet_feed.ensure_tables()                               # tweet_posts 的列(手动判定等)由它负责, 先确保建好
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(DDL)
        cur.execute("SELECT COUNT(*) n FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='tweet_picks' AND column_name='play_desc'")
        if not (cur.fetchone() or {}).get("n"):
            cur.execute("ALTER TABLE tweet_picks ADD COLUMN play_desc VARCHAR(200) NULL COMMENT '系统判不了的玩法的中文说明(模型写的一句话)' AFTER odds")
        cur.execute("SELECT COUNT(*) n FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='tweet_picks' AND column_name='combo_json'")
        if not (cur.fetchone() or {}).get("n"):
            cur.execute("ALTER TABLE tweet_picks ADD COLUMN combo_json TEXT NULL COMMENT '组合玩法/角球的结构化条件(JSON 数组), 空串=不能拆成可判定的条件' AFTER play_desc")
        for col, ddl in (("picks_at", "DATETIME NULL COMMENT '推荐项抽取完成时间(UTC)'"), ("picks_tries", "TINYINT NOT NULL DEFAULT 0")):
            cur.execute("SELECT COUNT(*) n FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='tweet_posts' AND column_name=%s", (col,))
            if not (cur.fetchone() or {}).get("n"):
                cur.execute(f"ALTER TABLE tweet_posts ADD COLUMN {col} {ddl}")
    _ready = True


# ---------------------------------------------------------------- 抽取
SYSTEM = """你是体育投注推荐的整理员。输入是一个推特帖子已经译成中文的内容: 发帖时间(北京时间)、正文、每张图片的识别结果(含已识别的投注单)。把里面的每一个投注推荐整理成结构化数据。
输出严格的 JSON(不要其他文字): {"picks": [ {...}, ... ]}
每个推荐项:
{"sport": "football" 或 "basketball" 或 "other",
 "league": 联赛中文名或 null,
 "home": 主队中文名(没有通用译名就音译并括号保留原名,如 阿尔诺乔姆(Al Nojoom FC); 不要只写英文), "away": 客队中文名(同上),
 "home_en": 主队的英文名(你对这支球队的通用英文写法, 如 Besiktas, Sacramento Kings, Guangzhou Loong Lions), "away_en": 客队英文名,
 "kickoff": "YYYY-MM-DD HH:MM"(帖子或投注单里写的开赛时间, 北京时间; 没写就 null),
 "market": "total"(大小球/大小分) 或 "handicap"(让球/让分) 或 "1x2"(胜平负/独赢) 或 "btts"(双方进球) 或 "other"(球员数据/单节/角球/牌/猜比分/其他),
 "scope": "match"(整场总分) 或 "home"(只算主队得分的总分) 或 "away"(只算客队得分的总分),
 "period": "full"(全场) 或 "h1"(上半场/半场);
 "side": 大小球填 "over"/"under"; 让球和胜平负填 "home"/"away"(胜平负还有 "draw"); 双方进球填 "yes"/"no",
 "line": 数字或 null(大小球是总分线; 让球是你选的那一边球队拿到的让球数, 例如选客队 +3.5 写 3.5, 选主队 -1.5 写 -1.5; 胜平负为 null),
 "odds": 小数赔率数字或 null,
 "desc": market 为 "other" 时, 用一句中文(不超过 30 字)写清楚具体玩法和选项, 例如 "贝西克塔斯胜 + 2球以上 + 6角球以上"、"球员洛佩斯三分 3+"、"第一节大 55.5"、"比分 2-1"; 其他 market 填 null}
规则:
1. 一张投注单里的每一场(leg)各算一个推荐项; 文字里点名的每一场比赛各算一个。同一场同一玩法同一方向只写一次。
2. 主客队按帖子/票面的顺序: 写在前面的是主队, "A - B" "A vs B" 中 A 是主队。
3. 不要猜: 看不出是哪场比赛、或看不出玩法/方向的, 不要输出这个推荐项。球员数据、单节、角球、牌、猜比分这类 market 填 "other"。
4. 半场大小/半场让球/半场独赢的 period 填 "h1"。"主队 97.5 大分" 这种只针对一支球队得分的, scope 填 "home"(或 "away"), market 填 "total"。
5. 帖子只是复盘、晒战绩、没有任何新的推荐时, picks 填空数组。
6. 正文已经明确写出推荐的选择(哪场、哪个玩法、哪个方向/盘口)时, 以正文为准, 只输出正文写的; 截图里圈出或标出的其他盘口(用作举例、"其他选择在个人主页"这类), 不要当作单独的推荐。只有正文没写具体选择、靠投注单/截图才能看出推荐了什么时, 才按图片里的投注单或圈选内容整理。"""


def _llm(system: str, user: str) -> str:
    from match_chat.llm import stream_chat
    buf: List[str] = []
    for ev in stream_chat(system, [{"role": "user", "content": user}], web=False):
        if ev["type"] == "delta":
            buf.append(ev["text"])
        elif ev["type"] == "error":
            raise RuntimeError(ev.get("text") or "模型接口错误")
    return "".join(buf)


def _num(x: Any) -> Optional[float]:
    try:
        return float(x) if x is not None and str(x).strip() != "" else None
    except (TypeError, ValueError):
        return None


def build_input(row: Dict[str, Any]) -> str:
    posted_bj = (row["posted_at"] + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")
    parts = [f"发帖时间(北京时间): {posted_bj}", f"正文: {(row.get('text_zh') or row.get('text_orig') or '').strip()[:1500]}"]
    try:
        imgs = json.loads(row["image_zh"]) if row.get("image_zh") else []
    except json.JSONDecodeError:
        imgs = []
    for i, x in enumerate(imgs):
        if isinstance(x, dict):
            parts.append(f"图片{i + 1}: {x.get('zh') or ''}")
            if x.get("slip"):
                parts.append("图片%d的投注单: %s" % (i + 1, json.dumps(x["slip"], ensure_ascii=False)))
        elif x:
            parts.append(f"图片{i + 1}: {x}")
    return "\n".join(parts)


def parse_picks(raw: str) -> Optional[List[Dict[str, Any]]]:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    lst = d.get("picks")
    if not isinstance(lst, list):
        return None
    out: List[Dict[str, Any]] = []
    seen = set()
    for x in lst:
        if not isinstance(x, dict):
            continue
        sport = x.get("sport") if x.get("sport") in ("football", "basketball", "other") else "other"
        market = x.get("market") if x.get("market") in MARKETS + ("other",) else "other"
        period = "h1" if x.get("period") == "h1" else "full"
        scope = x.get("scope") if x.get("scope") in ("match", "home", "away") else "match"
        side = x.get("side") if x.get("side") in ("over", "under", "home", "away", "draw", "yes", "no") else None
        line = _num(x.get("line"))
        ok = sport in SPORTS and market in MARKETS and side is not None
        if ok and market == "total" and (side not in ("over", "under") or line is None):
            ok = False
        if ok and market == "handicap" and (side not in ("home", "away") or line is None):
            ok = False
        if ok and market == "1x2" and side not in ("home", "away", "draw"):
            ok = False
        if ok and market == "btts" and side not in ("yes", "no"):
            ok = False
        if ok and not ((x.get("home_en") or x.get("home")) and (x.get("away_en") or x.get("away"))):
            ok = False
        if market == "handicap" and line is not None and side == "away":
            line = -line                                         # 统一成"主队让球"口径(负=主让)
        key = (x.get("home"), x.get("away"), market, scope, period, side, line)
        if key in seen:
            continue
        seen.add(key)
        out.append({"sport": sport, "league": (str(x.get("league") or "")[:80] or None), "home": str(x.get("home") or "")[:80], "away": str(x.get("away") or "")[:80],
                    "home_en": str(x.get("home_en") or "")[:80], "away_en": str(x.get("away_en") or "")[:80],
                    "kickoff": (str(x.get("kickoff"))[:16] if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}", str(x.get("kickoff") or "")) else None),
                    "market": market, "scope": scope if market == "total" else "match", "period": period, "side": side, "line": line,
                    "odds": (_num(x.get("odds")) if (_num(x.get("odds")) or 0) > 1 else None), "supported": ok,
                    "desc": (str(x.get("desc") or "").strip()[:200] or None) if not ok else None})
    return out


def extract_pending(limit: int = 30) -> Dict[str, int]:
    ensure_tables()
    res = {"posts": 0, "picks": 0, "failed": 0}
    ph = ",".join(["%s"] * len(SKIP_ACCOUNTS))
    import tweet_feed
    act = [a for a in tweet_feed.accounts() if a not in SKIP_ACCOUNTS]          # 只处理当前在抓取的账号
    if not act:
        return res
    ph2 = ",".join(["%s"] * len(act))
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT post_id, account, posted_at, text_orig, text_zh, image_zh FROM tweet_posts "
                    f"WHERE is_bet=1 AND translated_at IS NOT NULL AND picks_at IS NULL AND picks_tries<3 AND account NOT IN ({ph}) AND account IN ({ph2}) "
                    "ORDER BY posted_at DESC LIMIT %s", (*sorted(SKIP_ACCOUNTS), *act, limit))
        rows = list(cur.fetchall() or [])
    for r in rows:
        try:
            picks = parse_picks(_llm(SYSTEM, build_input(r)))
        except Exception as e:  # noqa: BLE001
            logger.warning("推特推荐项抽取失败 %s: %s", r["post_id"], e)
            picks = None
        with get_db() as conn:
            cur = conn.cursor()
            if picks is None:
                cur.execute("UPDATE tweet_posts SET picks_tries=picks_tries+1 WHERE post_id=%s", (r["post_id"],))
                res["failed"] += 1
                continue
            for i, p in enumerate(picks):
                cur.execute(
                    "INSERT IGNORE INTO tweet_picks (post_id, account, idx, sport, league, home, away, home_en, away_en, kickoff_hint, market, scope, period, side, line, odds, play_desc, status, result) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (r["post_id"], r["account"], i, p["sport"], p["league"], p["home"], p["away"], p["home_en"], p["away_en"], p["kickoff"], p["market"], p["scope"],
                     p["period"], p["side"], p["line"], p["odds"], p["desc"], "new" if p["supported"] else "unsupported", "pending" if p["supported"] else "void"))
            cur.execute("UPDATE tweet_posts SET picks_at=UTC_TIMESTAMP() WHERE post_id=%s", (r["post_id"],))
            res["posts"] += 1
            res["picks"] += len(picks)
    return res


# ---------------------------------------------------------------- 比赛数据源
_cache: Dict[Tuple[str, str], Tuple[float, List[Dict[str, Any]]]] = {}
_lock = threading.Lock()


def _key() -> str:
    k = (os.getenv("API_FOOTBALL_KEY") or "").strip()
    if not k:
        raise RuntimeError("缺少 API_FOOTBALL_KEY")
    return k


class PlanLimit(RuntimeError):
    """套餐不支持查询这个日期(篮球免费档只给今天前后各一天)。"""


def _get(url: str, params: Dict[str, Any]) -> Dict[str, Any]:
    r = httpx.get(url, params=params, headers={"x-apisports-key": _key()}, timeout=40)
    r.raise_for_status()
    d = r.json()
    if d.get("errors"):
        if "do not have access to this date" in json.dumps(d["errors"]):
            raise PlanLimit(f"套餐不支持该日期 {params}")
        raise RuntimeError(f"赛果接口错误 {url} {params}: {d['errors']}")
    return d


def _dt(s: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
    except Exception:  # noqa: BLE001
        return None


ESPN_LEAGUES = ("nba", "nbl", "euroleague")


def _espn_day(day: str) -> List[Dict[str, Any]]:
    """api-sports 篮球免费档查不了的历史日期, 用 ESPN 公开数据(NBA/澳大利亚NBL/欧洲篮球联赛)兜底。ESPN 按美东日期分, 所以取前一天和当天, 再按 UTC 日期筛。"""
    d0 = date.fromisoformat(day)
    lo = datetime(d0.year, d0.month, d0.day)
    hi = lo + timedelta(days=1)
    out: Dict[str, Dict[str, Any]] = {}
    for lg in ESPN_LEAGUES:
        for dd in (d0 - timedelta(days=1), d0):
            try:
                r = httpx.get(f"https://site.api.espn.com/apis/site/v2/sports/basketball/{lg}/scoreboard", params={"dates": dd.strftime("%Y%m%d")},
                              headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
                if r.status_code != 200:
                    continue
                events = r.json().get("events") or []
            except Exception as e:  # noqa: BLE001
                logger.info("ESPN %s %s 失败: %s", lg, dd, type(e).__name__)
                continue
            for e in events:
                try:
                    comp = (e.get("competitions") or [{}])[0]
                    ko = _dt(e.get("date") or comp.get("date") or "")
                    if not ko or not (lo <= ko < hi):
                        continue
                    cs = {c.get("homeAway"): c for c in comp.get("competitors") or []}
                    if "home" not in cs or "away" not in cs:
                        continue
                    st = (e.get("status") or {}).get("type") or {}
                    name = st.get("name") or ""
                    short = "FT" if st.get("completed") else ("PST" if "POSTPONED" in name else "CANC" if "CANCEL" in name else "NS")

                    def tot(c: Dict[str, Any]) -> Optional[int]:
                        try:
                            return int(float(c.get("score")))
                        except (TypeError, ValueError):
                            return None

                    def half(c: Dict[str, Any]) -> Optional[int]:
                        ls = [x.get("value") for x in (c.get("linescores") or [])][:2]
                        return int(sum(ls)) if len(ls) == 2 and all(v is not None for v in ls) else None
                    h, a = cs["home"], cs["away"]
                    out[str(e["id"])] = {"src": "espn", "id": int(e["id"]), "kickoff": ko, "league": lg, "home": (h.get("team") or {}).get("displayName") or "",
                                         "away": (a.get("team") or {}).get("displayName") or "", "status": short, "full": (tot(h), tot(a)), "h1": (half(h), half(a))}
                except Exception:  # noqa: BLE001
                    continue
    return list(out.values())


_euro_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}


def _euro_season(code: str, season: str) -> List[Dict[str, Any]]:
    """欧洲篮球联赛官方接口(免费、不要 key): 整个赛季的比赛, 缓存 30 分钟。code: E=欧洲篮球联赛, U=欧洲杯。"""
    key = f"{code}:{season}"
    with _lock:
        c = _euro_cache.get(key)
        if c and time.time() - c[0] < 1800:
            return c[1]
    out: List[Dict[str, Any]] = []
    off = 0
    while off < 1000:
        r = httpx.get(f"https://api-live.euroleague.net/v2/competitions/{code}/seasons/{season}/games", params={"limit": 200, "offset": off},
                      headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"}, timeout=30)
        if r.status_code != 200:
            break
        data = r.json().get("data") or []
        for g in data:
            ko = _dt(g.get("utcDate") or "")
            lo, ro = g.get("local") or {}, g.get("road") or {}
            if not ko:
                continue

            def tot(t: Dict[str, Any]) -> Optional[int]:
                return t.get("score") if g.get("played") and isinstance(t.get("score"), int) else None

            def half(t: Dict[str, Any]) -> Optional[int]:
                pt = t.get("partials") or {}
                return pt.get("partials1", 0) + pt.get("partials2", 0) if g.get("played") else None
            out.append({"src": "euro", "id": int(g.get("gameCode") or 0) + (100000 if code == "U" else 0), "kickoff": ko, "league": "euroleague" if code == "E" else "eurocup",
                        "home": (lo.get("club") or {}).get("name") or "", "away": (ro.get("club") or {}).get("name") or "",
                        "status": "FT" if g.get("played") else "NS", "full": (tot(lo), tot(ro)), "h1": (half(lo), half(ro))})
        if len(data) < 200:
            break
        off += 200
    with _lock:
        _euro_cache[key] = (time.time(), out)
    return out


def _euro_day(day: str) -> List[Dict[str, Any]]:
    d0 = date.fromisoformat(day)
    lo = datetime(d0.year, d0.month, d0.day)
    hi = lo + timedelta(days=1)
    yr = d0.year if d0.month >= 7 else d0.year - 1
    out: List[Dict[str, Any]] = []
    for code in ("E", "U"):
        try:
            out += [g for g in _euro_season(code, f"{code}{yr}") if lo <= g["kickoff"] < hi]
        except Exception as e:  # noqa: BLE001
            logger.info("欧洲篮球官方接口失败 %s: %s", code, type(e).__name__)
    return out


def _fixtures(sport: str, day: str) -> List[Dict[str, Any]]:
    """某一天(UTC 日期)该项目的全部比赛, 统一成同一种结构。已结束很久的日期缓存 6 小时, 近两天缓存 20 分钟。"""
    ck = (sport, day)
    old = (date.today() - date.fromisoformat(day)).days > 2
    ttl = 6 * 3600 if old else 20 * 60
    with _lock:
        c = _cache.get(ck)
        if c and time.time() - c[0] < ttl:
            return c[1]
    out: List[Dict[str, Any]] = []
    if sport == "football":
        for g in _get("https://v3.football.api-sports.io/fixtures", {"date": day}).get("response") or []:
            sc = g.get("score") or {}
            out.append({"src": "af", "id": g["fixture"]["id"], "kickoff": _dt(g["fixture"]["date"]), "league": (g.get("league") or {}).get("name") or "",
                        "home": g["teams"]["home"]["name"], "away": g["teams"]["away"]["name"], "status": g["fixture"]["status"]["short"],
                        "full": ((sc.get("fulltime") or {}).get("home"), (sc.get("fulltime") or {}).get("away")),
                        "h1": ((sc.get("halftime") or {}).get("home"), (sc.get("halftime") or {}).get("away"))})
    else:
        try:
            games = _get("https://v1.basketball.api-sports.io/games", {"date": day}).get("response") or []
        except PlanLimit:                                          # 免费档查不了的历史日期: 换 ESPN
            fb = _espn_day(day) + _euro_day(day)
            if not fb:
                raise
            with _lock:
                _cache[ck] = (time.time(), fb)
            return fb
        for g in games:
            s = g.get("scores") or {}
            h, a = s.get("home") or {}, s.get("away") or {}

            def half(t: Dict[str, Any]) -> Optional[int]:
                q1, q2 = t.get("quarter_1"), t.get("quarter_2")
                return None if q1 is None and q2 is None else (q1 or 0) + (q2 or 0)
            out.append({"src": "afb", "id": g["id"], "kickoff": _dt(g["date"]), "league": (g.get("league") or {}).get("name") or "",
                        "home": g["teams"]["home"]["name"], "away": g["teams"]["away"]["name"], "status": (g.get("status") or {}).get("short") or "",
                        "full": (h.get("total"), a.get("total")), "h1": (half(h), half(a))})
    with _lock:
        _cache[ck] = (time.time(), out)
    return out


_DONE = {"football": {"FT", "AET", "PEN"}, "basketball": {"FT", "AOT"}}
_VOID = {"PST", "CANC", "ABD", "AWD", "WO", "SUSP"}


# ---------------------------------------------------------------- 队名匹配
_STOP = {"fc", "fk", "sk", "cf", "sc", "ac", "afc", "bc", "club", "the", "de", "la", "el", "cd", "ud", "sd", "ca", "cs", "as", "us", "ssc", "spor", "kulubu",
         "basketball", "baloncesto", "basket", "bk", "kk", "saski", "jk", "if", "bk", "fl", "cb", "kb"}


def _tokens(s: str) -> List[str]:
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower().replace("ı", "i")
    return [t for t in re.sub(r"[^a-z0-9]+", " ", s).split() if t and t not in _STOP]


def _tok_eq(x: str, y: str) -> bool:
    return x == y or (min(len(x), len(y)) >= 4 and (x.startswith(y) or y.startswith(x)))


def _sim(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if all(any(_tok_eq(x, y) for y in long_) for x in short):          # 短名字的每个词都在长名字里(如 Guangzhou / Guangzhou Loong Lions)
        return 0.95
    return difflib.SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio()


_YOUTH = {"w", "women", "womens", "reserves", "reserve", "ii", "b", "youth", "jong", "juniors", "academy"}


def _side_sim(q: str, name: str) -> float:
    """带球队等级修正: 候选是青年队/女队/预备队而帖子没提, 大幅扣分; 候选名字比帖子里多出的词越多, 略扣分(优先选名字最贴近的)。"""
    base = _sim(q, name)
    tq, tn = set(_tokens(q)), set(_tokens(name))
    extra = [t for t in tn - tq if re.fullmatch(r"u\d{2}", t) or t in _YOUTH]
    if extra:
        base *= 0.5
    return base - 0.01 * len(tn - tq)


def _best(p: Dict[str, Any], fixtures: List[Dict[str, Any]]) -> List[Tuple[float, bool, Dict[str, Any]]]:
    h, a = p.get("home_en") or p.get("home") or "", p.get("away_en") or p.get("away") or ""
    scored = []
    for f in fixtures:
        s1 = min(_side_sim(h, f["home"]), _side_sim(a, f["away"]))
        s2 = min(_side_sim(h, f["away"]), _side_sim(a, f["home"]))
        scored.append((s1, False, f) if s1 >= s2 else (s2, True, f))
    scored.sort(key=lambda x: -x[0])
    return scored


def _days_for(p: Dict[str, Any], posted_at: datetime, extend: bool) -> List[str]:
    if p.get("kickoff_hint"):
        try:
            base = datetime.strptime(p["kickoff_hint"][:16], "%Y-%m-%d %H:%M") - timedelta(hours=8)
        except ValueError:
            base = posted_at
        days = [base.date()]
        if extend:
            days += [base.date() - timedelta(days=1), base.date() + timedelta(days=1)]
    else:
        days = [posted_at.date(), posted_at.date() + timedelta(days=1)]
        if extend:
            days += [posted_at.date() - timedelta(days=1), posted_at.date() + timedelta(days=2)]
    return [d.isoformat() for d in days]


def _llm_pick(p: Dict[str, Any], cands: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    lines = [f"{i}. {c['home']} vs {c['away']}  [{c['league']}]  开赛(UTC) {c['kickoff']}" for i, c in enumerate(cands)]
    q = (f"帖子里的比赛: {p['home']} vs {p['away']}({p.get('home_en')} vs {p.get('away_en')}),项目 {p['sport']},联赛 {p.get('league') or '未知'}。\n"
         "下面哪一场就是这场比赛(主客队顺序可以相反)? 不确定就填 null, 不要猜。\n" + "\n".join(lines) + '\n只输出 JSON: {"index": 序号或null}')
    try:
        m = re.search(r"\{.*\}", _llm("你是体育比赛核对员, 只输出 JSON。", q), re.S)
        i = json.loads(m.group(0)).get("index") if m else None
        return cands[i] if isinstance(i, int) and 0 <= i < len(cands) else None
    except Exception as e:  # noqa: BLE001
        logger.info("推荐项比赛核对失败: %s", e)
        return None


def match_pending(limit: int = 40) -> Dict[str, int]:
    ensure_tables()
    res = {"matched": 0, "unmatched": 0, "retry": 0}
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT t.*, p.posted_at FROM tweet_picks t JOIN tweet_posts p ON p.post_id=t.post_id "
                    "WHERE (t.status='new' OR (t.status='unsupported' AND t.fixture_id IS NULL AND t.sport IN ('football','basketball') AND t.tries<%s)) "
                    "AND (t.next_check IS NULL OR t.next_check<=UTC_TIMESTAMP()) ORDER BY p.posted_at DESC LIMIT %s", (MAX_MATCH_TRIES, limit))
        rows = list(cur.fetchall() or [])
    for p in rows:
        try:
            # 历史篮球只能靠 ESPN, 且不会再重试, 所以第一次就把前后一天一起查(帖子里写的开赛时间常有几小时的误差, 会跨 UTC 日期)
            extend = p["tries"] >= 1 or (p["sport"] == "basketball" and (date.today() - p["posted_at"].date()).days > 2)
            fallback = False
            fixtures: List[Dict[str, Any]] = []
            limited = False
            for d in _days_for(p, p["posted_at"], extend):
                try:
                    fixtures += _fixtures(p["sport"], d)
                except PlanLimit:
                    limited = True
            if limited and not fixtures:                          # 日期超出套餐范围, 查不到: 直接标"没对上比赛", 不反复重试
                with get_db() as conn:
                    if p["status"] == "unsupported":              # 判不了的玩法本来就要手动结算, 只是不知道开赛时间, 不再重试
                        conn.cursor().execute("UPDATE tweet_picks SET tries=%s WHERE id=%s", (MAX_MATCH_TRIES, p["id"]))
                    else:
                        conn.cursor().execute("UPDATE tweet_picks SET status='unmatched', result='void' WHERE id=%s", (p["id"],))
                res["unmatched"] += 1
                continue
            fallback = any(f.get("src") == "espn" for f in fixtures)    # 历史日期只能靠 ESPN 兜底, 对不上就不用反复重试(重试也不会多出比赛)
            ranked = _best(p, fixtures)
            hit = ranked[0] if ranked else None
            fx, swapped = None, False
            if hit and hit[0] >= 0.75:
                fx, swapped = hit[2], hit[1]
            elif hit and hit[0] >= 0.3:
                cands = [c[2] for c in ranked[:12] if c[0] >= 0.25]
                fx = _llm_pick(p, cands)
                if fx:
                    swapped = next((c[1] for c in ranked if c[2] is fx), False)
        except Exception as e:  # noqa: BLE001
            logger.warning("推荐项对比赛失败 %s#%s: %s", p["post_id"], p["idx"], e)
            res["retry"] += 1
            continue
        with get_db() as conn:
            cur = conn.cursor()
            if fx:
                ko = fx["kickoff"]
                wait = BASK_WAIT_MIN if p["sport"] == "basketball" else FOOT_WAIT_MIN
                pre = 1 if ko and ko > p["posted_at"] - timedelta(minutes=5) else 0
                if p["status"] == "unsupported":                  # 判不了的玩法: 只记下对上的比赛和开赛时间(用来判断是不是赛后发布), 状态不变
                    cur.execute("UPDATE tweet_picks SET fixture_src=%s, fixture_id=%s, fx_league=%s, fx_home=%s, fx_away=%s, swapped=%s, kickoff=%s, pre_match=%s WHERE id=%s",
                                (fx["src"], fx["id"], fx["league"][:80], fx["home"][:80], fx["away"][:80], 1 if swapped else 0, ko, pre, p["id"]))
                else:
                    cur.execute("UPDATE tweet_picks SET status='matched', fixture_src=%s, fixture_id=%s, fx_league=%s, fx_home=%s, fx_away=%s, swapped=%s, kickoff=%s, pre_match=%s, next_check=%s WHERE id=%s",
                                (fx["src"], fx["id"], fx["league"][:80], fx["home"][:80], fx["away"][:80], 1 if swapped else 0, ko, pre, (ko + timedelta(minutes=wait)) if ko else None, p["id"]))
                res["matched"] += 1
            elif p["tries"] + 1 >= MAX_MATCH_TRIES or fallback:
                if p["status"] == "unsupported":
                    cur.execute("UPDATE tweet_picks SET tries=tries+1 WHERE id=%s", (p["id"],))
                else:
                    cur.execute("UPDATE tweet_picks SET status='unmatched', result='void', tries=tries+1 WHERE id=%s", (p["id"],))
                res["unmatched"] += 1
            else:
                cur.execute("UPDATE tweet_picks SET tries=tries+1, next_check=DATE_ADD(UTC_TIMESTAMP(), INTERVAL 3 HOUR) WHERE id=%s", (p["id"],))
                res["retry"] += 1
    return res


# ---------------------------------------------------------------- 判定
def _scores(p: Dict[str, Any], fx: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    h, a = fx["h1"] if p["period"] == "h1" else fx["full"]
    if h is None or a is None:
        return None
    return (a, h) if p["swapped"] else (h, a)


def _period_scores(p: Dict[str, Any], fx: Dict[str, Any], period: str) -> Optional[Tuple[int, int]]:
    h, a = fx["h1"] if period == "h1" else fx["full"]
    if h is None or a is None:
        return None
    return (a, h) if p["swapped"] else (h, a)


def _corners(p: Dict[str, Any], fx: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    """全场角球数(按推荐里的主客队顺序)。只有足球(api-football)有, 取不到返回 None。"""
    if p["sport"] != "football" or fx.get("src") != "af":
        return None
    d = _get("https://v3.football.api-sports.io/fixtures/statistics", {"fixture": fx["id"]})
    vals: Dict[str, Optional[int]] = {}
    for t in d.get("response") or []:
        n = next((x.get("value") for x in t.get("statistics") or [] if x.get("type") == "Corner Kicks"), None)
        vals[(t.get("team") or {}).get("name") or ""] = n if isinstance(n, int) else None
    h, a = vals.get(fx["home"]), vals.get(fx["away"])
    if h is None or a is None:
        return None
    return (a, h) if p["swapped"] else (h, a)


def settle_combo(p: Dict[str, Any], fx: Dict[str, Any]) -> str:
    """组合玩法(每个条件都要中才算中) / 角球。四分之一盘的赢半、输半在组合里当作赢、输。"""
    try:
        legs = json.loads(p.get("combo_json") or "[]")
    except json.JSONDecodeError:
        return "void"
    if not legs:
        return "void"
    rs: List[str] = []
    for lg in legs:
        k, per, side = lg.get("kind"), lg.get("period") or "full", lg.get("side")
        line = _num(lg.get("line"))
        if k == "corners":
            cs = _corners(p, fx)
            if cs is None:
                return "void"
            r = settle_pick("ou", line, side, cs[0] + cs[1], 0)
        else:
            sc = _period_scores(p, fx, per)
            if sc is None:
                return "void"
            hs, as_ = sc
            if k == "1x2":
                r = settle_pick("spf", None, side, hs, as_)
            elif k == "total":
                sp = lg.get("scope") or "match"
                r = settle_pick("ou", line, side, hs + as_ if sp == "match" else (hs if sp == "home" else as_), 0)
            elif k == "btts":
                r = "hit" if (hs > 0 and as_ > 0) == (side == "yes") else "miss"
            else:
                return "void"
        rs.append({"hhit": "hit", "hmiss": "miss"}.get(r, r))
    if "miss" in rs:
        return "miss"
    if all(r == "push" for r in rs):
        return "push"
    return "hit"


def settle_one(p: Dict[str, Any], fx: Dict[str, Any]) -> Optional[str]:
    """返回结果; None 表示比赛还没打完。"""
    st = fx["status"]
    if st in _VOID:
        return "void"
    if st not in _DONE[p["sport"]]:
        return None
    if p["market"] == "combo":
        return settle_combo(p, fx)
    sc = _scores(p, fx)
    if sc is None:
        return "void"
    hs, as_ = sc
    line = float(p["line"]) if p["line"] is not None else None
    m = p["market"]
    if m == "total":
        total = hs + as_ if p["scope"] == "match" else (hs if p["scope"] == "home" else as_)
        return settle_pick("ou", line, p["side"], total, 0)
    if m == "handicap":
        return settle_pick("ah", line, p["side"], hs, as_)
    if m == "1x2":
        if p["sport"] == "basketball" and p["side"] == "draw":
            return "void"
        return settle_pick("spf", None, p["side"], hs, as_)
    if m == "btts":
        both = hs > 0 and as_ > 0
        return "hit" if both == (p["side"] == "yes") else "miss"
    return "void"


def settle_pending(limit: int = 60) -> Dict[str, int]:
    ensure_tables()
    res = {"settled": 0, "waiting": 0}
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM tweet_picks WHERE status='matched' AND result='pending' AND next_check<=UTC_TIMESTAMP() ORDER BY next_check LIMIT %s", (limit,))
        rows = list(cur.fetchall() or [])
    for p in rows:
        try:
            fx = next((f for d in (p["kickoff"].date().isoformat(), (p["kickoff"].date() + timedelta(days=1)).isoformat())
                       for f in _fixtures(p["sport"], d) if f["id"] == p["fixture_id"] and (not p.get("fixture_src") or f["src"] == p["fixture_src"])), None)
        except PlanLimit:
            with get_db() as conn:
                conn.cursor().execute("UPDATE tweet_picks SET result='void' WHERE id=%s", (p["id"],))
            continue
        except Exception as e:  # noqa: BLE001
            logger.warning("推荐项取赛果失败 %s#%s: %s", p["post_id"], p["idx"], e)
            continue
        r = settle_one(p, fx) if fx else None
        with get_db() as conn:
            cur = conn.cursor()
            if r is None:
                cur.execute("UPDATE tweet_picks SET next_check=DATE_ADD(UTC_TIMESTAMP(), INTERVAL 40 MINUTE) WHERE id=%s", (p["id"],))
                res["waiting"] += 1
            else:
                def fmt(t: Tuple[Optional[int], Optional[int]]) -> Optional[str]:
                    return None if t[0] is None or t[1] is None else (f"{t[1]}-{t[0]}" if p["swapped"] else f"{t[0]}-{t[1]}")
                cur.execute("UPDATE tweet_picks SET result=%s, score_full=%s, score_h1=%s, settled_at=UTC_TIMESTAMP() WHERE id=%s", (r, fmt(fx["full"]), fmt(fx["h1"]), p["id"]))
                res["settled"] += 1
    return res


DESC_SYSTEM = """你是体育投注推荐的整理员。输入是一个推特帖子译成中文的内容(发帖时间、正文、图片识别结果和投注单), 以及这个帖子里若干个"系统判不了的玩法"的推荐(给出序号、比赛、赔率)。
用一句中文(不超过 30 字)写清楚每个推荐的具体玩法和选项, 例如 "贝西克塔斯胜 + 2球以上 + 6角球以上"、"球员洛佩斯三分 3+"、"第一节大 55.5"、"比分 2-1"。看不出具体玩法的写 null, 不要猜。
输出严格的 JSON: {"descs": {"序号": "说明或null", ...}}"""


def describe_pending(limit: int = 25) -> Dict[str, int]:
    """给"其他玩法"补上具体玩法说明(新帖抽取时已带, 这里补旧的和漏掉的)。每个帖子调一次模型; 没说明也记成空串, 不反复重试。"""
    ensure_tables()
    res = {"posts": 0, "described": 0}
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT t.post_id FROM tweet_picks t WHERE t.status='unsupported' AND t.play_desc IS NULL LIMIT %s", (limit,))
        pids = [r["post_id"] for r in (cur.fetchall() or [])]
    for pid in pids:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute("SELECT post_id, account, posted_at, text_orig, text_zh, image_zh FROM tweet_posts WHERE post_id=%s", (pid,))
            post = cur.fetchone()
            cur.execute("SELECT id, home, away, odds FROM tweet_picks WHERE post_id=%s AND status='unsupported' AND play_desc IS NULL ORDER BY idx", (pid,))
            rows = list(cur.fetchall() or [])
        if not post or not rows:
            continue
        lines = [f"序号 {r['id']}: {r['home']} vs {r['away']}" + (f", 赔率 {float(r['odds']):g}" if r["odds"] else "") for r in rows]
        descs: Dict[str, Any] = {}
        try:
            m = re.search(r"\{.*\}", _llm(DESC_SYSTEM, build_input(post) + "\n\n需要说明的推荐:\n" + "\n".join(lines)), re.S)
            d = json.loads(m.group(0)).get("descs") if m else None
            descs = d if isinstance(d, dict) else {}
        except Exception as e:  # noqa: BLE001
            logger.info("玩法说明失败 %s: %s", pid, e)
            continue
        with get_db() as conn:
            cur = conn.cursor()
            for r in rows:
                v = descs.get(str(r["id"]))
                txt = (str(v).strip()[:200] if v else "")
                cur.execute("UPDATE tweet_picks SET play_desc=%s WHERE id=%s", (txt, r["id"]))
                res["described"] += 1 if txt else 0
        res["posts"] += 1
    return res


COMBO_SYSTEM = """你是体育投注玩法解析员。输入是若干个推荐, 每个有序号、主队、客队、项目、一句中文的玩法说明。把说明拆成"每个条件都要中才算中"的条件列表。
每个条件: {"kind": "1x2"(胜平负/独赢) 或 "total"(大小球/大小分/总进球) 或 "btts"(双方进球) 或 "corners"(全场总角球),
 "period": "full" 或 "h1"(半场/上半场), "scope": "match"(整场) 或 "home"(只算主队) 或 "away"(只算客队), 只有 total 用 scope,
 "side": 1x2 填 "home"/"away"/"draw"(主队/客队按输入里给的主客队); total 和 corners 填 "over"/"under"; btts 填 "yes"/"no",
 "line": total 和 corners 的线(数字, "大2球以上"= 大 1.5, "大3球以上"= 大 2.5, "2.5球以上"= 2.5); 其他填 null}
说明里有任何一部分不能表示成上面这些条件(球员数据、单节、猜比分、让球、半场角球、牌、第一个进球等), 这个推荐整个填 null, 不要猜。篮球的"含加时"忽略。
输出严格的 JSON: {"combos": {"序号": [条件, ...] 或 null, ...}}"""


def parse_combos_pending(limit: int = 40) -> Dict[str, int]:
    """把"系统判不了的玩法"里能拆成条件的(组合玩法、全场角球)转成可自动判定的; 拆不了的记成空串, 不反复重试。"""
    ensure_tables()
    res = {"rows": 0, "converted": 0}
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT id, sport, home, away, play_desc FROM tweet_picks WHERE status='unsupported' AND sport IN ('football','basketball') "
                    "AND combo_json IS NULL AND play_desc IS NOT NULL AND play_desc<>'' LIMIT %s", (limit,))
        rows = list(cur.fetchall() or [])
    for i in range(0, len(rows), 15):
        chunk = rows[i:i + 15]
        lines = [f"序号 {r['id']}: 主队 {r['home']} 客队 {r['away']} 项目 {r['sport']} 玩法: {r['play_desc']}" for r in chunk]
        try:
            m = re.search(r"\{.*\}", _llm(COMBO_SYSTEM, "\n".join(lines)), re.S)
            d = (json.loads(m.group(0)).get("combos") if m else None)
            d = d if isinstance(d, dict) else {}
        except Exception as e:  # noqa: BLE001
            logger.info("组合玩法解析失败: %s", e)
            continue
        with get_db() as conn:
            cur = conn.cursor()
            for r in chunk:
                legs = d.get(str(r["id"]))
                ok = isinstance(legs, list) and legs
                if ok:
                    clean = []
                    for lg in legs:
                        if not isinstance(lg, dict):
                            ok = False
                            break
                        k, per, side, line = lg.get("kind"), ("h1" if lg.get("period") == "h1" else "full"), lg.get("side"), _num(lg.get("line"))
                        sp = lg.get("scope") if lg.get("scope") in ("match", "home", "away") else "match"
                        if k == "1x2" and side in ("home", "away", "draw"):
                            clean.append({"kind": k, "period": per, "side": side})
                        elif k == "total" and side in ("over", "under") and line is not None:
                            clean.append({"kind": k, "period": per, "scope": sp, "side": side, "line": line})
                        elif k == "btts" and side in ("yes", "no"):
                            clean.append({"kind": k, "period": per, "side": side})
                        elif k == "corners" and side in ("over", "under") and line is not None and per == "full" and r["sport"] == "football":
                            clean.append({"kind": k, "period": "full", "side": side, "line": line})
                        else:
                            ok = False
                            break
                    ok = ok and bool(clean)
                if ok:       # 转成可判定: 重新对比赛(tries 清零), 比赛结束后自动出结果
                    cur.execute("UPDATE tweet_picks SET market='combo', combo_json=%s, status='new', result='pending', tries=0, next_check=NULL WHERE id=%s",
                                (json.dumps(clean, ensure_ascii=False), r["id"]))
                    res["converted"] += 1
                else:
                    cur.execute("UPDATE tweet_picks SET combo_json='' WHERE id=%s", (r["id"],))
                res["rows"] += 1
    return res


def process() -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for name, fn in (("extract", extract_pending), ("describe", describe_pending), ("combo", parse_combos_pending), ("match", match_pending), ("settle", settle_pending)):
        try:
            out[name] = fn()
        except Exception:  # noqa: BLE001
            logger.exception("推特推荐项处理(%s)异常", name)
    return out


# ---------------------------------------------------------------- 展示
_MARKET_ZH = {"total": "大小", "handicap": "让球", "1x2": "胜平负", "btts": "双方进球"}
_RES_ZH = {"hit": "命中", "hhit": "赢半", "push": "走水", "hmiss": "输半", "miss": "未中", "void": "无法判定", "pending": "待开赛"}


def pick_text(p: Dict[str, Any]) -> str:
    if p["market"] == "combo":
        return (p.get("play_desc") or "").strip() or "组合玩法"
    per = "半场 " if p["period"] == "h1" else ""
    team = {"home": p["home"], "away": p["away"]}
    if p["market"] == "total":
        who = "" if p["scope"] == "match" else (p["home"] if p["scope"] == "home" else p["away"]) + " "
        return f"{per}{who}{'大' if p['side'] == 'over' else '小'} {float(p['line']):g}"
    if p["market"] == "handicap":
        side_home = p["side"] == "home"
        ln = float(p["line"]) if side_home else -float(p["line"])
        return f"{per}{p['home'] if side_home else p['away']} 让球 {ln:+g}"
    if p["market"] == "1x2":
        return f"{per}{'平局' if p['side'] == 'draw' else team[p['side']] + ('' if p['sport'] == 'basketball' else ' 胜')}" + (" 独赢" if p["sport"] == "basketball" else "")
    if p["market"] == "btts":
        return f"{per}双方进球 {'是' if p['side'] == 'yes' else '否'}"
    return "其他玩法"


def ko_bj(p: Dict[str, Any]) -> str:
    """开赛时间(北京时间, 'MM-DD HH:MM')。优先用对上的真实比赛(库里是 UTC), 否则用帖子里写的开赛时间(本来就是北京时间)。"""
    k = p.get("kickoff")
    if k:
        return (k + timedelta(hours=8)).strftime("%m-%d %H:%M")
    h = p.get("kickoff_hint")
    return str(h)[5:16] if h else ""


def picks_for(post_ids: List[str]) -> Dict[str, List[Dict[str, Any]]]:
    if not post_ids:
        return {}
    ensure_tables()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT * FROM tweet_picks WHERE post_id IN (%s) ORDER BY post_id, idx" % ",".join(["%s"] * len(post_ids)), tuple(post_ids))
        rows = list(cur.fetchall() or [])
    out: Dict[str, List[Dict[str, Any]]] = {}
    for p in rows:
        supported = p["status"] != "unsupported"
        state = p["result"]
        if p["status"] == "unsupported":
            state = "late" if p["pre_match"] == 0 else "unsupported"
        elif p["status"] == "unmatched":
            state = "unmatched"
        elif p["pre_match"] == 0:
            state = "late"
        elif p["status"] == "new":
            state = "matching"
        sc = p["score_h1"] if p["period"] == "h1" else p["score_full"]
        out.setdefault(p["post_id"], []).append({
            "match": f"{p['home']} vs {p['away']}" if p["home"] or p["away"] else "", "text": pick_text(p) if supported else (p.get("play_desc") or "其他玩法"), "odds": float(p["odds"]) if p["odds"] else None,
            "state": state, "stateZh": {"unsupported": "无法判定", "unmatched": "没对上比赛", "late": "赛后发布", "matching": "核对比赛中"}.get(state) or _RES_ZH.get(state, state),
            "score": sc, "sport": p["sport"], "koBj": ko_bj(p)})
    return out


def summary(account: Optional[str] = None, stake: float = 100.0, water: float = 0.9) -> Dict[str, Any]:
    """帖子页顶部汇总条: 与排行榜同一套口径(见 tweet_rank), 全部时间。"""
    import tweet_rank
    return tweet_rank.account_summary(account, stake)
