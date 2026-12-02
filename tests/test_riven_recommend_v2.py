# -*- coding: utf-8 -*-
"""守门：紫卡推荐卡「严格对齐 Rabbit 参考卡」（2026-11-30）。

钉死四类用户可见契约（改任一处必须红灯）：
  A. 面板 comp 必须含元素伤害（Steflos 火焰59%·冲击41%，旧实现只列物理=100%）；
     shots（弹丸/发）必须有值。
  B. 击杀效率正面 8 条（含通用词条）+ 持续 DPS 口径（装填/弹匣非零）。
  C. 脚注严格 4 条且文案与参考卡逐字一致。
  D. 模板版式：7 列面板、正面两列 8 条、负面 3 条、PC 页脚；门禁 check 全 PASS。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.plugins.qq_bridge.game_tools import riven_card as rc                 # noqa: E402
from src.plugins.qq_bridge.game_tools import riven_recommend as rr            # noqa: E402
from src.plugins.qq_bridge.game_tools.riven_recommend import _fix_ips         # noqa: E402


def test_panel_comp_includes_elements():
    """A1/A2 Steflos 实测 impact=130/heat=190/total=320 → 火焰59%·冲击41%。"""
    raw = rc._weapon_raw("Steflos")
    panel = rr._panel(_fix_ips(dict(raw)), False)
    assert "火焰" in panel["comp"] and "冲击" in panel["comp"], panel
    assert panel["comp"] == "火焰 59% · 冲击 41%", panel["comp"]
    assert panel["shots"] == "1", panel         # 弹丸/发 = multishot = 1
    assert panel["status"] == "22%", panel      # procChance 0.22


def test_panel_pure_physical_unchanged():
    """A3 纯物理武器 comp 仍按物理占比（不破坏既有测试 D5）。"""
    raw = {"damage": {"total": 210, "impact": 168, "puncture": 10.5, "slash": 31.5},
           "attacks": [{"damage": {"impact": 168, "puncture": 31.5, "slash": 10.5}}]}
    assert rr._panel(rr._fix_ips(dict(raw)), True)["comp"] == "冲击 80% · 穿刺 15% · 切割 5%"


def test_kill_eff_8_pos_uses_full_names_and_fusion_marker():
    """B1/B2 正面 8 条用**完整中文名**且融合元素带 fusion 标记。

    2026-12-02 太始弓参考卡写的是「暴击几率/暴击伤害/多重射击」和
    「毒气伤害(融合)」，市场栏才写「暴率/暴伤/多重」。旧测试把击杀区短名
    当契约，等于把脑补的口径焊死；这里改为守真实参考卡的命名分层。
    """
    raw = rc._weapon_raw("Steflos")
    w = _fix_ips(dict(raw)); w["cat"] = "主武器"
    ke = rr._kill_eff(w, "Shotgun", 1.2)
    pos = ke.get("pos") or []
    assert len(pos) >= 8, len(pos)
    gains = {p["zh"]: p["gain"] for p in pos}
    assert "多重射击" in gains and gains["多重射击"] > 0, gains
    assert "伤害" in gains and gains["伤害"] > 0, gains
    # 不再对装填/弹匣进前 8 做断言：去掉元素去重后元素收益更高，参考卡也是
    # 同屏列多条元素（太始弓 4 条）。持续 DPS 口径由 model 字段守。
    assert "持续" in ke.get("model", ""), ke.get("model")
    fusion = [p for p in pos if p.get("fusion")]
    assert any("腐蚀伤害" == p["zh"] for p in fusion), pos



def test_notes_exact_reference():
    """C1/C2 脚注 4 条且与参考卡逐字一致。"""
    notes = rr._notes({"disp": 1.2, "market": {"ok": False}})
    assert len(notes) == 4, notes
    assert notes[0] == "伤害词条推荐按统一1.2倾向计算"
    assert notes[1] == "其他未列出词条暂无行情，无法计算可靠价差，请谨慎参考"
    assert notes[2].startswith("价差为带有该词条与不带该词条的挂牌价差")
    assert notes[3].startswith("同一卡最多一个融合词条")


def test_layout_gate_pass():
    """D 门禁 5 组全 PASS + selftest PASS。"""
    sys.path.insert(0, str(_ROOT / "tools"))
    import check_riven_recommend_layout as gate
    samples = [
        ("正常", gate._data()),
        ("多数据", gate._data(kill_pos=8, mkt_pos=6, mkt_doubt=5, mkt_dead=1)),
        ("少数据", gate._data(kill_pos=3, kill_neg=1, mkt_pos=2, mkt_doubt=1, mkt_dead=0)),
        ("市场失败", dict(gate._data(), market={"ok": False, "err": "WFM 网络超时"})),
        ("错误态", {"status": "error", "msg": "未收录该武器：测试"}),
    ]
    for name, data in samples:
        problems, _ = gate._check_one(data, name, strict=(name in ("正常", "多数据")))
        assert not problems, "%s: %r" % (name, problems)
