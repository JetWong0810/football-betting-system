"""自选比赛接口: 搜索任意一场 API-Football 比赛、打开(登记)、列出聊过的自选比赛。聊天本身复用 /api/predict/{match_id}/chat。"""
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException

from auth import require_auth

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/custom-match", tags=["custom-match"])


def _need_key():
    import os
    if not (os.getenv("API_FOOTBALL_KEY") or "").strip():
        raise HTTPException(status_code=503, detail="未配置 API_FOOTBALL_KEY")


@router.get("/search")
def search(q: str = "", user_id: int = Depends(require_auth)):
    _need_key()
    from api_football import custom
    try:
        return custom.search(q)
    except Exception as e:  # noqa: BLE001
        logger.exception("自选比赛搜索失败 %s", q)
        raise HTTPException(status_code=502, detail=f"搜索失败: {type(e).__name__}")


@router.post("/open")
def open_match(body: dict, user_id: int = Depends(require_auth)):
    _need_key()
    from api_football import custom
    try:
        fid = int(body.get("fixtureId"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="fixtureId 无效")
    m = custom.ensure(fid)
    if not m:
        raise HTTPException(status_code=404, detail="没有找到这场比赛")
    return m


@router.get("/list")
def my_list(user_id: int = Depends(require_auth)):
    _need_key()
    from api_football import custom
    try:
        return {"items": custom.list_for_user(user_id)}
    except Exception as e:  # noqa: BLE001
        logger.exception("自选比赛列表失败")
        raise HTTPException(status_code=502, detail=f"读取失败: {type(e).__name__}")
