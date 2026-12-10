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


def test_formation_tilt_and_lean():
    from api_football.comp_compare import formation_tilt, lean_word
    assert formation_tilt("4-4-2")["tilt"] == -2 and formation_tilt("4-2-3-1")["tilt"] == -2    # 两种常见阵型的结构偏向一致
    assert formation_tilt("3-5-2")["tilt"] == 0 and formation_tilt("5-4-1")["tilt"] == -4 and formation_tilt("4-3-3")["tilt"] == 0
    assert formation_tilt("bad") is None and formation_tilt("4-4") is None
    assert lean_word(1.0) == "更偏进攻" and lean_word(-1.5) == "更偏防守" and lean_word(0.4) == "基本一致" and lean_word(None) == "无法判断"


def test_analyze_tilt_and_positions():
    def mm(xi, form, pos):
        return {"xi": xi, "formation": form, "gf": 1, "ga": 1, "names": {p: f"P{p}" for p in xi}, "pos": pos}
    pos = {i: ("G" if i == 1 else "D" if i <= 5 else "M" if i <= 9 else "F") for i in range(1, 15)}
    ms = [mm(list(range(1, 12)), "4-4-2", pos)] * 3
    cur = [1, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12]                      # 少一名后卫(5), 多一名前锋(12)
    an = analyze(ms, cur, "3-4-3", {12: "N"}, {**pos, 12: "F"})
    assert an["tilt"]["word"] == "更偏进攻" and an["tilt"]["delta"] >= 1
    assert an["new_pos"]["F"] == 1 and an["miss_pos"]["D"] == 1


def test_empty():
    assert analyze([], None, None, {}) == {"n": 0}


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
            print("ok", k)
