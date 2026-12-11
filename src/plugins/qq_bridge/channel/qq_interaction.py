# -*- coding: utf-8 -*-
"""QQ 官方「消息按钮点击」回调（2026-11-11，仅官方副本）。

流程（腾讯官方文档 bot.q.qq.com/.../msg-btn.html + overview.html）：
  1. 机器人下发带 keyboard 的消息（见 qq_keyboard.py / official.py::send）；
  2. 用户点按钮 → 平台推 ``INTERACTION_CREATE`` 事件，``data.resolved.button_data``
     带回我们预设的口令（如 "赏金"）；
  3. 本模块捕获事件 → 用 button_data 构造与「用户手打口令」完全相同的 ctx +
     伪事件 → 复用 ``official_bridge.dispatch_normalized`` 走同一套 warframe
     /二游/小游戏分发与出图 → 按钮点击与手打口令行为零分叉。

⚠️ 官方文档：指令回调类场景需在 3 秒内 ``PUT /interactions/{id}`` 响应，否则超时。
   本模块 **后台调度** ack（best-effort，2026-11-27 起不再串行 await）——冷 DNS 下
   put_interaction 会卡 5s，串行 await 曾把按钮回复整体拖慢（线上 23:11 铁证）。
   ack 与业务无数据依赖，放后台跑，业务立即继续；即便 ack 不可用/失败也不影响
   消息照常发出。ack 失败只记日志，绝不阻断。

降级：回调解析/分发任何异常都只记日志（CLOSE-02 记全不静默吞），绝不让一个坏
按钮拖垮官方 Bot 的事件循环。
"""
from __future__ import annotations

import asyncio
import time
from typing import Any

from ..config import get_logger, jlog

log = get_logger()

#: 后台 ACK task 的强引用集合（防 GC：asyncio 只弱引用 task，无引用会在跑到
#: 网络 I/O 前被回收，导致 ACK 从未发出）。done_callback 里消费异常，避免
#: "Task exception was never retrieved" 刷屏。
_ack_tasks: set["asyncio.Task"] = set()

_INTERACTION_AVAILABLE = False
QQBot = None       # type: ignore[assignment,misc]
QQEvent = None     # type: ignore[assignment,misc]
try:
    from nonebot.adapters.qq import Bot as QQBot       # noqa: PLC0415
    from nonebot.adapters.qq import Event as QQEvent   # noqa: PLC0415
    from nonebot.adapters.qq.event import InteractionCreateEvent as _InteractionEvent

    _INTERACTION_AVAILABLE = True
except Exception:  # noqa: BLE001 — 适配器缺该事件时整个模块静默不注册
    _InteractionEvent = None  # type: ignore[assignment,misc]
    QQBot = None
    QQEvent = None

_matcher = None


class _PseudoAuthor:
    """交互事件 -> 伪 author（OfficialLikeEvent/normalize 只读 member_openid）。"""

    def __init__(self, member_openid: str, user_openid: str = ""):
        self.member_openid = member_openid
        self.user_openid = user_openid or member_openid


class _PseudoMessageEvent:
    """交互事件 -> 伪官方 GroupMessageCreateEvent 最小契约。

    ``OfficialLikeEvent`` 只依赖：get_message()/to_me/__getattr__ 透传
    (id/author/group_openid)。这里补齐，让按钮点击复用同一适配器，零业务分叉。
    """

    channel = "official"
    _gt_source = "button"  # 供 dispatch_normalized 日志区分来源

    def __init__(self, cmd: str, group_openid: str, member_openid: str,
                 msg_id: str, self_id: str):
        from ..game_tools.official_bridge import _OBMessage, _OBState

        segs = _OBMessage()
        segs.append(_OBState("text", {"text": cmd}))
        self._segments = segs
        self.group_openid = group_openid
        self.author = _PseudoAuthor(member_openid)
        self.id = msg_id or ""
        self.self_id = str(self_id or "")
        self.to_me = True
        # 供 _to_ob_segments / _official_text 迭代 get_message()
        self._msg = segs

    def get_message(self):
        return self._msg

    def get_plaintext(self) -> str:
        return self._segments.get_plaintext()

    def is_tome(self) -> bool:
        return True

    def get_type(self) -> str:
        return "message"

    def get_event_name(self) -> str:
        return "ButtonInteractionAsMessage"


def _button_cmd(event: Any) -> str:
    """从 INTERACTION_CREATE 事件取按钮口令（data.resolved.button_data）。"""
    try:
        data = getattr(event, "data", None)
        resolved = getattr(data, "resolved", None) if data is not None else None
        return str(getattr(resolved, "button_data", "") or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def is_interaction_event(event: QQEvent) -> bool:
    """rule：只处理官方 INTERACTION_CREATE，NapCat/其它事件立即放行。

    ⚠️ 参数注解必须是官方 `Event` 具体类（不能是 `Any`）：NoneBot 的 Rule 靠
    参数类型注入事件实例，`Any` 会抛 `ValueError: Unknown parameter`（与
    official_bridge._is_warframe_command 同款坑，2026-11-11 实测）。
    注解为官方 Event 基类后，NapCat 的 OneBot 事件因类型不匹配被自动跳过，
    天然隔离，无需再手写 adapter 守卫。
    """
    if not _INTERACTION_AVAILABLE:
        return False
    return isinstance(event, _InteractionEvent)


_ack_http: Any = None


def _ack_http_client():
    """直连 ACK 的持久 httpx 客户端（短超时；连接池复用，避免冷连接）。"""
    global _ack_http
    import httpx  # noqa: PLC0415

    if _ack_http is None or _ack_http.is_closed:
        _ack_http = httpx.AsyncClient(
            timeout=httpx.Timeout(2.5, connect=2.0),
            limits=httpx.Limits(max_connections=4, keepalive_expiry=300.0),
        )
    return _ack_http


async def _direct_ack(bot: Any, interaction_id: str) -> None:
    """绕过适配器慢路径，直接 PUT /interactions/{id}（2.5s 超时）。"""
    base = str(bot.adapter.get_api_base()).rstrip("/")
    headers = await bot.get_authorization_header()
    r = await _ack_http_client().put(
        "%s/interactions/%s" % (base, interaction_id),
        headers=headers, json={"code": 0},
    )
    if not (200 <= r.status_code < 300):
        raise RuntimeError("http_%d" % r.status_code)


async def _ack_interaction(bot: Any, event: Any) -> None:
    """在 3 秒内 ack 平台交互（PUT /interactions/{id}）；失败记日志不静默吞。

    ⚠️ 2026-11-11 真实群实测踩坑：nonebot-adapter-qq 1.7.2 的
    ``Bot.put_interaction(interaction_id, code)`` 的 ``code`` 是**必填**
    关键字参数（``Literal[0..5]``）。旧代码只传 ``interaction_id`` →
    抛 ``TypeError: missing 1 required keyword-only argument: 'code'`` →
    ACK 从未发出 → 客户端显示「请求第三方失败」。``code=0`` = 回执成功。
    """
    iid = str(getattr(event, "id", "") or "")
    if not iid:
        log.warning(jlog("official_interaction_ack_no_id"))
        return
    fn = getattr(bot, "put_interaction", None)
    if not callable(fn):
        # 1.7.2 已有 put_interaction；若换成没有该 API 的适配器，记全后仍继续发业务
        log.warning(jlog("official_interaction_ack_unsupported",
                         note="adapter has no put_interaction; send still proceeds"))
        return
    t0 = time.time()
    tasks: list[asyncio.Task] = []
    errs: list[str] = []
    # 适配器路径 + 直连快路径并行：线上 01:06 适配器 put_interaction 卡 5s 才
    # NetworkError，客户端 3s 窗口已过；直连用独立短超时连接池抢在窗口内回执。
    try:
        tasks.append(asyncio.create_task(fn(interaction_id=iid, code=0),
                                         name="ack-adapter"))
    except Exception as e:  # noqa: BLE001
        errs.append("adapter:%s" % type(e).__name__)
    try:
        tasks.append(asyncio.create_task(_direct_ack(bot, iid), name="ack-direct"))
    except Exception as e:  # noqa: BLE001
        errs.append("direct:%s" % type(e).__name__)
    if not tasks:
        log.warning(jlog("official_interaction_ack_failed", api="put_interaction",
                         error="NoTask", detail=";".join(errs)[:160],
                         duration_ms=int((time.time() - t0) * 1000)))
        return
    done, pending = await asyncio.wait(tasks, timeout=2.8,
                                       return_when=asyncio.FIRST_COMPLETED)
    ok = False
    for t in done:
        try:
            await t
            ok = True
        except Exception as e:  # noqa: BLE001
            errs.append("%s:%s" % (t.get_name(), type(e).__name__))
    for t in pending:
        t.cancel()
    if ok:
        log.info(jlog("official_interaction_ack_ok", interaction_id=iid[:16],
                      duration_ms=int((time.time() - t0) * 1000),
                      via=",".join(t.get_name() for t in done if not t.cancelled())))
    else:
        log.warning(jlog("official_interaction_ack_failed", api="put_interaction",
                         error="NetworkError" if errs else "Timeout",
                         detail=";".join(errs)[:160],
                         duration_ms=int((time.time() - t0) * 1000)))


def _schedule_ack(bot: Any, event: Any) -> None:
    """后台调度 ACK，**绝不阻塞业务回复**（2026-11-27 慢回复优化）。

    🔴 线上铁证：23:11:08 ``official_interaction_ack_failed``（冷 DNS 卡 5s）
    → 23:11:13 业务才开始 ``official_send_connect_retry`` —— 串行 await ACK
    把按钮点击的回复硬拖了 5s。ACK 只是告诉平台「收到点击」，与业务回复无
    数据依赖，且失败已被 ``_ack_interaction`` 内部吞掉记日志。故放后台跑，
    业务立即继续构造 ctx + 分发 + 发送。

    asyncio 只弱引用 task，必须把 task 存进模块级集合保持强引用，否则可能在
    进入网络 I/O 前被 GC、ACK 从未真正发出（客户端 loading 转圈）。
    """
    try:
        task = asyncio.create_task(_ack_interaction(bot, event),
                                   name="official-interaction-ack")

        def _done(t: "asyncio.Task") -> None:
            _ack_tasks.discard(t)
            # 消费异常，避免 "Task exception was never retrieved"（防御性；
            # _ack_interaction 内部已 catch 所有异常，正常不会走到）
            if not t.cancelled():
                exc = t.exception()
                if exc is not None:
                    log.warning(jlog("official_interaction_ack_task_error",
                                     error=type(exc).__name__, detail=str(exc)[:160]))

        _ack_tasks.add(task)
        task.add_done_callback(_done)
    except RuntimeError as e:  # 无运行中事件循环（离线单测等）
        log.warning(jlog("official_interaction_ack_schedule_failed",
                         error=type(e).__name__, detail=str(e)[:120]))


async def handle_interaction(bot: QQBot, event: QQEvent) -> None:  # type: ignore[valid-type]
    """按钮点击入口：解析口令 → 构造完整 ctx → 复用 warframe 分发 → 出图/回复。

    ⚠️ 参数注解必须是官方 Bot/Event 具体类（不能是 `Any`）：NoneBot 靠类型
    注入，`Any` 会抛 `ValueError: Unknown parameter bot`，handler 直接注册失败。
    与 official_bridge._handle_official_warframe 的注解完全一致。
    """
    from ..channel import OFFICIAL, get_channel
    from ..game_tools.official_bridge import dispatch_normalized

    cmd = _button_cmd(event)
    if not cmd:
        log.warning(jlog("official_button_empty_data", event_id=str(getattr(event, "id", ""))))
        return

    # 交互事件字段（官方模型 ButtonInteraction / InteractionCreateEvent）：
    #   chat_type=1 群（group_openid + group_member_openid）、2 单聊（user_openid）、
    #   0 频道（本项目群机器人不处理）。见 nonebot-adapter-qq 1.7.2 event.py
    #   InteractionCreateEvent.get_session_id()：chat_type=2 → friend_{user_openid}。
    chat_type = int(getattr(event, "chat_type", 0) or 0)
    group_openid = str(getattr(event, "group_openid", "") or "")
    member_openid = str(getattr(event, "group_member_openid", "") or "")
    user_openid = str(getattr(event, "user_openid", "") or "")
    is_group = chat_type == 1 and bool(group_openid)
    is_c2c = chat_type == 2 and bool(user_openid)
    if not (is_group or is_c2c):
        # 2026-12-01 修「私聊按钮点了没反应」：此前非群一律 return，单聊按钮全哑。
        # 官方模型单聊按钮事件带 user_openid（chat_type=2），按 C2C ctx 走同一分发链路。
        # 仅频道(chat_type=0)/字段不全才跳过。
        log.info(jlog("official_button_unsupported_chat", chat_type=chat_type, cmd=cmd))
        return

    # ack 尽力而为：**后台调度，绝不 await**（2026-11-27 慢回复优化）。
    # 冷 DNS 下 put_interaction 会卡 5s，串行 await 会把业务回复一起拖慢；
    # ACK 与业务无数据依赖，放后台跑，业务立即继续。详见 _schedule_ack 注释。
    _schedule_ack(bot, event)

    # 构造与 normal 消息一致的完整 ctx（GROUP_PREFIX/USER_PREFIX 与 official.py 同源）。
    # 2026-12-01：群/私聊只差 actor_openid 来源与 group_key 是否为空；其余（被动
    # 回复凭据、event_id、mode 锁定）完全复用同一链路，业务零分叉。
    from .base import make_ctx  # noqa: PLC0415
    from .official import GROUP_PREFIX, USER_PREFIX  # noqa: PLC0415

    actor_openid = member_openid if is_group else user_openid
    full_group_key = (GROUP_PREFIX + group_openid) if is_group else ""

    # 2026-11-11 修复 40034105「主动消息失败，无权限」：INTERACTION_CREATE
    # 没有原消息 msg_id，旧代码塞 event.id 当 msg_id 且 ts=0 → passive_ok=False
    # → 按钮触发的回复走主动消息 → 个人主体无主动发言权限被拒。官方正确做法：
    # 用交互事件自带的 event_id（形如 INTERACTION_CREATE:<uuid>）做**被动回复**，
    # 适配器 send_to_group/send_to_c2c 原生支持 event_id 参数。事件 id 不是 msg_id。
    event_id = str(getattr(event, "event_id", "") or "")
    full_ctx = make_ctx(
        OFFICIAL,
        user_key=USER_PREFIX + actor_openid,
        group_key=full_group_key,
        user_id=0,
        group_id=0,
        self_id=str(getattr(bot, "self_id", "") or ""),
        is_group=is_group,
        at_bot=True,
        reply_ref={
            "event_id": event_id,   # 被动回复凭据（按钮点击的官方正确通道）
            "msg_id": "",            # 交互事件无原消息 msg_id，不再误填
            "ts": time.time(),      # 让 passive_ok=True，走被动回复不占主动额度
        },
    )
    pseudo = _PseudoMessageEvent(
        cmd=cmd, group_openid=group_openid, member_openid=actor_openid,
        msg_id=str(getattr(event, "id", "") or ""),
        self_id=str(getattr(bot, "self_id", "") or ""),
    )
    # reply_ref.ts=0 → passive_ok=False → 按钮触发的回复走主动消息（占日额度），
    # 这是平台限制：INTERACTION_CREATE 没有原消息 msg_id 可做被动回复。
    # 2026-11-16：斗破卡片按钮（data 为斗破中文口令，如 人物/修炼/异火）。
    # 这些口令 game_tools 不认识，原样走 dispatch_normalized 会「点了没反应」。
    # 委托斗破专用分发：复用同一套 commands.cmd_* + OfficialChannel.send
    # （event_id 被动回复、模式锁定 doupo），业务零分叉、NapCat 零影响。
    # 判定用 doupo_buttons.ALL_BUTTON_CMDS（AST 派生真实口令集，零编造）。
    try:
        from ...doupo.button_dispatch import (  # noqa: PLC0415
            dispatch_button as _doupo_dispatch,
            dispatch_custom as _doupo_custom_dispatch,
            dispatch_page as _doupo_page_dispatch,
            dispatch_quiz as _doupo_quiz_dispatch,
            parse_custom_cmd as _parse_custom_cmd,
            parse_page_cmd as _parse_page_cmd,
            parse_quiz_cmd as _parse_quiz_cmd,
        )
        from .doupo_buttons import ALL_BUTTON_CMDS as _DOUPO_CMDS  # noqa: PLC0415

        # 2026-11-16 有奖竞猜选项按钮：data = doupo:quiz:<token>:<idx>，先于静态
        # 口令判定（它不是 canonical 口令，不在 ALL_BUTTON_CMDS）。判定/发奖走
        # commands.cmd_answer_quiz，答对方得奖、一次性消费。
        if _parse_quiz_cmd(cmd) is not None:
            from .base import attach_official_ctx, detach_official_ctx  # noqa: PLC0415

            token_q = attach_official_ctx(full_ctx)
            try:
                handled = await _doupo_quiz_dispatch(bot, full_ctx, cmd)
            finally:
                detach_official_ctx(token_q)
            log.info(jlog("official_doupo_quiz_dispatch", handled=bool(handled)))
            return

        # 2026-11-16 炼药丹方卡翻页按钮：data = doupo:page:<n>，先于静态口令判定。
        # 渲染目标页炼药卡并挂新页按钮，业务零分叉（card.render_recipes）。
        if _parse_page_cmd(cmd) is not None:
            from .base import attach_official_ctx, detach_official_ctx  # noqa: PLC0415

            token_pg = attach_official_ctx(full_ctx)
            try:
                handled = await _doupo_page_dispatch(bot, full_ctx, cmd)
            finally:
                detach_official_ctx(token_pg)
            log.info(jlog("official_doupo_page_dispatch", cmd=cmd, handled=bool(handled)))
            return

        # 2026-11-18 玩家自定义按钮：data = doupo:cbtn:<真口令>（可带参），
        # 先于静态 canonical 判定（它不是 canonical 口令，不在 ALL_BUTTON_CMDS）。
        if _parse_custom_cmd(cmd) is not None:
            from .base import attach_official_ctx, detach_official_ctx  # noqa: PLC0415

            token_c = attach_official_ctx(full_ctx)
            try:
                handled = await _doupo_custom_dispatch(bot, full_ctx, cmd)
            finally:
                detach_official_ctx(token_c)
            log.info(jlog("official_doupo_custom_dispatch", cmd=cmd, handled=bool(handled)))
            return

        if cmd in _DOUPO_CMDS:
            from .base import attach_official_ctx, detach_official_ctx  # noqa: PLC0415

            token = attach_official_ctx(full_ctx)
            try:
                handled = await _doupo_dispatch(bot, full_ctx, cmd)
            finally:
                detach_official_ctx(token)
            log.info(jlog("official_doupo_button_dispatch", cmd=cmd, handled=bool(handled)))
            return
    except Exception as e:  # noqa: BLE001 — 斗破增强失败不能阻断 game_tools 按钮
        log.warning(jlog("official_doupo_button_failed", cmd=cmd,
                         error=type(e).__name__, detail=str(e)[:160]))

    log.info(jlog("official_button_dispatch", cmd=cmd, group_openid=bool(group_openid)))
    await dispatch_normalized(bot, full_ctx, pseudo, cmd)


def register() -> None:
    """注册按钮回调 matcher（幂等；仅在官方适配器可用时）。"""
    global _matcher
    if _matcher is not None:
        return
    if not _INTERACTION_AVAILABLE:
        log.info(jlog("official_interaction_skip", reason="adapter_has_no_interaction_event"))
        return
    try:
        from nonebot import on_notice  # noqa: PLC0415
        from nonebot.rule import Rule  # noqa: PLC0415

        _matcher = on_notice(rule=Rule(is_interaction_event))
        _matcher.handle()(handle_interaction)
        # ⚠️ jlog(event, **fields) 首形参名就是 event，不能再用 event= 关键字（会撞名
        # 抛 TypeError 导致 matcher 注册失败，2026-11-11 运行期实测踩坑）。字段名改 evt_type。
        log.info(jlog("official_interaction_registered", evt_type="INTERACTION_CREATE"))
    except Exception as e:  # noqa: BLE001 — 注册失败只记日志，绝不影响主流程
        _matcher = None
        log.error(jlog("official_interaction_register_failed",
                       error=type(e).__name__, detail=str(e)[:200]))
