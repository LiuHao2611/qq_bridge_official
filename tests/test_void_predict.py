# -*- coding: utf-8 -*-
"""奸商预测口令守门：解析 / 真源 / 渲染 / 与裸「奸商」口令互不干扰。"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src", "plugins"))

def _load_vp():
    """直接按文件加载 void_predict（纯 json/pathlib 依赖，绕开包级 httpx）。"""
    path = os.path.join(ROOT, "src", "plugins", "qq_bridge", "game_tools",
                        "void_predict.py")
    spec = importlib.util.spec_from_file_location("_vp_mod", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


vp = _load_vp()

CHECKS: list[tuple[str, bool, str]] = []


def check(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))


def _load_template():
    """本地可能缺 httpx，独立加载模板依赖（与门禁脚本同源）。"""
    base = os.path.join(ROOT, "src", "plugins", "qq_bridge")

    def mkpkg(name, path):
        m = types.ModuleType(name)
        m.__path__ = [path]
        sys.modules[name] = m
        return m

    mkpkg("vp_src", os.path.join(ROOT, "src"))
    mkpkg("vp_src.plugins", os.path.join(ROOT, "src", "plugins"))
    mkpkg("vp_src.plugins.qq_bridge", base)
    mkpkg("vp_src.plugins.qq_bridge.pic", os.path.join(base, "pic"))
    mkpkg("vp_src.plugins.qq_bridge.pic.templates",
          os.path.join(base, "pic", "templates"))

    def load(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    load("vp_src.plugins.qq_bridge.pic.fonts", os.path.join(base, "pic", "fonts.py"))
    load("vp_src.plugins.qq_bridge.pic.canvas", os.path.join(base, "pic", "canvas.py"))
    theme = load("vp_src.plugins.qq_bridge.pic.theme", os.path.join(base, "pic", "theme.py"))
    tpl = load("vp_src.plugins.qq_bridge.pic.templates.void_predict",
               os.path.join(base, "pic", "templates", "void_predict.py"))
    return tpl, theme.LIGHT


def test_01_is_predict():
    check("预测 命中", vp.is_predict("预测"))
    check("预测 -2 命中", vp.is_predict("预测 -2"))
    check("裸口令不误判", not vp.is_predict(""))
    check("其它子命令不误判", not vp.is_predict("竞猜"))


def test_02_parse_arg():
    check("默认第1页", vp.parse_arg("预测") == 1)
    check("-2 第2页", vp.parse_arg("预测 -2") == 2)
    check("2 第2页", vp.parse_arg("预测 2") == 2)


def test_03_source_rows():
    d = vp.card_data(1)
    check("38 行", len(d["rows"]) == 38, str(len(d["rows"])))
    check("标题不变", d["card"] == "奸商下期预测")
    check("期数 320", str(d["issue"]) == "320")
    check("首行伏打电能", d["rows"][0]["name"] == "伏打电能")
    check("末行烟花", d["rows"][-1]["name"] == "10 × Ki'Teer 烟花")
    check("赔率仅前14行有", sum(1 for r in d["rows"] if r["odds"]) == 14)


def test_04_prob_odds_ratio():
    """反推逻辑：≥12/14 行满足 概率×赔率 ∈ [1.31,1.37]。"""
    d = vp.card_data(1)
    odd = [r for r in d["rows"] if r["odds"]]
    prod = [r["prob"] * float(r["odds"]) / 100 for r in odd]
    inrange = sum(1 for v in prod if 1.31 <= v <= 1.37)
    check("反推逻辑成立 ≥12/14", inrange >= 12, "%d/14" % inrange)


def test_05_page2_stats():
    d2 = vp.card_data(2)
    check("第2页页码", d2["page"] == 2)
    rows = d2["rows"]
    from collections import Counter
    g = Counter(r["group"] for r in rows)
    c = Counter(r["category"] for r in rows)
    check("分组求和=38", sum(g.values()) == 38, str(dict(g)))
    check("类别求和=38", sum(c.values()) == 38, str(dict(c)))


def test_06_render_both_pages():
    tpl, theme = _load_template()
    for page in (1, 2):
        d = vp.card_data(page)
        boxes = []
        c = tpl.build(theme, data=d, boxes=boxes)
        png = c.img.tobytes()
        check("第%d页渲染成功" % page, len(png) > 10000)
        check("第%d页有登记boxes" % page, len(boxes) > 0, str(len(boxes)))


def test_07_icons_real():
    icons = os.path.join(ROOT, "src", "plugins", "qq_bridge", "game_tools",
                         "void_predict_icons")
    fs = [f for f in os.listdir(icons) if f.endswith(".png")]
    check("38枚图标", len(fs) == 38, str(len(fs)))
    from PIL import Image
    ok = 0
    for f in fs:
        with Image.open(os.path.join(icons, f)) as im:
            ok += (im.size[0] > 10 and im.size[1] > 10)
    check("图标均为有效图", ok == 38, str(ok))


def test_08_copy_discipline():
    """玩家可见文案纪律：不冒充第三方机器人、不宣告未实现的口令。"""
    d = vp.card_data(1)
    note = str(d.get("odds_note") or "")
    footer = str(d.get("footer") or "")
    for bad in ("Warframe Robot", "Rabbit", "Warframe Rabbit"):
        check("不冒充第三方品牌:%s" % bad, bad not in note and bad not in footer)
    for bad in ("奸商 竞猜", "奸商 下注", "物品 数量"):
        check("不宣告未实现口令:%s" % bad, bad not in note)
    check("名称订正 100 班", any(r["name"] == "100 班 海报" for r in d["rows"]))
    check("无空名/空类别",
          all(r["name"].strip() and r["category"].strip() for r in d["rows"]))


def test_09_icon_fixtures_geometry():
    """图标夹具统一 30×30（按截图行中心等窗裁切，保证逐行对齐）。"""
    from PIL import Image
    icons = os.path.join(ROOT, "src", "plugins", "qq_bridge", "game_tools",
                         "void_predict_icons")
    sizes = set()
    for f in sorted(os.listdir(icons)):
        if f.endswith(".png"):
            with Image.open(os.path.join(icons, f)) as im:
                sizes.add(im.size)
    check("图标尺寸统一 30x30", sizes == {(30, 30)}, str(sizes))


def _run_all() -> int:
    fns = sorted(
        (v for k, v in globals().items()
         if k.startswith("test_") and callable(v) and k != "test_99_baseline"),
        key=lambda f: f.__name__)
    for fn in fns:
        fn()
    ok = sum(1 for _, c, _ in CHECKS if c)
    print("[void_predict] %d/%d pass" % (ok, len(CHECKS)))
    for name, c, detail in CHECKS:
        if not c:
            print("  FAIL:", name, detail)
    return 0 if ok == len(CHECKS) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
