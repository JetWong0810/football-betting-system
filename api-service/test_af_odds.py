"""API-Football 赛前赔率解析/各线水位(纯函数, 不联网)。python3 test_af_odds.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from api_football.af_odds import ladder_text, main_line, parse_books, to_market_inputs  # noqa: E402


def bet(name, vals):
    return {"name": name, "values": [{"value": k, "odd": str(v)} for k, v in vals]}


def book(name, ah, ou, x12=(2.0, 3.4, 3.8)):
    return {"name": name, "bets": [bet("Asian Handicap", ah), bet("Goals Over/Under", ou), bet("Match Winner", [("Home", x12[0]), ("Draw", x12[1]), ("Away", x12[2])])]}


AH = [("Home -0.5", 1.95), ("Away -0.5", 1.90), ("Home -0.25", 1.75), ("Away -0.25", 2.10), ("Home +0.25", 2.2), ("Away +0.25", 1.70)]
OU = [("Over 2.5", 1.90), ("Under 2.5", 1.95), ("Over 2.75", 2.1), ("Under 2.75", 1.76)]
RESP = [{"bookmakers": [book("Pinnacle", AH, OU), book("Bet365", [("Home -0.5", 1.9), ("Away -0.5", 1.95)], [("Over 2.5", 1.8), ("Under 2.5", 2.0)]),
                        book("Odd", [("Home -0.5", 3.9), ("Away -0.5", 1.15)], [("Over 2.5", 1.9), ("Under 2.5", 1.9)])]}]


def test_parse_signs_and_pairs():
    b = parse_books(RESP)
    ah = b["Pinnacle"]["ah"]
    assert ah[0.5] == (1.95, 1.90)           # Home -0.5 = 主让半球 -> raw +0.5(系统标准正=主让)
    assert ah[-0.25] == (2.2, 1.70)          # Home +0.25 = 主受让 -> raw -0.25
    assert b["Pinnacle"]["ou"][2.5] == (1.90, 1.95) and b["Pinnacle"]["x12"] == (2.0, 3.4, 3.8)


def test_main_line_and_inputs():
    b = parse_books(RESP)
    assert main_line(b["Pinnacle"]["ah"])[0] == 0.5
    inp = to_market_inputs(b)
    names = [x["bookmaker"] for x in inp["asian"]]
    assert "Pinnacle" in names and "Bet365" in names and "Odd" not in names      # 两边赔率严重失衡的公司不当主线
    pin = next(x for x in inp["asian"] if x["bookmaker"] == "Pinnacle")["current"]
    assert pin["handicap"] == 0.5 and pin["home"] == 0.95 and pin["away"] == 0.9    # 港式水位 = 赔率 - 1
    assert inp["primary"] == "Pinnacle"


def test_ladder_text():
    t = ladder_text(parse_books(RESP), "甲", "乙")
    assert "甲让0.5(主线)" in t and "甲让0.25" in t and "甲受0.25" in t and "买大最优" in t and "2.75 线" in t


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
            print("ok", k)
