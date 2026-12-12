# -*- coding: utf-8 -*-
"""card-design + prove-it 门禁 —— 垃圾部件性价比卡 ``junk_market``。

跑法：

    py -3 tools/check_junk_market_layout.py --check --out tmp/junk_market.png
    py -3 tools/check_junk_market_layout.py --selftest

三道闸：

1. boxes 由模板真实绘制时登记；溢出 / 重叠 / 同行间距必须为 0；
2. 数据闸：渲染用的行必须逐字来自随包真快照（禁止手写假价格）；
3. 契约闸：四列表头、20 行分页、页脚命令、快照时间都在，缺一即 FAIL。

``--selftest`` 注入重叠 / 溢出 / 间距 / 假数据四类错误，证明检查器不是摆设。
"""
from __future__ import annotations

import argparse
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "src", "plugins"))

from qq_bridge.game_tools import junk_market as _jm  # noqa: E402
from qq_bridge.pic import resolve_theme  # noqa: E402
from qq_bridge.pic.templates import junk_market as _tpl  # noqa: E402

MIN_GAP = 2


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
                problems.append("[重叠] %s <-> %s" % (la, lb))
            elif ay0 < by_1 and by_0 < ay1:
                gap = bx_0 - ax1 if ax0 <= bx_0 else ax0 - bx_1
                if 0 <= gap < min_gap:
                    problems.append("[间距] %s <-> %s %dpx < %dpx"
                                    % (la, lb, gap, min_gap))
    return problems


def _source_rows(data: dict) -> list[str]:
    errs: list[str] = []
    snap = _jm.snapshot()
    by_slug = {r["slug"]: r for r in snap["rows"]}
    rows = list(data.get("rows") or [])
    if len(rows) != _jm.PAGE_SIZE:
        errs.append("首页不是 20 行: %d" % len(rows))
    for r in rows:
        src = by_slug.get(r.get("slug"))
        if not src or any(r.get(k) != src.get(k)
                          for k in ("name", "ducats", "avg", "volume", "ratio")):
            errs.append("渲染行与快照不一致: %s" % r.get("slug"))
    return errs


def _render(data: dict):
    boxes: list = []
    c = _tpl.build(resolve_theme(None, "星际战甲·垃圾部件"), data=data, boxes=boxes)
    return c.img.convert("RGB"), boxes


def _semantics() -> list[str]:
    errs: list[str] = []
    src = open(os.path.join(_ROOT, "src", "plugins", "qq_bridge", "pic",
                            "templates", "junk_market.py"), encoding="utf-8").read()
    for token in ("每白金额换", "存量", "均价", "页码:", "wm %s垃圾"):
        if token not in src:
            errs.append("模板缺契约文案: %s" % token)
    data_src = open(_jm.DATA, encoding="utf-8").read()
    if '"fetched_at"' not in data_src or '"rows"' not in data_src:
        errs.append("快照缺 fetched_at / rows")
    if _jm.parse_query("垃圾")[0] != "" or _jm.parse_query("银垃圾 -2") != ("银", 2):
        errs.append("口令解析不对")
    if _jm.is_junk("绝路 Prime"):
        errs.append("普通物品名被误判成垃圾")
    return errs


def _check(out: str | None) -> int:
    errs = _semantics()
    data = _jm.query("", 1)
    errs += _source_rows(data)
    im, boxes = _render(data)
    errs += check_boxes((0, 0, im.width, im.height), boxes)
    labels = {b[0] for b in boxes}
    for needed in ("header.title", "head.name", "head.ratio", "head.stock",
                   "head.avg", "row.0.name", "row.19.avg", "footer.page", "footer.pc"):
        if needed not in labels:
            errs.append("模板漏项: %s" % needed)
    if out:
        p = os.path.join(_ROOT, out)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        im.save(p)
        print("saved", p, im.size)
    if errs:
        print("FAIL")
        for e in errs[:40]:
            print("  ", e)
        return 1
    print("PASS: 垃圾卡版式/真数据/契约三闸通过（%d boxes, %s）"
          % (len(boxes), data["fetched_at"]))
    return 0


def _selftest() -> int:
    bounds = (0, 0, 100, 100)
    errs: list[str] = []
    if not any("[重叠]" in p for p in check_boxes(
            bounds, [("a", 0, 0, 60, 60), ("b", 30, 30, 90, 90)])):
        errs.append("重叠未检出")
    if not any("[溢出]" in p for p in check_boxes(
            bounds, [("x", 90, 90, 130, 130)])):
        errs.append("溢出未检出")
    if not any("[间距]" in p for p in check_boxes(
            bounds, [("p", 0, 0, 50, 40), ("q", 51, 0, 90, 40)])):
        errs.append("间距未检出")
    if check_boxes(bounds, [("a", 0, 0, 40, 40), ("b", 60, 0, 100, 40)]):
        errs.append("正常样本被误报")
    fake = _jm.query("", 1)
    fake["rows"] = [dict(r) for r in fake["rows"]]
    fake["rows"][0]["ratio"] = 999.0
    if not any("快照不一致" in e for e in _source_rows(fake)):
        errs.append("假数据未检出")
    try:
        _tpl.build(resolve_theme(None, "星际战甲·垃圾部件"),
                   data={"rows": [], "page": 1, "pages": 1})
        errs.append("空数据未 raise")
    except ValueError:
        pass
    if errs:
        print("SELFTEST FAIL")
        for e in errs:
            print("  ", e)
        return 1
    print("SELFTEST PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if a.check:
        return _check(a.out)
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
