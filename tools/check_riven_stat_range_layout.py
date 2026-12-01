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

另有三条「肉眼闸」（``_align_problems``，2026-12-01 用户反馈「乱排版」后补）：
  * 对齐：同表同侧范围列右缘必须完全一致，且与表头「波动范围」右缘同线。
  * 节奏：表头→首行步进必须等于行距（旧写法只给 14px，行距 25px ⇒ 表头贴首行）。
  * 压线：表格标题字顶距面板顶 ≥4px、末行字底距面板底 ≥4px（旧写法标题在 at-7 压在边框上）。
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


def _align_problems(boxes, panels, S):
    """「同列右缘成一条线」+「垂直节奏均匀」+「面板内不压线」。

    这三条是肉眼最容易看见、而 ``check_boxes`` 一条都拦不住的问题：
      * 范围列若用 ``anchor="ls"`` 左对齐，数值宽窄不同 ⇒ 右缘参差（2026-12-01 已整改）。
      * 表头→首行若比行距窄，看起来就是「表头贴住第一行」。
      * 表格标题基线离面板顶太近 ⇒ 中文降到边框上，像被裁掉。
    """
    problems = []
    row_h_px = _sr.ROW_H * S
    by = {}
    for lab, x0, y0, x1, y1 in boxes:
        by[lab] = (x0, y0, x1, y1)

    # 1) 同表同侧的范围列右缘必须完全一致
    for key in ("pos", "fus", "neg"):
        rights = {}
        for side in ("L", "R"):
            rs = [v[2] for k, v in by.items()
                  if k.startswith("%s.%s." % (key, side)) and k.endswith(".range")]
            if rs:
                rights[side] = rs
        for side, rs in rights.items():
            # 容差 1px：PIL 的 ``textbbox`` 由「锚点 - 文本推进宽度（取整）」反推左缘，
            # 同一锚点下不同内容可能差 1px，属测量取整而非真实错位；
            # 真左对齐（旧写法）的跨度是 10~30px，1px 容差拦不住。
            if max(rs) - min(rs) > 1:
                problems.append("[对齐] %s.%s 范围列右缘不齐：%r（跨度 %dpx）"
                                % (key, side, sorted(set(rs)), max(rs) - min(rs)))
        # 2) 表头「波动范围」右缘 == 数据范围列右缘
        for side, hk in (("L", "h1"), ("R", "h3")):
            rs = rights.get(side) or []
            h = by.get("tbl.%s.%s" % (key, hk))
            if rs and h and abs(h[2] - max(rs)) > 1:
                problems.append("[对齐] %s.%s 表头右缘 %d != 数据右缘 %d"
                                % (key, hk, h[2], max(rs)))

    # 3) 垂直步进：表头→首行 == 行距 == 后续行距（容差 3px 抗字号不同带来的 ascent 差）
    for key in ("pos", "fus", "neg"):
        h = by.get("tbl.%s.h0" % key)
        rows = []
        for i in range(64):
            b = by.get("%s.L.%d.0" % (key, i))
            if not b:
                break
            rows.append(b)
        if not h or len(rows) < 2:
            continue
        tops = [r[1] for r in rows]
        steps = [tops[i + 1] - tops[i] for i in range(len(tops) - 1)]
        if steps and max(steps) - min(steps) > 3:
            problems.append("[节奏] %s 行距不均：%r" % (key, steps))
        head_step = tops[0] - h[1]
        if abs(head_step - row_h_px) > 4:
            problems.append("[节奏] %s 表头→首行 %dpx ≠ 行距 %dpx"
                            % (key, head_step, round(row_h_px)))

    # 4) 面板内上下留白：标题字顶不得贴边框，末行字底不得贴边框
    pn = {lab: (a, b, cc, dd) for lab, a, b, cc, dd in panels}
    for key in ("pos", "fus", "neg"):
        p = pn.get("tbl.%s.panel" % key)
        t = by.get("tbl.%s.title" % key)
        if not p or not t:
            continue
        top_pad = t[1] - p[1]
        if top_pad < round(4 * S):
            problems.append("[压线] %s 标题距面板顶仅 %dpx（<4）" % (key, top_pad))
        last = None
        for i in range(64):
            b = by.get("%s.L.%d.0" % (key, i))
            if not b:
                break
            last = b
        if last is not None:
            bot_pad = p[3] - last[3]
            if bot_pad < round(4 * S):
                problems.append("[压线] %s 末行距面板底仅 %dpx（<4）" % (key, bot_pad))

    # 5) 词条名不得折行：行高固定 ROW_H，第 2 行（``.1``）字底会顶到下一行字顶。
    #    名称列宽度已改为「内容实测反推」，正常情况下一条都折不了；真折了就是
    #    数据里出现了超长词条名，必须回来调列宽而不是让它压字。
    for lab in by:
        if lab.endswith(".1") and lab.split(".")[0] in ("pos", "fus", "neg"):
            problems.append("[换行] %s 词条名折成 2 行（会压住下一行）" % lab)
    return problems


def _check_one(data, strict=True):
    boxes, panels = [], []
    c = _sr.build(resolve_theme(), data=data, width=W, boxes=boxes, panels=panels)
    problems = check_boxes((0, 0, W, c.img.height), boxes)
    problems += _align_problems(boxes, panels, W / _sr.BASE_W)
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
    # 新三条（对齐/节奏/压线）各自的反例
    S = W / _sr.BASE_W
    rh = _sr.ROW_H * S
    panel = [("tbl.pos.panel", 0, 0, W, 400)]
    ok_boxes = [("tbl.pos.title", 20, 10, 60, 25),
                ("tbl.pos.h0", 20, 40, 60, 52), ("tbl.pos.h1", 200, 40, 260, 52),
                ("tbl.pos.h2", 300, 40, 340, 52), ("tbl.pos.h3", 500, 40, 560, 52),
                ("pos.L.0.0", 20, 40 + rh, 60, 52 + rh),
                ("pos.L.0.range", 200, 40 + rh, 260, 52 + rh),
                ("pos.L.1.0", 20, 40 + 2 * rh, 60, 52 + 2 * rh),
                ("pos.L.1.range", 200, 40 + 2 * rh, 260, 52 + 2 * rh)]
    if _align_problems(ok_boxes, panel, S):
        raise AssertionError("对齐/节奏正例应通过：%s"
                             % (_align_problems(ok_boxes, panel, S)[:3],))
    ragged = [b for b in ok_boxes if b[0] != "pos.L.1.range"]
    ragged.append(("pos.L.1.range", 200, 40 + 2 * rh, 250, 52 + 2 * rh))
    if not any(p.startswith("[对齐]") for p in _align_problems(ragged, panel, S)):
        raise AssertionError("范围列右缘参差必须报错")
    tight = [b for b in ok_boxes if b[0] not in ("pos.L.0.0", "pos.L.0.range")]
    tight += [("pos.L.0.0", 20, 40 + rh - 12, 60, 52 + rh - 12),
              ("pos.L.0.range", 200, 40 + rh - 12, 260, 52 + rh - 12)]
    if not any(p.startswith("[节奏]") for p in _align_problems(tight, panel, S)):
        raise AssertionError("表头贴首行必须报错")
    pressed = [b for b in ok_boxes if b[0] != "tbl.pos.title"]
    pressed.insert(0, ("tbl.pos.title", 20, 1, 60, 14))
    if not any(p.startswith("[压线]") for p in _align_problems(pressed, panel, S)):
        raise AssertionError("标题压面板边框必须报错")
    bad = {"status": "error", "msg": "获取失败"}
    p, _ = _check_one({"status": "ok", "cat": "近战", "disposition": 1.2,
                       "combos": [], "notes": [],
                       "tables": {"pos": {"left": [], "right": []},
                                  "fus": {"left": [], "right": []},
                                  "neg": {"left": [], "right": []}}})
    if not p:
        raise AssertionError("缺结构必须报错")
    print("selftest PASS: 溢出/重叠/间距/结构 + 对齐/节奏/压线 反例全部被拦住")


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
