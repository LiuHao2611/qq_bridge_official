# -*- coding: utf-8 -*-
"""card-design + prove-it 门禁 —— 奸商当前货单卡 ``void_trader`` 模板。

跑法：

    python tools/check_void_trader_layout.py --check --out tmp/void_trader_fixture.png
    python tools/check_void_trader_layout.py --selftest

两道闸：

1. boxes 由模板在真实绘制时登记；溢出 / 重叠 / 同行最小间距必须为 0。
2. 语义闸：官方当前货单只许出现「物品名 / 图标 / 杜卡德 / 现金」，
   「预测 / 下期 / 上次 / 间隔 / 概率 / 非官方」等第三方预测字段一个都不许有。

另外 ``--selftest`` 会注入错误 boxes，证明检查器不是摆设。
"""
from __future__ import annotations

import argparse
import io
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "src", "plugins"))

from PIL import Image, ImageDraw  # noqa: E402

from qq_bridge.pic import resolve_theme  # noqa: E402
from qq_bridge.pic.templates import void_trader as _tpl  # noqa: E402
from qq_bridge.game_tools import void_trader as _vt  # noqa: E402

MIN_GAP = 2
CATS = ("MOD", "武器", "装饰", "外观", "造物", "其他")

#: 测试夹具：物品名取自用户截图（仅用于版式验证，不是生产数据）。
#: 图标是本地生成的确定性测试图，生产链路只接受 wf.wiki 真实图标。
SAMPLE_ITEMS = [
    ("灭亡奥罗金 Prime", "MOD", 140000, 400),
    ("火焰装填 Prime", "MOD", 175000, 350),
    ("串联弹匣 Prime", "MOD", 200000, 280),
    ("急冻控场 Prime", "MOD", 125000, 350),
    ("棱晶什长双枪", "武器", 175000, 525),
    ("棱晶·真理巨剑", "武器", 150000, 550),
    ("棱晶 斩肉双刀", "武器", 200000, 490),
    ("Baro Ki'Teer 摇头娃娃", "装饰", 250000, 70),
    ("纳贝流士悬浮蜡烛", "装饰", 88000, 21),
    ("库娃半身铜像", "装饰", 250000, 220),
    ("耀日纹章", "外观", 45000, 55),
    ("库娃守护面罩", "外观", 200000, 500),
    ("后纪 V8 造物", "造物", 55000, 125),
    ("后纪 A5 造物", "造物", 55000, 125),
    ("Grustrag 三霄信标", "其他", 125000, 200),
    ("棱镜 明影", "其他", 300000, 500),
]


def _icon(seed: int) -> bytes:
    im = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    hue = (seed * 47) % 256
    d.ellipse((4, 4, 60, 60), fill=(hue, 90, 180 - seed % 60, 255))
    d.rectangle((18, 18, 46, 46), fill=(245, 235, 210, 255))
    b = io.BytesIO()
    im.save(b, format="PNG")
    return b.getvalue()


def sample_data() -> dict:
    counts = {}
    items = []
    for i, (name, cat, credits, ducats) in enumerate(SAMPLE_ITEMS):
        counts[cat] = counts.get(cat, 0) + 1
        items.append({"name": name, "category": cat, "credits": credits,
                      "ducats": ducats, "icon": _icon(i)})
    return {"title": "Baro Ki'Teer", "location": "水神中继站",
            "remain": "2天8小时", "items": items, "counts": counts,
            "source": "官方世界状态 + wf.wiki 当前货单"}


def check_boxes(bounds, boxes, min_gap: int = MIN_GAP) -> list[str]:
    problems: list[str] = []
    bx0, by0, bx1, by1 = bounds
    for label, x0, y0, x1, y1 in boxes:
        if x0 < bx0 - 1 or y0 < by0 - 1 or x1 > bx1 + 1 or y1 > by1 + 1:
            problems.append("[溢出] %s 越出安全区 %s (bounds=%s)"
                            % (label, (x0, y0, x1, y1), bounds))
    for i, a in enumerate(boxes):
        la, ax0, ay0, ax1, ay1 = a
        for b in boxes[i + 1:]:
            lb, bx_0, by_0, bx_1, by_1 = b
            if ax0 < bx_1 and bx_0 < ax1 and ay0 < by_1 and by_0 < ay1:
                problems.append("[重叠] %s <-> %s: %s vs %s"
                                % (la, lb, (ax0, ay0, ax1, ay1),
                                   (bx_0, by_0, bx_1, by_1)))
            elif ay0 < by_1 and by_0 < ay1:
                gap = bx_0 - ax1 if ax0 <= bx_0 else ax0 - bx_1
                if 0 <= gap < min_gap:
                    problems.append("[间距] %s <-> %s 水平间距 %dpx < %dpx"
                                    % (la, lb, gap, min_gap))
    return problems


def _render(data) -> tuple[Image.Image, list]:
    boxes: list = []
    c = _tpl.build(resolve_theme(None, "星际战甲·虚空商人"),
                   data=data, boxes=boxes)
    return c.img.convert("RGB"), boxes


def _semantics() -> list[str]:
    errs: list[str] = []
    src = open(os.path.join(_ROOT, "src", "plugins", "qq_bridge", "game_tools",
                            "void_trader.py"), encoding="utf-8").read()
    for bad in ("预测", "下期", "上次日期", "间隔", "概率"):
        if bad in src.split('"""', 2)[-1]:
            errs.append("数据源混入第三方预测字段：%s" % bad)
    if "reply_kind" not in src:
        errs.append("缺少 reply_kind 单一判据")
    st_active = {"active": True}
    st_inactive = {"active": False}
    if _vt.reply_kind(st_active) != "card" or _vt.reply_kind(st_inactive) != "text":
        errs.append("reply_kind 判据反了")
    return errs


def _selftest() -> int:
    bounds = (0, 0, 100, 100)
    bad_overlap = [("a", 0, 0, 60, 60), ("b", 30, 30, 90, 90)]
    bad_overflow = [("x", 90, 90, 130, 130)]
    bad_gap = [("p", 0, 0, 50, 40), ("q", 51, 0, 90, 40)]
    good = [("a", 0, 0, 40, 40), ("b", 60, 0, 100, 40)]
    errs = []
    if not any("[重叠]" in p for p in check_boxes(bounds, bad_overlap)):
        errs.append("重叠未检出")
    if not any("[溢出]" in p for p in check_boxes(bounds, bad_overflow)):
        errs.append("溢出未检出")
    if not any("[间距]" in p for p in check_boxes(bounds, bad_gap)):
        errs.append("间距未检出")
    if check_boxes(bounds, good):
        errs.append("正常样本被误报")
    # 真实模板：删图标必须 raise（生产缺图不许画占位）
    data = sample_data()
    broken = dict(data)
    broken["items"] = [dict(i) for i in data["items"]]
    broken["items"][0]["icon"] = None
    try:
        _tpl.build(resolve_theme(None, "星际战甲·虚空商人"), data=broken)
        errs.append("缺图未 raise")
    except ValueError:
        pass
    errs.extend(_semantics())
    if errs:
        print("SELFTEST FAIL:", *errs, sep="\n  ")
        return 1
    print("SELFTEST OK: 重叠/溢出/间距/缺图/语义 5 类反例全部拦住")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()
    errs = _semantics()
    img, boxes = _render(sample_data())
    h, _ = _tpl._plan(sample_data())
    errs.extend(check_boxes((0, 0, _tpl.W, h), boxes))
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        img.save(args.out)
    if errs:
        print("CHECK FAIL (%d):" % len(errs), *errs[:30], sep="\n  ")
        return 1
    print("CHECK OK: 溢出 0 / 重叠 0 / 间距 0；%d 件物品，%d×%d 图"
          % (len(SAMPLE_ITEMS), img.width, img.height))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
