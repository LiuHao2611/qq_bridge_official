#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""帮助菜单卡片门禁（prove-it 风格，2026-12-02 重做后）。

用法：
    python tools/check_menu_card.py --check       # 真源码契约 + 渲染
    python tools/check_menu_card.py --selftest    # 反例注入，验证门禁会红

检查项（M1~M9）
---------------
M1  双列网格：build 源码用 COL_GAP / col_x 两列，不是单列 menu_row
M2  分区完整：GENERAL_ITEMS 含 6 个规定分区，且无重复
M3  分类正确：Warframe 命令在「星际战甲」组，不在「群聊小游戏」组
M4  群玩入口：群聊小游戏组首位是「群玩菜单」
M5  度量优先：_cell 用 Canvas.text_width / _wrap，禁裸 draw.text 手写坐标
M6  高度内容驱动：body_h 按行数累加，非写死
M7  间距 token：COL_GAP/ICON_TEXT_GAP/GROUP_GAP 均为 4 的倍数
M8  真实渲染：build 出 PNG，6 分区齐全、条目数 ≥ 24
M9  API 兼容：parse_items / DEFAULT_ITEMS / OWNER_ITEMS / DEFAULT_* 都在
M10 无角落贴纸：菜单是信息密集卡，禁 decor.corner（贴纸压页脚/末组，2026-12-02 实拍）
"""
from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MENU = os.path.join(ROOT, "src", "plugins", "qq_bridge", "pic", "templates", "menu.py")


def _read(p: str) -> str:
    with open(p, "r", encoding="utf-8") as f:
        return f.read()


EXPECT_SECTIONS = ("AI 创作", "群聊小游戏", "二游攻略", "星际战甲", "任务与图库", "其它")


def check_source(src: str) -> list[str]:
    p: list[str] = []
    # M1 双列
    if "COL_GAP" not in src or "col_x = [pad_in," not in src:
        p.append("M1: 缺双列网格（COL_GAP / col_x）")
    if "w.menu_row(" in src:
        p.append("M1: 仍在用旧单列 menu_row")
    # M2 分区
    for sec in EXPECT_SECTIONS:
        if '"section": "%s"' % sec not in src:
            p.append("M2: 缺分区 %s" % sec)
    secs = re.findall(r'\{"section":\s*"([^"]+)"\}', src)
    if len(secs) != len(set(secs)):
        p.append("M2: 分区重复")
    # M3 分类：Warframe 命令不在群聊小游戏组
    #   抓群聊小游戏段（从该 section 到下一个 section）
    seg = src[src.find('"section": "群聊小游戏"'):]
    nxt = seg.find('{"section":')
    gsection = seg[:nxt] if nxt > 0 else seg
    for bad in ("紫卡排行", "市价查询", "#价格", "#紫卡"):
        if bad in gsection:
            p.append("M3: Warframe 命令 %r 混入群聊小游戏组" % bad)
    # M4 群玩入口在群聊小游戏组首位
    first_item = re.search(r'\{"section": "群聊小游戏"\},\s*\("[^"]+",\s*"([^"]+)"', src)
    if not first_item or first_item.group(1) != "群玩菜单":
        p.append("M4: 群聊小游戏组首位不是「群玩菜单」")
    # M5 度量优先
    if "Canvas.text_width" not in src or "def _wrap" not in src:
        p.append("M5: 缺度量优先（Canvas.text_width / _wrap）")
    # M6 高度内容驱动
    if "body_h = sum(" not in src or "_rows(" not in src:
        p.append("M6: 高度非内容驱动")
    # M7 间距 token 4 的倍数
    for tok in ("COL_GAP", "ICON_TEXT_GAP", "GROUP_GAP"):
        m = re.search(r'^%s\s*=\s*(\d+)' % tok, src, re.M)
        if not m or int(m.group(1)) % 4 != 0:
            p.append("M7: %s 非 4 的倍数" % tok)
    # M9 API 兼容
    for api in ("def parse_items", "DEFAULT_ITEMS", "OWNER_ITEMS",
                "DEFAULT_TITLE", "DEFAULT_SUBTITLE", "DEFAULT_FOOTER"):
        if api not in src:
            p.append("M9: 缺 API %s" % api)
    # M10 无角落贴纸（贴纸压末组/页脚）
    code = "\n".join(l for l in src.splitlines() if not l.strip().startswith("#"))
    if "decor.corner(" in code:
        p.append("M10: 菜单卡禁 decor.corner（角落贴纸压末组/页脚）")
    return p


def check_render() -> list[str]:
    p: list[str] = []
    sys.path.insert(0, os.path.join(ROOT, "src", "plugins", "qq_bridge"))
    from pic.templates import menu as M  # noqa: E402
    from pic import theme as theme_mod  # noqa: E402
    from pic.theme import NEON  # noqa: E402
    t = theme_mod.get(NEON)
    groups = M._group(M.GENERAL_ITEMS)
    names = [name for name, _ in groups]
    if tuple(names) != EXPECT_SECTIONS:
        p.append("M8: 渲染分区不符：%s" % names)
    total = sum(len(items) for _, items in groups)
    if total < 24:
        p.append("M8: 条目数 %d < 24" % total)
    # 每行 cell 的 title/desc 必须能被 _wrap 在列宽内收敛（不溢出）
    width, pad, gap = 800, 24, M.COL_GAP
    pad_in = pad * 2
    col_w = (width - pad_in * 2 - gap) // 2
    tw = col_w - M.ICON_G - M.ICON_TEXT_GAP
    fs_t, fs_d = t.fs(M.FS_TITLE), t.fs(M.FS_DESC)
    from pic.canvas import Canvas  # noqa: E402
    for _, items in groups:
        for it in items:
            if isinstance(it, dict):
                title_, desc = it.get("title", ""), it.get("desc", "")
            else:
                seq = list(it) + ["", "", ""]
                title_, desc = seq[1], seq[2]
            for s, size, role in ((title_, fs_t, "bold"), (desc, fs_d, "regular")):
                for line in M._wrap(s, size, role, tw, 1):
                    if Canvas.text_width(line, size, role) > tw + 1:
                        p.append("M8: 文本溢出列宽：%r" % line)
    # 真实渲染
    c = M.build(t)
    b = c.to_bytes()
    if b[:8] != b"\x89PNG\r\n\x1a\n":
        p.append("M8: 渲染非 PNG")
    return p


def check_all(menu_path: str = MENU) -> list[str]:
    if not os.path.exists(menu_path):
        return ["M0: menu.py 不存在"]
    src = _read(menu_path)
    return check_source(src) + check_render()


def selftest() -> int:
    src = _read(MENU)
    real = check_source(src)
    if real:
        print("[selftest] FAIL 真源码应通过：%s" % real)
        return 1
    print("[selftest] 真源码基线：PASS")

    # 反例1：把群玩菜单从首位挪走 → M4 必红
    bad = src.replace(
        '{"section": "群聊小游戏"},\n    ("list", "群玩菜单", "骰子/猜拳/卧底/海龟汤等12种"),',
        '{"section": "群聊小游戏"},\n    ("circle", "猜数字", "1-100 猜大小"),')
    r1 = check_source(bad)
    if not any(x.startswith("M4") for x in r1):
        print("[selftest] FAIL 挪走群玩入口未被 M4 拦：%s" % r1)
        return 1
    print("[selftest] 反例「挪走群玩入口」：M4 已拦 ✓")

    # 反例2：把 Warframe 命令塞回群聊小游戏组 → M3 必红
    bad2 = src.replace(
        '("question", "答题", "二游知识问答"),',
        '("question", "答题", "二游知识问答"),\n    ("star", "紫卡排行", "#紫卡排行 热度榜"),')
    r2 = check_source(bad2)
    if not any(x.startswith("M3") for x in r2):
        print("[selftest] FAIL Warframe 混入未被 M3 拦：%s" % r2)
        return 1
    print("[selftest] 反例「Warframe 混入小游戏」：M3 已拦 ✓")

    # 反例3：把 decor.corner 加回 → M10 必红
    bad3 = src.replace("    return c\n", "    decor.corner(c, t)\n    return c\n", 1)
    r3 = check_source(bad3)
    if not any(x.startswith("M10") for x in r3):
        print("[selftest] FAIL 角落贴纸未被 M10 拦：%s" % r3)
        return 1
    print("[selftest] 反例「加回角落贴纸」：M10 已拦 ✓")
    print("[selftest] 全部反例已被拦，门禁有效 ✓")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if not (a.check or a.selftest):
        ap.print_help()
        return 2
    rc = 0
    if a.check:
        probs = check_all()
        if probs:
            print("⛔ 菜单卡门禁 FAIL（%d 项）：" % len(probs))
            for p in probs:
                print("  -", p)
            rc = 1
        else:
            print("✅ 菜单卡门禁 PASS：双列网格 / 6 分区齐全 / 分类正确 / 群玩醒目 / 度量优先 / 渲染正常")
    if a.selftest:
        rc |= selftest()
    return rc


if __name__ == "__main__":
    sys.exit(main())
