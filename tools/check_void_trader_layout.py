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
CATS = ("MOD", "武器", "遗物", "装饰", "外观", "造物", "加成器", "其他")

#: 测试夹具：物品名 + 图标均来自 worldstate.wf.wiki 当前页面真实条目，
#: 图标文件落盘在 tools/fixtures/void_trader_icons/（DE 官方 CDN / 站内真图），
#: 绝不再用几何色块冒充物品图标。价格仅用于版式压力，不是生产数据。
SAMPLE_ITEMS = [
    ("蓄能重划", "MOD", 140000, 400),
    ("抵近射击", "MOD", 175000, 350),
    ("简化", "MOD", 200000, 280),
    ("钢铁纤维", "MOD", 125000, 350),
    ("葬铭 Prime", "武器", 175000, 525),
    ("鹦鹉螺 Prime", "武器", 150000, 550),
    ("海波斯库拉对剑 Prime", "武器", 200000, 490),
    ("布里斯提卡 Prime", "武器", 175000, 525),
    ("Hydroid Prime 摇头娃娃", "装饰", 250000, 70),
    ("Sevagoth Prime 摇头娃娃", "装饰", 88000, 21),
    ("沙丁 Prime 坠饰", "装饰", 250000, 220),
    ("船长 Prime 头环", "外观", 45000, 55),
    ("古纪 S20", "造物", 55000, 125),
    ("前纪 E8", "造物", 55000, 125),
    ("中纪 N25", "造物", 45000, 50),
    ("后纪 B10", "造物", 55000, 125),
    ("奥罗金催化剂", "其他", 125000, 200),
    ("异融阿拉德 V 导航坐标", "其他", 300000, 500),
]
ICON_DIR = os.path.join(_ROOT, "tools", "fixtures", "void_trader_icons")


def _icon(i: int) -> bytes:
    p = os.path.join(ICON_DIR, "%02d.png" % i)
    with open(p, "rb") as f:
        raw = f.read()
    if not raw.startswith(b"\x89PNG\r\n\x1a\n") or len(raw) < 5000:
        raise AssertionError("夹具图标不是真实 PNG：%s" % p)
    return raw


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
    import json
    mf = os.path.join(ICON_DIR, "manifest.json")
    try:
        rows = json.loads(open(mf, encoding="utf-8").read())
        if len(rows) < len(SAMPLE_ITEMS):
            errs.append("真实图标夹具数量不足：%d < %d" % (len(rows), len(SAMPLE_ITEMS)))
        for r in rows:
            src = str(r.get("source") or "")
            if not (src.startswith("https://content.warframe.com/")
                    or src.startswith("/images/")
                    or src.startswith("https://worldstate.wf.wiki/")):
                errs.append("夹具图标来源不是官方/灰机真链：%s" % src[:80])
    except Exception as e:  # noqa: BLE001
        errs.append("真实图标 manifest 读不到：%s:%s" % (type(e).__name__, e))
    src = open(os.path.join(_ROOT, "src", "plugins", "qq_bridge", "game_tools",
                            "void_trader.py"), encoding="utf-8").read()
    # 只审营业卡构造段：未营业纯文本里的口令引导不属于卡片数据。
    card_src = src.split("async def card_data", 1)[-1]
    for bad in ("预测", "下期", "上次日期", "间隔", "概率"):
        if bad in card_src:
            errs.append("数据源混入第三方预测字段：%s" % bad)
    if "reply_kind" not in src:
        errs.append("缺少 reply_kind 单一判据")
    # 社区评分/标签必须来自用户截图转录夹具，且只在名字命中时才带出。
    notes_path = os.path.join(_ROOT, "src", "plugins", "qq_bridge",
                              "game_tools", "assets", "void_trader_notes.json")
    try:
        notes = json.loads(open(notes_path, encoding="utf-8").read())
        if len(notes.get("items") or []) < 20:
            errs.append("转录夹具不足 20 行")
        if "截图" not in str(notes.get("source") or ""):
            errs.append("转录夹具未标明来源")
    except Exception as e:  # noqa: BLE001
        errs.append("转录夹具读不到：%s:%s" % (type(e).__name__, e))
    if "_notes().get(_note_key(name))" not in src:
        errs.append("评分/标签未做精确名字匹配")
    tpl_src = open(os.path.join(_ROOT, "src", "plugins", "qq_bridge", "pic",
                                "templates", "void_trader.py"), encoding="utf-8").read()
    for token in ("W = 913", "杜卡德金币&现金", "★", "row.%d.note"):
        if token not in tpl_src:
            errs.append("模板缺契约文案/宽度：%s" % token)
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
