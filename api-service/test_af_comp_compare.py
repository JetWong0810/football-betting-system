"""同赛事阵容对比的纯函数部分。python3 test_af_comp_compare.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from api_football.comp_compare import analyze, same_kind  # noqa: E402


def m(xi, form, gf, ga):
    return {"xi": xi, "formation": form, "gf": gf, "ga": ga, "names": {p: f"P{p}" for p in xi}}


def test_same_kind():
    assert same_kind(17) == [17, 18] and same_kind(2) == [2, 3, 848] and same_kind(39) == [39]


def test_analyze_basic():
    ms = [m(list(range(1, 12)), "4-4-2", 1, 0), m(list(range(1, 11)) + [12], "4-4-2", 2, 2), m(list(range(3, 13)) + [13], "3-5-2", 0, 4)]
    an = analyze(ms, None, None, {})
    assert an["n"] == 3 and an["changes"] == [1, 2] and an["change_mean"] == 1.5
    assert an["formations"][0] == ("4-4-2", 2) and an["goals_mean"] == 3.0 and an["over25"] == 2
    cur = list(range(3, 13)) + [20]
    an = analyze(ms, cur, "3-5-2", {20: "New"})
    assert an["vs_last"] == 1 and an["newcomers"] == ["New"] and an["formation_changed_vs_last"] is False
    assert "P1" in an["regulars_missing"]                                   # 近 3 场出场 2 次的常规首发没进本场首发


def test_empty():
    assert analyze([], None, None, {}) == {"n": 0}


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
            print("ok", k)
