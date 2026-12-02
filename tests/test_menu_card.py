# -*- coding: utf-8 -*-
"""帮助菜单卡回归测试（2026-12-02 重做：双列网格 + 「菜单」出卡）。

守四类契约：
  * 双列网格 + 6 分区 + 28 项，分类正确（Warframe 不混进小游戏）；
  * 度量优先：每条 title/desc 在列宽内收敛，不溢出；
  * 「菜单」口令：game_tools handler 源码里有出卡分支且渲染走 render_sync("menu")；
  * 门禁 check_menu_card.py --check/--selftest 反例全拦。

离线，不联网、不 import nonebot 运行时。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"


def _t():
    from src.plugins.qq_bridge.pic import theme as tm
    from src.plugins.qq_bridge.pic.theme import NEON
    return tm.get(NEON)


def test_menu_double_column_sections():
    from src.plugins.qq_bridge.pic.templates import menu as M
    groups = M._group(M.GENERAL_ITEMS)
    assert [n for n, _ in groups] == ["AI 创作", "群聊小游戏", "二游攻略",
                                        "星际战甲", "任务与图库", "其它"]
    assert sum(len(items) for _, items in groups) >= 24


def test_menu_groupfun_first_and_warframe_separated():
    from src.plugins.qq_bridge.pic.templates import menu as M
    groups = dict(M._group(M.GENERAL_ITEMS))
    assert groups["群聊小游戏"][0][1] == "群玩菜单"
    warframe_titles = {"市价查询", "紫卡排行", "紫卡全面", "Wiki·翻译"}
    spy_titles = {it[1] for it in groups["群聊小游戏"]}
    assert not (warframe_titles & spy_titles), "Warframe 命令混入群聊小游戏组"
    assert warframe_titles <= {it[1] for it in groups["星际战甲"]}


def test_menu_text_fits_column():
    from src.plugins.qq_bridge.pic.templates import menu as M
    from src.plugins.qq_bridge.pic.canvas import Canvas
    t = _t()
    col_w = (800 - 24 * 4 - M.COL_GAP) // 2
    tw = col_w - M.ICON_G - M.ICON_TEXT_GAP
    for _, items in M._group(M.GENERAL_ITEMS):
        for it in items:
            if isinstance(it, dict):
                title_, desc = it.get("title", ""), it.get("desc", "")
            else:
                title_, desc = it[1], it[2] if len(it) > 2 else ""
            for s, fs, role in ((title_, t.fs(M.FS_TITLE), "bold"),
                                (desc, t.fs(M.FS_DESC), "regular")):
                for line in M._wrap(s, fs, role, tw, 1):
                    assert Canvas.text_width(line, fs, role) <= tw + 1


def test_menu_render_png_and_height_content_driven():
    from src.plugins.qq_bridge.pic.templates import menu as M
    t = _t()
    one = M.build(t, items=[("wand", "生图", "发一句话")])
    three_rows = M.build(t, items=[("wand", "生图", "发一句话")] * 6)
    assert one.to_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert three_rows.height - one.height == 2 * M.CELL_H
    # 全量菜单卡也能出图
    assert M.build(t).to_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_owner_menu_taller():
    from src.plugins.qq_bridge.pic.templates import menu as M
    t = _t()
    g = M.build(t, items=list(M.GENERAL_ITEMS), owner=False)
    o = M.build(t, items=list(M.GENERAL_ITEMS) + list(M.OWNER_ITEMS), owner=True)
    assert o.height > g.height


def test_parse_items_api():
    from src.plugins.qq_bridge.pic.templates import menu as M
    it = M.parse_items("wand|生图|发一句话;#任务与图库;clock|我的任务|查进度;bogus|坏图标|x")
    assert it and it[0]["icon"] == "wand"
    assert it[1] == {"section": "任务与图库"}
    assert it[-1]["icon"] == "circle"  # 非法图标回退
    assert M.parse_items("") is None


def test_menu_command_routes_to_card():
    """game_tools handler 里「菜单」走图片卡分支（render_sync + send_pic），非文本 HELP。"""
    src = (ROOT / "src/plugins/qq_bridge/game_tools/__init__.py").read_text(encoding="utf-8")
    assert 'cmd in ("菜单",)' in src, "缺「菜单」命令特判"
    assert 'render_sync, "menu"' in src, "菜单命令未渲染 menu 卡"
    assert '"gt_menu_card_sent"' in src
    # 降级路径仍在（出图失败回落文本 HELP）
    assert "gt_menu_card_failed" in src


def test_main_route_yields_menu_to_game_tools():
    """主流程裸「菜单」静默让位，避免 KEYWORD_GATE 关闭时双回包。"""
    src = (ROOT / "src/plugins/qq_bridge/__init__.py").read_text(encoding="utf-8")
    assert '_gf == "菜单"' in src


def test_gate_selftest():
    cp = subprocess.run([sys.executable, str(TOOLS / "check_menu_card.py"),
                         "--check", "--selftest"],
                        capture_output=True, text=True, timeout=60)
    assert cp.returncode == 0, cp.stdout + cp.stderr
