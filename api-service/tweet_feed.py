"""推特账号帖子跟踪: 抓取指定账号的公开帖子(新账号首次补抓最近几天, 之后每 30 分钟抓新的), 把正文和图片(多为投注单截图)里的比赛信息翻译成中文并存库, 给页面浏览。

抓取: 通过镜像站的 RSS(不登录; 镜像站在境外, 需要 SOCKS 代理, 环境变量 TWEET_PROXY, 形如 socks5h://10.10.0.30:23456),
      依次尝试几个镜像域名, 每次约最近 20 条。图片通过同一代理下载后存进库(浏览器直接访问 twimg 在国内打不开)。
翻译: 用聊天同一个模型, 一次请求同时给正文和图片, 输出中文; 比赛/球队名用中文通用译名, 看不清的写"图片看不清", 不猜。
只读公开内容; 只写 tweet_posts / tweet_images 两张自有表。
"""
from __future__ import annotations

import base64
import html
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional
import xml.etree.ElementTree as ET

import requests

from urllib.parse import unquote

from database import get_db

logger = logging.getLogger(__name__)

MIRRORS = [m.strip() for m in os.getenv("TWEET_MIRRORS", "http://nitter:8080,teapawt.org,nitter.cf,teapawt.net").split(",") if m.strip()]
BACKFILL_DAYS = int(os.getenv("TWEET_BACKFILL_DAYS", "3"))       # 新账号首次只补抓最近 3 天
FETCH_INTERVAL_SEC = int(os.getenv("TWEET_FETCH_INTERVAL_SEC", "1800"))   # 抓新帖的间隔, 默认每 30 分钟(缩短是为了更早抓到发了很快又删掉的帖子)
TICK_SEC = 600                                                   # 调度器每 10 分钟醒一次: 到点没抓过就抓, 有没翻译完的就接着翻
MAX_PAGES = 15
MAX_TRANSLATE_PER_PASS = 20
MAX_IMAGES = 3
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/136 Safari/537.36"
_BJ = timezone(timedelta(hours=8))
_ID_RE = re.compile(r"/status/(\d+)")

DDL = [
    """CREATE TABLE IF NOT EXISTS tweet_posts (
      post_id VARCHAR(32) NOT NULL,
      account VARCHAR(64) NOT NULL,
      posted_at DATETIME NOT NULL COMMENT 'UTC',
      text_orig MEDIUMTEXT,
      text_zh MEDIUMTEXT,
      image_zh MEDIUMTEXT COMMENT 'JSON 数组: 每张图片的中文内容(投注单的比赛/玩法/赔率等)',
      image_n TINYINT NOT NULL DEFAULT 0,
      translate_tries TINYINT NOT NULL DEFAULT 0,
      translated_at DATETIME DEFAULT NULL,
      fetched_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY (post_id),
      KEY idx_acct_time (account, posted_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS tweet_accounts (
      account VARCHAR(64) NOT NULL,
      backfilled_at DATETIME DEFAULT NULL COMMENT '首次补抓完成时间(UTC)',
      PRIMARY KEY (account)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
    """CREATE TABLE IF NOT EXISTS tweet_images (
      post_id VARCHAR(32) NOT NULL,
      idx TINYINT NOT NULL,
      mime VARCHAR(32) NOT NULL,
      data MEDIUMBLOB NOT NULL,
      PRIMARY KEY (post_id, idx)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""",
]
_ready = False


def ensure_tables() -> None:
    global _ready
    if _ready:
        return
    with get_db() as conn:
        cur = conn.cursor()
        for d in DDL:
            cur.execute(d)
        cur.execute("SELECT COUNT(*) n FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='tweet_posts' AND column_name='image_urls'")
        if not (cur.fetchone() or {}).get("n"):                  # 早期建的表没有这一列(自有表, 补一列)
            cur.execute("ALTER TABLE tweet_posts ADD COLUMN image_urls TEXT NULL COMMENT 'JSON 数组: 图片原始地址, 翻译时再下载'")
        cur.execute("SELECT COUNT(*) n FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='tweet_posts' AND column_name='is_bet'")
        if not (cur.fetchone() or {}).get("n"):                  # 是否投注/下单帖: 已翻译的按"图片里识别出投注单"回填, 没翻译的等模型判断
            cur.execute("ALTER TABLE tweet_posts ADD COLUMN is_bet TINYINT NULL COMMENT '1=投注/下单帖(有投注单或明确的推荐),0=其他,NULL=还没判断'")
            cur.execute("UPDATE tweet_posts SET is_bet=IF(image_zh LIKE %s, 1, 0) WHERE translated_at IS NOT NULL", ('%"legs": [{%',))
        cur.execute("SELECT COUNT(*) n FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='tweet_posts' AND column_name='deleted_at'")
        if not (cur.fetchone() or {}).get("n"):                  # 作者删帖: 我们保留已抓到的内容, 只记下发现被删的时间
            cur.execute("ALTER TABLE tweet_posts ADD COLUMN deleted_at DATETIME NULL COMMENT '发现作者已删除该帖的时间(UTC); 内容保留'")
        for col, ddl in (("manual_result", "VARCHAR(8) NULL COMMENT '手动判定结果 hit/hhit/push/hmiss/miss; 优先于自动判定'"), ("manual_at", "DATETIME NULL COMMENT '手动判定时间(UTC)'")):
            cur.execute("SELECT COUNT(*) n FROM information_schema.columns WHERE table_schema=DATABASE() AND table_name='tweet_posts' AND column_name=%s", (col,))
            if not (cur.fetchone() or {}).get("n"):
                cur.execute(f"ALTER TABLE tweet_posts ADD COLUMN {col} {ddl}")
    _ready = True


MANUAL_RESULTS = ("hit", "hhit", "push", "hmiss", "miss", "void")    # void=作废: 不参与统计


def set_manual_result(post_id: str, result: Optional[str]) -> bool:
    """手动判定整条帖子的结果(优先于自动判定); result 为 None 表示取消手动判定、恢复自动结果。帖子不存在返回 False。"""
    ensure_tables()
    if result is not None and result not in MANUAL_RESULTS:
        raise ValueError("result 无效")
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM tweet_posts WHERE post_id=%s", (post_id,))
        if not cur.fetchone():
            return False
        if result is None:
            cur.execute("UPDATE tweet_posts SET manual_result=NULL, manual_at=NULL WHERE post_id=%s", (post_id,))
        else:
            cur.execute("UPDATE tweet_posts SET manual_result=%s, manual_at=UTC_TIMESTAMP() WHERE post_id=%s", (result, post_id))
    return True


def accounts() -> List[str]:
    return [a.strip().lstrip("@") for a in os.getenv("TWEET_ACCOUNTS", "futbolapexx").split(",") if a.strip()]


def _base(host: str) -> tuple:
    """镜像配置 -> (基础地址, 代理)。带 http(s):// 的是自建 nitter(docker 内网, 不走代理); 否则是境外公共镜像(走代理)。"""
    if host.startswith(("http://", "https://")):
        return host.rstrip("/"), None
    return f"https://{host}", _proxies()


def _proxies() -> Optional[Dict[str, str]]:
    p = (os.getenv("TWEET_PROXY") or "").strip()
    return {"http": p, "https": p} if p else None


# ---------------------------------------------------------------- 抓取与解析(纯函数部分可测)
def _pic_to_pbs(u: str) -> str:
    """自建 nitter 的图片是 https://host/pic/orig/media%2FXXX.jpg, 还原成 pbs.twimg.com 原图地址; 其他原样返回。"""
    if "/pic/" in u and "pbs.twimg.com" not in u:
        return "https://pbs.twimg.com/" + re.sub(r"^orig/", "", unquote(u).split("/pic/", 1)[-1])
    return u


def parse_rss(xml_text: str, account: str) -> List[Dict[str, Any]]:
    """RSS -> [{post_id, posted_at(UTC naive), text, images[url], url}], 新→旧。"""
    ch = ET.fromstring(xml_text).find("channel")
    out: List[Dict[str, Any]] = []
    for it in (ch.findall("item") if ch is not None else []):
        link = it.findtext("link") or it.findtext("guid") or ""
        m = _ID_RE.search(link)
        if not m:
            continue
        desc = it.findtext("description") or ""
        imgs = [_pic_to_pbs(u) for u in re.findall(r'<img[^>]+src="([^"]+)"', desc)]
        imgs = [u for u in imgs if "pbs.twimg.com/media/" in u or "video.twimg.com" in u or "ext_tw_video_thumb" in u]
        text = re.sub(r"<br\s*/?>", "\n", desc)
        text = re.sub(r"<[^>]+>", " ", text)
        text = html.unescape(text)
        text = re.sub(r"https?://(?:teapawt\.\w+|nitter\.\w+|xitter\.\w+)/(?:t\.co/\S+|\S+?/status/(\d+)\S*)", lambda mm: f"https://x.com/i/status/{mm.group(1)}" if mm.group(1) else "", text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n\s*\n+", "\n", text).strip()
        try:
            t = parsedate_to_datetime(it.findtext("pubDate")).astimezone(timezone.utc).replace(tzinfo=None)
        except Exception:  # noqa: BLE001
            continue
        out.append({"post_id": m.group(1), "posted_at": t, "text": text, "images": imgs[:MAX_IMAGES], "url": f"https://x.com/{account}/status/{m.group(1)}"})
    return out


def fetch_timeline(account: str) -> Optional[List[Dict[str, Any]]]:
    """依次尝试各镜像; 全部失败返回 None。"""
    for host in MIRRORS:
        try:
            base, px = _base(host)
            r = requests.get(f"{base}/{account}/rss", headers={"User-Agent": UA}, proxies=px, timeout=20)
            if r.status_code == 200 and "<rss" in r.text[:500]:
                rows = parse_rss(r.text, account)
                if rows:
                    return rows
        except Exception as e:  # noqa: BLE001
            logger.info("推特镜像 %s 失败: %s", host, type(e).__name__)
    return None


_MONTHS = {m: i + 1 for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
_DATE_RE = re.compile(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4}) · (\d{1,2}):(\d{2}) (AM|PM) UTC")


def parse_html_date(title: str) -> Optional[datetime]:
    m = _DATE_RE.search(title or "")
    if not m:
        return None
    hh = int(m.group(4)) % 12 + (12 if m.group(6) == "PM" else 0)
    try:
        return datetime(int(m.group(3)), _MONTHS[m.group(1)], int(m.group(2)), hh, int(m.group(5)))
    except (KeyError, ValueError):
        return None


def _clean_html_text(frag: str) -> str:
    t = re.sub(r"<br\s*/?>", "\n", frag)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"https?://(?:teapawt\.\w+|nitter\.\w+|xitter\.\w+)/(?:t\.co/\S+|\S+?/status/(\d+)\S*)", lambda mm: f"https://x.com/i/status/{mm.group(1)}" if mm.group(1) else "", t)
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def parse_html_page(page: str, account: str) -> Dict[str, Any]:
    """镜像站账号页 HTML -> {items: [{post_id, posted_at, text, images, url, pinned}], next: 下一页 cursor 或 None}。只取该账号自己的帖子(转推不要)。"""
    items: List[Dict[str, Any]] = []
    for blk in page.split('<div class="timeline-item')[1:]:
        head = blk[:300]
        if f'data-username="{account}"' not in head and f'data-username="{account.lower()}"' not in head:
            continue
        if "retweet-header" in blk[:1500]:
            continue
        m = _ID_RE.search(blk)
        d = re.search(r'class="tweet-date"><a[^>]*title="([^"]+)"', blk)
        t = parse_html_date(d.group(1)) if d else None
        if not m or not t:
            continue
        c = re.search(r'<div class="tweet-content media-body"[^>]*>(.*?)</div>', blk, re.S)
        text = _clean_html_text(c.group(1)) if c else ""
        q = re.search(r'<div class="quote-text"[^>]*>(.*?)</div>', blk, re.S)
        if q:
            qa = re.search(r'class="username"[^>]*>(@[^<]+)<', blk[blk.find('class="quote'):] if 'class="quote' in blk else "")
            text = (text + f"\n[引用 {qa.group(1) if qa else ''}] " + _clean_html_text(q.group(1))).strip()
        imgs = []
        own = blk.split('<div class="quote')[0]                     # 引用的帖子里的图片不算本帖
        for u in re.findall(r'class="still-image" href="([^"]+)"', own):
            u = html.unescape(u)
            if u.startswith("/pic/"):
                from urllib.parse import unquote
                u = "https://pbs.twimg.com/" + re.sub(r"^orig/", "", unquote(u).split("/pic/", 1)[-1])
            if "pbs.twimg.com/media/" in u:
                imgs.append(u.split("?")[0])
        items.append({"post_id": m.group(1), "posted_at": t, "text": text, "images": imgs[:MAX_IMAGES], "url": f"https://x.com/{account}/status/{m.group(1)}",
                      "pinned": 'class="pinned"' in blk[:600]})
    nxt = re.search(r'<div class="show-more"><a href="[^"]*[?&]cursor=([^"&]+)"', page)
    return {"items": items, "next": nxt.group(1) if nxt else None}


def fetch_html(account: str, cursor: Optional[str] = None) -> Optional[Dict[str, Any]]:
    path = f"/{account}" + (f"?cursor={cursor}" if cursor else "")
    for host in MIRRORS:
        try:
            base, px = _base(host)
            r = requests.get(f"{base}{path}", headers={"User-Agent": UA}, proxies=px, timeout=25)
            if r.status_code == 200 and "timeline-item" in r.text:
                return parse_html_page(r.text, account)
        except Exception as e:  # noqa: BLE001
            logger.info("推特镜像 %s 页面失败: %s", host, type(e).__name__)
    return None


def collect_since(account: str, days: int) -> Optional[List[Dict[str, Any]]]:
    """翻页往前取, 直到帖子早于 days 天前(置顶帖不算, 它的时间可能很早)。第一页都取不到返回 None。"""
    cutoff = datetime.utcnow() - timedelta(days=days)
    out: Dict[str, Dict[str, Any]] = {}
    cursor = None
    for page_no in range(MAX_PAGES):
        pg = fetch_html(account, cursor)
        if pg is None:
            return list(out.values()) if out else None
        for it in pg["items"]:
            if it["posted_at"] >= cutoff:
                out[it["post_id"]] = it
        normal = [it for it in pg["items"] if not it["pinned"]]
        if not pg["next"] or (normal and min(it["posted_at"] for it in normal) < cutoff) or not normal:
            break
        cursor = pg["next"]
        time.sleep(2)
    return sorted(out.values(), key=lambda x: x["posted_at"], reverse=True)


def download_image(url: str) -> Optional[Dict[str, Any]]:
    try:
        r = requests.get(url, headers={"User-Agent": UA}, proxies=_proxies(), timeout=25)
        if r.status_code == 200 and r.content and len(r.content) < 6_000_000:
            mime = (r.headers.get("content-type") or "image/jpeg").split(";")[0]
            return {"mime": mime if mime.startswith("image/") else "image/jpeg", "data": r.content}
    except Exception as e:  # noqa: BLE001
        logger.info("推特图片下载失败: %s", type(e).__name__)
    return None


# ---------------------------------------------------------------- 翻译
SYSTEM = """你是体育博彩(足球、篮球等)内容的翻译。输入是一个推特帖子的正文(土耳其语/英语/中文,可能为空)和若干张图片(多为投注单截图)。正文本来就是中文时,text_zh 原样输出。
输出严格的 JSON(不要其他文字):
{"text_zh": "正文的中文翻译", "is_bet": true 或 false, "images": [{"zh": "一句话中文说明", "slip": 投注单对象或 null}, ...]}
规则:
1. 忠实翻译,不润色、不评价、不补充没有的信息;保留 @用户名、数字、赔率、金额原样;网址写成"[链接]"。
2. 球队名一律写成中文(slip 里的 home/away 和各处文字都一样): 有通用译名的用通用译名(如 Beşiktaş=贝西克塔斯, Fenerbahçe=费内巴切, Galatasaray=加拉塔萨雷, Atl Madrid=马德里竞技, PSV=PSV埃因霍温, AEK=AEK雅典);没有通用译名的(小联赛/冷门球队)按发音音译成中文,并在后面用括号保留原名,如 "阿尔诺乔姆(Al Nojoom FC)",让人能看出是哪支球队。不要只留英文/土耳其文原名。
3. 图片是投注单(有"Kupon/Toplam Oran/Kupon Tutarı/Maks. Kazanç"之类)时, slip 填:
   {"placed_at": "YYYY-MM-DD HH:MM"(票头上的日期时间原样给出,不要自己换算时区;dd/mm/yyyy 要转成 yyyy-mm-dd),
    "status": "待开赛" 或 "已赢" 或 "未中" 或 "未知"(票头绿色/Kazandı=已赢,红色/Kaybetti=未中,灰色且写 Maks. Kazanç=待开赛),
    "total_odds": 数字, "stake": "300,000 TL"(投注额), "payout": "636,000 TL"(状态已赢时是实际赢得,否则是最高可赢;金额带上票面货币,如 TL、元),
    "legs": [{"home": 主队, "away": 客队, "kickoff": "YYYY-MM-DD HH:MM"(票面时间原样,不换算时区;"Bugün/今天"=placed_at 当天,"Yarın/明天"=次日;只有日期没有年份的用 placed_at 的年份;看不清就 null),
              "market": "总进球"/"牌分(5,5)"/"胜平负"等玩法, "pick": "大 3.5"/"小 2.5"/"主胜"等选项, "odds": 数字,
              "score": 已出的比分如 "3-3" 否则 null, "result": "赢" 或 "输" 或 "待定"}]}
   没有的字段写 null,看不清的写 null,不要猜。zh 字段写一句话概括这张投注单。
4. 非投注单图片 slip 填 null,zh 用一句话客观描述图片里的文字和内容(比分截图要写出球队和比分)。
5. 常用词: Üst=大(球), Alt=小(球), Toplam Gol=总进球, Karşılıklı Gol=双方进球, Maç Sonucu=胜平负, Kart Puanı=牌分, Kupon=投注单, Kupon Tutarı=投注额, Toplam Oran=总赔率, Maks. Kazanç=最高可赢, Kazandı=已赢, Bugün=今天, Yurt dışı bilgi maçı=境外消息场, iddaa=土耳其体育博彩, tercih=选择。
6. images 数组长度必须等于图片数量(没有图片就是空数组)。
7. is_bet(只保留"有投注内容"的帖子, 足球、篮球等各类体育投注都算): 满足任一条为 true: (a) 帖子(正文或图片)展示了一张体育投注单/出票/投注选项截图,写明了具体比赛和玩法选项(无论待开赛还是已赢未中); (b) 明确下单(具体比赛+玩法选项+金额/倍数/赔率,如稳串、博串、单关推荐图); (c) 给出了明确的投注建议/预测推荐: 点名具体比赛(或具体几场),并给出玩法和选项,例如"某队让胜""大2.5""大 119.5 分""比分2-1""球员三分3+"。"据说有人押了多少钱买某场某盘口某方向"这类"爆料/内幕"帖,点名了比赛、盘口和方向,按推荐处理,为 true。大小球/大小分、让球/让分、独赢、球员数据等玩法都算。下面这些一律为 false: 只有比分/战绩截图(只写比分、对错勾叉,没有新的选项),复盘/战报/晒战绩总结(只说中了几场、赢了多少,没有新的推荐;引用自己之前的推荐、只是说"赢了/中了"也算复盘),闲聊感叹,拉人进群/Telegram/WhatsApp 引流,广告,互动抽奖,泛泛的"今天看好某联赛/某项运动"而没有具体比赛和选项,非体育的彩票号码(3D/排列三/双色球/快乐8/大乐透)。拿不准时为 false。"""


_DT_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
# 各账号投注单票面时间所在时区(UTC 偏移小时); 没列出的按北京时间(+8)处理。土耳其全年 UTC+3
SLIP_TZ = {"futbolapexx": 3, "bektastahmin": 3, "forumcubabaa": 3, "dark_analiz": 3, "frtotti1111": 3}


def slip_tz(account: str) -> int:
    return SLIP_TZ.get(account.lower(), 8)


_LOTTERY_RE = re.compile(r"玄学号码|(排列三|排列五|3D|快乐8|双色球|大乐透|福彩3D|七星彩|七乐彩)\S{0,6}(预测|号码)")
_FOOTBALL_RE = re.compile(r"足球|竞彩|让球|让胜|让负|胜平负|串|扫盘|比分|欧冠|英超|西甲|意甲|德甲|法甲|欧联")


_SCAN_RE = re.compile(r"足球扫盘|本期逐场分析|每场100万次模拟|上期复盘[｜|]")


def rule_not_bet(text: str) -> bool:
    """明确不是下单的内容: 阿闯的"扫盘"(整期逐场预测表)和"上期复盘"。用来覆盖模型的判断(模型可能把图上的推荐方向当成下单)。"""
    return bool(_SCAN_RE.search(text or ""))


_PROMO_RE = re.compile(r"t\.me/|telegram|whatsapp|wa\.me/", re.I)


def rule_is_promo(text: str, n_images: int) -> bool:
    """没有图片、去掉链接和 @ 之后很短、又带 Telegram/WhatsApp 链接的帖子 = 纯引流, 不调模型直接判否。"""
    if n_images or not _PROMO_RE.search(text or ""):
        return False
    core = re.sub(r"https?://\S+|t\.me/\S+|@\w+|\s+", "", text or "")
    return len(core) < 60 and not re.search(r"\d", core)       # 带数字(赔率/比分/盘口)的短帖可能是真推荐, 交给模型


def rule_is_bet(text: str) -> Optional[bool]:
    """纯文字帖的规则判断: 明确是非足球彩票号码(3D/排列三/快乐8/双色球/大乐透...)的 -> False, 不用调模型;
    其余(复盘、引用推荐、闲聊等拿不准的) -> None, 交给模型。带足球/竞彩字样的绝不按规则排除。"""
    t = text or ""
    if rule_not_bet(t):
        return False
    if _LOTTERY_RE.search(t) and not _FOOTBALL_RE.search(t):
        return False
    return None


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def is_chinese(text: str) -> bool:
    """正文主要是中文(汉字占字母数字的 30% 以上)时不用翻译。"""
    t = re.sub(r"https?://\S+|@\w+|\s+", "", text or "")
    return bool(t) and len(_CJK_RE.findall(t)) / max(1, len(t)) >= 0.3


def to_bj(s: Any, tz: int = 3) -> Optional[str]:
    """票面当地时间字符串(UTC+tz) -> 北京时间 'MM-DD HH:MM'; 格式不对返回 None。"""
    if not isinstance(s, str) or not _DT_RE.match(s.strip()):
        return None
    try:
        return (datetime.strptime(s.strip(), "%Y-%m-%d %H:%M") + timedelta(hours=8 - tz)).strftime("%m-%d %H:%M")
    except ValueError:
        return None


def _num(x: Any) -> Optional[float]:
    """赔率(土耳其写法用逗号当小数点: 2,12 -> 2.12)。金额不走这里, 原样当字符串保留。"""
    try:
        return float(str(x).replace(",", "."))
    except (TypeError, ValueError):
        return None


def fmt_money(x: Any) -> Optional[str]:
    """'564.000,00 TL' / '300,000 TL' / '300.000 TL' -> '564,000 TL'(千分位用逗号, 零小数去掉)。看不懂的原样返回。"""
    if not x:
        return None
    m = re.match(r"\s*([\d.,]+)\s*(.*)$", str(x))
    if not m:
        return str(x).strip()
    n, unit = m.group(1).strip(".,"), m.group(2).strip()
    if "." in n and "," in n:
        dec = n[max(n.rfind("."), n.rfind(",")) + 1:]
        whole = re.sub(r"[.,]", "", n[:max(n.rfind("."), n.rfind(","))])
    elif re.fullmatch(r"\d{1,3}([.,]\d{3})+", n):
        whole, dec = re.sub(r"[.,]", "", n), ""
    elif re.fullmatch(r"\d+[.,]\d{1,2}", n):
        whole, dec = n[:-3].replace(",", "").replace(".", "") if n[-3] in ".," else n[:-2], n[-2:] if n[-3] in ".," else n[-1]
    else:
        whole, dec = re.sub(r"[.,]", "", n), ""
    try:
        v = int(whole) + (int(dec) / 10 ** len(dec) if dec else 0)
    except ValueError:
        return str(x).strip()
    txt = f"{int(v):,}" if v == int(v) else f"{v:,.2f}"
    return f"{txt} {unit}".strip()


def clean_slip(sl: Any, tz: int = 3) -> Optional[Dict[str, Any]]:
    """模型给的投注单对象 -> 页面用的结构(时间换成北京时间)。没有任何场次就不当投注单。"""
    if not isinstance(sl, dict):
        return None
    legs = []
    for lg in sl.get("legs") or []:
        if not isinstance(lg, dict) or not (lg.get("home") or lg.get("away")):
            continue
        legs.append({"home": str(lg.get("home") or "").strip(), "away": str(lg.get("away") or "").strip(), "kickoffBj": to_bj(lg.get("kickoff"), tz),
                     "market": str(lg.get("market") or "").strip(), "pick": str(lg.get("pick") or "").strip(), "odds": _num(lg.get("odds")),
                     "score": (str(lg["score"]).strip() if lg.get("score") else None),
                     "result": lg.get("result") if lg.get("result") in ("赢", "输", "待定") else None})
    if not legs:
        return None
    st = sl.get("status") if sl.get("status") in ("待开赛", "已赢", "未中", "未知") else "未知"
    stake, payout = fmt_money(sl.get("stake")), fmt_money(sl.get("payout"))
    notes = []
    if tz != 8:
        notes.append(f"图片里的时间是 UTC{tz:+d} 当地时间,已换算成北京时间")
    if "TL" in f"{stake} {payout}":
        notes.append("金额为土耳其里拉(TL)")
    return {"status": st, "placedBj": to_bj(sl.get("placed_at"), tz), "totalOdds": _num(sl.get("total_odds")),
            "stake": stake, "payout": payout, "legs": legs, "note": ";".join(notes) or None}


def _complete(content: List[Dict[str, Any]]) -> str:
    from match_chat.llm import stream_chat
    buf: List[str] = []
    for ev in stream_chat(SYSTEM, [{"role": "user", "content": content}], web=False):
        if ev["type"] == "delta":
            buf.append(ev["text"])
        elif ev["type"] == "error":
            raise RuntimeError(ev.get("text") or "模型接口错误")
    return "".join(buf)


def parse_translation(raw: str, n_images: int, tz: int = 3) -> Optional[Dict[str, Any]]:
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    imgs = []
    for x in (d.get("images") if isinstance(d.get("images"), list) else []):
        if isinstance(x, dict):
            imgs.append({"zh": str(x.get("zh") or "").strip(), "slip": clean_slip(x.get("slip"), tz)})
        else:
            imgs.append({"zh": str(x), "slip": None})
    imgs = (imgs + [{"zh": "图片内容未识别", "slip": None}] * n_images)[:n_images]
    is_bet = d.get("is_bet")
    if not isinstance(is_bet, bool):
        is_bet = any(i["slip"] for i in imgs)                   # 模型没给判断: 有投注单就算
    return {"text_zh": str(d.get("text_zh") or "").strip(), "is_bet": is_bet, "images": imgs}


def translate(text: str, images: List[Dict[str, Any]], tz: int = 3) -> Optional[Dict[str, Any]]:
    content: List[Dict[str, Any]] = [{"type": "image", "source": {"type": "base64", "media_type": im["mime"], "data": base64.b64encode(im["data"]).decode()}} for im in images]
    content.append({"type": "text", "text": f"帖子正文:\n{text or '(无正文)'}\n\n图片数量: {len(images)}"})
    return parse_translation(_complete(content), len(images), tz)


# ---------------------------------------------------------------- 入库与任务
def _store(account: str, rows: List[Dict[str, Any]]) -> int:
    new = 0
    with get_db() as conn:
        cur = conn.cursor()
        for r in rows:
            cur.execute("INSERT INTO tweet_posts (post_id, account, posted_at, text_orig, image_n, image_urls) VALUES (%s,%s,%s,%s,%s,%s) "
                        "ON DUPLICATE KEY UPDATE image_urls=COALESCE(image_urls, VALUES(image_urls))",
                        (r["post_id"], account, r["posted_at"], r["text"], len(r["images"]), json.dumps(r["images"])))
            new += 1 if cur.rowcount == 1 else 0
    return new


def _save_translation(r: Dict[str, Any], imgs: List[Dict[str, Any]], tr: Dict[str, Any]) -> None:
    with get_db() as conn:
        cur = conn.cursor()
        for i, d in enumerate(imgs):
            cur.execute("INSERT INTO tweet_images (post_id, idx, mime, data) VALUES (%s,%s,%s,%s) ON DUPLICATE KEY UPDATE mime=VALUES(mime), data=VALUES(data)",
                        (r["post_id"], i, d["mime"], d["data"]))
        cur.execute("UPDATE tweet_posts SET text_zh=%s, image_zh=%s, image_n=%s, is_bet=%s, translated_at=UTC_TIMESTAMP() WHERE post_id=%s",
                    (tr["text_zh"], json.dumps(tr["images"], ensure_ascii=False), len(imgs), 1 if tr.get("is_bet") else 0, r["post_id"]))


def translate_pending(limit: int = MAX_TRANSLATE_PER_PASS) -> Dict[str, int]:
    """处理还没翻译/判断的帖子(新→旧)。规则能判断的(中文彩票号码帖)不调模型, 也不占 limit; 其余每次最多调用 limit 次模型。图片地址存在库里, 这里才下载。"""
    ensure_tables()
    res = {"translated": 0, "failed": 0, "by_rule": 0}
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT post_id, account, text_orig, image_urls FROM tweet_posts WHERE translated_at IS NULL AND translate_tries<3 ORDER BY posted_at DESC LIMIT 200")
        active = set(accounts())
        todo = [r for r in (cur.fetchall() or []) if r["account"] in active]      # 已移除的账号不再翻译
    calls = 0
    for r in todo:
        text = r["text_orig"] or ""
        urls = json.loads(r["image_urls"]) if r.get("image_urls") else []
        if rule_is_promo(text, len(urls)):                                   # 纯引流帖: 不用模型
            _save_translation(r, [], {"text_zh": "", "is_bet": False, "images": []})
            res["by_rule"] += 1
            continue
        if not urls and is_chinese(text) and rule_is_bet(text) is False:     # 规则判否: 正文原样, 不用模型
            _save_translation(r, [], {"text_zh": text, "is_bet": False, "images": []})
            res["by_rule"] += 1
            continue
        if calls >= limit:
            continue
        calls += 1
        imgs = [d for d in (download_image(u) for u in urls) if d]
        try:
            if not imgs and not text:
                tr = {"text_zh": "", "is_bet": False, "images": []}
            else:
                tr = translate(text, imgs, slip_tz(r["account"]))
                if tr and not imgs and is_chinese(text):                 # 中文纯文字帖: 正文原样, 只用模型的投注判断
                    tr["text_zh"] = text
                if tr and rule_not_bet(text):                            # 扫盘/复盘: 规则优先于模型
                    tr["is_bet"] = False
        except Exception as e:  # noqa: BLE001
            logger.warning("推特翻译失败 %s: %s", r["post_id"], e)
            tr = None
        if tr is None:
            with get_db() as conn:
                conn.cursor().execute("UPDATE tweet_posts SET translate_tries=translate_tries+1 WHERE post_id=%s", (r["post_id"],))
            res["failed"] += 1
            continue
        _save_translation(r, imgs, tr)
        res["translated"] += 1
    return res


def _backfilled(account: str) -> bool:
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT backfilled_at FROM tweet_accounts WHERE account=%s", (account,))
        r = cur.fetchone()
    return bool(r and r.get("backfilled_at"))


def _self_hosted() -> Optional[str]:
    return next((_base(h)[0] for h in MIRRORS if h.startswith(("http://", "https://"))), None)


def _is_gone(account: str, post_id: str) -> bool:
    """去自建 nitter 的单帖页确认: 只有明确返回 404 且页面写着 Tweet not found 才算已删除; 限流、报错、超时都不算。"""
    base = _self_hosted()
    if not base:
        return False
    try:
        r = requests.get(f"{base}/{account}/status/{post_id}", headers={"User-Agent": UA}, timeout=30, allow_redirects=False)
    except Exception:  # noqa: BLE001
        return False
    return r.status_code == 404 and "Tweet not found" in r.text


def mark_deleted(account: str, feed: List[Dict[str, Any]], max_checks: int = 5) -> int:
    """作者删帖检测, 删了也不删库里的内容, 只打标记。
    RSS 只有最近约 20 条: 库里比 RSS 里最老一条还新、却不在 RSS 里的帖子, 是"疑似已删除", 再去单帖页确认一次(404 才算)。
    之前被标记、后来又出现在 RSS 里的, 取消标记。"""
    if not feed:
        return 0
    ids = [r["post_id"] for r in feed]
    oldest = min(r["posted_at"] for r in feed)
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("UPDATE tweet_posts SET deleted_at=NULL WHERE account=%s AND deleted_at IS NOT NULL AND post_id IN (%s)" % ("%s", ",".join(["%s"] * len(ids))), (account, *ids))
        cur.execute("SELECT post_id FROM tweet_posts WHERE account=%s AND deleted_at IS NULL AND posted_at>%s AND posted_at>UTC_TIMESTAMP()-INTERVAL 30 DAY "
                    "AND post_id NOT IN (%s) ORDER BY posted_at DESC LIMIT %s" % ("%s", "%s", ",".join(["%s"] * len(ids)), "%s"), (account, oldest, *ids, max_checks))
        cands = [x["post_id"] for x in (cur.fetchall() or [])]
    n = 0
    for pid in cands:
        if _is_gone(account, pid):
            with get_db() as conn:
                conn.cursor().execute("UPDATE tweet_posts SET deleted_at=UTC_TIMESTAMP() WHERE post_id=%s AND deleted_at IS NULL", (pid,))
            n += 1
            logger.info("推特 %s 的帖子 %s 已被作者删除(内容已保留)", account, pid)
    return n


def run_once(account: str) -> Dict[str, Any]:
    """抓一个账号: 首次补抓最近 BACKFILL_DAYS 天(翻页), 之后用 RSS 取最新约 20 条做增量。只存入库, 翻译另外跑。"""
    ensure_tables()
    res: Dict[str, Any] = {"mode": "rss", "fetched": 0, "new": 0, "ok": False}
    if not _backfilled(account):
        res["mode"] = "backfill"
        rows = collect_since(account, BACKFILL_DAYS)
        if rows is not None:
            res.update(fetched=len(rows), new=_store(account, rows), ok=True)
            with get_db() as conn:
                conn.cursor().execute("INSERT INTO tweet_accounts (account, backfilled_at) VALUES (%s, UTC_TIMESTAMP()) ON DUPLICATE KEY UPDATE backfilled_at=UTC_TIMESTAMP()", (account,))
            return res
    rows = fetch_timeline(account)
    if rows is None:
        logger.warning("推特 %s: 所有镜像都没取到(代理或镜像不可用)", account)
        return res
    feed = rows
    cutoff = datetime.utcnow() - timedelta(days=BACKFILL_DAYS)
    rows = [r for r in rows if r["posted_at"] >= cutoff]
    res.update(fetched=len(rows), new=_store(account, rows), ok=True)
    try:
        res["deleted"] = mark_deleted(account, feed)
    except Exception:  # noqa: BLE001
        logger.exception("推特 %s 删帖检测失败", account)
    return res


_state = {"last_run": None}


def _last_run_from_db() -> Optional[datetime]:
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT MAX(fetched_at) m FROM tweet_posts")
        r = cur.fetchone()
    return r.get("m") if r else None


def due(now_utc: datetime, last_run: Optional[datetime], interval_sec: int = FETCH_INTERVAL_SEC) -> bool:
    """距上次成功抓取超过 interval_sec 就该抓; 从没抓过也该抓。(纯函数)"""
    return last_run is None or (now_utc - last_run).total_seconds() >= interval_sec


def tick() -> None:
    ensure_tables()
    now = datetime.utcnow()
    if _state["last_run"] is None:
        _state["last_run"] = _last_run_from_db()
    run_due = due(now, _state["last_run"])
    any_ok = False
    new_backfilled = 0
    for a in accounts():
        fresh = not run_due and not _backfilled(a)
        if fresh and new_backfilled >= 1:                         # 一次一个新账号补抓, 多个新账号分到后面的 tick, 避免同时打一串请求
            continue
        if run_due or fresh:                                      # 新加的账号不用等到明天, 马上补抓最近几天(BACKFILL_DAYS)
            new_backfilled += 1 if fresh else 0
            r = run_once(a)
            any_ok = any_ok or r["ok"]
            logger.info("推特 %s(%s): 取到 %s 条, 新增 %s", a, r["mode"], r["fetched"], r["new"])
    if run_due and any_ok:
        _state["last_run"] = now                                  # 失败(代理/镜像不可用)不记, 下一个 tick 重试
    r = translate_pending()
    if r["translated"] or r["failed"] or r["by_rule"]:
        logger.info("推特处理: 模型 %s 条, 规则 %s 条, 失败 %s 条", r["translated"], r["by_rule"], r["failed"])
    try:
        import tweet_picks
        pr = tweet_picks.process()                                # 推荐项: 抽取 -> 对比赛 -> 赛后判定
        if any(v for d in pr.values() if isinstance(d, dict) for v in d.values()):
            logger.info("推特推荐项: %s", pr)
    except Exception:  # noqa: BLE001
        logger.exception("推特推荐项处理异常")
    try:
        import tweet_push
        ps = tweet_push.process()                                 # 新投注帖推送到手机(没配 PUSHPLUS_TOKEN 就跳过)
        if ps.get("sent") or ps.get("failed"):
            logger.info("推特推送: %s", ps)
    except Exception:  # noqa: BLE001
        logger.exception("推特推送异常")


def _loop() -> None:
    time.sleep(120)
    while True:
        try:
            with get_db() as conn:
                cur = conn.cursor()
                cur.execute("SELECT GET_LOCK('tweet_feed_loop', 0) AS ok")
                if (cur.fetchone() or {}).get("ok"):
                    try:
                        tick()
                    finally:
                        cur.execute("SELECT RELEASE_LOCK('tweet_feed_loop')")
        except Exception:  # noqa: BLE001
            logger.exception("推特抓取任务异常")
        time.sleep(TICK_SEC)


def start() -> None:
    if not (os.getenv("TWEET_PROXY") or "").strip():
        logger.info("未配置 TWEET_PROXY, 跳过推特帖子抓取")
        return
    threading.Thread(target=_loop, daemon=True, name="tweet-feed").start()


# ---------------------------------------------------------------- 读取(接口用)
def _img_item(x: Any, account: str = "") -> Dict[str, Any]:
    if isinstance(x, dict):
        sl = x.get("slip")
        if isinstance(sl, dict):                          # 早期存的金额是原始写法、没有备注字段, 展示时统一格式并补上
            sl = {**sl, "stake": fmt_money(sl.get("stake")), "payout": fmt_money(sl.get("payout"))}
            if "note" not in sl:
                tz = slip_tz(account)
                notes = ([f"图片里的时间是 UTC{tz:+d} 当地时间,已换算成北京时间"] if tz != 8 else []) + (["金额为土耳其里拉(TL)"] if "TL" in f"{sl['stake']} {sl['payout']}" else [])
                sl["note"] = ";".join(notes) or None
        return {"zh": x.get("zh") or "", "slip": sl}
    return {"zh": x or "", "slip": None}                  # 早期只存了一句话


def list_posts(account: Optional[str] = None, limit: int = 30, before: Optional[str] = None, bet_only: bool = True, post_id: Optional[str] = None) -> List[Dict[str, Any]]:
    ensure_tables()
    sql = "SELECT post_id, account, posted_at, text_orig, text_zh, image_zh, image_n, translated_at, deleted_at, manual_result FROM tweet_posts WHERE 1=1"
    args: List[Any] = []
    if account:
        sql += " AND account=%s"
        args.append(account)
    if post_id:
        sql += " AND post_id=%s"
        args.append(post_id)
    elif bet_only:
        sql += " AND is_bet=1"                                    # 默认只看投注/下单帖; 还没判断的(NULL)先不显示
    if before:
        sql += " AND post_id<%s"
        args.append(before)
    sql += " ORDER BY posted_at DESC, post_id DESC LIMIT %s"
    args.append(max(1, min(limit, 100)))
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute(sql, tuple(args))
        rows = list(cur.fetchall() or [])
    try:
        import tweet_picks
        picks = tweet_picks.picks_for([r["post_id"] for r in rows])
    except Exception:  # noqa: BLE001
        logger.exception("推荐项读取失败")
        picks = {}
    out = []
    for r in rows:
        try:
            imgs = json.loads(r["image_zh"]) if r.get("image_zh") else []
        except json.JSONDecodeError:
            imgs = []
        out.append({"postId": r["post_id"], "account": r["account"], "postedAt": (r["posted_at"] + timedelta(hours=8)).strftime("%m-%d %H:%M"),
                    "ts": int(r["posted_at"].replace(tzinfo=timezone.utc).timestamp()), "textOrig": r["text_orig"], "textZh": r["text_zh"],
                    "images": [{"idx": i, **_img_item(imgs[i] if i < len(imgs) else None, r["account"])} for i in range(int(r["image_n"] or 0))],
                    "translated": bool(r["translated_at"]), "url": f"https://x.com/{r['account']}/status/{r['post_id']}",
                    "picks": picks.get(r["post_id"], []), "manualResult": r.get("manual_result"), "deleted": bool(r.get("deleted_at")),
                    "deletedAt": ((r["deleted_at"] + timedelta(hours=8)).strftime("%m-%d %H:%M") if r.get("deleted_at") else None)})
    return out


def latest_bet_ts() -> int:
    """所有账号里最新一条投注贴的发帖时间戳(秒); 没有返回 0。首页红点用。"""
    ensure_tables()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT MAX(posted_at) AS t FROM tweet_posts WHERE is_bet=1")
        r = cur.fetchone()
    t = r and r.get("t")
    return int(t.replace(tzinfo=timezone.utc).timestamp()) if t else 0


def latest_bet_ts_by_account() -> Dict[str, int]:
    """每个账号最新一条投注贴的发帖时间戳(秒); 没有投注贴的账号不出现。页面上各账号的小红点用。"""
    ensure_tables()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT account, MAX(posted_at) AS t FROM tweet_posts WHERE is_bet=1 GROUP BY account")
        rows = list(cur.fetchall() or [])
    return {r["account"]: int(r["t"].replace(tzinfo=timezone.utc).timestamp()) for r in rows if r.get("t")}


def get_image(post_id: str, idx: int) -> Optional[Dict[str, Any]]:
    ensure_tables()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT mime, data FROM tweet_images WHERE post_id=%s AND idx=%s", (post_id, idx))
        return cur.fetchone()
