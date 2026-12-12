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
    from src.plugins.qq_bridge.game_tools import NATURAL_CMDS, ZERO_ARG_OK
    check("口令已登记", "译" in NATURAL_CMDS and "wf译" in NATURAL_CMDS)
    check("零参数白名单已登记", "译" in ZERO_ARG_OK)
    src = (ROOT / "src/plugins/qq_bridge/game_tools/__init__.py").read_text(encoding="utf-8")
    check("分发分支存在", 'cmd in ("译", "译词", "wf译", "WF译")' in src)
    check("帮助文案存在", "全词汇中英互译" in src)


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
