"""AI 推理匹配: 规则/别名对不上的场次, 让模型在"同开球时间窗内的 API-Football 候选"里按队名含义挑一场。

为什么需要: 两边队名常常不是同一种写法(浦项制铁 = Pohang Steelers, 上海海港 = SHANGHAI SIPG 旧称, 国安 = Beijing Guoan),
字符串/别名表对不上; 同一天同赛事有多场、竞彩只开其中几场时, 排除法也推不出来。模型懂译名、旧称、赞助商名和缩写。

安全措施(宁可不映射, 也不挂错比赛):
- 候选只来自同开球时间(±20 分钟)的 fixtures, 且没有被别的场次占用; 模型只能从候选里选, 不在候选里一律丢弃。
- 主客方向必须一致(中文主队对应 AF 主队); 模型认为方向相反就不接受。
- 模型自评置信度 >= ACCEPT_CONF 才接受; >= LEARN_CONF 才把队名别名写进 af_team_map(source='ai'), 避免错误别名扩散。
- 人工指定(source='manual')的别名永远不会被覆盖。
- 一次运行里同一个 fixture 只给一场。
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from database import get_db

from .client import AfClient

logger = logging.getLogger(__name__)

WINDOW_SEC = 1200
ACCEPT_CONF = 0.8
LEARN_CONF = 0.9
MAX_CANDS = 24               # 单场候选过多(同一时刻很多场)时, 模型也容易错, 直接不处理
LOOKAHEAD_H = 72
_COOLDOWN: Dict[str, float] = {}
COOLDOWN_SEC = 1800

SYSTEM = """你是足球比赛对应器。给你若干场"中文队名"的比赛(竞彩或北单),以及每场在同一开球时间的 API-Football 候选比赛(英文队名)。
任务: 判断每场中文比赛对应哪一场候选,或都不是。

判断依据: 球队译名、旧称、赞助商名、俱乐部缩写、所在国家和联赛是否吻合。例如:上海海港=SHANGHAI SIPG(旧称),北京国安=Beijing Guoan,柔佛=Johor Darul Takzim。
硬性规则:
1. 只能从该场自己的候选里选,不能编造 fid。
2. 中文主队必须对应候选的 home,中文客队对应 away;方向相反就判为 null。
3. 联赛要吻合(国家、赛事级别);同名不同级别、不同国家的球队不能混。
4. 没有把握就判 null,不要猜。置信度写你真实的把握(0~1):两队都能从名字上明确对上给 0.95 以上;只能对上一队、另一队靠"该联赛该时间只剩这一场"推断,给 0.8~0.9;更低就判 null。
只输出 JSON 数组,不要任何其他文字。每项: {"id": 场次id, "fid": 候选fid或null, "confidence": 数字, "reason": "一句话,写明哪两队对应哪两队"}"""


def _complete(system: str, user: str) -> str:
    from match_chat.llm import stream_chat
    buf: List[str] = []
    for ev in stream_chat(system, [{"role": "user", "content": user}], web=False):
        if ev["type"] == "delta":
            buf.append(ev["text"])
        elif ev["type"] == "error":
            raise RuntimeError(ev.get("text") or "模型接口错误")
    return "".join(buf)


def _parse(text: str) -> List[Dict[str, Any]]:
    m = re.search(r"\[.*\]", text or "", re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def unmapped_matches(since_hours: float = 4, lookahead_h: float = LOOKAHEAD_H, include_finished: bool = False) -> List[Dict[str, Any]]:
    """还没有 af_fixture_map 的竞彩在售场次和北单场次(开赛时间在 [now-since, now+lookahead])。"""
    now = time.time()
    lo, hi = now - since_hours * 3600, now + lookahead_h * 3600
    out: List[Dict[str, Any]] = []
    with get_db() as conn:
        cur = conn.cursor()
        sql = ("SELECT m.match_id, m.match_code, m.league_name, m.home_team_name AS h, m.away_team_name AS a, m.match_timestamp AS ts "
               "FROM matches m LEFT JOIN af_fixture_map f ON f.match_id=m.match_id "
               "WHERE f.match_id IS NULL AND m.match_id NOT LIKE 'jczq%%' AND m.match_timestamp BETWEEN %s AND %s")
        if not include_finished:
            sql += " AND m.home_score IS NULL"
        cur.execute(sql, (lo, hi))
        out += [dict(r, ts=float(r["ts"])) for r in cur.fetchall()]
        try:
            cur.execute("SELECT b.match_id, CONCAT('北单', IFNULL(b.num,'')) AS match_code, b.league AS league_name, b.home_team AS h, b.away_team AS a, b.kickoff_ts AS ts "
                        "FROM bd_matches b LEFT JOIN af_fixture_map f ON f.match_id=b.match_id "
                        "WHERE f.match_id IS NULL AND b.kickoff_ts BETWEEN %s AND %s", (lo, hi))
            out += [dict(r, ts=float(r["ts"])) for r in cur.fetchall()]
        except Exception as e:  # noqa: BLE001  北单表可能不存在
            logger.info("读取北单场次失败: %s", e)
    return out


def _src(match_id: str) -> str:
    return "bd" if str(match_id).startswith("bd_") else "jc"


def _taken_fixtures() -> Dict[str, set]:
    """已被占用的 fixture, 按来源(竞彩/北单)分开: 同一场真实比赛可以同时是一场竞彩和一场北单, 但同一来源里只能对应一次。"""
    out: Dict[str, set] = {"jc": set(), "bd": set()}
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT match_id, af_fixture_id FROM af_fixture_map")
        for r in cur.fetchall():
            out[_src(r["match_id"])].add(int(r["af_fixture_id"]))
    return out


def league_hints() -> Dict[str, set]:
    """从已有映射里学到的 联赛中文名 -> AF 联赛 id 集合(竞彩与北单的写法不同, 各自累积)。"""
    out: Dict[str, set] = {}
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT m.league_name AS n, f.af_league_id AS l FROM af_fixture_map f JOIN matches m ON m.match_id=f.match_id "
                    "WHERE f.af_league_id IS NOT NULL AND m.league_name IS NOT NULL GROUP BY m.league_name, f.af_league_id")
        for r in cur.fetchall():
            out.setdefault(r["n"], set()).add(int(r["l"]))
        try:
            cur.execute("SELECT b.league AS n, f.af_league_id AS l FROM af_fixture_map f JOIN bd_matches b ON b.match_id=f.match_id "
                        "WHERE f.af_league_id IS NOT NULL AND b.league IS NOT NULL GROUP BY b.league, f.af_league_id")
            for r in cur.fetchall():
                out.setdefault(r["n"], set()).add(int(r["l"]))
        except Exception:  # noqa: BLE001
            pass
    return out


LEAGUE_SYSTEM = """给你若干"中文联赛/赛事名"和一份 API-Football 联赛清单(id、国家、名称)。判断每个中文赛事名对应清单里的哪个(或哪几个)联赛 id。
注意区分同国家不同级别(英甲/英乙/英冠)、杯赛与联赛;不确定就给空数组。只输出 JSON 对象: {"中文赛事名": [联赛id, ...]},不要其他文字。"""


def ask_leagues(names: List[str], fixtures: List[Dict[str, Any]], ask=None) -> Dict[str, set]:
    seen: Dict[int, str] = {}
    for f in fixtures:
        lg = f["league"]
        seen[int(lg["id"])] = f"{lg.get('country')} - {lg.get('name')}"
    if not names or not seen:
        return {}
    user = json.dumps({"赛事名": names, "联赛清单": [{"id": k, "name": v} for k, v in sorted(seen.items())]}, ensure_ascii=False)
    text = (ask or _complete)(LEAGUE_SYSTEM, user)
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}
    out: Dict[str, set] = {}
    for k, v in data.items():
        if k in names and isinstance(v, list):
            ids = {int(x) for x in v if str(x).lstrip("-").isdigit() and int(x) in seen}
            if ids:
                out[k] = ids
    return out


def _fixtures_for(ms: List[Dict[str, Any]], c: AfClient) -> List[Dict[str, Any]]:
    dates = set()
    for m in ms:
        t = _dt.datetime.utcfromtimestamp(m["ts"])
        dates.add(t.strftime("%Y-%m-%d"))
        if t.hour == 0:
            dates.add((t - _dt.timedelta(days=1)).strftime("%Y-%m-%d"))
    out: List[Dict[str, Any]] = []
    for d in sorted(dates):
        out += c.get("/fixtures", {"date": d}).get("response", [])
    return out


def build_prompt(ms: List[Dict[str, Any]], cands: Dict[str, List[Dict[str, Any]]]) -> str:
    items = []
    for m in ms:
        bj = _dt.datetime.utcfromtimestamp(m["ts"] + 8 * 3600).strftime("%m-%d %H:%M")
        items.append({
            "id": m["match_id"], "league": m.get("league_name"), "home": m["h"], "away": m["a"], "kickoff_beijing": bj,
            "candidates": [{"fid": f["fixture"]["id"], "league": f"{f['league'].get('country')} - {f['league'].get('name')}",
                            "home": f["teams"]["home"]["name"], "away": f["teams"]["away"]["name"]} for f in cands[m["match_id"]]],
        })
    return json.dumps(items, ensure_ascii=False)


def validate(ms: List[Dict[str, Any]], cands: Dict[str, List[Dict[str, Any]]], answers: List[Dict[str, Any]],
             used: Optional[set] = None) -> List[Tuple[Dict[str, Any], Dict[str, Any], float, str]]:
    """把模型回答过一遍安全检查, 返回 [(match, fixture, confidence, reason)]。纯函数, 便于测试。"""
    by_id = {m["match_id"]: m for m in ms}
    used_by_src: Dict[str, set] = {"jc": set(), "bd": set()}
    for k, v in (used or {}).items():
        used_by_src[k] = set(v)
    out = []
    for a in sorted(answers, key=lambda x: -float(x.get("confidence") or 0)):
        m = by_id.get(str(a.get("id")))
        fid = a.get("fid")
        try:
            conf = float(a.get("confidence") or 0)
            fid = int(fid) if fid is not None else None
        except (TypeError, ValueError):
            continue
        if not m or fid is None or conf < ACCEPT_CONF or fid in used_by_src[_src(m["match_id"])]:
            continue
        f = next((x for x in cands.get(m["match_id"], []) if x["fixture"]["id"] == fid), None)
        if f is None:                                   # 不在这场自己的候选里: 丢弃
            continue
        if any(o[0]["match_id"] == m["match_id"] for o in out):
            continue
        used_by_src[_src(m["match_id"])].add(fid)
        out.append((m, f, min(conf, 0.95), str(a.get("reason") or "")[:200]))
    return out


def save(m: Dict[str, Any], f: Dict[str, Any], conf: float) -> None:
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO af_fixture_map (match_id, af_fixture_id, af_league_id, af_season, af_home_id, af_away_id, method, confidence)
               VALUES (%s,%s,%s,%s,%s,%s,'ai',%s)
               ON DUPLICATE KEY UPDATE af_fixture_id=VALUES(af_fixture_id), af_league_id=VALUES(af_league_id),
                 af_season=VALUES(af_season), af_home_id=VALUES(af_home_id), af_away_id=VALUES(af_away_id),
                 method=VALUES(method), confidence=VALUES(confidence)""",
            (m["match_id"], f["fixture"]["id"], f["league"]["id"], f["league"].get("season"),
             f["teams"]["home"]["id"], f["teams"]["away"]["id"], round(conf, 2)))
        if conf >= LEARN_CONF:
            for cn, team in ((m["h"], f["teams"]["home"]), (m["a"], f["teams"]["away"])):
                if cn:
                    cur.execute(
                        "INSERT INTO af_team_map (alias, af_team_id, af_name, source) VALUES (%s,%s,%s,'ai') "
                        "ON DUPLICATE KEY UPDATE af_team_id=IF(source='manual', af_team_id, VALUES(af_team_id)), "
                        "af_name=IF(source='manual', af_name, VALUES(af_name)), "
                        "source=IF(source='manual', source, VALUES(source))",
                        (cn, team["id"], team["name"]))


def run(apply: bool = False, ms: Optional[List[Dict[str, Any]]] = None, client: Optional[AfClient] = None,
        ask=None) -> Dict[str, Any]:
    """对没映射上的场次做 AI 匹配。apply=False 只返回结果不写库。ask 可注入(测试)。"""
    ms = ms if ms is not None else unmapped_matches()
    out: Dict[str, Any] = {"todo": len(ms), "matched": [], "unresolved": [], "skipped": []}
    if not ms:
        return out
    own = client is None
    c = client or AfClient()
    try:
        fixtures = _fixtures_for(ms, c)
        taken = _taken_fixtures()
        hints = league_hints()
        near = lambda m: [f for f in fixtures if abs(f["fixture"]["timestamp"] - m["ts"]) <= WINDOW_SEC]
        names = sorted({m.get("league_name") for m in ms if m.get("league_name") and m["league_name"] not in hints})
        if names:                                    # 没有从历史映射里学到的赛事: 让模型先对一次赛事名(只用开球时间窗内出现的联赛)
            try:
                pool = [f for m in ms if m.get("league_name") in names for f in near(m)]
                learned = ask_leagues(names, pool, ask)
                hints = {**hints, **learned}
            except Exception:  # noqa: BLE001  赛事名对不上只会让候选变多, 不影响正确性
                logger.exception("赛事名匹配失败")
        cands: Dict[str, List[Dict[str, Any]]] = {}
        work = []
        for m in ms:
            cs = [f for f in near(m) if f["fixture"]["id"] not in taken[_src(m["match_id"])]]
            lids = hints.get(m.get("league_name") or "")
            if lids:
                cs = [f for f in cs if int(f["league"]["id"]) in lids]
            if not cs:
                out["unresolved"].append((m["match_id"], m["h"], m["a"], "没有同时间候选"))
            elif len(cs) > MAX_CANDS:
                out["skipped"].append((m["match_id"], m["h"], m["a"], f"候选 {len(cs)} 场过多"))
            else:
                cands[m["match_id"]] = cs
                work.append(m)
        if work:
            answers: List[Dict[str, Any]] = []
            for i in range(0, len(work), 12):          # 分批, 单次提示不要太大
                chunk = work[i:i + 12]
                answers += _parse((ask or _complete)(SYSTEM, build_prompt(chunk, cands)))
            for m, f, conf, reason in validate(work, cands, answers, taken):
                if apply:
                    save(m, f, conf)
                out["matched"].append((m["match_id"], m["h"], m["a"], f["teams"]["home"]["name"], f["teams"]["away"]["name"],
                                       f["fixture"]["id"], conf, reason))
            done = {x[0] for x in out["matched"]}
            out["unresolved"] += [(m["match_id"], m["h"], m["a"], "模型没有把握") for m in work if m["match_id"] not in done]
        out["requests"] = c.requests
        return out
    finally:
        if own:
            c.close()


def resolve_one(match_id: str) -> bool:
    """聊天里用户问到某场、但它还没映射时, 立即尝试一次(每场 30 分钟内只试一次)。返回是否映射成功。"""
    now = time.time()
    if now - _COOLDOWN.get(match_id, 0) < COOLDOWN_SEC:
        return False
    _COOLDOWN[match_id] = now
    ms = [m for m in unmapped_matches(since_hours=12, lookahead_h=96, include_finished=True) if m["match_id"] == match_id]
    if not ms:
        return False
    try:
        r = run(apply=True, ms=ms)
    except Exception:  # noqa: BLE001
        logger.exception("AI 即时映射失败 %s", match_id)
        return False
    return bool(r["matched"])
