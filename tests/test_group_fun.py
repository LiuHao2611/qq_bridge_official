# -*- coding: utf-8 -*-
"""群聊小玩法（12 个确定性游戏）回归测试 —— 2026-12-01。

守四类契约：
  * 玩法数量 ≥ 10、别名无冲突、帮助覆盖全部玩法（registry 自检 + 用例）；
  * 零 LLM / 零主包依赖（源码门禁 check_group_fun.py --selftest 反例全拦）；
  * 多轮会话（谜语猜答案 / 飞花令接龙 / 卧底报名→发词→投票→揭晓 / 海龟汤）；
  * 战绩落 sqlite 真列（wins/losses/draws/plays），可 SQL 聚合，无 JSON blob。

全程离线，不联网、不 import nonebot、不碰生产库（临时目录）。
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"

from src.plugins.qq_bridge.group_fun import (  # noqa: E402
    GAMES, ALIAS_MAP, FOLLOWUPS, help_text, match_game,
    GroupFunManager, GroupFunEngine,
)
from src.plugins.qq_bridge.group_fun.engine import (  # noqa: E402
    SessionStore, roll_dice, rps, daily_quote, pick_one, lottery,
)
from src.plugins.qq_bridge.group_fun.store import GroupFunStore  # noqa: E402


@pytest.fixture()
def mgr(tmp_path):
    return GroupFunManager(db_path=str(tmp_path / "gfun.db"))


# ---------------------------------------------------------------- 清单契约
def test_at_least_ten_games():
    assert len(GAMES) >= 10
    assert len({g.name for g in GAMES}) == len(GAMES)


def test_alias_no_conflict():
    seen = {}
    for g in GAMES:
        for a in (g.name,) + g.aliases:
            assert a not in seen or seen[a] == g.name, "别名冲突：%s" % a
            seen[a] = g.name


def test_help_covers_all():
    h = help_text()
    for g in GAMES:
        assert g.name in h


def test_no_overlap_with_existing_games():
    names = {g.name for g in GAMES}
    assert not (names & {"成语接龙", "猜数字", "抽签", "24点", "答题"})


# ---------------------------------------------------------------- 骰子
def test_dice_basic():
    r = roll_dice("2d6+3")
    assert r.ok and len(r.extra["rolls"]) == 2
    assert 5 <= r.extra["total"] <= 15
    assert r.extra["total"] == sum(r.extra["rolls"]) + 3


def test_dice_single():
    r = roll_dice("d20")
    assert r.ok and 1 <= r.extra["total"] <= 20


def test_dice_reject_abuse():
    assert not roll_dice("999d999").ok
    assert not roll_dice("随便什么").ok
    assert not roll_dice("2d1").ok


# ---------------------------------------------------------------- 猜拳 / 点名 / 抽奖
def test_rps_all_choices():
    for c in ("石头", "剪刀", "布"):
        r = rps(c)
        assert r.ok and r.extra["result"] in ("win", "lose", "draw")
    assert not rps("蜥蜴").ok


def test_pick_one_dedup():
    r = pick_one(["甲", "乙", "甲", "丙"])
    assert r.ok and r.extra["picked"] in ("甲", "乙", "丙")
    assert not pick_one([]).ok


def test_lottery_prizes():
    r = lottery()
    assert r.ok and r.extra["prize"]


# ---------------------------------------------------------------- 每日一言确定性
def test_daily_quote_deterministic():
    a = daily_quote("2026-12-01")
    b = daily_quote("2026-12-01")
    assert a.extra["quote"] == b.extra["quote"]
    assert a.text == b.text


def test_daily_quote_diff_days():
    # 不同日期先后取模，至少存在某两天不同（避免退化成恒定）
    qs = {daily_quote("2026-01-%02d" % d).extra["quote"] for d in range(1, 15)}
    assert len(qs) > 1


# ---------------------------------------------------------------- 会话：谜语
def test_riddle_flow(mgr):
    scope = "g1"
    start = mgr.handle("谜语", scope=scope, user_id="u1")
    assert start.ok and "谜语" in start.text
    # 猜正确答案（从会话里取真值）
    ans = mgr.engine.sessions.get(scope, "riddle").state["answer"]
    first = ans.split("/")[0]
    res = mgr.handle("猜答案 " + first, scope=scope, user_id="u1")
    assert res.extra.get("result") == "win"
    # 猜完即清会话
    assert mgr.engine.sessions.get(scope, "riddle") is None


def test_riddle_wrong(mgr):
    mgr.handle("谜语", scope="g2", user_id="u2")
    res = mgr.handle("猜答案 绝对不对的答案xyz", scope="g2", user_id="u2")
    assert res.extra.get("result") == "lose"


# ---------------------------------------------------------------- 会话：飞花令
def test_feihua_flow(mgr):
    scope = "g3"
    st = mgr.handle("飞花令 月", scope=scope, user_id="u3")
    assert st.ok and "月" in st.text
    play = mgr.handle("接 举头望明月，低头思故乡。", scope=scope, user_id="u3")
    assert play.ok and "接得好" in play.text
    # 不含关键字要拒
    bad = mgr.handle("接 春眠不觉晓。", scope=scope, user_id="u3")
    assert not bad.ok


# ---------------------------------------------------------------- 会话：卧底
def test_spy_full_flow(mgr):
    scope = "g4"
    assert mgr.handle("卧底", scope=scope, user_id="host").ok
    for i in range(3):
        assert mgr.handle("卧底 加入", scope=scope, user_id=str(i), name="玩家%d" % i).ok
    dealt = []
    r = mgr.handle("卧底 发词", scope=scope, user_id="host",
                   deal_fn=lambda uid, t: dealt.append((uid, t)))
    assert r.ok and len(dealt) == 3
    assert mgr.handle("卧底 投 玩家1", scope=scope, user_id="host").ok
    rev = mgr.handle("卧底 揭晓", scope=scope, user_id="host")
    assert rev.ok and "卧底是" in rev.text
    assert mgr.engine.sessions.get(scope, "spy") is None


def test_spy_needs_3_players(mgr):
    mgr.handle("卧底", scope="g5", user_id="host")
    mgr.handle("卧底 加入", scope="g5", user_id="1", name="甲")
    mgr.handle("卧底 加入", scope="g5", user_id="2", name="乙")
    r = mgr.handle("卧底 发词", scope="g5", user_id="host", deal_fn=lambda u, t: None)
    assert not r.ok  # 至少 3 人


# ---------------------------------------------------------------- 会话：海龟汤
def test_turtle_flow(mgr):
    scope = "g6"
    st = mgr.handle("海龟汤", scope=scope, user_id="u6")
    assert st.ok and "汤面" in st.text
    ask = mgr.handle("问 这件事和人有关系吗", scope=scope, user_id="u6")
    assert ask.ok and ("是" in ask.text or "不是" in ask.text or "无关" in ask.text)
    soup = mgr.engine.sessions.get(scope, "turtle").state["soup"]
    guess = " ".join(soup["clues"][:3])
    res = mgr.handle("猜汤 " + guess, scope=scope, user_id="u6")
    assert res.extra.get("result") == "win"


def test_followup_mapping():
    assert match_game("问 他去哪了") == ("海龟汤", "问 他去哪了")
    assert match_game("猜汤 荒岛") == ("海龟汤", "猜汤 荒岛")
    assert match_game("接 明月几时有")[0] == "接"
    assert match_game("乱七八糟")[0] is None


# ---------------------------------------------------------------- 战绩真列
def test_store_real_columns(tmp_path):
    s = GroupFunStore(str(tmp_path / "s.db"))
    s.record("g", "卧底", "u1", "win")
    s.record("g", "卧底", "u1", "lose")
    s.record("g", "卧底", "u2", "draw")
    p = s.profile("g", "卧底", "u1")
    assert p == {"wins": 1, "losses": 1, "draws": 0, "plays": 2}
    board = s.leaderboard("g", "卧底")
    assert len(board) == 2
    assert all("wins" in r and "plays" in r for r in board)


def test_manager_records_result(mgr):
    r = mgr.handle("猜拳 石头", scope="g7", user_id="u7")
    p = mgr.store.profile("g7", "猜拳", "u7")
    assert p["plays"] == 1
    key = {"win": "wins", "lose": "losses", "draw": "draws"}[r.extra["result"]]
    assert p[key] == 1


# ---------------------------------------------------------------- 门禁反例
def test_gate_selftest():
    cp = subprocess.run([sys.executable, str(TOOLS / "check_group_fun.py"),
                         "--check", "--selftest"],
                        capture_output=True, text=True, timeout=60)
    assert cp.returncode == 0, cp.stdout + cp.stderr
