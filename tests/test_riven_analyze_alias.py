# -*- coding: utf-8 -*-
"""紫卡分析短别名「分析」回归测试（2026-12-06 用户「加一个分析适配，只发分析
两个字也能触发紫卡分析」）。

三条契约（改前全红、改后全绿，已用 git stash 回 HEAD 实测过）：
  1) 整条消息就是「分析」→ 与「紫卡分析」完全同一条预约链路（回「请直接发送
     紫卡截图」并登记预约），不是静默；
  2) 「分析 <武器>」→ 输出与「紫卡分析 <武器>」**逐字相同**（别名只做改写，
     派发/出卡链路一条都不另开）；
  3) 「分析一下这个」这类日常话**不能被吞**（HEAD 与改后都必须是 0 条回复）——
     所以「分析」刻意不进 NATURAL_CMDS（那张表按前缀匹配，会把整句吞成
     cmd=分析 arg=一下这个）。

为什么不用 mock 掉 _handle：这里测的就是「用户发一句话，机器人回什么」，
所以只假造 event / bot 两个外部边界，中间的分发、词库解析、文本生成全真跑。
"""
from __future__ import annotations

import asyncio
import types

import pytest

import src.plugins.qq_bridge.game_tools as gt


# ---------------------------------------------------------------------------
# 外部边界假体：只假 event / bot，绝不替掉被测逻辑
# ---------------------------------------------------------------------------
def _seg(kind: str, data: dict):
    return types.SimpleNamespace(type=kind, data=data)


class _Ev:
    """够 _plain_text / _extract_images / _extract_reply_id / event_scope 用。"""

    def __init__(self, text: str):
        self.original_message = [_seg("text", {"text": text})]
        self.message = self.original_message
        self.message_type = "group"
        self.group_id = 900001
        self.user_id = 900002
        self.message_id = 1


class _Bot:
    """只记录「回了什么」，不替掉任何渲染/派发逻辑。"""

    def __init__(self):
        self.sent: list = []

    async def send(self, event, message=None, **kw):
        self.sent.append(message if message is not None else kw)
        return {"message_id": len(self.sent)}


@pytest.fixture()
def no_ai(monkeypatch):
    """AI 陪聊必须处于关闭：否则裸词会被 AI 门禁放走，测不到别名本身。"""
    monkeypatch.setattr(gt.ai_mode_store, "is_on", lambda scope: False)


def _run(text: str) -> tuple[_Bot, _Ev]:
    bot, ev = _Bot(), _Ev(text)
    asyncio.run(gt._handle(bot, ev))
    return bot, ev


# ---------------------------------------------------------------------------
# 契约 1：整句「分析」= 紫卡分析预约
# ---------------------------------------------------------------------------
def test_bare_fenxi_goes_into_riven_wait(no_ai):
    bot, ev = _run("分析")
    assert len(bot.sent) == 1, "只发「分析」应回一条预约提示，实际：%r" % (bot.sent,)
    assert "紫卡截图" in str(bot.sent[0]), bot.sent[0]
    # 预约必须真的登记上 —— 否则用户下一张图不会被分析，这条就白回了
    assert gt._pop_riven_wait(ev), "「分析」没有登记紫卡截图预约"


def test_bare_ziqiaofenxi_still_goes_into_riven_wait(no_ai):
    """老口令不许被子串/别名改动带坏。"""
    bot, ev = _run("紫卡分析")
    assert len(bot.sent) == 1 and "紫卡截图" in str(bot.sent[0])
    assert gt._pop_riven_wait(ev), "「紫卡分析」没有登记预约（回归）"


# ---------------------------------------------------------------------------
# 契约 2：带武器时与标准口令逐字一致
# ---------------------------------------------------------------------------
def test_alias_with_weapon_equals_canonical(no_ai):
    alias, _ = _run("分析 rubico prime")
    canon, _ = _run("紫卡分析 rubico prime")
    assert len(alias.sent) == len(canon.sent) == 1, (alias.sent, canon.sent)
    assert str(alias.sent[0]) == str(canon.sent[0]), (
        "「分析 <武器>」与「紫卡分析 <武器>」输出必须同源同文\n"
        "  别名：%r\n  标准：%r" % (alias.sent[0], canon.sent[0])
    )
    assert "RUBICO" in str(alias.sent[0]).upper()


# ---------------------------------------------------------------------------
# 契约 3：日常话不被吞（别名只在「整句」和「能解析出武器」两种形态生效）
# ---------------------------------------------------------------------------
def test_chitchat_starting_with_fenxi_not_hijacked(no_ai):
    for t in ("分析一下这个", "分析得好", "分析下我的配卡"):
        bot, _ = _run(t)
        assert bot.sent == [], "「%s」被短别名误吞，回了：%r" % (t, bot.sent)


def test_is_game_command_knows_bare_fenxi(no_ai):
    """AI 陪聊开着的群里，裸词「分析」也要能进 game_tools（否则被大模型吃掉）。"""
    assert gt.is_game_command("分析") is True
    assert gt.is_game_command("紫卡分析") is True
    # 只认整句：带后缀的一律不算游戏指令，照旧进 AI 陪聊
    assert gt.is_game_command("分析一下这个") is False
    assert gt.is_game_command("分析得好") is False
