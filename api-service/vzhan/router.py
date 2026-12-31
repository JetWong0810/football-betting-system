"""V站竞彩归档 API。"""
from __future__ import annotations

import hmac
import os
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel

from auth import decode_access_token, require_auth

from . import repository as repo
from . import service as svc
from .settle import settle_pending

router = APIRouter(prefix="/api/vzhan", tags=["vzhan"])


def _bearer(authorization: Optional[str]) -> str:
    if authorization and authorization.startswith("Bearer "):
        return authorization[7:].strip()
    return ""


def _optional_user_id(authorization: Optional[str]) -> Optional[int]:
    """解析 JWT 用户;ingest key 或缺失/非法 token 时返回 None(不抛)。"""
    token = _bearer(authorization)
    if not token:
        return None
    expect = (os.getenv("VZHAN_INGEST_KEY") or "").strip()
    if expect and hmac.compare_digest(token.encode(), expect.encode()):
        return None
    try:
        payload = decode_access_token(token)
        uid = payload.get("user_id")
        return int(uid) if uid is not None else None
    except Exception:  # noqa: BLE001
        return None


def _check_ingest_auth(authorization: Optional[str]) -> None:
    """入库/结算: VZHAN_INGEST_KEY Bearer 或有效登录 JWT。"""
    token = _bearer(authorization)
    expect = (os.getenv("VZHAN_INGEST_KEY") or "").strip()
    if expect and token and hmac.compare_digest(token.encode(), expect.encode()):
        return
    if _optional_user_id(authorization):
        return
    raise HTTPException(status_code=401, detail="需要登录或 VZHAN_INGEST_KEY")


@router.post("/ingest")
async def ingest(request: Request, authorization: Optional[str] = Header(None)):
    """接受单场 dict、{items:[...]} 或 list 批量 JSON。"""
    _check_ingest_auth(authorization)
    try:
        body = await request.json()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"无效 JSON: {e}")
    if isinstance(body, dict) and isinstance(body.get("items"), list):
        payload = body["items"]
    else:
        payload = body
    try:
        stats = repo.ingest_payload(payload, auto_link=True)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, **stats}


@router.get("/matches")
def matches(date: str = "", match_id: str = "", vzhan_match_id: str = "",
            limit: int = Query(50, ge=1, le=200),
            user_id: int = Depends(require_auth)):
    return svc.list_matches(date=date, match_id=match_id,
                            vzhan_match_id=vzhan_match_id, limit=limit)


@router.get("/matches/{vzhan_match_id}")
def match_detail(vzhan_match_id: str, user_id: int = Depends(require_auth)):
    d = svc.match_detail(vzhan_match_id)
    if not d:
        raise HTTPException(status_code=404, detail="比赛不存在")
    return d


@router.get("/existing-articles")
def existing_articles(vzhan_match_id: str = Query("", description="单个 id"),
                      ids: str = Query("", description="逗号分隔多个 vzhan_match_id"),
                      authorization: Optional[str] = Header(None)):
    """定时抓取用:返回已归档 article_id,跳过重复抓取。"""
    _check_ingest_auth(authorization)
    vids: List[str] = []
    if vzhan_match_id:
        vids.append(vzhan_match_id.strip())
    if ids:
        vids.extend(x.strip() for x in ids.split(",") if x.strip())
    vids = list(dict.fromkeys(vids))[:200]
    data = repo.existing_article_ids(vids)
    return {"articles": data, "total": sum(len(v) for v in data.values())}


class SettleBody(BaseModel):
    vzhan_match_id: Optional[str] = None
    match_id: Optional[str] = None


@router.post("/settle")
def settle(body: Optional[SettleBody] = None,
           authorization: Optional[str] = Header(None)):
    _check_ingest_auth(authorization)
    b = body or SettleBody()
    return settle_pending(vzhan_match_id=b.vzhan_match_id, match_id=b.match_id)


@router.get("/stats")
def stats(date_from: str = "", date_to: str = "", user_id: int = Depends(require_auth)):
    return svc.backtest_stats(date_from=date_from, date_to=date_to)
