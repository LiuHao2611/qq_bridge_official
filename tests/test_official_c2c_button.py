# -*- coding: utf-8 -*-
"""官方通道「私聊按钮点击」门禁（2026-12-01 修「单聊按钮点了没反应」）。

背景：qq_interaction.handle_interaction 此前 ``is_group = chat_type==1 ...``
且 ``if not is_group: return``，把单聊（chat_type=2）按钮全部丢弃——玩家在私聊
点卡片按钮（如「赏金」「人物」）永远没反应。官方 1.7.2 事件模型里单聊按钮带
``user_openid``（InteractionCreateEvent.get_session_id → friend_{user_openid}），
可用 C2C ctx 走同一分发链路。

本门禁锁三件事：
  1. 私聊按钮（chat_type=2 + user_openid）不再被跳过，触发分发；
  2. 私聊 ctx = is_group False / user_key official:u:<user_openid> / group_key 空 /
     reply_ref.event_id 用于被动回复；
  3. 群按钮（chat_type=1）行为不变（回归）；chat_type=0/字段不全仍跳过。

结构契约反证：源码里删掉 is_c2c 判定 / 把跳过条件改回裸 is_group 必红。
运行：python -m pytest tests/test_official_c2c_button.py -v
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from src.plugins.qq_bridge.channel import OFFICIAL, get_channel
from src.plugins.qq_bridge.channel import official as official_mod
from src.plugins.qq_bridge.channel import qq_interaction as qi

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- 假事件
class FakeResolved:
    def __init__(self, button_data: str):
        self.button_data = button_data


class FakeData:
    def __init__(self, button_data: str):
        self.resolved = FakeResolved(button_data)


class FakeButtonEvent:
    """模拟官方 INTERACTION_CREATE（ButtonInteraction 字段）。"""

    def __init__(self, *, chat_type: int, button_data: str = "赏金",
                 group_openid: str = "", group_member_openid: str = "",
                 user_openid: str = "", event_id: str = "INTERACTION_CREATE:x1",
                 eid: str = "raw-evt-1"):
        self.chat_type = chat_type
        self.data = FakeData(button_data)
        self.group_openid = group_openid
        self.group_member_openid = group_member_openid
        self.user_openid = user_openid
        self.event_id = event_id
        self.id = eid


class FakeBot:
    self_id = "bot-1"

    async def put_interaction(self, interaction_id, code):
        return None


@pytest.fixture
def capture(monkeypatch):
    """patch 分发链路，捕获 (full_ctx, cmd)；斗破判定表强制为空走 game_tools 分支。

    本机未装 nonebot-adapter-qq，而 official_bridge 顶层 import 该适配器 →
    真实模块无法加载。handle_interaction 里是延迟 import，故在 sys.modules 里
    预置一个假的 official_bridge 模块（提供 dispatch_normalized），让延迟 import
    命中假模块，绕开真实依赖。生产环境装了适配器时走真模块，行为一致。
    """
    seen: dict = {}

    async def _fake_dispatch(bot, full_ctx, raw_event, text):
        seen["ctx"] = full_ctx
        seen["text"] = text
        seen["bot"] = bot

    fake_mod = ModuleType("src.plugins.qq_bridge.game_tools.official_bridge")

    class _OBState:
        def __init__(self, seg_type, data):
            self.type = seg_type
            self.data = data

    class _OBMessage(list):
        def get_plaintext(self):
            return "".join(str(s.data.get("text", "") or "")
                           for s in self if getattr(s, "type", "") == "text").strip()

    fake_mod._OBState = _OBState
    fake_mod._OBMessage = _OBMessage
    fake_mod.dispatch_normalized = _fake_dispatch
    monkeypatch.setitem(sys.modules,
                        "src.plugins.qq_bridge.game_tools.official_bridge", fake_mod)

    # 让斗破按钮判定为空 → 不进 doupo 分支，直接落到末尾 dispatch_normalized
    monkeypatch.setattr(qi, "_DOUPO_CMDS", set(), raising=False)
    # ACK 后台调度会产生 task，patch 成 no-op 避免事件循环告警
    monkeypatch.setattr(qi, "_schedule_ack", lambda bot, event: None)
    return seen


def _run(event):
    return asyncio.run(qi.handle_interaction(FakeBot(), event))


# ---------------------------------------------------------------- 1) 私聊按钮
def test_c2c_button_is_dispatched(capture):
    ev = FakeButtonEvent(
        chat_type=2, button_data="赏金", user_openid="friend-openid-42")
    _run(ev)
    assert "ctx" in capture, "私聊按钮被丢弃了（未走分发）"
    assert capture["text"] == "赏金"


def test_c2c_button_ctx_fields(capture):
    ev = FakeButtonEvent(
        chat_type=2, button_data="赏金", user_openid="friend-openid-42")
    _run(ev)
    ctx = capture["ctx"]
    assert ctx["channel"] == OFFICIAL
    assert ctx["is_group"] is False
    assert ctx["user_key"] == "official:u:friend-openid-42"
    assert ctx["group_key"] == ""
    assert ctx["reply_ref"]["event_id"] == "INTERACTION_CREATE:x1"
    assert ctx["reply_ref"]["msg_id"] == ""   # 不误填 event.id 当 msg_id
    assert isinstance(ctx["reply_ref"]["ts"], float)


def test_c2c_button_does_not_leak_group_key(capture):
    """私聊事件即便意外带了 group_openid 字段，也不得当群处理。"""
    ev = FakeButtonEvent(chat_type=2, user_openid="friend-openid-42",
                         group_openid="grp-should-not-use")
    _run(ev)
    assert capture["ctx"]["is_group"] is False
    assert capture["ctx"]["group_key"] == ""


# ---------------------------------------------------------------- 2) 群回归
def test_group_button_still_dispatched(capture):
    ev = FakeButtonEvent(chat_type=1, group_openid="grp-1",
                         group_member_openid="member-1", button_data="赏金")
    _run(ev)
    assert "ctx" in capture
    ctx = capture["ctx"]
    assert ctx["is_group"] is True
    assert ctx["group_key"] == "official:g:grp-1"
    assert ctx["user_key"] == "official:u:member-1"


# ---------------------------------------------------------------- 3) 跳过边界
@pytest.mark.parametrize("ev", [
    FakeButtonEvent(chat_type=0),                          # 频道不支持
    FakeButtonEvent(chat_type=2, user_openid=""),          # 单聊缺 openid
    FakeButtonEvent(chat_type=1, group_openid=""),         # 群缺 openid
])
def test_unsupported_chat_skipped(capture, ev):
    _run(ev)
    assert "ctx" not in capture, "不支持的 chat_type/缺字段事件不应分发"


def test_empty_button_data_skipped(capture):
    ev = FakeButtonEvent(chat_type=2, user_openid="friend-1", button_data="")
    _run(ev)
    assert "ctx" not in capture


# ---------------------------------------------------------------- 4) 结构契约反证
def _src() -> str:
    return (ROOT / "src/plugins/qq_bridge/channel/qq_interaction.py").read_text(encoding="utf-8")


def test_source_contract_c2c_support():
    src = _src()
    assert "is_c2c = chat_type == 2" in src, "私聊按钮识别被删 → 单聊按钮全哑"
    assert "if not (is_group or is_c2c):" in src, "跳过条件被改回裸 is_group"
    assert "actor_openid = member_openid if is_group else user_openid" in src, \
        "私聊 actor 来源被删 → user_key 会用空的 group_member_openid"
