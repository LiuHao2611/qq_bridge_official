# -*- coding: utf-8 -*-
"""tests/test_junk_price.py —— 金银铜垃圾查询回归（2026-12-12）

线上现象（qq_bridge.log 17:40:39 / 17:41:04）：

    gt_msg   text=wm 垃圾
    gt_match cmd=wm arg=垃圾
    gt_dispatch cmd=wm rlen=94          ← 回的是「换个写法再试：wm 腐蚀投射…」
    pic_render template=guide           ← 还渲染成图，玩家看到一张写着"查不到"的图

根因：``wm`` 分支把「垃圾」当 WFM 物品名丢给 ``market_text``，WFM 没有这个物品。
分档查询一直在 ``warframe.junk_text()``，只是没人路由过去。

锁两点：
  1. ``parse_junk_kind`` 认得「垃圾 / 银垃圾 / 金垃圾 / 铜垃圾」，且不误吃普通物品名；
  2. ``wm <垃圾词>`` 走分档表，输出里带该档标题，不再出现「换个写法再试」。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from src.plugins.qq_bridge.game_tools import warframe, dispatch  # noqa: E402


@pytest.mark.parametrize("text,expect", [
    ("垃圾", ""),
    ("银垃圾", "银"),
    ("金垃圾", "金"),
    ("铜垃圾", "铜"),
    ("prime垃圾", ""),
    (" 垃圾 ", ""),
])
def test_parse_junk_kind(text, expect):
    assert warframe.parse_junk_kind(text) == expect


@pytest.mark.parametrize("text", ["腐蚀投射", "充沛", "绝路 Prime", "", None])
def test_parse_junk_kind_rejects_normal_items(text):
    assert warframe.parse_junk_kind(text) is None


def test_junk_text_all_buckets():
    out = asyncio.run(warframe.junk_text())
    assert "金垃圾" in out and "银垃圾" in out and "铜垃圾" in out
    assert "杜卡德" in out
    # 旧文案「市场被风控，价格请发 #价格」是过时废话，必须清掉
    assert "风控" not in out


def test_junk_text_single_bucket():
    out = asyncio.run(warframe.junk_text("银"))
    assert "银垃圾" in out
    assert "金垃圾" not in out and "铜垃圾" not in out


@pytest.mark.parametrize("cmd", [("wm", "垃圾"), ("wm", "银垃圾"), ("wm", "金垃圾")])
def test_wm_routes_to_junk(cmd):
    out = asyncio.run(dispatch(cmd[0], cmd[1], "test"))
    assert "杜卡德" in out, out
    assert "换个写法再试" not in out, out


def test_price_prefix_also_routes():
    """「价格 垃圾」同一条路（用户也可能不写 wm）。"""
    out = asyncio.run(dispatch("价格", "垃圾", "test"))
    assert "杜卡德" in out, out
