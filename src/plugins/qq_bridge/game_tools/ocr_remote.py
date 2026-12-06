# -*- coding: utf-8 -*-
"""game_tools/ocr_remote.py —— 远端 OCR 后端（HTTP 调 x86 中控机上的 RapidOCR）。

为什么存在这一层（2026-12-06）
------------------------------
生产机是手机（pmOS = musl libc + aarch64 + Python 3.14）。
``onnxruntime`` 只有 glibc 的 ``manylinux_2_28_aarch64`` 轮子，手机实测加载报
``OSError: Error relocating ...: fcntl64: symbol not found``（gcompat 1.1.0 缺符号），
musllinux 轮子官方不发 ⇒ **本地装 RapidOCR 这条路实测封死**。
于是把引擎放在 x86 机器（``tools/ocr_service.py``），手机只发 HTTP。
识别结果与本地直接跑 ``ocr_rapid`` 同源（同包同模型），不是另写一套近似实现。

配置
----
* ``WF_OCR_URL``  例如 ``http://192.168.0.10:18080``（**唯一开关**，配了才走远端）
* ``WF_OCR_TOKEN`` 可选，服务端 ``--token`` 设了就填

红线（用户纪律：禁止降级 / 禁止兜底 / 不许假成功）
------------------------------------------------
HTTP 失败、服务 5xx、返回体不是 JSON —— 一律 ``raise OcrServiceError``，
**绝不**返回空串。空串在调用链里会被翻译成「没识别出内容，换张清晰点的截图」，
那是拿"看不清"冒充"服务连不上"，属于假成功。
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

CONNECT_TIMEOUT = 5.0     # 局域网连接
READ_TIMEOUT = 90.0       # 引擎冷启动最长约 35s（模型加载），留足余量
_MAX_BYTES = 12 * 1024 * 1024


class OcrServiceError(RuntimeError):
    """远端 OCR 服务不可用 / 返回异常。调用方应如实告知，不做降级。"""


def _base() -> str:
    return (os.environ.get("WF_OCR_URL") or "").strip().rstrip("/")


def _token() -> str:
    return (os.environ.get("WF_OCR_TOKEN") or "").strip()


def configured() -> bool:
    """是否配置了远端 OCR 服务（只看配置，不探活）。"""
    return bool(_base())


def available() -> bool:
    """配置存在即视为可用；真正的连通性由调用时的异常暴露（精确报错 > 静默降级）。"""
    return configured()


def _post(path: str, data: bytes) -> dict:
    base = _base()
    if not base:
        raise OcrServiceError("未配置 WF_OCR_URL")
    if len(data) > _MAX_BYTES:
        raise OcrServiceError(f"图片过大 {len(data)}B > {_MAX_BYTES}B")
    req = urllib.request.Request(
        base + path, data=data, method="POST",
        headers={"Content-Type": "application/octet-stream", **_auth_header()})
    try:
        with urllib.request.urlopen(req, timeout=max(CONNECT_TIMEOUT, READ_TIMEOUT)) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001 — 读不到响应体不影响主报错
            pass
        raise OcrServiceError(f"OCR 服务 HTTP {e.code}: {detail}") from e
    except Exception as e:  # noqa: BLE001 — 连不上/DNS/超时统一如实抛出
        raise OcrServiceError(f"{type(e).__name__}: {e}") from e
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        raise OcrServiceError(f"OCR 服务返回非 JSON：{raw[:120]!r}") from e


def _auth_header() -> dict:
    t = _token()
    return {"X-OCR-Token": t} if t else {}


def health() -> dict:
    """探活（诊断用）。不可达时抛 OcrServiceError，不返回假 ok。"""
    base = _base()
    if not base:
        raise OcrServiceError("未配置 WF_OCR_URL")
    req = urllib.request.Request(base + "/health", headers=_auth_header())
    try:
        with urllib.request.urlopen(req, timeout=CONNECT_TIMEOUT) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        raise OcrServiceError(f"{type(e).__name__}: {e}") from e


def ocr_image(data: bytes) -> str:
    """图片字节 → OCR 文本（多行，按检测顺序）。失败抛 OcrServiceError。"""
    r = _post("/ocr", data)
    if not r.get("ok"):
        raise OcrServiceError(f"服务报错：{r.get('error') or r}")
    return r.get("text") or ""


def ocr_image_boxes(data: bytes) -> list:
    """图片字节 → 行级包围盒 [(text, x, y, w, h)]，坐标原始图像素。

    与服务端 ``ocr_rapid._infer`` 同源；``riven._parse_ocr`` 用它做红字负词条判定。
    """
    r = _post("/ocr", data)
    if not r.get("ok"):
        raise OcrServiceError(f"服务报错：{r.get('error') or r}")
    out = []
    for row in (r.get("boxes") or []):
        try:
            t, x, y, w, h = row
            out.append((str(t).strip(), int(x), int(y), int(w), int(h)))
        except (TypeError, ValueError):
            # 脏行直接丢，不猜坐标：猜出来的盒子会让「红字负词条」判定错位。
            continue
    return out
