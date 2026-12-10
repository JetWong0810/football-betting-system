"""推特帖子跟踪接口: 列表(需登录)和图片(公开推文的截图, 浏览器直接引用, 不带登录头)。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from auth import require_auth

router = APIRouter(prefix="/api/tweets", tags=["tweets"])


@router.get("")
def posts(account: Optional[str] = None, limit: int = 30, before: Optional[str] = None, all: int = 0, user_id: int = Depends(require_auth)):
    import tweet_feed
    if before and not before.isdigit():
        raise HTTPException(status_code=400, detail="before 无效")
    accts = tweet_feed.accounts()
    if not account or account not in accts:
        account = accts[0] if accts else None             # 不把所有账号混在一条流里: 没指定就取第一个账号
    return {"accounts": accts, "account": account, "items": tweet_feed.list_posts(account, limit, before, bet_only=not all) if account else []}


@router.get("/latest")
def latest(user_id: int = Depends(require_auth)):
    import tweet_feed
    return {"ts": tweet_feed.latest_bet_ts()}


@router.get("/image/{post_id}/{idx}")
def image(post_id: str, idx: int):
    import tweet_feed
    if not post_id.isdigit() or not 0 <= idx < 8:
        raise HTTPException(status_code=404)
    r = tweet_feed.get_image(post_id, idx)
    if not r:
        raise HTTPException(status_code=404)
    return Response(content=r["data"], media_type=r["mime"], headers={"Cache-Control": "public, max-age=86400"})
