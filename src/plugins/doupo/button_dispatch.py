# -*- coding: utf-8 -*-
"""斗破「消息按钮点击」业务分发（仅官方副本，2026-11-16）。

## 为什么单独一层（而不是复用 qq_interaction 的 game_tools dispatch）

``qq_interaction.handle_interaction`` 原本把任何 button_data 都当 game_tools 口令
投递到 ``_handle_safe``。斗破按钮 data 是斗破中文口令（人物/修炼/异火…），
game_tools 不认识 → 点了没反应。本模块让斗破按钮点击复用**同一套 commands.cmd_***
（业务零分叉），并用 ``OfficialChannel.send`` 发出（event_id 被动回复，沿用
``qq_interaction`` 已踩坑验证的凭据方案）。

## 触发入口

由 ``qq_interaction.handle_interaction`` 在识别到 button_data ∈
``doupo_buttons.ALL_BUTTON_CMDS`` 时调用 :func:`dispatch_button`；返回 True 表示
已处理（qq_interaction 不再走 game_tools 分发）。

## 关键纪律

* **锁定斗破模式**：按钮来自斗破卡，点击必然走斗破（即使用户中途切了修仙）——
  入口先 ``set_mode(openid, "doupo")``，杜绝「修炼」这类共享口令串到修仙。
* **身份**：按钮回调只有 openid（群 member_openid），与斗破存档 key 一致，
  直接作 ``qq`` 传给 cmd_*；C2C 场景用 user_openid。
* **零编造**：分发表每个 key ∈ ``doupo_buttons.ALL_BUTTON_CMDS``，且每个 value
  都调用真实的 ``commands.cmd_*``；门禁用 AST 校验覆盖完整。
* **NapCat 无关**：本模块只在官方按钮回调链路被调用，NapCat 完全不触碰。
"""
from __future__ import annotations

from typing import Any

# 按钮口令 → (commands 函数名, 调用参数形态)。参数形态决定怎么调 cmd_*：
#   "qq"        → cmd(store, qq)
#   "qq_str"    → cmd(store, qq, "")         无参查询/用法提示
#   "gid"       → cmd(store, gid)            排行
#   panel/skills/flames/shop/bag/faction/rank → 出卡片（card.render_*）
# 出卡口令同时给出 card_key，供带按钮再下发；文本口令 card_key=""。
_PLAN: dict[str, tuple[str, str, str]] = {
    # cmd               : (commands 函数,   参数形态,  card_key 或 "")
    "入道": ("cmd_enter", "enter", "enter_text"),  # 已在群中→返回提示；不重复建号
    "人物": ("cmd_panel", "qq", "panel"),
    "修炼": ("cmd_furnace_enter", "qq", "cult_text"),  # 2026-11-28 修炼=入塔，不再静修+提示
    # 2026-11-28 塔类按钮补登记：不登记 = 点了没反应（守门⑤会拦）。
    "出塔": ("cmd_furnace_exit", "qq", "tower_out_text"),
    "火能": ("cmd_furnace_status", "qq", "tower_energy_text"),
    "换卡": ("cmd_furnace_upgrade", "qq", "tower_energy_text"),
    "突破": ("cmd_break", "qq", "break_text"),
    "战斗": ("cmd_fight", "qq", "fight_text"),
    "战斗评价": ("cmd_battle_comment", "qq", "battle_text"),
    # 2026-11-25：战斗回执的按钮族里加了「战斗回看」，但这里漏登记 →
    # 玩家点了没反应（test_doupo_buttons 的守门真抓到了）。当时为避免
    # renderer(p) 假卡而走 review_text 纯文本兜底；2026-11-26 用户实测
    # 「原来出卡，现在点按钮只回文字」——改用 battle 键 + 下面专用分支
    # render_battle_for(qq, p) 出真卡（与手打口令同一渲染真源）。
    "战斗回看": ("cmd_battle_review", "qq", "battle"),
    # 同批漏掉的第二个：「任务」在战斗回执按钮族里，也没登记。
    "任务": ("cmd_tasks", "qq", "task_panel"),
    # 2026-11-25 晚：任务/主线类按钮（task_panel/main_submit/task_submit 的按钮族）——
    # 漏登记会让玩家点「领主线/交任务/接任务」没反应。
    "领主线": ("cmd_main_submit", "qq", "main_submit"),
    "交任务": ("cmd_task_submit", "qq", "task_submit"),
    "接任务": ("cmd_task_accept", "qq", "task_submit"),
    "爬塔": ("cmd_tower", "qq_str", "tower_text"),
    # 2026-11-26 隐藏样例：三种按钮动作的可点验样本（不出图，只挂样例键盘）。
    "按钮样例": ("cmd_btn_sample", "qq", "btn_sample"),
    "塔层": ("cmd_tower_status", "qq", "tower_text"),
    "塔结算": ("cmd_tower_settle", "qq", "tower_text"),   # 2026-11-25 晚 tower_text 按钮
    "周本状态": ("cmd_weekly_status", "qq", "weekly_text"),  # 2026-11-25 晚 weekly_text 按钮
    "查看": ("cmd_view", "qq_str", "use_text"),     # 2026-11-25 晚 use_text 按钮
    "装备": ("cmd_equip", "qq_str", "equip_text"),
    "强化": ("cmd_enhance", "qq", "equip_text"),
    "斗技": ("cmd_skills", "qq", "skills"),
    "斗技详情": ("cmd_skill_info", "qq_str", "skill_text"),
    "升级": ("cmd_skill_up", "qq_str", "skill_text"),
    "上阵": ("cmd_loadout", "qq_str", "skill_text"),
    "异火": ("cmd_flames", "qq", "flames"),
    "养火": ("cmd_feed", "qq_str", "flame_text"),
    "转宗": ("cmd_faction", "qq_str", "skill_text"),  # 不能给 "faction"：那会出宗门卡、吞掉回执
    "宝库": ("cmd_shop", "qq", "shop"),
    "买": ("cmd_buy", "qq_str", "buy_text"),
    "炼药": ("cmd_recipes", "qq", "recipes"),
    # 2026-11-25 晚：查看丹药卡的「炼制此丹」按钮（custom 带参：炼制 破厄丹）。
    "炼制": ("cmd_craft", "qq_str", "craft_text"),
    # 2026-11-25 自动爬塔确认按钮（custom 带参：自动爬塔 是/否）。
    "自动爬塔": ("cmd_auto_tower", "qq_str", "auto_tower_prompt"),
    "服丹": ("cmd_use", "qq_str", "use_text"),
    # 2026-11-29「背包改纳戒」：canonical 按钮口令为「纳戒」；旧词走手打 matcher，
    # 不进按钮空间（ALL_BUTTON_CMDS 派生自 CARD_ACTIONS，只保留一份真口令）。
    "纳戒": ("cmd_bag", "qq", "bag"),
    # 2026-11-18 傀儡：按钮点击走同一套 cmd_*，不另写业务逻辑
    "炼制傀儡": ("cmd_craft_puppet", "qq", "puppet_text"),
    # shape="ruin"：先跑战斗并把战况收进 report，再把战况并进同一张卡（只发一条）。
    "傀儡遗迹": ("cmd_puppet_ruin", "ruin", "ruin"),
    "傀儡": ("cmd_puppet", "qq", "puppet"),
    # 2026-11-26 傀儡图鉴（出图卡）+ 出战切换（文本回执带按钮）
    "傀儡图鉴": ("cmd_puppet_codex", "qq", "codex"),
    # 「傀儡出战」按钮：回执本身是文本（puppet_text 按钮族），但下面 dispatch_button
    # 会按玩家名录**动态 arm** 每具一颗「直接出战」按钮覆盖掉固定族（用户要求点一下
    # 就换人，不要再打序号）。shape 用 qq_str：按钮带参直传「2」/「重击」。
    "傀儡出战": ("cmd_puppet_deploy", "qq_str", "puppet_text"),
}


def plan() -> dict[str, tuple[str, str, str]]:
    """返回按钮口令→调用计划（供守门测试核对，返回副本避免被篡改）。"""
    return dict(_PLAN)


#: ``card_key`` → 手工口令路径真正用的渲染入口（2026-11-26）。
#:
#: 🚨 为什么必须显式列表：dispatch 过去用 ``getattr(card, "render_" + card_key)``
#: **猜**渲染函数。斗技卡的 key 恰好叫 ``skills``，于是猜中
#: ``render_skills``——那是 2026-11-24 就退役的**旧四槽详情卡**；而手打「斗技」
#: 早已改出合并名录卡 ``render_learned``。结果同一个动作：手打给新卡、点按钮给
#: 旧卡（用户 2026-11-26 23:15:45 实测截图，日志
#: ``official_doupo_button_dispatch cmd=斗技 handled=True``）。名字不同 ≠ 语义不同，
#: 只能显式登记；新增出图卡时**必须**在这里或下面的特判里登记，守门测试
#: tests/test_doupo_button_card_parity.py 会逐个核对「按钮渲染 == 手打渲染」。
_CARD_RENDER: dict[str, str] = {
    "skills": "render_learned",      # 斗技合并卡（render_skills 是退役的旧四槽卡）
}


#: 竞猜选项按钮 data 前缀（与 channel/doupo_buttons.py 同源）。
QUIZ_PREFIX = "doupo:quiz:"

#: 炼药卡翻页按钮 data 前缀（与 channel/doupo_buttons.py 同源）。
PAGE_PREFIX = "doupo:page:"

#: 玩家自定义按钮 data 前缀（2026-11-18）。data = ``doupo:cbtn:<真实口令>``，
#: 口令可带参（如 ``买 血灵草 2``），点击后解析首词查 _PLAN 走同一套 cmd_*。
CUSTOM_PREFIX = "doupo:cbtn:"


def parse_custom_cmd(cmd: str) -> str | None:
    """解析 ``doupo:cbtn:<口令>`` → 真实口令；非本前缀/空返 None。"""
    raw = (cmd or "").strip()
    if not raw.startswith(CUSTOM_PREFIX):
        return None
    real = raw[len(CUSTOM_PREFIX):].strip()
    return real or None


def parse_page_cmd(cmd: str) -> int | None:
    """解析 ``doupo:page:<page>`` → 目标页码（1-based）；非本前缀/非法返 None。"""
    raw = (cmd or "").strip()
    if not raw.startswith(PAGE_PREFIX):
        return None
    body = raw[len(PAGE_PREFIX):]
    if not body.isdigit() or int(body) < 1:
        return None
    return int(body)


async def dispatch_page(bot: Any, full_ctx: dict, cmd: str) -> bool:
    """炼药卡翻页点击回调：渲染目标页 → 带新页按钮再下发。返回 True=已处理。

    与 :func:`dispatch_quiz` 同构（event_id 被动回复、store 单例、模式锁定），
    业务走 ``card.render_recipes(p, page)``；页码越界由 core.recipes_page 夹取。
    翻页后需要重新 arm 分页状态（下一页的「上一页/下一页」目标不同）。
    """
    target = parse_page_cmd(cmd)
    if target is None:
        return False

    from . import commands as cmd_mod  # noqa: PLC0415
    from . import card as card_mod  # noqa: PLC0415
    from .store import STORE as _STORE  # noqa: PLC0415
    from src.game_mode import set_mode  # noqa: PLC0415

    store = _STORE
    try:
        await store.load()
    except Exception:  # noqa: BLE001 — load 幂等且失败不阻断本次回复
        pass

    user_key = str(full_ctx.get("user_key") or "")
    openid = user_key.split(":")[-1] if ":" in user_key else user_key
    try:
        await set_mode(openid, "doupo")
    except Exception:  # noqa: BLE001
        pass

    # 夹取页码到实际范围（与纯文本 cmd_recipes / card 同一口径）
    p = await store.get_player(openid)
    if not p:
        return True   # 未入道：静默（点击旧卡时角色可能已重置），不误发
    _chunk, page, total_pages = cmd_mod.core.recipes_page(p, target)

    png = None
    try:
        png = await card_mod.render_recipes(p, page)
    except Exception as e:  # noqa: BLE001 — 出图失败降级文本
        from nonebot.log import logger  # noqa: PLC0415

        logger.warning("doupo_page_render_failed: %s: %s" % (type(e).__name__, e))

    if png:
        from src.game_compat import send_card_via_channel  # noqa: PLC0415
        from src.plugins.qq_bridge.channel import doupo_buttons as db  # noqa: PLC0415

        # full_ctx 已由 qq_interaction 调用方 attach 到 ContextVar（与 quiz/button
        # 同构），本函数不重复 attach；只需 arm 本回合分页状态供按钮派生读取。
        page_ctx_token = None
        try:
            page_ctx_token = db.arm_page(page, total_pages)
            # send_card_via_channel 内部拼 "doupo:" + card_key：
            #   "page:N" → keyboard_cmd "doupo:page:N" → buttons_for 走翻页分支；
            # 多页才挂翻页按钮；单页退回普通炼药卡按钮（服丹/养火/宝库）。
            card_key = ("page:%d" % page) if total_pages > 1 else "recipes"
            ret = await send_card_via_channel(full_ctx, png, card_key)
            if isinstance(ret, dict) and ret.get("ok"):
                return True
        except Exception as e:  # noqa: BLE001
            from nonebot.log import logger  # noqa: PLC0415

            logger.warning("doupo_page_send_failed: %s: %s" % (type(e).__name__, e))
        finally:
            if page_ctx_token is not None:
                db.disarm_page(page_ctx_token)

    # 出图失败 → 发纯文本当页清单（绝不丢消息）
    try:
        from src.plugins.qq_bridge.channel.base import Outgoing  # noqa: PLC0415
        from src.plugins.qq_bridge.channel import OFFICIAL, get_channel  # noqa: PLC0415

        msg = await cmd_mod.cmd_recipes(store, openid, page)
        await get_channel(OFFICIAL).send(full_ctx, Outgoing(text=msg))
    except Exception as e:  # noqa: BLE001
        from nonebot.log import logger  # noqa: PLC0415

        logger.warning("doupo_page_text_failed: %s: %s" % (type(e).__name__, e))
    return True


def parse_quiz_cmd(cmd: str) -> tuple[str, int] | None:
    """解析 ``doupo:quiz:<token>:<idx>`` → (token, idx)；非本前缀返 None。"""
    raw = (cmd or "").strip()
    if not raw.startswith(QUIZ_PREFIX):
        return None
    body = raw[len(QUIZ_PREFIX):]
    token, sep, idx_s = body.rpartition(":")
    if not sep or not token or not idx_s.isdigit():
        return None
    return token, int(idx_s)


async def dispatch_quiz(bot: Any, full_ctx: dict, cmd: str) -> bool:
    """有奖竞猜选项点击回调：判定 + 答对发奖。返回 True=已处理。

    与 :func:`dispatch_button` 同构（event_id 被动回复、store 单例、模式锁定），
    只是业务走 ``commands.cmd_answer_quiz`` 而非静态 _PLAN。
    """
    parsed = parse_quiz_cmd(cmd)
    if parsed is None:
        return False
    token, idx = parsed

    from . import commands as cmd_mod  # noqa: PLC0415
    from .store import STORE as _STORE  # noqa: PLC0415
    from src.plugins.qq_bridge.channel.base import Outgoing  # noqa: PLC0415
    from src.plugins.qq_bridge.channel import OFFICIAL, get_channel  # noqa: PLC0415

    store = _STORE
    try:
        await store.load()
    except Exception:  # noqa: BLE001
        pass

    user_key = str(full_ctx.get("user_key") or "")
    openid = user_key.split(":")[-1] if ":" in user_key else user_key

    try:
        msg = await cmd_mod.cmd_answer_quiz(store, openid, token, idx)
    except Exception as e:  # noqa: BLE001 — CLOSE-02 记全不静默吞
        from nonebot.log import logger  # noqa: PLC0415

        logger.warning("doupo_quiz_answer_failed: %s: %s" % (type(e).__name__, e))
        msg = "（答题处理出错，请重试）"

    try:
        await get_channel(OFFICIAL).send(full_ctx, Outgoing(text=msg))
    except Exception as e:  # noqa: BLE001
        from nonebot.log import logger  # noqa: PLC0415

        logger.warning("doupo_quiz_reply_failed: %s: %s" % (type(e).__name__, e))
    return True


async def dispatch_button(bot: Any, full_ctx: dict, cmd: str,
                          arg_override: str | None = None) -> bool:
    """把一个斗破按钮口令分发出去。返回 True=已处理；False=非斗破口令（放行）。

    ``full_ctx`` 是 ``qq_interaction`` 构造的完整官方 ctx（含 user_key/group_key/
    reply_ref.event_id），由调用方 attach 到 ContextVar；本函数不 attach（避免
    与调用方重复），只复用已 attach 的 ctx 让 OfficialChannel.send 拿到凭据。

    ``arg_override``（2026-11-18 玩家自定义按钮）：带参口令如 ``买 血灵草 2``
    拆出首词 ``买`` 查表 + 参数 ``血灵草 2``，用于 ``qq_str`` 形态函数真传参。
    """
    from src.plugins.qq_bridge.channel.base import Outgoing  # noqa: PLC0415
    from src.plugins.qq_bridge.channel import OFFICIAL, get_channel  # noqa: PLC0415

    spec = _PLAN.get((cmd or "").strip())
    if spec is None:
        return False
    fn_name, shape, card_key = spec

    # 延迟 import：避免与 doupo/__init__ 顶层 matcher 注册循环依赖；
    # qq_interaction 调用时 nonebot 已初始化、doupo 已加载。
    from . import commands as cmd_mod  # noqa: PLC0415
    from . import card as card_mod  # noqa: PLC0415
    from . import skill_view as sv  # noqa: PLC0415
    # ⚠️ 必须 from .store import STORE，不能 from . import store：
    # doupo/__init__.py 里有模块级 `store = store_mod.STORE`，包属性 `store`
    # 已被 Store 实例遮蔽，`from . import store` 会拿到实例而非子模块。
    from .store import STORE as _STORE  # noqa: PLC0415
    from src.game_mode import set_mode  # noqa: PLC0415
    from src.game_compat import send_card_via_channel  # noqa: PLC0415

    # store 单例：与 doupo/__init__.py 共享 store.STORE（同一进程同一实例），
    # 保证按钮点击读到的是玩家真实存档（而不是新建的空库）。
    # 若插件尚未 load()（极早期点击），这里补一次 load（幂等）。
    store = _STORE
    try:
        await store.load()
    except Exception:  # noqa: BLE001 — load 幂等且失败不阻断本次回复
        pass

    user_key = str(full_ctx.get("user_key") or "")
    openid = user_key.split(":")[-1] if ":" in user_key else user_key
    gid = str(full_ctx.get("group_key") or "").split(":")[-1] or openid

    # 锁定斗破模式（按钮来自斗破卡，共享口令不许串到修仙）
    try:
        await set_mode(openid, "doupo")
    except Exception:  # noqa: BLE001 — 模式落在 store 之外，失败也不阻断本条回复
        pass

    # shape="ruin" 的战斗会把战况写进这个 dict，随卡一起出（只发一条）。
    # 必须在调用之前初始化，否则会被下面的卡片分支重置成 None。
    ruin_report = None
    fn = getattr(cmd_mod, fn_name)
    # 2026-11-28：塔类回执的按钮组要按**这次结果**选（入塔/还差几分钟/结算/触顶/没火能），
    # 写死一个 key 必然给玩家挂上此刻用不上的按钮。
    state_key = ""
    # 2026-11-26：「炼制傀儡」按钮要与手打口令出**同一张成傀卡**，而成傀卡需要
    # 命令把战果写进 report（``cmd_craft_puppet(..., report=rep)``）。这里提前把
    # report 传进去，渲染段据此出卡；失败/资格不足仍然是文本（与口令一致）。
    craft_report: dict | None = None
    try:
        if cmd == "炼制傀儡":
            craft_report = {}
            msg = await fn(store, openid, None, (arg_override or "").strip(),
                           report=craft_report)
        elif shape == "enter":
            # 按钮点击无昵称上下文；与 __init__._name 的兜底一致（道友<openid 后4位>）
            name = str(full_ctx.get("sender_name", "") or "") or ("道友" + openid[-4:])
            msg = await fn(store, openid, name, gid)
        elif shape == "gid":
            msg = await fn(store, gid)
        elif shape == "ruin":
            # 战况写进 ruin_report，随卡一起发；不再另发一条文字战报。
            ruin_report = {}
            msg = await fn(store, openid, None, report=ruin_report)
        elif fn_name == "cmd_furnace_enter":
            msg, state_key = await cmd_mod.cmd_furnace_enter_state(store, openid)
        elif shape == "qq_str":
            msg = await fn(store, openid, (arg_override or "").strip())
        else:  # "qq"
            msg = await fn(store, openid)
    except Exception as e:  # noqa: BLE001 — CLOSE-02 记全不静默吞
        from nonebot.log import logger  # noqa: PLC0415

        logger.warning("doupo_button_dispatch_failed cmd=%s: %s: %s" % (cmd, type(e).__name__, e))
        msg = "（按钮处理出错，请重试或手打口令）"

    # 出卡口令：card.render_* + 带按钮再下发；渲染失败降级为纯文本
    # 2026-11-26：`send_key` 允许把「视图」和「按钮族」分开（查看丹药卡就是这样：
    # 卡片走 item:<丹名> 的逐丹按钮，回执本身不是 use_text）。
    send_key = state_key or card_key
    if card_key:
        png = None
        try:
            p = await store.get_player(openid)
            # ⚠️ 每张卡的入参形状不同，**不许**统一 `renderer(p)` 糊过去。
            #    2026-11-18 事故：傀儡卡签名是 render_puppet(roster, elig, p)、
            #    遗迹卡是 render_ruin(state, day)，被 `renderer(p)` 调用后把玩家 dict
            #    当成名录/当日状态，渲出「持有 0 具 / 今日进度 0/3」的假卡（还不报错）。
            #    所以非 (p) 形状的卡必须在 card 里提供「按 qq 取数」的唯一入口。
            if card_key == "puppet":
                if p:
                    png = await card_mod.render_puppet_for(openid, p)
            elif card_key == "ruin":
                if p:
                    png = await card_mod.render_ruin_for(openid, "", None, ruin_report)
            elif card_key == "codex":
                if p:
                    png = await card_mod.render_codex_for(openid, p)
            elif card_key == "battle":
                # render_battle(last_battle, qq) 首参是战报不是玩家 dict；
                # 统一 renderer(p) 会渲出假卡，故走按 qq 取数的唯一入口。
                png = await card_mod.render_battle_for(openid, p)
            elif cmd == "炼制傀儡" and craft_report is not None:
                # 成傀卡：手打「炼制傀儡」炼成后出这张，按钮点了也必须一样。
                # 失败/资格不足不出卡（craft_report.ok 为假），回退文本与口令同口径。
                if craft_report.get("ok"):
                    png = await card_mod.render_craft_for(craft_report, qq=openid)
                    if png:
                        send_key = "craft"
            elif card_key == "use_text" and cmd == "查看":
                # 手打「查看 X」出物品详情卡；点「查看」按钮不能只回一段文字
                # （同一个动作两种结果，玩家会以为按钮坏了）。
                # 2026-11-30：手打路径已扩到「物品 → 火焰 → 斗技」三段（见
                # __init__.view_cmd），按钮这条必须同序同结果，否则同一次点击
                # 手打能出卡、点按钮只出文字。
                _a = (arg_override or "").strip()
                _nm = cmd_mod.item_lookup(_a) if _a else ""
                if _nm and p:
                    png = await card_mod.render_item_detail(p, _nm)
                    if png:
                        send_key = "item:%s" % _nm
                elif _a and p:
                    _f = next((n for n in cmd_mod._fview.all_flame_names()
                               if _a in n or n in _a), "")
                    if _f:
                        png = await card_mod.render_flame_detail(p, _f)
                        if png:
                            send_key = "flame:%s" % _f
                    else:
                        _hit, _ = sv.skill_lookup(p, _a)
                        _s = str((_hit or {}).get("name") or "")
                        if _s:
                            png = await card_mod.render_skill_detail(p, _s)
                            if png:
                                send_key = "skill:%s" % _s
            else:
                renderer = getattr(card_mod, _CARD_RENDER.get(card_key, "render_" + card_key), None)
                if p and renderer is not None:
                    if card_key == "rank":
                        # render_rank(top: list) 与其它 render_*(p) 签名不同
                        top = (await store.all_players(gid))[:10]
                        png = await renderer(top)
                    else:
                        png = await renderer(p)
        except Exception:  # noqa: BLE001 — 出图失败降级文本，绝不静默吞消息
            png = None
        if png:
            try:
                ret = await send_card_via_channel(full_ctx, png, send_key)
                if isinstance(ret, dict) and ret.get("ok"):
                    return True
            except Exception:  # noqa: BLE001 — 降级文本
                pass

    # 文本回复（无图 / 出图失败 / 纯操作口令）
    # 2026-11-25：card_key 非空时**连按钮一起发**。此前只发 text，导致
    # 「提示型 card_key」（如 auto_tower_prompt，没有 render_* 可出图）点进去
    # 只看到一段没有按钮的提示——玩家还得手打，等于白加按钮。
    # 2026-11-26 傀儡出战：回执上「每具一颗直接出战按钮」由命令层 arm（见
    # commands_puppet._arm_deploy_buttons），此处不重复取数——文本入口与按钮入口
    # 共用同一个 arm 点，两边的按钮族不会漂移。
    _kcmd = ("doupo:" + card_key) if card_key else ""
    if card_key == "battle":
        # 无战报/出图失败时与手打口令的文本兜底同键，保住「继续战斗/任务」
        # 三个按钮；不然只挂「战斗评价」，玩家又得手打。
        _kcmd = "doupo:review_text"
    try:
        await get_channel(OFFICIAL).send(
            full_ctx, Outgoing(text=msg, keyboard_cmd=_kcmd))
    except Exception as e:  # noqa: BLE001
        from nonebot.log import logger  # noqa: PLC0415

        logger.warning("doupo_button_text_send_failed cmd=%s: %s: %s" % (cmd, type(e).__name__, e))
    return True


async def dispatch_custom(bot: Any, full_ctx: dict, cmd: str) -> bool:
    """玩家自定义按钮点击（2026-11-18）：``doupo:cbtn:<口令>`` → 真口令分发。

    解析哨兵 → 拆「首词 + 参数」→ 首词查 :data:`_PLAN` 走同一套 ``commands.cmd_*``
    （业务零分叉），带参口令（如 ``买 血灵草 2``）把参数传给 ``qq_str`` 形态函数。
    首词不在 _PLAN（如自定义了不被按钮系统支持的口令）→ 返 False 放行，
    由 qq_interaction 记日志，绝不静默吞。
    """
    real = parse_custom_cmd(cmd)
    if not real:
        return False
    parts = real.split()
    head, arg = parts[0], " ".join(parts[1:])
    if head not in _PLAN:
        from nonebot.log import logger  # noqa: PLC0415

        logger.warning("doupo_custom_button_unsupported head=%s raw=%s" % (head, real))
        return False
    return await dispatch_button(bot, full_ctx, head, arg_override=arg)
