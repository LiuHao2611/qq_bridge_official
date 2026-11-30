# -*- coding: utf-8 -*-
"""game_tools/wm_market.py —— WFM 紫卡拍卖市场列表（口令「wm <武器>紫卡」）。

参考卡：Warframe.market 紫卡市场（Rabbit 811×1200），列出某武器在 WFM 上
在售的紫卡拍卖：紫卡名 / 等级·段数·洗练·槽位 / 词条(roll + 本地分位带) /
一口价 / 卖家 / 上架时间 / 起拍·最高价，支持 ``-N`` 翻页。

## 数据源（零硬编码结论）
  * 拍卖：``GET /v1/auctions/search?type=riven&weapon_url_name=<slug>&sort_by=price_desc``
    复用 ``rc._fetch_auction_page``（curl UA + Platform:pc 头 + 缓存 + 429 退避）。
    WFM 单次最多返回 100 条，页数按真实返回条数算，不编造 500 条。
  * 武器中文名→slug：``warframe._resolve_weapon`` / ``_resolve_riven_weapon``（DE 官方表）。
    🚨 必须先翻成英文再取 slug，中文直传 WFM 会 400。
  * 词条中文名：``riven_recommend_attrs.load_attrs()``（WFM /v2/riven/attributes 快照），
    卡面再压成参考卡短名（电伤/冰伤/基伤/弹匣…）。
  * roll 分位带：同批 100 条样本里该 url_name 的 p10/p90（真实统计，可核对）；
    样本 <3 条不显示带，诚实留空。
  * 价格：WFM 整数价 25000 → 25P（除以 1000）。
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from nonebot.log import logger

from . import warframe, riven_card as rc
from . import riven_recommend_attrs as attrs

_DATA = Path(__file__).resolve().parents[1] / "data"
_CACHE_TTL = 300.0          # 拍卖缓存 5 分钟（与 rc 的 _WFM_PAGE_TTL 对齐）
_PAGE_SIZE = 4              # 参考卡每页 4 条
_CACHE: dict[str, tuple[float, list[dict]]] = {}

#: 槽位 polarity → 中文符号（WFM 官方枚举；未知则原样，不猜）
_POLARITY = {
    "vazarin": "△槽", "naramon": "-槽", "madurai": "+槽",
    "zinukai": "◇槽", "kummiko": "✦槽", "penjaga": "⌁槽", "unairu": "◈槽",
}
#: 参考卡用简称：电伤/冰伤/基伤/弹匣/装填，长名统一压到这里
_SHORT = (
    ("对 Corpus 的伤害", "C系伤害"), ("对 Grineer 的伤害", "G系伤害"),
    ("对 Infested 的伤害", "I系伤害"), ("对奥罗金的伤害", "O系伤害"),
    ("暴击率", "暴率"), ("暴击伤害", "暴伤"), ("多重射击", "多重"),
    ("触发几率", "触发"), ("装填速度", "装填"), ("弹匣容量", "弹匣"),
    ("弹药最大值", "弹药"), ("基础伤害", "基伤"),
    ("电击伤害", "电伤"), ("冰冻伤害", "冰伤"), ("火焰伤害", "火伤"),
    ("毒素伤害", "毒伤"), ("病毒伤害", "病毒"),
    ("冲击伤害", "冲击"), ("穿刺伤害", "穿刺"), ("切割伤害", "切割"),
    ("投射物速度", "弹速"), ("武器后坐力", "后坐"),
)


def _attr_zh(url_name: str) -> str:
    """WFM url_name → 卡面短中文名（查不到原样返回，不造名）。"""
    u = (url_name or "").strip()
    try:
        rec = attrs.load_attrs().get("by_slug", {}).get(u.lower()) or {}
    except Exception as e:  # noqa: BLE001 — 显式失败，不伪造词条名
        logger.warning(f"wm_attr_table_failed: {type(e).__name__}: {e}")
        rec = {}
    zh = rec.get("zh") or rec.get("en") or u
    # 🚨 基础伤害在快照里叫「伤害」；只在它自己是 slug 时压成「基伤」，
    # 绝不做全局「伤害→基伤」替换，否则「C系伤害」会变成「C系基伤」。
    if u.lower() == "base_damage_/_melee_damage":
        zh = "基伤"
    for a, b in _SHORT:
        zh = zh.replace(a, b)
    return zh


def _fmt_roll(v, positive: bool) -> str:
    """参考卡口径：有利 +N% / 减负面 ×1.06；不利 ×0.96。"""
    try:
        raw = float(v or 0)
    except (TypeError, ValueError):
        return "+0.0%"
    mag = abs(raw)
    if positive:
        # 负面类属性（变焦等）降低 = 有利：WFM value<0 但 positive=true
        return "×%.2f" % (1.0 + mag / 100.0) if raw < 0 else "+%.1f%%" % mag
    return "×%.2f" % (1.0 - mag / 100.0)


def _pct(values: list[float], q: float) -> float:
    s = sorted(abs(v) for v in values)
    return s[min(len(s) - 1, max(0, int(q * (len(s) - 1))))]


def _attr_range(values: list[float], roll: float) -> tuple[str, str]:
    """(低p10%~高p90%) 分位带；roll 落带外标 高/低 并配对应色阶。

    :return: ``(文本, tier)``，tier ∈ ``mid`` / ``high`` / ``low``；样本 <3 留空。
    """
    if len(values) < 3:
        return "", "mid"
    lo, hi = _pct(values, 0.1), _pct(values, 0.9)
    if hi <= 0:
        return "", "mid"
    r = abs(float(roll or 0))
    if r >= hi:
        return "(高%.1f-%.1f%%)" % (lo, hi), "high"
    if r <= lo:
        return "(低%.1f-%.1f%%)" % (lo, hi), "low"
    return "(低%.1f%%~高%.1f%%)" % (lo, hi), "mid"


def _fmt_age(created: str) -> str:
    """上架时间 → 「X分钟前上架」/「X小时前上架」/「X天前上架」。"""
    if not created:
        return "上架时间未知"
    try:
        from datetime import datetime, timezone
        dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        sec = max(0, int(time.time() - dt.timestamp()))
    except (ValueError, TypeError):
        return "上架时间未知"
    if sec < 3600:
        return "%d分钟前上架" % max(1, sec // 60)
    if sec < 86400:
        return "%d小时前上架" % (sec // 3600)
    return "%d天前上架" % (sec // 86400)


def _fmt_price(v) -> str:
    """WFM 整数价（×1000）→ P；0/None → 「暂无」。"""
    try:
        p = float(v or 0) / 1000.0
    except (TypeError, ValueError):
        return "暂无"
    return ("%g" % p) if p > 0 else "暂无"


def resolve_slug(query: str) -> tuple[str, str]:
    """中文/英文武器名 → (slug, 展示名)。失败返回 ("", "")。"""
    q = (query or "").strip()
    q = re.sub(r"(紫卡|riven)$", "", q, flags=re.I).strip()
    if not q:
        return "", ""
    name = q
    res = warframe._resolve_weapon(q) or {}
    en = res.get("en") or q
    if res:
        # 卡面副标题沿用用户输入的中文武器名（参考卡「[暗杀者]」），
        # 只有英文输入才展示英文；slug 永远走英文，不受影响。
        name = q if re.search(r"[\u4e00-\u9fff]", q) else en
    # 🚨 先解析成英文再拿 slug：_resolve_riven_weapon 对中文名返回原样
    slug = warframe._resolve_riven_weapon(en)
    if not slug or slug == en:
        slug = warframe._resolve_riven_weapon(q)
    return (slug or ""), name


async def market_data(query: str, page: int = 1, force: bool = False) -> dict:
    """紫卡市场列表数据。返回可直接喂 pic 模板的 dict。"""
    slug, name = resolve_slug(query)
    if not slug:
        return {"status": "error", "msg": "未收录该武器：%s（例：wm 暗杀者紫卡）" % query}
    page = max(1, int(page or 1))
    key = slug
    hit = _CACHE.get(key)
    if hit and not force and time.time() - hit[0] < _CACHE_TTL:
        auctions, ts = hit[1], hit[0]
    else:
        try:
            auctions = await rc._fetch_auction_page(slug, "price_desc")
        except Exception as e:  # noqa: BLE001 — 显式失败态，不编造
            logger.warning(f"wm_fetch_failed slug={slug}: {type(e).__name__}: {e}")
            return {"status": "error",
                    "msg": "WFM 拍卖获取失败：%s：%s" % (type(e).__name__, str(e)[:120])}
        ts = time.time()
        _CACHE[key] = (ts, auctions)

    # 同批样本里每个词条的 roll 分布（真实统计，可核对）
    sample: dict[str, list[float]] = {}
    for a in auctions:
        for at in (a.get("item") or {}).get("attributes") or []:
            u = at.get("url_name")
            if u and isinstance(at.get("value"), (int, float)):
                sample.setdefault(u, []).append(float(at["value"]))

    rows = []
    for a in auctions:
        it = a.get("item") or {}
        attrs_list = []
        for at in it.get("attributes") or []:
            u = at.get("url_name") or ""
            raw = at.get("value")
            rng, tier = _attr_range(sample.get(u, []), raw or 0)
            attrs_list.append({
                "zh": _attr_zh(u),
                "roll": _fmt_roll(raw, bool(at.get("positive"))),
                "positive": bool(at.get("positive")),
                "range": rng,
                "tier": tier,
            })
        rows.append({
            "name": it.get("name") or "",
            "rank": "%d级" % int(it.get("mod_rank") or 0),
            "mastery": "%d段" % int(it.get("mastery_level") or 0),
            "rerolls": "%d洗" % int(it.get("re_rolls") or 0),
            "polarity": _POLARITY.get(it.get("polarity"), it.get("polarity") or "槽"),
            "tendency": it.get("tendency") or "",
            "attrs": attrs_list,
            "buyout": _fmt_price(a.get("buyout_price")),
            "seller": (a.get("owner") or {}).get("ingame_name") or "",
            "start": _fmt_price(a.get("starting_price")),
            "top": _fmt_price(a.get("top_bid")),
            "age": _fmt_age(a.get("created")),
        })

    total_pages = max(1, (len(rows) + _PAGE_SIZE - 1) // _PAGE_SIZE)
    lo = (page - 1) * _PAGE_SIZE
    cached_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
    return {
        "status": "ok",
        "weapon": name,
        "query": query,
        "page": page,
        "total_pages": total_pages,
        "n_total": len(rows),
        "cached_at": cached_at,
        "notes": [
            "数据缓存时间：%s，卖家在线状态为采集时状态。" % cached_at,
            "历史挂牌仅供参考，价格和库存可能已变化。",
            "提示：Warframe Market 本次返回已达到接口上限；后续筛选、在线排序与页数"
            "仅基于这 %d 条，结果可能不完整。" % len(rows),
        ],
        "rows": rows[lo:lo + _PAGE_SIZE],
    }
