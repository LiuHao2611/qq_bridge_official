# -*- coding: utf-8 -*-
"""tools/fetch_wiki_howto.py —— 从灰机 wiki 逐页抓「入手方法」，写进包内 wiki_howto.json。

为什么要这个脚本（2026-12-11 用户连骂两次的根因）：
  官方掉落表只记录"掉落"。大量武器/战甲是商店、道场研究、任务、活动获得的，
  掉落表里本来就没有记录。我先后用「官方掉落表无记录」和「marketCost 推商店价」
  糊弄，结果 Volt 被写成「商店 75 白金」——wiki 实际是「道场 Tenno 实验室 +
  武形秘仪台风 6 万信用币」。**来源只能照 wiki 原文，不能从任何数据字段推断。**

通道（沿用 tools/fetch_wiki_mod_cards.py 的经验）：
  * 灰机 API 在 Cloudflare 托管挑战后面，普通 HTTP 一律 403；
    必须用真浏览器（Playwright）在页面上下文里 fetch，才带 cf_clearance。
  * 英文名页面多数是 `#重定向 [[中文名]]`，请求要带 `redirects=1`。
  * ⚠️ API 返回的 `pages` 是**按 pageid 排序**，不是请求顺序 —— 必须靠
    `redirects` 数组 / title 反查对应，否则会张冠李戴（第一版就这么错位了）。

用法（项目根目录）：
    py -3 tools/fetch_wiki_howto.py --all
    py -3 tools/fetch_wiki_howto.py --all --gap 1.2 --limit 50
    py -3 tools/fetch_wiki_howto.py --one "Volt"
    py -3 tools/fetch_wiki_howto.py --links     # 只补正文里的蓝色 wiki 链接目标
    py -3 tools/fetch_wiki_howto.py --all-items # 全分类批量补蓝链（一次 40 个标题）
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "plugins" / "qq_bridge" / "game_tools" / "wiki_howto.json"
#: 2026-12-11 补：正文里的蓝色 wiki 链接目标。旧抓取把 `[[Conclave|武形秘仪]]`
#: 压成「武形秘仪」，目标 Conclave 直接丢了 ⇒ 卡片没法复刻官网的蓝色跳转链接。
#: 另存，避免改动 wiki_howto.json 的「名字→字符串」契约（169 条已核对）。
#: 🚨 全分类扫出 1970 条 / 354KB，单文件撞 200KB 闸 ⇒ 按 item_wiki.links_shard
#: 分 4 片写；读取端把 4 片 merge 回一张表。
LINKS_SHARDS = 4
OUT_LINKS = OUT.with_name("wiki_howto_links.json")   # 历史单文件，读完即迁走后删除


def links_path(i: int) -> Path:
    return OUT.with_name("wiki_howto_links_%d.json" % i)


def read_links() -> dict:
    out = {}
    for i in range(LINKS_SHARDS):
        p = links_path(i)
        if p.exists():
            try:
                out.update(json.loads(p.read_text(encoding="utf-8")) or {})
            except Exception:
                pass
    if not out and OUT_LINKS.exists():   # 兼容迁移前的单文件
        try:
            out = json.loads(OUT_LINKS.read_text(encoding="utf-8")) or {}
        except Exception:
            pass
    return out


def write_links(data: dict) -> None:
    from src.plugins.qq_bridge.game_tools import item_wiki as iw
    buckets: list[dict] = [{} for _ in range(LINKS_SHARDS)]
    for name, links in data.items():
        buckets[iw.links_shard(name)][name] = links
    for i, part in enumerate(buckets):
        links_path(i).write_text(json.dumps(part, ensure_ascii=False, indent=1),
                                 encoding="utf-8")
    if OUT_LINKS.exists():              # 迁移完成，删掉超限的老文件
        OUT_LINKS.unlink()
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

#: 正文里能体现"怎么获得"的动词（用于没有「入手方法」章节的页面）
KEEP = re.compile(
    r"(研究(获得|解锁)?|实验室|道场|商店|市场|购买|兑换|换取|奖励|掉落|任务|"
    r"入侵|赏金|活动|集团|声望|铸造|蓝图|雕文|掉宝|直播)")
#: wiki 标记清洗
TAG = [
    # 先保住数值模板的"值"：{{cc|7,500}} → 7,500，否则清洗完价格就没了
    (re.compile(r"\{\{\s*(cc|pc|sc)\s*\|\s*([^}|]+?)\s*\}\}", re.I), r"\2"),
    (re.compile(r"\{\{\s*ver\s*\|[^}]*\}\}"), ""),
    (re.compile(r"\{\{[^{}]*\}\}"), ""),
    (re.compile(r"\[\[[^\]|]+\|([^\]]+)\]\]"), r"\1"),
    (re.compile(r"\[\[([^\]]+)\]\]"), r"\1"),
    (re.compile(r"</?[A-Za-z][^>]*>"), ""),
    (re.compile(r"'''?"), ""),
]


def clean(text: str) -> str:
    out = text or ""
    for rx, rep in TAG:
        out = rx.sub(rep, out)
    out = re.sub(r"\n+", " ", out)
    out = re.sub(r"\s+", " ", out)
    return out.strip(" ，。;；")


#: `[[Conclave|武形秘仪]]` → (显示名, 目标页面)；`[[道场]]` → (道场, 道场)。
WIKI_LINK = re.compile(r"\[\[([^\]|#]+?)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]")
#: 不是物品页的命名空间：文件/模板/分类/帮助等，跳过去没有图鉴意义。
_LINK_SKIP = re.compile(
    r"^:?(File|Image|Template|Category|Help|MediaWiki|Module|分类|en|zh):", re.I)


def extract_howto_links(wikitext: str) -> list[list[str]]:
    """从「入手方法」正文抽蓝色 wiki 链接，返回 [[显示名, 目标页], …] 去重。"""
    t = wikitext or ""
    m = re.search(r"==+\s*入手方法[^=]*==+(.*?)(?=\n==[^=]|\Z)", t, re.S)
    seg = m.group(1) if m else ""
    if not seg:
        # 没有「入手方法」章节时，和 extract_howto 的兜底口径保持一致：
        # 只取正文前面那一段（模板之后、特性/附注之前）。
        seg = re.split(r"==\s*(特性|附注|提示|小常识|漏洞|影音|更新历史|另见|引用)", t)[0]
    out: list[list[str]] = []
    seen: set[tuple[str, str]] = set()
    for mo in WIKI_LINK.finditer(seg):
        target = str(mo.group(1) or "").strip()
        label = str(mo.group(2) or target).strip()
        if not target or _LINK_SKIP.match(target) or len(label) < 2:
            continue
        key = (label, target)
        if key not in seen:
            seen.add(key)
            out.append([label, target])
    return out[:6]


def extract_howto(wikitext: str) -> str:
    """先找 `==入手方法==` 章节；没有就在正文里挑"获取语义"的句子。"""
    t = wikitext or ""
    m = re.search(r"==+\s*入手方法[^=]*==+(.*?)(?=\n==[^=]|\Z)", t, re.S)
    if m:
        got = clean(m.group(1))
        if got and "无" != got:
            return got[:220]
    # 去掉模板/尾部章节，只看正文段落
    body = re.split(r"==\s*(特性|附注|提示|小常识|漏洞|影音|更新历史|另见|引用)", t)[0]
    body = re.sub(r"\{\{BuildAutomatic.*?\}\}", " ", body, flags=re.S)
    body = re.sub(r"\{\{(WeaponChar|Acquisition).*?\}\}", " ", body, flags=re.S)
    sents = re.split(r"(?<=[。！？\n])", body)
    picked = [clean(s) for s in sents if clean(s) and KEEP.search(clean(s))]
    picked = [p for p in picked if 8 <= len(p) <= 160]
    return picked[0][:220] if picked else ""


def targets() -> list[str]:
    """需要核对的物品：掉落表查不到来源的（与 item_wiki 判定一致）。"""
    from src.plugins.qq_bridge.game_tools import item_wiki as iw

    names: list[str] = []
    for f in ("Warframes.json", "Primary.json", "Secondary.json", "Melee.json",
              "Arch-Gun.json", "SentinelWeapons.json", "ExtraWeapons.json"):
        try:
            rows = iw._read_json(f)
        except Exception:
            continue
        for r in rows:
            if isinstance(r, dict) and str(r.get("name") or "").strip():
                names.append(str(r["name"]).strip())
    out = []
    for nm in sorted(set(names)):
        d = iw.build(nm)
        if not d:
            continue
        for b in (d.get("blocks") or []):
            if "获取" not in str(b.get("title") or ""):
                continue
            rows_ = b.get("rows") or []
            lines = [" ".join(str(c) for c in r) for r in rows_]
            if (not rows_) or all("无记录" in x for x in lines):
                out.append(nm)
                break
    return out


def all_item_names() -> list[str]:
    """``wk`` 能出的**全部分类**物品名（2026-12-11 用户「其它分类别遗漏」）。

    和 :func:`targets` 的区别：那个只收「掉落表为空、需要 wiki 来源兜底」的
    169 件；这里收战甲/全武器/赋能/遗物/特殊物品全部名字，逐页看正文有没有
    蓝色 wiki 链接。一次 API 请求最多 40 个标题（批量），避免逐页抓要半小时。
    """
    from src.plugins.qq_bridge.game_tools import item_wiki as iw

    names: set[str] = set()
    for f in ("Warframes.json", "Primary.json", "Secondary.json", "Melee.json",
              "Arch-Gun.json", "SentinelWeapons.json", "ExtraWeapons.json",
              "Arcanes.json"):
        try:
            rows = iw._read_json(f)
        except Exception:
            continue
        for r in rows:
            if not isinstance(r, dict):
                continue
            nm = str(r.get("name") or "").strip()
            if nm:
                names.add(nm)
    for r in iw._relics():
        nm = str((r or {}).get("name") or "").strip()
        if nm:
            names.add(nm)
    names.update(k for k in iw._drop_index() if k)
    return sorted(names)


def _batch_titles(qd: dict, wanted: list[str]) -> dict[str, dict]:
    """把批量 API 的 pages 按**请求顺序**对回名字（pages 按 pageid 排，不能按序取）。"""
    norm = {str(x.get("from") or ""): str(x.get("to") or "")
            for x in (qd.get("normalized") or [])}
    red = {str(x.get("from") or ""): str(x.get("to") or "")
           for x in (qd.get("redirects") or [])}
    pages = {str(p.get("title") or ""): p
             for p in (qd.get("pages") or {}).values() if "missing" not in p}
    out: dict[str, dict] = {}
    for w in wanted:
        t = norm.get(w, w)
        for _ in range(4):     # 重定向链最多追 4 跳，防循环
            nxt = red.get(t, t)
            if nxt == t:
                break
            t = nxt
        p = pages.get(t)
        if p:
            out[w] = p
    return out


# ---------------------------------------------------------------------------
# 过盾抓取（async + 系统 Edge）
# ---------------------------------------------------------------------------
#: 灰机 API 在 Cloudflare 挑战后，普通 HTTP 一律 403。本机装不到与 playwright
#: 匹配的 chromium（1.66 要新版，已有 1234/1243 是旧版），但系统装了 Edge 158，
#: 用 `channel="msedge"` 直接过盾，免下载。async API 也不与环境的 event loop 冲突。
BASE = "https://warframe.huijiwiki.com"


class WikiApi:
    def __init__(self, api_gap: float = 1.1):
        self.gap = api_gap
        self._last = 0.0
        self._browser = None
        self._page = None
        self._pw = None

    async def __aenter__(self):
        from playwright.async_api import async_playwright
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(
            headless=True, channel="msedge",
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
        ctx = await self._browser.new_context(
            locale="zh-CN", viewport={"width": 1280, "height": 900},
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"))
        self._page = await ctx.new_page()
        # 先访问首页，让 CF 挑战通过、cookie 落地
        await self._page.goto(BASE + "/wiki/首页", wait_until="domcontentloaded",
                              timeout=90000)
        return self

    async def __aexit__(self, *exc):
        try:
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass

    async def get_json(self, query: str, retries: int = 3):
        url = BASE + "/api.php?" + query
        for attempt in range(retries):
            wait = self.gap - (time.time() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                # ⚠️ 必须 credentials:'include' 带上 CF 挑战后的 cookie，
                # 否则即使页面本身能打开，API 仍 403（项目 tools/fetch_wiki_mod_cards
                # 就是这么过盾的，别自己发明写法）。
                status, text = await self._page.evaluate(
                    "async (u) => { const r = await fetch(u, {credentials:'include'});"
                    " return [r.status, await r.text()]; }", url)
                self._last = time.time()
                if status == 200:
                    return json.loads(text)
                print(f"    HTTP {status}，退避重试")
                await asyncio.sleep(self.gap * (2 ** (attempt + 1)))
            except Exception as e:
                self._last = time.time()
                print(f"    异常 {type(e).__name__}: {str(e)[:60]}，退避重试")
                await asyncio.sleep(self.gap * (2 ** (attempt + 1)))
        return None


async def run(names: list[str], gap: float, links_only: bool = False) -> None:
    have = {}
    if OUT.exists():
        try:
            have = json.loads(OUT.read_text(encoding="utf-8"))
        except Exception:
            have = {}
    have_links = read_links()
    # 两种模式：默认抓「入手方法」正文；--links 只补已有 169 条的链接目标。
    todo = [x for x in names if x and x not in (have_links if links_only else have)]
    print(f"待抓 {len(todo)} 条（已有 {len(have_links if links_only else have)} 条"
          f"{'，链接模式' if links_only else ''}）")
    if not todo:
        return
    ok = miss = 0
    async with WikiApi(api_gap=gap) as api:
        for i, name in enumerate(todo, 1):
            try:
                q = ("action=query&titles=%s&prop=revisions&rvslots=main&rvprop=content"
                     "&format=json&redirects=1" % _q(name))
                data = await api.get_json(q)
                got = ""
                links: list[list[str]] = []
                if data:
                    qd = data.get("query", {}) or {}
                    red = {r["from"]: r["to"] for r in (qd.get("redirects") or [])}
                    want = red.get(name, name)
                    for _pid, page in (qd.get("pages", {}) or {}).items():
                        # 🔴 pages 是按 pageid 排序的，必须核对标题，否则张冠李戴
                        if "missing" in page or page.get("title") != want:
                            continue
                        try:
                            txt = page["revisions"][0]["slots"]["main"]["*"]
                        except Exception:
                            continue
                        got = extract_howto(txt)
                        links = extract_howto_links(txt)
                        break
                if links_only:
                    if links:
                        have_links[name] = links
                        ok += 1
                    else:
                        miss += 1
                elif got:
                    have[name] = got
                    if links:
                        have_links[name] = links
                    ok += 1
                else:
                    miss += 1
                print(f"[{i}/{len(todo)}] {name} -> "
                      f"{links if links_only else (got[:64] or '(无)')}", flush=True)
                if i % 10 == 0:
                    OUT.write_text(json.dumps(have, ensure_ascii=False, indent=1),
                                   encoding="utf-8")
                    write_links(have_links)
            except Exception as e:  # noqa: BLE001 — 单页失败不影响整轮
                miss += 1
                print(f"[{i}/{len(todo)}] {name} !! {type(e).__name__}: {str(e)[:60]}", flush=True)
    OUT.write_text(json.dumps(have, ensure_ascii=False, indent=1), encoding="utf-8")
    write_links(have_links)
    print(f"完成：抓到 {ok}，未抓到 {miss}，正文 {len(have)} 条 -> {OUT}，"
          f"链接 {len(have_links)} 条 -> {LINKS_SHARDS} 个分片")


async def run_all_items(batch: int, gap: float) -> None:
    """全分类批量补链：一次 API 请求 40 个标题，已核对过的条目不覆写。"""
    have_links = read_links()
    names = [n for n in all_item_names() if n not in have_links]
    print(f"全分类待扫 {len(names)} 个（已有链接 {len(have_links)} 条）", flush=True)
    ok = miss = 0
    async with WikiApi(api_gap=gap) as api:
        for i in range(0, len(names), batch):
            chunk = names[i:i + batch]
            q = ("action=query&titles=%s&prop=revisions&rvslots=main&rvprop=content"
                 "&format=json&redirects=1" % "|".join(_q(n) for n in chunk))
            data = await api.get_json(q)
            got: dict[str, list[list[str]]] = {}
            if data:
                mapped = _batch_titles(data.get("query", {}) or {}, chunk)
                for name, page in mapped.items():
                    try:
                        txt = page["revisions"][0]["slots"]["main"]["*"]
                    except Exception:
                        continue
                    links = extract_howto_links(txt)
                    if links:
                        got[name] = links
                        ok += 1
                    else:
                        miss += 1
            else:
                miss += len(chunk)
            # 不覆写之前逐条核对过的 164 条（setdefault，不是 update）
            for k, v in got.items():
                have_links.setdefault(k, v)
            write_links(have_links)
            print(f"[{i + len(chunk)}/{len(names)}] 本批 +{len(got)} 条链接，"
                  f"累计 {len(have_links)}", flush=True)
    print(f"完成：新增 {ok} 条有链、{miss} 条无链；累计 {len(have_links)} -> {LINKS_SHARDS} 个分片")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--one", default="")
    ap.add_argument("--gap", type=float, default=1.1)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--links", action="store_true",
                    help="只补已有正文的 wiki 蓝色链接目标（不重抓正文）")
    ap.add_argument("--all-items", action="store_true",
                    help="全分类（战甲/全武器/赋能/遗物/特殊物品）批量补蓝链")
    ap.add_argument("--batch", type=int, default=40, help="批量标题数（API 上限 50）")
    args = ap.parse_args()
    if args.all_items:
        asyncio.run(run_all_items(max(1, min(50, args.batch)), args.gap))
        return 0
    if args.links:
        # 只处理 wiki_howto.json 里已经逐字核对过的物品，避免引入没核对的新条目
        try:
            names = sorted(json.loads(OUT.read_text(encoding="utf-8")).keys())
        except Exception:
            names = []
    else:
        names = [args.one] if args.one else targets()
    if args.limit:
        names = names[: args.limit]
    asyncio.run(run(names, args.gap, links_only=args.links))
    return 0


def _q(s: str) -> str:
    from urllib.parse import quote
    return quote(str(s).replace(" ", "_"), safe="")


if __name__ == "__main__":
    raise SystemExit(main())
