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
import urllib.request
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
        self._pw = self._browser = self._page = self._ctx = None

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
        self._ctx = ctx
        self._page = await ctx.new_page()
        await self._page.goto(BASE + "/wiki/首页", wait_until="domcontentloaded", timeout=90000)
        return self

    async def fetch_bytes(self, url: str) -> bytes:
        """带浏览器 cookie 下载图片等二进制（绕过页面 fetch 的 CORS 限制）。"""
        resp = await self._ctx.request.get(url, timeout=30000)
        if resp.status != 200:
            return b""
        return await resp.body()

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
    """`exintro` 对模板开头页返回空串；二遍拉非 intro 正文（逐字原文）。

    ⚠️ 2026-12-11 22:xx 事故：第一版 40 条一批，`extracts` 对 Nokko 仍返回空，
    我据此写了「正文未收录」——实际单条/小批能拿到完整 823 字。批量越小越稳，
    所以这里按 5 条一批；拿不到才承认没有正文。
    """
    empty = [t for t in titles
             if not str((pages.get(t) or {}).get("extract") or "").strip()]
    if not empty:
        return
    print("[extracts2] %d 条空 intro 拉正文" % len(empty), flush=True)
    for i in range(0, len(empty), 5):
        chunk = empty[i:i + 5]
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


def item_titles_without_card(cat: dict, titles: list[str]) -> list[str]:
    """只对「没有结构化卡」的物品页抓属性面板，避免对 830 个已有卡再打一遍。"""
    from src.plugins.qq_bridge.game_tools import item_wiki as iw

    kinds = ("战甲", "武器", "主武器", "副武器", "近战武器", "曲翼枪械", "守护武器")
    out = []
    for t in titles:
        if str((cat.get(norm(t)) or {}).get("kind") or "") not in kinds:
            continue
        try:
            if not iw.build(t):
                out.append(t)
        except Exception:
            out.append(t)
    return out


#: 属性面板标签（只收游戏内确认过的稳定字段；查不到就不放，绝不猜）
_INFO_LABELS = ("生命值", "护盾", "护甲", "能量", "初始能量", "最高等级",
                "冲刺速度", "出售价格")
_INFO_VALUE = re.compile(r"([0-9][0-9,\.]*(?:\s*\([^)]{0,24}\))?)")


def parse_infobox(html: str) -> dict[str, str]:
    """从 `action=parse&prop=text&section=0` 的 HTML 里取属性面板的原始值。

    只取标签后面的数字/括号内满级值；取不到就跳过，不推断、不补默认值。
    """
    txt = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html or "",
                 flags=re.S | re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"&#(?:160|32);", " ", txt)
    txt = re.sub(r"\s+", " ", txt)
    out: dict[str, str] = {}
    for label in _INFO_LABELS:
        i = txt.find(label)
        if i < 0:
            continue
        tail = txt[i + len(label):i + len(label) + 60]
        m = _INFO_VALUE.search(tail)
        if m:
            out[label] = m.group(1).strip()
    return out


def html_to_text(html: str) -> str:
    """渲染 HTML → 可读正文（只用于 wiki 页面本身，逐字保留可见文案）。"""
    txt = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html or "",
                 flags=re.S | re.I)
    # 模板资源（如 {{Resource|Fergolyte|text}}）常只渲染成带 alt 的小图标，
    # alt 就是中文名「铁离石」；不保留 alt 会把这类蓝链整个漏掉。
    txt = re.sub(r'<img[^>]*\balt="([^"]*)"[^>]*>', r" \1 ", txt, flags=re.I)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = re.sub(r"&#(?:160|32|8201|8239);", " ", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    return txt


async def fill_rendered_text(api: "WikiApi", pages: dict, titles: list[str]) -> int:
    """extracts 仍为空的真物品页：抓 section=0 渲染正文，逐页兜底。

    MOD/赋能/灵化之源这类页面正文全在模板/表格里，`prop=extracts` 常返回空；
    这里取的是**页面实际渲染出来的可见文字**（含属性面板与来源表），不是推断。
    """
    got = 0
    for n, t in enumerate(titles, 1):
        d = await api.api({"action": "parse", "page": t, "prop": "text", "section": "0",
                           "disableeditsection": "1", "redirects": "1"})
        html = str(((d or {}).get("parse") or {}).get("text") or "")
        txt = html_to_text(html)
        if txt:
            rec = pages.setdefault(t, {})
            rec["extract"] = txt[:PAGE_EXCHARS]
            got += 1
        if n % 20 == 0 or n == len(titles):
            print("[render] %d/%d 命中 %d" % (n, len(titles), got), flush=True)
    return got


def clean_wiki_text(text: str) -> str:
    """去掉 wiki 双链/粗体/HTML 标签，保留正文（用于 Codex / 技能描述）。"""
    s = re.sub(r"\[\[[^\]|]+\|([^\]]+)\]\]", r"\1", str(text or ""))
    s = re.sub(r"\[\[([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"</?[A-Za-z][^>]*>", "", s)
    s = re.sub(r"'''?", "", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_codex(wikitext: str) -> str:
    m = re.search(r"\{\{\s*Codex\s*\|([^}]*)\}\}", str(wikitext or ""), re.S | re.I)
    return clean_wiki_text(m.group(1)) if m else ""


def parse_howto_links(wikitext: str, labels: dict[str, str] | None = None) -> list[list[str]]:
    """入手正文里的链接 → 跳转按钮（wikitext 主体 + 模板资源）。

    覆盖三种页面写法：
      1. Nokko：`==入手方法==` 段落里的 `[[目标|显示名]]`；
      2. Narin/Uriel/Sirius：`{{Acquisition|...}}` / `{{Acquisition2|...}}` 模板；
      3. Follie：没有标题也没有模板，只有「发布时间」后的一段说明。

    `{{Resource|Fergolyte|text}}` 的显示名从渲染 HTML 的锚点/alt 映射取（铁离石），
    不把模板英文名直接当按钮。
    """
    wx = str(wikitext or "")
    sec = re.search(r"==\s*入手方法[^=]*==(.*?)(?=\n==|\Z)", wx, re.S)
    if not sec:
        sec = re.search(r"\{\{Acquisition2?\b(.*?)(?=\n==|\Z)", wx, re.S)
        # Follie 的 `{{Acquisition2|}}` 是空模板：正则捕到的是 `|}}`，不是空串，
        # 必须按「只有空参数」识别，否则它会占住分支，漏掉后面的正文段。
        if sec and (not sec.group(1).strip()
                    or re.match(r"^\|?\s*\}\}", sec.group(1))):
            sec = None
    if not sec:
        sec = re.search(r"'''?\s*发布时间.*?\n(.*?)(?=\{\{BuildAutomatic|\n==|\Z)", wx, re.S)
    body = sec.group(1) if sec else ""
    labels = labels or {}
    out, seen = [], set()
    for m in re.finditer(r"\[\[([^\]|]+?)(?:#[^\]|]*)?(?:\|([^\]]+))?\]\]", body):
        target = m.group(1).strip()
        label = (m.group(2) or target).strip()
        if not target or not label or target.startswith(("File:", "文件:", "Category:", "分类:")):
            continue
        if label in seen:       # 同名不同目标的重复按钮只留一个（Uriel 的「罗瑟」）
            continue
        seen.add(label)
        out.append([label[:10], target])
    for m in re.finditer(r"\{\{\s*Resource\s*\|([^|}]+)(?:\|[^}]*)?\}\}", body, re.I):
        target = m.group(1).strip()
        label = labels.get(target) or labels.get(target.replace("_", " ")) or target
        if target and label not in seen:
            seen.add(label)
            out.append([label[:10], target])
    return out[:6]


#: 非跳转噪声：页面正文里这些泛化词不该占入手按钮位
_NOISE_LABELS = {"战甲", "蓝图", "部件", "头部神经光元", "机体", "系统",
                 "武器", "MOD", "现金", "Credits", "Warframe"}


def parse_howto_links_html(html: str) -> list[list[str]]:
    """从渲染后的「入手方法」区抓锚点，覆盖 `{{Resource|...}}` 这类模板蓝链。

    例：Nokko 的铁离石是 `{{Resource|Fergolyte|text}}`，wikitext 里没有 `[[ ]]`；
    渲染后是 `<img alt="铁离石">` 的锚点，只有 HTML 能拿到中文显示名。

    2026-12-12 修：不能把「战甲/蓝图/部件」这类泛化词当入口（会挤掉真正来源）；
    红链 `/index.php?title=青春峰顶` 也要认，否则 Narin 少一个来源。
    """
    txt = html_to_text(html)
    i = txt.rfind("入手方法")
    if i < 0:
        # Follie / Sirius & Orion 没有单独「入手方法」标题，来源写在正文段落里；
        # 不能退回整页，否则导航里的 Ash/Atlas… 会被当成来源按钮。
        for marker in ("战甲蓝图", "部件蓝图", "首先需完成"):
            j = txt.find(marker)
            if j >= 0:
                i = max(0, j - 200)
                break
    body = txt[i:] if i >= 0 else txt
    body = re.split(r"背景知识|附注|小常识|铸造\s*需求", body, maxsplit=1)[0]
    from urllib.parse import unquote, urlparse, parse_qs
    out, seen = [], set()
    for m in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html or "", re.S | re.I):
        href, inner = m.group(1), m.group(2)
        label = html_to_text(inner)
        if not label:
            alt = re.search(r'\balt="([^"]+)"', inner, re.I)
            label = alt.group(1) if alt else ""
        label = label.strip()
        if len(label) < 2 or label not in body or label in _NOISE_LABELS:
            continue
        if href.startswith("/wiki/"):
            target = unquote(href.split("/wiki/", 1)[1]).replace("_", " ").split("#")[0].strip()
        else:
            q = parse_qs(urlparse(href).query)
            target = str((q.get("title") or [""])[0]).replace("_", " ").split("#")[0].strip()
        if not target or target.startswith(("File:", "Category:", "文件:", "分类:")):
            continue
        # 价格面板的「现金/Credits」不是入手途径，别占按钮位
        if target in ("Credits", "Cash"):
            continue
        key = (label, target)
        if key in seen:
            continue
        seen.add(key)
        out.append([label[:10], target])
    return out[:6]


def parse_abilities_text(text: str) -> dict:
    """`/Abilities` 渲染正文 → {passive, abilities:[{name, desc}]}。

    Nokko 这类页面用 `快捷键 1..4` 分段；名字后第一段是技能描述，
    到「强度 / 持续时间 / 范围 / 其他」截止。逐字取，不补数值。
    """
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    out: dict = {"passive": "", "abilities": []}
    m = re.search(r"被动技能(.*?)(?=技能\s*能量|能量\s+\d+\s+快捷键)", t, re.S)
    if m:
        out["passive"] = clean_wiki_text(m.group(1))[:360]
    parts = re.split(r"快捷键\s*([1-4])\s*", t)
    for i in range(1, len(parts) - 1, 2):
        seg = parts[i + 1].strip()
        if not seg:
            continue
        nm = re.match(r"([^\s，。]{1,20})", seg)
        if not nm:
            continue
        name = nm.group(1)
        rest = seg[len(name):].strip()
        # 🚨 不能把「能量」当分隔符：亮帽菇描述正文就是「给予友军 能量，并…」
        desc = re.split(r"\s+(?:强度|持续时间|范围|其他|查看技能)\s*[:：]?",
                        rest, maxsplit=1)[0].strip(" ：:，。")
        # 页面把「已变更/百分比数值」混在描述后面；只留正文句子，不把数值表塞进技能条
        desc = re.split(r"\s*已变更", desc)[0]
        desc = re.sub(r"\s+\d+(?:\.\d+)?%.*$", "", desc).strip()
        if name and desc:
            out["abilities"].append({"name": name, "desc": clean_wiki_text(desc)[:300]})
    # 去掉重复名字（页面顶部导航可能重复出现）
    seen, uniq = set(), []
    for a in out["abilities"]:
        if a["name"] not in seen:
            seen.add(a["name"])
            uniq.append(a)
    out["abilities"] = uniq[:4]
    return out


async def save_wiki_icon(api: "WikiApi", html: str, title: str) -> str:
    """从 infobox HTML 取立绘；走浏览器上下文（防盗链 567），缓存到包内。"""
    best = ""
    # 「Sirius & Orion」这种双人战甲，图名只有 SiriusIcon272.png；
    # 先按全名找，找不到再按 & 前半段找。
    keys = [title.lower(), title.split("&")[0].strip().lower()]
    for m in re.finditer(r'<img[^>]+src="([^"]+)"[^>]*>', html or ""):
        u = m.group(1)
        if any(k and k in u.lower() for k in keys):
            best = u
            if "/260px-" in u:
                break
    if not best:
        return ""
    d = OUT / "wiki_icons"
    d.mkdir(exist_ok=True)
    name = re.sub(r"[^0-9A-Za-z]+", "_", title).strip("_") + ".png"
    p = d / name
    if p.exists():
        return name
    try:
        data = await api.fetch_bytes(best)
        if len(data) > 64:
            p.write_bytes(data)
    except Exception as e:
        print("    icon 失败 %s" % type(e).__name__, flush=True)
    return name if p.exists() else ""


async def fill_warframe_details(api: "WikiApi", pages: dict, titles: list[str]) -> int:
    """wiki-only 战甲：抓 Codex + `/Abilities` 子页，拼成与电男同构的战甲卡数据。"""
    got = 0
    for n, t in enumerate(titles, 1):
        rec = pages.setdefault(t, {})
        # Codex 在页面 wikitext 的 {{Codex|...}} 里，只有 1.5KB，取原文
        d = await api.api({"action": "query", "prop": "revisions", "rvslots": "main",
                           "rvprop": "content", "titles": t, "redirects": "1"})
        wx = ""
        for p in (((d or {}).get("query") or {}).get("pages") or []):
            try:
                slot = p["revisions"][0]["slots"]["main"]
                # formatversion=2 是 content；旧写法才是 "*"
                wx = str(slot.get("content") or slot.get("*") or "")
            except Exception:
                pass
        codex = parse_codex(wx)
        ab = {"passive": "", "abilities": []}
        da = await api.api({"action": "parse", "page": t + "/Abilities",
                            "prop": "text", "disableeditsection": "1", "redirects": "1"})
        if da and (da.get("parse") or {}).get("text"):
            ab = parse_abilities_text(html_to_text(str(da["parse"]["text"])))
        if codex or ab.get("abilities"):
            dp = await api.api({"action": "parse", "page": t, "prop": "text",
                                "disableeditsection": "1", "redirects": "1"})
            page_html = str(((dp or {}).get("parse") or {}).get("text") or "")
            icon = await save_wiki_icon(api, page_html, t)
            # HTML 锚点只用来把英文模板参数映射成中文显示名（Fergolyte→铁离石）
            from urllib.parse import unquote as _uq
            labels: dict[str, str] = {}
            for am in re.finditer(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
                                  page_html, re.S | re.I):
                label = html_to_text(am.group(2)).strip()
                href = am.group(1)
                if label and href.startswith("/wiki/"):
                    target = _uq(href.split("/wiki/", 1)[1]).replace("_", " ")
                    labels[target] = label
            howto = parse_howto_links(wx, labels) or parse_howto_links_html(page_html)
            rec["wiki_warframe"] = {
                "codex": codex,
                "passive": ab.get("passive") or "",
                "abilities": ab.get("abilities") or [],
                "howto_links": howto,
                "icon_file": icon,
            }
            got += 1
        if n % 5 == 0 or n == len(titles):
            print("[warframe] %d/%d 命中 %d" % (n, len(titles), got), flush=True)
    return got


async def fill_infoboxes(api: "WikiApi", pages: dict, titles: list[str]) -> int:
    """对没有结构化卡的物品页抓 section=0 属性面板；逐页抓，失败即跳过。"""
    got = 0
    for n, t in enumerate(titles, 1):
        d = await api.api({"action": "parse", "page": t, "prop": "text", "section": "0",
                           "disableeditsection": "1", "redirects": "1"})
        html = str(((d or {}).get("parse") or {}).get("text") or "")
        info = parse_infobox(html) if html else {}
        if info:
            pages.setdefault(t, {})["infobox"] = info
            got += 1
        if n % 20 == 0 or n == len(titles):
            print("[infobox] %d/%d 命中 %d" % (n, len(titles), got), flush=True)
    return got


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
        # `exintro` 空串的模板页（Follie/Nokko 等）拉非 intro 正文
        await fill_empty_extracts(api, pages, wiki_titles)
        # 没有结构化卡的物品页再抓属性面板（生命/护盾/护甲…），只取页面原始值
        no_card = item_titles_without_card(cat, wiki_titles)
        await fill_infoboxes(api, pages, no_card)
        # 没有结构化卡的 wiki-only 战甲：Codex + /Abilities，做成与电男同构的战甲卡
        await fill_warframe_details(api, pages, [
            t for t in no_card if str((cat.get(norm(t)) or {}).get("kind") or "") == "战甲"])
        # 仍无正文/属性面板的真物品页：抓渲染正文（MOD/赋能模板页）
        await fill_rendered_text(api, pages, [
            t for t in no_card
            if not str((pages.get(t) or {}).get("extract") or "").strip()
            and not (pages.get(t) or {}).get("infobox")])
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
            no_card = item_titles_without_card(cat, touched)
            await fill_infoboxes(api, fresh, no_card)
            await fill_warframe_details(api, fresh, [
                t for t in no_card if str((cat.get(norm(t)) or {}).get("kind") or "") == "战甲"])
            await fill_rendered_text(api, fresh, [
                t for t in no_card
                if not str((fresh.get(t) or {}).get("extract") or "").strip()
                and not (fresh.get(t) or {}).get("infobox")])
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
