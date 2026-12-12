# -*- coding: utf-8 -*-
"""`wk <MOD名>` 守门：解析 / 数据真源 / 每级换算 / 掉落算法 / 渲染 / 零外呼。

直接跑（本机没装 pytest）：``python tests/test_mod_wiki.py``
"""
from __future__ import annotations

import importlib.util
import os
import re
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

CHECKS: list[tuple[str, bool, str]] = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _mkpkg(name, path):
    m = types.ModuleType(name)
    m.__path__ = [path]
    sys.modules[name] = m
    return m


BASE = os.path.join(ROOT, "src", "plugins", "qq_bridge")


def _load_mw():
    _mkpkg("mwtest", BASE)
    _mkpkg("mwtest.game_tools", os.path.join(BASE, "game_tools"))
    return _load("mwtest.game_tools.mod_wiki",
                 os.path.join(BASE, "game_tools", "mod_wiki.py"))


def _load_tpl():
    _mkpkg("tpltest", BASE)
    _mkpkg("tpltest.pic", os.path.join(BASE, "pic"))
    _mkpkg("tpltest.pic.templates", os.path.join(BASE, "pic", "templates"))
    _load("tpltest.pic.fonts", os.path.join(BASE, "pic", "fonts.py"))
    _load("tpltest.pic.canvas", os.path.join(BASE, "pic", "canvas.py"))
    _load("tpltest.pic.theme", os.path.join(BASE, "pic", "theme.py"))
    return _load("tpltest.pic.templates.mod_wiki",
                 os.path.join(BASE, "pic", "templates", "mod_wiki.py"))


mw = _load_mw()


def test_01_resolve():
    for q, want in (("膛线", "serration"), ("Serration", "serration"),
                    ("serration", "serration"), ("聚精会神", "intensify"),
                    ("并合膛线", "amalgam serration")):
        hit = mw.resolve(q)
        check("解析 %s" % q, hit and hit[0] == want, str(hit and hit[0]))
    check("不认识就返回 None", mw.resolve("这张卡不存在xyz") is None)
    check("空输入返回 None", mw.resolve("") is None)


def test_02_serration_core():
    d = mw.build("膛线")
    check("能建出膛线", bool(d))
    if not d:
        return
    check("中文名", d["zh"] == "膛线")
    check("英文名", d["en"] == "Serration")
    check("最高等级 10", d["max_rank"] == 10, str(d["max_rank"]))
    check("基础消耗 4", d["base_drain"] == 4, str(d["base_drain"]))
    check("等级行 11", len(d["levels"]) == 11, str(len(d["levels"])))
    check("满级 +165%", d["levels"][-1][1] == "+165%", str(d["levels"][-1]))
    check("满级消耗 14", d["levels"][-1][2] == 14, str(d["levels"][-1]))
    check("残缺版 4 行", len(d["flawed_levels"]) == 4, str(len(d["flawed_levels"])))
    check("残缺版满级 +40%/5", d["flawed_levels"][-1][1:] == ("+40%", 5),
          str(d["flawed_levels"][-1]))
    check("极性 Madurai", d["polarity"].startswith("Madurai"), d["polarity"])
    check("稀有度 罕见", d["rarity"] == "罕见", d["rarity"])
    check("槽位 步枪", d["slot"] == "步枪", d["slot"])
    check("满级效果中文", d["max_effects"] == ["+165% 伤害"], str(d["max_effects"]))


def test_03_costs_linear():
    """消耗 = 基础消耗 + 等级（游戏规则，截图同比）。"""
    for word in ("膛线", "聚精会神", "并合膛线"):
        d = mw.build(word)
        ok = all(cost == d["base_drain"] + rank for rank, _e, cost in d["levels"])
        check("%s 消耗线性" % word, ok, str(d["levels"][:3]))


def test_04_mission_drops():
    d = mw.build("膛线")
    rows = {(m["mode"], m["rot"], round(m["chance"], 2)) for m in d["missions"]}
    check("有 防御 B 1.47", ("防御", "B", 1.47) in rows, str(sorted(rows)[:5]))
    check("有 生存 B 7.69", ("生存", "B", 7.69) in rows)
    check("有 间谍 C 8.6", ("间谍", "C", 8.6) in rows)
    check("有 拦截 B 7.14", ("拦截", "B", 7.14) in rows)
    ok = all(abs(m["avg"] - m["chance"] / 100.0) < 1e-9 for m in d["missions"])
    check("平均每次 = 几率/100", ok)
    check("任务行都带节点", all(m["nodes"] for m in d["missions"]))
    check("节点带中文星球", any(n["planet"] == "地球" for m in d["missions"] for n in m["nodes"]))


def test_05_enemy_drops():
    d = mw.build("膛线")
    by = {e["name"]: e for e in d["enemies"]}
    check("有 Electric Crawler", "Electric Crawler" in by, str(list(by)[:4]))
    if "Electric Crawler" in by:
        e = by["Electric Crawler"]
        check("电击爬行者 3%×5.53%", abs(e["total"] - 0.1659) < 1e-4, "%.4f" % e["total"])
        check("电击爬行者 期望 603", abs(e["kill"] - 603) < 1.0, "%.1f" % e["kill"])
    ok = all(abs(e["total"] - e["table"] * e["item"] / 100.0) < 1e-9 for e in d["enemies"])
    check("敌方合计 = 表×物品/100", ok)
    ok2 = all(abs(e["kill"] - (100.0 / e["total"] if e["total"] else 0)) < 1e-6
              for e in d["enemies"])
    check("期望击杀 = 100/合计", ok2)


def test_06_render():
    d = mw.build("膛线")
    tpl = _load_tpl()
    boxes: list = []
    c = tpl.build(None, data=d, boxes=boxes)
    check("渲染成功", c.img.size[0] == 760 and c.img.size[1] > 600, str(c.img.size))
    check("登记 boxes", len(boxes) > 50, str(len(boxes)))
    over = [b for b in boxes if b[1] < 0 or b[2] < 0 or b[3] > 760 or b[4] > c.img.size[1]]
    check("无溢出", not over, str(over[:3]))
    foot = [b for b in boxes if b[0] == "footer"]
    others = [b for b in boxes if b[0] != "footer"]
    check("页脚不压内容", foot and max(b[4] for b in others) <= foot[0][2] - 6,
          "%s / %s" % (max(b[4] for b in others), foot and foot[0][2]))


def test_07_text_fallback():
    d = mw.build("膛线")
    t = mw.text_dump(d)
    check("文本兜底非空", len(t) > 80, str(len(t)))
    check("兜底带满级效果", "满级效果" in t)
    check("兜底带掉落", "任务掉落" in t and "敌人掉落" in t)


def test_08_offline_only():
    """wk 必须是离线查询：模块里不许出现网络调用，避免断网变「查不到」。"""
    src = open(os.path.join(BASE, "game_tools", "mod_wiki.py"), encoding="utf-8").read()
    for bad in ("import httpx", "import requests", "urllib.request", "aiohttp"):
        check("无网络依赖:%s" % bad, bad not in src)
    check("有本地数据根", "warframe_items" in src)


def test_09_unknown_mod_says_so():
    check("不存在的 MOD 返回 None", mw.build("这张卡不存在xyz") is None)


def test_10_extra_bypass():
    """MOD 旁路：DE 导出补的新 MOD 必须能被 wk 查到（2026-12-12）。

    根因是 wm 用 WFM 目录、wk 读旧 Mods.json，新 MOD 会「市场查得到、图鉴查不到」。
    ``_sync_mod_wiki_extras_from_docs`` 把新条目写进 Mods_extra.json /
    mod_full_extra.json，``_mods()`` / ``_mod_meta()`` 负责合并。
    """
    import json
    extra_p = os.path.join(BASE, "..", "..", "..", "data", "warframe_items",
                           "Mods_extra.json")
    extra_p = os.path.abspath(extra_p)
    if not os.path.exists(extra_p):
        check("旁路文件存在（缺席时跳过合并）", True)
        return
    extra = json.load(open(extra_p, encoding="utf-8"))
    check("旁路有条目", isinstance(extra, list) and len(extra) > 0, str(len(extra)))
    # 1) _mods() 真的合并进来了（按 uniqueName 能对上）
    names = {str(x.get("name") or "") for x in mw._mods()}
    sample = str(extra[0].get("name") or "")
    check("_mods() 合并旁路", sample in names, sample)
    # 2) meta 也合并（中文名可查）
    meta = mw._mod_meta()
    check("_mod_meta() 合并旁路", len(meta) > 0, str(len(meta)))
    # 3) wk 端真能出卡（端到端，不是只看内存表）
    from src.plugins.qq_bridge.game_tools import item_wiki as iw
    zh = str((meta.get(sample.lower()) or {}).get("zh") or "")
    got = iw.build(zh or sample)
    check("旁路 MOD 可 wk 出卡", bool(got), "%s -> %s" % (sample, (got or {}).get("title")))
    # 4) reset_caches 必须真清（同步后不清缓存 = 新 MOD 永远看不到）
    mw.reset_caches()
    check("reset_caches 后仍能读", len(mw._mods()) > 0)


def test_11_bundled_extra_fallback():
    """data/ 缺补充词典时，包内 assets 必须兜底（手机开箱即有、断网也有）。"""
    import os
    p = os.path.join(os.path.dirname(mw.__file__), "assets", "Mods_extra.json")
    check("包内有 Mods_extra 资产", os.path.exists(p), p)
    p2 = os.path.join(os.path.dirname(mw.__file__), "assets", "mod_full_extra.json")
    check("包内有 mod_full_extra 资产", os.path.exists(p2), p2)
    check("读取器登记了资产兜底", "Mods_extra.json" in mw._BUNDLED_EXTRA)
    # 直接以包内路径读，必须能拿到真数据
    import json
    d = json.load(open(p, encoding="utf-8"))
    check("资产内容非空", isinstance(d, list) and len(d) > 0, str(len(d)))


def _run_all() -> int:
    fns = sorted((v for k, v in globals().items()
                  if k.startswith("test_") and callable(v)), key=lambda f: f.__name__)
    for fn in fns:
        fn()
    ok = sum(1 for _, c, _ in CHECKS if c)
    print("[mod_wiki] %d/%d pass" % (ok, len(CHECKS)))
    for name, c, detail in CHECKS:
        if not c:
            print("  FAIL:", name, detail)
    return 0 if ok == len(CHECKS) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
