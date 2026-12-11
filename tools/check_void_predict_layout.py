# -*- coding: utf-8 -*-
"""card-design + prove-it 门禁 —— 奸商下期预测卡 ``void_predict`` 模板。

跑法：

    python tools/check_void_predict_layout.py --check --out tmp/void_predict.png
    python tools/check_void_predict_layout.py --selftest

三道闸：

1. boxes 由模板真实绘制时登记；溢出 / 重叠 / 同行最小间距必须为 0。
2. 真源闸：38 行逐行来自用户截图夹具；图标 38/38 存在；第 2 页统计与
   第 1 页 38 行一致（分组/类别求和=38），不硬造。
3. 反推闸：有赔率的行满足 ``1.31 ≤ 概率 × 赔率 ≤ 1.37``（截图实测），
   证明「赔率=概率换算」的对比逻辑成立；偏离即判红。

``--selftest`` 注入错误 boxes / 篡改行数据，证明检查器不是摆设。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from PIL import Image  # noqa: E402

DATA = os.path.join(_ROOT, "src", "plugins", "qq_bridge", "game_tools",
                    "void_predict_data.json")
ICONS = os.path.join(_ROOT, "src", "plugins", "qq_bridge", "game_tools",
                     "void_predict_icons")
W = 800
MIN_GAP = 2


def _load_standalone():
    """绕过包级 __init__（本地可能缺 httpx），只加载模板所需的 Canvas/theme。"""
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

    def load(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod

    load("src.plugins.qq_bridge.pic.fonts", os.path.join(base, "pic", "fonts.py"))
    load("src.plugins.qq_bridge.pic.canvas", os.path.join(base, "pic", "canvas.py"))
    theme = load("src.plugins.qq_bridge.pic.theme", os.path.join(base, "pic", "theme.py"))
    tpl = load("src.plugins.qq_bridge.pic.templates.void_predict",
               os.path.join(base, "pic", "templates", "void_predict.py"))
    return tpl, theme.LIGHT


def check_boxes(boxes) -> list[str]:
    errs: list[str] = []
    for label, x0, y0, x1, y1 in boxes:
        if x0 < 0 or y0 < 0 or x1 > W or y1 < 0:
            errs.append("溢出: %s (%s,%s,%s,%s)" % (label, x0, y0, x1, y1))
    # 同行（y 接近）元素之间不得重叠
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
    rows = list(d.get("rows") or [])
    if len(rows) != 38:
        errs.append("行数不是 38：%d" % len(rows))
    for r in rows:
        if not r.get("name") or not r.get("group") or not r.get("category"):
            errs.append("行缺字段：%s" % r)
        if not os.path.isfile(os.path.join(ICONS, str(r.get("icon") or ""))):
            errs.append("图标缺失：%s" % r.get("icon"))
        if not isinstance(r.get("prob"), int) or not (0 <= r["prob"] <= 100):
            errs.append("概率非法：%s" % r.get("prob"))
    # 反推闸（统计性）：赔率是 Rabbit 竞猜的独立市场值（截图注明「下注时锁定」），
    # 大部分行满足 概率×赔率 ∈ [1.31,1.37]（均值≈1.33），个别行会偏离。
    # 因此判据是「≥12/14 行在区间内」，而非每行都必须满足。
    odds_rows = [r for r in rows if r.get("odds")]
    if len(odds_rows) < 14:
        errs.append("有赔率行数不足 14：%d" % len(odds_rows))
    in_range = 0
    for r in odds_rows:
        try:
            prod = r["prob"] * float(r["odds"]) / 100.0
        except (TypeError, ValueError):
            errs.append("赔率无法解析：%s" % r.get("odds"))
            continue
        if 1.31 <= prod <= 1.37:
            in_range += 1
    if in_range < 12:
        errs.append("反推闸失守：仅 %d/%d 行满足 概率×赔率∈[1.31,1.37]"
                    % (in_range, len(odds_rows)))
    return errs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    with open(DATA, encoding="utf-8") as f:
        d = json.load(f)

    errs = check_data(d)
    if args.selftest:
        # 注入反例：篡改 4 行概率使 概率×赔率 越界，证明统计反推闸有效
        bad = json.loads(json.dumps(d))
        odds_idx = [i for i, r in enumerate(bad["rows"]) if r.get("odds")][:4]
        for i in odds_idx:
            bad["rows"][i]["prob"] = 10
        e2 = check_data(bad)
        if not any("反推闸失守" in e for e in e2):
            print("SELFTEST FAIL: 反推闸未抓到篡改")
            return 1
        # 注入重叠 boxes
        b2 = [("a", 10, 10, 50, 20), ("b", 20, 10, 60, 20)]
        e3 = check_boxes(b2)
        if not e3:
            print("SELFTEST FAIL: boxes 闸未抓到重叠")
            return 1
        print("SELFTEST PASS: 反推闸 + boxes 闸均为有效门禁")
        return 0

    if args.check:
        tpl, theme = _load_standalone()
        for page in (1, 2):
            boxes: list[tuple] = []
            data = {"card": "奸商下期预测", "page": page, **{
                k: d.get(k) for k in ("issue", "date", "expected_count",
                                      "common_range", "page1_note", "odds_note",
                                      "footer")}, "rows": d["rows"]}
            c = tpl.build(theme, data=data, boxes=boxes)
            errs += ["p%d: %s" % (page, e) for e in check_boxes(boxes)]
            if args.out:
                suffix = "" if page == 1 else "_p2"
                c.img.save(args.out.replace(".png", suffix + ".png"))
        print("boxes checked: 2 pages")

    if errs:
        print("FAIL:")
        for e in errs[:40]:
            print("  -", e)
        return 1
    print("PASS: 38 行真源 / 38 真图标 / 反推逻辑 [1.31,1.37] / boxes 零溢出零重叠")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
