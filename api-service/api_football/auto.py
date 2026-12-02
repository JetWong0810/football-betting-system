"""后台自动映射: 每 30 分钟对在售场次做一次竞彩 -> API-Football 映射(约 2~3 次请求)。

没配 API_FOOTBALL_KEY 则不启动; 用 MySQL GET_LOCK 防止多进程重复跑; 任何异常只记日志, 不影响 API。
"""
from __future__ import annotations

import logging
import os
import threading
import time

from database import get_db

logger = logging.getLogger(__name__)

INTERVAL = int(os.getenv("AF_MAP_INTERVAL_SEC", "1800"))


def run_once() -> None:
    from . import mapping, schema
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT GET_LOCK('af_map_loop', 0) AS ok")
        if not (cur.fetchone() or {}).get("ok"):
            return                                   # 别的进程正在跑
        try:
            schema.ensure_tables()
            r = mapping.run(apply=True)
            if r["todo"]:
                logger.info("API-Football 映射: 待映射 %s 场, 对上 %s, 未解决 %s, 今日剩余额度 %s",
                            r["todo"], len(r["matched"]), len(r["unresolved"]), r.get("day_remaining"))
                for x in r["unresolved"]:
                    logger.info("  未解决 %s", x)
        finally:
            cur.execute("SELECT RELEASE_LOCK('af_map_loop')")


def _loop() -> None:
    time.sleep(60)                                   # 让 API 先完成启动
    while True:
        try:
            run_once()
        except Exception:  # noqa: BLE001
            logger.exception("API-Football 自动映射异常")
        time.sleep(INTERVAL)


AI_INTERVAL = int(os.getenv("AF_AI_MAP_INTERVAL_SEC", str(6 * 3600)))


def run_ai_once() -> None:
    """规则对不上的场次(竞彩在售 + 北单, 未来 72 小时)交给模型按队名含义挑对应比赛。有未映射的才会请求模型。"""
    from . import ai_mapping, schema
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT GET_LOCK('af_ai_map_loop', 0) AS ok")
        if not (cur.fetchone() or {}).get("ok"):
            return
        try:
            schema.ensure_tables()
            r = ai_mapping.run(apply=True)
            if r["todo"]:
                logger.info("API-Football AI 映射: 待映射 %s 场, 对上 %s, 未解决 %s, 跳过 %s",
                            r["todo"], len(r["matched"]), len(r["unresolved"]), len(r["skipped"]))
                for x in r["matched"]:
                    logger.info("  AI 对上 %s", x)
                for x in r["unresolved"] + r["skipped"]:
                    logger.info("  AI 未解决 %s", x)
        finally:
            cur.execute("SELECT RELEASE_LOCK('af_ai_map_loop')")


def _ai_loop() -> None:
    time.sleep(300)                                  # 先让规则映射和启动都跑完
    while True:
        try:
            run_ai_once()
        except Exception:  # noqa: BLE001
            logger.exception("API-Football AI 映射异常")
        time.sleep(AI_INTERVAL)


def start() -> None:
    if not (os.getenv("API_FOOTBALL_KEY") or "").strip():
        logger.info("未配置 API_FOOTBALL_KEY, 跳过 API-Football 自动映射")
        return
    threading.Thread(target=_loop, daemon=True, name="af-map").start()
    threading.Thread(target=_ai_loop, daemon=True, name="af-ai-map").start()
