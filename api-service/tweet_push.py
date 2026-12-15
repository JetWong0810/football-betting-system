"""投注帖新消息推送(PushPlus -> 微信)。

每轮抓取/翻译/抽取推荐项之后调用 process(): 把"刚出现的投注帖"合并成一条消息发出去。
- 只推 is_bet=1、已翻译、没被删、没推过、且发帖不超过 MAX_AGE_H 小时的帖子; 更早的不补推(只标记已推)。
- 帖子里的比赛全是"赛后发布"的不推。
- 密钥 PUSHPLUS_TOKEN 放 deploy/.env, 不配置就不推送。免费版微信只显示标题, 所以账号/比赛/玩法都写进标题。
环境变量: PUSHPLUS_TOKEN、TWEET_PUSH_ENABLED(默认 1)、TWEET_PUSH_SKIP(逗号分隔, 不推送的账号)、TWEET_PUSH_URL(消息里的链接)。
"""
from __future__ import annotations

import html
import logging
import os
from datetime import timedelta
from typing import Any, Dict, List

import requests

import tweet_feed
from database import get_db

logger = logging.getLogger(__name__)

API = "https://www.pushplus.plus/send"
MAX_AGE_H = 6
MAX_TITLE = 90          # 微信模板标题有长度限制, 超出截断
_ready = False


def enabled() -> bool:
    return bool(os.getenv("PUSHPLUS_TOKEN", "").strip()) and os.getenv("TWEET_PUSH_ENABLED", "1") != "0"


def ensure_columns() -> None:
    global _ready
    if _ready:
        return
    tweet_feed.ensure_tables()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) n FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='tweet_posts' AND column_name='pushed_at'")
        if not (cur.fetchone() or {}).get("n"):                 # 第一次: 已有的帖子都当作已推过, 避免上线时把历史帖刷一遍
            cur.execute("ALTER TABLE tweet_posts ADD COLUMN pushed_at DATETIME NULL COMMENT '已推送到手机的时间(UTC)'")
            cur.execute("UPDATE tweet_posts SET pushed_at=UTC_TIMESTAMP() WHERE pushed_at IS NULL")
    _ready = True


def _skip() -> set:
    return {a.strip().lstrip("@").lower() for a in os.getenv("TWEET_PUSH_SKIP", "").split(",") if a.strip()}


def _pending() -> List[Dict[str, Any]]:
    act = [a.lower() for a in tweet_feed.accounts() if a.lower() not in _skip()]
    if not act:
        return []
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE tweet_posts SET pushed_at=UTC_TIMESTAMP() WHERE pushed_at IS NULL AND is_bet IS NOT NULL "
            "AND (is_bet=0 OR deleted_at IS NOT NULL OR posted_at < UTC_TIMESTAMP() - INTERVAL %s HOUR)", (MAX_AGE_H,))
        cur.execute(
            "SELECT post_id, account, posted_at, text_zh FROM tweet_posts WHERE pushed_at IS NULL AND is_bet=1 "
            "AND translated_at IS NOT NULL AND deleted_at IS NULL AND LOWER(account) IN (%s) ORDER BY posted_at" % ",".join(["%s"] * len(act)),
            tuple(act))
        return list(cur.fetchall() or [])


def _mark(ids: List[str]) -> None:
    if not ids:
        return
    with get_db() as conn:
        conn.cursor().execute("UPDATE tweet_posts SET pushed_at=UTC_TIMESTAMP() WHERE post_id IN (%s)" % ",".join(["%s"] * len(ids)), tuple(ids))


def _lines(post: Dict[str, Any], picks: List[Dict[str, Any]]) -> List[str]:
    return [f"{p['match']} {p['text']}".strip() for p in picks if p.get("state") != "late" and (p.get("match") or p.get("text"))]


def build(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """-> {title, content, ids, send}; send=False 表示这批全是赛后发布, 只标记不发。"""
    import tweet_picks
    pk = tweet_picks.picks_for([r["post_id"] for r in rows])
    items, skipped = [], []
    for r in rows:
        ps = pk.get(r["post_id"]) or []
        if ps and all(p.get("state") == "late" for p in ps):    # 比赛已开打才发的帖, 不推
            skipped.append(r["post_id"])
            continue
        items.append((r, _lines(r, ps)))
    ids = [r["post_id"] for r in rows]
    if not items:
        return {"send": False, "ids": ids, "title": "", "content": ""}
    first_r, first_l = items[0]
    head = f"@{first_r['account']} " + ("; ".join(first_l[:2]) if first_l else "新投注帖")
    title = head if len(items) == 1 else f"{len(items)} 条新投注帖 · " + "、".join(dict.fromkeys("@" + r["account"] for r, _ in items))
    if len(title) > MAX_TITLE:
        title = title[:MAX_TITLE - 1] + "…"
    base = os.getenv("TWEET_PUSH_URL", "https://fc.jetwong.top").rstrip("/")
    accs = list(dict.fromkeys(r["account"] for r, _ in items))
    link = f"{base}/#/pages/tweets/list" + (f"?account={accs[0]}" if len(accs) == 1 else "")   # 单个账号直达该账号, 多个账号就进信息流(有新帖的账号优先)
    parts, tparts = [], []
    for r, ls in items:
        zh = html.escape((r.get("text_zh") or "").strip())[:300].replace("\n", "<br>")
        body = "<br>".join(html.escape(x) for x in ls) if ls else "(没有识别出具体比赛,点开看帖子)"
        tparts.append(f"@{r['account']}  {(r['posted_at'] + timedelta(hours=8)):%m-%d %H:%M}\n" + ("\n".join(ls) if ls else "(没有识别出具体比赛,点开看帖子)") + (f"\n{(r.get('text_zh') or '').strip()[:300]}" if (r.get("text_zh") or "").strip() else ""))
        parts.append(f"<p><b>@{html.escape(r['account'])}</b> {(r['posted_at'] + timedelta(hours=8)):%m-%d %H:%M}<br>{body}<br><span style='color:#888'>{zh}</span></p>")
    content = "".join(parts) + f"<p><a href='{html.escape(link)}'>查看帖子信息流</a></p>"
    return {"send": True, "ids": ids, "title": title, "content": content, "text": "\n\n".join(tparts) + f"\n\n{link}"}


def _send(title: str, content: str, text: str = "") -> bool:
    """渠道由 PUSHPLUS_CHANNEL 决定: wechat(服务号, 标题会被截断且折叠)/app(PushPlus App, 厂商通道, 显示完整内容)。"""
    ch = (os.getenv("PUSHPLUS_CHANNEL", "wechat").strip() or "wechat")
    body = {"token": os.getenv("PUSHPLUS_TOKEN", "").strip(), "title": title, "channel": ch, "content": content, "template": "html"}   # app 渠道实测: html 里的链接可点击, txt 不行
    try:
        r = requests.post(API, json=body, timeout=15)
        d = r.json()
        if d.get("code") == 200:
            return True
        logger.warning("PushPlus 返回 %s: %s", d.get("code"), d.get("msg"))
    except Exception as e:  # noqa: BLE001
        logger.warning("PushPlus 发送失败: %s", e)
    return False


def send_html(title: str, content: str) -> bool:
    """给其他推送(公众号新文章等)复用的发送入口; 没配 token 返回 False。"""
    return _send(title, content) if enabled() else False


def process() -> Dict[str, int]:
    if not enabled():
        return {"sent": 0}
    ensure_columns()
    rows = _pending()
    if not rows:
        return {"sent": 0}
    m = build(rows)
    if m["send"] and not _send(m["title"], m["content"], m.get("text", "")):
        return {"sent": 0, "failed": len(rows)}                  # 发送失败不标记, 下一轮重试(超过 6 小时的会被静默标记)
    _mark(m["ids"])
    return {"sent": len(rows) if m["send"] else 0}


def test(title: str = "推送测试", content: str = "投注帖推送已接通") -> bool:
    return _send(title, content)
