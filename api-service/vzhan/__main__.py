"""CLI 入库 / 查询已归档 article_id。

  cd api-service
  python3 -m vzhan ingest path/to/payload.json
  python3 -m vzhan ingest -   # stdin
  python3 -m vzhan existing --vzhan-match-id ID1,ID2
  python3 -m vzhan ensure-schema
  python3 -m vzhan settle [--vzhan-match-id X] [--match-id Y]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _load_json(path: str):
    if path == "-":
        return json.load(sys.stdin)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m vzhan", description="V站竞彩归档 CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_ing = sub.add_parser("ingest", help="幂等入库 scraped JSON")
    p_ing.add_argument("path", help="JSON 文件路径,或 - 表示 stdin")
    p_ing.add_argument("--no-link", action="store_true", help="不自动对齐 matches.match_id")

    p_ex = sub.add_parser("existing", help="查询已归档 article_id")
    p_ex.add_argument("--vzhan-match-id", required=True, help="逗号分隔")

    sub.add_parser("ensure-schema", help="幂等 CREATE TABLE IF NOT EXISTS")

    p_st = sub.add_parser("settle", help="结算 pending 文章")
    p_st.add_argument("--vzhan-match-id", default="")
    p_st.add_argument("--match-id", default="")

    args = p.parse_args(argv)

    if args.cmd == "ensure-schema":
        from .repository import ensure_schema
        ensure_schema(apply=True)
        print("ok schema")
        return 0

    if args.cmd == "ingest":
        from .repository import ingest_payload
        data = _load_json(args.path)
        stats = ingest_payload(data, auto_link=not args.no_link)
        print(json.dumps({"ok": True, **stats}, ensure_ascii=False))
        return 0

    if args.cmd == "existing":
        from .repository import existing_article_ids
        ids = [x.strip() for x in args.vzhan_match_id.split(",") if x.strip()]
        print(json.dumps(existing_article_ids(ids), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "settle":
        from .settle import settle_pending
        r = settle_pending(
            vzhan_match_id=args.vzhan_match_id or None,
            match_id=args.match_id or None,
        )
        print(json.dumps(r, ensure_ascii=False))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
