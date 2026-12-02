# -*- coding: utf-8 -*-
"""group_fun/registry.py —— 命令识别 + 玩法清单 + 帮助文本（单一真源）。

门禁会核对：GAMES 数量 ≥ 10、每条有名字/示例/别名、ALIASES 无重复冲突、
HELP 覆盖全部 GAMES。任何玩法增减必须只改这里 + engine.py，不许在 handler
里散落硬编码关键词。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Game:
    name: str            # 引擎识别的规范名
    aliases: tuple[str, ...]   # 自然语言 / 命令别名
    example: str         # 给玩家的示例
    desc: str            # 帮助里的说明


#: 12 个玩法（全部确定性、零 LLM，且不与 game_tools 已有 5 个重复）
GAMES: tuple[Game, ...] = (
    Game("骰子", ("骰子", "掷骰", "骰", "dice", "roll", "rd"), "骰 2d6+3", "TRPG 骰子：NdM±K，如 骰 d20 / 骰 3d8+2"),
    Game("猜拳", ("猜拳", "石头剪刀布", "rps"), "猜拳 石头", "和机器人猜拳（石头/剪刀/布）"),
    Game("真心话", ("真心话", "truth"), "真心话", "抽一条真心话题"),
    Game("大冒险", ("大冒险", "dare"), "大冒险", "抽一条大冒险任务"),
    Game("谜语", ("谜语", "猜谜", "riddle"), "谜语", "猜谜语，用「猜答案 X」作答"),
    Game("答案之书", ("答案之书", "翻书", "answer"), "答案之书 今天该不该表白", "向答案之书提问"),
    Game("今日一言", ("今日一言", "一言", "日常一句", "quote"), "今日一言", "按日期固定一句治愈/励志签名"),
    Game("运势签", ("运势签", "求签", "fortune"), "求签", "抽一张运势签（和「抽签」的固定运势不同）"),
    Game("脑筋急转弯", ("脑筋急转弯", "急转弯", "brain"), "急转弯", "脑筋急转弯，用「猜答案 X」作答"),
    Game("飞花令", ("飞花令", "飞花", "feihua"), "飞花令 月", "按关键字接诗句，用「接 <诗句>」"),
    Game("卧底", ("谁是卧底", "卧底", "spy"), "卧底", "多人文字版谁是卧底（报名→发词→投票→揭晓）"),
    Game("海龟汤", ("海龟汤", "turtle"), "海龟汤", "情境推理，用「问 X」提问、「猜汤 X」揭底"),
)

# 游戏进行中的"续话"口令：这些不是新玩法，而是对当前局的追问。
FOLLOWUPS: tuple[str, ...] = ("猜答案", "接", "问", "猜汤", "结束", "取消")


def build_alias_map() -> dict[str, str]:
    """别名 → 规范名。冲突时后者不覆盖前者（门禁检测冲突）。"""
    m: dict[str, str] = {}
    for g in GAMES:
        for a in (g.name,) + g.aliases:
            a = a.strip()
            if a:
                m.setdefault(a, g.name)
    return m


ALIAS_MAP = build_alias_map()


def help_text() -> str:
    lines = ["🎮 群玩菜单（发「群玩 <玩法>」开局）："]
    for i, g in enumerate(GAMES, 1):
        lines.append("%2d. %s —— %s" % (i, g.name, g.desc))
    lines.append("")
    lines.append("示例：骰 2d6+3 ｜ 猜拳 石头 ｜ 谜语 ｜ 飞花令 月 ｜ 海龟汤 ｜ 卧底")
    lines.append("进行中可发：猜答案 X / 接 <诗句> / 问 X / 猜汤 X / 结束")
    return "\n".join(lines)


def match_game(text: str) -> tuple[str | None, str]:
    """从玩家文本识别玩法，返回 (规范名, 剩余参数)。未命中返回 (None, 原文)。

    规则：
    * 必须以玩法别名开头（去空白、去 # / 群玩 前缀由外层处理）；
    * 续话口令（猜答案/接/问/猜汤/结束）优先识别。
    """
    t = (text or "").strip()
    if not t:
        return None, ""
    # 续话口令。海龟汤的「问/猜汤」需映射回「海龟汤」玩法并把口令拼回参数，
    # 否则 engine 收到裸 game="问" 无法路由（engine 的 turtle 分支按 sub 前缀分派）。
    _TURTLE_FU = ("问", "猜汤", "猜")
    for fu in FOLLOWUPS:
        matched = t == fu or t.startswith(fu + " ") or t.startswith(fu + "　")
        if not matched:
            continue
        arg = "" if t == fu else t[len(fu):].strip()
        if fu in _TURTLE_FU:
            return "海龟汤", (fu + (" " + arg if arg else "")).strip()
        return fu, arg
    # 玩法别名（按长度降序，避免「猜」吃掉「猜拳」/「猜谜」）
    for alias in sorted(ALIAS_MAP, key=len, reverse=True):
        if t == alias:
            return ALIAS_MAP[alias], ""
        if t.startswith(alias + " ") or t.startswith(alias + "　"):
            return ALIAS_MAP[alias], t[len(alias):].strip()
    return None, t


def _selfcheck() -> None:
    assert len(GAMES) >= 10, "玩法数量必须 ≥ 10"
    names = [g.name for g in GAMES]
    assert len(set(names)) == len(names), "玩法名重复"
    for g in GAMES:
        assert g.example and g.desc, "玩法缺示例/说明：%s" % g.name
    # 别名冲突：同一 alias 指向两个不同规范名
    seen: dict[str, str] = {}
    for g in GAMES:
        for a in (g.name,) + g.aliases:
            a = a.strip()
            if not a:
                continue
            assert a not in seen or seen[a] == g.name, "别名冲突：%s" % a
            seen[a] = g.name
    # 帮助覆盖
    h = help_text()
    for g in GAMES:
        assert g.name in h, "帮助缺玩法：%s" % g.name


_selfcheck()
