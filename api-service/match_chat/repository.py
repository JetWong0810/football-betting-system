"""聊天记录读写。表不存在时抛 ChatStoreUnavailable,不自动建表(本地库=生产库)。"""
from __future__ import annotations

import calendar
import json
from datetime import timedelta
from typing import Any, Dict, List, Optional

import pymysql

from database import get_db


class ChatStoreUnavailable(RuntimeError):
    pass


def _wrap(e: Exception):
    if isinstance(e, pymysql.err.ProgrammingError) and e.args and e.args[0] == 1146:
        raise ChatStoreUnavailable("match_chat_messages 表尚未创建") from e
    raise e


def list_messages(user_id: int, match_id: str, limit: int = 200) -> List[Dict[str, Any]]:
    try:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id, role, content, verdict_json, sources_json, attachments_n, web_used, created_at "
                "FROM match_chat_messages WHERE user_id=%s AND match_id=%s ORDER BY id DESC LIMIT %s",
                (user_id, match_id, limit),
            )
            rows = list(cur.fetchall() or [])
    except Exception as e:  # noqa: BLE001
        _wrap(e)
    rows.reverse()
    out = []
    for r in rows:
        out.append({
            "id": r["id"], "role": r["role"], "content": r["content"],
            "verdict": json.loads(r["verdict_json"]) if r.get("verdict_json") else None,
            "sources": json.loads(r["sources_json"]) if r.get("sources_json") else [],
            "attachments": r.get("attachments_n") or 0, "webUsed": bool(r.get("web_used")),
            "createdAt": r["created_at"].strftime("%Y-%m-%d %H:%M:%S") if r.get("created_at") else None,
        })
    return out


def chatted_ids(user_id: int, match_ids: List[str]) -> List[str]:
    """给定场次里, 该用户聊过(有消息)的 match_id。"""
    ids = [str(x) for x in match_ids if x][:500]
    if not ids:
        return []
    try:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT DISTINCT match_id FROM match_chat_messages WHERE user_id=%s AND match_id IN ("
                + ",".join(["%s"] * len(ids)) + ")", (user_id, *ids))
            return [r["match_id"] for r in (cur.fetchall() or [])]
    except Exception as e:  # noqa: BLE001
        _wrap(e)


def latest_verdicts(user_id: int, match_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """每场比赛、让球和大小球各自"最近一次给出方向(含不确定)"的结论, 附发出时的盘口快照。
    某一轮没讨论某一项(写成无)不会冲掉之前的结论。返回 {match_id: {"ah": [按时间旧→新的条目...], "ou": [...]}}, 每条带 ts(UTC 时间戳),
    由调用方决定取哪条(比如排除开赛后才发出的)。"""
    ids = [str(x) for x in match_ids if x][:500]
    if not ids:
        return {}
    try:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id, match_id, verdict_json, created_at FROM match_chat_messages WHERE user_id=%s AND role='assistant' "
                "AND verdict_json IS NOT NULL AND match_id IN (" + ",".join(["%s"] * len(ids)) + ") ORDER BY id",
                (user_id, *ids))
            rows = list(cur.fetchall() or [])
    except Exception as e:  # noqa: BLE001
        _wrap(e)
    out: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        try:
            v = json.loads(r["verdict_json"])
        except (TypeError, json.JSONDecodeError):
            continue
        if v.get("review"):
            continue
        at = (r["created_at"] + timedelta(hours=8)).strftime("%m-%d %H:%M") if r.get("created_at") else None
        ts_ = calendar.timegm(r["created_at"].timetuple()) if r.get("created_at") else None
        if v.get("bet"):
            out.setdefault(str(r["match_id"]), {}).setdefault("bet", []).append({
                "pick": v["bet"]["pick"], "bet": v["bet"], "at": at, "ts": ts_, "snap": v.get("snap") or {}, "msgId": r["id"]})
        for k, ok in (("ah", ("上盘", "下盘", "不确定")), ("ou", ("大球", "小球", "不确定"))):
            if v.get(k) in ok:
                snap = (v.get("snap") or {}).get(k) or {}
                ts = calendar.timegm(r["created_at"].timetuple()) if r.get("created_at") else None
                out.setdefault(str(r["match_id"]), {}).setdefault(k, []).append({
                    "pick": v[k], "strength": v.get(k + "_s"), "at": at, "ts": ts, "snap": snap, "msgId": r["id"]})
    return out


def add_message(user_id: int, match_id: str, role: str, content: str, *,
                verdict: Optional[dict] = None, sources: Optional[list] = None,
                attachments_n: int = 0, web_used: bool = False, ctx_hash: Optional[str] = None) -> int:
    try:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO match_chat_messages (user_id, match_id, role, content, verdict_json, "
                "sources_json, attachments_n, web_used, ctx_hash) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (user_id, match_id, role, content,
                 json.dumps(verdict, ensure_ascii=False) if verdict else None,
                 json.dumps(sources, ensure_ascii=False) if sources else None,
                 attachments_n, 1 if web_used else 0, ctx_hash),
            )
            return cur.lastrowid
    except Exception as e:  # noqa: BLE001
        _wrap(e)


def clear_messages(user_id: int, match_id: str) -> int:
    try:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM match_chat_messages WHERE user_id=%s AND match_id=%s", (user_id, match_id))
            return cur.rowcount
    except Exception as e:  # noqa: BLE001
        _wrap(e)


def verdict_stats(days: int = 14) -> Dict[str, Any]:
    """近 N 天 AI 给出的让球/大小球倾向分布(每场取最后一次带倾向的回复), 用来监控是否又出现单边偏向。"""
    try:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id, match_id, verdict_json FROM match_chat_messages WHERE role='assistant' AND verdict_json IS NOT NULL "
                "AND created_at >= NOW() - INTERVAL %s DAY ORDER BY id", (int(days),))
            rows = list(cur.fetchall() or [])
    except Exception as e:  # noqa: BLE001
        _wrap(e)
    last: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        try:
            v_ = json.loads(r["verdict_json"])
        except (TypeError, json.JSONDecodeError):
            continue
        if v_.get("review"):                       # 复盘记录不是倾向
            continue
        last[r["match_id"]] = v_
    out: Dict[str, Any] = {"days": days, "matches": len(last), "ah": {}, "ou": {}}
    for v in last.values():
        for k in ("ah", "ou"):
            out[k][v.get(k) or "无"] = out[k].get(v.get(k) or "无", 0) + 1
    return out
