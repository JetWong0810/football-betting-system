"""API-Football AI 匹配的安全检查(纯函数, 不联网不连库)。python3 test_af_ai_mapping.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from api_football.ai_mapping import _parse, _src, validate  # noqa: E402


def fx(fid):
    return {"fixture": {"id": fid, "timestamp": 1}, "league": {"id": 1, "name": "L", "country": "C"},
            "teams": {"home": {"id": fid * 10, "name": "H"}, "away": {"id": fid * 10 + 1, "name": "A"}}}


MS = [{"match_id": "2043181", "h": "浦项制铁", "a": "上海海港", "ts": 1}, {"match_id": "bd_1", "h": "浦项铁人", "a": "上海海港", "ts": 1},
      {"match_id": "2043182", "h": "柔佛", "a": "大田市民", "ts": 1}]
CANDS = {"2043181": [fx(1), fx(2)], "bd_1": [fx(1)], "2043182": [fx(2), fx(3)]}


def test_parse_tolerates_noise():
    assert _parse('好的\n[{"id":"a","fid":1,"confidence":0.9}]\n') == [{"id": "a", "fid": 1, "confidence": 0.9}]
    assert _parse("没有 json") == []
    assert _parse('{"id":1}') == []


def test_accepts_only_candidates_and_confident():
    ans = [{"id": "2043181", "fid": 1, "confidence": 0.95, "reason": "x"},
           {"id": "2043182", "fid": 99, "confidence": 0.99},          # 不在该场候选里
           ]
    got = validate(MS, CANDS, ans)
    assert [(m["match_id"], f["fixture"]["id"]) for m, f, _c, _r in got] == [("2043181", 1)]
    assert validate(MS, CANDS, [{"id": "2043181", "fid": 1, "confidence": 0.5}]) == []   # 置信度不够
    assert validate(MS, CANDS, [{"id": "2043181", "fid": None, "confidence": 0.99}]) == []


def test_same_fixture_allowed_across_sources_but_not_twice_in_one():
    ans = [{"id": "2043181", "fid": 1, "confidence": 0.95}, {"id": "bd_1", "fid": 1, "confidence": 0.95}]
    got = validate(MS, CANDS, ans)
    assert {m["match_id"] for m, *_ in got} == {"2043181", "bd_1"}             # 竞彩和北单可以是同一场比赛
    ans = [{"id": "2043181", "fid": 2, "confidence": 0.95}, {"id": "2043182", "fid": 2, "confidence": 0.9}]
    got = validate(MS, CANDS, ans)
    assert [m["match_id"] for m, *_ in got] == ["2043181"]                      # 同一来源里一个 fixture 只给一场
    got = validate(MS, CANDS, [{"id": "2043181", "fid": 1, "confidence": 0.95}], {"jc": {1}})
    assert got == []                                                            # 已被占用


def test_confidence_capped_and_src():
    got = validate(MS, CANDS, [{"id": "2043181", "fid": 1, "confidence": 1.0}])
    assert got[0][2] == 0.95
    assert _src("bd_5") == "bd" and _src("2043181") == "jc"


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
            print("ok", k)
