"""V站体育(vzhan310.com)竞彩归档:幂等入库、热度统计、赛后结算。"""

__all__ = [
    "ensure_schema",
    "ingest_payload",
    "existing_article_ids",
    "settle_pending",
]


def __getattr__(name: str):
    if name in ("ensure_schema", "ingest_payload", "existing_article_ids"):
        from . import repository as r
        return getattr(r, name)
    if name == "settle_pending":
        from .settle import settle_pending
        return settle_pending
    raise AttributeError(name)
