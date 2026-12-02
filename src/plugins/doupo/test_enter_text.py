# -*- coding: utf-8 -*-
"""入道开场文案土豆文风门禁（自带 runner，exit-code 可验证）。

三层：
  1. 行为：render 输出命中全部锚点 / 玩法信息 / 白描，无 AI 说教味；
  2. 结构契约：cmd_enter 只调 _enter.render，旧文案不在 commands.py 内联；
  3. 变异反证：把这次真实犯过的错（说教口吻 / 删锚点 / 掏空白描）
     故意塞回，检查函数必须报红——从来没报错的检查等于没加。

按文件路径加载 enter_text，绝不 import doupo 包（避免建示例 sqlite）。
运行：python src/plugins/doupo/test_enter_text.py     # exit 0 = 全绿
"""
from __future__ import annotations

import ast
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))

_spec = importlib.util.spec_from_file_location(
    "_doupo_enter_text", os.path.join(HERE, "enter_text.py"))
et = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(et)

_PASS = 0
_FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global _PASS, _FAIL
    if ok:
        _PASS += 1
        print("PASS " + name)
    else:
        _FAIL += 1
        print("FAIL %s %s" % (name, detail))


def problems(text: str) -> list[str]:
    """文案检查：返回问题清单；空列表 = 全绿。文案层守门真源。"""
    bad: list[str] = []
    for w in et.AI_SMELL:
        if w in text:
            bad.append("AI说教回潮「%s」" % w)
    for w in et.MUST_INFO:
        if w not in text:
            bad.append("玩法信息丢失「%s」" % w)
    hits = sum(1 for w in et.NARRATION_MARKERS if w in text)
    if hits < et.MIN_NARRATION_HITS:
        bad.append("白描不足 %d<%d" % (hits, et.MIN_NARRATION_HITS))
    return bad


async def _behavior() -> None:
    text = et.render("斗之气一段", "八极崩")
    check("锚点 玄重尺", "玄重尺" in text)
    check("锚点 境界", "【斗之气一段】" in text)
    check("锚点 首技", "【八极崩】" in text)
    check("玩法信息/锚点齐全", not problems(text), str(problems(text)))
    # 与既有 test_doupo_flame_grant.py:128 契约对齐：入道回包不提送火
    check("入道不提送火",
          not any(x in text for x in ("数值异火", "入道赐下", "本宗异火")))
    # 境界 / 首技由调用方注入，非写死
    text2 = et.render("斗者", "佛怒火莲")
    check("境界可注入", "【斗者】" in text2 and "斗之气一段" not in text2)
    check("首技可注入", "【佛怒火莲】" in text2 and "八极崩" not in text2)


def _structure() -> None:
    src = open(os.path.join(HERE, "commands.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, ast.AsyncFunctionDef) and n.name == "cmd_enter"), None)
    check("cmd_enter 存在", fn is not None)
    if fn is None:
        return
    seg = ast.get_source_segment(src, fn) or ""
    check("cmd_enter 调 render", "_enter.render(" in seg, seg[-160:])
    check("cmd_enter 不再内联旧说教",
          "不可贪多" not in seg and "火有寻常与绝世之别" not in seg)
    check("commands.py 无旧文案字面量",
          "斗技要一门门学" not in src and "火有寻常与绝世之别" not in src)


def _mutation() -> None:
    """变异反证：三类真实犯过的错必须被 problems() 拦下。"""
    good = et.render("斗之气一段", "八极崩")
    check("反例0 正例全绿", problems(good) == [], str(problems(good)))

    bad_smell = good + "\n斗技要一门门学，不可贪多。"
    check("反例1 塞回说教口吻必红",
          any("AI说教回潮" in p for p in problems(bad_smell)), str(problems(bad_smell)))

    bad_anchor = good.replace("玄重尺", "铁尺")
    check("反例2 删玄重尺锚点必红",
          any("玄重尺" in p for p in problems(bad_anchor)), str(problems(bad_anchor)))

    bad_info = good.replace("九星突破", "打一架")
    check("反例3 删异火路径必红",
          any("九星突破" in p for p in problems(bad_info)), str(problems(bad_info)))

    bad_flat = ("你已入道。【斗之气一段】【八极崩】。发送人物、战斗、学斗技、帮助。"
                "收服火，九星突破找强敌。")
    check("反例4 掏空白描必红",
          any("白描不足" in p for p in problems(bad_flat)), str(problems(bad_flat)))


def main() -> int:
    import asyncio
    asyncio.run(_behavior())
    _structure()
    _mutation()
    print("-" * 56)
    print("入道文案门禁：%d passed, %d failed" % (_PASS, _FAIL))
    return 1 if _FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
