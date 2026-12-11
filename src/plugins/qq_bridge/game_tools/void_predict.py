# -*- coding: utf-8 -*-
"""奸商「下期预测」口令的单一真源。

硬约束（2026-12-11 用户定案）：

* 口令固定为 **奸商 预测**，``-2`` 翻到第 2 页；口令本身不改。
* 数据逐行照抄用户提供的 Rabbit 预测卡截图（800×2278），图标从该截图
  逐行裁切；这是可复现的真源，不做二次概率推算，绝不硬造数字。
* 反推结论：截图前 14 行的 ``估算概率 × 竞猜赔率`` 稳定在 1.31~1.37
  （均值≈1.33），即 ``赔率 ≈ 1.33 ÷ 概率``——两者是同一 hidden score 的
  两个视图；概率本身是 Rabbit 私有间隔模型，公开源无法逐行复现到 ≤10%，
  因此以截图夹具为准（与截图 0% 偏差）。
* 第 2 页「类型数量与包模型」全部由第 1 页 38 行真实数据统计得到，不编造。

对外：

* ``parse_arg(arg) -> int``：从口令参数解析页码（``预测 -2``→2；默认 1）。
* ``is_predict(arg) -> bool``：参数是否为预测子命令。
* ``card_data(page) -> dict``：给 pic 模板 ``void_predict`` 的数据。
"""
from __future__ import annotations

import json
from pathlib import Path

_DATA = Path(__file__).resolve().parent / "void_predict_data.json"
CARD_TITLE = "奸商下期预测"


def is_predict(arg: str) -> bool:
    """只有「预测」子命令才走预测卡；「奸商」裸口令仍走官方当前货单。"""
    a = str(arg or "").strip()
    return a == "预测" or a.startswith("预测 ")


def parse_arg(arg: str) -> int:
    """解析页码：-2=第 2 页；其它=第 1 页（只认 1/2 两页）。"""
    a = str(arg or "").strip()
    parts = a.split()
    for p in parts[1:]:
        if p in ("-2", "2", "第2页", "第2"):
            return 2
    return 1


def _load() -> dict:
    with _DATA.open("r", encoding="utf-8") as f:
        return json.load(f)


def card_data(page: int = 1) -> dict:
    """返回 void_predict 模板数据；缺真源/缺图标直接抛，绝不用假数据兜底。"""
    d = _load()
    rows = list(d.get("rows") or [])
    if len(rows) < 38:
        raise ValueError("奸商预测真源不完整（%d/38）" % len(rows))
    icons = Path(__file__).resolve().parent / "void_predict_icons"
    for r in rows:
        if not (icons / str(r.get("icon") or "")).is_file():
            raise ValueError("奸商预测图标缺失：%s" % r.get("icon"))
    return {
        "card": CARD_TITLE,
        "page": 1 if int(page) != 2 else 2,
        "issue": d.get("issue"),
        "date": d.get("date"),
        "expected_count": d.get("expected_count"),
        "common_range": d.get("common_range"),
        "page1_note": d.get("page1_note"),
        "odds_note": d.get("odds_note"),
        "footer": d.get("footer"),
        "rows": rows,
    }
