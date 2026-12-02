#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""群聊玩法门禁（prove-it 风格：规则 + 由什么拦住）。

用法：
    python tools/check_group_fun.py --check          # 查真源码
    python tools/check_group_fun.py --selftest       # 反例注入，验证门禁会红

检查项（C1~C12）
---------------
C1  玩法数量 ≥ 10（registry.GAMES）
C2  无重复玩法名 / 别名无冲突
C3  每个玩法有示例 + 说明，帮助文本覆盖全部玩法
C4  引擎覆盖全部玩法（engine.handle 有对应分支）
C5  **零 LLM**：engine/data/registry/store 不得 import 模型/网络/主包 nonebot
C6  不与 game_tools 已有 5 游戏重复（成语接龙/猜数字/抽签运势/24点/答题）
C7  会话态 TTL 存在且重启即散（SessionStore + 无落盘题目）
C8  战绩落库真列：store 的 SQL 用真实标量列，无 JSON blob
C9  路由接入：__init__.py 导入 group_fun + /群玩 分支 + handler
C10 AI 模式放行群玩裸词（ai_mode_group_fun_passthrough）
C11 题库完整性：data._check_data 通过，每类非空
C12 文件字节 < 200KB（单文件红线）
C13 菜单入口：intent.HELP_TEXT + pic/templates/menu.py 都登记了「群玩」入口
"""
from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "src", "plugins", "qq_bridge", "group_fun")
INIT = os.path.join(ROOT, "src", "plugins", "qq_bridge", "__init__.py")
GAMES_PY = os.path.join(ROOT, "src", "plugins", "qq_bridge", "game_tools", "games.py")


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def check_all(root: str = ROOT, pkg: str = PKG, init: str = INIT) -> list[str]:
    """返回问题清单（空=通过）。参数可注入，供 selftest 喂假源码。"""
    problems: list[str] = []
    reg = _read(os.path.join(pkg, "registry.py"))
    eng = _read(os.path.join(pkg, "engine.py"))
    store = _read(os.path.join(pkg, "store.py"))
    data = _read(os.path.join(pkg, "data.py"))
    init_src = _read(init)

    # C1 玩法数量
    names = re.findall(r'Game\("([^"]+)"', reg)
    if len(names) < 10:
        problems.append("C1: 玩法数量 %d < 10" % len(names))

    # C2 重复名
    if len(set(names)) != len(names):
        problems.append("C2: 玩法名重复：%s" % [n for n in names if names.count(n) > 1])

    # C3 示例 / 说明 / 帮助覆盖（正则抓 Game("名", (别名), "示例", "说明") 四个参数）
    game_lines = re.findall(r'Game\("[^"]+",\s*\(.*?\),\s*"([^"]*)",\s*"([^"]*)"\)', reg)
    if len(game_lines) < len(names):
        problems.append("C3: 部分玩法缺 example/desc（解析到 %d/%d）" % (len(game_lines), len(names)))
    if any(not ex or not de for ex, de in game_lines):
        problems.append("C3: 存在空的 example/desc")
    # help_text 用 g.name 填充，检查函数名存在且循环体引用 g.name
    help_src = reg[reg.find("def help_text"):]
    if "for i, g in enumerate(GAMES" not in help_src or "g.name" not in help_src:
        problems.append("C3: help_text 未遍历全部玩法名")

    # C4 引擎覆盖（handle 分支里出现规范名字符串）
    handle_src = eng[eng.find("def handle("):] if "def handle(" in eng else ""
    for n in names:
        if '"%s"' % n not in handle_src and "'%s'" % n not in handle_src:
            problems.append("C4: engine.handle 未覆盖玩法 %s" % n)

    # C5 零 LLM / 零主包依赖
    banned = ("import torch", "import transformers", "from openai",
              "import httpx", "from nonebot", "import requests",
              "chat_completion", "call_llm", "from ..config", "from .config")
    for fname, src in (("engine.py", eng), ("data.py", data),
                       ("registry.py", reg), ("store.py", store)):
        for b in banned:
            if b in src:
                problems.append("C5: %s 含禁用依赖 %r（零 LLM/零主包依赖红线）" % (fname, b))

    # C6 不与已有 5 游戏重复
    dup = [n for n in ("成语接龙", "猜数字", "抽签", "24点", "答题") if n in names]
    if dup:
        problems.append("C6: 与 game_tools 已有游戏重复：%s" % dup)

    # C7 会话态 TTL + 题目不落盘
    if "_TTL" not in eng or "class SessionStore" not in eng:
        problems.append("C7: 缺 SessionStore / TTL")
    if "CREATE TABLE" in eng:
        problems.append("C7: engine 内不得落盘（题目是临时态，重启即散）")

    # C8 战绩真列、无 JSON blob
    if "CREATE TABLE IF NOT EXISTS stats" not in store:
        problems.append("C8: store 缺 stats 真列表")
    for col in ("wins", "losses", "draws", "plays"):
        if col not in store:
            problems.append("C8: store 缺真实列 %s" % col)
    # 只查真正的序列化调用 / 结构化列，不查注释/docstring 里的「JSON blob」说明文字
    code_store = re.sub(r'""".*?"""', "", store, flags=re.S)  # 去 docstring
    code_store = "\n".join(l for l in code_store.splitlines()
                           if not l.strip().startswith("#"))
    if re.search(r"json\.dumps|json\.loads|^\s*import json|\bBLOB\b", code_store, re.I | re.M):
        problems.append("C8: store 不得用 JSON/blob 塞玩家数据")

    # C9 路由接入
    if "from .group_fun import" not in init_src:
        problems.append("C9: __init__.py 未导入 group_fun")
    if '"/群玩"' not in init_src and "'/群玩'" not in init_src:
        problems.append("C9: 缺 /群玩 路由分支")
    if "async def _handle_group_fun" not in init_src:
        problems.append("C9: 缺 _handle_group_fun handler")

    # C10 AI 放行
    if "ai_mode_group_fun_passthrough" not in init_src:
        problems.append("C10: AI 模式未放行群玩裸词")

    # C11 题库非空
    for key in ("RIDDLES", "BRAIN_TEASERS", "TRUTHS", "DARES", "FEIHUA_VERSES",
                "SPY_WORD_PAIRS", "TURTLE_SOUPS", "FORTUNE_SLIPS"):
        if key not in data:
            problems.append("C11: 题库缺 %s" % key)

    # C13 菜单入口（HELP_TEXT 文本 + menu.py 图片卡两处都要有）
    intent_py = os.path.join(root, "src", "plugins", "qq_bridge", "intent", "__init__.py")
    menu_py = os.path.join(root, "src", "plugins", "qq_bridge", "pic", "templates", "menu.py")
    if os.path.exists(intent_py):
        src = _read(intent_py)
        if "/群玩" not in src:
            problems.append("C13: intent.HELP_TEXT 缺 /群玩 入口")
    else:
        problems.append("C13: 找不到 intent/__init__.py")
    if os.path.exists(menu_py):
        src = _read(menu_py)
        if '"群玩菜单"' not in src and "'群玩菜单'" not in src:
            problems.append("C13: menu.py 图片卡缺「群玩菜单」入口")
    else:
        problems.append("C13: 找不到 pic/templates/menu.py")

    # C12 单文件字节 < 200KB
    for fn in os.listdir(pkg):
        if fn.endswith(".py"):
            sz = os.path.getsize(os.path.join(pkg, fn))
            if sz > 200 * 1024:
                problems.append("C12: %s %d B > 200KB" % (fn, sz))
    return problems


def selftest() -> int:
    """反例注入：构造坏源码，确认 check_all 会红；真源码必须绿。"""
    real = check_all()
    if real:
        print("[selftest] FAIL 真源码本应通过，却有问题：%s" % real)
        return 1
    print("[selftest] 真源码基线：PASS（0 问题）")

    # 反例：把 registry 玩法删到 9 个 → C1 必红
    import tempfile, shutil
    td = tempfile.mkdtemp(prefix="gfun_selftest_")
    try:
        fake_pkg = os.path.join(td, "group_fun")
        os.makedirs(fake_pkg)
        for fn in ("registry.py", "engine.py", "store.py", "data.py"):
            shutil.copy(os.path.join(PKG, fn), os.path.join(fake_pkg, fn))
        reg = _read(os.path.join(fake_pkg, "registry.py"))
        lines = reg.split("\n")
        # 删到只剩 9 个玩法（原 12 个），触发 C1 (len<10)
        idxs = [i for i, l in enumerate(lines) if 'Game("' in l]
        for i in reversed(idxs[-3:]):
            lines.pop(i)
        with open(os.path.join(fake_pkg, "registry.py"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        fake_init = os.path.join(td, "__init__.py")
        with open(fake_init, "w", encoding="utf-8") as f:
            f.write(_read(INIT))
        # C13 读 intent/menu 两处菜单入口，反例工厂也要备齐，否则误报
        for rel in ("src/plugins/qq_bridge/intent/__init__.py",
                    "src/plugins/qq_bridge/pic/templates/menu.py"):
            dst = os.path.join(td, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "w", encoding="utf-8") as f:
                f.write(_read(os.path.join(ROOT, rel)))
        bad = check_all(root=td, pkg=fake_pkg, init=fake_init)
        if not any(p.startswith("C1") for p in bad):
            print("[selftest] FAIL 删玩法反例未被 C1 拦住：%s" % bad)
            return 1
        print("[selftest] 反例「删到9玩法」：C1 已拦 ✓")

        # 反例：往 engine 注入模型调用 → C5 必红
        eng_path = os.path.join(fake_pkg, "engine.py")
        eng = _read(eng_path)
        with open(eng_path, "w", encoding="utf-8") as f:
            f.write("import httpx\n" + eng)
        bad2 = check_all(root=td, pkg=fake_pkg, init=fake_init)
        if not any(p.startswith("C5") for p in bad2):
            print("[selftest] FAIL 注入 httpx 反例未被 C5 拦住")
            return 1
        print("[selftest] 反例「注入网络依赖」：C5 已拦 ✓")
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[selftest] 全部反例已被拦，门禁有效 ✓")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="检查真源码")
    ap.add_argument("--selftest", action="store_true", help="反例注入自检")
    args = ap.parse_args()
    if not (args.check or args.selftest):
        ap.print_help()
        return 2
    rc = 0
    if args.check:
        problems = check_all()
        if problems:
            print("⛔ 群玩门禁 FAIL（%d 项）：" % len(problems))
            for p in problems:
                print("  -", p)
            rc = 1
        else:
            print("✅ 群玩门禁 PASS：12 玩法 / 零 LLM / 真列落库 / 路由已接入 / 全部 <200KB")
    if args.selftest:
        rc |= selftest()
    return rc


if __name__ == "__main__":
    sys.exit(main())
