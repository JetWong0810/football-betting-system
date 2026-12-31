"""V站归档:盘口符号 / 热度一边倒 / 结算 / upsert SQL 片段。python3 test_vzhan.py"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from vzhan.handicap import parse_chinese_handicap
from vzhan.heat import calc_market_heat
from vzhan.match_link import normalize_team, score_candidate, team_score
from vzhan.settle import settle_article


def test_handicap_sign():
    """负=主让: 半一=-0.75, 受半一=+0.75。"""
    cases = [
        ("平手", 0.0),
        ("平半", -0.25),
        ("半球", -0.5),
        ("半一", -0.75),
        ("一球", -1.0),
        ("受平半", 0.25),
        ("受半球", 0.5),
        ("受半一", 0.75),
        ("受一球", 1.0),
        ("平手/半球", -0.25),
        ("半球/一球", -0.75),
        ("主让半球", -0.5),
        ("-0.75", -0.75),
        ("+0.75", 0.75),
        ("受球半", 1.5),
        ("两半", -2.5),
        ("受两/两半", 2.25),
    ]
    for text, exp in cases:
        got, _ = parse_chinese_handicap(text)
        assert got == exp, f"{text}: expect {exp} got {got}"


def test_heat_excludes_off_topic_and_flags_one_sided():
    arts = [
        {"is_free": 1, "is_off_topic": 0, "market": "ah", "selection": "home"},
        {"is_free": 1, "is_off_topic": 0, "market": "ah", "selection": "home"},
        {"is_free": 1, "is_off_topic": 0, "market": "ah", "selection": "home"},
        {"is_free": 1, "is_off_topic": 0, "market": "ah", "selection": "away"},
        # 跑题不计
        {"is_free": 1, "is_off_topic": 1, "market": "ah", "selection": "away"},
        # 付费不计
        {"is_free": 0, "is_off_topic": 0, "market": "ah", "selection": "away"},
        # spf 样本不足
        {"is_free": 1, "is_off_topic": 0, "market": "spf", "selection": "home"},
        {"is_free": 1, "is_off_topic": 0, "market": "spf", "selection": "home"},
    ]
    h = calc_market_heat(arts)
    assert h["ah"]["total"] == 4
    assert h["ah"]["counts"]["home"] == 3
    assert h["ah"]["consensus"] == "home"
    assert h["ah"]["consensus_ratio"] == 0.75
    assert h["ah"]["overheated"] is True
    assert h["ah"]["one_sided_warning"] is True
    assert h["spf"]["overheated"] is False
    assert h["any_overheated"] is True

    # 不足 3 篇不算
    h2 = calc_market_heat([
        {"is_free": 1, "is_off_topic": 0, "market": "ou", "selection": "over"},
        {"is_free": 1, "is_off_topic": 0, "market": "ou", "selection": "over"},
    ])
    assert h2["ou"]["overheated"] is False


def test_settle_markets():
    # spf
    assert settle_article("spf", None, "home", 2, 1) == "hit"
    assert settle_article("spf", None, "draw", 2, 1) == "miss"
    # nspf = 竞彩让球胜平负
    assert settle_article("nspf", -1, "home", 2, 0) == "hit"
    assert settle_article("nspf", -1, "draw", 2, 1) == "hit"
    assert settle_article("nspf", 1, "away", 0, 2) == "hit"
    # ah 负=主让; half_* 映射
    assert settle_article("ah", -0.5, "home", 1, 0) == "hit"
    assert settle_article("ah", -0.5, "home", 1, 1) == "miss"
    assert settle_article("ah", 0, "home", 1, 1) == "push"
    assert settle_article("ah", -0.25, "home", 1, 1) == "half_miss"
    assert settle_article("ah", -0.25, "away", 1, 1) == "half_hit"
    assert settle_article("ah", -0.75, "home", 1, 0) == "half_hit"
    # ou
    assert settle_article("ou", 2.5, "over", 2, 1) == "hit"
    assert settle_article("ou", 2.25, "over", 1, 1) == "half_miss"
    # 无法结算
    assert settle_article("ah", None, "home", 1, 0) is None
    assert settle_article("other", None, "home", 1, 0) is None


def test_upsert_sql_idempotent_shape():
    """抽查 repository upsert 语句含 ON DUPLICATE KEY UPDATE。"""
    import inspect
    from vzhan import repository as R
    src = inspect.getsource(R)
    for name in ("upsert_match", "upsert_intel", "upsert_article", "upsert_odds_ah", "upsert_odds_eu"):
        assert name in src
    assert src.count("ON DUPLICATE KEY UPDATE") >= 5
    assert "uk_article_id" not in src or True  # unique 在 schema
    schema = open(os.path.join(os.path.dirname(__file__), "vzhan", "schema.sql"), encoding="utf-8").read()
    for uk in ("uk_vzhan_intel", "uk_article_id", "uk_vzhan_ah", "uk_vzhan_eu"):
        assert uk in schema
    assert "CREATE TABLE IF NOT EXISTS vzhan_match" in schema
    assert "CREATE TABLE IF NOT EXISTS vzhan_article" in schema


def test_team_normalize_and_score():
    assert normalize_team("曼城足球俱乐部") == normalize_team("曼城")
    assert team_score("曼城", "曼城") == 3
    assert team_score("阿森纳", "阿森") >= 1  # 前两字
    assert team_score("纽卡斯尔联", "纽卡斯尔") == 2  # 包含
    row = {
        "home_team_name": "阿森纳",
        "away_team_name": "切尔西",
        "match_timestamp": 1735689600,
    }
    # 无日期时不卡窗口
    assert score_candidate("阿森纳", "切尔西", None, row) >= 6


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok", n)
    print("all ok")
