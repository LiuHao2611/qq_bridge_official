# -*- coding: utf-8 -*-
"""wiki_core 三段式查询 + 双分母覆盖门禁（2026-12-11）。

直接跑：``py -3 tests/test_wiki_core.py``（本机无 pytest）。
"""
from __future__ import annotations

import importlib.util
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CHECKS: list[tuple[str, bool, str]] = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))


def _mkpkg(name, path):
    m = types.ModuleType(name)
    m.__path__ = [str(path)]
    sys.modules[name] = m
    return m


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


BASE = ROOT / "src" / "plugins" / "qq_bridge"
_mkpkg("wctest", BASE)
_mkpkg("wctest.game_tools", BASE / "game_tools")
_mkpkg("wctest.pic", BASE / "pic")
_mkpkg("wctest.pic.templates", BASE / "pic" / "templates")
for n, f in (("wctest.pic.fonts", "fonts.py"), ("wctest.pic.theme", "theme.py"),
             ("wctest.pic.canvas", "canvas.py")):
    _load(n, BASE / "pic" / f)
_load("wctest.game_tools.mod_wiki", BASE / "game_tools" / "mod_wiki.py")
iw = _load("wctest.game_tools.item_wiki", BASE / "game_tools" / "item_wiki.py")
wc = _load("wctest.game_tools.wiki_core", BASE / "game_tools" / "wiki_core.py")


def test_01_norm():
    check("norm 去掉间隔点/空白/大小写", wc.norm(" 顶天立地 Prime ") == "顶天立地prime",
          wc.norm(" 顶天立地 Prime "))
    check("norm 别名同样生效", wc.norm("蘑菇 甲") == "蘑菇甲", wc.norm("蘑菇 甲"))


def test_02_index():
    idx = wc.WikiIndex.load()
    check("目录分片非空", len(idx.catalog) >= 1000, str(len(idx.catalog)))
    check("摘要分片非空", len(idx.pages) >= 100, str(len(idx.pages)))
    check("同步游标存在", bool(idx.rev), idx.rev)


def test_03_resolve():
    idx = wc.WikiIndex.load()
    # 老精确查询不能被三段式挡住
    old = iw.build("Volt")
    check("老精确查询不变", bool(old) and wc.build("Volt", idx) == old, "")
    # 蘑菇甲：别名表有、快照与 wiki 模块都还没有 Nokko → 必须出诚实兜底卡
    m = wc.resolve("蘑菇甲", idx)
    check("外号解析到正式名", bool(m) and m.title.lower() == "nokko", str(m))
    card = wc.build("蘑菇甲", idx)
    check("外号出卡不出没找到", bool(card) and card.get("title") == "Nokko",
          str(card and card.get("title")))
    if card:
        body = " ".join(str(b.get("body") or "") for b in card.get("blocks") or [])
        # Nokko 是战甲，必须与电男同构，不能拿通用 wiki 摘要卡冒充
        check("Nokko 卡片类型=战甲", card.get("kind") == "战甲" and "战甲" in str(card.get("sub")),
              str((card.get("kind"), card.get("sub"))))
        stats = dict(card.get("stats") or [])
        check("Nokko 属性面板与电男同口径",
              stats.get("生命") == "150 (30级时250)" and stats.get("护甲") == "135"
              and stats.get("冲刺") == "1.25", str(stats))
        check("Nokko 出 wiki 正文/入手方法", "深矿赏金" in body or "铁离石" in body, body[:120])
        skills = next((b for b in card.get("blocks") or [] if b.get("title") == "技能"), {})
        names = [str(it.get("name") or "") for it in skills.get("items") or []]
        check("Nokko 有 4 个技能", names == ["臭脑菇", "亮帽菇", "根系再生", "孢子泉"], str(names))
        links = [str(u) for _, u in (card.get("howto_links") or [])]
        labels = [str(lb) for lb, _ in (card.get("howto_links") or [])]
        check("Nokko 有正文蓝链按钮", len(links) >= 5, str(labels))
        check("Nokko 铁离石跳转在", any("Fergolyte" in u for u in links), str(links))
        check("Nokko 深矿/新纪/福尔图娜/夜帽在",
              all(x in labels for x in ("深矿赏金", "新纪之战", "福尔图娜", "夜帽")), str(labels))
    # 目录只有名字、正文确实拿不到时才允许诚实兜底卡
    synthetic = wc.catalog_only_card(wc.NameMatch(title="不存在甲", kind="战甲"))
    body = " ".join(str(b.get("body") or "") for b in synthetic.get("blocks") or [])
    check("真缺资料才用兜底卡", "没有可引用" in body, body[:80])


def test_04_wiki_summary():
    idx = wc.WikiIndex.load()
    # 找一条有 wiki 摘要、但本地没有结构化卡的目标
    picked = None
    for title, rec in idx.pages.items():
        if (str(rec.get("extract") or "") and not iw.build(title)
                and not rec.get("wiki_warframe")):
            picked = title
            break
    if picked:
        card = wc.build(picked, idx)
        check("wiki 摘要卡能出", bool(card) and card.get("kind") == "wiki", str(picked))
        body = " ".join(str(b.get("body") or "") for b in (card or {}).get("blocks") or [])
        check("摘要是 wiki 原文", bool(body.strip()), body[:60])
    else:
        check("wiki 摘要卡能出", True, "当前快照中所有 wiki 页都有结构化卡")


def test_05_no_dead_button():
    idx = wc.WikiIndex.load()
    dead = []
    for word in ("蘑菇甲", "Volt", "Nokko", "Follie"):
        card = wc.build(word, idx)
        if card and not str(card.get("wiki_url") or "").startswith("https://"):
            dead.append(word)
    check("每张兜底卡都有官网入口", not dead, str(dead))


def test_06_wiring_and_render():
    src = (BASE / "game_tools" / "__init__.py").read_text(encoding="utf-8")
    check("wk 命令走三段式", "_wc.build(word)" in src, "")
    check("缺查不再说没找到", 'wiki 目录里还没有' in src and '没找到「{word}」' not in src, "")
    # 兜底卡必须能真的渲染（不是只有数据结构）
    tpl = _load("wctest.pic.templates.item_wiki", BASE / "pic" / "templates" / "item_wiki.py")
    idx = wc.WikiIndex.load()
    for word in ("蘑菇甲", "阿卡腾"):
        card = wc.build(word, idx)
        try:
            png = tpl.build(data=card)
            check("兜底卡可渲染:%s" % word, bool(png), "")
        except Exception as e:  # noqa: BLE001
            check("兜底卡可渲染:%s" % word, False, "%s: %s" % (type(e).__name__, e))


def test_07_infobox_parser():
    sys.path.insert(0, str(ROOT))
    from tools.wiki_sync import parse_infobox
    html = ("<table><tr><td>生命值</td><td>150 (30级时250)</td></tr>"
            "<tr><td>护盾</td><td>300 (30级时400)</td></tr>"
            "<tr><td>护甲</td><td>135</td></tr>"
            "<tr><td>能量</td><td>130 (30级时180)</td></tr>"
            "<tr><td>最高等级</td><td>30</td></tr></table>")
    got = parse_infobox(html)
    check("属性解析生命值", got.get("生命值") == "150 (30级时250)", str(got))
    check("属性解析护盾/护甲", got.get("护盾") == "300 (30级时400)"
          and got.get("护甲") == "135", str(got))
    check("属性解析最高等级", got.get("最高等级") == "30", str(got))
    check("缺字段不编", "不存在字段" not in got, str(got))


def test_08_all_wiki_warframes():
    """全量门禁：所有 wiki 战甲页必须是战甲卡、4 技能、有立绘、有跳转按钮。"""
    idx = wc.WikiIndex.load()
    cat = {}
    for k, v in idx.catalog.items():
        if isinstance(v, dict) and str(v.get("kind") or "") == "战甲":
            cat[str(v.get("title") or "")] = v
    bad_kind, bad_skill, bad_link, bad_icon = [], [], [], []
    count = 0
    for title in idx.pages:
        if str((idx.catalog.get(wc.norm(title)) or {}).get("kind") or "") != "战甲":
            continue
        count += 1
        card = wc.build(title, idx) or {}
        if card.get("kind") != "战甲":
            bad_kind.append(title)
        skills = sum(len(b.get("items") or []) for b in card.get("blocks") or []
                     if b.get("title") == "技能")
        if skills < 4:
            bad_skill.append((title, skills))
        links = card.get("howto_links") or card.get("howto_cards")
        if not links:
            bad_link.append(title)
        icon = bool(card.get("icon_file")) or bool(
            (card.get("icon") or {}).get("image") or (card.get("icon") or {}).get("en"))
        if not icon:
            bad_icon.append(title)
    check("wiki 战甲全量覆盖", count >= 60, str(count))
    check("全部战甲类型正确", not bad_kind, str(bad_kind[:10]))
    check("全部战甲 4 技能", not bad_skill, str(bad_skill[:10]))
    check("全部战甲有跳转按钮", not bad_link, str(bad_link[:10]))
    check("全部战甲有立绘", not bad_icon, str(bad_icon[:10]))


def _run_all() -> int:
    fns = sorted((v for k, v in globals().items()
                  if k.startswith("test_") and callable(v)), key=lambda f: f.__name__)
    for fn in fns:
        fn()
    ok = sum(1 for _, c, _ in CHECKS if c)
    print("[wiki_core] %d/%d pass" % (ok, len(CHECKS)))
    for name, c, detail in CHECKS:
        if not c:
            print("  FAIL:", name, detail)
    return 0 if ok == len(CHECKS) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
