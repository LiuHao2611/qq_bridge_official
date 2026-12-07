# -*- coding: utf-8 -*-
"""单地点赏金详情卡验收（@skill:prove-it + @skill:card-design）。

用户 2026-12-07：「赏金模块只有所有赏金的简略信息，缺少具体赏金的详细信息
展示，你加几个口令，比如地球赏金，就回复地球的赏金所有信息卡片」。

覆盖三件事：
  1. **数据**：6 个地点都能出全量任务（不截断 top2、隔离库不丢、编号不重排）；
  2. **解析**：RSC payload 必须按 JSON 字面量解码——物品名自带引号时
     （`"秩序"残留物`）旧的全局 ``replace('\\"','"')`` 会让 bountyBoard 整体
     解析失败，这是 2026-11-08「奖励内容呢」与本次详情卡的数据前提；
  3. **模板**：0 布局问题、无装饰贴纸（`decor.corner` 会压页脚）、高度随任务数增长。

夹具：tests/fixtures/bounty_rsc_payload.json + bounty_official.json（离线，不联网）。
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.plugins.qq_bridge.game_tools import warframe as W  # noqa: E402
from src.plugins.qq_bridge.pic.templates import bounty_detail as BD  # noqa: E402
from src.plugins.qq_bridge.pic.theme import LIGHT_THEME  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def _fixtures() -> tuple[dict, dict]:
    pl = json.loads((FIX / "bounty_rsc_payload.json").read_text(encoding="utf-8"))
    off = json.loads((FIX / "bounty_official.json").read_text(encoding="utf-8"))
    return pl, off


def _data(place: str) -> dict:
    pl, off = _fixtures()
    d = asyncio.run(W.bounty_detail_data(place, payload=pl, official=off,
                                        fetch_icons=False))
    assert d, "%s 应当返回数据" % place
    return d


# ------------------------------------------------------------- 数据层 ----
def test_all_six_places_return_full_jobs():
    """6 个地点全部能出数据，且任务数 > 0、任务名非空。"""
    for place in W._BOUNTY_DETAIL_PLACES:
        d = _data(place)
        assert d["count"] == len(d["jobs"]) > 0, place
        for j in d["jobs"]:
            assert j["name"], "%s 赏金%d 任务名为空" % (place, j["tier"])


def test_tier_is_index_plus_one_not_renumbered():
    """编号 = 数组索引 + 1，过滤后禁止重排（否则赏金6/7 会变赏金1/2）。"""
    d = _data("火卫二赏金")
    tiers = [j["tier"] for j in d["jobs"]]
    assert tiers == list(range(1, len(tiers) + 1))
    # 火卫二夹具含 3 个隔离库（索引 6/7/8 → 赏金7/8/9）
    vaults = [j for j in d["jobs"] if j["vault"]]
    assert len(vaults) == 3, "隔离库必须全量保留，不能像一览卡那样只取 top2"
    assert [j["tier"] for j in vaults] == [7, 8, 9]


def test_world_jobs_keep_rewards_and_levels():
    """开放世界任务必须带等级、阶段数与非空奖励（详情卡的核心价值）。"""
    d = _data("地球赏金")
    got = [j for j in d["jobs"] if j["rewards"]]
    assert got, "地球赏金必须有奖励"
    for j in got:
        assert j["stages"] > 0
        assert "-" in j["lvl"]
        for r in j["rewards"]:
            assert r["name"]
            assert r["count"] >= 1


def test_faction_jobs_have_node_and_target():
    """派系赏金（扎里曼/圣所/六人组）走 groups：有节点和挑战，无奖励。"""
    d = _data("扎里曼赏金")
    assert d["count"] == len(d["jobs"])
    for j in d["jobs"]:
        assert j["node"], "派系赏金必须有节点"
        assert j["target"], "派系赏金必须有挑战描述"
        assert j["rewards"] == []
    # 编号必须是 1-based 索引，不能是切片出来的 1/2/3
    assert [j["tier"] for j in d["jobs"]] == [3, 4, 5]


def test_unknown_place_returns_none():
    assert asyncio.run(W.bounty_detail_data("火星赏金", payload={}, official={},
                                           fetch_icons=False)) is None


def test_place_alias_normalizes():
    assert W.resolve_bounty_place("希图斯赏金") == "地球赏金"
    assert W.resolve_bounty_place("福尔图娜赏金") == "金星赏金"
    assert W.resolve_bounty_place("英择谛赏金") == "火卫二赏金"
    assert W.resolve_bounty_place("科维兽赏金") == "六人组赏金"
    assert W.resolve_bounty_place("赏金") is None  # 一览口令不能被吞


def test_job_label_falls_back_to_lexicon():
    """正式表没有的 jobType 必须回退 WFA 词库，而不是留空。"""
    nm, typ = W._bounty_job_label("VenusSpyJobSpy", False)
    assert nm, "词库应给出「特工的下落」这类任务名"
    assert typ


# --------------------------------------------------------- RSC 解析回归 ----
def test_payload_survives_quotes_in_item_names():
    """物品名自带引号时必须仍能解析 bountyBoard（2026-12-07 修的真 bug）。"""
    block = ('{"bountyBoard":[{"tag":"CetusSyndicate","expiry":1,"jobs":'
             '[{"objective":"回收","minLevel":5,"maxLevel":15,"stages":3,'
             '"isVault":"$undefined","rewards":[{"name":"\\"秩序\\"残留物",'
             '"icon":"http://x/a.jpg","count":1}]}]}],"groups":[],"bounties":{}}')
    html = 'self.__next_f.push([1,"' + block + '"])'
    pl = W._wfwiki_payload(html)
    board = pl.get("bountyBoard")
    assert board, "含引号物品名时 bountyBoard 不许解析失败"
    name = board[0]["jobs"][0]["rewards"][0]["name"]
    assert name == '"秩序"残留物', "转义引号必须原样保留，不能被降级"


def test_payload_old_naive_replace_would_fail():
    """反例：旧的 replace('\\"','"') 写法在同一输入上必然解析失败。"""
    block = ('{"bountyBoard":[{"tag":"CetusSyndicate","jobs":[{"rewards":'
             '[{"name":"\\"秩序\\"残留物"}]}]}]}')
    naive = block.replace('\\"', '"')
    try:
        json.loads(naive)
    except json.JSONDecodeError:
        return
    raise AssertionError("反例失效：朴素替换竟然还能解析，说明夹具没构造出真实冲突")


# --------------------------------------------------------------- 模板 ----
def _fake(count: int = 2) -> dict:
    jobs = []
    for i in range(count):
        jobs.append({
            "tier": i + 1, "name": "测试任务%d" % (i + 1), "type": "",
            "lvl": "5-15", "stages": 3, "vault": i == 1, "narmer": False,
            "node": "", "target": "",
            "rewards": [
                {"name": "压迫点", "count": 1, "image": None},
                {"name": "现金", "count": 1500, "image": None},
                {"name": "永冻晶矿", "count": 100, "image": None},
            ],
        })
    return {"title": "星际战甲·测试", "place": "地球赏金", "count": count,
            "remain": "1小时", "jobs": jobs}


def test_render_clean_layout():
    c = BD.build(LIGHT_THEME, data=_fake(3), source="数据源：测试")
    assert c.layout_problems == [], c.layout_problems[:5]
    assert c.width == 800
    assert c.height > 400


def test_height_grows_with_jobs():
    one = BD.build(LIGHT_THEME, data=_fake(1))
    four = BD.build(LIGHT_THEME, data=_fake(4))
    assert four.height > one.height, "任务越多卡越高（内容驱动高度）"


def test_empty_data_renders_placeholder():
    c = BD.build(LIGHT_THEME, data={"jobs": []})
    assert c.width == 800
    assert c.layout_problems == []


def test_template_forbids_corner_sticker():
    """信息密集卡禁装饰贴纸（menu 卡 M10 的教训：贴纸会压末行/页脚）。"""
    src = (ROOT / "src/plugins/qq_bridge/pic/templates/bounty_detail.py").read_text(
        encoding="utf-8")
    code = "\n".join(ln for ln in src.splitlines() if not ln.strip().startswith("#"))
    assert "decor.corner" not in code, "bounty_detail 禁止 decor.corner"


def test_template_wired_into_pic_registry():
    from src.plugins.qq_bridge import pic
    assert "bounty_detail" in pic.list_templates()


if __name__ == "__main__":
    import traceback
    ok = fail = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
            ok += 1
            print("PASS", name)
        except Exception:
            fail += 1
            print("FAIL", name)
            traceback.print_exc()
    print("\n%d passed, %d failed" % (ok, fail))
    sys.exit(1 if fail else 0)
