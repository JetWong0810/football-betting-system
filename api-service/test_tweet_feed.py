"""推特帖子解析与翻译结果解析(纯函数, 不联网)。python3 test_tweet_feed.py"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import tweet_feed as T  # noqa: E402

RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>t</title><description><![CDATA[<p>Merhaba &amp; selam<br/>satir2 <a href="https://teapawt.org/t.co/AbC">x</a></p><img src="https://pbs.twimg.com/media/AAA.jpg" /><img src="https://pbs.twimg.com/card_img/1/x?format=png" />]]></description>
<pubDate>Wed, 09 Dec 2026 16:17:25 GMT</pubDate><link>https://teapawt.org/futbolapexx/status/2130698340752888252#m</link></item>
<item><description>no id</description><pubDate>Wed, 09 Dec 2026 16:17:25 GMT</pubDate><link>https://teapawt.org/futbolapexx</link></item>
</channel></rss>"""


def test_parse_rss():
    r = T.parse_rss(RSS, "futbolapexx")
    assert len(r) == 1 and r[0]["post_id"] == "2130698340752888252"
    assert r[0]["images"] == ["https://pbs.twimg.com/media/AAA.jpg"]            # card_img 不算图片
    assert "Merhaba & selam" in r[0]["text"] and "teapawt" not in r[0]["text"]
    assert r[0]["posted_at"].isoformat() == "2026-12-09T16:17:25" and r[0]["url"].startswith("https://x.com/futbolapexx/status/")


def test_parse_translation():
    t = T.parse_translation('好的 {"text_zh":"你好","images":[{"zh":"投注单","slip":{"status":"已赢","placed_at":"2026-12-08 13:56","total_odds":"2,12","stake":"300,000 TL","payout":"636,000 TL","legs":[{"home":"AEK雅典","away":"加拉塔萨雷","kickoff":"2026-12-08 23:00","market":"牌分(5,5)","pick":"大","odds":2.12,"score":"3-3","result":"赢"}]}}]} 完', 1)
    sl = t["images"][0]["slip"]
    assert t["text_zh"] == "你好" and sl["status"] == "已赢" and sl["totalOdds"] == 2.12
    assert sl["placedBj"] == "12-08 18:56" and sl["legs"][0]["kickoffBj"] == "12-09 04:00"          # 土耳其时间 +5 小时 = 北京时间, 跨天
    assert sl["legs"][0]["result"] == "赢" and sl["legs"][0]["score"] == "3-3"
    t = T.parse_translation('{"text_zh":"x","images":[]}', 2)
    assert [i["zh"] for i in t["images"]] == ["图片内容未识别"] * 2                                   # 数量对不上时补齐, 不错位
    t = T.parse_translation('{"text_zh":"x","images":["旧格式一句话",{"zh":"比分","slip":{"legs":[]}}]}', 2)
    assert t["images"][0] == {"zh": "旧格式一句话", "slip": None} and t["images"][1]["slip"] is None   # 没有场次的不当投注单
    assert T.parse_translation("没有json", 0) is None
    assert [T.fmt_money(x) for x in ("564.000,00 TL", "300,000 TL", "300.000 TL", "1.250,50 TL", "99,5 TL", "300000 TL", None)] == \
        ["564,000 TL", "300,000 TL", "300,000 TL", "1,250.50 TL", "99.50 TL", "300,000 TL", None]
    # 北京时间的票面不能再加时差; 备注按时区和币种生成
    t = T.parse_translation('{"text_zh":"x","images":[{"zh":"s","slip":{"placed_at":"2026-12-08 13:56","stake":"200 元","legs":[{"home":"甲","away":"乙","kickoff":"2026-12-08 23:00"}]}}]}', 1, 8)
    sl = t["images"][0]["slip"]
    assert sl["placedBj"] == "12-08 13:56" and sl["legs"][0]["kickoffBj"] == "12-08 23:00" and sl["note"] is None and sl["stake"] == "200 元"
    assert T.is_chinese("阿闯足球扫盘 周四001 马赛 VS 维戈") and not T.is_chinese("Merhaba dünya https://t.co/x") and not T.is_chinese("")
    assert T.parse_translation('{"text_zh":"x","is_bet":false,"images":[]}', 0)["is_bet"] is False
    assert T.parse_translation('{"text_zh":"x","images":[{"zh":"s","slip":{"legs":[{"home":"a","away":"b"}]}}]}', 1)["is_bet"] is True     # 模型没给判断时, 有投注单就算
    assert T.slip_tz("futbolapexx") == 3 and T.slip_tz("achuangfctc") == 8
    assert T.to_bj("2026-12-31 22:30") == "01-01 03:30" and T.to_bj("昨天") is None


HTML = """<div class="timeline"><div class="timeline-item author-futbolapexx" data-username="futbolapexx"><a class="tweet-link" href="/futbolapexx/status/222#m"></a><div class="tweet-body"><div><div class="pinned"></div><div class="tweet-header"><span class="tweet-date"><a href="/futbolapexx/status/222#m" title="Dec 8, 2026 · 10:26 PM UTC">Dec 8</a></span></div></div><div class="tweet-content media-body" dir="auto">Merhaba<br>d&uuml;nya</div><div class="attachments"><a class="still-image" href="https://pbs.twimg.com/media/AAA.jpg?name=orig"><img src="x"></a></div><div class="quote quote-big"><a class="still-image" href="https://pbs.twimg.com/media/QQQ.jpg?name=orig"></a></div></div></div>
<div class="timeline-item" data-username="other"><a class="tweet-link" href="/other/status/333#m"></a><span class="tweet-date"><a title="Dec 7, 2026 · 12:05 AM UTC">x</a></span><div class="tweet-content media-body">rt</div></div>
<div class="timeline-item author-futbolapexx" data-username="futbolapexx"><a class="tweet-link" href="/futbolapexx/status/111#m"></a><span class="tweet-date"><a title="Dec 1, 2026 · 1:30 PM UTC">x</a></span><div class="tweet-content media-body">eski</div></div>
<div class="show-more"><a href="/futbolapexx?cursor=ABC%5F123">Load more</a></div>"""


def test_parse_html_page():
    from datetime import datetime
    pg = T.parse_html_page(HTML, "futbolapexx")
    assert [i["post_id"] for i in pg["items"]] == ["222", "111"]                   # 别的账号(转推)不要
    a = pg["items"][0]
    assert a["pinned"] and a["posted_at"] == datetime(2026, 12, 8, 22, 26) and a["text"] == "Merhaba\ndünya"
    assert a["images"] == ["https://pbs.twimg.com/media/AAA.jpg"]                  # 引用帖里的图片不算
    assert pg["items"][1]["posted_at"] == datetime(2026, 12, 1, 13, 30) and not pg["items"][1]["pinned"]
    assert pg["next"] == "ABC%5F123"
    assert T.parse_html_date("Dec 8, 2026 · 12:05 AM UTC") == datetime(2026, 12, 8, 0, 5)


def test_rule_is_bet():
    assert T.rule_is_bet("26330期排列三玄学号码　今天是2026.12.10　上期回顾：3 1 1") is False
    assert T.rule_is_bet("2026142期双色球玄学号码 本期预测：06 10 14") is False
    assert T.rule_is_bet("2026330期快乐8号码预测") is False
    assert T.rule_is_bet("今天的稳串，热刺主让一球。排列三号码也推荐一下") is None               # 带足球字样: 交给模型
    assert T.rule_is_bet("昨天复盘，稳串全中，博串没打出来。") is None                                  # 普通复盘帖: 规则判不了, 交给模型
    assert T.rule_is_bet("") is None
    assert T.rule_not_bet("阿闯足球扫盘｜2026年12月10日 周四 本期逐场分析 周四001至010") and T.rule_not_bet("上期复盘｜12月9日 上期10场")
    assert not T.rule_not_bet("兄弟们，稳串这里利物浦，我跟了。") and T.rule_is_bet("上期复盘｜12月5日 周六001 浦和红钻") is False


def test_due_interval():
    from datetime import datetime, timedelta
    now = datetime(2026, 12, 10, 12, 0)
    assert T.due(now, None, 3600)
    assert not T.due(now, now - timedelta(minutes=59), 3600)
    assert T.due(now, now - timedelta(minutes=60), 3600) and T.due(now, now - timedelta(hours=5), 3600)


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
            print("ok", k)
