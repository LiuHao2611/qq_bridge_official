# -*- coding: utf-8 -*-
"""QQ 官方机器人通道实现（docs/qq_official_bot_migration_plan.md §6.4~§6.7）。

适配器：nonebot-adapter-qq（NoneBot 官方维护，MIT）。

已核对的适配器 1.7.2 事实（与平台文档/GitHub README 有差异，勿照抄旧资料）：
  * 事件类名是**驼峰**：C2CMessageCreateEvent / GroupMessageCreateEvent /
    GroupAtMessageCreateEvent（GROUP_AT_MESSAGE_CREATE 是平台事件名，不是类名）；
  * 身份是 **openid**：群=author.member_openid、C2C=author.user_openid、群=event.group_openid；
  * **上传已内置**：post_group_upload 自动完成 prepare→并发 PUT→part_finish→合并，
    业务侧只需拼 `MessageSegment.file_image(bytes, file_name=...)`；
    ⚠️ file_name 必须给，否则走 URL 模式（本地图会失败）。
  * 被动回复靠 msg_id + msg_seq：**群聊 5 分钟有效、每条消息最多回 5 次**；
    🔴 且同一 msg_id 下第 N 次被动回复的 msg_seq **必须严格 == N**（适配器
    ``Bot.send`` 维护 ``event._reply_seq += 1``，bot.py:691/706）——本模块绕过
    Bot.send 直调 send_to_group，故由 ``passive_seq.next_msg_seq`` 按共享
    reply_ref 跨 send 递增；重复 seq 会被平台去重拒收 ``40054005``（2026-11-11
    紫卡分析图已渲染却「没出结果」的根因）；
  * 主动消息日上限 1000 条/群 —— 本模块用 limiter 自限，避免撞平台 40034100。

日志铁律：平台调用必须记 request/response/error/duration_ms（用户要求），
但**绝不**记录 AppSecret / access_token（LOG-04）。
"""
from __future__ import annotations

import asyncio
import base64
import os
import time
from typing import Any

import httpx

from ..config import Config, get_logger, jlog
from .base import Channel, Outgoing, make_ctx, current_official_ctx
from .limiter import official_limiter
from .passive_seq import next_msg_seq, peek_msg_seq

log = get_logger()

#: 每个群最近一条入站消息的 reply_ref（2026-12-13）。
#: 订阅这类**主动推送**在平台未开群主动消息（40034105）时，可借用户最近发言的
#: msg_id 走被动回复（群 60min / 每条最多 5 次）。不缓存就只能撞 40034105。
_GROUP_REF_CACHE: dict[str, dict] = {}


def last_group_ref(group_key: str) -> dict | None:
    """取该群最近一次入站消息的可复用 reply_ref（订阅推送走被动回复用）。"""
    ref = _GROUP_REF_CACHE.get(str(group_key) or "")
    if not isinstance(ref, dict):
        return None
    return ref


#: 图片+按钮合并成一条（2026-11-11 用户「图片要和按钮一起发」）。
#: 默认开；设 OFFICIAL_IMAGE_BUTTON_MERGE=false 可一键回退到「图片条+按钮条」两条。
_IMAGE_BUTTON_MERGE = os.getenv("OFFICIAL_IMAGE_BUTTON_MERGE", "true").strip().lower() not in (
    "false", "0", "no", "off",
)

#: 素材上传失败（COS ConnectError 等）导致合并不了时的降级策略（2026-11-16 用户硬要求）。
#: 用户原话「图片和按钮分开了，不要再出现这种问题」「如果输出图片和按钮，就不要分开发送」。
#: 默认 image_only：合并失败只发纯图片段、绝不另发按钮段——用户端永远不会看到
#: 「图片一条 + 快捷指令按钮一条」的分离形态。设 two_messages 可回退到旧的两条行为。
_MERGE_FALLBACK_IMAGE_ONLY = os.getenv(
    "OFFICIAL_MERGE_FALLBACK_MODE", "image_only"
).strip().lower() != "two_messages"

#: 官方通道身份前缀：与 NapCat 的 "u:%d"/"g:%d" 明确区分，避免串号
USER_PREFIX = "official:u:"
GROUP_PREFIX = "official:g:"

#: 图片下载超时（主项目 7788 在本机，给足但绝不无限等，CLOSE-05）
_DOWNLOAD_TIMEOUT = 30.0

#: 纯「连接阶段」失败的重发次数（2026-11-26 生产实测，见 _is_connect_phase_error）。
_SEND_CONNECT_RETRY = 2
_SEND_RETRY_BASE_DELAY = 0.6
#: 被动回复只剩这么点寿命就不再重试（重试要花 connect 超时的钱，别把窗口耗穿）
_SEND_RETRY_MIN_REMAIN = 20.0

#: 撤回（2026-12-01）：官方只许撤回自己发的、且 2 分钟内。这里记每条已发消息的
#: 时间+目标，供 recall_message 判定窗口与归属（只撤自己发的 ⇒ 表里查得到才可撤）。
#: 纯内存、进程重启即失效——2 分钟窗口本就很短，重启后撤不了属正常，显式报错不静默。
_RECALL_WINDOW_SEC = 110.0   # 平台硬限 120s，留 10s 余量
_RECENT_SENT: dict[str, dict] = {}


def _is_connect_phase_error(e: BaseException, depth: int = 0) -> bool:
    """异常链里是否含「连接阶段失败」（httpx.ConnectError / ConnectTimeout / gaierror）。

    🔴 2026-11-26 线上铁证：``channel_send_failed`` 的 ``duration_ms`` 是
    5033 / 5031 / 5025 —— 而 nonebot 驱动的 httpx 默认 ``connect=5.0``
    （read=30.0，见 ``nonebot.internal.driver.model.DEFAULT_TIMEOUT``）。耗时卡在 5s
    说明**连接压根没建立**，不是服务端慢、也不是报文有问题；同一时刻手测
    ``api.sgroup.qq.com`` 20/20 次 TLS 握手 140ms 通 —— 是某条边缘 IP 的瞬时不可达
    （该域按 DNS 轮询多个节点，5GHz 手机重连后可能钉在一条坏边上）。

    连接没建立 ⇒ 请求**绝无到达服务端** ⇒ 重发不会重复投递，这是唯一能安全重试的
    一类错误。ReadTimeout / WriteTimeout **一律不重试**：那可能是服务端已处理、
    只是回包丢了，重发会真的给玩家发两条（宁可少发一条，也不重复轰炸）。

    适配器把底层异常包成 ``NetworkError("API request failed") from e``，所以必须顺着
    ``__cause__``/``__context__`` 往下看，不能只看最外层类名。
    """
    if type(e).__name__ in ("ConnectError", "ConnectTimeout", "ConnectionRefusedError",
                            "gaierror"):
        return True
    cause = getattr(e, "__cause__", None) or getattr(e, "__context__", None)
    if cause is not None and cause is not e and depth < 4:
        return _is_connect_phase_error(cause, depth + 1)
    return False


def _import_qq():
    """延迟导入官方适配器。

    为什么延迟：适配器缺失（未安装）时**绝不能**拖垮 NapCat 通道，
    因此所有官方相关的导入都放在函数内，失败时由调用方降级处理。
    """
    from nonebot.adapters.qq import (  # noqa: PLC0415
        Bot as QQBot,
    )
    from nonebot.adapters.qq import (  # noqa: PLC0415
        C2CMessageCreateEvent,
        GroupAtMessageCreateEvent,
        GroupMessageCreateEvent,
    )
    from nonebot.adapters.qq import (  # noqa: PLC0415
        Message as QQMessage,
    )
    from nonebot.adapters.qq import (  # noqa: PLC0415
        MessageSegment as QQSegment,
    )
    # 2026-11-11 修复 P0：本函数必须返回 6 元组。上一轮插入按钮函数时误把本
    # return 挤到 _build_button_segment 尾部（不可达 + 引用未定义名），导致
    # normalize()/send() 解包 None → TypeError → 官方 Bot 全瘫。
    return (
        QQBot, QQMessage, QQSegment,
        C2CMessageCreateEvent,
        GroupMessageCreateEvent,
        GroupAtMessageCreateEvent,
    )


def needs_standalone_keyboard(has_buttons: bool, wanted_card: bool,
                              image_only_fallback: bool,
                              text_has_kb: bool) -> bool:
    """要不要**再单独发一条**「## 快捷指令」按钮消息（按钮在一条回复里只许出现一次）。

    🚨 2026-11-25 重复按钮事故的唯一判定口。用户截图：一条战斗文本下方挂着
    「战斗回看/战斗评价/任务」，紧接着又冒出一条标题为「## 快捷指令」的消息，
    挂着**同一组**按钮。线上日志铁证（同一 msg_id 下 seq 连号，同一次口令）：

        kind=text_card msg_seq=1 buttons=战斗回看,战斗评价,任务
        kind=keyboard  msg_seq=2 buttons=战斗回看,战斗评价,任务

    根因：纯文本口令（无图）在文本段里**已经把键盘挂上了**（``seg_kind="text_card"``，
    2026-11-25 第四轮为了修「纯文本不到」而加的），而下面还有旧的条件
    ``has_buttons and (not wanted_card or ...)``——纯文本恰好 ``wanted_card=False``
    → 条件成立 → 又补发一条独立按钮段。于是同一次回复两条消息、同一组按钮。

    收窄成一句话：**按钮不能在同一次回复里出现两次**。
      * ``text_has_kb``            → 文本段已带键盘，绝不再发（本次事故）
      * 无文本的纯按钮（未挂键盘）  → 仍要独立按钮段，否则按钮会消失
      * 图+按钮卡 image_only 降级  → 用户硬要求「图与按钮不分开发」，也不发
    """
    if not has_buttons or text_has_kb:
        return False
    return not wanted_card or not image_only_fallback


def _build_button_segment(cmd: str, _QQMessage, _QQSegment):
    """把当前口令变成一条「快捷命令按钮」消息段（markdown + keyboard 同段）。

    返回 ``(message, btn_labels)`` 或 ``(None, [])``（口令为空/构造失败时降级不放按钮，
    绝不让按钮拖垮主卡片发送）。button 走 msg_type=2，与图片(msg_type=7)互斥，
    因此作为**独立的一条消息**在图片卡片之后发。

    2026-11-11 修复 40034011「无效 markdown content」：QQ 官方要求消息按钮只能
    挂在 msg_type=2 的 **markdown 消息**上（官方文档「发送带有按钮的消息」）。
    适配器 send_to_group 见 markdown 或 keyboard 都会置 msg_type=2，但只有
    keyboard、没有 markdown 时平台因缺合法 content 返回 40034011 —— 真实群实测
    三次主图成功、三次按钮段全被拒。故按钮段必须 markdown + keyboard 同段；
    markdown 段构造收敛在 qq_keyboard.make_button_message（可单测/可注入）。
    """
    if not cmd:
        return None, []
    try:
        from .qq_keyboard import make_button_message, make_keyboard  # noqa: PLC0415

        kb_model, btns = make_keyboard(cmd)
        # 第四次修改：单档卡/非口令零按钮 → make_keyboard 返 (None,())。
        # 绝不能用空 model 构造段下发（空 keyboard → 40034011「无效 markdown content」）。
        if kb_model is None or not btns:
            return None, []
        seg = make_button_message(kb_model, _QQMessage, _QQSegment)
        return seg, [b.label for b in btns]
    except Exception as e:  # noqa: BLE001 — 按钮是增强项，失败只记日志不阻断发送
        log.warning(jlog("official_keyboard_build_failed", error=type(e).__name__,
                         detail=str(e)[:160], cmd=cmd))
        return None, []


async def _build_merged_card_segment(bot, image_datas: list[bytes],
                                     cmd: str, _QQMessage, _QQSegment,
                                     *, keyboard_model=None, labels=None,
                                     prefix_text: str = ""):
    """把「一张图 + 多个按钮」合成**一条** msg_type=2 markdown 消息。

    图片字节先经素材管理 API 换成 ``qqbot-media://`` 引用，内嵌进 markdown
    content（``![ #宽px #高px](url)``），再与 keyboard 同段。这样图片与按钮
    在用户端是同一条消息（2026-11-11 用户「一个口令一张图+多个按钮一起发」）。

    返回 ``(message, btn_labels)``；任一素材上传失败抛
    :class:`media_asset.MaterialUploadError`，由 send() 捕获降级回两条发送。

    第四次修改（零按钮）：单档卡/非口令的 ``make_keyboard`` 返 ``(None,())``，
    此时**只发内嵌图片的 markdown 段、不挂空 keyboard**（空 keyboard 会被平台以
    40034011 拒收，且正是「去掉自己+主菜单」后单档卡必然遇到的路径）。有按钮才
    在同段追加 keyboard，维持「图片+按钮一条」的既有语义。
    """
    from .media_asset import ensure_material, markdown_image  # noqa: PLC0415
    from .qq_keyboard import make_keyboard  # noqa: PLC0415

    if keyboard_model is not None:
        kb_model = keyboard_model
        btns = [str(x) for x in (labels or [])]
    else:
        kb_model, kb_btns = make_keyboard(cmd)
        btns = [b.label for b in kb_btns]
    btn_labels = btns
    # 2026-11-18 引用卡片识别：把 card_key 编进图片 alt，让用户引用本卡发
    # 「按钮设置 买 血灵草 2」时能反解出是哪张卡。只认 doupo:<key> 且是合法卡；
    # 失败一律用默认 alt（不影响出图，仅是「引用识别不了」而已，绝不阻断）。
    img_alt = "card"
    try:
        if cmd.startswith("doupo:"):
            from ...doupo.custom_buttons import quote_alt as _quote_alt  # noqa: PLC0415
            alt = _quote_alt(cmd[len("doupo:"):])
            if alt:
                img_alt = alt
    except Exception:  # noqa: BLE001 — 识别标记是增强项，失败保持默认 alt
        pass
    # 2026-11-23 P1：多图上传并行。ensure_material 正常路径只在配额清理时持
    # _quota_lock，上传本身无锁；gather 返回的 list 顺序严格等于输入顺序，
    # 故 markdown 里的图片顺序不变。任一失败仍抛 MaterialUploadError，上层照常降级。
    #
    # 2026-12-12：线上 00:22 素材 PUT ConnectTimeout → image_only 降级把按钮压掉
    # （用户「没按钮了」）。PUT 是幂等的，超时后重试 3 次；仍失败才抛，
    # 保持原降级契约不变。
    from .media_asset import MaterialUploadError  # noqa: PLC0415

    async def _one_material(i: int, data: bytes):
        last: Exception | None = None
        for attempt in range(3):
            try:
                return await ensure_material(bot, data, file_name="card_%d.png" % i)
            except MaterialUploadError as e:
                last = e
                if attempt < 2:
                    log.warning(jlog("official_material_retry", step="put",
                                     attempt=attempt + 1, detail=str(e)[:120]))
                    await asyncio.sleep(0.6 * (attempt + 1))
        assert last is not None
        raise last

    mats = await asyncio.gather(*[
        _one_material(i, data) for i, data in enumerate(image_datas)
    ])
    parts = [markdown_image(m["url"], m["width"], m["height"], alt=img_alt)
             for m in mats]
    if prefix_text:                                # @文字与图片同条消息
        parts.insert(0, prefix_text)
    seg = _QQMessage()
    seg += _QQSegment.markdown("\n".join(parts))  # 合法 markdown content（文字+图片）
    if kb_model is not None and btns:              # 有按钮才挂，零按钮绝不发空 keyboard
        seg += _QQSegment.keyboard(kb_model)       # 同段挂按钮，平台 msg_type=2
    return seg, btns


def pseudo_id(key: str) -> int:
    """openid → 稳定的 **负数** int（供 int 型业务接口使用）。

    为什么必须做这层映射：现有业务层（session / choice / allow / queue）都以
    **int 型 QQ 号**为用户主键，而官方通道只有 openid（字符串、且无法反查 QQ 号）。

    为什么取负数：真实 QQ 号恒为正，**负数永不与真实用户串号**（避免 A 用户读到
    B 用户的会话/待编辑源图）。代价：官方用户在历史页显示的是负数 ID，
    这是当前阶段的取舍，后续若要做 openid↔QQ 号映射可再演进。
    """
    import hashlib

    h = hashlib.md5(str(key).encode("utf-8")).hexdigest()
    return -(int(h[:8], 16) % 900_000_000 + 100_000_000)


async def _download(url: str) -> bytes:
    """下载图片/视频字节。仅支持 http(s)；失败返回空 bytes（调用方降级）。"""
    if not (url.startswith("http://") or url.startswith("https://")):
        return b""
    try:
        async with httpx.AsyncClient(timeout=_DOWNLOAD_TIMEOUT) as cli:
            resp = await cli.get(url)
        if resp.status_code == 200 and resp.content:
            return resp.content
        log.warning(jlog("official_download_bad_status", status=resp.status_code))
    except Exception as e:  # noqa: BLE001
        log.warning(jlog("official_download_failed", error=type(e).__name__,
                         detail=str(e)[:160]))
    return b""


async def _file_to_bytes(file: str) -> tuple[bytes, str]:
    """把 Outgoing.file（本地路径 / http(s) / base64://）解析成 (bytes, 文件名)。

    2026-12-01 修「send_file 写了没接」假接口：官方通道富媒体 file_file 段要
    bytes + file_name，这里统一三种来源，绝不静默吞错误——解析失败返回 (b"", "")，
    由 send() 显式记日志并跳过该段（不假装已发）。文件名缺失时给稳定默认值
    file.bin，避免适配器 file_name=None 走 URL 模式反而失败。
    """
    file = str(file or "")
    if not file:
        return b"", ""
    if file.startswith("base64://"):
        try:
            data = base64.b64decode(file[len("base64://"):], validate=False)
            # 解出空 bytes（如 base64://!!! 全是非字母）视为失败，别返回带文件名的空数据
            if not data:
                return b"", ""
            return data, "file.bin"
        except Exception as e:  # noqa: BLE001 — 显式失败，交给调用方记日志
            log.warning(jlog("official_file_b64_decode_failed", error=type(e).__name__))
            return b"", ""
    if file.startswith(("http://", "https://")):
        data = await _download(file)
        name = os.path.basename(file.split("?", 1)[0].split("#", 1)[0]) or "file.bin"
        return data, name
    # 本地路径（PC→QQ 跨容器场景一般走 base64；这里兜底本地读，read 用线程不阻塞事件循环）
    try:
        path = os.path.abspath(file)
        data = await asyncio.to_thread(lambda: open(path, "rb").read())
        return data, os.path.basename(path) or "file.bin"
    except Exception as e:  # noqa: BLE001 — 显式失败，交给调用方记日志
        log.warning(jlog("official_file_local_read_failed", error=type(e).__name__,
                         detail=str(e)[:160]))
        return b"", ""


def _extract_ref_idx(event: Any) -> str:
    """从入站事件取「用户引用了哪条消息」的 msg_idx（2026-12-01 引用回复）。

    官方在 ``event.message_scene.ext`` 里带 ``msg_idx=<idx>``（用户引用某条消息时），
    适配器高层 send() 也是从这里取 ref_idx 再转 ``MessageReference(message_id=idx)``。
    本项目直调 send_to_group/send_to_c2c 绕过了高层封装，故在此自行提取并透传。
    取不到返回空串（无引用，行为与现状完全一致）。
    """
    try:
        scene = getattr(event, "message_scene", None)
        exts = getattr(scene, "ext", None) if scene is not None else None
        for ext in exts or []:
            text = str(ext or "")
            if text.startswith("msg_idx="):
                return text.partition("=")[-1].strip()
    except Exception as e:  # noqa: BLE001 — 引用识别是增强项，失败绝不阻断消息
        log.warning(jlog("official_ref_idx_extract_failed", error=type(e).__name__))
    return ""


def _extract_text_images(event: Any) -> tuple[str, list]:
    """从官方消息事件里提取纯文本与图片 URL（@ 段不落在文本里，适配器已剔除）。"""
    texts: list = []
    images: list = []
    try:
        for seg in event.get_message():
            t = str(getattr(seg, "type", "") or "")
            data = getattr(seg, "data", {}) or {}
            if t == "text":
                texts.append(str(data.get("text", "") or ""))
            elif t == "image":
                url = str(data.get("url") or data.get("file") or "")
                if url:
                    images.append(url)
    except Exception as e:  # noqa: BLE001
        log.warning(jlog("official_extract_failed", error=type(e).__name__))
    return "".join(texts).strip(), images


class OfficialChannel(Channel):
    name = "official"

    # ---------- 归一化 ----------
    async def normalize(
        self, event: Any, self_id: str = "", trace_id: str = ""
    ) -> dict | None:
        """官方事件 → ctx v2。无法识别的事件返回 None（由上层忽略）。"""
        try:
            (
                _QQBot, _Msg, _Seg,
                C2CMessageCreateEvent,
                GroupMessageCreateEvent,
                GroupAtMessageCreateEvent,
            ) = _import_qq()
        except Exception as e:  # noqa: BLE001
            log.error(jlog("official_adapter_missing", error=type(e).__name__))
            return None

        # 只处理 C2C 私聊与群消息两类，其余（频道/互动/审核）本阶段不处理
        if not isinstance(event, (C2CMessageCreateEvent, GroupMessageCreateEvent)):
            return None

        is_group = isinstance(event, GroupMessageCreateEvent)
        at_bot = isinstance(event, GroupAtMessageCreateEvent)

        if is_group:
            user_openid = str(getattr(event.author, "member_openid", "") or "")
            group_openid = str(getattr(event, "group_openid", "") or "")
            group_key = (GROUP_PREFIX + group_openid) if group_openid else ""
        else:
            user_openid = str(getattr(event.author, "user_openid", "") or "")
            group_openid = ""
            group_key = ""

        if not user_openid:
            # 字段名不能叫 event：jlog 的第一个形参就是 event（会撞名）
            log.warning(jlog("official_no_openid", event_type=type(event).__name__))
            return None

        ref = {"msg_id": str(getattr(event, "id", "") or ""),
               "msg_seq": 1, "ts": time.time(),
               "ref_idx": _extract_ref_idx(event)}
        if is_group and group_key and ref["msg_id"]:
            # 订阅推送要用同一个 dict：next_msg_seq 会在其上跨 send 递增，
            # 不能复制，否则同一 msg_id 的 msg_seq 会重复 → 40054005。
            _GROUP_REF_CACHE[group_key] = ref
        return make_ctx(
            self.name,
            user_key=USER_PREFIX + user_openid,
            group_key=group_key,
            user_id=0,          # 官方通道没有 int 型 QQ 号
            group_id=0,
            self_id=self_id,
            is_group=is_group,
            at_bot=at_bot,
            trace_id=trace_id,
            # ts 用于判断是否还能被动回复（平台硬限 5 分钟）
            reply_ref=ref,
        )

    async def to_legacy_event(self, event: Any, self_id: str = "", trace_id: str = "") -> Any:
        """官方事件 → ``dispatcher.QQEvent``（业务层契约对象）。

        有了它，意图路由 / 队列 / 限流 / 会话 / 配额等业务逻辑可以**零改动复用**：
        它们只认 QQEvent，不关心事件来自哪个协议端。
        """
        from ..dispatcher import QQEvent

        ctx = await self.normalize(event, self_id=self_id, trace_id=trace_id)
        if not ctx:
            return None
        text, images = _extract_text_images(event)
        is_group = bool(ctx["is_group"])
        ev = QQEvent(
            user_id=pseudo_id(ctx["user_key"]),
            group_id=pseudo_id(ctx["group_key"]) if is_group else 0,
            message_type="group" if is_group else "private",
            raw_text=text,
            at_bot=bool(ctx["at_bot"]),
            images=images,
            self_id=self_id,
            trace_id=trace_id,
            raw=event,
        )
        # 通道标记：media 层据此决定用哪个协议端回传（见 media._send）
        setattr(ev, "channel", self.name)
        return ev

    # ---------- 发送 ----------
    async def send(self, ctx: dict, out: Outgoing) -> dict:
        """发送文本/图片/视频。

        拆分原则：**文本与每张图各占一条消息**——官方按 msg_type 互斥
        （0=文本 / 7=富媒体），不能像 OneBot 那样拼成一条。

        被动/主动策略：
          * 有 msg_id 且在 OFFICIAL_PASSIVE_MAX_AGE 内、且未超 5 条 → 被动回复（不占日额度）
          * 否则 → 主动消息（先过日额度 limiter，超限直接失败并给 reason）

        ctx 补全（2026-11-10 warframe 官方群适配）：老调用点（warframe 各 _send_*
        与主流程 _ctx()）自造的 ctx 只有 {user_id, group_id, channel}，缺
        group_key/user_key/reply_ref。这里从 ContextVar 取事件入口 normalize 出的
        完整 ctx，用 setdefault 语义补齐缺失字段（不覆盖调用方已显式给的），
        否则 group_key 空 → is_group=False → 走 send_to_c2c(openid="") → 必失败。
        主动推送场景没有 ContextVar → 不补全，行为完全不变。
        """
        full = current_official_ctx()
        if full:
            merged = dict(full)
            merged.update(ctx)  # 调用方显式字段优先，不覆盖
            ctx = merged
        try:
            (
                QQBot, QQMessage, QQSegment,
                C2CMessageCreateEvent,
                GroupMessageCreateEvent,
                GroupAtMessageCreateEvent,
            ) = _import_qq()
        except Exception as e:  # noqa: BLE001
            log.error(jlog("official_adapter_missing", error=type(e).__name__))
            return {"ok": False, "reason": "official adapter missing"}

        bot = _get_official_bot(QQBot)
        if bot is None:
            return {"ok": False, "reason": "no official bot online"}

        group_key = str(ctx.get("group_key") or "")
        is_group = group_key.startswith(GROUP_PREFIX)

        # ---- 组装待发段（文本 / 图片 / 视频 / 按钮）----
        # 2026-11-11 每项为 (seg, kind)：kind ∈ {text, image, video, keyboard,
        # merged_card}，仅用于日志与额度策略；发送一律 message=seg。
        # 「一个口令一张图 + 多个按钮一起发」：若有图片字节，优先把图片经素材
        # 管理 API 换成 qqbot-media:// 引用、内嵌 markdown 并与 keyboard 同段
        # （msg_type=2），用户端就是**一条**消息；失败则降级回「图片条 + 按钮条」。
        segments: list[tuple] = []
        btn_labels: list[str] = []
        # 🚨 2026-11-25 重复按钮事故：文本段一旦自己挂了键盘（seg_kind="text_card"），
        # 下面就绝不能再补发独立按钮段。这里记状态，判定统一走
        # needs_standalone_keyboard()（唯一判定口，改动请连带守门测试）。
        text_has_kb = False

        # btn_cmd 优先取 Outgoing 显式字段，其次取 ctx（warframe/主流程入口注入），
        # 否则按 out.text 首词兜底。
        # 2026-11-25 第四轮：**提前到文本段之前**——纯文本要据此决定是否挂键盘
        # （纯 markdown 无按钮实测仍不到，见下方文本段的注释）。
        btn_cmd = str(
            out.keyboard_cmd
            or ctx.get("keyboard_cmd", "")
            or (out.text or "").strip().split("\n")[0]
        )

        # 第四次修改：先判「该口令是否有同卡其他档位按钮」。单档卡/非口令/
        # 市价裸口令去掉自己+主菜单后是**零按钮**——此时绝不能走「图片+按钮合并」
        # （会上传素材换 qqbot-media 却挂空 keyboard，或下发空 rows 被 40034011 拒）。
        # 零按钮直接走下面的图片独立段（msg_type=7 富媒体），用户只看到干净的图片卡。
        custom_kb = getattr(out, "keyboard_model", None)
        try:
            from .qq_keyboard import buttons_for as _buttons_for  # noqa: PLC0415
            has_buttons = bool(custom_kb) or (bool(btn_cmd) and bool(_buttons_for(btn_cmd)))
        except Exception as e:  # noqa: BLE001 — 判不出就当无按钮，宁可少发按钮不阻断图片
            log.warning(jlog("official_has_buttons_failed", error=type(e).__name__,
                             cmd=btn_cmd))
            has_buttons = bool(custom_kb)

        text_seg = None
        if out.text:
            seg = QQMessage()
            seg_kind = "text"
            # 🚨 2026-11-25「打字没反应」根因：官方群 msg_type=0 纯文本 API 200
            # 但客户端不见；markdown(msg_type=2) 全部正常 → 文本一律走 markdown。
            # 🚨 2026-12-13：@ 必须用官方新语法 <qqbot-at-user id="member_openid" />，
            # 适配器 MentionUser 生成的旧语法 <@openid> 客户端只显示原文，不算真 @。
            content = str(out.text)
            if out.at_user and is_group:
                openid = str(ctx.get("user_key", "")).replace(USER_PREFIX, "")
                if openid:
                    content = '<qqbot-at-user id="%s" />\n%s' % (openid, content)
            seg += QQSegment.markdown(content)
            # 自定义键盘优先（订阅卡带参按钮）；其余保持原口令表逻辑。
            if custom_kb is not None and is_group:
                seg += QQSegment.keyboard(custom_kb)
                seg_kind = "text_card"
                text_has_kb = True
            else:
                kb_key = ""
                if is_group:
                    kb_key = btn_cmd if has_buttons else str(ctx.get("kb_fallback") or "")
                fb_btn = ctx.get("kb_fallback_btn") or []
                if kb_key or (is_group and fb_btn):
                    try:
                        from .qq_keyboard import (  # noqa: PLC0415
                            make_keyboard as _mk_kb,
                            make_single_button_keyboard as _mk_btn_kb,
                        )
                        kb_model, kb_btns = _mk_kb(kb_key) if kb_key else (None, ())
                        if kb_model is not None:
                            btn_labels = [b.label for b in kb_btns]
                        elif is_group and fb_btn:
                            kb_model = _mk_btn_kb(str(fb_btn[0]), str(fb_btn[1]))
                            btn_labels = [str(fb_btn[0])]
                        if kb_model is not None:
                            seg += QQSegment.keyboard(kb_model)
                            seg_kind = "text_card"
                            text_has_kb = True
                    except Exception as e:  # noqa: BLE001 — 挂键盘失败只退回纯文本
                        log.warning(jlog("official_text_keyboard_failed",
                                         error=type(e).__name__, cmd=kb_key))
            text_seg = (seg, seg_kind)
            segments.append(text_seg)

        # 先把所有图片字节收齐（不再逐个 append file_image 段，交给合并逻辑决定）
        image_datas: list[bytes] = []
        for url in out.image_urls or []:
            data = await _download(url)
            if not data:
                log.warning(jlog("official_image_download_empty", trace_id=ctx.get("trace_id", "")))
                continue
            image_datas.append(data)
        for data in out.images or []:
            if data:
                image_datas.append(data)

        if out.video:
            data = await _download(out.video) if out.video.startswith("http") else b""
            if data:
                m = QQMessage()
                m += QQSegment.file_video(data, file_name="video.mp4")
                segments.append((m, "video"))

        # 语音（2026-11-29）：TTS 产物走富媒体 file_audio（msg_type=7）。
        # 官方富媒体支持 silk/mp3/wav/ogg；seed-audio 返回 mp3，若平台拒收
        # 会带 err_code 返回，由 send_record 抛给调用方回落文字（不静默吞）。
        if out.voice:
            m = QQMessage()
            m += QQSegment.file_audio(out.voice, file_name="voice.mp3")
            segments.append((m, "voice"))

        # 文件（2026-12-01）：Outgoing.file 是历史 「写了没接」 假接口——media.send_file
        # 一直传 file= 但 dataclass 无该字段 + 本 send 无分支 ⇒ TypeError 被 _send_via_channel
        # 吞掉，PC→QQ 文件互传在官方通道静默丢失。这里补齐富媒体 file_file 段（msg_type=7）。
        # 解析失败（空 bytes）显式记日志跳过，绝不假装已发（CLOSE-02）。
        if out.file:
            file_data, file_name = await _file_to_bytes(out.file)
            if file_data:
                m = QQMessage()
                m += QQSegment.file_file(file_data, file_name=file_name)
                segments.append((m, "file"))
            else:
                log.warning(jlog("official_file_send_skipped",
                                 reason="empty_or_unreadable", file=str(out.file)[:80]))

        # btn_cmd / has_buttons 已在文本段之前算好（2026-11-25 第四轮上移），
        # 这里不再重复计算——重复会让文本段与图片段用不同的按钮口令。

        # ---- 图片 + 按钮合一（默认开；失败见下方降级策略；零按钮时跳过）----
        # 「本意是图+按钮卡」：图片、按钮口令、按钮都齐，才谈得上合并/降级。
        wanted_card = bool(image_datas and btn_cmd and has_buttons)
        merged_done = False
        if _IMAGE_BUTTON_MERGE and image_datas and btn_cmd and has_buttons:
            try:
                merged_seg, btn_labels = await _build_merged_card_segment(
                    bot, image_datas, btn_cmd, QQMessage, QQSegment,
                    keyboard_model=custom_kb,
                    labels=getattr(out, "keyboard_labels", None),
                    prefix_text=(content if out.text else ""),
                )
                segments.append((merged_seg, "merged_card"))
                # 文字已并入 merged_card 的 markdown，原文本段必须移除，
                # 否则用户端会看到「@文字一条 + 卡片一条」（2026-12-13 反馈）。
                if text_seg is not None and text_seg in segments:
                    segments.remove(text_seg)
                merged_done = True
                log.info(jlog("official_image_button_merged", images=len(image_datas),
                              cmd=btn_cmd, trace_id=ctx.get("trace_id", "")))
            except Exception as e:  # noqa: BLE001 — 素材失败降级，不吞错（记 warning）
                log.warning(jlog("official_merge_fallback_two_messages",
                                 error=type(e).__name__, detail=str(e)[:160],
                                 images=len(image_datas), cmd=btn_cmd))

        if not merged_done:
            # 降级路径：图片走 msg_type=7 富媒体独立段（绝不丢图）。
            for data in image_datas:
                m = QQMessage()
                m += QQSegment.file_image(data, file_name="image.png")
                segments.append((m, "image"))
            # 2026-11-16 用户硬要求：图+按钮不能分开发。若本意是图+按钮卡但合并失败，
            # image_only 模式只发图片、不另发按钮段（用户端只见一条纯图卡）。
            # 仅当「非图+按钮卡」或显式 two_messages 回退模式才在降级里发按钮段。
            # 保留 has_buttons 字面守卫：零按钮卡任何模式都不发空按钮段。
            # 🚨 2026-11-25：判定收敛进 needs_standalone_keyboard()——文本段已挂键盘
            # （text_has_kb）时一律不发，否则用户端会出现「文本挂按钮 + 快捷指令挂
            # 同一组按钮」的两条消息（线上 seq=1 text_card / seq=2 keyboard 铁证）。
            if needs_standalone_keyboard(has_buttons, wanted_card,
                                         _MERGE_FALLBACK_IMAGE_ONLY, text_has_kb):
                btn_seg, btn_labels = _build_button_segment(btn_cmd, QQMessage, QQSegment)
                if btn_seg is not None:
                    segments.append((btn_seg, "keyboard"))
            elif wanted_card and _MERGE_FALLBACK_IMAGE_ONLY:
                log.info(jlog("official_merge_fallback_image_only",
                              images=len(image_datas), cmd=btn_cmd))

        if not segments:
            return {"ok": True, "skipped": True}

        ref = ctx.get("reply_ref") or {}
        ref_id = str(ref.get("msg_id") or "")
        # 2026-11-11 修 40034105：按钮点击 INTERACTION_CREATE 没有原消息 msg_id，
        # 官方给的是 event_id（INTERACTION_CREATE:<uuid>），必须用它做被动回复。
        # 有 msg_id（普通消息）或 event_id（按钮/事件回访）任一即可被动回复。
        ref_event_id = str(ref.get("event_id") or "")
        ref_ts = float(ref.get("ts") or 0)
        passive_ok = (bool(ref_id) or bool(ref_event_id)) and (
            (time.time() - ref_ts) < max(1, int(Config.OFFICIAL_PASSIVE_MAX_AGE))
        )
        # 引用回复（2026-12-01，opt-in）：入站用户引用了某条消息 → reply_ref.ref_idx
        # 有值；开关开时给首段加 reference 段 + 每次发送传 msg_ref_id（适配器标准 API）。
        # 默认关，零行为变化；真机验证 markdown+reference 组合后再开。
        ref_idx = str(ref.get("ref_idx") or "") if getattr(
            Config, "OFFICIAL_MSG_REFERENCE", False) else ""
        if ref_idx and segments:
            seg0, kind0 = segments[0]
            seg0 += QQSegment.reference(ref_idx)
            segments[0] = (seg0, kind0)

        sent: list[str] = []
        modes: list[str] = []
        for i, (seg, seg_kind) in enumerate(segments):
            # 2026-11-11 修 40054005（紫卡「没出结果」）：msg_seq 必须按共享
            # reply_ref **跨 send 严格递增**，绝不能用段内下标 (i+1)——那样每次
            # send 都从 1 起，同一 msg_id 下第二次 send（如紫卡「排队话术」之后的
            # 「结果图」）重复 seq=1 → 平台去重拒收。对齐适配器 event._reply_seq
            # 语义：同一 reply_ref 第 N 次被动回复拿 seq=N；累计 >5 转主动。
            # 只有真正走被动的段才消耗序号（主动段不调，避免无谓推进计数）。
            msg_seq = next_msg_seq(ref) if passive_ok else None
            use_passive = msg_seq is not None
            if not use_passive and is_group:
                # 按钮段是增强项：若主动额度已耗尽，跳过按钮、不阻断已发的主卡片。
                # limiter.allow() 只读判定不增计数（计数在 add()），天然等价 dry-run。
                if seg_kind == "keyboard" and not official_limiter.allow(group_key):
                    log.info(jlog("official_keyboard_skipped_quota", group_key=group_key,
                                  trace_id=ctx.get("trace_id", "")))
                    continue
                if not official_limiter.allow(group_key):
                    log.warning(jlog(
                        "official_quota_blocked",
                        group_key=group_key,
                        used=official_limiter.used(group_key),
                        trace_id=ctx.get("trace_id", ""),
                    ))
                    break
            t0 = time.time()
            attempt = 0
            while True:
                try:
                    # 官方要求 msg_id 与 event_id「二选一」，且 exclude_none 不排空串：
                    # 必须把空串归一为 None，否则按钮场景 (msg_id="", event_id=xxx)
                    # 会同时带两个字段被平台拒。用 `or None` 归一。
                    passive_msg_id = (ref_id or None) if use_passive else None
                    passive_event_id = (ref_event_id or None) if use_passive else None
                    # 引用回复：仅开关开且入站带 ref_idx 时才注入 msg_ref_id，
                    # 默认关闭时 kwargs 完全不含该键 → 既有行为/test FakeBot 零影响。
                    ref_kw = {"msg_ref_id": ref_idx} if ref_idx else {}
                    if is_group:
                        ret = await bot.send_to_group(
                            group_openid=group_key[len(GROUP_PREFIX):],
                            message=seg,
                            msg_id=passive_msg_id,
                            msg_seq=msg_seq,
                            event_id=passive_event_id,
                            **ref_kw,
                        )
                    else:
                        openid = str(ctx.get("user_key", "")).replace(USER_PREFIX, "")
                        ret = await bot.send_to_c2c(
                            openid=openid,
                            message=seg,
                            msg_id=passive_msg_id,
                            msg_seq=msg_seq,
                            event_id=passive_event_id,
                            **ref_kw,
                        )
                    break
                except Exception as e:  # noqa: BLE001 — 记全后返回原因，不静默吞（CLOSE-02）
                    # 连接阶段失败才重发（请求没到服务端，绝不重复投递）；判据见
                    # _is_connect_phase_error 的实测依据。被动窗口快用完时不再试。
                    remain = max(1, int(Config.OFFICIAL_PASSIVE_MAX_AGE)) - (
                        time.time() - ref_ts) if passive_ok else 1e9
                    if attempt < _SEND_CONNECT_RETRY and remain > _SEND_RETRY_MIN_REMAIN \
                            and _is_connect_phase_error(e):
                        attempt += 1
                        log.warning(jlog(
                            "official_send_connect_retry",
                            attempt=attempt,
                            error=type(e).__name__,
                            duration_ms=int((time.time() - t0) * 1000),
                            trace_id=ctx.get("trace_id", ""),
                        ))
                        await asyncio.sleep(_SEND_RETRY_BASE_DELAY * attempt)
                        if passive_ok:
                            msg_seq = next_msg_seq(ref)   # 新连接必须换新 seq，防平台去重
                        continue
                    log.error(jlog(
                        "channel_send_failed",
                        channel=self.name,
                        mode="passive" if use_passive else "active",
                        error=type(e).__name__,
                        detail=str(e)[:200],
                        duration_ms=int((time.time() - t0) * 1000),
                        attempts=attempt + 1,
                    ))
                    return {"ok": False, "reason": "%s: %s" % (type(e).__name__, str(e)[:200])}

            if not use_passive and is_group:
                official_limiter.add(group_key)

            new_id = str(getattr(ret, "id", "") or "")
            sent.append(new_id)
            modes.append("passive" if use_passive else "active")
            # 撤回（2026-12-01）：记下已发消息的时间与目标，供 recall_message 判定
            # 2 分钟窗口与归属；键盘段不记（它从不是用户想撤的「那条回复」）。
            # 🚨 2026-12-09 修：这里存的 openid 必须与**发送时**用的同一个原始值。
            # 上面 send_to_group 传的是 ``group_key[len(GROUP_PREFIX):]``（剥过前缀），
            # 而旧代码这里直接存 ``group_key``（带 ``official:g:`` 前缀）→
            # delete_group_message 拿到非法 openid 必失败。此前撤回从未被真正调用
            # （OfficialLikeBot 的 delete_msg 是 no-op），所以这个错一直没暴露。
            if new_id and seg_kind != "keyboard":
                _RECENT_SENT[new_id] = {
                    "ts": time.time(),
                    "is_group": is_group,
                    "openid": (group_key[len(GROUP_PREFIX):] if is_group else
                               str(ctx.get("user_key", "")).replace(USER_PREFIX, "")),
                }
                if len(_RECENT_SENT) > 512:   # 简单上限，防长跑内存膨胀
                    for _old in sorted(_RECENT_SENT, key=lambda k: _RECENT_SENT[k]["ts"])[:64]:
                        _RECENT_SENT.pop(_old, None)
            log.info(jlog(
                "official_sent",
                mode=modes[-1],
                is_group=is_group,
                kind=seg_kind,
                duration_ms=int((time.time() - t0) * 1000),
                msg_id=sent[-1],
                msg_seq=msg_seq,
                reply_seq=peek_msg_seq(ref),
                **( {"buttons": ",".join(btn_labels)}
                    if seg_kind in ("keyboard", "merged_card", "text_card") else {} ),
                # 2026-11-25 第四轮：文本到达与否只看不回执，故把平台的**完整返回**
                # 原样记下（含 timestamp/code 等），下次再丢就能直接比对字段。
                **( {"ret": repr(ret)[:180]} if seg_kind in ("text", "text_card") else {} ),
            ))

        if not sent:
            return {"ok": False, "reason": "nothing sent (quota or empty)"}
        return {"ok": True, "msg_ids": sent, "modes": modes}


def _get_official_bot(QQBot):
    """从 nonebot 运行时取在线的官方 Bot 实例（找不到返回 None）。"""
    try:
        from nonebot import get_bots  # noqa: PLC0415

        for bot in get_bots().values():
            if isinstance(bot, QQBot):
                return bot
    except Exception as e:  # noqa: BLE001
        log.warning(jlog("official_bot_lookup_failed", error=type(e).__name__))
    return None


async def recall_message(bot: Any, msg_id: str) -> dict:
    """撤回机器人自己刚发的消息（2026-12-01，官方底层能力）。

    平台硬约束：**只能撤自己发的、且 2 分钟内**（这里留 10s 余量按 110s 判）。
    只撤 _RECENT_SENT 里查得到的（= 本进程自己发出的），超时/查不到一律显式
    ok=False + reason，绝不发一个注定失败的 DELETE（也绝不静默吞）。群走
    delete_group_message、私聊走 delete_c2c_message（适配器 1.7.2 实测存在）。

    注意：这是**底层能力**，不自动绑任何口令/按钮。业务入口（如「撤回」命令）
    另行接入，避免触碰贴 200KB 闸的 commands.py。

    :return: {"ok": bool, "reason": str}
    """
    msg_id = str(msg_id or "").strip()
    if not msg_id:
        return {"ok": False, "reason": "empty_msg_id"}
    rec = _RECENT_SENT.get(msg_id)
    if rec is None:
        return {"ok": False, "reason": "not_ours_or_expired_in_memory"}
    age = time.time() - float(rec.get("ts") or 0)
    if age > _RECALL_WINDOW_SEC:
        _RECENT_SENT.pop(msg_id, None)
        return {"ok": False, "reason": "expired_2min_window"}
    try:
        if rec.get("is_group"):
            await bot.delete_group_message(
                group_openid=str(rec.get("openid") or ""), message_id=msg_id)
        else:
            await bot.delete_c2c_message(
                openid=str(rec.get("openid") or ""), message_id=msg_id)
    except Exception as e:  # noqa: BLE001 — 显式失败原因，CLOSE-02 不静默吞
        log.warning(jlog("official_recall_failed", error=type(e).__name__,
                         detail=str(e)[:160], msg_id=msg_id[:24]))
        return {"ok": False, "reason": "%s: %s" % (type(e).__name__, str(e)[:120])}
    _RECENT_SENT.pop(msg_id, None)
    log.info(jlog("official_recall_ok", msg_id=msg_id[:24], age_ms=int(age * 1000)))
    return {"ok": True, "reason": ""}
