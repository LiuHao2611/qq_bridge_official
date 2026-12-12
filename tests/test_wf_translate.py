# -*- coding: utf-8 -*-
"""wf_translate 全词汇互译回归（2026-12-12）。

覆盖实测踩过的坑：长描述混入、内部效果名、外号方向、新 MOD 不在旧语言表、多义词。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.plugins.qq_bridge.game_tools import wf_translate as t  # noqa: E402
from src.plugins.qq_bridge import game_tools as gt  # noqa: F401,E402


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok), detail))


CHECKS: list[tuple[str, bool, str]] = []


def test_01_index_scale():
    idx = t.indexes()
    check("语言表索引 > 30000 条", len(idx["zh2en"]) > 30000, str(len(idx["zh2en"])))
    check("英文反查 > 20000 条", len(idx["en2zh"]) > 20000, str(len(idx["en2zh"])))
    check("外号索引非空", len(idx["alias2en"]) > 100, str(len(idx["alias2en"])))


def test_02_bidirectional():
    # 官方名双向
    r = t.lookup("托里德")
    check("中→英 托里德=Torid", "Torid" in r["exact"], str(r))
    r = t.lookup("Torid")
    check("英→中 Torid=托里德", "托里德" in r["exact"], str(r))
    # 大小写不敏感
    check("英文大小写不敏感", "托里德" in t.lookup("torid")["exact"])


def test_03_aliases():
    check("外号 牢大→Atlas", "Atlas" in t.lookup("牢大")["exact"], str(t.lookup("牢大")))


def test_04_no_internal_noise():
    # 语言表里的整句描述不能当中译
    r = t.translate_text("Torid")
    check("无长描述混入", "（英文" not in r and "能抛射" not in r, r)
    # 赋能要给官方名，不是内部效果名
    r = t.translate_text("赋能·加速")
    check("赋能给官方名", "Arcane Acceleration" in r and "Long Gun" not in r, r)
    # 伤害类型走规范词
    check("病毒=Viral", t.lookup("病毒")["exact"] == ["Viral"], str(t.lookup("病毒")))
    check("Viral=病毒", t.lookup("Viral")["exact"] == ["病毒"])


def test_05_new_mod_and_relic():
    # 新 MOD 来自 mod_full_extra（旧语言表没有）
    r = t.lookup("腐蚀扳机")
    check("新MOD 腐蚀扳机", "Caustic Induction" in r["exact"], str(r))
    r = t.lookup("扫描水生生命体")
    check("功能型守护MOD", "Locate Creatures" in str(r), str(r))


def test_06_near_and_fallback():
    r = t.lookup("赋能加速")
    check("近似匹配能给候选", bool(r["exact"] or r["near"]), str(r))
    s = t.translate_text("zzzz不存在的词xyz")
    check("未命中给 Wiki 链接", "huijiwiki" in s and "词库里没有" in s, s)
    s = t.translate_text("")
    check("空参数给格式", "格式" in s, s)


def test_07_command_routing():
    """用户要求：把旧的翻译口令覆盖掉，不要搞重复功能口令。

    最终形态：只保留「翻译」/「translate」口令名，实现换成全词汇互译；
    「译」/「wf译」/「译词」等新增口令全部撤掉，不留重复入口。
    """
    from src.plugins.qq_bridge.game_tools import NATURAL_CMDS, ZERO_ARG_OK
    check("旧口令仍在词表", "翻译" in NATURAL_CMDS)
    check("零参数白名单保留旧口令", "翻译" in ZERO_ARG_OK)
    for dup in ("译", "译词", "wf译", "WF译"):
        check("无重复口令：" + dup,
              dup not in NATURAL_CMDS and dup not in ZERO_ARG_OK)
    src = (ROOT / "src/plugins/qq_bridge/game_tools/__init__.py").read_text(encoding="utf-8")
    check("帮助文案指向全词汇", "全词汇中英互译" in src)
    check("无新口令分发分支", 'cmd in ("译", "译词"' not in src)
    check("旧口令走新实现", src.count("wf_translate") >= 2, str(src.count("wf_translate")))
    check("旧小词表实现不再被口令调用",
          'if cmd in ("翻译",):\n        return warframe.translate_text' not in src)
    # 纯文本契约：翻译分支直接返回字符串，不走 send_pic / render_sync
    import re
    blocks = re.findall(r'if (?:cmd|sub) in \([^)]*翻译[^)]*\):(.*?)(?=\n    if |\n        #|\Z)',
                        src, re.S)
    check("找到两个翻译分发入口", len(blocks) >= 2, str(len(blocks)))
    for b in blocks:
        check("翻译分支是纯文本", "_tr.translate_text" in b
              and "send_pic" not in b and "render" not in b, b[:120])



def test_08_e2e_plain_text_only():
    """端到端：翻译 口令只发一条纯文本消息，绝不触发图片渲染。"""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch

    from src.plugins.qq_bridge import game_tools as gt

    class Seg:
        def __init__(self, t, d):
            self.type, self.data = t, d

    class Bot:
        def __init__(self):
            self.sent = []

        async def send(self, ev, msg=None, **kw):
            self.sent.append(msg)
            return {"message_id": 1}

    def event(text):
        s = [Seg("text", {"text": text})]
        return SimpleNamespace(message_type="group", group_id=1, user_id=2,
                               channel="napcat", original_message=s, message=s,
                               get_matcher=lambda: SimpleNamespace(
                                   stop_propagation=lambda: None))

    async def run():
        bot = Bot()
        # 若走图片路径，这两个 mock 会被调用 → 断言失败
        with patch("src.plugins.qq_bridge.media.send_pic",
                   new=AsyncMock(side_effect=AssertionError("译文不该发图片"))) as pic, \
             patch("src.plugins.qq_bridge.pic.render_sync",
                   new=AsyncMock(side_effect=AssertionError("译文不该渲染图片"))) as rnd:
            await gt._handle(bot, event("翻译 托里德"))
        return bot.sent, pic, rnd

    sent, pic, rnd = asyncio.run(run())
    check("翻译 恰好发一条消息", len(sent) == 1, str(len(sent)))
    check("译文是字符串（纯文本）", sent and isinstance(sent[0], str), str(sent)[:80])
    check("译文含 Torid", sent and "Torid" in str(sent[0]), str(sent)[:80])
    check("无图片渲染调用", not pic.called and not rnd.called)


def _run_all() -> int:
    fns = sorted((v for k, v in globals().items()
                  if k.startswith("test_") and callable(v)), key=lambda f: f.__name__)
    for fn in fns:
        fn()
    ok = sum(1 for _, c, _ in CHECKS if c)
    print("[wf_translate] %d/%d pass" % (ok, len(CHECKS)))
    for name, c, detail in CHECKS:
        if not c:
            print("  FAIL:", name, detail[:100])
    return 0 if ok == len(CHECKS) else 1


if __name__ == "__main__":
    raise SystemExit(_run_all())
