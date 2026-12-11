# -*- coding: utf-8 -*-
"""card-design + prove-it 门禁 —— MOD 图鉴卡 ``mod_wiki`` 模板。

跑法：

    python tools/check_mod_wiki_layout.py --check --out tmp/mod_wiki.png
    python tools/check_mod_wiki_layout.py --selftest

四道闸：

1. boxes 由模板真实排版时登记：溢出 / 同层重叠 / 最小间距必须为 0。
2. 版式闸：内容底边必须在页脚之上；画布高度 = 内容底 + 页脚区，不留压字。
3. 数据闸：``消耗 = 基础消耗 + 等级``、``等级行数 = 最高等级 + 1``、
   敌人 ``合计 = 掉落表 × 物品 ÷ 100``、``期望击杀 = 100 ÷ 合计``，
   与官方掉落表的算法一致（截图实测同源）。
4. 反例闸（``--selftest``）：注入重叠 boxes 与错误消耗，证明检查器不是摆设。
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

W = 760
MIN_GAP = 2
MARGIN = 20


def _load_standalone():
    base = os.path.join(_ROOT, "src", "plugins", "qq_bridge")

    def mkpkg(name, path):
        m = types.ModuleType(name)
        m.__path__ = [path]
        sys.modules[name] = m
        return m

    mkpkg("src", os.path.join(_ROOT, "src"))
    mkpkg("src.plugins", os.path.join(_ROOT, "src", "plugins"))
    mkpkg("src.plugins.qq_bridge", base)
    mkpkg("src.plugins.qq_bridge.pic", os.path.join(base, "pic"))
    mkpkg("src.plugins.qq_bridge.pic.templates", os.path.join(base, "pic", "templates"))
    mkpkg("src.plugins.qq_bridge.game_tools", os.path.join(base, "game_tools"))

    def load(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    load("src.plugins.qq_bridge.pic.fonts", os.path.join(base, "pic", "fonts.py"))
    load("src.plugins.qq_bridge.pic.canvas", os.path.join(base, "pic", "canvas.py"))
    load("src.plugins.qq_bridge.pic.theme", os.path.join(base, "pic", "theme.py"))
    mw = load("src.plugins.qq_bridge.game_tools.mod_wiki",
              os.path.join(base, "game_tools", "mod_wiki.py"))
    tpl = load("src.plugins.qq_bridge.pic.templates.mod_wiki",
               os.path.join(base, "pic", "templates", "mod_wiki.py"))
    return mw, tpl


def check_boxes(boxes, canvas_h: int) -> list[str]:
    errs: list[str] = []
    for label, x0, y0, x1, y1 in boxes:
        if x0 < 0 or y0 < 0 or x1 > W or y1 > canvas_h:
            errs.append("溢出: %s (%s,%s,%s,%s) 画布高 %d" % (label, x0, y0, x1, y1, canvas_h))
    rows: dict[int, list[tuple]] = {}
    for label, x0, y0, x1, y1 in boxes:
        rows.setdefault(y0 // 4, []).append((x0, x1, label))
    for yk, items in rows.items():
        items.sort()
        for a, b in zip(items, items[1:]):
            if b[0] < a[1] + MIN_GAP:
                errs.append("重叠/间距: %s 与 %s (y≈%d)" % (a[2], b[2], yk * 4))
    return errs


def check_data(d: dict) -> list[str]:
    errs: list[str] = []
    top = int(d.get("max_rank") or 0)
    base = int(d.get("base_drain") or 0)
    levels = d.get("levels") or []
    if len(levels) != top + 1:
        errs.append("等级行数 %d ≠ 最高等级+1 %d" % (len(levels), top + 1))
    for i, (rank, _eff, cost) in enumerate(levels):
        if rank != i:
            errs.append("等级序错乱: 第 %d 行标 %s" % (i, rank))
        if cost != base + rank:
            errs.append("消耗不是我算的: rank %d 消耗 %d，应为 %d" % (rank, cost, base + rank))
    if d.get("flawed_levels"):
        fbase = int(d["flawed_levels"][0][2])
        for rank, _eff, cost in d["flawed_levels"]:
            if cost != fbase + rank:
                errs.append("残缺版消耗错: rank %d 消耗 %d" % (rank, cost))
    for e in d.get("enemies") or []:
        total = float(e.get("table") or 0) * float(e.get("item") or 0) / 100.0
        if abs(total - float(e.get("total") or 0)) > 1e-6:
            errs.append("合计几率算错: %s %.6f ≠ %.6f" % (e.get("name"), e.get("total"), total))
        kill = 100.0 / total if total else 0
        if abs(kill - float(e.get("kill") or 0)) > 0.01:
            errs.append("期望击杀算错: %s %.2f ≠ %.2f" % (e.get("name"), e.get("kill"), kill))
    for m in d.get("missions") or []:
        if abs(float(m.get("avg") or 0) - float(m.get("chance") or 0) / 100.0) > 1e-6:
            errs.append("平均每次算错: %s %s" % (m.get("mode"), m.get("rot")))
        if not str(m.get("mode") or "").strip():
            errs.append("掉落行没有模式: %s" % m)
        # 星图节点的行必须给节点；活动行（噩梦 / 仲裁 …）本来就没有星图节点，
        # 只要模式在就算合格 —— 这里不能一刀切要求 nodes。
        if m.get("src") == "star" and not m.get("nodes"):
            errs.append("星图行没有节点: %s %s" % (m.get("mode"), m.get("rot")))
        ch = float(m.get("chance") or 0)
        if not 0 < ch <= 100:
            errs.append("几率越界: %s %s = %s" % (m.get("mode"), m.get("rot"), ch))
    return errs


def check_footer(boxes) -> list[str]:
    errs: list[str] = []
    foot = [b for b in boxes if b[0] == "footer"]
    if not foot:
        return ["没有页脚 box"]
    fy0 = foot[0][2]                    # box = (label, x0, y0, x1, y1)
    others = [b for b in boxes if b[0] != "footer"]
    if others:
        bottom = max(b[4] for b in others)   # 内容底边是 y1（第 5 位），不是 x1
        if bottom > fy0 - 6:
            errs.append("页脚压字: 内容底 %d 与页脚顶 %d 距离 < 6" % (bottom, fy0))
    return errs


def run_check(mw, tpl, words, out=None) -> list[str]:
    errs: list[str] = []
    for w in words:
        d = mw.build(w)
        if not d:
            errs.append("查不到 MOD: %s" % w)
            continue
        errs += ["[%s] %s" % (w, e) for e in check_data(d)]
        boxes: list = []
        c = tpl.build(None, data=d, boxes=boxes)
        errs += ["[%s] %s" % (w, e) for e in check_boxes(boxes, c.img.size[1])]
        errs += ["[%s] %s" % (w, e) for e in check_footer(boxes)]
        if out:
            name = os.path.join(out, "mod_wiki_%s.png" % w)
            c.img.save(name)
            print("saved", name, c.img.size)
    # 回归闸：玩家实测报过的两次错，必须固定住
    d = mw.build("顶天立地prime")
    if not d:
        errs.append("[回归] 顶天立地prime 又查不到了")
    elif "Prime" not in str(d.get("zh") or ""):
        errs.append("[回归] 顶天立地prime 解析成了 %r" % d.get("zh"))
    d = mw.build("重锤射击")
    if not d:
        errs.append("[回归] 重锤射击 又查不到了")
    elif not d.get("missions"):
        errs.append("[回归] 重锤射击 的噩梦模式掉落又丢了")
    elif not any(abs(float(m.get("chance") or 0) - 1.01) < 1e-9 for m in d["missions"]):
        errs.append("[回归] 重锤射击 没有 1.01% 那行: %r" % d["missions"][:3])
    return errs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()

    mw, tpl = _load_standalone()
    words = ["膛线", "聚精会神", "并合膛线", "重锤射击"]

    if args.check:
        out = args.out
        if out:
            os.makedirs(out, exist_ok=True)
        errs = run_check(mw, tpl, words, out)
        if errs:
            print("FAIL")
            for e in errs:
                print("  ", e)
            return 1
        print("PASS: 版式/数据/页脚三闸通过（%s）" % "、".join(words))
        return 0

    if args.selftest:
        ok = True
        # 反例 1：重叠 boxes
        bad = [("a", 10, 10, 100, 30), ("b", 50, 10, 120, 30)]
        if not any("重叠" in e for e in check_boxes(bad, 500)):
            print("SELFTEST FAIL: 重叠没抓到")
            ok = False
        # 反例 2：溢出
        if not any("溢出" in e for e in check_boxes([("a", 700, 10, 900, 30)], 500)):
            print("SELFTEST FAIL: 溢出没抓到")
            ok = False
        # 反例 3：数据篡改（消耗 +1、合计几率写错）
        d = mw.build("膛线")
        import copy
        d2 = copy.deepcopy(d)
        d2["levels"][3] = (3, d2["levels"][3][1], d2["levels"][3][2] + 1)
        if not any("消耗" in e for e in check_data(d2)):
            print("SELFTEST FAIL: 篡改消耗没抓到")
            ok = False
        d3 = copy.deepcopy(d)
        d3["enemies"][0]["total"] = 1.0
        if not any("合计几率" in e for e in check_data(d3)):
            print("SELFTEST FAIL: 篡改合计几率没抓到")
            ok = False
        # 反例 4：页脚压字
        if not check_footer([("x", 10, 10, 100, 30), ("footer", 10, 28, 100, 40)]):
            print("SELFTEST FAIL: 页脚压字没抓到")
            ok = False
        print("SELFTEST PASS" if ok else "SELFTEST FAIL")
        return 0 if ok else 1

    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
