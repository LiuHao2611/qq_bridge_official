# -*- coding: utf-8 -*-
"""词条范围裸口令命令路由回归测试（2026-12-11）。

背景：用户反馈「洗卡推荐口令怎么没回复，还有词条范围」。日志实证两条口令
当天一条都没落地（入站全是 wk 命令），但顺带查出真 bug：「词条范围」三个
别名都在 NATURAL_CMDS 词表、却不在 ZERO_ARG_OK 零参数白名单，裸发时
``_match_natural`` 返回 None → ``_handle`` 静默 return（同「信条」旧坑）；
且专属卡分支不查参数就走 render，裸发会渲染 status=error 的 error 卡。

守的是用户看得见的行为：
  * 裸发「词条范围 / 紫卡词条范围 / riven词条范围」→ 给文字用法提示（不静默、
    不渲染 error 卡）；
  * 带武器名「词条范围 战争之剑」→ 走 riven_stat_range 模板出真卡；
  * 「wf 词条范围 托里德」内嵌写法照旧出图；
  * 洗卡推荐裸发仍给用法提示、带武器名仍出卡（不被本次改动误伤）。

不依赖网络：mock pic.render / media.send_pic，词条范围出卡函数内部 range_data
是纯本地计算（DE 官方快照），无需触网。
"""
from __future__ import annotations

import asyncio
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from src.plugins.qq_bridge import game_tools as gt  # noqa: E402


class _FakeBot:
    def __init__(self):
        self.sent = []

    async def send(self, event, msg=None, **kw):
        self.sent.append(msg)
        return {"message_id": 1}


class _Seg:
    def __init__(self, t, d):
        self.type, self.data = t, d


def _make_event(text: str) -> SimpleNamespace:
    segs = [_Seg("text", {"text": text})]
    return SimpleNamespace(
        message_type="group", group_id=123, user_id=456, channel="napcat",
        original_message=segs, message=segs,
        get_matcher=lambda: SimpleNamespace(stop_propagation=lambda: None),
    )


async def _run(text: str):
    """返回 (render 是否被调用, send_pic 是否被调用,  bot 回复文本列表)。"""
    bot = _FakeBot()
    with patch("src.plugins.qq_bridge.pic.render",
               new=AsyncMock(return_value="tmp/_route_test.png")) as rnd, \
         patch("src.plugins.qq_bridge.media.send_pic", new=AsyncMock()) as sp:
        await gt._handle(bot, _make_event(text))
        return rnd.called, sp.called, bot.sent


BARE = ("词条范围", "紫卡词条范围", "riven词条范围")
USAGE_HINT = "紫卡词条范围需出图"


@pytest.mark.parametrize("cmd", BARE)
def test_bare_stat_range_gives_usage_not_silent(cmd):
    """回归护栏：三个别名裸发必须有文字提示，绝不静默、绝不渲染 error 卡。"""
    rendered, sent_pic, replies = asyncio.run(_run(cmd))
    assert not rendered, "裸口令不应渲染 error 卡"
    assert not sent_pic
    assert replies and any(USAGE_HINT in r for r in replies), "裸口令必须给用法提示"


@pytest.mark.parametrize("cmd", BARE)
def test_three_aliases_in_zero_arg_whitelist(cmd):
    """词表别名必须同步进 ZERO_ARG_OK，否则裸发会被 _match_natural 吞掉。"""
    assert cmd in gt.ZERO_ARG_OK
    assert cmd in gt.NATURAL_CMDS


@pytest.mark.parametrize("cmd", BARE)
def test_bare_stat_range_matches_command(cmd):
    assert gt._match_natural(cmd) == (cmd, "")


def test_stat_range_with_weapon_renders_card():
    """带武器名必须走 riven_stat_range 出真卡（不是文字提示）。"""
    rendered, sent_pic, replies = asyncio.run(_run("词条范围 战争之剑"))
    assert rendered and sent_pic, "带武器名应出图"
    assert not replies


def test_stat_range_combo_suffix_renders_card():
    rendered, sent_pic, _ = asyncio.run(_run("紫卡词条范围 沙皇 2+"))
    assert rendered and sent_pic


def test_wf_embedded_stat_range_renders_card():
    """wf 内嵌写法 wf 词条范围 <武器> 照旧出图。"""
    rendered, sent_pic, _ = asyncio.run(_run("wf 词条范围 托里德"))
    assert rendered and sent_pic


def test_wash_recommend_bare_still_usage():
    """洗卡推荐裸发仍给用法提示（本次改动不误伤）。"""
    _, _, replies = asyncio.run(_run("洗卡推荐"))
    assert replies and "词条推荐用法" in replies[0]


def test_wash_recommend_with_weapon_renders():
    """洗卡推荐带武器名仍出卡（本地 DPS 快照 + WFM mock 由模块内 hedge 处理）。"""
    rendered, sent_pic, _ = asyncio.run(_run("洗卡推荐 绝路"))
    assert rendered and sent_pic
