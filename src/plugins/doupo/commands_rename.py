# -*- coding: utf-8 -*-
"""斗破苍穹 · 改名命令组（2026-12-06 从 commands.py 拆出）。

为什么独立成模块
----------------
``commands.py`` 已贴 200KB 上传红线（204800 B）。本轮「改名」约 3.4KB 加进去
后 blob 从 203262 B 涨到 206625 B，被 ``.githooks/pre-commit`` 直接拦下，
按红线只能开新文件。与 ``commands_craft.py`` / ``commands_puppet.py`` 同构。

兼容性（红线）
--------------
* ``commands.py`` 末尾 re-export ``NAME_MIN_LEN`` / ``NAME_MAX_LEN`` / ``cmd_rename``
  —— ``__init__.py`` matcher、``test_commands`` 一律仍走 ``commands.cmd_rename``。
* ``_player`` / ``NOT_ENTERED`` 通过 ``_cmds.xxx`` 运行时取，循环导入下安全。

为什么要有这条口令（用户 2026-12-06）
--------------------------------------
入道名号取的是 QQ 群名片 / 昵称（``__init__._name``：card → nickname →
``道友 + openid 后 4 位``），按钮入道那条更是直接兜成「道友XXXX」。群里
一堆人顶着「道友1234」或一串表情，卡面印出来谁也不认识谁。本条只改显示名，
不动任何数值与存档结构。
"""
from __future__ import annotations

import re

from . import commands as _cmds

#: 名号长度上下限。「人物」卡标题、战力榜、战报都印这个名字，太长会挤成折行。
NAME_MIN_LEN = 1
NAME_MAX_LEN = 12
#: 卡面字体（doupo_kai.ttf）画不出来的区间：emoji 与杂项符号。命中直接拒绝并说明，
#: 不做「悄悄删掉」——玩家会以为改名没生效。
_NAME_BAD_RANGES = ((0x1F000, 0x1FAFF), (0x2600, 0x27BF), (0xFE00, 0xFE0F),
                    (0x2190, 0x21FF), (0x2B00, 0x2BFF))
#: 冒充类字样：群里顶着「系统/官方/客服」发假公告是常见骗术，名号层面先拦一道。
_NAME_BANNED = ("系统", "官方", "客服", "管理员", "机器人", "公告", "GM", "gm")


async def cmd_rename(store, qq, new_name) -> str:
    """改玩家名号。只写 ``p["name"]``，不碰任何数值。

    * 无参数 → 回当前名号 + 用法（不报错，别让玩家猜）；
    * 长度 / 表情 / 冒充 / 同群重名 → 各自一句明确理由；
    * 成功 → 回「旧名 → 新名」，并存档。
    """
    p = await _cmds._player(store, qq)
    if not p:
        return _cmds.NOT_ENTERED
    old = str(p.get("name") or "")
    raw = str(new_name or "").replace("\u3000", " ").strip()
    if not raw:
        return (f"你现在的名号是【{old}】。\n"
                f"改名：改名 <新名>　例：改名 萧炎"
                f"（{NAME_MIN_LEN}~{NAME_MAX_LEN} 个字，纯文字、不能带表情）")
    name = re.sub(r"\s+", " ", raw)
    if any(lo <= ord(c) <= hi for c in name for lo, hi in _NAME_BAD_RANGES):
        return "名号里不能有表情/符号（卡面字体画不出来，改了你也看不见），换纯文字试试。"
    if not (NAME_MIN_LEN <= len(name) <= NAME_MAX_LEN):
        return "名号要 %d~%d 个字，你给了 %d 个字。" % (
            NAME_MIN_LEN, NAME_MAX_LEN, len(name))
    hit = next((b for b in _NAME_BANNED if b in name), "")
    if hit:
        return f"名号里不能带「{hit}」（容易被当成冒充官方）。"
    if name == old:
        return f"你现在的名号就是【{name}】，没改动。"
    # 同群重名：战力榜只印名字不印号，两个人同名会分不清谁是谁。
    others = await store.all_players(group=str(p.get("group") or ""))
    for o in others:
        if str(o.get("qq")) == str(qq):
            continue
        if str(o.get("name") or "") == name:
            return f"本群已经有人叫【{name}】了，换一个吧。"
    p["name"] = name
    await store.put_player(p)
    return f"名号已改：【{old}】→【{name}】。"
