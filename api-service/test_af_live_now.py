"""聊天按需实时数据的文字块(纯函数, 不联网不连库)。python3 test_af_live_now.py"""
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(__file__))
from api_football.live_now import render  # noqa: E402


def fx(short="2H", el=74, gh=1, ga=1, events=None, stats=True):
    f = {"fixture": {"id": 1, "status": {"short": short, "elapsed": el}}, "teams": {"home": {"id": 10}, "away": {"id": 20}},
         "goals": {"home": gh, "away": ga}, "score": {"halftime": {"home": 1, "away": 0}}, "events": events or []}
    if stats:
        f["statistics"] = [{"team": {"id": 10}, "statistics": [{"type": "Total Shots", "value": 8}, {"type": "expected_goals", "value": None}, {"type": "Ball Possession", "value": "55%"}]},
                           {"team": {"id": 20}, "statistics": [{"type": "Total Shots", "value": 9}, {"type": "Red Cards", "value": 1}]}]
    return f


def odds(age=30, ah=(0.0, 2.35, 1.575), ou=(2.5, 1.9, 1.9)):
    upd = datetime.fromtimestamp(time.time() - age, timezone.utc).isoformat()
    return {"update": upd, "ah": ah, "ou": ou, "stopped": False}


def test_basic_and_missing_values():
    t = render({"ok": True, "fetchedAt": time.time(), "fx": fx(events=[{"time": {"elapsed": 3}, "team": {"id": 10}, "type": "Goal", "detail": "Normal Goal", "player": {"name": "A"}},
                                                                    {"time": {"elapsed": 62}, "team": {"id": 20}, "type": "Card", "detail": "Red Card", "player": {"name": "B"}}]),
                "odds": odds(ah=(-0.25, 1.9, 1.95))}, "甲", "乙")
    assert "第 74 分钟" in t and "主甲 1-1 客乙" in t and "xG -" in t and "红牌 1" in t
    assert "3' 进球 主甲 A" in t and "62' 红牌 客乙 B" in t and "线 -0.25" in t and "失衡" not in t


def test_imbalanced_and_stale_odds_flagged():
    t = render({"ok": True, "fetchedAt": time.time(), "fx": fx(), "odds": odds()}, "甲", "乙")
    assert "失衡" in t                                            # 2.35 / 1.575
    t = render({"ok": True, "fetchedAt": time.time(), "fx": fx(), "odds": odds(age=600, ah=(0.0, 1.9, 1.9))}, "甲", "乙")
    assert "超过 3 分钟" in t and "失衡" not in t


def test_no_odds_no_mapping_not_started_finished():
    t = render({"ok": True, "fetchedAt": time.time(), "fx": fx(), "odds": None}, "甲", "乙")
    assert "本次没有取到" in t
    assert "没有取到" in render({"ok": False, "reason": "no_mapping"}, "甲", "乙") and "没有对应到" in render({"ok": False, "reason": "no_mapping"}, "甲", "乙")
    assert "尚未开赛" in render({"ok": True, "fetchedAt": time.time(), "fx": fx(short="NS"), "odds": None}, "甲", "乙")
    t = render({"ok": True, "fetchedAt": time.time(), "fx": fx(short="FT", el=90), "odds": None}, "甲", "乙")
    assert "已经完赛" in t and "滚球亚盘" not in t


def test_shootout_kicks_labelled():
    ev = [{"time": {"elapsed": 120, "extra": 1}, "team": {"id": 10}, "type": "Goal", "detail": "Penalty", "player": {"name": "P"}}]
    assert "点球大战 点球进球" in render({"ok": True, "fetchedAt": time.time(), "fx": fx(short="PEN", events=ev), "odds": None}, "甲", "乙")


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
            print("ok", k)
