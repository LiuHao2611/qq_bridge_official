# -*- coding: utf-8 -*-
"""void_predict —— 虚空商人「下期预测」卡（照用户截图版式，背景除外）。

设计前分析（card-design 度量优先）：

* 用途：展示用户截图真源里的「下期预测」——38 件物品按 分组/类别/物品/
  估算概率/竞猜赔率 五列排布。数据来自逐行照抄的截图夹具，不做二次推算。
* 信息层级：标题 22 bold > 说明 11 > 表头 12 bold > 行文本 12 >
  页脚 10 弱文字。
* 尺寸：固定宽 800；页 1 高由 38 行驱动；行高 22，五列 x 固定。
* 主题：浅色纯色底 **#FFFFFF**（用户明确「背景除外」，不画截图樱花底图）；
  分区胶囊浅灰、估算概率蓝色、竞猜赔率金色。
* 媒介：Pillow + 项目 Canvas；图标为用户截图逐行裁切的真实 PNG，
  缺图直接 raise（调用方降级文本），绝不画几何占位。
* 列网格：COL_X 固定五列；每行图标 18×18、文字先 measure 后 ellipsis。
* 间距 token：margin 16 / 行距 22 / 图标 gap 6 / 单元格 padding 4。

所有文本先度量后登记，boxes 登记真实包围盒供门禁做溢出/重叠/间距自检。
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

from ..canvas import Canvas
from ..theme import Theme

W = 800
PAGE = "#FFFFFF"
HEADER_BG = "#F3F5F9"
ROW_ALT = "#FAFBFD"
LINE = "#E3E7EE"
TEXT = "#2B2B33"
SUB = "#6E7480"
BLUE = "#2B6CA3"
BLUE_BG = "#E7F1FB"
GOLD = "#A8792A"

MARGIN = 16
TOP = 14
TITLE_H = 30
SUB_H = 22
NOTE_H = 18
TABLE_TOP = 128
HEADER_H = 24
ROW_H = 22
ICON_SZ = 18
ICON_GAP = 6
PAD = 4
FOOT_H = 56

# 五列：分组 / 类别 / 物品 / 估算概率 / 竞猜赔率
COL_X = (MARGIN, 78, 150, 560, 674)
COL_W = (52, 66, 404, 108, 110)


def _width(s: str, size: int, role: str = "regular") -> int:
    return Canvas.text_width(str(s or ""), size, role)


def _ellipsis(s: str, size: int, role: str, max_w: int) -> str:
    s = str(s or "")
    if _width(s, size, role) <= max_w:
        return s
    while s and _width(s + "…", size, role) > max_w:
        s = s[:-1]
    return s + "…" if s else ""


def _icon_image(raw) -> Image.Image | None:
    if not raw:
        return None
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
        im = im.resize((ICON_SZ, ICON_SZ), Image.LANCZOS)
        return im
    except Exception:  # noqa: BLE001
        return None


def _icon_path(icon: str) -> Path:
    base = Path(__file__).resolve().parents[2] / "game_tools" / "void_predict_icons"
    return base / str(icon or "")


def _height(rows: list[dict], page: int) -> int:
    if page == 2:
        # 第 2 页高度由「分组数 + 类别数」实算，避免底部大片留白
        ng = len({str(r.get("group") or "未知") for r in rows}) or 1
        nc = len({str(r.get("category") or "未知") for r in rows}) or 1
        last = (TABLE_TOP + 12 + 40 + 26 + 28 * ng + 12 + 26 + 28 * nc + 20)
        return last + 40 + FOOT_H
    return TABLE_TOP + HEADER_H + len(rows) * ROW_H + FOOT_H + MARGIN


def build(t: Theme, data: dict | None = None, width: int | None = None,
          boxes=None, **kw) -> Canvas:
    data = data or {}
    page = int(data.get("page") or 1)
    rows = list(data.get("rows") or [])
    H = _height(rows, page)
    c = Canvas(W, H, PAGE, theme=t)

    rects: list[tuple] = []
    icons: list[tuple] = []
    texts: list[tuple] = []

    def emit(label, x, y_cy, text, size, color, role="regular"):
        w, h = Canvas.text_size(str(text), size, role)
        texts.append((label, int(x), int(y_cy - h // 2), str(text), size, color, role))
        return w

    def rect(box, fill, outline=None, lw=1, radius=0):
        rects.append((box, fill, outline, lw, radius))

    # ---------- 标题区（每页一致） ----------
    rect((0, 0, W, TABLE_TOP - 8), HEADER_BG)
    title = str(data.get("card") or "奸商下期预测")
    emit("header.title", W // 2 - _width(title, 22, "bold") // 2, TOP + TITLE_H // 2,
         title, 22, TEXT, "bold")
    meta = "预计第 %s 期 · %s · 预计约 %s 件 · 常见 %s 件" % (
        data.get("issue") or "—", data.get("date") or "—",
        data.get("expected_count") or "—", data.get("common_range") or "—")
    emit("header.meta", W // 2 - _width(meta, 12) // 2, TOP + TITLE_H + SUB_H // 2,
         meta, 12, SUB)
    note1 = str(data.get("page1_note") or "")
    emit("header.note1", W // 2 - _width(note1, 11) // 2,
         TOP + TITLE_H + SUB_H + NOTE_H // 2, note1, 11, SUB)
    odds_note = str(data.get("odds_note") or "")
    emit("header.note2", MARGIN, TOP + TITLE_H + SUB_H + NOTE_H + NOTE_H // 2,
         _ellipsis(odds_note, 11, "regular", W - MARGIN * 2), 11, SUB)

    if page == 2:
        _build_page2(emit, rect, data, rows, boxes)
    else:
        _build_page1(emit, rect, icons, data, rows, boxes)

    # ---------- 页脚 ----------
    fy = H - FOOT_H + 8
    rect((MARGIN, fy - 4, W - MARGIN, fy - 3), LINE)
    foot = str(data.get("footer") or "")
    if page == 2:
        foot = "第2页为类型数量与包模型。使用\"奸商 预测\"返回第 1 页。"
    emit("footer", MARGIN, fy + 12,
         _ellipsis(foot, 10, "regular", W - MARGIN * 2), 10, SUB)
    pno = "页码:%d/2" % page
    emit("footer.page", W - MARGIN - _width(pno, 10), fy + 12, pno, 10, SUB)
    src = "非官方预测 · 不代表 DE 官方概率 · 仅供娱乐参考"
    emit("footer.src", MARGIN, fy + 32,
         _ellipsis(src, 10, "regular", W - MARGIN * 2), 10, SUB)

    # ---------- 一次性绘制 ----------
    for box, fill, outline, lw_, radius in rects:
        c.rounded_rect(box, radius=radius, fill=fill, outline=outline, width=lw_)
    for label, img, x, y0 in icons:
        c.paste_alpha(img, (x, y0))
    for label, x, y_top, text, size, color, role in texts:
        w, h = Canvas.text_size(text, size, role)
        c.text((x, y_top + h // 2), text, size=size, color=color, role=role,
               anchor="lm")
        if boxes is not None:
            boxes.append((label, x, y_top, x + w, y_top + h))
    return c


def _build_page1(emit, rect, icons, data, rows, boxes) -> None:
    # 表头
    hy = TABLE_TOP
    rect((MARGIN, hy, W - MARGIN, hy + HEADER_H), "#EEF1F6")
    heads = ("分组", "类别", "物品", "估算概率", "竞猜赔率")
    for i, hd in enumerate(heads):
        emit("table.head.%d" % i, COL_X[i] + PAD, hy + HEADER_H // 2,
             hd, 12, TEXT, "bold")

    for idx, it in enumerate(rows):
        y0 = TABLE_TOP + HEADER_H + idx * ROW_H
        if idx % 2 == 0:
            rect((MARGIN, y0, W - MARGIN, y0 + ROW_H), ROW_ALT)
        rect((MARGIN, y0 + ROW_H - 1, W - MARGIN, y0 + ROW_H), LINE)

        emit("row.%d.group" % idx, COL_X[0] + PAD, y0 + ROW_H // 2,
             str(it.get("group") or ""), 12, TEXT)
        emit("row.%d.cat" % idx, COL_X[1] + PAD, y0 + ROW_H // 2,
             str(it.get("category") or ""), 12, BLUE, "bold")

        # 图标 + 物品名
        raw = None
        ip = _icon_path(it.get("icon"))
        if ip.exists():
            raw = ip.read_bytes()
        img = _icon_image(raw)
        if img is None:
            raise ValueError("奸商预测物品图标缺失：%s" % it.get("name"))
        ix = COL_X[2] + PAD
        iy = y0 + (ROW_H - ICON_SZ) // 2
        icons.append(("row.%d.icon" % idx, img, ix, iy))
        if boxes is not None:
            boxes.append(("row.%d.icon" % idx, ix, iy, ix + ICON_SZ, iy + ICON_SZ))
        name_x = ix + ICON_SZ + ICON_GAP
        name = _ellipsis(str(it.get("name") or ""), 12, "regular",
                         COL_X[3] - name_x - PAD)
        emit("row.%d.name" % idx, name_x, y0 + ROW_H // 2, name, 12, TEXT)

        prob = "%s%%" % it.get("prob")
        emit("row.%d.prob" % idx, COL_X[3] + PAD, y0 + ROW_H // 2,
             prob, 12, BLUE, "bold")
        odds = str(it.get("odds") or "")
        if odds:
            emit("row.%d.odds" % idx, COL_X[4] + PAD, y0 + ROW_H // 2,
                 "×%s" % odds, 12, GOLD, "bold")


def _build_page2(emit, rect, data, rows, boxes) -> None:
    """第 2 页：类型数量与包模型——全部从第 1 页 38 行真实数据统计，不编造。"""
    groups: dict[str, int] = {}
    cats: dict[str, int] = {}
    for it in rows:
        g = str(it.get("group") or "未知")
        c = str(it.get("category") or "未知")
        groups[g] = groups.get(g, 0) + 1
        cats[c] = cats.get(c, 0) + 1

    total = len(rows) or 1
    y = TABLE_TOP + 12
    emit("p2.title", MARGIN, y + 12, "类型数量与包模型", 16, TEXT, "bold")
    y += 40

    emit("p2.gtitle", MARGIN, y + 10, "按分组（包模型）", 13, BLUE, "bold")
    y += 26
    for g, n in sorted(groups.items(), key=lambda kv: -kv[1]):
        rect((MARGIN, y, W - MARGIN, y + 24), ROW_ALT)
        emit("p2.g.%s" % g, MARGIN + PAD, y + 12, g, 12, TEXT)
        emit("p2.gn.%s" % g, MARGIN + 120, y + 12, "%d 件" % n, 12, TEXT, "bold")
        bar_w = int(420 * n / total)
        if bar_w > 0:
            rect((MARGIN + 180, y + 8, MARGIN + 180 + bar_w, y + 16),
                 BLUE_BG, radius=4)
        if boxes is not None:
            boxes.append(("p2.g.%s" % g, MARGIN + PAD, y, MARGIN + 100, y + 24))
        y += 28

    y += 12
    emit("p2.ctitle", MARGIN, y + 10, "按类别（类型数量）", 13, BLUE, "bold")
    y += 26
    for c, n in sorted(cats.items(), key=lambda kv: -kv[1]):
        rect((MARGIN, y, W - MARGIN, y + 24), ROW_ALT)
        emit("p2.c.%s" % c, MARGIN + PAD, y + 12, c, 12, TEXT)
        emit("p2.cn.%s" % c, MARGIN + 120, y + 12, "%d 件" % n, 12, TEXT, "bold")
        bar_w = int(420 * n / total)
        if bar_w > 0:
            rect((MARGIN + 180, y + 8, MARGIN + 180 + bar_w, y + 16),
                 GOLD, radius=4)
        if boxes is not None:
            boxes.append(("p2.c.%s" % c, MARGIN + PAD, y, MARGIN + 100, y + 24))
        y += 28

    emit("p2.src", MARGIN, y + 20,
         "统计自本期预测的 %d 件物品；概率为估算，非 DE 官方。" % total, 11, SUB)
