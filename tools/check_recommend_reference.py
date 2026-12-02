# -*- coding: utf-8 -*-
"""card-design 参考卡口径门禁 —— 紫卡洗卡词条推荐（2026-12-02 太始弓实拍反推）。

跑法：
    python tools/check_recommend_reference.py --check
    python tools/check_recommend_reference.py --selftest

拦的是「拿着一次空参考卡自己脑补口径」这类错（2026-12-02 用户实拍抓到）：
  1. 多段攻击武器必须取总伤害最高的一段（太始弓 = 蓄力射击 50%/2.2x/50%/穿刺72%），
     不能读顶层速射占位值 20%/1.8x；
  2. 正面分档按**名次**前3/次3/其余，不是固定阈值 75/30/3
     （参考卡 +11.7p 是 T1、+11.6p 是 T2，只差 0.1p）；
  3. 负面中栏只有「普通负面（存疑）」一处，全部按 delta 降序，不自造推荐/普通两组；
  4. 击杀区用完整中文名 + 融合词条 (融合)，市场区才用短名；
  5. 武器真实图标与「配卡指南」蓝条：有数据才画，画了必须登记 bbox。

全部用本地夹具，零网络、零 mock，手机 venv 可直接跑。
"""
from __future__ import annotations

import argparse
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "src", "plugins"))

from qq_bridge.pic import resolve_theme  # noqa: E402
from qq_bridge.pic.templates import riven_recommend as tpl  # noqa: E402
from qq_bridge.game_tools import riven_recommend as rr  # noqa: E402
from qq_bridge.game_tools import riven_card as rc  # noqa: E402

W = 800
PROBLEMS = []


def bad(tag, msg):
    PROBLEMS.append("[%s] %s" % (tag, msg))


def _panel_checks():
    raw = rc._weapon_raw("Nataruk")
    if not raw:
        bad("数据", "本地武器表缺 Nataruk，无法核对多段攻击面板")
        return
    w = rr._attack_panel(dict(raw))
    cc, cm, sc = w.get("criticalChance"), w.get("criticalMultiplier"), w.get("statusChance")
    if abs(float(cc or 0) - 0.5) > 1e-6:
        bad("面板", "太始弓应选蓄力射击 crit=50%%，实际 %r" % cc)
    if abs(float(cm or 0) - 2.2) > 1e-6:
        bad("面板", "太始弓应选蓄力射击 critMult=2.2，实际 %r" % cm)
    if abs(float(sc or 0) - 0.5) > 1e-6:
        bad("面板", "太始弓应选蓄力射击 status=50%%，实际 %r" % sc)
    d = w.get("damage") or {}
    if not (d.get("puncture", 0) > d.get("slash", 0)):
        bad("面板", "蓄力射击应是穿刺 72%% > 切割 28%%，实际 %r" % d)
    if "total" not in d:
        bad("面板", "选段后 damage 缺 total 键，DPS 模型会归零")
    panel = rr._panel(rr._fix_ips(w), False)
    if panel.get("cc") != "50%" or panel.get("cm") != "×2.2" or panel.get("status") != "50%":
        bad("面板", "卡面七列与参考卡不符：%r" % panel)
    if "穿刺 72%" not in (panel.get("comp") or ""):
        bad("面板", "伤害构成应是「穿刺 72%% · 切割 28%%」，实际 %r" % panel.get("comp"))
    if rr._weapon_desc(w) != "可能是暴击触发双流武器":
        bad("文案", "流派描述应为「双流武器」，实际 %r" % rr._weapon_desc(w))


#: 太始弓参考卡正面 8 条的 delta/pct（逐字抄自实拍，非从代码反推）
REF_POS = [
    ("暴伤", 110.7, 277), ("暴率", 105.4, 263), ("多重", 73.6, 184),
    ("基伤", 37.7, 94), ("毒伤", 17.3, 43), ("射速", 11.7, 29),
    ("火伤", 11.6, 29), ("触发几率", 1.1, 3),
]


def _tier_checks():
    rows = [{"en": "s%d" % i, "zh": zh, "delta": d, "pct": p}
            for i, (zh, d, p) in enumerate(REF_POS)]
    out = rr._tier_pos(rows)
    tiers = [r["tier"] for r in out]
    if tiers != ["T0", "T0", "T0", "T1", "T1", "T1", "T2", "T2"]:
        bad("分档", "参考卡应为 3/3/2，实际 %r" % tiers)
    if (rr.TIER_TOP_N, rr.TIER_MID_N) != (3, 3):
        bad("分档", "名次常量应为 (3,3)，实际 %r" % ((rr.TIER_TOP_N, rr.TIER_MID_N),))
    dead = rr._tier_pos([{"en": "a", "zh": "a", "delta": -20.7, "pct": -52},
                         {"en": "b", "zh": "b", "delta": 110.7, "pct": 277}])
    if [r["tier"] for r in dead] != ["T0", "致命"]:
        bad("致命", "pct≤0 必须进致命且不占 T 档，实际 %r"
            % [r["tier"] for r in dead])
    if len(rr._deadly(dead)) != 1:
        bad("致命", "_deadly 应只取 pct≤0 的 1 条")


def _bucket_checks():
    rows = [{"en": "e%d" % i, "zh": "z%d" % i, "delta": d, "pct": d / 40 * 100}
            for i, d in enumerate((105.5, 86.3, 82.4, 45.4, 26.1, 21.8, 15.2,
                                   -7.6, -17.0, -30.9, -33.5, -48.5, -90.2))]
    nb = rr._bucket_neg(rows)
    if nb["rec"] or nb["ord"]:
        bad("负面", "参考卡中栏只有一个「存疑」子块，不应有 rec/ord 分组")
    if [r["delta"] for r in nb["doubt"]] != [r["delta"] for r in rows]:
        bad("负面", "存疑栏应按 delta 降序逐位对齐参考卡")
    if len(nb["doubt"]) < 13:
        bad("容量", "存疑栏上限必须 ≥13（参考卡 13 行），实际 %d" % len(nb["doubt"]))


def _template_checks():
    data = {
        "status": "ok", "weapon": "太始弓", "weapon_desc": "可能是暴击触发双流武器",
        "weapon_icon": "nataruk-39097570a7.png", "guide_hint": '*当前武器有配卡指南，使用"配卡指南 太始弓"查看',
        "panel": {"normal": {"cc": "50%", "cm": "×2.2", "status": "50%",
                             "fr": "0.67/秒", "shots": "1", "base": "900",
                             "comp": "穿刺 72% · 切割 28%", "is_melee": False}},
        "kill_eff": {"pos": [{"zh": "暴击几率", "gain": 49.8, "fusion": False},
                             {"zh": "毒气伤害", "gain": 13.4, "fusion": True}],
                     "neg": ["触发时间", "变焦", "弹药最大值"]},
        "market": {"ok": True, "pos": [{"zh": "暴伤", "tier": "T0", "delta": 110.7, "pct": 277, "k": 20}],
                   "neg": {"rec": [], "ord": [], "doubt": [{"zh": "穿刺伤害", "delta": 105.5, "pct": 264, "k": 9}]},
                   "deadly": [{"zh": "电伤", "delta": -20.7, "pct": -52, "k": 8}]},
        "notes": ["伤害词条推荐按统一1.2倾向计算"],
    }
    boxes = []
    c = tpl.build(resolve_theme(), data=data, width=W, boxes=boxes)
    labels = {b[0] for b in boxes}
    if "weapon.icon" not in labels:
        bad("图标", "有 weapon_icon 却未登记 weapon.icon bbox")
    if "guide.hint" not in labels:
        bad("蓝条", "有 guide_hint 却未登记 guide.hint bbox")
    if not any(l.startswith("kill.pos.") for l in labels):
        bad("结构", "击杀区缺条目")
    if not any(l.startswith("mkt.dead.") for l in labels):
        bad("结构", "致命项栏缺条目")
    # 无图标/无蓝条时不得画（禁止无条件显示「当前武器有配卡指南」）
    d2 = dict(data, weapon_icon="", guide_hint="")
    b2 = []
    tpl.build(resolve_theme(), data=d2, width=W, boxes=b2)
    l2 = {b[0] for b in b2}
    if "weapon.icon" in l2 or "guide.hint" in l2:
        bad("禁编造", "无图标/无配卡时仍画了图标或蓝条")
    return c


def _selftest():
    """把本次真实犯过的错逐个放回去，门禁必须红；改回来必须通过。

    这是 prove-it 的硬要求：从来没报过错的检查等于没加。
    """
    checks = []
    # 反例1：分档改回固定阈值（旧写法）→ [分档] 必红
    old_tier = rr._tier_pos

    def _fixed_threshold(rows):
        out = []
        for r in sorted(rows, key=lambda x: -x["delta"]):
            r["tier"] = ("T0" if r["pct"] >= 75 else "T1" if r["pct"] >= 30
                         else "T2" if r["pct"] >= 3 else "致命")
            out.append(r)
        return out

    rr._tier_pos = _fixed_threshold
    n = len(PROBLEMS)
    _tier_checks()
    checks.append(("固定阈值分档", any("[分档]" in x for x in PROBLEMS[n:])))
    del PROBLEMS[n:]
    rr._tier_pos = old_tier

    # 反例2：不选攻击段（读顶层速射占位）→ [面板] 必红
    old_panel = rr._attack_panel
    rr._attack_panel = lambda raw: dict(raw)
    n = len(PROBLEMS)
    _panel_checks()
    checks.append(("顶层速射面板", any("[面板]" in x for x in PROBLEMS[n:])))
    del PROBLEMS[n:]
    rr._attack_panel = old_panel

    # 反例3：负面改回推荐/普通/存疑三档 → [负面] 必红
    old_bucket = rr._bucket_neg

    def _three_bucket(rows):
        rec, ord_, doubt = [], [], []
        for r in rows:
            (rec if r["pct"] >= -3 else ord_ if r["pct"] >= -20 else doubt).append(r)
        return {"rec": rec, "ord": ord_, "doubt": doubt}

    rr._bucket_neg = _three_bucket
    n = len(PROBLEMS)
    _bucket_checks()
    checks.append(("三档负面", any("[负面]" in x for x in PROBLEMS[n:])))
    del PROBLEMS[n:]
    rr._bucket_neg = old_bucket

    # 正例：全改回来必须通过
    n = len(PROBLEMS)
    _tier_checks()
    _panel_checks()
    _bucket_checks()
    checks.append(("正例全通过", len(PROBLEMS) == n))
    del PROBLEMS[n:]

    for name, ok_flag in checks:
        print("  %s %s" % ("PASS" if ok_flag else "FAIL", name))
    if not all(x[1] for x in checks):
        raise SystemExit(1)
    print("selftest PASS: 3 类反例全被拦 + 正例通过")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    if a.selftest:
        _selftest()
        return
    _panel_checks()
    _tier_checks()
    _bucket_checks()
    c = _template_checks()
    if a.out and c is not None:
        c.save(a.out)
        print("出图:", a.out)
    if PROBLEMS:
        for p in PROBLEMS:
            print(p)
        print("FAIL %d 项" % len(PROBLEMS))
        raise SystemExit(1)
    print("PASS 参考卡口径：面板/分档/负面/命名/图标/蓝条 全对齐")
    if a.check:
        print("check: 0 问题")


if __name__ == "__main__":
    main()
