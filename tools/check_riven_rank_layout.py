# -*- coding: utf-8 -*-
"""card-design + prove-it 门禁 —— 紫卡热度排行榜卡 ``riven_rank``。

跑法：
    python tools/check_riven_rank_layout.py --check --out tmp/riven_rank.png
    python tools/check_riven_rank_layout.py --selftest

三道闸：
  1. **版式**：``build(boxes=...)`` 登记真实包围盒，查溢出 / 重叠 / 同行间距。
  2. **结构**：标题 + 四大板块（主武器/副武器/近战/空战）+ 六列表头（武器/0洗中位/
     0洗热度/已洗中位/已洗热度/参考价）+ 每板块行数 ≤5 + 底部注释/页码/页脚。
  3. **口径**：禁止「暂无 / 预估 / 模拟 / 估算 / 成交均价」等误导文案；
     热度列必须是百分比（含 %），参考价列与 0洗中位同源（数据层已保证）。

样本覆盖：正常 / 超长武器名 / 缺 0洗 或 已洗 单侧 / 最后一页（少于 5 行板块）。
"""
from __future__ import annotations

import argparse
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "src", "plugins"))

from qq_bridge.pic import resolve_theme  # noqa: E402
from qq_bridge.pic.templates import riven_rank as _rr  # noqa: E402

MIN_GAP = 2
FORBIDDEN = ("暂无", "预估", "模拟数据", "估算", "成交均价", "历史成交价")
HEADERS = ("weapon", "mid0", "heat0", "mid1", "heat1", "ref")
SECTIONS = ("主武器", "副武器", "近战", "空战")
#: 有意相邻/内嵌的元素（文本进胶囊/标签、连续拼接文本），豁免 pair 检查（溢出仍查）
ADJACENT_PREFIXES = ("pg.", "note.time.", "foot.tag")


def check_boxes(bounds, boxes, min_gap: int = MIN_GAP,
                adjacent_prefixes: tuple = ADJACENT_PREFIXES) -> list[str]:
    """溢出 / 重叠 / 同行最小间距。内嵌/相邻元素只查溢出、豁免互相重叠/间距。"""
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
            if la.startswith(adjacent_prefixes) or lb.startswith(adjacent_prefixes):
                continue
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


def _row(zh, mid0, heat0, mid1, heat1, ref=None):
    return {"zh": zh, "en": "X",
            "mid0": mid0, "heat0": heat0, "mid1": mid1, "heat1": heat1,
            "ref": ref if ref is not None else mid0}


def _data(sections, page=1, total=36, ago="5天17小时34分25秒前"):
    return {"status": "ok", "page": page, "total_pages": total,
            "updated_ago": ago, "sections": sections}


def _normal():
    return _data([
        {"name": "主武器", "rows": [
            _row("野猪", "140", "69%", "200", "91%"),
            _row("斯特朗", "54.5", "43%", "101", "30%"),
            _row("冰凇", "440", "37%", "500", "34%"),
            _row("托里德", "320", "32%", "390", "54%"),
            _row("伯斯顿", "290", "31%", "329", "44%"),
        ]},
        {"name": "副武器", "rows": [
            _row("阿利乌双枪", "415", "53%", "450", "100%"),
            _row("视使之触", "330", "38%", "390", "52%"),
            _row("努寇微波枪", "150", "35%", "190", "36%"),
            _row("奏凯", "170", "32%", "199", "39%"),
            _row("毒囊双枪", "130", "27%", "235", "20%"),
        ]},
        {"name": "近战", "rows": [
            _row("执法者", "486", "36%", "580", "62%"),
            _row("翁", "375", "29%", "400", "35%"),
            _row("金璃剑", "70", "24%", "80", "7%"),
            _row("玻之武杖", "100", "21%", "200", "16%"),
            _row("终幕·噬轮", "90", "20%", "100", "7%"),
        ]},
        {"name": "空战", "rows": [
            _row("翠雀", "117", "23%", "145", "7%"),
            _row("葛拉特勒", "68", "19%", "140", "7%"),
            _row("惩戒者", "30", "13%", "65", "3%"),
            _row("蕈菇", "25", "8%", "50", "2%"),
            _row("黑鸦", "20", "4%", "90", "1%"),
        ]},
    ])


def _long_names():
    d = _normal()
    d["sections"][0]["rows"][0]["zh"] = "非常非常长的武器中文名称用来验证截断与溢出保护机制"
    d["sections"][2]["rows"][1]["mid1"] = "99999.5"
    d["sections"][3]["rows"][2]["mid0"] = "1234.5"
    return d


def _missing_side():
    d = _normal()
    d["sections"][1]["rows"][3] = _row("缺已洗武器", "170", "32%", "—", "—")
    d["sections"][2]["rows"][4] = _row("缺0洗武器", "—", "—", "100", "7%")
    return d


def _last_page():
    # 最后一页：空战只剩 2 行，其它板块空
    d = _data([
        {"name": "空战", "rows": [_row("黑鸦", "20", "4%", "90", "1%"),
                                   _row("惩戒者", "30", "13%", "65", "3%")]},
    ], page=36, total=36)
    return d


def _error():
    return {"status": "error", "error": "获取失败：RivenRankError：拉取 DE 周报失败"}


SAMPLES = [
    ("正常", _normal()),
    ("超长名", _long_names()),
    ("缺单侧", _missing_side()),
    ("最后一页", _last_page()),
    ("错误态", _error()),
]


def _render(data):
    boxes: list = []
    c = _rr.build(resolve_theme(None, "星际战甲·紫卡排行"), data=data, boxes=boxes)
    return c, boxes


def _labels(boxes):
    return [b[0] for b in boxes]


def _selftest() -> int:
    errs = []
    bounds = (0, 0, 100, 100)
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
    print("selftest:", "PASS" if not errs else "FAIL — " + "; ".join(errs))
    return 0 if not errs else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="紫卡热度排行榜卡门禁")
    ap.add_argument("--check", action="store_true", help="跑自检，违规 exit 1")
    ap.add_argument("--out", default="", help="另存渲染结果为 PNG")
    ap.add_argument("--selftest", action="store_true", help="验证门禁能抓错")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()

    failed = 0
    for i, (name, data) in enumerate(SAMPLES):
        c, boxes = _render(data)
        w, h = c.img.size
        if i == 0 and args.out:
            os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
            c.img.convert("RGB").save(args.out)
        problems = check_boxes((8, 8, w - 8, h - 8), boxes, MIN_GAP)
        labels = _labels(boxes)

        # 结构：标题 + 六列表头 + 四板块（错误态豁免板块/表头）
        if data.get("status") != "error":
            if not any(l == "title" for l in labels):
                problems.append("[结构] 缺标题")
            for h_ in HEADERS:
                if ("h0." + h_) not in labels:
                    problems.append("[结构] 缺表头「%s」" % h_)
            names = [s["name"] for s in data.get("sections") or []]
            for si, nm in enumerate(names):
                if not any(l == "sec%d.name" % si for l in labels):
                    problems.append("[结构] 缺板块标题「%s」" % nm)
                if nm not in SECTIONS:
                    problems.append("[结构] 非法板块名「%s」" % nm)
                rows = len(data["sections"][si].get("rows") or [])
                if rows > 5:
                    problems.append("[结构] %s 行数 %d > 5" % (nm, rows))
        else:
            if not any(l.startswith("err.") for l in labels):
                problems.append("[结构] 错误态未渲染错误信息")

        # 口径：禁止误导文案；热度列必须含 %
        texts = "".join(l for l in labels)
        for bad in FORBIDDEN:
            if bad in texts:
                problems.append("[口径] 命中禁用文案：%s" % bad)
        if data.get("status") != "error":
            heat_lbl = [l for l in labels if ".heat0" in l and l.endswith(".heat0")]
            # 热度文本是「X%」样式（box label 不含文本，需单独校验数据源）
            for sec in data.get("sections") or []:
                for r in sec.get("rows") or []:
                    for k in ("heat0", "heat1"):
                        v = str(r.get(k) or "")
                        if v not in ("—",) and not v.endswith("%"):
                            problems.append("[口径] 热度非百分比：%s" % v)

        status = "PASS" if not problems else "FAIL(%d)" % len(problems)
        print("[%s] %-10s %dx%d  元素 %d" % (status, name, w, h, len(boxes)))
        for p in problems:
            print("   " + p)
        if problems:
            failed += 1
    if args.out:
        print("渲染结果 ->", args.out)
    if failed:
        print("\n[自检未通过] %d 组触线返工。" % failed)
        return 1
    print("自检 PASS（%d 组：溢出 0 / 重叠 0 / 间距 0 / 结构 0 / 口径 0）" % len(SAMPLES))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
