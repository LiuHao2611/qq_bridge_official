# -*- coding: utf-8 -*-
"""tools/wiki_sync.py —— wiki → 本地目录/摘要分片（2026-12-11）。

按调研结论（`docs/wiki入机器人_深度调研与搬运方案_2026-12-11.md`）落地：

* 目录真源 = 官方导出物品全集 ∪ wiki 分类条目 ∪ 社区别名（A/B 双分母）
* 摘要真源 = 灰机 wiki ``prop=extracts`` 逐字正文，不自己编
* 更新 = ``recentchanges`` 游标 (timestamp, rcid) + 修订号比对（见山 changes.py 口径）
* 发布物 = ``src/plugins/qq_bridge/game_tools/wiki_catalog_*.json`` /
  ``wiki_pages_*.json`` / ``wiki_sync_state.json``，全部低于 200KB 闸

用法（项目根）：
    py -3 tools/wiki_sync.py --full          # 全量重建（首次 / 大版本）
    py -3 tools/wiki_sync.py --incremental   # recentchanges 增量（默认每小时）
    py -3 tools/wiki_sync.py --report        # 只打印 A/B 覆盖率

通道：灰机 API 对裸 urllib 有时 403；沿用已验证的 Playwright Edge +
``credentials:'include'`` 过盾（见 tools/fetch_wiki_howto.py），离线/无 Edge 时
``--full`` 仍可用本地已有目录 + 官方导出重建。
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "plugins" / "qq_bridge" / "game_tools"
DATA = ROOT / "data" / "warframe_items"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

BASE = "https://warframe.huijiwiki.com"
CATEGORIES = ("战甲", "武器", "MOD", "赋能")
#: 非物品页显式排除（wiki 分类里混着站务/概念页，不是"遗漏"，是有意排除）
NON_ITEM = {
    "战甲", "战甲蓝图", "战甲外观", "站姿", "现实世界参考", "终极战甲组合包",
    "武器", "武器外观", "MOD", "赋能", "安魂MOD", "灵化之源",
}
SHARDS = 16           # 预估 2472 条 × ~300B / 16 ≈ 50KB/片，远低于 200KB
MAX_PER_SHARD = 200000
PAGE_EXCHARS = 520


def _load(name: str, default=None):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except Exception:
        return default


def norm(s) -> str:
    from src.plugins.qq_bridge.game_tools import wiki_core as wc
    return wc.norm(s)


def shard_of(name: str) -> int:
    return int(hashlib.md5(str(name).encode("utf-8")).hexdigest()[:2], 16) % SHARDS


def merge_shards(prefix: str, entries: dict) -> list[Path]:
    buckets: list[dict] = [{} for _ in range(SHARDS)]
    for k, v in entries.items():
        buckets[shard_of(k)][k] = v
    out = []
    for i, part in enumerate(buckets):
        p = OUT / ("%s%d.json" % (prefix, i))
        raw = json.dumps(part, ensure_ascii=False, indent=0)
        if len(raw.encode("utf-8")) > MAX_PER_SHARD:
            raise RuntimeError("%s 分片 %d 超 200KB (%d)" % (prefix, i, len(raw)))
        p.write_text(raw, encoding="utf-8")
        out.append(p)
    return out


def read_shards(prefix: str) -> dict:
    out = {}
    for p in sorted(OUT.glob(prefix + "*.json")):
        if not re.fullmatch(re.escape(prefix) + r"\d+\.json", p.name):
            continue
        try:
            out.update(json.loads(p.read_text(encoding="utf-8")) or {})
        except Exception:
            pass
    return out


def local_items() -> dict[str, dict]:
    """官方导出物品全集 + 中文名 + 别名 → 目录条目（A/B 分母的 B）。"""
    cat: dict[str, dict] = {}

    def add(name, kind, zh="", aliases=()):
        nm = str(name or "").strip()
        if not nm:
            return
        rec = cat.setdefault(norm(nm), {
            "title": nm, "kind": kind, "aliases": list(aliases), "source": "export"})
        if zh and not rec.get("zh"):
            rec["zh"] = str(zh)
        for a in aliases:
            a = str(a).strip()
            if a and a not in rec["aliases"]:
                rec["aliases"].append(a)

    for f, kind in (("Warframes.json", "战甲"), ("Primary.json", "主武器"),
                    ("Secondary.json", "副武器"), ("Melee.json", "近战武器"),
                    ("Arch-Gun.json", "曲翼枪械"), ("SentinelWeapons.json", "守护武器"),
                    ("ExtraWeapons.json", "武器"), ("Arcanes.json", "赋能"),
                    ("Mods.json", "MOD")):
        for r in (_load(f) or []):
            if isinstance(r, dict):
                add(r.get("name"), kind)

    zh = _load("zh_names.json", {}) or {}
    for k, v in (zh.get("zh2en") or {}).items():
        en = str(v or "").strip()
        if not en:
            continue
        rec = cat.get(norm(en))
        if rec:
            rec["zh"] = str(k)

    for key, info in (_load("aliases.json", {}) or {}).items():
        info = info or {}
        en = str(info.get("en") or key)
        aliases = [str(x) for x in (info.get("aliases") or []) if str(x).strip()]
        add(en, str(info.get("cat") or "物品"), info.get("zh", ""), aliases)
        rec = cat.get(norm(en))
        if rec:
            for alias in aliases + [str(info.get("zh") or "")]:
                if alias and alias not in rec["aliases"]:
                    rec["aliases"].append(alias)
    return cat


class WikiApi:
    """和 fetch_wiki_howto 同一套过盾通道；批量请求按页序反查。"""

    def __init__(self, gap: float = 1.1):
        self.gap = gap
        self._last = 0.0
        self._pw = self._browser = self._page = None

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
        await self._page.goto(BASE + "/wiki/首页", wait_until="domcontentloaded", timeout=90000)
        return self

    async def __aexit__(self, *exc):
        try:
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass

    async def api(self, params: dict, retries: int = 3):
        from urllib.parse import urlencode
        q = urlencode({**params, "format": "json", "formatversion": "2"})
        url = BASE + "/api.php?" + q
        for attempt in range(retries):
            wait = self.gap - (time.time() - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                status, text = await self._page.evaluate(
                    "async (u) => { const r = await fetch(u, {credentials:'include'});"
                    " return [r.status, await r.text()]; }", url)
                self._last = time.time()
                if status == 200:
                    return json.loads(text)
                print("    HTTP %d 退避" % status, flush=True)
            except Exception as e:
                self._last = time.time()
                print("    异常 %s 退避" % type(e).__name__, flush=True)
            await asyncio.sleep(self.gap * (2 ** (attempt + 1)))
        return None

    async def category(self, name: str) -> list[dict]:
        titles, cont = [], None
        while True:
            p = {"action": "query", "list": "categorymembers", "cmtitle": "Category:" + name,
                 "cmlimit": "500", "cmnamespace": "0"}
            if cont:
                p["cmcontinue"] = cont
            d = await self.api(p)
            if not d:
                break
            titles += list((d.get("query") or {}).get("categorymembers") or [])
            cont = (d.get("continue") or {}).get("cmcontinue")
            if not cont:
                break
        return titles

    async def extracts(self, titles: list[str]) -> dict[str, dict]:
        out = {}
        for i in range(0, len(titles), 40):
            chunk = titles[i:i + 40]
            d = await self.api({
                "action": "query", "prop": "extracts|info", "exintro": "1",
                "explaintext": "1", "exchars": str(PAGE_EXCHARS), "inprop": "url",
                "redirects": "1", "titles": "|".join(chunk)})
            qd = d.get("query", {}) if d else {}
            red = {str(r.get("from")): str(r.get("to"))
                   for r in (qd.get("redirects") or [])}
            for page in (qd.get("pages") or []):
                if page.get("missing") or page.get("invalid"):
                    continue
                t = str(page.get("title") or "")
                out[t] = {
                    "extract": str(page.get("extract") or "").strip(),
                    "url": str(page.get("fullurl") or wiki_url(t)),
                    "revid": int(page.get("revision") or page.get("pageid") or 0),
                    "kind": "wiki",
                }
            # 重定向的别名也要能查到正式条目
            for src, dst in red.items():
                if dst in out:
                    out.setdefault(src, {"redirect": dst, "kind": "wiki"})
            print("[extracts] %d/%d 累计 %d" % (min(i + 40, len(titles)), len(titles), len(out)),
                  flush=True)
        return out

    async def changes(self, cursor: dict, max_rounds: int = 4) -> tuple[list[dict], dict]:
        params = {"action": "query", "list": "recentchanges",
                  "rcprop": "title|ids|timestamp", "rctype": "edit|new",
                  "rcdir": "newer", "rclimit": "500"}
        if cursor.get("timestamp"):
            params["rcstart"] = cursor["timestamp"]
        seen = (cursor.get("timestamp", ""), int(cursor.get("rcid") or 0))
        out, cont, more = [], None, True
        for _ in range(max_rounds):
            d = await self.api({**params, **(cont or {})})
            if not d:
                break
            for it in ((d.get("query") or {}).get("recentchanges") or []):
                rc = (str(it.get("timestamp") or ""), int(it.get("rcid") or 0))
                if rc > seen:
                    out.append({"title": str(it.get("title") or ""),
                                "timestamp": rc[0], "rcid": rc[1]})
            cont = d.get("continue")
            if not cont:
                more = False
                break
        last = max(out, key=lambda x: (x["timestamp"], x["rcid"]), default=None)
        new_cursor = {"timestamp": last["timestamp"], "rcid": last["rcid"]} if last else cursor
        return out, {"cursor": new_cursor, "more": more}


async def fill_empty_extracts(api: "WikiApi", pages: dict, titles: list[str]) -> None:
    """`exintro` 对模板开头页返回空串；二遍拉非 intro 正文（逐字原文）。"""
    empty = [t for t in titles
             if not str((pages.get(t) or {}).get("extract") or "").strip()]
    if not empty:
        return
    print("[extracts2] %d 条空 intro 拉正文" % len(empty), flush=True)
    for i in range(0, len(empty), 40):
        chunk = empty[i:i + 40]
        d = await api.api({
            "action": "query", "prop": "extracts", "explaintext": "1",
            "exchars": str(PAGE_EXCHARS), "redirects": "1",
            "titles": "|".join(chunk)})
        qd = d.get("query", {}) if d else {}
        for page in (qd.get("pages") or []):
            t = str(page.get("title") or "")
            txt = re.sub(r"\n{3,}", "\n\n", str(page.get("extract") or "").strip())
            if t in pages and txt and not str(pages[t].get("extract") or ""):
                pages[t]["extract"] = txt


def wiki_url(t: str) -> str:
    from urllib.parse import quote
    return BASE + "/wiki/" + quote(str(t or "").replace(" ", "_"), safe="()_',.&-")


def is_item(title: str) -> bool:
    t = str(title or "")
    return bool(t) and t not in NON_ITEM and "/" not in t


async def full_sync(gap: float) -> None:
    cat = local_items()
    async with WikiApi(gap) as api:
        wiki_titles: list[str] = []
        for name in CATEGORIES:
            rows = await api.category(name)
            picked = []
            for r in rows:
                t = str(r.get("title") or "")
                if not is_item(t):
                    continue
                cat.setdefault(norm(t), {
                    "title": t, "kind": name, "aliases": [], "source": "wiki"})
                picked.append(t)
            wiki_titles += picked
            print("[catalog] %s %d 条" % (name, len(picked)), flush=True)
        wiki_titles = sorted(set(wiki_titles))
        pages = await api.extracts(wiki_titles)
        if len(pages) < max(100, len(wiki_titles) // 3):
            raise RuntimeError("摘要抓取数暴跌：%d/%d，停止发布" % (len(pages), len(wiki_titles)))
        # `exintro` 空串的模板页（Follie 等）拉非 intro 正文
        await fill_empty_extracts(api, pages, wiki_titles)
        # 重定向写进目录别名，供 lookup_name 命中
        for k, v in pages.items():
            if v.get("redirect"):
                dst = str(v["redirect"])
                rec = cat.setdefault(norm(k), {"title": k, "kind": "wiki",
                                               "aliases": [], "source": "redirect"})
                if dst not in rec["aliases"]:
                    rec["aliases"].append(dst)
        state = {
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "rcid": 0, "mode": "full", "wiki_titles": len(wiki_titles),
            "catalog": len(cat), "pages": len(pages),
        }
    merge_shards("wiki_catalog_", cat)
    merge_shards("wiki_pages_", {k: v for k, v in pages.items() if not v.get("redirect")})
    (OUT / "wiki_sync_state.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    print("全量完成：目录 %d，摘要 %d" % (len(cat), len(pages)))


async def incremental_sync(gap: float) -> None:
    state_p = OUT / "wiki_sync_state.json"
    try:
        state = json.loads(state_p.read_text(encoding="utf-8"))
    except Exception:
        print("没有同步状态，请先 --full", file=sys.stderr)
        raise SystemExit(2)
    cat = read_shards("wiki_catalog_")
    pages = read_shards("wiki_pages_")
    before = len(pages)
    async with WikiApi(gap) as api:
        changes, meta = await api.changes(state)
        touched = sorted({c["title"] for c in changes if is_item(c["title"])})
        if touched:
            fresh = await api.extracts(touched)
            await fill_empty_extracts(api, fresh, touched)
            for t, v in fresh.items():
                if v.get("redirect"):
                    dst = str(v["redirect"])
                    old = cat.get(norm(t)) or {"title": t, "kind": "wiki", "aliases": []}
                    if dst not in old.setdefault("aliases", []):
                        old["aliases"].append(dst)
                    cat[norm(t)] = old
                    continue
                pages[t] = v
                old = cat.get(norm(t)) or {"title": t, "kind": "wiki", "aliases": []}
                cat[norm(t)] = old
        state.update(meta["cursor"])
        state["mode"] = "incremental"
        state["last_run"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        state["changes"] = len(changes)
        state["pages"] = len(pages)
    if before and len(pages) < before * 0.8:
        raise RuntimeError("摘要数暴跌 %d→%d，停止发布" % (before, len(pages)))
    merge_shards("wiki_catalog_", cat)
    merge_shards("wiki_pages_", pages)
    state_p.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    print("增量完成：变更 %d，摘要 %d→%d" % (len(changes), before, len(pages)))


def report() -> None:
    from src.plugins.qq_bridge.game_tools import wiki_core as wc
    idx = wc.WikiIndex.load()
    cov = wc.coverage(idx)
    print("A（wiki 物品）: pages=%d" % cov["wiki_pages"])
    print("B（全游戏物品+别名）: catalog=%d" % cov["catalog_keys"])
    print("cursor=%s" % cov["cursor"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--incremental", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--gap", type=float, default=1.1)
    args = ap.parse_args()
    if args.report:
        report()
    elif args.full:
        asyncio.run(full_sync(args.gap))
    elif args.incremental:
        asyncio.run(incremental_sync(args.gap))
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
