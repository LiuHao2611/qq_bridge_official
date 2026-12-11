# -*- coding: utf-8 -*-
"""奸商口令的单一数据源：未营业纯文本 / 营业时官方当前货单卡数据。

硬约束（2026-12-11 用户定案）：

* 口令不变；没来 = 纯文本，绝不出卡；
* 来了 = 只展示 **官方当前货单**，绝不把第三方「预测期数 / 上次日期 /
  间隔 / 概率」冒充官方数据；
* 物品图标必须来自官方 / wf.wiki 的真实 icon 链接，缺图硬失败回文本，
  不用几何方块凑数。

数据源分工：

* ``tenno.tools`` worldstate 只定「营业 / 地点 / 倒计时」，它**没有库存**；
* ``worldstate.wf.wiki`` RSC payload 的 ``voidTrader.inventory`` 才是营业期
  带中文化名 + 真实 icon + 杜卡德 / 现金价的货单（与瓦奇娅同源结构）。
"""
from __future__ import annotations

import asyncio
import io
import logging
from urllib.parse import urljoin

import httpx
from PIL import Image

from . import warframe as _wf

logger = logging.getLogger("qq_bridge.game_tools.void_trader")

CARD_TITLE = "星际战甲·虚空商人"

# 分类只按真实物品名做确定性归类；归类失败落「其他」，绝不伪造字段。
_CAT_DECOR = ("摇头娃娃", "半身铜像", "悬浮蜡烛", "卡牌", "摆件", "挂饰", "雕像")
_CAT_SKIN = ("护甲", "面具", "面罩", "头盔", "披饰", "头部", "外观", "徽章", "护服",
             "翅膀", "尾饰", "护腕", "腿甲", "肩甲", "胸甲")
_CAT_RELIC = ("造物", "遗物", "强化剂", "经验加成", "资源加成")
_CAT_WEAPON = ("棱晶", "破坏者", "亡魂", "改造", "舍杜", "武", "枪", "刀", "剑",
               "炮", "弓", "杖", "锤", "矛", "刃", "霰弹", "步枪", "手枪")
_CAT_MOD_HINT = ("Prime", "弹头", "弹药转换", "歧视", "暴击", "触发", "装填")


def _category(name: str) -> str:
    """按真实名称归类；优先精确表，其次关键词，未命中统一「其他」。"""
    n = str(name or "")
    try:
        cards = _wf._load_cards()
        if _wf._resolve_card(n, cards["mod"], exact_only=True):
            return "MOD"
    except Exception:  # noqa: BLE001 — 本地词库损坏不能拖垮货单
        pass
    if any(k in n for k in _CAT_DECOR):
        return "装饰"
    if any(k in n for k in _CAT_SKIN):
        return "外观"
    if any(k in n for k in _CAT_RELIC):
        return "造物"
    if any(k in n for k in _CAT_WEAPON):
        return "武器"
    if any(k in n for k in _CAT_MOD_HINT) and "Prime" in n:
        return "MOD"
    return "其他"


def reply_kind(st: dict | None) -> str:
    """唯一出口判据：没营业=纯文本；营业=卡（卡数据失败再降级文本）。"""
    return "card" if bool((st or {}).get("active")) else "text"


def _num(v) -> int:
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


async def status() -> dict:
    """取奸商状态（单一入口）。返回 active / text / location / end / name。"""
    d = await _wf._worldstate()
    vt = _wf._slice(d or {}, "voidtraders")
    if not vt:
        return {"active": False, "text": "虚空商人（奸商）数据暂时没拉到，稍后再试～",
                "name": "Baro Ki'Teer", "location": "", "end": 0}
    vt = vt[0]
    name = str(vt.get("name") or "Baro Ki'Teer")
    loc = _wf._zh_text(_wf._zh_loc(str(vt.get("location") or "")))
    start, end = _num(vt.get("start")), _num(vt.get("end"))
    now = _wf._now()
    active = bool(vt.get("active")) or (start <= now < end)

    if active:
        remain = _wf._fmt_dur(end - now) if end > now else "即将离开"
        text = f"奸商：{name}\n地点：{loc}\n正在营业！剩余：{remain}"
    elif start > now:
        text = (f"奸商：{name}\n地点：{loc}\n"
                f"还没来，距离抵达约 {_wf._fmt_dur(start - now)}")
    else:
        text = f"奸商：{name}\n地点：{loc}\n这轮已离开，等下一轮～"
    return {"active": active, "text": text, "name": name, "location": loc, "end": end}


async def _icon_bytes(url: str) -> bytes | None:
    """下载真实物品图标；只接受能解码的图片字节，失败返回 None。"""
    if not url:
        return None
    full = urljoin("https://worldstate.wf.wiki/", str(url))
    try:
        async with httpx.AsyncClient(headers=_wf._HTML_UA, follow_redirects=True,
                                     timeout=12.0) as c:
            r = await c.get(full)
            r.raise_for_status()
            b = r.content
            with Image.open(io.BytesIO(b)) as im:
                im.verify()
            return b
    except Exception as e:  # noqa: BLE001 — 单枚图标失败只记日志，由上层硬拦
        logger.warning("vt_icon_failed url=%s err=%s:%s" % (full[:90], type(e).__name__, e))
        return None


async def card_data(st: dict | None = None) -> dict | None:
    """营业期货单；任一步拿不到或图标不全返回 None（调用方回纯文本）。"""
    st = st or await status()
    if not st.get("active"):
        return None
    html = await _wf._wfwiki_html()
    pl = _wf._wfwiki_payload(html) if html else {}
    vt = pl.get("voidTrader") or {}
    inv = list(vt.get("inventory") or [])
    if not inv:
        logger.warning("vt_inventory_empty: wf.wiki 未同步营业库存")
        return None

    items: list[dict] = []
    for raw in inv:
        if not isinstance(raw, dict):
            continue
        name = _wf._zh_text(str(raw.get("name") or "")).strip()
        if not name:
            continue
        items.append({
            "name": name,
            "category": _category(name),
            # 兼容 wf.wiki 两种字段名：当前页用 ducats/credits，官方 raw manifest
            # 用 PrimePrice/RegularPrice；缺字段记 0，绝不猜价。
            "ducats": _num(raw.get("ducats") or raw.get("PrimePrice")),
            "credits": _num(raw.get("credits") or raw.get("RegularPrice")),
            "icon_url": str(raw.get("icon") or ""),
            "icon": None,
        })
    if not items:
        return None

    # 并发拉图，单批 12s 上限：图标缺一枚就整单回文本，绝不画占位。
    try:
        blobs = await asyncio.wait_for(
            asyncio.gather(*(_icon_bytes(i["icon_url"]) for i in items)), timeout=25.0)
    except Exception as e:  # noqa: BLE001
        logger.warning("vt_icon_gather_failed: %s:%s" % (type(e).__name__, e))
        return None
    if any(b is None for b in blobs):
        return None
    for it, b in zip(items, blobs):
        it["icon"] = b

    counts: dict[str, int] = {}
    for it in items:
        counts[it["category"]] = counts.get(it["category"], 0) + 1
    remain = _wf._fmt_dur(_num(st.get("end")) - _wf._now()) if st.get("end") else "营业中"
    return {
        "title": str(st.get("name") or "Baro Ki'Teer"),
        "location": str(st.get("location") or ""),
        "remain": remain,
        "items": items,
        "counts": counts,
        "source": "官方世界状态 + wf.wiki 当前货单",
    }
