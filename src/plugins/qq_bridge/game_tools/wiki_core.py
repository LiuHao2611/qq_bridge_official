# -*- coding: utf-8 -*-
"""wiki_core —— `wk` 的三段式查询层（2026-12-11 按见山 wiki_query 设计搬来）。

三段式（与 `JianShanAgent/agent-core` 的 wiki_query 同构，MIT 设计）：
  1. ``search(q)``        —— 名字/外号 → 候选（本地目录优先，在线搜索兜底）
  2. ``lookup_name(q)``   —— 玩家叫法 → 正式名（外号 / wiki 重定向 / 本地别名）
  3. ``get_page(title)``  —— 正式名 → 结构化数据或 wiki 摘要（**离线优先**）

为什么离线优先：生产=手机，灰机 API 有 Cloudflare 挑战，提问时现场联网既慢又不稳。
真正的"实时更新"是电脑侧 `tools/wiki_sync.py` 定时拉 recentchanges，把变化写进
本模块的本地目录分片，再用 `phone_deploy.py` 推手机；玩家发口令只查本地缓存。

数据来源（全部是本地快照，不猜、不编）：
  * ``wiki_catalog_{0..N}.json`` —— 名字索引：normalize key → {title, kind, url}
  * ``wiki_pages_{0..N}.json``   —— wiki 摘要：title → {extract, url, revid}
  * ``data/warframe_items/*.json`` —— 官方导出的物品全集（由同步脚本并进目录）

本模块**零 nonebot 依赖**，可在电脑裸 Python、手机 venv、测试桩里直接加载。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

BASE = Path(__file__).resolve().parent
_WIKI_BASE = "https://warframe.huijiwiki.com"
_WIKI_SEARCH = _WIKI_BASE + "/index.php?search="

#: 归一化：小写 + 去所有空白 + 去间隔点（`item_wiki._wkey` 同口径，避免两套）。
_SEP = re.compile(r"[·・•･‧]")
def norm(s) -> str:
    return _SEP.sub("", re.sub(r"\s+", "", str(s or ""))).lower()


@dataclass(frozen=True)
class SearchHit:
    title: str
    kind: str = "page"
    exact: bool = False
    url: str = ""


@dataclass(frozen=True)
class NameMatch:
    title: str
    kind: str = "page"
    aliases: tuple[str, ...] = ()
    exact: bool = True
    url: str = ""


@dataclass
class PageContent:
    title: str
    kind: str = "page"
    url: str = ""
    extract: str = ""
    data: dict = field(default_factory=dict)


#: 每类 wk 卡的来源说明：模板不再写死一套「官方掉落表」糊弄所有物品。
#: 只描述数据实际来自哪份快照，不冒充实时查询。
_FOOTER_BY_KIND = {
    "资源": "数据：DE 官方语言表（双衍王境）+ 官方图标库 · 描述逐字取自客户端",
    "遗物": "数据：官方遗物掉落表 + 本机物品快照 · 概率为未精炼（Intact）",
    "赋能": "数据：官方赋能表 + 本机掉落表 · 效果按等级换算",
    "战甲": "数据：官方战甲表 + 本机掉落快照 · 中文名以官方客户端为准",
    "武器": "数据：官方武器表 + 本机掉落快照 · 中文名以官方客户端为准",
    "特殊物品": "数据：官方掉落表 + 本机物品快照 · 中文名以官方客户端为准",
    "wiki": "数据：灰机 Wiki 本地快照 · 正文逐字取自 wiki，点官网看最新译文",
}


def _footer_for(kind: str) -> str:
    return _FOOTER_BY_KIND.get(
        str(kind or ""),
        "数据：官方掉落表 + 本机物品快照 · 中文名以官方客户端为准，未本地化的保留英文")


def wiki_page_url(title: str) -> str:
    from urllib.parse import quote
    t = str(title or "").strip().replace(" ", "_")
    return (_WIKI_BASE + "/wiki/" + quote(t, safe="()_',.&-")) if t else ""


def wiki_search_url(name: str) -> str:
    from urllib.parse import quote
    return (_WIKI_SEARCH + quote(str(name or ""), safe="")) if name else ""


def _shards(prefix: str) -> list[dict]:
    out = []
    for p in sorted(BASE.glob(prefix + "*.json")):
        # 只认 `prefix` + 数字.json，避免把别的分片数据吸进来
        if not re.fullmatch(re.escape(prefix) + r"\d+\.json", p.name):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8")) or {}
            if isinstance(d, dict):
                out.append(d)
        except Exception:
            continue
    return out


@dataclass
class WikiIndex:
    """本地目录 + 别名 + 摘要。加载一次，查多次；分片缺失不影响其它分片。"""

    catalog: dict = field(default_factory=dict)
    pages: dict = field(default_factory=dict)
    rev: str = ""

    @classmethod
    def load(cls) -> "WikiIndex":
        cat: dict[str, dict] = {}
        for shard in _shards("wiki_catalog_"):
            for k, v in shard.items():
                if isinstance(v, dict):
                    cat.setdefault(norm(k), v)
        pages: dict[str, dict] = {}
        for shard in _shards("wiki_pages_"):
            for k, v in shard.items():
                if isinstance(v, dict):
                    pages.setdefault(str(k), v)
        state = BASE / "wiki_sync_state.json"
        rev = ""
        try:
            st = json.loads(state.read_text(encoding="utf-8")) or {}
            rev = str(st.get("cursor") or st.get("timestamp") or "")
        except Exception:
            pass
        return cls(cat, pages, rev)

    def lookup_name(self, name: str) -> NameMatch | None:
        """玩家叫法（正式名/中文名/外号）→ wiki 正式条目，精确优先。"""
        key = norm(name)
        if not key:
            return None
        hit = self.catalog.get(key)
        if not hit:
            # 外号存在别名列（不是主键）：别名表里的「蘑菇甲→Nokko」走这里
            for _k, _v in self.catalog.items():
                rec = _v or {}
                aliases = list(rec.get("aliases") or ())
                if isinstance(aliases, str):
                    aliases = [aliases]
                if rec.get("zh"):
                    aliases.append(str(rec["zh"]))
                if key in {norm(a) for a in aliases}:
                    hit = _v
                    break
        if not hit:
            # 目录没登记时，摘要页标题本身也算一个可查条目
            for title in self.pages:
                if norm(title) == key:
                    hit = {"title": title, "kind": "wiki"}
                    break
        if not hit:
            return None
        title = str(hit.get("title") or "").strip()
        if not title:
            return None
        aliases = hit.get("aliases") or ()
        if isinstance(aliases, str):
            aliases = (aliases,)
        return NameMatch(
            title=title,
            kind=str(hit.get("kind") or "wiki"),
            aliases=tuple(str(a) for a in aliases),
            exact=True,
            url=str(hit.get("url") or wiki_page_url(title)),
        )

    def search(self, q: str, limit: int = 5) -> list[SearchHit]:
        key = norm(q)
        if not key:
            return []
        out: list[SearchHit] = []
        seen: set[str] = set()
        # 精确优先，其次前缀/包含（与见山 `_CharacterIndex.match` 同口径）
        for k, hit in self.catalog.items():
            title = str(hit.get("title") or "")
            if not title or norm(title) in seen:
                continue
            alias_set = {norm(a) for a in (hit.get("aliases") or ())}
            if hit.get("zh"):
                alias_set.add(norm(hit["zh"]))
            exact = k == key or key in alias_set
            partial = (not exact) and (k.startswith(key) or key in k)
            if exact or partial:
                out.append(SearchHit(title, str(hit.get("kind") or "wiki"),
                                     exact, str(hit.get("url") or wiki_page_url(title))))
                seen.add(norm(title))
        out.sort(key=lambda h: (not h.exact, len(h.title)))
        return out[:limit]

    def get_page(self, title: str) -> PageContent | None:
        t = str(title or "").strip()
        if not t:
            return None
        rec = self.pages.get(t)
        if rec is None:
            for k, v in self.pages.items():
                if norm(k) == norm(t):
                    rec = v
                    break
        if rec is None:
            return None
        data = dict(rec.get("data") or {})
        for key in ("infobox", "wiki_warframe"):
            if rec.get(key):
                data[key] = dict(rec[key])
        if rec.get("howto_links"):
            data["howto_links"] = list(rec["howto_links"])
        return PageContent(
            title=t,
            kind=str(rec.get("kind") or "wiki"),
            url=str(rec.get("url") or wiki_page_url(t)),
            extract=str(rec.get("extract") or ""),
            data=data,
        )


def resolve(word: str, index: WikiIndex | None = None) -> NameMatch | None:
    """只做"名字对齐"，不取内容；`wk` 的第二步。"""
    return (index or WikiIndex.load()).lookup_name(word)


def get_page(title: str, index: WikiIndex | None = None) -> PageContent | None:
    """只取内容；`wk` 的第三步。"""
    return (index or WikiIndex.load()).get_page(title)


def page_howto_links(page: PageContent) -> list[tuple[str, str]]:
    """wiki 页里存的 `[[目标|显示名]]` → `(显示名, 条目URL)`；缺目标就丢掉。"""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for pair in page.data.get("howto_links") or []:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        label = str(pair[0] or "").strip()
        target = str(pair[1] or "").strip()
        url = wiki_page_url(target)
        if not label or not url or url in seen:
            continue
        seen.add(url)
        out.append((label[:10], url))
    return out


def wiki_summary_card(page: PageContent, spell: str = "") -> dict:
    """wiki 条目 → `item_wiki` 模板能吃的数据；没有结构化属性也不回"没找到"。

    只放 wiki 原文摘要（``prop=extracts`` 逐字取回）与可核实的元数据，
    不拿字段推断数值、不编造来源。
    """
    title = page.title
    extract = str(page.extract or "").strip()
    # wiki 的 `== 入手方法 ==` → 卡面【入手方法】，与既有卡片视觉语言一致
    extract = re.sub(r"^=+\s*(.*?)\s*=+\s*$", r"【\1】", extract, flags=re.M)
    extract = re.sub(r"\n{3,}", "\n\n", extract).strip()
    if len(extract) > 420:
        extract = extract[:417].rstrip("，。；、 ") + "…"
    # 属性面板按页面原文取（生命/护盾/护甲/能量/最高等级/冲刺速度…），
    # 取不到才退回通用元信息；绝不补默认值。
    stats = [(k, v) for k, v in (page.data.get("infobox") or {}).items()
             if k and v]
    if not stats:
        stats = [("条目", "灰机 Wiki"), ("类型", "wiki 摘要")]
    if spell:
        stats.append(("查询", str(spell)[:18]))
    blocks: list[dict] = []
    if extract:
        blocks.append({"kind": "text", "title": "wiki 摘要（原文）", "body": extract})
    elif page.data.get("infobox"):
        blocks.append({"kind": "text", "title": "收录状态",
                       "body": "该条目正文摘要为空，属性面板已按 wiki 页面原文取回；"
                               "技能/背景等详细文案请点官网按钮。"})
    else:
        blocks.append({"kind": "text", "title": "wiki 摘要（原文）",
                       "body": "这条 wiki 条目目前没有可引用的正文摘要，点官网按钮查看原文。"})
    out = {
        "card": "item_wiki",
        "kind": "wiki",
        "title": title,
        "sub": "灰机 Wiki · 本地快照" + ((" · " + str(spell)) if spell else ""),
        "badge": "wiki",
        "stats": stats,
        "blocks": blocks,
        "icon": {},
        "wiki_url": page.url or wiki_page_url(title),
    }
    links = page_howto_links(page)
    if links:
        out["howto_links"] = links[:6]
    return out


def catalog_only_card(match: NameMatch, spell: str = "") -> dict:
    """目录有这个名字、但 wiki 正文还没抓到时的诚实兜底卡。

    例：别名表已有「蘑菇甲→Nokko」，但 wiki 模块与官方快照都还没有 Nokko 条目。
    **不许编数值/技能**，只告诉玩家"目录已登记、详情未收录"，并给 wiki 搜索入口。
    """
    title = match.title
    blocks = [{
        "kind": "text", "title": "收录状态",
        "body": ("本地目录已登记这个名字，但 wiki 正文 / 官方快照还没有可引用的详细资料。"
                 "不编造属性与技能；可点官网按钮到灰机 wiki 查最新译文。"),
    }]
    aliases = [str(a) for a in (match.aliases or []) if a]
    if aliases:
        blocks.append({"kind": "text", "title": "已知叫法",
                       "body": "、".join(aliases[:8])})
    return {
        "card": "item_wiki", "kind": "wiki", "title": title,
        "sub": "目录已登记 · 正文未收录" + ((" · " + str(spell)) if spell else ""),
        "badge": "目录", "stats": [("来源", str(match.kind or "wiki"))],
        "blocks": blocks, "icon": {},
        "wiki_url": match.url or wiki_page_url(title),
    }


def wiki_warframe_card(page: PageContent, spell: str = "") -> dict:
    """wiki-only 战甲 → 与电男（Volt）同构的战甲卡。

    字段来自 wiki 页面原文：属性面板（生命/护盾/护甲/能量/冲刺）+ Codex 简介 +
    `/Abilities` 子页的被动与 4 个技能 + 入手方法。**绝不拿通用摘要卡冒充战甲卡。**
    """
    wf = page.data.get("wiki_warframe") or {}
    info = page.data.get("infobox") or {}
    order = (("生命值", "生命"), ("护盾", "护盾"), ("护甲", "护甲"),
             ("能量", "能量"), ("冲刺速度", "冲刺"), ("最高等级", "最高等级"))
    stats = [(label, str(info[src])) for src, label in order if info.get(src)]
    if not stats:
        stats = [("条目", "灰机 Wiki")]
    blocks: list[dict] = []
    if wf.get("codex"):
        blocks.append({"kind": "text", "title": "简介", "body": str(wf["codex"])[:360]})
    if wf.get("passive"):
        blocks.append({"kind": "text", "title": "被动", "body": str(wf["passive"])[:360]})
    if wf.get("abilities"):
        blocks.append({
            "kind": "list", "title": "技能",
            "items": [{"name": str(a.get("name") or ""), "sub": "",
                       "desc": str(a.get("desc") or "")}
                      for a in wf["abilities"]],
        })
    # 入手方法单独从 extracts 里切出来，不把发布日期/背景故事混进去
    acq = ""
    m = re.search(r"==\s*入手方法\s*==(.*?)(?=\n==|\Z)", str(page.extract or ""), re.S)
    if m:
        acq = re.sub(r"\s+", " ", m.group(1)).strip()
    if acq:
        blocks.append({"kind": "text", "title": "入手方法", "body": acq[:360]})
    if not blocks:
        blocks.append({"kind": "text", "title": "收录状态",
                       "body": "wiki 页面没有可引用的正文摘要，点官网按钮查看原文。"})
    # 蓝链按钮：这是电男卡上那排蓝字的同款能力，不是只有「官网」一个链接。
    #   目标是真物品 → wk 回调（点了直接出卡）；
    #   不是物品（赏金/任务/地点/NPC）→ wiki 条目页 link（蓝色跳转）。
    from . import item_wiki as iw  # noqa: PLC0415
    howto_cards: list[tuple[str, str]] = []
    howto_links: list[tuple[str, str]] = []
    seen_url: set[str] = set()
    for pair in wf.get("howto_links") or []:
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            continue
        label = str(pair[0] or "").strip()
        target = str(pair[1] or "").strip()
        if not label or not target:
            continue
        hit = iw._exact_card_name(target) or iw._exact_card_name(label)
        if hit:
            if not any(c[1] == "wk " + hit for c in howto_cards):
                howto_cards.append((label[:10], "wk " + hit))
            continue
        url = wiki_page_url(target)
        if url and url not in seen_url:
            seen_url.add(url)
            howto_links.append((label[:10], url))

    icon_file = str(wf.get("icon_file") or "")
    out = {
        "card": "item_wiki", "kind": "战甲", "title": page.title,
        "sub": " · ".join([x for x in (page.title, "战甲", "普通") if x]),
        "badge": "WIKI",
        "stats": stats, "blocks": blocks, "icon": {},
        # kind 是「战甲」只为复用战甲卡版式，但数据来自 wiki 而非官方快照，
        # 来源说明必须如实写 wiki（否则 _finalize_card 会按 kind 套「官方战甲表」）。
        "footer": "数据：灰机 Wiki 本地快照 · 属性/技能逐字取自 wiki 页面",
        "wiki_url": page.url or wiki_page_url(page.title),
    }
    if howto_cards:
        out["howto_cards"] = howto_cards[:4]
    if howto_links:
        out["howto_links"] = howto_links[:6]
    if icon_file:
        p = BASE / "wiki_icons" / icon_file
        if p.exists():
            out["icon_file"] = str(p)
    return out


def _finalize_card(data: dict, spell: str, index: WikiIndex | None = None) -> dict:
    """给每张结构化 wk 卡补齐「来源说明」与「至少一个内部跳转按钮」。

    2026-12-12 用户截图「wk 总是缺按钮缺来源说明缺图片」——三缺里前两缺都在这里
    根治。所有出卡路径（精确 / 别名对齐 / wiki 卡）都必须过这一道，不能有漏网的
    分支。只补真实 wiki 域名链接，不编口令、不伪造掉落来源。
    """
    # 每张 wk 卡都要有准确的来源说明。过去只有 item_wiki 模板里一句写死的
    # 「官方掉落表 + 本机快照」，资源 / 遗物 / 赋能其实根本不是这个来源，
    # 玩家看到的就是「缺来源说明」。这里按 kind 兜底，各 builder 可显式覆盖。
    data.setdefault("footer", _footer_for(data.get("kind")))
    # 结构化卡如果没有任何跳转按钮，补上该 wiki 页的入手蓝链；
    # 已有来源/互跳/正文链接的卡不动，避免重复。
    if not any(data.get(k) for k in
               ("howto_links", "howto_cards", "links", "item_links")):
        try:
            idx0 = index or WikiIndex.load()
            page = None
            for key in (spell, data.get("title"), data.get("zh"), data.get("en")):
                page = idx0.get_page(str(key)) if key else None
                if page:
                    break
            links = page_howto_links(page) if page else []
            if links:
                data["howto_links"] = links[:6]
        except Exception:
            pass
    # 仍没有任何内部跳转就补一个「条目页」链接（官网搜索按钮之外至少两个）。
    if not any(data.get(k) for k in
               ("howto_links", "howto_cards", "links", "item_links")):
        title = str(data.get("title") or data.get("zh") or data.get("en") or "").strip()
        if title:
            data["howto_links"] = [(title[:10], wiki_page_url(title))]
    return data


def build(word: str, index: WikiIndex | None = None) -> dict | None:
    """`wk` 总入口：精确卡 → 别名对齐 → wiki 摘要卡，三段式。

    1. 先走老 `item_wiki.build(word)`：全部既有物品行为逐字节不变；
    2. 没命中则用本地目录对齐正式名（外号 / wiki 重定向），再试一次精确卡；
    3. 仍没有结构化数据：有 wiki 摘要就出摘要卡，只有目录就出诚实兜底卡。
       任何情况下都不回"没找到"（除了玩家输入本来就没有任何候选）。
    """
    from . import item_wiki as iw  # noqa: PLC0415 — 避免模块级循环 import
    spell = str(word or "").strip()
    data = iw.build(spell)
    if data:
        return _finalize_card(data, spell, index)
    idx = index or WikiIndex.load()
    match = idx.lookup_name(spell)
    if not match:
        # 目录没有精确命中，给候选提示（由调用方决定怎么发）
        return None
    canonical = iw.build(match.title)
    if canonical:
        return _finalize_card(canonical, spell, index)
    page = idx.get_page(match.title)
    if page and page.data.get("wiki_warframe"):
        return _finalize_card(wiki_warframe_card(page, spell), spell, index)
    if page and (page.extract or page.data.get("infobox")):
        return _finalize_card(wiki_summary_card(page, spell), spell, index)
    return _finalize_card(catalog_only_card(match, spell), spell, index)


def coverage(index: WikiIndex | None = None) -> dict:
    """A/B 双分母覆盖率（给门禁/报告用，不参与玩家查询）。"""
    idx = index or WikiIndex.load()
    return {
        "catalog_keys": len(idx.catalog),
        "wiki_pages": len(idx.pages),
        "cursor": idx.rev,
    }
