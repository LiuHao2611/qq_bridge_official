# -*- coding: utf-8 -*-
"""tools/ocr_service.py —— 紫卡 OCR 引擎的局域网 HTTP 服务（跑在 x86 中控机上）。

为什么需要它（2026-12-06 用户「彻底处理好，不要再出现 RapidOCR 这个问题」）
--------------------------------------------------------------------------
生产机器人跑在手机上（pmOS = **musl libc** + aarch64 + Python 3.14）。
``rapidocr`` 依赖 ``onnxruntime``，PyPI 上 onnxruntime 1.32.0 确实有
``cp314-manylinux_2_28_aarch64`` 轮子，但那是 **glibc** 轮子；在手机上实测
``ctypes.CDLL`` 加载 ⇒ ``OSError: Error relocating ... fcntl64: symbol not found``
（gcompat 1.1.0 没实现 glibc 2.28 的 fcntl64）。musllinux 轮子 onnxruntime 不发。
⇒ 在手机上装 RapidOCR 这条路，实测封死，不是配置问题。

于是把**引擎**放在 x86 机器上（onnxruntime 有原生轮子），手机只做 HTTP 调用。
识别结果与本机直接跑 ``ocr_rapid`` 完全同源（同包、同模型、同参数），
不是另写一套近似实现。

用法
----
    py -3 tools/ocr_service.py                # 默认 0.0.0.0:18080
    py -3 tools/ocr_service.py --port 18080 --token xxx
    py -3 tools/ocr_service.py --selftest     # 自检：起服务 → 打一张真图 → 退出

接口
----
    GET  /health          → {"ok": true, "backend": "rapid", "model": "..."}
    POST /ocr   (body=图片原始字节) → {"ok": true, "text": str, "boxes": [[t,x,y,w,h], ...]}

``boxes`` 坐标是**原始图片像素**，与 ``ocr_rapid._infer`` 一致，
供 ``riven._parse_ocr`` 做"红字诅咒"负词条判定。

红线
----
* 引擎不可用 → 返回 503 + 明确原因，**绝不**返回空文本冒充"没识别出内容"
  （用户纪律：禁止降级 / 禁止兜底 / 不许假成功）。
* 不做任何裁剪/放大：调用方（手机侧 ``ocr_remote``）发什么图就识别什么图，
  与本地直接调 ``ocr_rapid`` 的行为逐字节对齐。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 与 tools/riven_ocr_eval.py 同一套桩：让 qq_bridge 子包脱离 nonebot 直接导入。
PKG = "qq_bridge"
if PKG not in sys.modules:
    _pkg = types.ModuleType(PKG)
    _pkg.__path__ = [str(ROOT / "src" / "plugins" / "qq_bridge")]
    _pkg.__package__ = PKG
    sys.modules[PKG] = _pkg

TOKEN = (os.environ.get("OCR_SERVICE_TOKEN") or "").strip()
MAX_BODY = 12 * 1024 * 1024  # 12MB：紫卡截图最大约 1.5MB，留足余量

_ENGINE_LOCK = threading.Lock()
_STATS = {"calls": 0, "errors": 0, "last_ms": 0.0}


def _load_backend():
    """返回 (ocr_rapid 模块, 说明文字)。引擎不可用直接抛错，不返回替身。"""
    from qq_bridge.game_tools import ocr_rapid  # noqa: PLC0415

    if not ocr_rapid.available():
        raise RuntimeError(
            "rapidocr 不可导入（本机未安装 onnxruntime / rapidocr）——"
            "先 py -3 -m pip install rapidocr")
    return ocr_rapid


class _Handler(BaseHTTPRequestHandler):
    server_version = "qqbridge-ocr/1.0"
    protocol_version = "HTTP/1.1"

    # ---------- 基础设施 ----------
    def _send(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authed(self) -> bool:
        if not TOKEN:
            return True
        got = (self.headers.get("X-OCR-Token") or "").strip()
        if got == TOKEN:
            return True
        self._send(401, {"ok": False, "error": "token 不匹配"})
        return False

    def log_message(self, fmt: str, *args) -> None:  # 压掉每请求一行 access log
        pass

    # ---------- 路由 ----------
    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?")[0] != "/health":
            self._send(404, {"ok": False, "error": "未知路径"})
            return
        try:
            mod = _load_backend()
            info = {"ok": True, "backend": "rapid", "engine": "rapidocr",
                    "stats": dict(_STATS)}
            try:
                import rapidocr  # noqa: PLC0415
                info["rapidocr_version"] = getattr(rapidocr, "__version__", "?")
            except Exception:  # noqa: BLE001 — 版本号只是诊断信息
                pass
            self._send(200, info)
        except Exception as e:  # noqa: BLE001 — 引擎缺失必须如实返回，不假 ok
            self._send(503, {"ok": False, "error": f"{type(e).__name__}: {e}"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?")[0] != "/ocr":
            self._send(404, {"ok": False, "error": "未知路径"})
            return
        if not self._authed():
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0:
            self._send(400, {"ok": False, "error": "空请求体（需要图片原始字节）"})
            return
        if n > MAX_BODY:
            self._send(413, {"ok": False, "error": f"图片过大 {n}B > {MAX_BODY}B"})
            return
        data = self.rfile.read(n)
        try:
            mod = _load_backend()
        except Exception as e:  # noqa: BLE001
            self._send(503, {"ok": False, "error": f"{type(e).__name__}: {e}"})
            return
        t0 = time.time()
        try:
            with _ENGINE_LOCK:  # 引擎首次加载 + 推理串行，避免并发争抢
                text, rects = mod._infer(data)
        except Exception as e:  # noqa: BLE001 — 推理失败如实报，不返回空文本
            _STATS["errors"] += 1
            self._send(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
            return
        _STATS["calls"] += 1
        _STATS["last_ms"] = round((time.time() - t0) * 1000, 1)
        self._send(200, {
            "ok": True,
            "text": text or "",
            "boxes": [[t, int(x), int(y), int(w), int(h)] for (t, x, y, w, h) in (rects or [])],
            "ms": _STATS["last_ms"],
        })


def _selftest() -> int:
    """起服务 → 打一张真图 → 校验有文本，退出。"""
    import urllib.request

    corpus = ROOT / "tools" / "ocr_fixtures" / "images" / "riven_001.webp"
    srv, port = _serve("127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        if not corpus.exists():
            print(f"FAIL 缺语料图 {corpus}")
            return 1
        data = corpus.read_bytes()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/ocr", data=data, method="POST",
            headers={"Content-Type": "application/octet-stream"})
        r = json.loads(urllib.request.urlopen(req, timeout=120).read())
        print("text:", (r.get("text") or "")[:200].replace("\n", " | "))
        print("boxes:", len(r.get("boxes") or []), "ms:", r.get("ms"))
        ok = bool((r.get("text") or "").strip()) and len(r.get("boxes") or []) >= 3
        print("SELFTEST", "PASS" if ok else "FAIL")
        return 0 if ok else 1
    finally:
        srv.shutdown()


def _serve(host: str, port: int):
    srv = ThreadingHTTPServer((host, port), _Handler)
    srv.daemon_threads = True
    return srv, srv.server_address[1]


def main() -> int:
    ap = argparse.ArgumentParser(description="紫卡 OCR 局域网服务（RapidOCR）")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--token", default="", help="可选共享令牌，客户端放 X-OCR-Token")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.token:
        global TOKEN
        TOKEN = a.token.strip()
    if a.selftest:
        return _selftest()
    srv, port = _serve(a.host, a.port)
    # 预热：把「模型加载 + 首次推理」挪到启动阶段（实测约 30s），
    # 否则第一个真实请求会吃满冷启动，手机侧 90s 超时都可能不够。
    try:
        mod = _load_backend()
        t0 = time.time()
        with _ENGINE_LOCK:
            mod._engine()
        print(f"引擎预热完成 {time.time() - t0:.1f}s")
    except Exception as e:  # noqa: BLE001 — 预热失败不拦启动，请求时如实 503
        print(f"预热失败（服务照起，请求时如实报错）：{type(e).__name__}: {e}")
    print(f"OCR 服务已启动 http://{a.host}:{port}  (token={'有' if TOKEN else '无'})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
