# -*- coding: utf-8 -*-
"""item_wiki —— 通用物品卡（战甲 / 赋能 / 武器）模板，深色，与 MOD 图鉴卡同一视觉语言。

卡面：标题 → 信息格 → 分节（简介 / 被动 / 技能 / 满级效果 / 伤害构成 / 获取）。

设计（card-design 度量优先）：

* 网格：宽 760，外边距 20，信息格 4 列；表格列宽由数据给，最后一列吃满剩余宽。
* 层级：标题 24 bold > 副标 12 > 分节 15 bold > 表头 11 bold > 行 12 > 页脚 10。
* 配色与 MOD 图鉴卡同源（采自用户截图）：底 #19262F、表体 #153D57、表头 #123E59、
  主文 #D7E4EC、次文 #7FA6BC、数值 #5BC8E8。
* 版式纪律：先**排完版再建画布**，高度 = 内容底 + 页脚区，绝不压字。
* 长文本（简介 / 被动 / 技能描述）按宽度真实换行，不截断丢信息。
"""
from __future__ import annotations

import re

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

ICON = 152          # 右上角官方图边长（DE PublicExport 贴图；2026-12-11 由 116 放大）
ICON_PAD = 10


def _icon_size(data: dict | None) -> tuple[int, int]:
    """图标盒边长 (宽, 高)：按 ``icon_aspect`` 自适应。

    赋能官方合成图是 512×328 横图（Module:ArcaneInfobox 容器尺寸），硬塞进正方形会让
    符文和底板比例全错、位置也不对（2026-12-11 用户「大小和图标位置跟官网不一样」）。
    方形贴图（战甲/武器/MOD/遗物）aspect=1.0，行为与原来完全一致。

    ``_layout`` 与 ``build`` 是两套函数，尺寸必须从这里统一取，否则 build 里拿不到
    layout 的局部变量（曾 NameError 被 except 吞掉 → 图标区整块空白）。
    """
    aspect = 1.0
    try:
        aspect = float((data or {}).get("icon_aspect") or 1.0)
    except (TypeError, ValueError):
        aspect = 1.0
    if aspect <= 0:
        aspect = 1.0
    if aspect >= 1.0:
        return ICON, max(1, int(round(ICON / aspect)))
    return max(1, int(round(ICON * aspect))), ICON

GRID_COLS = 4
CELL_H = 34
ROW_H = 24
TXT_LINE = 19
LIST_LINE = 18


def _w(s: str, size: int, role: str = "regular") -> int:
    return Canvas.text_width(str(s or ""), size, role)


def _ell(s: str, size: int, role: str, max_w: int) -> str:
    return Canvas.ellipsis(str(s or ""), size, role, max_w)


_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'’\-\.\+%]*|[\u4e00-\u9fff\u3000-\u303f]|\s+|.")


def _wrap(text: str, size: int, role: str, max_w: int) -> list[str]:
    """中英混排换行：中文逐字，英文按词（Canvas.wrap 是逐字断行，英文会被切词）。

    官方赋能的等级效果全是英文长句，逐字断行会断出 ``Arc a ne Revive``；
    这里按空白与 CJK 边界切 token，超长单词才退化成逐字切。
    """
    out: list[str] = []
    for para in str(text or "").split("\n"):
        cur, cur_w = "", 0
        for tok in _TOKEN_RE.findall(para):
            if not tok:
                continue
            tw = Canvas.text_width(tok, size, role)
            if tok.isspace():
                if cur and not cur.endswith(" "):
                    cur += " "
                    cur_w += Canvas.text_width(" ", size, role)
                continue
            if cur_w and cur_w + tw > max_w:
                out.append(cur.rstrip())
                cur, cur_w = "", 0
            if tw > max_w:  # 超长单词：逐字切
                for ch in tok:
                    cw = Canvas.text_width(ch, size, role)
                    if cur_w and cur_w + cw > max_w:
                        out.append(cur.rstrip())
                        cur, cur_w = "", 0
                    cur += ch
                    cur_w += cw
                continue
            cur += tok
            cur_w += tw
        if cur.strip():
            out.append(cur.rstrip())
    return out or [""]


def _layout(data: dict, boxes=None):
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
        emit("sec." + title, M, y + 8, title, 15, TEXT, "bold")
        rect((M, y + 24, M + INNER, y + 25), LINE)
        return y + 40

    # ---------- 标题 + 右上角官方图 ----------
    y = 14
    badge = str(data.get("badge") or "")
    bw = (_w(badge, 11, "bold") + 16) if badge else 0
    has_icon = bool(data.get("icon_file"))
    # 图标盒按图片真实宽高比自适应（见 _icon_size 注释）。
    icon_w, icon_h = _icon_size(data)
    right = INNER - (icon_w + 16 if has_icon else bw + 10)
    emit("title", M, y + 16,
         _ell(str(data.get("title") or ""), 24, "bold", right), 24, TEXT, "bold")
    if badge:
        bx = M + INNER - bw - (icon_w + 8 if has_icon else 0)
        rect((bx, y + 6, bx + bw, y + 28), GOLD, 11)
        emit("badge", bx + 8, y + 17, badge, 11, BG, "bold")
    sub = str(data.get("sub") or "")
    emit("subtitle", M, y + 40, _ell(sub, 12, "regular", right), 12, SUB)
    head_bottom = y + 54
    ix0, iy0 = M + INNER - icon_w, 8   # 供下方绘制复用（无图时也不会 NameError）
    if has_icon:
        rect((ix0, iy0, ix0 + icon_w, iy0 + icon_h), HEAD, 8)
        if boxes is not None:
            boxes.append(("icon", ix0, iy0, ix0 + icon_w, iy0 + icon_h))
        head_bottom = max(head_bottom, iy0 + icon_h + 4)
    rect((M, head_bottom, M + INNER, head_bottom + 1), LINE)

    # ---------- 信息格 ----------
    y = head_bottom + 20
    stats = data.get("stats") or []
    cell_w = INNER // GRID_COLS
    for i, (k, v) in enumerate(stats):
        cx = M + (i % GRID_COLS) * cell_w
        cy = y + (i // GRID_COLS) * CELL_H
        emit("stat.%s" % k, cx, cy + 6, k, 10, SUB)
        emit("stat.%s.v" % k, cx, cy + 21, _ell(v, 12, "bold", cell_w - 10), 12, TEXT, "bold")
    rows = (len(stats) + GRID_COLS - 1) // GRID_COLS
    y += rows * CELL_H + 6

    # ---------- 分节 ----------
    for bi, b in enumerate(data.get("blocks") or []):
        kind = b.get("kind")
        title = str(b.get("title") or "")
        if kind == "text":
            body = str(b.get("body") or "")
            if not body:
                continue
            y = section(y + 4, title)
            lines = _wrap(body, 12, "regular", INNER - 8)
            for li, line in enumerate(lines):
                emit("blk%d.l%d" % (bi, li), M, y + li * TXT_LINE + 6, line, 12, TEXT)
            y += len(lines) * TXT_LINE + 6
        elif kind == "list":
            items = b.get("items") or []
            if not items:
                continue
            y = section(y + 4, title)
            for ii, it in enumerate(items):
                name = str(it.get("name") or "")
                subn = str(it.get("sub") or "")
                emit("blk%d.i%d.n" % (bi, ii), M, y + 6, "%d. %s" % (ii + 1, name), 13, CYAN, "bold")
                if subn and subn != name:
                    emit("blk%d.i%d.s" % (bi, ii),
                         M + _w("%d. %s" % (ii + 1, name), 13, "bold") + 10, y + 7,
                         subn, 10, SUB)
                y += LIST_LINE
                desc = str(it.get("desc") or "")
                if desc:
                    dlines = _wrap(desc, 11, "regular", INNER - 14)
                    for li, line in enumerate(dlines):
                        emit("blk%d.i%d.d%d" % (bi, ii, li), M + 14, y + li * TXT_LINE + 4,
                             line, 11, TEXT)
                    y += len(dlines) * TXT_LINE
                y += 8
        elif kind == "table":
            cols = b.get("cols") or []
            rows_data = b.get("rows") or []
            if not cols:
                continue
            y = section(y + 4, title)
            if not rows_data:
                emit("blk%d.empty" % bi, M, y, str(b.get("empty") or "无记录"), 11, SUB)
                y += 22
                continue
            # 列宽：固定列先扣，剩余宽度给「0 宽」的弹性列（可多列均分）
            fixed = sum(cw for _lbl, cw in cols if cw)
            flex_n = sum(1 for _lbl, cw in cols if not cw) or 1
            flex_w = max((INNER - fixed) // flex_n, 60)
            widths = [cw or flex_w for _lbl, cw in cols]
            wrap_idx = b.get("wrap")
            rect((M, y, M + INNER, y + 20), HEAD)
            cx = M
            for (label, _cw), cw in zip(cols, widths):
                emit("blk%d.h.%s" % (bi, label), cx + 6, y + 10, label, 11, TEXT, "bold")
                cx += cw
            y += 20
            for ri, row in enumerate(rows_data):
                lines: list[str] = []
                if wrap_idx is not None and wrap_idx < len(row):
                    lines = _wrap(str(row[wrap_idx]), 11, "regular", widths[wrap_idx] - 12) or [""]
                rh = max(ROW_H, len(lines) * TXT_LINE + 8) if lines else ROW_H
                rect((M, y, M + INNER, y + rh), TABLE if ri % 2 == 0 else BG)
                cx = M
                for ci, (cell, cw) in enumerate(zip(row, widths)):
                    color = CYAN if ci == len(widths) - 1 else TEXT
                    if ci == 0 and len(widths) > 2:
                        color = SUB
                    if ci == wrap_idx:
                        for li, line in enumerate(lines):
                            emit("blk%d.r%d.c%d.l%d" % (bi, ri, ci, li), cx + 6,
                                 y + 4 + li * TXT_LINE + TXT_LINE // 2, line, 11, TEXT)
                    else:
                        emit("blk%d.r%d.c%d" % (bi, ri, ci), cx + 6, y + rh // 2,
                             _ell(str(cell), 11 if ci == 1 else 12, "regular", cw - 12),
                             11 if ci == 1 else 12, color)
                    cx += cw
                y += rh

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
            # 图标盒尺寸与 _layout 同源（_icon_size），横图不会被塞成方形
            icon_w, icon_h = _icon_size(data)
            ix0, iy0 = M + INNER - icon_w, 8
            im = Image.open(str(icon_file)).convert("RGBA")
            im.thumbnail((max(1, icon_w - 2 * ICON_PAD),
                          max(1, icon_h - 2 * ICON_PAD)), Image.LANCZOS)
            c.paste_alpha(im, (ix0 + (icon_w - im.width) // 2,
                               iy0 + (icon_h - im.height) // 2))
        except Exception as e:  # noqa: BLE001 — 图坏了也不能让卡片出不来
            # 不再静默：图标画不出来记一条，否则「图标区空白」无人可查
            # （2026-12-11 曾因 NameError 被裸 pass 吞掉，卡片整块空缺）。
            import logging as _lg
            _lg.getLogger(__name__).warning("item_wiki icon draw failed: %s: %s",
                                            type(e).__name__, e)

    fy = H - 30
    c.rounded_rect((M, fy, M + INNER, fy + 1), radius=0, fill=LINE)
    foot = str(data.get("footer")
               or "数据：官方掉落表 + 本机物品快照 · 中文名以官方客户端为准，未本地化的保留英文")
    fw, fh = Canvas.text_size(foot, 10, "regular")
    c.text((M, fy + 16 + fh // 2), foot, size=10, color=SUB, role="regular", anchor="lm")
    if boxes is not None:
        boxes.append(("footer", M, fy + 8, M + fw, fy + 8 + fh + 8))

    for label, x, y_top, text, size, color, role in texts:
        h = Canvas.text_size(text, size, role)[1]
        c.text((x, y_top + h // 2), text, size=size, color=color, role=role, anchor="lm")
    return c
