# -*- coding: utf-8 -*-
"""多人设库验收（2026-10-21，persona.py）。

覆盖：
  1. 默认人设 = benmiao，正文＝天津味管家（称用户老板、无猫自称），且与 Config 同一份
  2. 人设库能加载抓取来的 10 个外部人设（data/personas/*.json）
  3. 切换：set_scope 后 prompt_for 跟着变；clear_scope 回全局
  4. custom id → 沿用 Config.AI_SYSTEM_PROMPT（向后兼容老用法）
  5. 未知 id → 给默认人设（记日志），不崩、不伪装成请求的人设
  6. 写入/删除：内置不可覆盖不可删；导入的可存可删（用临时目录，不碰真实库）
  7. sticker_hint / notice 随人设变（不再是硬编码的默认人设口癖）
  8. 群聊 scope 不受 active.json 里的私聊人设覆盖影响

机器判定：pytest assert + 非零退出码。
运行：cd qq_bridge && .venv/Scripts/python.exe -m pytest tests/test_persona.py -v
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# 与 test_tools_fc.py 同款：插 src/plugins 保持单份 qq_bridge 命名空间
sys.path.insert(0, str(ROOT / "src" / "plugins"))

from qq_bridge.config import Config  # noqa: E402
from qq_bridge.persona import (  # noqa: E402
    BUILTINS, CUSTOM_ID, DEFAULT_ID, Persona, PersonaStore)


def test_default_persona_is_tianjin_and_calls_user_boss():
    """默认人设 = 天津味儿 + 管用户叫「老板」+ 不用猫自称（2026-11-29 用户要求）。

    这是用户一耳朵能听出来的东西：把「自称本喵」放回去，这条必须红。
    正文只有一份（persona 直接引用 Config._AI_SYSTEM_DEFAULT），所以顺带守住
    「改一处漏一处」的老坑——两份文本已经不存在了。
    """
    prompt = BUILTINS[DEFAULT_ID].prompt
    assert prompt, "默认人设正文不能为空"
    assert prompt is Config._AI_SYSTEM_DEFAULT, "必须引用同一份正文，不许本地另抄"
    assert "老板" in prompt, "必须管用户叫老板"
    assert "天津" in prompt, "必须声明天津口音"
    assert "本喵" not in prompt, "不许再自称本喵"
    assert "喵" not in prompt, "不许留猫腔（喵星人/喵喵叫之类）"


def test_no_benmiao_self_reference_anywhere():
    """机器人**所有**硬编码文案里都不许再出现「本喵」（2026-11-29 用户要求）。

    人设正文只是一半：用户日常看到的是这些写死的话术（权限提示、语音用法、
    AI 模式开关、生图排队…）。漏一句就穿帮，所以整棵 qq_bridge 源码一起扫。
    人设正文已经在上一例里单独守；这里守的是散落各处的回执文案。
    """
    base = ROOT / "src" / "plugins" / "qq_bridge"
    hits = []
    for p in sorted(base.rglob("*.py")):
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if "本喵" in line:
                hits.append("%s:%d" % (p.relative_to(ROOT), i))
    assert not hits, "还有硬编码「本喵」：%s" % hits[:5]


def test_group_scope_uses_default_persona_not_private_override():
    """群里落到默认天津人设：active.json 里的私聊覆盖不能串到群聊。

    真实踩点：active.json 有 {"u:<QQ号>": "luna"}，只对那个私聊会话生效；
    群聊 scope（g:...）必须还是默认人设，否则群里会突然变成露娜。
    """
    store = PersonaStore()
    Config.AI_PERSONA = DEFAULT_ID
    assert store.current_id("g:123456") == DEFAULT_ID
    assert store.prompt_for("g:123456") == BUILTINS[DEFAULT_ID].prompt


def test_library_loads_scraped_personas():
    """人设库应能加载抓取来的外部人设（至少 10 个）。"""
    store = PersonaStore()
    ids = {p.id for p in store.all()}
    assert DEFAULT_ID in ids and CUSTOM_ID in ids
    external = ids - set(BUILTINS)
    assert len(external) >= 10, "外部人设少于 10 个：%s" % sorted(external)
    # 抽样：露娜存在且有正文与来源
    luna = store.get("luna")
    assert luna is not None and luna.prompt
    assert luna.source  # 记了来源（可追溯）
    # 适配后的正文不得残留编码 Agent 专属指令
    for kw in ("emotion_sense", "{{", "工作目录"):
        assert kw not in luna.prompt


def test_switch_persona_per_scope(tmp_path):
    store = PersonaStore(tmp_path)
    store.save(Persona(id="tmp_a", name="临时A", prompt="我是A"))
    # 全局默认
    Config.AI_PERSONA = DEFAULT_ID
    assert store.current_id("g:1") == DEFAULT_ID
    assert store.prompt_for("g:1") == BUILTINS[DEFAULT_ID].prompt
    # 切换 g:1，其它会话不受影响
    assert store.set_scope("g:1", "tmp_a") is True
    assert store.prompt_for("g:1") == "我是A"
    assert store.prompt_for("g:2") == BUILTINS[DEFAULT_ID].prompt
    # 清覆盖 → 回全局
    assert store.clear_scope("g:1") is True
    assert store.prompt_for("g:1") == BUILTINS[DEFAULT_ID].prompt
    # 未知 id 不能切
    assert store.set_scope("g:1", "不存在的人设") is False


def test_custom_id_uses_config_prompt(tmp_path):
    """custom = 老用法逃生口：直接用 Config.AI_SYSTEM_PROMPT。"""
    store = PersonaStore(tmp_path)
    Config.AI_PERSONA = CUSTOM_ID
    old = Config.AI_SYSTEM_PROMPT
    try:
        Config.AI_SYSTEM_PROMPT = "手搓人设文本"
        assert store.prompt_for("g:9") == "手搓人设文本"
    finally:
        Config.AI_SYSTEM_PROMPT = old
        Config.AI_PERSONA = DEFAULT_ID


def test_unknown_persona_falls_back_to_default(tmp_path):
    """配了不存在的 id → 给默认人设（不崩、不装成请求的人设）。"""
    store = PersonaStore(tmp_path)
    Config.AI_PERSONA = "压根没这个人设"
    try:
        assert store.current("g:1").id == DEFAULT_ID
    finally:
        Config.AI_PERSONA = DEFAULT_ID


def test_builtin_protected_and_imported_removable(tmp_path):
    store = PersonaStore(tmp_path)
    # 内置不可覆盖（save 抛错）、不可删
    with pytest.raises(ValueError):
        store.save(Persona(id=DEFAULT_ID, name="冒名", prompt="x"))
    assert store.remove(DEFAULT_ID) is False
    # 导入的可存可删
    store.save(Persona(id="tmp_b", name="临时B", prompt="我是B"))
    assert store.get("tmp_b").prompt == "我是B"
    assert store.remove("tmp_b") is True
    assert store.get("tmp_b") is None


def test_sticker_hint_follows_persona(tmp_path):
    """表情人设句跟着人设走（不再是硬编码猫管家）。"""
    store = PersonaStore(tmp_path)
    store.save(Persona(id="tmp_c", name="临时C", tagline="测试标语",
                       prompt="我是C", sticker_hint="人设一致性：我是C。"))
    Config.AI_PERSONA = DEFAULT_ID
    assert "天津" in store.hint_for("g:1")  # 默认人设自己的句子
    store.set_scope("g:1", "tmp_c")
    assert store.hint_for("g:1") == "人设一致性：我是C。"
    assert "天津" not in store.hint_for("g:1")
    store.clear_scope("g:1")


def test_notice_follows_persona(tmp_path):
    """慢任务探路话必须跟着人设走（2026-11-18 用户：人设也要符合）。

    真实场景：源码问答要跑二三十秒，机器人得先开口说一句。
    那句话是**机器人本人**在说话，不能是客服腔，也不能换了人设还带别人家的口癖。
    """
    store = PersonaStore(tmp_path)
    Config.AI_PERSONA = DEFAULT_ID
    # 默认人设：自己的说法（有脾气、短、不带猫自称）
    notice = store.notice_for("g:1")
    assert "本喵" not in notice and "喵" not in notice
    assert "稍等" not in notice and "正在" not in notice, "别用客服腔"
    assert 10 <= len(notice) <= 30, "探路话要短：%r" % notice

    # 显式配了 notice 的人设 → 用它自己的
    store.save(Persona(id="tmp_n", name="临时N", prompt="我是N",
                       notice="别催，我去翻代码，二十秒。"))
    store.set_scope("g:1", "tmp_n")
    assert store.notice_for("g:1") == "别催，我去翻代码，二十秒。"
    assert "本喵" not in store.notice_for("g:1")

    # 没配 notice 的人设 → 中性兜底，绝不能串到别人的口癖
    store.save(Persona(id="tmp_m", name="临时M", prompt="我是M"))
    store.set_scope("g:2", "tmp_m")
    fb = store.notice_for("g:2")
    assert fb
    for bad in ("本喵", "露娜", "稍等", "正在"):
        assert bad not in fb, "兜底串味：%r 含 %r" % (fb, bad)
    store.clear_scope("g:1")
    store.clear_scope("g:2")


def test_notice_roundtrip_in_json():
    """notice 要能存进人设 JSON 再读回来（配置页/导入导出不能丢）。"""
    p = Persona(id="x", name="X", prompt="p", notice="我去查，等着。")
    again = Persona.from_dict(p.to_dict())
    assert again is not None and again.notice == "我去查，等着。"


def test_notice_fallback_matches_tool_default():
    """人设库兜底文案 == 工具上写的那句（两处漂移会导致「有时客服腔有时不」）。"""
    from qq_bridge.persona import NOTICE_FALLBACK
    assert NOTICE_FALLBACK == "翻源码去了，二十来秒，别催。"
    src = (ROOT / "src/plugins/qq_bridge/tools/builtins.py").read_text(encoding="utf-8")
    assert 'progress_text="%s"' % NOTICE_FALLBACK in src
