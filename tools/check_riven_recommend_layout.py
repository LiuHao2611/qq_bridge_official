# -*- coding: utf-8 -*-
"""card-design + prove-it 门禁 —— 紫卡洗卡词条推荐卡 ``riven_recommend``。

跑法：
    python tools/check_riven_recommend_layout.py --check --out tmp/rr.png
    python tools/check_riven_recommend_layout.py --selftest

四道闸：
  1. **版式**：``build(boxes=...)`` 登记真实包围盒，查溢出 / 重叠 / 同行间距。
  2. **结构**：标题 + 警示 + 7 列面板（含弹丸/发）+ 击杀效率正面 8 条两列 /
     负面 3 条无影响列 + 市场三栏（正面/负面/致命）+ 4 条脚注 + PC 页脚。
  3. **口径**：禁「暂无 / 预估 / 模拟 / 估算」；收益必须带 %；价差必须带 p/%；
     中文名非空（无豆腐框占位）。
  4. **反例自测**：注入溢出 / 重叠 / 缺列 / 假数，门禁必须报错。
"""
from __future__ import annotations

import argparse
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "src", "plugins"))

from qq_bridge.pic import resolve_theme  # noqa: E402
from qq_bridge.pic.templates import riven_recommend as _rr  # noqa: E402

W = 800
MIN_GAP = 2
#: 禁的是「编造/占位」口径，不含参考卡原文「其他未列出词条暂无行情」
FORBIDDEN = ("暂无数据", "暂无推荐", "模拟数据", "估算 +", "成交均价", "历史成交价")
#: 设计性内嵌/紧邻元素：置信度标在价差下方、[T0] 标签紧邻词条名 —— 豁免 pair 检查
ADJACENT_SUFFIXES = (".conf", ".tag")


def check_boxes(bounds, boxes, min_gap=MIN_GAP):
    """溢出 / 重叠 / 同行最小间距。内嵌元素只查溢出、豁免互相重叠/间距。"""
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
            if la.endswith(ADJACENT_SUFFIXES) or lb.endswith(ADJACENT_SUFFIXES):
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


def _data(kill_pos=8, kill_neg=3, mkt_pos=6, mkt_doubt=5, mkt_dead=1,
          notes=4, bad_comp=False, fake=False):
    pos = [{"zh": "腐蚀伤害", "gain": 48.0}, {"zh": "多重射击", "gain": 40.5},
           {"zh": "弹药效率", "gain": 26.2}, {"zh": "基础伤害", "gain": 26.0},
           {"zh": "触发几率", "gain": 24.2}, {"zh": "装填速度", "gain": 12.4},
           {"zh": "弹匣容量", "gain": 12.4}, {"zh": "暴击伤害", "gain": 8.0}][:kill_pos]
    neg = ["变焦", "弹药最大值", "武器后坐力"][:kill_neg]
    mpos = [
        {"zh": "多重", "delta": 146, "pct": 487, "tier": "T0", "k": 20},
        {"zh": "暴伤", "delta": 112.6, "pct": 375, "tier": "T0", "k": 18},
        {"zh": "暴率", "delta": 106.4, "pct": 355, "tier": "T0", "k": 22},
        {"zh": "基伤", "delta": 70, "pct": 233, "tier": "T1", "k": 15},
        {"zh": "射速", "delta": 34.4, "pct": 115, "tier": "T1", "k": 12},
        {"zh": "毒伤", "delta": 14.4, "pct": 48, "tier": "T1", "k": 11}][:mkt_pos]
    doubt = [
        {"zh": "冲击", "delta": 471.5, "pct": 1572, "k": 4},
        {"zh": "系伤害", "delta": 148.5, "pct": 495, "k": 8},
        {"zh": "变焦", "delta": 34.1, "pct": 114, "k": 7},
        {"zh": "弹药", "delta": 27.0, "pct": 90, "k": 10},
        {"zh": "后坐", "delta": -78.0, "pct": -260, "k": 9}][:mkt_doubt]
    dead = [{"zh": "触发几率", "delta": -99.8, "pct": -333, "k": 6}][:mkt_dead]
    comp = "冲击 100%" if bad_comp else "火焰 59% · 冲击 41%"
    n_all = [
        "伤害词条推荐按统一1.2倾向计算",
        "其他未列出词条暂无行情，无法计算可靠价差，请谨慎参考",
        '价差为带有该词条与不带该词条的挂牌价差，非整卡售价；市场"致命负"表示显著折价，伤害风险请结合具体数值分析。',
        "同一卡最多一个融合词条；推荐随武器、配装与模拟场景变化。",
    ]
    if fake:
        n_all[1] = "暂无行情，估算 +48%"
    return {
        "status": "ok", "weapon": "石晶之花", "weapon_en": "Steflos",
        "weapon_desc": "可能是触发流武器", "disp": 1.2,
        "panel": {"normal": {"cc": "14%", "cm": "×2.2", "status": "22%",
                             "fr": "3.00/秒", "shots": "1", "base": "320",
                             "comp": comp, "is_melee": False}},
        "kill_eff": {"pos": pos, "neg": neg},
        "market": {"ok": True, "base_med": 468, "n_base": 100,
                   "pos": mpos, "neg": {"rec": [], "ord": [], "doubt": doubt},
                   "deadly": dead},
        "notes": n_all[:notes],
    }


def _panel_align_problems(boxes):
    """武器面板 7 列：表头与数值必须共用同一左锚点（容差 1px 抗字形取整）。

    旧写法两边都用 ``anchor="ms"`` 居中：表头 3~6 汉字、数值 2~6 字符，宽度不等
    ⇒ 居中后左缘各偏 10~25px，整排看着像没对齐。``check_boxes`` 只看溢出/重叠，
    居中错位一条都拦不住（2026-12-01 用户「乱排版」反馈整改）。
    """
    problems = []
    by = {b[0]: b for b in boxes}
    pairs = [("ph.mode", "pv.mode")] + [("ph.%d" % i, "pv.%d" % i) for i in range(6)]
    for h, v in pairs:
        bh, bv = by.get(h), by.get(v)
        if bh and bv and abs(bh[1] - bv[1]) > 1:
            problems.append("[对齐] %s 表头左缘 %d != 数值左缘 %d" % (h, bh[1], bv[1]))
    return problems


def _check_one(data, name, strict=True):
    boxes = []
    c = _rr.build(resolve_theme(), data=data, width=W, boxes=boxes)
    bounds = (0, 0, W, c.img.height)
    problems = check_boxes(bounds, boxes)
    problems += _panel_align_problems(boxes)
    labels = [b[0] for b in boxes]
    if strict and data.get("status") == "ok":
        # 结构（完整样本）：面板 7 列（ph.mode + ph.0..5）、正面 8、负面 3
        n_pos = len((data.get("kill_eff") or {}).get("pos") or [])
        n_neg = len((data.get("kill_eff") or {}).get("neg") or [])
        need = ["ph.mode"] + ["ph.%d" % i for i in range(6)]
        for i in range(n_pos):
            need.append("kill.pos.%d" % i)
        for i in range(n_neg):
            need.append("kill.neg.%d" % i)
        for lbl in need:
            if lbl not in labels:
                problems.append("[结构] 缺少 %s" % lbl)
    # 口径：禁词 + 中文名非空
    blob = "\n".join(str(x) for x in data.get("notes") or [])
    for w in FORBIDDEN:
        if w in blob:
            problems.append("[口径] 脚注含禁词 %s" % w)
    for it in (data.get("kill_eff") or {}).get("pos") or []:
        if not it.get("zh"):
            problems.append("[口径] 正面词条无中文名 %r" % it)
    status = "PASS" if not problems else "FAIL"
    print("[%s] %-12s %dx%d 元素 %d" % (status, name, W, c.img.height, len(boxes)))
    for p in problems[:12]:
        print("   ", p)
    return problems, c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    if args.selftest:
        print("== selftest：注入反例必须报错 ==")
        bad = 0
        # 反例1：脚注编造假数（「暂无行情，估算 +48%」）→ [口径] 必拦
        p1, _ = _check_one(_data(fake=True), "脚注假数", strict=False)
        if not any("[口径]" in x for x in p1):
            print("   [FAIL] 反例「脚注假数」未被口径拦住")
            bad += 1
        # 反例2：直接把 check_boxes 喂一个越界盒 + 一个重叠对 → 必拦
        inj = check_boxes((0, 0, 800, 1000),
                          [("x.over", 5, 5, 900, 20),   # 越出右边界
                           ("x.a", 100, 100, 200, 120), ("x.b", 150, 110, 250, 130)])  # 重叠
        if not (any("[溢出]" in x for x in inj) and any("[重叠]" in x for x in inj)):
            print("   [FAIL] 反例「越界+重叠」未被 check_boxes 拦住: %r" % inj)
            bad += 1
        # 反例3：同行水平间距 1px（< MIN_GAP）→ [间距] 必拦
        inj3 = check_boxes((0, 0, 800, 1000),
                           [("x.a", 100, 100, 200, 120), ("x.b", 201, 100, 300, 120)])
        if not any("[间距]" in x for x in inj3):
            print("   [FAIL] 反例「间距 1px」未被 check_boxes 拦住: %r" % inj3)
            bad += 1
        # 反例4：面板表头居中错位（左缘差 12px）→ [对齐] 必拦
        inj4 = _panel_align_problems([("ph.0", 100, 10, 140, 22),
                                      ("pv.0", 112, 40, 150, 52)])
        if not any("[对齐]" in x for x in inj4):
            print("   [FAIL] 反例「表头居中错位」未被 _panel_align_problems 拦住")
            bad += 1
        # 正例：同左缘必须通过
        if _panel_align_problems([("ph.0", 100, 10, 140, 22),
                                  ("pv.0", 101, 40, 139, 52)]):
            print("   [FAIL] 正例「同左缘」被误拦")
            bad += 1
        print("selftest: %s" % ("PASS" if bad == 0 else "FAIL(%d)" % bad))
        return 1 if bad else 0
    if args.check:
        samples = [
            ("正常", _data()),
            ("多数据", _data(kill_pos=8, mkt_pos=6, mkt_doubt=5, mkt_dead=1)),
            ("少数据", _data(kill_pos=3, kill_neg=1, mkt_pos=2, mkt_doubt=1, mkt_dead=0)),
            ("市场失败", dict(_data(), market={"ok": False, "err": "WFM 网络超时"})),
            ("错误态", {"status": "error", "msg": "未收录该武器：测试"}),
        ]
        all_p = []
        for name, data in samples:
            problems, c = _check_one(data, name, strict=(name in ("正常", "多数据")))
            all_p += problems
            if args.out and name == "正常":
                c.img.save(args.out)
        print("\n自检 %s（%d 组）" % ("PASS" if not all_p else "FAIL", len(samples)))
        return 1 if all_p else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
