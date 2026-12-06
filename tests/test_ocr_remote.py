# -*- coding: utf-8 -*-
"""tests/test_ocr_remote.py —— 远端 OCR 后端的行为契约（2026-12-06）。

背景：生产机是手机（pmOS = musl + aarch64 + Py3.14），onnxruntime 只有 glibc 轮子，
实测 ``fcntl64: symbol not found`` 加载失败，musllinux 轮子官方不发
⇒ 手机本地跑不了 RapidOCR，改走 ``WF_OCR_URL`` 调 x86 机器上的 ``tools/ocr_service.py``。

本测试守的是**红线**，不是实现细节：
1. 没配 ``WF_OCR_URL`` ⇒ ``configured()`` False、``backend()`` 绝不因此谎报可用；
2. 配了 ⇒ ``backend()`` 必须是 ``remote``，且**优先于**本地引擎；
3. 服务不可达 / 返回 5xx / 返回非 JSON / 业务 ok=false
   ⇒ **一律抛 OcrServiceError**，绝不返回空串。
   空串在这条链上会被翻译成「没识别出内容，换张清晰点的截图」，那是拿"连不上"
   冒充"看不清"，属假成功（用户最高声明：禁止降级 / 禁止兜底）。
4. 只认 ``boxes`` 里能拆成 5 元的行，脏数据丢弃而不是猜测。

全部用假 urllib 打桩，不联网、不依赖手机、不依赖 rapidocr 是否安装。
"""
from __future__ import annotations

import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "plugins"))

from qq_bridge.game_tools import ocr_remote as R  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("WF_OCR_URL", raising=False)
    monkeypatch.delenv("WF_OCR_TOKEN", raising=False)
    yield


class _Resp:
    def __init__(self, payload: dict):
        self._buf = io.BytesIO(json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def read(self):
        return self._buf.getvalue()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _patch(monkeypatch, payload=None, exc=None):
    def fake_urlopen(req, timeout=None):
        if exc is not None:
            raise exc
        return _Resp(payload)

    monkeypatch.setattr(R.urllib.request, "urlopen", fake_urlopen)


# ---------------------------------------------------------------- 配置面
def test_unconfigured_is_false():
    assert R.configured() is False
    assert R.available() is False


def test_configured_from_env(monkeypatch):
    monkeypatch.setenv("WF_OCR_URL", "http://192.168.0.106:18080/")
    assert R.configured() is True
    assert R.available() is True
    assert R._base() == "http://192.168.0.106:18080"  # 末尾斜杠必须削掉，否则拼成 //ocr


# ---------------------------------------------------------------- 成功面
def test_ocr_image_returns_text(monkeypatch):
    monkeypatch.setenv("WF_OCR_URL", "http://h:18080")
    _patch(monkeypatch, {"ok": True, "text": "奥堤克光子枪\n+11.1%穿刺伤害", "boxes": []})
    assert R.ocr_image(b"img") == "奥堤克光子枪\n+11.1%穿刺伤害"


def test_ocr_image_boxes_shape(monkeypatch):
    monkeypatch.setenv("WF_OCR_URL", "http://h:18080")
    _patch(monkeypatch, {"ok": True, "text": "x",
                         "boxes": [[" 奥堤克光子枪 ", 3, 4, 50, 12], ["段位16", 1, 2, 9, 9]]})
    out = R.ocr_image_boxes(b"img")
    assert out == [("奥堤克光子枪", 3, 4, 50, 12), ("段位16", 1, 2, 9, 9)]
    assert isinstance(out[0][1], int)


def test_bad_box_rows_are_dropped_not_guessed(monkeypatch):
    """脏行丢弃，不猜坐标——猜出来的盒子会让负词条判定错位。"""
    monkeypatch.setenv("WF_OCR_URL", "http://h:18080")
    _patch(monkeypatch, {"ok": True, "text": "",
                         "boxes": [["ok", 1, 2, 3, 4], ["only-two", 1], None, ["bad", "a", "b", "c", "d"]]})
    assert R.ocr_image_boxes(b"img") == [("ok", 1, 2, 3, 4)]


def test_token_header_sent(monkeypatch):
    monkeypatch.setenv("WF_OCR_URL", "http://h:18080")
    monkeypatch.setenv("WF_OCR_TOKEN", "s3cret")
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["hdr"] = {k.lower(): v for k, v in req.header_items()}
        return _Resp({"ok": True, "text": "x", "boxes": []})

    monkeypatch.setattr(R.urllib.request, "urlopen", fake_urlopen)
    R.ocr_image(b"img")
    assert seen["hdr"].get("x-ocr-token") == "s3cret"


# ---------------------------------------------------------------- 失败面（红线）
def test_connection_error_raises_not_empty(monkeypatch):
    monkeypatch.setenv("WF_OCR_URL", "http://h:18080")
    _patch(monkeypatch, exc=urllib.error.URLError("connection refused"))
    with pytest.raises(R.OcrServiceError) as ei:
        R.ocr_image(b"img")
    assert "URLError" in str(ei.value)


def test_http_5xx_raises(monkeypatch):
    monkeypatch.setenv("WF_OCR_URL", "http://h:18080")

    def fake_urlopen(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", {}, io.BytesIO(b'{"ok":false,"error":"rapidocr missing"}'))

    monkeypatch.setattr(R.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(R.OcrServiceError) as ei:
        R.ocr_image(b"img")
    assert "503" in str(ei.value)


def test_non_json_raises(monkeypatch):
    monkeypatch.setenv("WF_OCR_URL", "http://h:18080")

    class _Bad(_Resp):
        def __init__(self):
            self._buf = io.BytesIO(b"<html>502 Bad Gateway</html>")

    monkeypatch.setattr(R.urllib.request, "urlopen", lambda req, timeout=None: _Bad())
    with pytest.raises(R.OcrServiceError):
        R.ocr_image(b"img")


def test_business_ok_false_raises(monkeypatch):
    monkeypatch.setenv("WF_OCR_URL", "http://h:18080")
    _patch(monkeypatch, {"ok": False, "error": "引擎不可用"})
    with pytest.raises(R.OcrServiceError) as ei:
        R.ocr_image(b"img")
    assert "引擎不可用" in str(ei.value)


def test_oversize_body_rejected_locally(monkeypatch):
    monkeypatch.setenv("WF_OCR_URL", "http://h:18080")
    _patch(monkeypatch, {"ok": True, "text": "x"})
    with pytest.raises(R.OcrServiceError):
        R.ocr_image(b"\0" * (R._MAX_BYTES + 1))


def test_health_unreachable_raises(monkeypatch):
    monkeypatch.setenv("WF_OCR_URL", "http://h:18080")
    _patch(monkeypatch, exc=TimeoutError("timed out"))
    with pytest.raises(R.OcrServiceError):
        R.health()


# ---------------------------------------------------------------- 与 ocr.backend() 的接线
def test_backend_prefers_remote_when_configured(monkeypatch):
    """配了 WF_OCR_URL ⇒ backend 必须是 remote（哪怕本机装得动 rapidocr）。"""
    monkeypatch.setenv("WF_OCR_URL", "http://h:18080")
    from qq_bridge.game_tools import ocr

    monkeypatch.setattr(ocr, "_load_engines", lambda: [("zh-CN", object())])
    assert ocr.backend() == "remote"
    assert ocr.available() is True


def test_backend_explicit_remote_without_url_is_none(monkeypatch):
    """显式要 remote 却没配地址 ⇒ none，绝不悄悄换成本地引擎冒充成功。"""
    monkeypatch.setenv("WF_OCR_BACKEND", "remote")
    from qq_bridge.game_tools import ocr

    monkeypatch.setattr(ocr, "_load_engines", lambda: [("zh-CN", object())])
    assert ocr.backend() == "none"
