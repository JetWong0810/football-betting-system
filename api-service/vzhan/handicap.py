"""中文亚盘盘口 -> 系统标准小数(负=主让,正=主受让)。

例: 半一 -> -0.75; 受半一 -> +0.75; 平手 -> 0。
与 500.com 原值(正=主让)相反;与 jczq_ah_history / CLAUDE.md 一致。
"""
from __future__ import annotations

import re
from typing import Optional, Tuple

# 绝对盘口幅度(不含受让符号)。含 V站常见简写与 500 全称。
_MAGNITUDE = {
    "平手": 0.0,
    "平": 0.0,
    "平半": 0.25,
    "平/半": 0.25,
    "平手/半球": 0.25,
    "半球": 0.5,
    "半": 0.5,
    "半一": 0.75,
    "半/一": 0.75,
    "半球/一球": 0.75,
    "一球": 1.0,
    "一": 1.0,
    "一球半": 1.25,
    "一/球半": 1.25,
    "一球/球半": 1.25,
    "球半": 1.5,
    "球半/两": 1.75,
    "球半/两球": 1.75,
    "两球": 2.0,
    "两": 2.0,
    "两/两球半": 2.25,
    "两球/两球半": 2.25,
    "两/两半": 2.25,
    "两球/两半": 2.25,
    "两球半": 2.5,
    "两半": 2.5,
    "两球半/三": 2.75,
    "两球半/三球": 2.75,
    "两半/三": 2.75,
    "两半/三球": 2.75,
    "三球": 3.0,
    "三": 3.0,
    "三/三半": 3.25,
    "三球/三半": 3.25,
    "三球/三球半": 3.25,
    "三半": 3.5,
    "三球半": 3.5,
    "三半/四": 3.75,
    "三球半/四": 3.75,
    "三球半/四球": 3.75,
    "四球": 4.0,
    "四": 4.0,
    "四/四半": 4.25,
    "四球/四半": 4.25,
    "四球/四球半": 4.25,
    "四半": 4.5,
    "四球半": 4.5,
    "四半/五": 4.75,
    "四球半/五": 4.75,
    "四球半/五球": 4.75,
    "五球": 5.0,
    "五": 5.0,
}


def _clean(text: str) -> str:
    t = (text or "").strip()
    t = t.replace("\xa0", "").replace("升", "").replace("降", "")
    t = t.replace("↑", "").replace("↓", "")
    t = t.replace("＋", "+").replace("－", "-").replace("−", "-")
    t = re.sub(r"\s+", "", t)
    # 去掉常见前缀
    for p in ("亚盘", "让球", "盘口"):
        if t.startswith(p):
            t = t[len(p) :]
    return t


def parse_chinese_handicap(text: str) -> Tuple[Optional[float], str]:
    """解析中文亚盘。返回 (标准值负=主让, 清洗后原文)。无法识别 -> (None, 原文)。"""
    raw = _clean(text)
    if not raw:
        return None, ""

    # 已是数字: -0.75 / +0.5 / 0.75 / 0
    m = re.fullmatch(r"([+-]?)(\d+(?:\.\d+)?)", raw)
    if m:
        sign, num = m.group(1), float(m.group(2))
        # 裸正数按主让理解(与中文「半球」一致) -> 负
        if sign == "-":
            return -num, raw
        if sign == "+":
            return num, raw
        # 无符号数字: 若原文像「0.75」默认主让 -> 负; 0 保持 0
        return (0.0 if num == 0 else -num), raw

    # 受让前缀
    recv = False
    body = raw
    if body.startswith("受让"):
        recv, body = True, body[2:]
    elif body.startswith("受"):
        recv, body = True, body[1:]
    elif body.startswith("主受"):
        recv, body = True, body[2:]
    elif body.startswith("主让"):
        recv, body = False, body[2:]

    mag = _MAGNITUDE.get(body)
    if mag is None:
        # 再试去掉末尾「球」
        mag = _MAGNITUDE.get(body.rstrip("球"))
    if mag is None:
        try:
            mag = float(body)
        except ValueError:
            return None, raw

    # 标准: 主让=负; 受(主受让)=正
    val = mag if recv else -mag
    return val, raw


def handicap_to_standard(text: Optional[str] = None, value: Optional[float] = None,
                         *, source: str = "vzhan") -> Optional[float]:
    """统一入口。source=vzhan/standard 时中文与数字按负=主让;
    source=500 时数字按正=主让并取反成标准。"""
    if text:
        v, _ = parse_chinese_handicap(text)
        if v is not None:
            return v
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if source == "500":
        return -f
    return f
