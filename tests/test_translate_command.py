# -*- coding: utf-8 -*-
"""tests/test_translate_command.py —— 「翻译」口令回退契约（2026-12-12）

背景（用户原话）：
    「你做的这个翻译不行啊，我不要你这个，你给我改回去，用旧的，
      然后输出纯文本就行，不要图片。」

即：翻译口令必须回到 `warframe.translate_text`（战甲/武器 中文名 ↔ 英文名 ↔
外号 + 小词表兜底），并且**输出纯文本**（方便复制），不出图片卡。

本测试锁四件事：
  1. `warframe.translate_text` 本身仍可用（中→英 / 英→中 / 外号 / 未命中兜底）；
  2. 口令层三处入口（`_handle` 纯文本直通、`dispatch`、`#wf 翻译`）全部调用
     **旧实现**，不再引用 `wf_translate`；
  3. 纯文本直通分支**早于** `await dispatch(...)`——晚于它就会先渲染
     guide/text 两张图再降级文本，等于又变回图片；
  4. 新模块 `wf_translate.py` 已删除（不留重复功能入口），帮助文案不再吹
     「36k 全词汇」。

运行：py -3 -m pytest tests/test_translate_command.py -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from src.plugins.qq_bridge.game_tools import warframe  # noqa: E402

_GT_INIT = ROOT / "src" / "plugins" / "qq_bridge" / "game_tools" / "__init__.py"
_OLD_MODULE = ROOT / "src" / "plugins" / "qq_bridge" / "game_tools" / "wf_translate.py"


def _src() -> str:
    return _GT_INIT.read_text(encoding="utf-8")


# ---------------- 1. 旧实现功能仍可用 ----------------
@pytest.mark.parametrize("word,expects", [
    ("咖喱", ("Excalibur", "圣剑", "咖喱棒")),        # 外号 → 战甲
    ("毒妈", ("Saryn",)),                            # 外号 → 战甲
    ("rubico prime", ("绝路", "Rubico Prime")),      # 英文 → 中文
    ("绝路 Prime", ("Rubico Prime",)),               # 官方中文 → 英文
    ("充沛", ("Energize",)),                         # 小词表兜底
])
def test_old_translate_still_works(word, expects):
    out = warframe.translate_text(word)
    assert out and not out.startswith("格式："), f"「{word}」无输出"
    for e in expects:
        assert e.lower() in out.lower(), f"「{word}」缺 {e}：{out!r}"


def test_empty_arg_returns_usage():
    assert "格式" in warframe.translate_text("")


def test_unknown_word_falls_back_to_wiki():
    out = warframe.translate_text("没见过这个词xyz")
    assert "灰机" in out


def test_output_is_plain_text_not_markup():
    """纯文本契约：不得夹带卡片标记 DSL（@ttl| / @title| …）。"""
    out = warframe.translate_text("咖喱")
    for marker in ("@ttl|", "@title|", "@sub|", "@stat|", "@shout|"):
        assert marker not in out


# ---------------- 2. 口令层走旧实现 ----------------
def test_three_entries_call_old_implementation():
    src = _src()
    assert src.count("warframe.translate_text(") >= 3, (
        "翻译入口少于 3 处（_handle 直通 / dispatch / #wf 翻译）")
    # 注释里允许出现「wf_translate」说明历史，代码行里绝不允许
    code_lines = [ln for ln in src.splitlines()
                  if ln.strip() and not ln.lstrip().startswith("#")]
    bad = [ln.strip() for ln in code_lines if "wf_translate" in ln]
    assert not bad, "仍引用新模块：" + " | ".join(bad)


def test_new_module_removed():
    assert not _OLD_MODULE.exists(), "wf_translate.py 未删除，会留下重复功能入口"


# ---------------- 3. 直通分支必须早于 dispatch ----------------
def test_plain_text_passthrough_precedes_dispatch():
    src = _src()
    i_pass = src.find('if cmd in ("翻译",):')
    i_disp = src.find("reply = await dispatch(cmd, arg")
    assert i_pass > 0 and i_disp > 0
    assert i_pass < i_disp, (
        "翻译直通分支在 dispatch 之后 → 会先渲染两张图再降级文本")
    # 直通分支内部必须是 bot.send 发字符串，不许走卡片渲染
    seg = src[i_pass:i_pass + 700]
    assert "bot.send(event, warframe.translate_text(arg))" in seg, seg[:300]
    assert "render" not in seg and "_send_card" not in seg


# ---------------- 4. 帮助文案与实现一致 ----------------
def test_help_text_not_overselling():
    src = _src()
    assert "36k" not in src, "帮助文案仍写 36k 全词汇，与旧实现不符"
    assert warframe.help_text().count("翻译") >= 1


# ---------------- 5. 物品表覆盖（2026-12-12 补齐） ----------------
# 旧实现只认战甲/武器，用户实测「翻译 腐蚀投射」直接回「词表里没有」。
@pytest.mark.parametrize("zh,en,cat", [
    ("腐蚀投射", "Corrosive Projection", "战甲MOD"),
    ("适应", "Adaptation", "战甲MOD"),
    ("生命力", "Vitality", "战甲MOD"),
    ("聚精会神", "Intensify", "战甲MOD"),
])
def test_mod_translate_zh2en(zh, en, cat):
    out = warframe.translate_text(zh)
    assert en in out, f"「{zh}」没翻出 {en}：{out!r}"
    assert cat in out, f"「{zh}」缺类型 {cat}：{out!r}"


def test_new_mod_extra_source():
    """DE 新导出才有的卡（旁路 mod_full_extra），同步后不重启也要认得。"""
    out = warframe.translate_text("腐蚀扳机")
    assert "Caustic Induction" in out, out


def test_mod_translate_en2zh():
    out = warframe.translate_text("corrosive projection")
    assert "腐蚀投射" in out, out


def test_never_fake_english_from_internal_names():
    """绝不能用 dict.zh.json 的内部效果名反推英文（上一版被否决的直接原因）。"""
    out = warframe.translate_text("腐蚀投射")
    assert "Enemy Armor Reduction Buff" not in out
    out2 = warframe.translate_text("野马")
    assert "Hand Cannon" not in out2, out2


@pytest.mark.parametrize("bare,en", [
    ("充沛", "Arcane Energize"),
    ("壁垒", "Arcane Barrier"),
    ("神盾", "Arcane Aegis"),
    ("加速", "Arcane Acceleration"),
])
def test_arcane_bare_name(bare, en):
    """裸名要能查：玩家不会去打「赋能·充沛」这种带点的全名。"""
    out = warframe.translate_text(bare)
    assert en in out, f"「{bare}」没翻出 {en}：{out!r}"


def test_ability_translate():
    assert "Shuriken" in warframe.translate_text("手里剑")
    assert "Blade Storm" in warframe.translate_text("剑刃风暴")


@pytest.mark.parametrize("zh,en", [
    ("病毒", "Viral"), ("腐蚀", "Corrosive"), ("辐射", "Radiation"),
    ("中纪", "Neo"), ("后纪", "Axi"),
])
def test_exact_terms(zh, en):
    out = warframe.translate_text(zh)
    assert en in out, f"「{zh}」没翻出 {en}：{out!r}"


def test_exact_terms_reverse():
    assert "后纪" in warframe.translate_text("Axi")
    assert "病毒" in warframe.translate_text("viral")


def test_no_false_hit_between_mod_and_element():
    """「腐蚀投射」是 MOD，不能被「腐蚀」这个伤害类型子串吃掉；反过来说
    「磁力」是战甲 Mag，不能被 Magnetic 抢走（上一版就栽在这里）。"""
    assert "Corrosive Projection" in warframe.translate_text("腐蚀投射")
    assert "Magnetic" not in warframe.translate_text("磁力")
    assert "Mag" in warframe.translate_text("磁力")
