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
    t = T.parse_translation('好的 {"text_zh":"你好","images":["投注单:A - B"]} 完', 1)
    assert t == {"text_zh": "你好", "images": ["投注单:A - B"]}
    t = T.parse_translation('{"text_zh":"x","images":[]}', 2)
    assert t["images"] == ["图片内容未识别", "图片内容未识别"]                      # 数量对不上时补齐, 不错位
    assert T.parse_translation("没有json", 0) is None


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


def test_due_daily_schedule():
    from datetime import datetime
    assert T.due(datetime(2026, 12, 10, 1, 0), datetime(2026, 12, 9, 0, 5), 8)           # 北京 9 点, 昨天抓的 -> 该抓
    assert not T.due(datetime(2026, 12, 10, 1, 0), datetime(2026, 12, 10, 0, 30), 8)     # 今天 8 点后已抓过
    assert not T.due(datetime(2026, 12, 9, 23, 0), datetime(2026, 12, 9, 0, 30), 8)      # 北京 7 点没到点, 昨天 8 点后抓过 -> 不抓
    assert T.due(datetime(2026, 12, 9, 23, 0), None, 8)                                   # 从没抓过 -> 立刻抓


if __name__ == "__main__":
    for k, v in list(globals().items()):
        if k.startswith("test_"):
            v()
            print("ok", k)
