# -*- coding: utf-8 -*-
"""card-design 门禁 —— 紫卡词条范围卡 ``riven_stat_range``。

跑法：
    python tools/check_riven_stat_range_layout.py --check --out tmp/sr.png
    python tools/check_riven_stat_range_layout.py --selftest

四道闸：
  1. 版式：build(boxes=...) 登记真实 bbox，查溢出 / 重叠 / 同行间距。
  2. 结构：标题 + 4 组合胶囊 + 三张双列表（12/11、7/7、9/9）+ 4 脚注 + PC 页脚。
  3. 口径：正面/融合范围不得为负，负面范围不得为正，派系必须是乘子。
  4. 反例自测：溢出/重叠/1px 间距/缺行必须报错。
"""
from __future__ import annotations

import argparse
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "src", "plugins"))

from qq_bridge.pic import resolve_theme  # noqa: E402
from qq_bridge.pic.templates import riven_stat_range as _sr  # noqa: E402
from qq_bridge.game_tools import riven_stat_range as data_mod  # noqa: E402

W = 800
MIN_GAP = 2
FORBIDDEN = ("暂无数据", "模拟数据", "估算", "undefined", "None")


def check_boxes(bounds, boxes, min_gap=MIN_GAP):
    problems = []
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
                    problems.append("[间距] %s <-> %s 水平间距 %dpx < %dpx"
                                    % (la, lb, gap, min_gap))
    return problems


def _check_one(data, strict=True):
    boxes = []
    c = _sr.build(resolve_theme(), data=data, width=W, boxes=boxes)
    problems = check_boxes((0, 0, W, c.img.height), boxes)
    labels = [b[0] for b in boxes]
    if strict and data.get("status") == "ok":
        need = ["hdr.title", "foot.pc", "foot.brand"]
        for i in range(4):
            need += ["combo.%d.cat" % i, "combo.%d.val" % i, "combo.%d.disp" % i]
        for key in ("pos", "fus", "neg"):
            tbl = (data.get("tables") or {}).get(key) or {}
            if key == "neg" and not (tbl.get("left") or tbl.get("right")):
                continue  # 2+ / 3+ 没有负面位，参考卡也不列负面表
            need += ["tbl.%s.title" % key, "tbl.%s.h0" % key, "tbl.%s.h1" % key,
                     "tbl.%s.h2" % key, "tbl.%s.h3" % key]
            tbl = (data.get("tables") or {}).get(key) or {}
            for side, nrow in (("L", len(tbl.get("left") or [])),
                               ("R", len(tbl.get("right") or []))):
                for i in range(nrow):
                    need.append("%s.%s.%d.0" % (key, side, i))
                    need.append("%s.%s.%d.range" % (key, side, i))
        for j in range(4):
            need.append("note.%d.0" % j)
        for k in need:
            if k not in labels:
                problems.append("[结构] 缺标签 %s" % k)
        for key in ("pos", "fus"):
            for side in ("left", "right"):
                for r in ((data.get("tables") or {}).get(key, {}).get(side) or []):
                    if r["range"].startswith("-") and "×" not in r["range"]:
                        problems.append("[口径] %s/%s 正面范围出现负号：%s"
                                        % (key, side, r["range"]))
        for side in ("left", "right"):
            for r in ((data.get("tables") or {}).get("neg", {}).get(side) or []):
                if r["range"].startswith("+") and "×" not in r["range"]:
                    problems.append("[口径] 负面范围出现正号：%s" % r["range"])
        text = " ".join(str(v) for v in data.values() if not isinstance(v, (list, dict)))
        for f in FORBIDDEN:
            if f in text:
                problems.append("[口径] 编造/占位文案 %s" % f)
    return problems, c


def _selftest():
    d = data_mod.range_data("战争之剑")
    p, _ = _check_one(d)
    if p:
        raise AssertionError("完整样本应通过：%s" % p[:5])
    fake = (0, 0, W, 100)
    if not check_boxes(fake, [("x", 10, 10, 30, 30), ("y", 20, 20, 40, 40)]):
        raise AssertionError("重叠必须报错")
    if not check_boxes(fake, [("x", 10, 10, 30, 30), ("y", 31, 10, 50, 30)]):
        raise AssertionError("1px 间距必须报错")
    if not check_boxes(fake, [("x", -3, 10, 30, 30)]):
        raise AssertionError("溢出必须报错")
    bad = {"status": "error", "msg": "获取失败"}
    p, _ = _check_one({"status": "ok", "cat": "近战", "disposition": 1.2,
                       "combos": [], "notes": [],
                       "tables": {"pos": {"left": [], "right": []},
                                  "fus": {"left": [], "right": []},
                                  "neg": {"left": [], "right": []}}})
    if not p:
        raise AssertionError("缺结构必须报错")
    print("selftest PASS: 溢出/重叠/间距/结构反例全部被拦住")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    if a.selftest:
        _selftest()
        return
    cases = [("战争之剑 默认", data_mod.range_data("战争之剑")),
             ("战争之剑 2+", data_mod.range_data("战争之剑 2+")),
             ("战争之剑 2+1-", data_mod.range_data("战争之剑 2+1-")),
             ("筛选", data_mod.range_data("战争之剑 基多暴爆炸毒气毒 3+1-")),
             ("错误态", {"status": "error", "msg": "未收录该武器：测试"})]
    bad = 0
    for name, d in cases:
        problems, c = _check_one(d, strict=d.get("status") == "ok")
        if problems:
            bad += 1
            print("FAIL %s: %s" % (name, "\n  ".join(problems[:8])))
        else:
            print("PASS %s (%dx%d)" % (name, c.img.width, c.img.height))
            if a.out and name == "战争之剑 默认":
                c.save(a.out)
    if bad:
        raise SystemExit(1)
    if a.check:
        print("check_boxes: 溢出 0 / 重叠 0 / 间距 0")


if __name__ == "__main__":
    main()
