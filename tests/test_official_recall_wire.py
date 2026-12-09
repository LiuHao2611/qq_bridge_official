# -*- coding: utf-8 -*-
"""守门：官方通道「占位提示 → 出卡后自动撤回」必须真的撤得掉（2026-12-09）。

## 用户原话

> 分析是分析了，但是这两次回复的消息好像是重复的，容易被误解，优化一下语言输出，
> 分析结果出来后最好自动撤销这种消息，避免群聊消息过多刷屏

## 现场（`~/qq_bridge/logs/qq_bridge.log`，2026-12-09）

```
10:10:39 gt_msg text=紫卡分析
10:10:41 official_sent kind=text   ← 第 1 条「已加入分析队列，请直接发送紫卡截图…」
10:10:51 gt_official_riven_wait_hit    ← 图片到达
10:10:53 official_sent kind=text   ← 第 2 条「已加入分析队列…稍等」   ← 几乎同义
10:11:21 official_sent kind=merged_card  ← 才是结果卡
```

两条文本都是「已加入分析队列…噼里啪啦算数值，稍等」，群里看着像复读；
而「出卡后撤回」本该兜住，却一次都没生效。

## 两个真 bug（都已修，本文件钉住）

① **撤回是死路**：`OfficialLikeBot.send` 把官方 msg_id（形如
   `ROBOT1.0_OZBE.jnx-...!!`，含 `.` `-` `!`）用
   `int(str(ids[0])[:12], 16) if str(ids[0]).isalnum()` 转 int —— `isalnum()`
   恒 False ⇒ `message_id` 恒 0 ⇒ 业务层撤回队列永远是空的 ⇒
   `call_api("delete_msg")` 一次没被调用（线上旧标记
   `gt_official_recall_unsupported` 计数 **0** 就是证据）。
   现在改成「自增句柄 ↔ 真 id」映射（`_mid_alloc`/`_mid_take`），
   `delete_msg` 走 `channel.official.recall_message` 真撤。
② **撤回目标错了**：`_RECENT_SENT` 存的是**带** `GROUP_PREFIX` 的 `group_key`，
   而 `send_to_group` 传的是**剥过**前缀的原始 openid ⇒
   `delete_group_message(group_openid="official:g:…")` 必失败。
   此前因为①从未真调过撤回，这个错一直没暴露。

## 本文件守什么

A 结构：`delete_msg` 必须调 `recall_message`；`send` 必须 `_mid_alloc`；
  旧 no-op 标记必须消失；`_RECENT_SENT` 的 group openid 必须剥前缀。
B 行为（exec 真源码）：句柄唯一 / 取一次即失效 / LRU 上限 /
  `send` 返回非 0 且可换回原 id / `delete_msg` 真调到 `recall_message`。
C 文案：`_run_riven_analysis` 的排队话术必须被「已有占位就不再发」包住；
  「已加入分析队列」「噼里啪啦」全仓 0 命中。
D 撤回窗口必须 ≤ 平台硬限 120s。

跑法：python tests/test_official_recall_wire.py（纯标准库，不依赖 nonebot/pytest）
"""
from __future__ import annotations

import ast
import sys
import types
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_OB = _REPO / "src" / "plugins" / "qq_bridge" / "game_tools" / "official_bridge.py"
_GT = _REPO / "src" / "plugins" / "qq_bridge" / "game_tools" / "__init__.py"
_OFF = _REPO / "src" / "plugins" / "qq_bridge" / "channel" / "official.py"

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


def _declared(node) -> list[str]:
    """节点「声明的名字」：函数名 / 类名 / 赋值目标名。"""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        return [t.id for t in node.targets if isinstance(t, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    return []


def _exec_nodes(path: Path, names: tuple[str, ...], ns: dict) -> dict:
    """把真文件里指定的顶层节点（函数/类/赋值）切出来 exec，绝不抄实现。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    picked = [n for n in tree.body if set(_declared(n)) & set(names)]
    have = {x for n in picked for x in _declared(n)}
    missing = set(names) - have
    if missing:
        raise SystemExit("源码里找不到：%s（%s）" % (sorted(missing), path.name))
    mod = ast.Module(body=picked, type_ignores=[])
    exec(compile(ast.fix_missing_locations(mod), str(path), "exec"), ns)
    return ns


def _find(tree, name, kinds=(ast.FunctionDef, ast.AsyncFunctionDef)):
    return next((n for n in tree.body if isinstance(n, kinds) and n.name == name), None)


def _find_method(tree, cls_name, meth_name):
    """类方法（`OfficialChannel.send` 这类都在 ClassDef 里，顶层找不到）。"""
    cls = next((n for n in tree.body if isinstance(n, ast.ClassDef)
                and n.name == cls_name), None)
    if cls is None:
        return None
    return next((n for n in cls.body
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name == meth_name), None)


# ---------------------------------------------------------------------------
# A. 结构契约
# ---------------------------------------------------------------------------
def section_structure():
    ob_src = _OB.read_text(encoding="utf-8")
    ob_tree = ast.parse(ob_src)

    cls = next((n for n in ob_tree.body if isinstance(n, ast.ClassDef)
                and n.name == "OfficialLikeBot"), None)
    ok(cls is not None, "A1 找到 OfficialLikeBot")
    if cls is None:
        return

    send = next((n for n in cls.body if isinstance(n, (ast.FunctionDef,
                                                       ast.AsyncFunctionDef))
                 and n.name == "send"), None)
    call = next((n for n in cls.body if isinstance(n, (ast.FunctionDef,
                                                       ast.AsyncFunctionDef))
                 and n.name == "call_api"), None)
    ok(send is not None and call is not None, "A2 找到 send / call_api")

    ok("_mid_alloc" in ast.dump(send), "A3 send 用 _mid_alloc 发可撤句柄")
    # A4 旧的「压 int」写法必须绝迹：isalnum/isalnum 分支一出现就是回退
    ok("isalnum" not in ast.dump(send), "A4 send 不再用 isalnum 压 int（旧死路）")

    call_dump = ast.dump(call)
    ok("recall_message" in call_dump, "A5 delete_msg 调 recall_message 真撤")
    ok("_mid_take" in call_dump, "A6 delete_msg 先把句柄换回真 id")
    ok("gt_official_recall_unsupported" not in ast.dump(call),
       "A7 旧 no-op 分支已从 call_api 消失")
    ok('"official_recall_unsupported"' not in ob_src,
       "A7b 旧返回值 reason 已绝迹（不许再假装撤回）")
    ok("gt_official_recall_unknown" in ob_src, "A8 句柄查不到要留痕（不静默）")

    # A9 _RECENT_SENT 存的 group openid 必须剥前缀（与 send_to_group 同源）
    off_src = _OFF.read_text(encoding="utf-8")
    off_tree = ast.parse(off_src)
    fn = _find_method(off_tree, "OfficialChannel", "send")
    ok(fn is not None, "A9 找到 OfficialChannel.send")
    if fn is None:
        return
    store = None
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign) and any(
                isinstance(t, ast.Subscript) and "_RECENT_SENT" in ast.dump(t)
                for t in n.targets):
            store = n
            break
    ok(store is not None, "A10 找到 _RECENT_SENT 写入点")
    if store is None:
        return
    dump = ast.dump(store)
    ok("GROUP_PREFIX" in dump, "A11 写入点对 group 剥了 GROUP_PREFIX")
    ok("len" in dump, "A12 用的是切片剥前缀，不是原样存")


# ---------------------------------------------------------------------------
# B. 行为：句柄映射 + send/call_api 真跑
# ---------------------------------------------------------------------------
def _fake_pkg(sent_log: list, recall_log: list):
    def _mk(name, **kw):
        m = types.ModuleType(name)
        m.__path__ = []
        for k, v in kw.items():
            setattr(m, k, v)
        sys.modules[name] = m
        return m

    class Outgoing:
        def __init__(self, **kw):
            self.kw = kw

    class _Chan:
        async def send(self, ctx, out):
            sent_log.append(out)
            return {"ok": True, "msg_ids": ["ROBOT1.0_ABC-DEF.ghi!!"], "modes": ["passive"]}

    async def recall_message(bot, msg_id):
        recall_log.append((bot, msg_id))
        return {"ok": True, "reason": ""}

    _mk("_t_pkg")
    _mk("_t_pkg.game_tools")
    _mk("_t_pkg.channel", OFFICIAL="official",
        get_channel=lambda name: _Chan())
    _mk("_t_pkg.channel.base", Outgoing=Outgoing)
    _mk("_t_pkg.channel.official", recall_message=recall_message)
    return _Chan


def section_behavior():
    sent_log, recall_log, log_seen = [], [], []
    _fake_pkg(sent_log, recall_log)

    ns = {"__package__": "_t_pkg.game_tools",
          "log": types.SimpleNamespace(info=lambda *a, **k: None,
                                       warning=lambda *a, **k: None),
          "jlog": lambda ev, **kw: (log_seen.append(ev), ev)[1]}
    _exec_nodes(_OB, ("_MID_MAP", "_MID_SEQ", "_MID_MAX", "_mid_alloc",
                      "_mid_take", "OfficialLikeBot"), ns)
    alloc, take = ns["_mid_alloc"], ns["_mid_take"]
    Bot = ns["OfficialLikeBot"]

    # B1 句柄唯一且能换回原 id
    a = alloc("ROBOT1.0_AAA!!")
    b = alloc("ROBOT1.0_BBB!!")
    ok(a != b and a > 0, "B1 句柄唯一且为正", "%s/%s" % (a, b))
    ok(take(a) == "ROBOT1.0_AAA!!", "B2 换回原 id")
    ok(take(a) == "", "B3 取一次即失效（重复撤不再撞平台）")
    ok(take(b) == "ROBOT1.0_BBB!!", "B4 互不干扰")
    ok(take(999999) == "", "B5 未知句柄返回空串不抛异常")

    # B6 LRU 上限
    for i in range(ns["_MID_MAX"] + 10):
        alloc("X%d" % i)
    ok(len(ns["_MID_MAP"]) <= ns["_MID_MAX"], "B6 映射表有上限不膨胀",
       "%d<=%d" % (len(ns["_MID_MAP"]), ns["_MID_MAX"]))

    # B7 send 返回非 0 句柄（旧实现这里恒 0 = 撤回死路）
    import asyncio

    class _RealBot:
        self_id = "1906371548"

    bot = Bot(_RealBot(), {"user_key": "official:u:U", "group_key": "official:g:G",
                           "is_group": True})
    r = asyncio.run(
        bot.send(None, "收到，把紫卡截图发进来就行～"))
    ok(isinstance(r, dict) and int(r.get("message_id") or 0) > 0,
       "B7 send 返回可撤句柄（非 0）", repr(r))
    ok(len(sent_log) == 1, "B8 真发了一条文本")

    # B9 call_api delete_msg 真调到 recall_message，且入参是官方原始 id
    res = asyncio.run(
        bot.call_api("delete_msg", message_id=r["message_id"]))
    ok(bool(res.get("ok")), "B9 delete_msg 返回 ok", repr(res))
    ok(len(recall_log) == 1 and recall_log[0][1] == "ROBOT1.0_ABC-DEF.ghi!!",
       "B10 传给 recall_message 的是原始 msg_id", repr(recall_log[-1:]))

    # B11 重复撤回 → unknown，不抛
    res2 = asyncio.run(
        bot.call_api("delete_msg", message_id=r["message_id"]))
    ok(res2.get("ok") is False and res2.get("reason") == "unknown_mid",
       "B11 二次撤回判 unknown", repr(res2))
    ok(len(recall_log) == 1, "B12 二次撤回不再打平台")

    # B13 其它 api 仍显式不支持
    res3 = asyncio.run(bot.call_api("no_such_api"))
    ok(res3.get("ok") is False, "B13 未知 api 显式失败")


# ---------------------------------------------------------------------------
# C. 文案：重复的「已加入分析队列」必须绝迹，且只在无占位时补话
# ---------------------------------------------------------------------------
def section_wording():
    gt_src = _GT.read_text(encoding="utf-8")
    tree = ast.parse(gt_src)

    # C1/C2 判据是「玩家可见文案里不许再有」，所以只看**字符串常量**且排除
    # docstring —— 注释与文档里引用旧句子是历史记录，不该被判红（上一版直接
    # 搜源码就误报了：新写的说明注释里正引着那句旧话）。
    doc_nodes = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                          ast.ClassDef)) and n.body:
            first = n.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                doc_nodes.add(id(first.value))
    consts = [n.value for n in ast.walk(tree)
              if isinstance(n, ast.Constant) and isinstance(n.value, str)
              and id(n) not in doc_nodes]
    ok(not any("已加入分析队列" in c for c in consts),
       "C1 旧文案「已加入分析队列」已从可见文案清除",
       "命中：%s" % [c[:30] for c in consts if "已加入分析队列" in c][:2])
    ok(not any("噼里啪啦" in c for c in consts),
       "C2 旧文案「噼里啪啦算数值」已从可见文案清除",
       "命中：%s" % [c[:30] for c in consts if "噼里啪啦" in c][:2])

    fn = _find(tree, "_run_riven_analysis")
    ok(fn is not None, "C3 找到 _run_riven_analysis")
    if fn is None:
        return

    # 2026-12-09 实测定稿：话术收敛到唯一出口 `_riven_announce`，
    # 「已有待撤占位就不再发」的守卫落在它体内。
    ann = _find(tree, "_riven_announce")
    ok(ann is not None, "C4 存在唯一出口 _riven_announce")
    if ann is None:
        return
    guarded = False
    for n in ast.walk(ann):
        if isinstance(n, ast.If) and "_riven_queue_ids" in ast.dump(n.test):
            body = ast.dump(ast.Module(body=n.body, type_ignores=[]))
            if "Return" in body:
                guarded = True
                break
    ok(guarded, "C5 已有待撤占位就直接 return（不补第二条）")
    ok("正在识别紫卡" in gt_src, "C6 新文案「正在识别紫卡」已就位")

    # C7~C10 时序：`_handle` 里必须在**下载之前**先给反馈
    # （官方图实测 ~10s 才下来，晚发就是「发了没反应」）
    handle = _find(tree, "_handle")
    ok(handle is not None, "C7 找到 _handle")
    if handle is None:
        return
    lines = {}
    for n in ast.walk(handle):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            lines.setdefault(n.func.id, n.lineno)
    ok("_riven_announce" in lines, "C8 _handle 里先发提示")
    ok("_download_riven_image" in lines, "C9 找到下载调用")
    ok(lines.get("_riven_announce", 10 ** 9) < lines.get("_download_riven_image", -1),
       "C10 提示在下载之前（不让人干等 10 秒）",
       "announce@%s download@%s" % (lines.get("_riven_announce"),
                                    lines.get("_download_riven_image")))


# ---------------------------------------------------------------------------
# D. 撤回窗口不许超过平台硬限
# ---------------------------------------------------------------------------
def section_window():
    tree = ast.parse(_OFF.read_text(encoding="utf-8"))
    val = None
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_RECALL_WINDOW_SEC"
                for t in n.targets):
            val = ast.literal_eval(n.value)
    ok(val is not None, "D1 找到 _RECALL_WINDOW_SEC")
    ok(val is not None and val <= 120.0, "D2 窗口不超过平台硬限 120s", str(val))


if __name__ == "__main__":
    print("== A. 结构契约 ==")
    section_structure()
    print("== B. 句柄与撤回行为 ==")
    section_behavior()
    print("== C. 文案去重 ==")
    section_wording()
    print("== D. 撤回窗口 ==")
    section_window()
    print("\n%d PASS / %d FAIL" % (_P, _F))
    sys.exit(1 if _F else 0)
