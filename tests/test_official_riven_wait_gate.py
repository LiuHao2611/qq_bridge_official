# -*- coding: utf-8 -*-
"""守门：官方通道「先发紫卡分析 → 再单发截图」的入站门禁（2026-12-09）。

## 线上事故（用户原话）

> 看看最近的日志，我发紫卡分析后再发了紫卡截图，机器人没有触发紫卡分析，
> 处理下这个问题，正常情况应该是60秒内识别我发的紫卡截图并分析。

## 实测证据（`~/qq_bridge/logs/qq_bridge.log`，2026-12-08）

```
23:23:30 event=gt_msg text_len=4 text=紫卡分析 segs=[('text', {'text': '紫卡分析'})]
23:23:30 event=official_sent mode=passive kind=text   ← 回了一句「请发截图」
23:23:58 event=official_message_in at_bot=False text_len=0   ← 28 秒后图片到了
23:23:58 event=mm_auto_look_skipped_no_vision           ← 却走了「看图」链路
23:23:58 event=keyword_miss                             ← 被当闲聊丢掉
```

图**收到了**，但没进 warframe matcher——根因是 ``official_bridge._is_warframe_command``
的「防刷屏」口径：非 @ 群消息的纯图一律 ``return False``。于是预约 ``_riven_wait``
登记了却永远等不到那张图，``_pop_riven_wait`` 从未被调用。

## 本文件守什么

① 门禁带图分支必须**先问预约**再拒绝（AST 检查 ``return False`` 之前有
   ``_peek_riven_wait(_official_wait_key(event))`` 调用）；
② ``_peek_riven_wait`` 语义：窗口内命中 / 过期不命中且顺手清理 / **不消费**
   （连续两次仍 True，否则门禁放行后业务侧就查不到了）/「紫卡全面」表同样生效；
③ ``_official_wait_key`` 与 ``channel.official.normalize`` **同源**：群走
   ``GROUP_PREFIX+group_openid`` + ``USER_PREFIX+member_openid``，私聊走
   ``USER_PREFIX+user_openid``，字段缺失返回 None（绝不猜）；
④ 门禁放行的**上界**：无预约时非 AT 纯图仍必须 False（防刷屏不许回退）。

跑法：python tests/test_official_riven_wait_gate.py（纯标准库，不依赖 nonebot/pytest）
"""
from __future__ import annotations

import ast
import hashlib
import sys
import time
import types
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_OB = _REPO / "src" / "plugins" / "qq_bridge" / "game_tools" / "official_bridge.py"
_GT = _REPO / "src" / "plugins" / "qq_bridge" / "game_tools" / "__init__.py"

_P = 0
_F = 0


def ok(cond, name, detail=""):
    global _P, _F
    if cond:
        _P += 1
        print("PASS %-46s %s" % (name, detail))
    else:
        _F += 1
        print("FAIL %-46s %s" % (name, detail))


class _Author:
    """官方事件里的 author 替身（群用 member_openid，私聊用 user_openid）。"""

    def __init__(self, member="", user_openid=""):
        self.member_openid = member
        self.user_openid = user_openid


class _Base:
    """官方事件替身基类：只带被测函数真的会读的字段。"""

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)


# ---------------------------------------------------------------------------
# 真实函数源码执行器：从真文件切出函数体 exec，绝不抄一份实现来测
# ---------------------------------------------------------------------------
def _exec_funcs(path: Path, names: tuple[str, ...], ns: dict) -> dict:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    picked = [n for n in tree.body
              if isinstance(n, ast.FunctionDef) and n.name in names]
    missing = set(names) - {n.name for n in picked}
    if missing:
        raise SystemExit("源码里找不到函数：%s（%s）" % (sorted(missing), path.name))
    mod = ast.Module(body=picked, type_ignores=[])
    exec(compile(ast.fix_missing_locations(mod), str(path), "exec"), ns)
    return ns


def _install_fake_pkg():
    """注册假包，让 exec 出来的函数里 ``from ..channel.official import ...`` 能解析。"""

    def _mk(name, **kw):
        m = types.ModuleType(name)
        m.__path__ = []          # 让 Python 认它是包
        for k, v in kw.items():
            setattr(m, k, v)
        sys.modules[name] = m
        return m

    def pseudo_id(key: str) -> int:
        # 与 channel/official.py 同算法的独立实现（md5 前 8 位 → 稳定负数）
        h = hashlib.md5(str(key).encode("utf-8")).hexdigest()
        return -(int(h[:8], 16) % 900_000_000 + 100_000_000)

    _mk("_t_pkg")
    _mk("_t_pkg.game_tools")
    _mk("_t_pkg.channel")
    _mk("_t_pkg.channel.official",
        USER_PREFIX="official:u:", GROUP_PREFIX="official:g:",
        pseudo_id=pseudo_id)
    return pseudo_id


# ---------------------------------------------------------------------------
# A. 静态契约：门禁带图分支必须先问预约
# ---------------------------------------------------------------------------
def section_gate_source():
    tree = ast.parse(_OB.read_text(encoding="utf-8"))
    fn = next((n for n in tree.body if isinstance(n, ast.FunctionDef)
               and n.name == "_is_warframe_command"), None)
    ok(fn is not None, "A1 找到 _is_warframe_command")
    if fn is None:
        return

    calls = {n.func.id for n in ast.walk(fn)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    ok("_peek_riven_wait" in calls, "A2 门禁调用 _peek_riven_wait")
    ok("_official_wait_key" in calls, "A3 门禁调用 _official_wait_key")

    img_if = next((n for n in ast.walk(fn) if isinstance(n, ast.If)
                   and "_has_image" in ast.dump(n.test)), None)
    ok(img_if is not None, "A4 找到 _has_image 分支")
    if img_if is None:
        return

    body = ast.Module(body=img_if.body, type_ignores=[])
    peek_idx = [i for i, s in enumerate(img_if.body)
                if "_peek_riven_wait" in ast.dump(s)]
    ok(bool(peek_idx), "A5 预约探测在带图分支体内", str(peek_idx))

    # A6 分支里「无预约 → return False」必须排在预约探测之后
    ret_false = [i for i, s in enumerate(img_if.body)
                 if isinstance(s, ast.Return) and isinstance(s.value, ast.Constant)
                 and s.value.value is False]
    ok(bool(ret_false) and bool(peek_idx) and min(ret_false) > min(peek_idx),
       "A6 拒绝分支在探测之后", "false@%s peek@%s" % (ret_false, peek_idx))

    # A7 非 AT 群仍然不因「仅凭图片」放行：探测结果是 return 的唯一依据
    ok("_peek_riven_wait" in ast.dump(body), "A7 探测结果直接决定 return")


# ---------------------------------------------------------------------------
# B. _peek_riven_wait 行为（跑真源码）
# ---------------------------------------------------------------------------
def section_peek():
    tbl, tbl_full = {}, {}
    ns = {"time": time, "_riven_wait": tbl, "_riven_full_wait": tbl_full,
          "_RIVEN_WAIT_TTL": 90.0}
    peek = _exec_funcs(_GT, ("_peek_riven_wait",), ns)["_peek_riven_wait"]
    key = ("group_-123", -456)

    ok(peek(key) is False, "B1 无记录不命中")
    ok(peek(None) is False, "B2 key=None 不命中（推导失败不放行）")

    tbl[key] = time.time() - 10
    ok(peek(key) is True, "B3 窗口内命中（10s / 90s）")
    ok(peek(key) is True and key in tbl, "B4 只读不消费，条目仍在")

    tbl[key] = time.time() - 120
    ok(peek(key) is False, "B5 过期不命中（120s > 90s）")
    ok(key not in tbl, "B6 过期条目被顺手清理")

    fk = ("private_-9", -9)
    tbl_full[fk] = time.time() - 5
    ok(peek(fk) is True, "B7 「紫卡全面」表同样命中")

    # B8 只读纪律：pop 只允许出现在「过期清理」那一支
    tree = ast.parse(_GT.read_text(encoding="utf-8"))
    fnode = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                 and n.name == "_peek_riven_wait")
    fn_calls = ast.Module(body=fnode.body, type_ignores=[])
    pops = [n for n in ast.walk(fn_calls)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "pop"]
    ok(len(pops) == 1, "B8 pop 只有过期清理一处", "pop×%d" % len(pops))
    ok("_RIVEN_WAIT_TTL" in ast.dump(fn_calls), "B9 过期判据读同一个 TTL 常量")


# ---------------------------------------------------------------------------
# C. _official_wait_key 与 normalize 同源
# ---------------------------------------------------------------------------
def section_key():
    pseudo_id = _install_fake_pkg()

    # 替身必须真的是这几个类，否则门禁里的 isinstance 分支走不到
    class GroupMessageCreateEvent(_Base):
        pass

    class C2CMessageCreateEvent(_Base):
        pass

    class GroupAtMessageCreateEvent(GroupMessageCreateEvent):
        pass

    seen = []

    def jlog(event, **kw):
        seen.append(event)
        return event

    ns = {"GroupMessageCreateEvent": GroupMessageCreateEvent,
          "C2CMessageCreateEvent": C2CMessageCreateEvent,
          "GroupAtMessageCreateEvent": GroupAtMessageCreateEvent,
          "log": types.SimpleNamespace(warning=lambda *a, **k: None),
          "jlog": jlog, "__package__": "_t_pkg.game_tools"}
    key_fn = _exec_funcs(_OB, ("_official_wait_key",), ns)["_official_wait_key"]

    g = GroupMessageCreateEvent(author=_Author(member="OPENID_A"),
                                group_openid="GOPENID_X")
    k1 = key_fn(g)
    ok(k1 == ("group_%d" % pseudo_id("official:g:GOPENID_X"),
              pseudo_id("official:u:OPENID_A")),
       "C1 群 key 与 normalize 同源", repr(k1))

    ok(key_fn(GroupMessageCreateEvent(author=_Author(member="OPENID_A"),
                                     group_openid="GOPENID_X")) == k1,
       "C2 同群同人 key 稳定")
    ok(key_fn(GroupMessageCreateEvent(author=_Author(member="OPENID_B"),
                                     group_openid="GOPENID_X"))[1] != k1[1],
       "C3 换人换 user 位")
    ok(key_fn(GroupMessageCreateEvent(author=_Author(member="OPENID_A"),
                                     group_openid="GOPENID_Y"))[0] != k1[0],
       "C4 换群换 chat 位")

    p = C2CMessageCreateEvent(author=_Author(user_openid="OPENID_C"))
    kp = key_fn(p)
    ok(kp == ("private_%d" % pseudo_id("official:u:OPENID_C"),
              pseudo_id("official:u:OPENID_C")), "C5 私聊 key = (private_uid, uid)",
       repr(kp))

    ok(key_fn(GroupMessageCreateEvent(author=_Author(member=""),
                                     group_openid="G")) is None,
       "C6 缺 openid → None（不猜）")
    ok(key_fn(GroupMessageCreateEvent(author=_Author(member="O"),
                                     group_openid="")) is None,
       "C7 群缺 group_openid → None")
    try:
        bad = key_fn(GroupMessageCreateEvent(author=None))
        ok(bad is None, "C8 author 缺失返回 None 而不是抛异常")
    except Exception as e:  # noqa: BLE001 — 被测函数必须自己吞掉
        ok(False, "C8 author 缺失返回 None 而不是抛异常", type(e).__name__)

    # C9 真异常（author 属性抛错）必须被吞掉并留痕，不得冒泡到事件循环
    class _Boom:
        @property
        def member_openid(self):
            raise RuntimeError("boom")

    try:
        ok(key_fn(GroupMessageCreateEvent(author=_Boom(), group_openid="G")) is None,
           "C9 属性抛错也返回 None")
    except Exception as e:  # noqa: BLE001
        ok(False, "C9 属性抛错也返回 None", type(e).__name__)
    ok(seen == ["gt_official_wait_key_failed"],
       "C10 真异常有留痕（不静默）", str(seen))


# ---------------------------------------------------------------------------
# D. 门禁真身端到端：非 AT 群纯图在预约窗口内必须放行，其余一律仍拦
# ---------------------------------------------------------------------------
def section_gate_end_to_end():
    pseudo_id = _install_fake_pkg()

    class _Ev(_Base):
        """官方事件替身；``__module__`` 必须伪装成 nonebot.adapters.qq.*，
        否则门禁第一道 adapter 守卫会直接 return False（那测的就不是门禁了）。"""

    class GroupMessageCreateEvent(_Ev):
        pass

    class C2CMessageCreateEvent(_Ev):
        pass

    class GroupAtMessageCreateEvent(_Ev):
        pass

    for _c in (GroupMessageCreateEvent, C2CMessageCreateEvent,
               GroupAtMessageCreateEvent):
        _c.__module__ = "nonebot.adapters.qq.models.common"

    class _Seg:
        def __init__(self, type_, data):
            self.type = type_
            self.data = data

    class _Msg(list):
        def __init__(self, segs):
            super().__init__(segs)

    # 图片段 / 文字段的构造器（只造 _official_text 与 _has_image 会读的字段）
    def img_seg():
        return _Seg("image", {"url": "https://example.invalid/a.png"})

    def txt_seg(t):
        return _Seg("text", {"text": t})

    # 真实 _peek_riven_wait 挂到假包上（含真实的两张预约表）
    gt_mod = sys.modules["_t_pkg.game_tools"]
    gt_mod.time = time
    gt_mod._riven_wait = {}
    gt_mod._riven_full_wait = {}
    gt_mod._RIVEN_WAIT_TTL = 90.0
    _exec_funcs(_GT, ("_peek_riven_wait",), gt_mod.__dict__)
    # is_game_command 是判断「免前缀口令」的整张词表，与本 bug 无关，
    # 这里只按「紫卡分析」整句给最小替身，避免把 game_tools 整包拉起来。
    gt_mod.is_game_command = lambda t: t.strip() in ("紫卡分析",)

    logs = []

    def jlog(event, **kw):
        logs.append(event)
        return event

    ns = {"GroupMessageCreateEvent": GroupMessageCreateEvent,
          "C2CMessageCreateEvent": C2CMessageCreateEvent,
          "GroupAtMessageCreateEvent": GroupAtMessageCreateEvent,
          "log": types.SimpleNamespace(warning=lambda *a, **k: None,
                                       info=lambda *a, **k: None),
          "jlog": jlog, "__package__": "_t_pkg.game_tools"}
    _exec_funcs(_OB, ("_official_text", "_has_image", "_official_wait_key",
                      "_is_warframe_command"), ns)
    gate = ns["_is_warframe_command"]

    def group_ev(member="U1", group="G1", segs=()):
        ev = GroupMessageCreateEvent(author=_Author(member=member),
                                     group_openid=group)
        ev.get_message = lambda: _Msg(list(segs))
        return ev

    def c2c_ev(user="U1", segs=()):
        ev = C2CMessageCreateEvent(author=_Author(user_openid=user))
        ev.get_message = lambda: _Msg(list(segs))
        return ev

    def at_ev(member="U1", group="G1", segs=()):
        ev = GroupAtMessageCreateEvent(author=_Author(member=member),
                                       group_openid=group)
        ev.get_message = lambda: _Msg(list(segs))
        return ev

    def wait_key(member="U1", group="G1"):
        return ("group_%d" % pseudo_id("official:g:" + group),
                pseudo_id("official:u:" + member))

    # D1 无预约：非 AT 群纯图仍必须静默（防刷屏不许回退）
    ok(gate(group_ev(segs=[img_seg()])) is False, "D1 无预约的非 AT 纯图仍静默")

    # D2 本次修复：预约窗口内 → 放行
    gt_mod._riven_wait[wait_key()] = time.time() - 5
    ok(gate(group_ev(segs=[img_seg()])) is True, "D2 预约窗口内放行 ← 本次修复")
    ok(wait_key() in gt_mod._riven_wait, "D3 门禁只读，预约未被消费")

    # D4 别人的预约不借光（上界：不能因为「群里有人预约」就全放行）
    ok(gate(group_ev(member="U2", segs=[img_seg()])) is False, "D4 别人的预约不借光")

    # D5 过期不放行
    gt_mod._riven_wait[wait_key()] = time.time() - 120
    ok(gate(group_ev(segs=[img_seg()])) is False, "D5 过期预约不放行")

    # D6 「紫卡全面」预约同样生效
    gt_mod._riven_wait.clear()
    gt_mod._riven_full_wait[wait_key()] = time.time() - 5
    ok(gate(group_ev(segs=[img_seg()])) is True, "D6 「紫卡全面」预约也放行")
    gt_mod._riven_full_wait.clear()

    # D7 原有放行路径零回退：@ 图 / 私聊图 / 文字口令
    ok(gate(at_ev(segs=[img_seg()])) is True, "D7 @机器人 + 图仍放行")
    ok(gate(c2c_ev(segs=[img_seg()])) is True, "D8 私聊 + 图仍放行")
    ok(gate(group_ev(segs=[txt_seg("紫卡分析")])) is True, "D9 纯文字口令仍放行")

    # D10 预约不该让「不带图的无关消息」被 warframe 吞掉
    ok(gate(group_ev(segs=[txt_seg("今天天气不错")])) is False,
       "D10 有预约但不带图 → 仍静默（不扩大误吞）")

    # D11 全空消息
    ok(gate(group_ev(segs=[])) is False, "D11 空消息仍静默")

    # D12 命中路径有可观测留痕（下次线上再查有据）
    ok("gt_official_riven_wait_hit" in logs, "D12 放行留痕", str(logs))


# ---------------------------------------------------------------------------
# E. 下载失败不许静默（预约命中但图取不到，必须显式回话）
# ---------------------------------------------------------------------------
def section_no_silent_fail():
    src = _GT.read_text(encoding="utf-8")
    tree = ast.parse(src)
    fn = next((n for n in tree.body
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and n.name == "_handle"), None)
    ok(fn is not None, "E1 找到 _handle")
    if fn is None:
        return

    # 找到「要分析 + 没图」的守卫 if（2026-12-09 从 `_pending or _full_pending`
    # 放宽到 `_trigger`：@机器人+图 下载失败同样不能静默）。
    # 测试里 `not data` 是 UnaryOp(Not, Name)，源码字符串搜不到，按 AST 形状判。
    def _is_not_data(node) -> bool:
        return (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not)
                and isinstance(node.operand, ast.Name) and node.operand.id == "data")

    guard = None
    for n in ast.walk(fn):
        if not isinstance(n, ast.If):
            continue
        if "_trigger" in ast.dump(n.test) and any(
                _is_not_data(x) for x in ast.walk(n.test)):
            guard = n
            break
    ok(guard is not None, "E2 存在「要分析但没图」的守卫")
    if guard is None:
        return
    body = ast.dump(ast.Module(body=guard.body, type_ignores=[]))
    ok("send" in body, "E3 守卫内必须回话（不许静默）")
    ok("Return" in body, "E4 回话后 return，不落到静默缓存分支")
    ok("紫卡截图没取到" in src, "E5 回话文案存在且明确（可让用户重发）")
    ok("_riven_recall_queue" in body,
       "E5b 回话前先撤掉「正在识别」，别让两条叠在群里")

    # E6 留痕：失败要能查
    ok("gt_riven_wait_img_missing" in src, "E6 失败有日志留痕")


if __name__ == "__main__":
    print("== A. 门禁源码契约 ==")
    section_gate_source()
    print("== B. _peek_riven_wait 行为 ==")
    section_peek()
    print("== C. _official_wait_key 同源 ==")
    section_key()
    print("== D. 门禁真身端到端 ==")
    section_gate_end_to_end()
    print("== E. 下载失败不静默 ==")
    section_no_silent_fail()
    print("\n%d PASS / %d FAIL" % (_P, _F))
    sys.exit(1 if _F else 0)
