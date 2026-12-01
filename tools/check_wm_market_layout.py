# -*- coding: utf-8 -*-
"""card-design 门禁 —— WFM 紫卡市场卡 ``wm_market``。

跑法：
    python tools/check_wm_market_layout.py --check --out tmp/wm.png
    python tools/check_wm_market_layout.py --selftest

四道闸：
  1. 版式：``build(boxes=...)`` 登记真实 bbox，查溢出 / 重叠 / 同行间距。
  2. 结构：标题 / 副标题 / 4 条拍卖（名称·胶囊·时间·词条·一口价·卖家·起拍最高）
           / 3 条脚注 / 分页提示 / PC 页脚，一个不能少。
  3. 口径：价格必须带数字，时间必须带「上架」，不得出现编造占位。
  4. 反例自测：溢出 / 重叠 / 间距 1px / 缺结构，门禁必须报错。
"""
from __future__ import annotations

import argparse
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "src", "plugins"))

from qq_bridge.pic import resolve_theme  # noqa: E402
from qq_bridge.pic.templates import wm_market as _wm  # noqa: E402

W = 800
MIN_GAP = 2
FORBIDDEN = ("暂无数据", "模拟数据", "估算 +", "undefined", "None")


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
                problems.append("[重叠] %s <-> %s: %s vs %s"
                                % (la, lb, (ax0, ay0, ax1, ay1),
                                   (bx_0, by_0, bx_1, by_1)))
            elif ay0 < by_1 and by_0 < ay1:
                gap = bx_0 - ax1 if ax0 <= bx_0 else ax0 - bx_1
                if 0 <= gap < min_gap:
                    problems.append("[间距] %s <-> %s 水平间距 %dpx < %dpx"
                                    % (la, lb, gap, min_gap))
    return problems


def _attr(zh, roll, rng="", tier="mid", positive=True):
    return {"zh": zh, "roll": roll, "range": rng, "tier": tier,
            "positive": positive}


def _row(i):
    return {
        "name": ["manti-carican", "visi-critasco", "acri-saticron", "crita-satitis"][i],
        "rank": "%d级" % (8 - i * 2),
        "mastery": "%d段" % (8 + i * 2),
        "rerolls": "%d洗" % (i * 17),
        "polarity": ["△槽", "-槽", "+槽", "◇槽"][i],
        "tendency": "多倾向" if i in (1, 2) else "",
        "attrs": [
            _attr("冰伤", "+11.1%", "(低1.3%~高3.0%)"),
            _attr("冲击", "+14.2%", "(低1.2-5.3%)", "low"),
            _attr("基伤", "+28.4%", "(高3.5-8.0%)", "high"),
            _attr("I系伤害", "×0.96", "(低7.2-11.1%)", "low", False),
        ],
        "buyout": ["25", "20", "16", "15"][i],
        "seller": ["NaMi906", "Lir-Waire", "ViNTAGE-_-DEALER", "qiutianchi"][i],
        "start": ["25", "20", "16", "15"][i],
        "top": "暂无",
        "age": ["21小时前上架", "1天前上架", "9小时前上架", "8小时前上架"][i],
    }


def _data(rows=4, notes=3, bad=False):
    rr = [_row(i) for i in range(rows)]
    if bad:
        # 模板每页最多 6 条词条（3 行×2 列）；注入 8 条必被结构闸拦下，
        # 不能靠 fit() 截断蒙混过关。
        rr[0]["attrs"] = [_attr("词条%d" % k, "+1.0%") for k in range(8)]
    return {
        "status": "ok", "weapon": "Sicarus", "query": "暗杀者紫卡",
        "page": 1, "total_pages": 25, "n_total": 100,
        "cached_at": "2026-11-30 18:33:26",
        "notes": [
            "数据缓存时间：2026-11-30 18:33:26，卖家在线状态为采集时状态。",
            "历史挂牌仅供参考，价格和库存可能已变化。",
            "提示：Warframe Market 本次返回已达到接口上限；后续筛选、在线排序与页数仅基于这 100 条，结果可能不完整。",
        ][:notes],
        "rows": rr,
    }


def _pill_problems(boxes, pills, min_pad=3):
    """每枚胶囊里的文字必须**完整落在胶囊内**且四边留白 ≥``min_pad``。

    这是 ``check_boxes`` 拦不住的一类肉眼问题：文字 bbox 与胶囊有交集但
    「戳出上/下边框」时，溢出闸只比对卡片安全区，不会报错；``重叠`` 闸又因为
    胶囊矩形没登记而看不见。旧写法把基线放在 ``y+1``、胶囊在 ``y-5..y+18``，
    字号 9.6 的字顶落在 ``y-4`` ⇒ 中文被胶囊上边框横穿（2026-12-01 用户截图指出）。
    """
    problems = []
    by = {b[0]: b for b in boxes}
    for lab, x0, y0, x1, y1 in pills:
        txt = by.get(lab[:-len(".rect")])
        if not txt:
            problems.append("[胶囊] 缺文字标签 %s" % lab)
            continue
        if not (x0 <= txt[1] and txt[3] <= x1):
            problems.append("[胶囊] %s 文字横向穿出胶囊：文字 %d..%d / 胶囊 %d..%d"
                            % (lab, txt[1], txt[3], x0, x1))
        elif not (y0 <= txt[2] and txt[4] <= y1):
            problems.append("[胶囊] %s 文字纵向穿出胶囊：文字 %d..%d / 胶囊 %d..%d"
                            % (lab, txt[2], txt[4], y0, y1))
        else:
            pad = min(txt[1] - x0, x1 - txt[3], txt[2] - y0, y1 - txt[4])
            if pad < min_pad:
                problems.append("[胶囊] %s 文字距胶囊边仅 %dpx（<%d）"
                                % (lab, pad, min_pad))
    return problems


def _check_one(data, name="", strict=True):
    boxes, pills = [], []
    c = _wm.build(resolve_theme(), data=data, width=W, boxes=boxes, pills=pills)
    problems = check_boxes((0, 0, W, c.img.height), boxes)
    problems += _pill_problems(boxes, pills)
    labels = [b[0] for b in boxes]
    if strict and data.get("status") == "ok":
        need = ["hdr.title", "sub.title", "page.hint", "foot.pc", "foot.brand"]
        for i, row in enumerate(data.get("rows") or []):
            need += ["r%d.name" % i, "r%d.chip" % i, "r%d.age" % i,
                     "r%d.price.tag" % i, "r%d.price.val" % i,
                     "r%d.seller" % i, "r%d.bid" % i]
            for k in range(len(row.get("attrs") or [])):
                need += ["r%d.a%d.zh" % (i, k), "r%d.a%d.roll" % (i, k)]
        # 参考卡脚注固定 3 条；缺一条也算结构缺失
        for j in range(3):
            need.append("note.%d.0" % j)
        for k in need:
            if k not in labels:
                problems.append("[结构] 缺标签 %s" % k)
        # 每行的 3 枚胶囊都必须走 pill() 登记矩形，否则「文字穿胶囊」闸形同虚设
        pill_labels = [p[0] for p in pills]
        for i in range(len(data.get("rows") or [])):
            for suf in ("chip", "age", "price.tag"):
                rl = "r%d.%s.rect" % (i, suf)
                if rl not in pill_labels:
                    problems.append("[结构] 缺胶囊矩形 %s" % rl)
        for i, row in enumerate(data.get("rows") or []):
            if not str(row.get("buyout") or "")[:1].isdigit():
                problems.append("[口径] 第%d条一口价无数字" % (i + 1))
            if "上架" not in (row.get("age") or ""):
                problems.append("[口径] 第%d条缺上架时间" % (i + 1))
        text = " ".join(str(v) for v in data.values() if not isinstance(v, list))
        for f in FORBIDDEN:
            if f in text:
                problems.append("[口径] 出现编造/占位文案 %s" % f)
    return problems, c


def _selftest():
    p, _ = _check_one(_data())
    if p:
        raise AssertionError("完整样本应通过：%s" % p[:3])
    p, _ = _check_one(_data(bad=True))
    if not p:
        raise AssertionError("注入超长名称/卖家后门禁必须报错")
    fake = (0, 0, W, 100)
    if not check_boxes(fake, [("x", 10, 10, 30, 30), ("y", 20, 20, 40, 40)]):
        raise AssertionError("重叠必须报错")
    if not check_boxes(fake, [("x", 10, 10, 30, 30), ("y", 31, 10, 50, 30)]):
        raise AssertionError("1px 间距必须报错")
    if not check_boxes(fake, [("x", -3, 10, 30, 30)]):
        raise AssertionError("溢出必须报错")
    # 胶囊闸正例 + 两类反例（穿出上边框 / 贴边不足 3px）
    ok = [("r0.chip", 100, 20, 200, 35), ("r0.chip.rect", 90, 12, 210, 43)]
    if _pill_problems(ok, [ok[1]]):
        raise AssertionError("胶囊正例应通过：%s" % _pill_problems(ok, [ok[1]]))
    poke = [("r0.chip", 100, 6, 200, 35), ("r0.chip.rect", 90, 12, 210, 43)]
    if not _pill_problems(poke, [poke[1]]):
        raise AssertionError("文字穿出胶囊上边框必须报错")
    tight = [("r0.chip", 91, 13, 209, 42), ("r0.chip.rect", 90, 12, 210, 43)]
    if not _pill_problems(tight, [tight[1]]):
        raise AssertionError("文字贴胶囊边必须报错")
    p, _ = _check_one(_data(notes=0))
    if not p:
        raise AssertionError("缺脚注必须报错")
    print("selftest PASS: 溢出/重叠/间距/结构 + 胶囊穿框/贴边 反例全部被拦住")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    if a.selftest:
        _selftest()
        return
    no_band = _data()
    for row in no_band["rows"]:
        for at in row["attrs"]:
            at["range"] = ""
    cases = [("默认4条", _data()), ("2条", _data(rows=2)),
             ("无分位带", no_band), ("末页", {**_data(), "page": 25}),
             ("错误态", {"status": "error", "msg": "WFM 拍卖获取失败：测试"})]
    bad = 0
    for name, data in cases:
        problems, c = _check_one(data, name, strict=data.get("status") == "ok")
        if problems:
            bad += 1
            print("FAIL %s: %s" % (name, "\n  ".join(problems[:8])))
        else:
            print("PASS %s (%dx%d)" % (name, c.img.width, c.img.height))
            if a.out and name == "默认4条":
                c.save(a.out)
    if bad:
        raise SystemExit(1)
    if a.check:
        print("check_boxes: 溢出 0 / 重叠 0 / 间距 0")


if __name__ == "__main__":
    main()
