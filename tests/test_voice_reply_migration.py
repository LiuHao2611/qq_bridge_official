# -*- coding: utf-8 -*-
"""语音对话迁移门禁（2026-11-29，个人机器人 → 官方机器人）。

守的行为（玩家可见）：
  1. AI_VOICE_REPLY 打开、私聊 → 回复先合成语音并发出 record，返回 True；
  2. 超长 / TTS 失败 / 发送失败 → 一律返回 False，让调用方回落文字连发，
     内容绝不丢（本函数绝不吞掉内容，只报 False）；
  3. audio_seed 的 speech_rate 取自 Config 且越界收敛 —— 迁移后参数真生效，
     不是写死的 0（变异成写死 0 必须红）。
不打真实 API：TTS / 发送通道全部 monkeypatch，离线确定性。
运行：python -m pytest tests/test_voice_reply_migration.py -q
"""
from __future__ import annotations

import asyncio
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import src.plugins.qq_bridge as M  # noqa: E402
from src.plugins.qq_bridge.config import Config  # noqa: E402
from src.plugins.qq_bridge.multimodal import audio_seed  # noqa: E402
from src.plugins.qq_bridge.multimodal.audio import AudioError  # noqa: E402


def _run(coro):
    return asyncio.run(coro)


class _FakeMedia:
    def __init__(self, data=b"ID3\x03fake-mp3", exc=None):
        self.data = data
        self.exc = exc
        self.called = []

    async def speak(self, text):
        self.called.append(text)
        if self.exc:
            raise self.exc
        return self.data


@pytest.fixture
def patched(monkeypatch):
    """默认：speak 成功、send_record 记录调用。"""
    sent = []
    media = _FakeMedia()

    async def fake_send(ctx, data, at_user=False):
        sent.append((ctx, data))

    monkeypatch.setattr(M, "media_manager", media)
    monkeypatch.setattr(M, "send_record", fake_send)
    monkeypatch.setattr(Config, "AI_VOICE_REPLY", True)
    monkeypatch.setattr(Config, "AI_VOICE_MAX_CHARS", 300)
    return media, sent


def test_voice_reply_sends_record_and_returns_true(patched):
    media, sent = patched
    ok = _run(M._try_voice_reply({"user_id": "1"}, "  今天天气不错  "))
    assert ok is True, "成功路径必须返回 True（调用方据此不再发文字）"
    assert media.called == ["今天天气不错"], "送进 TTS 的必须是去空白后的正文"
    assert len(sent) == 1 and sent[0][1] == media.data, "必须把 TTS 音频 send_record 出去"


def test_voice_reply_too_long_falls_back_without_tts(patched, monkeypatch):
    media, sent = patched
    monkeypatch.setattr(Config, "AI_VOICE_MAX_CHARS", 5)
    ok = _run(M._try_voice_reply({}, "这是一句明显超过五个字的长回复"))
    assert ok is False, "超长必须回落文字"
    assert media.called == [] and sent == [], "超长时绝不能烧 TTS、绝不发语音"


def test_voice_reply_tts_error_falls_back(patched):
    media, sent = patched
    media.exc = AudioError("没配豆包语音密钥")
    ok = _run(M._try_voice_reply({}, "你好"))
    assert ok is False, "TTS 失败必须回落文字（内容不丢）"
    assert sent == [], "TTS 失败时绝不能发空语音"


def test_voice_reply_send_error_falls_back(patched, monkeypatch):
    media, _ = patched
    async def boom(ctx, data, at_user=False):
        raise RuntimeError(" OneBot 断线 ")
    monkeypatch.setattr(M, "send_record", boom)
    ok = _run(M._try_voice_reply({}, "你好"))
    assert ok is False, "发送失败必须回落文字（内容不丢）"


def test_voice_reply_empty_text_never_sends(patched):
    media, sent = patched
    assert _run(M._try_voice_reply({}, "   ")) is False
    assert media.called == [] and sent == []


def test_chat_dispatch_gates_voice_by_config_and_scope(monkeypatch):
    """接入点守门：群里永不语音；开关关闭永不语音；仅 napcat/official 通道可语音。

    直接读源码断言分支条件，避免 mock 掉被测行为（prove-it 禁「假装测试」）。
    """
    import inspect
    src = inspect.getsource(M)
    # _try_voice_reply 定义必须存在并被 chat 链路调用
    assert "async def _try_voice_reply" in src
    assert "_voice_ok = await _try_voice_reply(ctx, reply)" in src
    # 分支必须含 开关 + 非群 + 通道白名单（napcat/official）三重门
    segment = src[src.index("_voice_ok = False"):src.index("ai_chat_done", src.index("_voice_ok = False"))]
    assert "Config, \"AI_VOICE_REPLY\", False" in segment
    assert "not ev.is_group" in segment
    assert '"napcat", "official"' in segment, "官方通道必须在语音白名单内"
    assert "if _voice_ok:" in segment and "await _send_burst(ctx, reply, mood)" in segment


def test_speech_rate_from_config_and_clamped(monkeypatch):
    """语速参数真取自 Config（迁移核心），越界收敛到 [-50, 50]。"""
    monkeypatch.setattr(Config, "SEED_TTS_SPEECH_RATE", 15)
    assert audio_seed._speech_rate() == 15
    monkeypatch.setattr(Config, "SEED_TTS_SPEECH_RATE", 999)
    assert audio_seed._speech_rate() == 50
    monkeypatch.setattr(Config, "SEED_TTS_SPEECH_RATE", -999)
    assert audio_seed._speech_rate() == -50
    monkeypatch.setattr(Config, "SEED_TTS_SPEECH_RATE", "坏值")
    assert audio_seed._speech_rate() == 0


def test_speech_rate_reaches_request_payload(monkeypatch):
    """_require() 产出的 payload 必须带 Config 的语速（写死 0 的变异要红）。"""
    monkeypatch.setattr(Config, "SEED_TTS_SPEECH_RATE", 15)
    monkeypatch.setattr(Config, "SEED_TTS_API_KEY", "fake-key-for-test")
    cli = audio_seed.SeedAudioClient()
    _endpoint, payload, _headers = cli._require("你好")
    assert payload["audio_config"]["speech_rate"] == 15


def test_official_channel_builds_file_audio_segment(monkeypatch):
    """官方通道 send() 必须把 Outgoing.voice 转成 QQSegment.file_audio 段。

    只查源码契约（真发送要真 bot/真网络，另由真机探针验证），防止有人把语音
    再降回「发不了语音」的文字提示。
    """
    import inspect
    from src.plugins.qq_bridge.channel import base as ch_base
    from src.plugins.qq_bridge.channel import official as ch_official
    from src.plugins.qq_bridge import media as media_mod

    # Outgoing 必须有 voice 字段
    assert hasattr(ch_base.Outgoing(), "voice")
    out0 = ch_base.Outgoing(voice=b"ID3fake")
    assert out0.voice == b"ID3fake"

    src = inspect.getsource(ch_official)
    assert "out.voice" in src and "QQSegment.file_audio" in src, \
        "官方通道必须用 file_audio 真发语音"

    # send_record 官方通道路径不得再降级成「当前通道发不了语音」
    msrc = inspect.getsource(media_mod.send_record)
    assert "Outgoing(voice=data" in msrc, "send_record 必须走 voice 通道"
    assert "发不了语音消息" not in msrc, "旧的降级文案必须删除"


def test_official_voice_send_failure_raises_for_fallback(monkeypatch):
    """官方通道语音发送被拒时 send_record 必须抛错，让 _try_voice_reply 回落文字。

    禁止「假装已发语音」——失败必须显式上抛（用户最高声明：禁止兜底/静默失败）。
    """
    from src.plugins.qq_bridge.channel.base import Outgoing
    from src.plugins.qq_bridge.media import send_record

    class _FakeChannel:
        async def send(self, ctx, out):
            assert isinstance(out, Outgoing) and out.voice == b"ID3fake"
            return {"ok": False, "reason": "40034005 msg_id expired"}

    monkeypatch.setattr("src.plugins.qq_bridge.channel.get_channel", lambda ch: _FakeChannel())
    with pytest.raises(RuntimeError, match="voice send rejected"):
        _run(send_record({"channel": "official", "user_id": "1"}, b"ID3fake"))


# ---------------------------------------------------------------- 群聊 @ + 语音关键词
def test_match_voice_keyword_prefix_and_longest_first(monkeypatch):
    """关键词前缀提取：长词优先、去空白、非命中返回空。"""
    monkeypatch.setattr(Config, "VOICE_KEYWORDS", ("语音", "语音问", "说出来", "念出来"))
    assert M._match_voice_keyword("语音问 今天天气怎么样") == "今天天气怎么样"
    assert M._match_voice_keyword("语音  讲个笑话") == "讲个笑话"
    assert M._match_voice_keyword("说出来 你好") == "你好"
    assert M._match_voice_keyword("语音") == "", "只有关键词没问题 → 空（走用法提示）"
    assert M._match_voice_keyword("随便聊聊天") == "", "不命中关键词"


def test_voice_chat_group_uses_voice_then_falls_back(monkeypatch):
    """群聊语音问答：AI 回答 → 语音播报；语音失败回落文字，内容不丢。"""
    import types as _t

    async def fake_chat(scope, question, user_id, **kw):
        return "这是 AI 的回答内容", ""

    monkeypatch.setattr(M.ai_chatter, "chat", fake_chat)
    monkeypatch.setattr(M, "_try_voice_reply", lambda ctx, text: _ok(True))
    ev = _t.SimpleNamespace(is_group=True, user_id=1, scope_key="g:1",
                            raw_text="语音问 讲个笑话", group_id=1, channel="official")
    spoken = []
    async def say(ctx, text):
        spoken.append(text)
    monkeypatch.setattr(M, "_say", say)
    _run(M._handle_voice_chat(ev, "t1"))
    assert spoken == [], "语音成功时不再发文字"


def _ok(v):
    async def _c():
        return v
    return _c()


def test_voice_chat_group_falls_back_to_text_on_voice_fail(monkeypatch):
    """语音失败 → 回落文字，AI 回答绝不丢。"""
    import types as _t

    async def fake_chat(scope, question, user_id, **kw):
        return "这是 AI 的回答内容", ""

    monkeypatch.setattr(M.ai_chatter, "chat", fake_chat)
    monkeypatch.setattr(M, "_try_voice_reply", lambda ctx, text: _ok(False))
    ev = _t.SimpleNamespace(is_group=True, user_id=1, scope_key="g:1",
                            raw_text="语音 讲个笑话", group_id=1, channel="official")
    spoken = []
    async def say(ctx, text):
        spoken.append(text)
    monkeypatch.setattr(M, "_say", say)
    _run(M._handle_voice_chat(ev, "t2"))
    assert spoken == ["这是 AI 的回答内容"], "语音失败必须回落 AI 原文"


def test_voice_chat_empty_question_shows_usage(monkeypatch):
    """@机器人+仅关键词（无问题）→ 回用法提示，不调 AI、不烧 TTS。"""
    import types as _t
    called = []

    async def fake_chat(*a, **kw):
        called.append(1)
        return "", ""

    monkeypatch.setattr(M.ai_chatter, "chat", fake_chat)
    ev = _t.SimpleNamespace(is_group=True, user_id=1, scope_key="g:1",
                            raw_text="语音", group_id=1, channel="official")
    spoken = []
    async def say(ctx, text):
        spoken.append(text)
    monkeypatch.setattr(M, "_say", say)
    _run(M._handle_voice_chat(ev, "t3"))
    assert called == [], "没问题不应调 AI"
    # 提示必须告诉用户「怎么触发」：@机器人 + 关键词（不抠具体措辞，换文案不该红）
    assert spoken and "@机器人" in spoken[0] and "语音" in spoken[0]


def test_route_group_voice_keyword_dispatched_before_ai_mode(monkeypatch):
    """群聊语音口令必须在 AI 模式块之前被路由截获（否则被陪聊吞掉）。"""
    import inspect
    src = inspect.getsource(M._route)
    vi = src.index("群聊语音问答")
    ai = src.index("if ai_mode_store.is_on")
    gate = src.index("if Config.KEYWORD_GATE")
    assert vi < ai < gate, "语音口令分支须在 AI 模式与关键词门禁之前"
    assert "_handle_voice_chat(ev, trace_id)" in src
