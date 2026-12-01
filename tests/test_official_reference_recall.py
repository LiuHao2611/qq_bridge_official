# -*- coding: utf-8 -*-
"""官方通道「引用回复 + 撤回」门禁（2026-12-01）。

引用回复（opt-in，OFFICIAL_MSG_REFERENCE）：
  - 默认关：完全不传 msg_ref_id、不加 reference 段（零行为变化）；
  - 开启 + 入站带 ref_idx：首段加 QQSegment.reference + 发送传 msg_ref_id；
  - normalize 把事件 message_scene.ext 的 msg_idx= 抓进 reply_ref.ref_idx。

撤回（底层能力 recall_message）：
  - 只能撤自己发的（_RECENT_SENT 查得到）、2 分钟内；
  - 群走 delete_group_message，私聊走 delete_c2c_message；
  - 查不到/超时/异常一律 ok=False + reason，绝不静默吞。

结构契约反证：删掉 ref_idx 注入 / ref_kw / recall 分流 必红。
运行：python -m pytest tests/test_official_reference_recall.py -v
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.plugins.qq_bridge.channel import OFFICIAL, get_channel
from src.plugins.qq_bridge.channel import official as om
from src.plugins.qq_bridge.config import Config

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- 假对象
class FakeQQBot:
    pass


class FakeAuthor:
    def __init__(self, member_openid="", user_openid=""):
        self.member_openid = member_openid
        self.user_openid = user_openid


class FakeGroupAtEvent:
    def __init__(self, exts=None, eid="msg-2"):
        self.author = FakeAuthor(member_openid="member-1")
        self.group_openid = "grp-1"
        self.id = eid
        self.message_scene = SimpleNamespace(ext=exts or [])

    def get_message(self):
        return []


class FakeC2CEvent:
    def __init__(self, exts=None, eid="msg-1"):
        self.author = FakeAuthor(user_openid="user-1")
        self.id = eid
        self.message_scene = SimpleNamespace(ext=exts or [])

    def get_message(self):
        return []


class FakeMessage(list):
    def __iadd__(self, other):
        if isinstance(other, list):
            self.extend(other)
        else:
            self.append(other)
        return self


class FakeSegment:
    @staticmethod
    def markdown(content):
        return ("markdown", content)

    @staticmethod
    def text(content):
        return ("text", content)

    @staticmethod
    def mention_user(openid, username=None):
        return ("mention_user", openid)

    @staticmethod
    def keyboard(model):
        return ("keyboard", model)

    @staticmethod
    def reference(ref_id):
        return ("reference", ref_id)


class FakeBot(FakeQQBot):
    def __init__(self):
        self.calls: list = []
        self.deleted: list = []
        self.delete_raises = False

    async def send_to_group(self, group_openid, message, msg_id=None, msg_seq=None,
                            event_id=None, msg_ref_id=None):
        self.calls.append({"kind": "group", "msg": list(message),
                           "msg_ref_id": msg_ref_id, "target": group_openid})
        return SimpleNamespace(id="sent-%d" % len(self.calls))

    async def send_to_c2c(self, openid, message, msg_id=None, msg_seq=None,
                          event_id=None, msg_ref_id=None):
        self.calls.append({"kind": "c2c", "msg": list(message),
                           "msg_ref_id": msg_ref_id, "target": openid})
        return SimpleNamespace(id="sent-%d" % len(self.calls))

    async def delete_group_message(self, *, group_openid, message_id):
        if self.delete_raises:
            raise RuntimeError("platform 400")
        self.deleted.append(("group", group_openid, message_id))

    async def delete_c2c_message(self, *, openid, message_id):
        if self.delete_raises:
            raise RuntimeError("platform 400")
        self.deleted.append(("c2c", openid, message_id))


@pytest.fixture
def patched(monkeypatch):
    monkeypatch.setattr(
        om, "_import_qq",
        lambda: (FakeQQBot, FakeMessage, FakeSegment,
                 FakeC2CEvent, FakeGroupAtEvent, FakeGroupAtEvent),
    )
    holder = {}
    monkeypatch.setattr(om, "_get_official_bot", lambda _cls: holder.get("bot"))
    return holder


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    from src.plugins.qq_bridge.channel.limiter import official_limiter

    official_limiter._count.clear()
    official_limiter._warned.clear()
    monkeypatch.setattr(Config, "OFFICIAL_MSG_REFERENCE", False)
    om._RECENT_SENT.clear()
    yield
    official_limiter._count.clear()
    official_limiter._warned.clear()
    om._RECENT_SENT.clear()


def _ctx_of(event):
    return asyncio.run(get_channel(OFFICIAL).normalize(event, self_id="bot-1", trace_id="t-1"))


# ---------------------------------------------------------------- 1) ref_idx 提取
def test_extract_ref_idx_from_ext():
    ev = FakeGroupAtEvent(exts=["msg_idx=ABC123", "other=x"])
    assert om._extract_ref_idx(ev) == "ABC123"


def test_extract_ref_idx_none():
    assert om._extract_ref_idx(FakeGroupAtEvent(exts=[])) == ""
    assert om._extract_ref_idx(SimpleNamespace()) == ""


def test_normalize_stores_ref_idx(patched):
    ctx = _ctx_of(FakeC2CEvent(exts=["msg_idx=REF-9"]))
    assert ctx["reply_ref"]["ref_idx"] == "REF-9"


# ---------------------------------------------------------------- 2) 引用回复发送
def test_reference_off_by_default(patched):
    """默认关：即使入站带 ref_idx，也不传 msg_ref_id、不加 reference 段。"""
    bot = FakeBot()
    patched["bot"] = bot
    ctx = _ctx_of(FakeGroupAtEvent(exts=["msg_idx=REF-9"]))
    from src.plugins.qq_bridge.channel.base import Outgoing

    asyncio.run(get_channel(OFFICIAL).send(ctx, Outgoing(text="你好")))
    assert all(c["msg_ref_id"] is None for c in bot.calls)
    assert all(not any(isinstance(s, tuple) and s[0] == "reference" for s in c["msg"])
               for c in bot.calls)


def test_reference_on_sends_msg_ref_id(patched, monkeypatch):
    monkeypatch.setattr(Config, "OFFICIAL_MSG_REFERENCE", True)
    bot = FakeBot()
    patched["bot"] = bot
    ctx = _ctx_of(FakeGroupAtEvent(exts=["msg_idx=REF-9"]))
    from src.plugins.qq_bridge.channel.base import Outgoing

    asyncio.run(get_channel(OFFICIAL).send(ctx, Outgoing(text="你好")))
    assert bot.calls[0]["msg_ref_id"] == "REF-9"
    assert any(isinstance(s, tuple) and s[0] == "reference" for s in bot.calls[0]["msg"])


def test_reference_on_without_ref_idx_noop(patched, monkeypatch):
    """开关开但入站没引用 → 不加段、不传参（零副作用）。"""
    monkeypatch.setattr(Config, "OFFICIAL_MSG_REFERENCE", True)
    bot = FakeBot()
    patched["bot"] = bot
    ctx = _ctx_of(FakeGroupAtEvent(exts=[]))
    from src.plugins.qq_bridge.channel.base import Outgoing

    asyncio.run(get_channel(OFFICIAL).send(ctx, Outgoing(text="你好")))
    assert all(c["msg_ref_id"] is None for c in bot.calls)
    assert all(not any(isinstance(s, tuple) and s[0] == "reference" for s in c["msg"])
               for c in bot.calls)


# ---------------------------------------------------------------- 3) 撤回
def test_recall_group():
    bot = FakeBot()
    om._RECENT_SENT["m1"] = {"ts": time.time(), "is_group": True, "openid": "grp-1"}
    ret = asyncio.run(om.recall_message(bot, "m1"))
    assert ret["ok"] is True
    assert bot.deleted == [("group", "grp-1", "m1")]
    assert "m1" not in om._RECENT_SENT


def test_recall_c2c():
    bot = FakeBot()
    om._RECENT_SENT["m2"] = {"ts": time.time(), "is_group": False, "openid": "user-1"}
    ret = asyncio.run(om.recall_message(bot, "m2"))
    assert ret["ok"] is True
    assert bot.deleted == [("c2c", "user-1", "m2")]


def test_recall_not_ours():
    bot = FakeBot()
    ret = asyncio.run(om.recall_message(bot, "never-sent"))
    assert ret["ok"] is False and ret["reason"] == "not_ours_or_expired_in_memory"
    assert bot.deleted == []


def test_recall_expired():
    bot = FakeBot()
    om._RECENT_SENT["old"] = {"ts": time.time() - 300, "is_group": True, "openid": "g"}
    ret = asyncio.run(om.recall_message(bot, "old"))
    assert ret["ok"] is False and ret["reason"] == "expired_2min_window"
    assert bot.deleted == []


def test_recall_platform_error_is_explicit():
    bot = FakeBot()
    bot.delete_raises = True
    om._RECENT_SENT["err"] = {"ts": time.time(), "is_group": True, "openid": "g"}
    ret = asyncio.run(om.recall_message(bot, "err"))
    assert ret["ok"] is False and "RuntimeError" in ret["reason"]


def test_recall_empty_id():
    ret = asyncio.run(om.recall_message(FakeBot(), ""))
    assert ret["ok"] is False and ret["reason"] == "empty_msg_id"


def test_send_records_msg_id_for_recall(patched):
    """send 成功后把 msg_id 记进 _RECENT_SENT（撤回的前提）。"""
    bot = FakeBot()
    patched["bot"] = bot
    ctx = _ctx_of(FakeGroupAtEvent())
    from src.plugins.qq_bridge.channel.base import Outgoing

    asyncio.run(get_channel(OFFICIAL).send(ctx, Outgoing(text="你好")))
    keys = [k for k, v in om._RECENT_SENT.items() if v["is_group"]]
    assert keys, "send 未记录已发消息 → 撤回永远 not_ours"


# ---------------------------------------------------------------- 4) 结构契约反证
def _src() -> str:
    return (ROOT / "src/plugins/qq_bridge/channel/official.py").read_text(encoding="utf-8")


def test_source_contract_reference_and_recall():
    src = _src()
    assert "OFFICIAL_MSG_REFERENCE" in src, "引用回复开关消失"
    assert "ref_kw = {\"msg_ref_id\": ref_idx}" in src, "msg_ref_id 注入被删"
    assert "QQSegment.reference(ref_idx)" in src, "reference 段构造被删"
    assert "async def recall_message" in src, "撤回能力被删"
    assert "delete_group_message" in src and "delete_c2c_message" in src, "撤回分流被删"
    assert "_RECALL_WINDOW_SEC" in src, "撤回窗口守卫被删"
