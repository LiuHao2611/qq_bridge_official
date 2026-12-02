# -*- coding: utf-8 -*-
"""斗破「反馈」口令单测（2026-12-02，零依赖、exit-code 可验证）。

覆盖：记录不同玩家不同时间的反馈——真实列落库、多行历史不覆盖、按玩家隔离、
超长截断、空文本用法提示、落库失败如实报。

运行：
    python src/plugins/doupo/test_feedback.py     # 自带 runner，不依赖 pytest
"""
from __future__ import annotations

import os
import sys
import tempfile
import types

# ---- 让 doupo 包与 src.* 都可被导入（与 test_core.py 同款路径处理）----
PLUGINS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO_ROOT = os.path.dirname(os.path.dirname(PLUGINS_DIR))
for _p in (REPO_ROOT, PLUGINS_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _stub_nonebot():
    nb = types.ModuleType("nonebot")
    nb.get_driver = lambda: types.SimpleNamespace(on_startup=lambda f: f)

    def on_regex(*a, **k):
        m = types.SimpleNamespace()
        m.handle = lambda *a, **k: (lambda f: f)
        m.finish = lambda *a, **k: None
        return m

    nb.on_regex = on_regex
    sys.modules["nonebot"] = nb
    adapters = types.ModuleType("nonebot.adapters")
    onebot = types.ModuleType("nonebot.adapters.onebot")
    v11 = types.ModuleType("nonebot.adapters.onebot.v11")
    v11.MessageEvent = object
    v11.MessageSegment = object
    v11.Message = object
    sys.modules["nonebot.adapters"] = adapters
    sys.modules["nonebot.adapters.onebot"] = onebot
    sys.modules["nonebot.adapters.onebot.v11"] = v11


_stub_nonebot()

import asyncio  # noqa: E402

from doupo import feedback  # noqa: E402
from doupo.store import Store, StoreError  # noqa: E402

_results: list[tuple[str, bool, str]] = []


def check(name, cond, detail=""):
    _results.append((name, bool(cond), detail))


class _FailingStore:
    """落库必抛的假 store：验证 cmd_feedback 如实报错、绝不假装已记录。"""

    async def add_feedback(self, qq, group_id, text):
        raise StoreError("mock db down")


async def main():
    tmp = tempfile.mkdtemp(prefix="doupo_feedback_")
    store = Store(os.path.join(tmp, "doupo.json"))
    await store.load()

    # ---- 1. 空文本 / 纯空白 → 用法提示 ----
    for bad in ("", "   ", None):
        txt = await feedback.cmd_feedback(store, "10001", bad)
        check(f"空文本用法提示 {bad!r}", "用法：反馈" in txt, txt[:40])

    # ---- 2. 正常记录：落库 + 回执 + 字段正确 ----
    txt = await feedback.cmd_feedback(store, "10001", "爬塔打到一半闪退", "888888")
    check("正常反馈回执", "已收到" in txt, txt[:40])
    rows = await store.feedbacks()
    check("正常反馈落库 1 条", len(rows) == 1, f"n={len(rows)}")
    if rows:
        r = rows[0]
        check("qq 正确", r["qq"] == "10001", r["qq"])
        check("group_id 正确", r["group_id"] == "888888", r["group_id"])
        check("text 正确", r["text"] == "爬塔打到一半闪退", r["text"])
        check("created_at 有值", r["created_at"] > 0, str(r["created_at"]))

    # ---- 3. 超长截断：>500 字符截到 500 ----
    long_text = "很卡" * 300  # 600 字符
    txt = await feedback.cmd_feedback(store, "10001", long_text, "888888")
    check("超长反馈回执", "已收到" in txt, txt[:30])
    rows = await store.feedbacks(qq="10001")
    latest = rows[0] if rows else {}
    check("超长截断到 500", len(latest.get("text", "")) == feedback.MAX_FEEDBACK_LEN,
          f"len={len(latest.get('text', ''))}")

    # ---- 4. 不同玩家隔离 ----
    await feedback.cmd_feedback(store, "10002", "周本奖励没到账", "888888")
    all_rows = await store.feedbacks()
    a_rows = await store.feedbacks(qq="10001")
    b_rows = await store.feedbacks(qq="10002")
    check("两名玩家共 3 条（1+1+1，含超长）", len(all_rows) == 3, f"n={len(all_rows)}")
    check("A 玩家 2 条", len(a_rows) == 2, f"n={len(a_rows)}")
    check("B 玩家 1 条", len(b_rows) == 1, f"n={len(b_rows)}")
    check("B 玩家内容正确", b_rows[0]["text"] == "周本奖励没到账", b_rows[0]["text"])

    # ---- 5. 同一玩家多行历史：不覆盖 ----
    await feedback.cmd_feedback(store, "10002", "第二条反馈", "999999")
    b_rows = await store.feedbacks(qq="10002")
    check("B 玩家 2 条不覆盖", len(b_rows) == 2, f"n={len(b_rows)}")
    # feedbacks 按 id 倒序 → 最新在前
    check("倒序排列（最新在前）", b_rows[0]["text"] == "第二条反馈", b_rows[0]["text"])
    check("旧反馈仍在（未被压掉）", b_rows[1]["text"] == "周本奖励没到账", b_rows[1]["text"])
    check("不同 group_id 分别记录", b_rows[0]["group_id"] == "999999"
          and b_rows[1]["group_id"] == "888888", "gid 隔离")

    # ---- 6. 时间戳非递减（不同时间）----
    ts = [r["created_at"] for r in await store.feedbacks()]
    check("时间戳非递减（越晚越大）", all(a >= b for a, b in zip(ts, ts[1:])),
          f"ts={[round(t, 1) for t in ts]}")

    # ---- 7. 落库失败如实报 ----
    failing = _FailingStore()
    txt = await feedback.cmd_feedback(failing, "10001", "问题", "888888")
    check("落库失败如实报", "反馈没存进去" in txt, txt[:40])

    # ---- 8. 边界/注入/特殊字符（防崩溃验证，2026-12-02 补）----
    # 8.1 SQL 注入尝试：必须原样落库为普通文本，绝不执行（参数化查询兜底）
    inject = "'); DROP TABLE feedback; --"
    txt = await feedback.cmd_feedback(store, "10001", inject, "888888")
    check("SQL 注入落库为普通文本", "已收到" in txt, txt[:30])
    after = await store.feedbacks(qq="10001")
    check("注入后 feedback 表完好（未被 DROP）", len(after) >= 1, f"n={len(after)}")
    injected = [r for r in after if "DROP TABLE" in r["text"]]
    check("注入文本被原样存储（未执行）", len(injected) == 1, f"n={len(injected)}")

    # 8.2 特殊字符 + emoji + 换行 + 制表符
    special = "测试😀🎉\n换行\t制表符"
    txt = await feedback.cmd_feedback(store, "10003", special, "888888")
    check("特殊字符+emoji 落库", "已收到" in txt, txt[:30])
    b = await store.feedbacks(qq="10003")
    check("特殊字符内容逐字一致", b[0]["text"] == special, repr(b[0]["text"]))

    # 8.3 控制字符（NUL / ESC）：SQLite TEXT 按长度前缀存，不崩
    ctrl = "abc\x00def\x1bghi"
    txt = await feedback.cmd_feedback(store, "10003", ctrl, "888888")
    check("控制字符落库不崩", "已收到" in txt, txt[:30])
    b = await store.feedbacks(qq="10003")
    check("控制字符内容正确", b[0]["text"] == ctrl, repr(b[0]["text"]))

    # 8.4 超长 emoji 截断到 500（😀 单 code point，切片不会切出乱码）
    emoji_long = "😀" * 600
    txt = await feedback.cmd_feedback(store, "10003", emoji_long, "888888")
    b = await store.feedbacks(qq="10003")
    check("超长 emoji 截断到 500", len(b[0]["text"]) == feedback.MAX_FEEDBACK_LEN,
          f"len={len(b[0]['text'])}")

    # 8.5 None / 异常类型参数：str() 包裹兜底，不崩
    txt = await feedback.cmd_feedback(store, None, "正常反馈", None)
    check("None 参数不崩", "已收到" in txt, txt[:30])


def _run_all():
    asyncio.run(main())
    fails = 0
    for name, ok, detail in _results:
        print(("PASS  " if ok else "FAIL  ") + name + (("  | " + detail) if detail else ""))
        if not ok:
            fails += 1
    print("== %d passed, %d failed ==" % (len(_results) - fails, fails))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(_run_all())
