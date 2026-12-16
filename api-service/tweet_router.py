"""推特帖子跟踪接口: 列表(需登录)和图片(公开推文的截图, 浏览器直接引用, 不带登录头)。"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from fastapi.responses import Response

from auth import require_auth

router = APIRouter(prefix="/api/tweets", tags=["tweets"])


@router.get("")
def posts(account: Optional[str] = None, limit: int = 30, before: Optional[str] = None, all: int = 0, user_id: int = Depends(require_auth)):
    import tweet_feed
    if before and not before.isdigit():
        raise HTTPException(status_code=400, detail="before 无效")
    accts = tweet_feed.accounts()
    if account not in accts:
        account = accts[0] if accts else None             # 不把所有账号混在一条流里: 没指定就取第一个账号
    return {"accounts": accts, "account": account or "", "items": tweet_feed.list_posts(account, limit, before, bet_only=not all) if account else []}


class ManualResult(BaseModel):
    result: Optional[str] = None      # hit/hhit/push/hmiss/miss; 空 = 取消手动判定


@router.post("/{post_id}/result")
def manual_result(post_id: str, body: ManualResult, user_id: int = Depends(require_auth)):
    """手动判定整条帖子的结果, 优先于自动判定; result 为空表示取消手动判定。"""
    import tweet_feed
    if not post_id.isdigit():
        raise HTTPException(status_code=400, detail="post_id 无效")
    if body.result is not None and body.result not in tweet_feed.MANUAL_RESULTS:
        raise HTTPException(status_code=400, detail="result 无效")
    if not tweet_feed.set_manual_result(post_id, body.result):
        raise HTTPException(status_code=404, detail="帖子不存在")
    return {"ok": True, "postId": post_id, "manualResult": body.result}


class BetResult(BaseModel):
    postId: str
    betKey: str
    result: Optional[str] = None


@router.post("/bet-result")
def bet_result(body: BetResult, user_id: int = Depends(require_auth)):
    """榜单里对单次投注手动结算(优先于自动判定); betKey=POST 即整条帖子; result 为空取消。"""
    import tweet_rank
    if not body.postId.isdigit() or not body.betKey or len(body.betKey) > 80:
        raise HTTPException(status_code=400, detail="参数无效")
    if body.result is not None and body.result not in tweet_rank.VALID_MANUAL:
        raise HTTPException(status_code=400, detail="result 无效")
    if not tweet_rank.set_bet_manual(body.postId, body.betKey, body.result):
        raise HTTPException(status_code=404, detail="帖子不存在")
    return {"ok": True}


@router.get("/rank")
def rank(user_id: int = Depends(require_auth)):
    import tweet_rank
    return {"items": tweet_rank.rank()}


@router.get("/rank/{account}")
def rank_account(account: str, days: int = 0, sport: str = "", deleted: int = 0, user_id: int = Depends(require_auth)):
    import tweet_feed
    import tweet_rank
    from tweet_picks import SKIP_ACCOUNTS
    if account not in tweet_feed.accounts() or account in SKIP_ACCOUNTS:
        raise HTTPException(status_code=400, detail="account 无效")
    if sport not in ("", "football", "basketball"):
        raise HTTPException(status_code=400, detail="sport 无效")
    return tweet_rank.account_detail(account, max(0, min(days, 365)), sport, bool(deleted))


@router.get("/post/{post_id}")
def one_post(post_id: str, user_id: int = Depends(require_auth)):
    import tweet_feed
    rows = tweet_feed.list_posts(post_id=post_id, limit=1)
    if not rows:
        raise HTTPException(status_code=404, detail="帖子不存在")
    return rows[0]


@router.get("/summary")
def summary(account: Optional[str] = None, user_id: int = Depends(require_auth)):
    import tweet_picks
    import tweet_feed
    if account and account not in tweet_feed.accounts():
        raise HTTPException(status_code=400, detail="account 无效")
    return tweet_picks.summary(account or None)


@router.get("/latest")
def latest(user_id: int = Depends(require_auth)):
    import tweet_feed
    by = tweet_feed.latest_bet_ts_by_account()
    accts = tweet_feed.accounts()
    return {"ts": max(by.values(), default=0), "accounts": {a: by.get(a, 0) for a in accts}}


@router.get("/image/{post_id}/{idx}")
def image(post_id: str, idx: int):
    import tweet_feed
    if not post_id.isdigit() or not 0 <= idx < 8:
        raise HTTPException(status_code=404)
    r = tweet_feed.get_image(post_id, idx)
    if not r:
        raise HTTPException(status_code=404)
    return Response(content=r["data"], media_type=r["mime"], headers={"Cache-Control": "public, max-age=86400"})
