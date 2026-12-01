# -*- coding: utf-8 -*-
"""官方通道文件发送门禁（2026-12-01 修 send_file「写了没接」假接口）。

背景：media/__init__.py::send_file 在官方通道分支里一直传 ``Outgoing(file=...)``，
但 Outgoing dataclass 从没有 file 字段、OfficialChannel.send 也从没有 file 分支 ⇒
TypeError 被 _send_via_channel 的 except 吞掉记日志 ⇒ PC→QQ 文件互传静默丢失
（违反 CLOSE-02「禁止静默吞异常」与用户「假成功即 bug」铁律）。

本门禁先证实现状可复现（老 Outgoing 无 file 字段），再锁修复三要素：
  1. Outgoing 有 file 字段；
  2. _file_to_bytes 正确解析 base64:// / http(s) / 本地路径三种来源，失败返回空；
  3. OfficialChannel.send 收到 out.file 构造 file_file 段并下发到正确目标（群/私聊）。

结构契约反证：源码里删掉任一关键实现（字段/helper/分支）必红。
运行：python -m pytest tests/test_official_file_send.py -v
"""
from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.plugins.qq_bridge.channel import OFFICIAL, get_channel
from src.plugins.qq_bridge.channel import official as official_mod
from src.plugins.qq_bridge.channel.base import Outgoing

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- 假对象
class FakeQQBot:
    pass


class FakeAuthor:
    def __init__(self, user_openid="", member_openid=""):
        self.user_openid = user_openid
        self.member_openid = member_openid


class FakeC2CEvent:
    def __init__(self, openid="user-openid-1", eid="msg-1"):
        self.author = FakeAuthor(user_openid=openid)
        self.id = eid

    def get_message(self):
        return []


class FakeGroupAtEvent:
    def __init__(self, group_openid="grp-openid-1", member_openid="member-openid-1",
                 eid="msg-2"):
        self.author = FakeAuthor(member_openid=member_openid)
        self.group_openid = group_openid
        self.id = eid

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
    def file_file(data, file_name=None):
        # 2026-12-01：新增——验证官方富媒体文件段拿到 bytes + 文件名
        return ("file_file", file_name, len(data))


class FakeBot(FakeQQBot):
    def __init__(self):
        self.calls: list = []

    async def send_to_group(self, group_openid, message, msg_id=None, msg_seq=None,
                            event_id=None, msg_ref_id=None):
        self.calls.append(("group", group_openid, list(message), msg_id, msg_seq))
        return SimpleNamespace(id="ret-group-1")

    async def send_to_c2c(self, openid, message, msg_id=None, msg_seq=None,
                          event_id=None, msg_ref_id=None):
        self.calls.append(("c2c", openid, list(message), msg_id, msg_seq))
        return SimpleNamespace(id="ret-c2c-1")


@pytest.fixture
def patched(monkeypatch):
    monkeypatch.setattr(
        official_mod, "_import_qq",
        lambda: (FakeQQBot, FakeMessage, FakeSegment,
                 FakeC2CEvent, FakeGroupAtEvent, FakeGroupAtEvent),
    )
    holder = {}
    monkeypatch.setattr(official_mod, "_get_official_bot", lambda _cls: holder.get("bot"))
    return holder


@pytest.fixture(autouse=True)
def _clean_limiter():
    from src.plugins.qq_bridge.channel.limiter import official_limiter

    official_limiter._count.clear()
    official_limiter._warned.clear()
    yield
    official_limiter._count.clear()
    official_limiter._warned.clear()


def _ctx_of(event):
    return asyncio.run(get_channel(OFFICIAL).normalize(event, self_id="bot-1", trace_id="t-1"))


# ---------------------------------------------------------------- 1) 字段契约
def test_outgoing_has_file_field():
    """修复前 Outgoing(file=...) 抛 TypeError——这条直接反证 bug。"""
    out = Outgoing(file="base64://AAA", at_user=True)
    assert out.file == "base64://AAA"
    assert Outgoing().file == ""   # 默认空，兼容既有调用点


# ---------------------------------------------------------------- 2) helper 三来源
def test_file_to_bytes_base64():
    raw = b"hello-file-bytes\x00\xff"
    encoded = "base64://" + base64.b64encode(raw).decode("ascii")
    data, name = asyncio.run(official_mod._file_to_bytes(encoded))
    assert data == raw
    assert name == "file.bin"


def test_file_to_bytes_local_path(tmp_path):
    p = tmp_path / "报告.pdf"
    raw = b"%PDF-1.7 fake content"
    p.write_bytes(raw)
    data, name = asyncio.run(official_mod._file_to_bytes(str(p)))
    assert data == raw
    assert name == "报告.pdf"


def test_file_to_bytes_url(monkeypatch):
    """URL 走既有 _download，文件名去掉 query/fragment。"""
    async def _fake_download(url):
        assert url == "https://example.com/a/report.pdf?token=xx#frag"
        return b"PDF-BYTES"

    monkeypatch.setattr(official_mod, "_download", _fake_download)
    data, name = asyncio.run(
        official_mod._file_to_bytes("https://example.com/a/report.pdf?token=xx#frag"))
    assert data == b"PDF-BYTES"
    assert name == "report.pdf"


def test_file_to_bytes_bad_base64_returns_empty():
    # validate=False 下非法字符被忽略，但纯符号串解出空 → 视为失败
    data, name = asyncio.run(official_mod._file_to_bytes("base64://!!!"))
    assert data == b"" and name == ""


def test_file_to_bytes_missing_local_returns_empty(tmp_path):
    data, name = asyncio.run(official_mod._file_to_bytes(str(tmp_path / "不存在.bin")))
    assert data == b"" and name == ""


# ---------------------------------------------------------------- 3) send 构造段
def test_send_group_builds_file_file_segment(patched):
    bot = FakeBot()
    patched["bot"] = bot
    ctx = _ctx_of(FakeGroupAtEvent())
    raw = b"binary-payload-123"
    out = Outgoing(file="base64://" + base64.b64encode(raw).decode("ascii"))

    ret = asyncio.run(get_channel(OFFICIAL).send(ctx, out))
    assert ret["ok"] is True
    files = [seg for call in bot.calls for seg in call[2]
             if isinstance(seg, tuple) and seg[0] == "file_file"]
    assert len(files) == 1, "文件必须构造一个 file_file 段，实际所有段：%r" % bot.calls
    assert files[0][1] == "file.bin"
    assert files[0][2] == len(raw)


def test_send_c2c_builds_file_file_segment(patched):
    bot = FakeBot()
    patched["bot"] = bot
    ctx = _ctx_of(FakeC2CEvent())
    out = Outgoing(file="base64://" + base64.b64encode(b"x").decode("ascii"))
    asyncio.run(get_channel(OFFICIAL).send(ctx, out))
    kinds = bot.calls[0][1] if False else bot.calls[0][0]
    assert kinds == "c2c"
    assert any(isinstance(s, tuple) and s[0] == "file_file" for s in bot.calls[0][2])


def test_send_invalid_file_skipped_not_faked(patched):
    """解析失败必须跳过文件段（记日志），绝不构造一个假的空 file_file。"""
    bot = FakeBot()
    patched["bot"] = bot
    ctx = _ctx_of(FakeGroupAtEvent())
    ret = asyncio.run(get_channel(OFFICIAL).send(ctx, Outgoing(file="base64://!!!")))
    # 没有任何段可发 → skipped（而非假装发成功）
    assert ret.get("skipped") is True or ret["ok"] is False or not bot.calls


# ---------------------------------------------------------------- 4) 结构契约反证
def _src(*parts: str) -> str:
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


def test_source_contract_file_field_exists():
    src = _src("src", "plugins", "qq_bridge", "channel", "base.py")
    assert "file: str = \"\"" in src, "Outgoing.file 字段被删 → 假接口回归"


def test_source_contract_helper_and_branch_exist():
    src = _src("src", "plugins", "qq_bridge", "channel", "official.py")
    assert "async def _file_to_bytes" in src, "文件解析 helper 被删"
    assert "if out.file:" in src, "send 的 file 分支被删 → 官方通道文件静默丢失"
    assert "QQSegment.file_file" in src, "file_file 富媒体段构造被删"
    media = _src("src", "plugins", "qq_bridge", "media", "__init__.py")
    assert "Outgoing(file=file" in media, "media.send_file 的 file 传参被删"
