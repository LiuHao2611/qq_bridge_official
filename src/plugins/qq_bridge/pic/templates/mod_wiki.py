# -*- coding: utf-8 -*-
"""mod_wiki —— MOD 图鉴卡（照用户 `wk 膛线` 截图版式，深色，数据卡）。

卡面分区与截图一致：标题 → 满级效果 → 基本信息 → 属性（普通 / 残缺版）
→ 任务掉落表 → 敌人掉落表 → 页脚。

设计（card-design 度量优先）：

* 网格：宽 760，外边距 20，4 列信息格；属性表两列并排；掉落表固定列宽。
* 层级：标题 24 bold > 副标 12 > 分节标题 16 bold > 表头 11 bold > 行 12 > 页脚 10。
* 配色（采自用户截图）：底 #19262F、表体 #153D57、表头 #123E59、强调 #1B4E6D、
  主文 #D7E4EC、次文 #7FA6BC、数值 #5BC8E8、消耗 #E6C173。
* 版式纪律：先**排完版再建画布**（H 由内容实测底部推出），任何数据都不会被页脚压住。
* 绝不做：不画几何占位图标、不编 wiki 正文（备注 / 互斥MOD / 图库无真源就不画）。

boxes 登记每个文本与表块的包围盒，供门禁做溢出 / 重叠 / 间距自检。
"""
from __future__ import annotations

from PIL import Image

from ..canvas import Canvas

W = 760
M = 20
INNER = W - M * 2

BG = "#19262F"
TABLE = "#153D57"
HEAD = "#123E59"
LINE = "#2C4A5E"
TEXT = "#D7E4EC"
SUB = "#7FA6BC"
CYAN = "#5BC8E8"
GOLD = "#E6C173"

ATTR_X = (M, M + 320)
ATTR_W = 300
ATTR_LV_W = 52
ATTR_EFF_W = 62
ICON_M = 128        # 右上角官方 MOD 卡面图边长（2026-12-11 由 96 放大）
ATTR_ROW = 22
ROW_H = 24

MISSION_COLS = (("模式", 88), ("轮次", 52), ("几率", 78), ("数量", 52),
                ("平均每次", 92), ("地点", INNER - 88 - 52 - 78 - 52 - 92))
ENEMY_COLS = (("敌人", 156), ("掉落表", 74), ("物品几率", 78), ("合计几率", 82),
              ("期望击杀", 74), ("数量", 44), ("平均每次判定", INNER - 508))


def _w(s: str, size: int, role: str = "regular") -> int:
    return Canvas.text_width(str(s or ""), size, role)


def _ell(s: str, size: int, role: str, max_w: int) -> str:
    s = str(s or "")
    if _w(s, size, role) <= max_w:
        return s
    while s and _w(s + "…", size, role) > max_w:
        s = s[:-1]
    return s + "…" if s else ""


def _pct(v: float, digits: int = 2) -> str:
    return ("%." + str(digits) + "f%%") % float(v or 0)


def _layout(data: dict, boxes=None):
    """排版并返回 (rects, texts, 内容底部 y)。不建画布，先量后画。"""
    rects: list[tuple] = []
    texts: list[tuple] = []

    def rect(box, fill, radius=0):
        rects.append((box, fill, radius))

    def emit(label, x, y_cy, text, size, color, role="regular"):
        w, h = Canvas.text_size(str(text), size, role)
        top = int(y_cy - h // 2)
        texts.append((label, int(x), top, str(text), size, color, role))
        if boxes is not None:
            boxes.append((label, int(x), top, int(x) + w, top + h))
        return w

    def section(y, title):
        emit("sec." + title, M, y + 8, title, 16, TEXT, "bold")
        rect((M, y + 24, M + INNER, y + 25), LINE)
        return y + 40

    # ---------- 标题 + 右上角官方图 ----------
    has_icon = bool(data.get("icon_file"))
    y = 14
    if has_icon and boxes is not None:
        boxes.append(("icon", M + INNER - ICON_M, 8,
                      M + INNER, 8 + ICON_M))
    emit("title", M, y + 16,
         _ell(str(data.get("zh") or ""), 24, "bold", INNER - ICON_M - 16 if has_icon else INNER),
         24, TEXT, "bold")
    sub = " · ".join([x for x in (str(data.get("en") or ""), str(data.get("type") or ""),
                                  str(data.get("rarity") or "")) if x])
    emit("subtitle", M, y + 40,
         _ell(sub, 12, "regular", INNER - ICON_M - 16 if has_icon else INNER), 12, SUB)
    # 官方图放大后，标题栏要跟着长高，分隔线与正文一律让到图下面（不然会压图）
    head_bottom = max(y + 54, (8 + ICON_M + 6) if has_icon else 0)
    rect((M, head_bottom, M + INNER, head_bottom + 1), LINE)

    # ---------- 满级效果 ----------
    y = head_bottom + 16
    emit("max.label", M, y, "满级效果", 11, SUB)
    mx = M + 64
    for i, eff in enumerate(data.get("max_effects") or ["—"]):
        emit("max.%d" % i, mx, y, str(eff), 13, CYAN, "bold")
        mx += _w(str(eff), 13, "bold") + 14
    emit("max.rank", mx + 4, y + 1, "（%d 级）" % int(data.get("max_rank") or 0), 10, SUB)
    y += 24

    # ---------- 基本信息 ----------
    info = [
        ("类型", str(data.get("slot") or "—")),
        ("分类", str(data.get("type") or "—")),
        ("极性", str(data.get("polarity") or "—")),
        ("稀有度", str(data.get("rarity") or "—")),
        ("最高等级", str(data.get("max_rank") or 0)),
        ("基础消耗", str(data.get("base_drain") or 0)),
        ("可交易", "是" if data.get("tradable") else "否"),
        ("可转化", "是" if data.get("transmutable") else "否"),
    ]
    cell_w = INNER // 4
    for i, (k, v) in enumerate(info):
        cx = M + (i % 4) * cell_w
        cy = y + (i // 4) * 32
        emit("info.%s" % k, cx, cy + 6, k, 10, SUB)
        emit("info.%s.v" % k, cx, cy + 21, _ell(v, 12, "bold", cell_w - 10), 12, TEXT, "bold")
    y += 70
    intro = " ".join([x for x in (str(data.get("intro") or ""), str(data.get("intro_date") or "")) if x])
    if intro:
        emit("intro", M, y, "推出：" + intro, 10, SUB)
        y += 20

    # ---------- 属性 ----------
    y = section(y + 2, "属性")
    hy = y
    groups = [("普通", data.get("levels") or [])]
    if data.get("flawed_levels"):
        groups.append(("残缺版", data.get("flawed_levels") or []))
    for gi, (gname, rows) in enumerate(groups):
        gx = ATTR_X[gi]
        emit("attr.%s.name" % gname, gx, hy + 8, gname, 11, SUB, "bold")
        ty = hy + 22
        rect((gx, ty, gx + ATTR_W, ty + 20), HEAD)
        emit("attr.%s.h0" % gname, gx + 6, ty + 10, "等级", 11, TEXT, "bold")
        emit("attr.%s.h1" % gname, gx + 6 + ATTR_LV_W, ty + 10, "效果", 11, TEXT, "bold")
        emit("attr.%s.h2" % gname, gx + ATTR_W - 40, ty + 10, "消耗", 11, TEXT, "bold")
        for ri, (rank, eff, cost) in enumerate(rows):
            ry = ty + 20 + ri * ATTR_ROW
            rect((gx, ry, gx + ATTR_W, ry + ATTR_ROW), TABLE if ri % 2 == 0 else BG)
            emit("attr.%s.r%d.lv" % (gname, ri), gx + 6, ry + 11, str(rank), 12, TEXT)
            emit("attr.%s.r%d.eff" % (gname, ri), gx + 6 + ATTR_LV_W, ry + 11, str(eff), 12, CYAN)
            emit("attr.%s.r%d.cost" % (gname, ri), gx + ATTR_W - 34, ry + 11, str(cost), 12, GOLD)
    y = hy + 22 + 20 + max(len(g[1]) for g in groups) * ATTR_ROW

    # ---------- 任务掉落 ----------
    y = section(y + 16, "任务掉落表")
    missions = data.get("missions") or []
    if not missions:
        emit("mission.empty", M, y, str(data.get("mission_empty") or "官方掉落表里没有记录"), 11, SUB)
        y += 22
    else:
        rect((M, y, M + INNER, y + 20), HEAD)
        cx = M
        for label, cw in MISSION_COLS:
            emit("mission.head.%s" % label, cx + 6, y + 10, label, 11, TEXT, "bold")
            cx += cw
        y += 20
        for ri, m in enumerate(missions):
            ry = y + ri * ROW_H
            rect((M, ry, M + INNER, ry + ROW_H), TABLE if ri % 2 == 0 else BG)
            nodes = m.get("nodes") or []
            head = " · ".join("%s，%s" % (n["node"], n["planet"]) for n in nodes[:3])
            if len(nodes) > 3:
                head += " 等 %d 处" % len(nodes)
            if not head:
                head = "—"
            cx = M
            cells = (m.get("mode"), m.get("rot") or "—", _pct(m.get("chance")),
                     str(m.get("count") or 1), "%.4f" % float(m.get("avg") or 0))
            for i, (label, cw) in enumerate(MISSION_COLS[:5]):
                emit("mission.r%d.c%d" % (ri, i), cx + 6, ry + ROW_H // 2, str(cells[i]), 12,
                     CYAN if i == 2 else TEXT)
                cx += cw
            emit("mission.r%d.nodes" % ri, cx + 6, ry + ROW_H // 2,
                 _ell(head, 11, "regular", MISSION_COLS[5][1] - 12), 11, SUB)
        y += len(missions) * ROW_H

    # ---------- 敌人掉落 ----------
    y = section(y + 16, "敌人掉落表")
    enemies = data.get("enemies") or []
    if not enemies:
        emit("enemy.empty", M, y, "官方掉落表里没有敌人掉落记录", 11, SUB)
        y += 22
    else:
        rect((M, y, M + INNER, y + 20), HEAD)
        cx = M
        for label, cw in ENEMY_COLS:
            emit("enemy.head.%s" % label, cx + 6, y + 10, label, 11, TEXT, "bold")
            cx += cw
        y += 20
        for ri, e in enumerate(enemies):
            ry = y + ri * ROW_H
            rect((M, ry, M + INNER, ry + ROW_H), TABLE if ri % 2 == 0 else BG)
            cx = M
            cells = (e.get("name"), _pct(e.get("table")), _pct(e.get("item")),
                     _pct(e.get("total"), 4), "%d" % round(e.get("kill") or 0),
                     "1", "%.6f" % (float(e.get("total") or 0) / 100.0))
            for i, (label, cw) in enumerate(ENEMY_COLS):
                emit("enemy.r%d.c%d" % (ri, i), cx + 6, ry + ROW_H // 2,
                     _ell(str(cells[i]), 11, "regular", cw - 10) if i == 0 else str(cells[i]),
                     11 if i == 0 else 12, TEXT if i else TEXT)
                cx += cw
        y += len(enemies) * ROW_H

    return rects, texts, y


def build(t=None, data: dict | None = None, width: int | None = None,
          boxes=None, **kw) -> Canvas:
    data = data or {}
    rects, texts, bottom = _layout(data, boxes)
    H = int(bottom) + 56
    c = Canvas(W, H, BG, theme=t)

    for box, fill, radius in rects:
        c.rounded_rect(box, radius=radius, fill=fill)

    icon_file = data.get("icon_file")
    if icon_file:
        try:
            im = Image.open(str(icon_file)).convert("RGBA")
            im.thumbnail((ICON_M - 8, ICON_M - 8), Image.LANCZOS)
            c.paste_alpha(im, (M + INNER - ICON_M + (ICON_M - im.width) // 2,
                               8 + (ICON_M - im.height) // 2))
        except Exception:  # noqa: BLE001 — 图坏了也不能让卡片出不来
            pass

    fy = H - 30
    c.rounded_rect((M, fy, M + INNER, fy + 1), radius=0, fill=LINE)
    foot = str(data.get("footer")
               or "数据：官方掉落表 + 本机 MOD 快照 · 每级效果与消耗按官方等级数据换算")
    fw, fh = Canvas.text_size(foot, 10, "regular")
    c.text((M, fy + 16 + fh // 2), foot, size=10, color=SUB, role="regular", anchor="lm")
    if boxes is not None:
        boxes.append(("footer", M, fy + 8, M + fw, fy + 8 + fh + 8))

    for label, x, y_top, text, size, color, role in texts:
        h = Canvas.text_size(text, size, role)[1]
        c.text((x, y_top + h // 2), text, size=size, color=color, role=role, anchor="lm")
    return c
