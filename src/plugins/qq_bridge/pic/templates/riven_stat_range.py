# -*- coding: utf-8 -*-
"""pic/templates/riven_stat_range.py —— 紫卡词条范围卡（Rabbit 参考卡逐区复刻）。

参考卡（1029×2300）结构，背景除外（淡粉兔耳底纹不画）：
    [标题]   居中表格图标 + 「紫卡词条范围」深青色 + 细分隔线
    [组合]   4 张卡：类别 / ⊙组合胶囊 / 新倾向: 1.20（当前组合橙框）
    [正面]   标题 + 双列「词条名 | 波动范围」（左 12 / 右 11）
    [融合]   标题「融合词条·正面」+ 双列（左 7 / 右 7）
    [负面]   标题「负面词条」+ 双列（左 9 / 右 9，红字）
    [脚注]   4 条原样说明
    [页脚]   PC 青底圆角标签 + Warframe Rabbit + 善用右键/长按提取文字

所有范围文本由 ``game_tools/riven_stat_range.py`` 按 DE 官方基础值 × 统一倾向
× 组合系数 × [0.9,1.1] 算出；模板只负责排版，不生成任何数字。
"""
from __future__ import annotations

from .. import fonts
from ..canvas import Canvas
from ..theme import Theme

BASE_W = 600.0
DESIGN_H = 1120.0

C_BG = "#FFFFFF"
C_INK = "#4B4650"
C_TITLE = "#2D6E8A"
C_PURPLE = "#6E4C88"
C_RED = "#C0392B"
C_GRAY = "#9C9890"
C_ORANGE = "#C86A12"
C_ORANGEBG = "#FFF6E8"
C_ORANGEED = "#E8B77C"
C_BLUEED = "#8FB4C8"
C_BLUEBG = "#F7FBFD"
C_LINE = "#D8D3D8"
C_PC = "#1AA5A5"

PAD = 16.0
ROW_H = 25.0
FS_TITLE, FS_CAT, FS_CHIP, FS_TAB = 17, 10.0, 10.0, 11.0
FS_HEAD, FS_ROW, FS_NOTE = 9.6, 9.5, 9.0

#: 双列表面板内的垂直节奏（相对面板顶，单位=设计坐标）。
#: 旧写法把标题基线放在 ``at+4``（字号 11 ⇒ 字顶在 ``at-7``，压在面板边框上），
#: 首行 ``at+37`` 只比表头 ``at+23`` 低 14px（行距却是 25px），底部却空出 34px
#: —— 肉眼看到的就是「标题压线 + 表头贴首行 + 下方空一大块」。
#: 现在表头→首行步进严格等于 ``ROW_H``，面板顶/底留白都是同一 token。
TAB_TITLE_Y = 18.0        # 面板顶 → 标题基线（字号 11 ⇒ 字顶≈7）
TAB_RULE1_Y = 28.0        # 标题分隔线
TAB_HEAD_Y = 43.0         # 表头基线
TAB_RULE2_Y = 50.0        # 表头分隔线
TAB_ROW0_Y = 68.0         # 首行基线（68 - 43 == ROW_H，与行距同步进）
TAB_BOTTOM = 12.0         # 末行字底 → 面板底


def _font(role: str, size: float):
    return fonts.load(role, max(4, int(size)))


def build(t: Theme, data: dict | None = None, width: int | None = None,
          boxes: list | None = None, panels: list | None = None, **kw) -> Canvas:
    data = data or {}
    width = int(width or getattr(t, "width", 800) or 800)
    S = width / BASE_W
    c = Canvas(width, int(DESIGN_H * S), C_BG, theme=t)
    d = c.draw
    _boxes = boxes if boxes is not None else []
    _panels = panels if panels is not None else []

    def P(v: float) -> int:
        return int(round(v * S))

    def T(x, y, text, size, color, role="regular", anchor="ls", label=None):
        font = _font(role, size * S)
        d.text((P(x), P(y)), str(text), font=font, fill=color, anchor=anchor)
        if label:
            bb = d.textbbox((P(x), P(y)), str(text), font=font, anchor=anchor)
            _boxes.append((label, int(bb[0]), int(bb[1]), int(bb[2]), int(bb[3])))

    def tw(text, size, role="regular") -> float:
        return c.text_width(str(text), size * S, role) / S

    def wrap(text, size, role, max_w, limit=2):
        return c.wrap(str(text), size * S, role, P(max_w))[:limit]

    def fit(text, size, role, max_w) -> str:
        s = str(text)
        if tw(s, size, role) <= max_w:
            return s
        while s and tw(s + "…", size, role) > max_w:
            s = s[:-1]
        return s + "…"

    bottom = [10.0]

    def mark(y):
        bottom[0] = max(bottom[0], float(y))

    def header():
        """标题 + 分隔线（正常态/错误态共用）。"""
        tx = "紫卡词条范围"
        iw = 14.0
        total = iw + 9 + tw(tx, FS_TITLE, "bold")
        sx = (BASE_W - total) / 2
        # 表格图标：外框 + 两横两竖（纯几何，不依赖字体字形）
        c.rect((P(sx), P(13), P(sx + iw), P(27)), C_TITLE)
        for gx in (sx + 4.7, sx + 9.3):
            c.line((P(gx), P(13), P(gx), P(27)), fill=C_BG, width=max(1, P(0.7)))
        for gy in (18.7, 23.3):
            c.line((P(sx), P(gy), P(sx + iw), P(gy)), fill=C_BG, width=max(1, P(0.7)))
        T(sx + iw + 9, 14, tx, FS_TITLE, C_TITLE, "bold", label="hdr.title")
        c.line((P(PAD), P(34), P(BASE_W - PAD), P(34)), fill=C_LINE,
               width=max(1, P(0.7)))
        mark(36)

    if data.get("status") != "ok":
        header()
        msg = data.get("msg") or "生成失败"
        lines = wrap(msg, 11, "bold", BASE_W - 2 * PAD - 24, 4)
        ah = 14.0 + len(lines) * 18.0
        c.rounded_rect((P(PAD), P(46), P(BASE_W - PAD), P(46 + ah)), radius=P(7),
                       fill="#FBE9E7", outline=C_RED, width=max(1, P(1)))
        for i, ln in enumerate(lines):
            T(PAD + 12, 56 + i * 18, ln, 11, C_RED, "bold")
        mark(46 + ah)
        c.img = c.img.crop((0, 0, width, P(bottom[0]) + P(12)))
        return c

    header()

    # ---------- [组合胶囊] ----------
    combos = data.get("combos") or []
    cat = data.get("cat") or "近战"
    n = max(1, len(combos))
    gap = 4.0
    cw = (BASE_W - 2 * PAD - gap * (n - 1)) / n
    cy, ch = 40.0, 50.0
    for i, cb in enumerate(combos):
        x = PAD + i * (cw + gap)
        sel = bool(cb.get("selected"))
        ed = C_ORANGEED if sel else C_BLUEED
        bg = C_ORANGEBG if sel else C_BLUEBG
        c.rounded_rect((P(x), P(cy), P(x + cw), P(cy + ch)), radius=P(5),
                       fill=bg, outline=ed, width=max(1, P(0.9)))
        T(x + 8, cy + 6, cat, FS_CAT, C_ORANGE if sel else C_TITLE, "regular",
          label="combo.%d.cat" % i)
        c.line((P(x + 8), P(cy + 18), P(x + cw - 8), P(cy + 18)),
               fill=ed, width=max(1, P(0.6)))
        # ⊙ 图标：外圈 + 中心点
        ix, iy = x + 13, cy + 31
        c.ellipse((P(ix - 3.5), P(iy - 3.5), P(ix + 3.5), P(iy + 3.5)),
                  outline=C_ORANGE if sel else C_TITLE, width=max(1, P(1)))
        c.ellipse((P(ix - 1.2), P(iy - 1.2), P(ix + 1.2), P(iy + 1.2)),
                  fill=C_ORANGE if sel else C_TITLE)
        lab = cb.get("label") or ""
        if sel:
            lab += "·当前"
        lab = fit(lab, FS_CHIP, "regular", cw - 30)
        T(x + 20, cy + 26, lab, FS_CHIP, C_ORANGE if sel else C_TITLE, "regular",
          label="combo.%d.val" % i)
        T(x + 8, cy + 39, "新倾向: %.2f" % float(data.get("disposition") or 1.2),
          FS_CHIP, C_TITLE, "regular", label="combo.%d.disp" % i)
    mark(cy + ch + 6)

    # ---------- [三张双列表] ----------
    def table(key: str, title: str, color: str, cols: dict, at: float) -> float:
        rows_l = cols.get("left") or []
        rows_r = cols.get("right") or []
        nrow = max(len(rows_l), len(rows_r))
        th = TAB_ROW0_Y + max(0, nrow - 1) * ROW_H + TAB_BOTTOM
        c.rounded_rect((P(PAD), P(at), P(BASE_W - PAD), P(at + th)), radius=P(6),
                       fill=C_BG, outline=C_LINE, width=max(1, P(0.9)))
        # 面板矩形登记给门禁：查「标题压线」「末行贴底」这类肉眼问题
        _panels.append(("tbl.%s.panel" % key, P(PAD), P(at), P(BASE_W - PAD), P(at + th)))
        T(PAD + 8, at + TAB_TITLE_Y, title, FS_TAB, color, "bold",
          label="tbl.%s.title" % key)
        c.line((P(PAD + 8), P(at + TAB_RULE1_Y), P(BASE_W - PAD - 8), P(at + TAB_RULE1_Y)),
               fill=C_LINE, width=max(1, P(0.6)))
        # 双列等宽网格（card-design §3）：内容区 24..576 均分两半，半区之间留 HALF_GAP；
        # 每半区 = 「词条名列（宽度内容驱动） + 波动范围列右对齐到半区右边界」。
        # 旧写法右半区固定 rx=320（左半 296 / 右半 256）→ 左右不对称，范围列左对齐参差。
        # 名称列宽度**由内容实测反推**：写死 108 时「收起武器时的弹匣每秒自动装填」这类
        # 长词条被折成两行（第 2 行压在下一行字顶），而右侧范围列其实空着一大片。
        HALF_GAP = 8.0
        RANGE_NAME_GAP = 12.0                                # 名称列 ↔ 范围列 最小间距 token
        half_w = (BASE_W - 2 * PAD - 16 - HALF_GAP) / 2      # 272
        max_range_w = max(
            [tw(r.get("range") or "", FS_ROW, "regular")
             for r in (rows_l + rows_r)] or [0.0])
        NAME_W = max(72.0, half_w - max_range_w - RANGE_NAME_GAP)
        lx = PAD + 8
        rx = lx + half_w + HALF_GAP
        l_range_r = lx + half_w            # 左半区范围列右边界
        r_range_r = rx + half_w            # 右半区范围列右边界
        heads = ((lx, "词条名", "h0", "ls"), (l_range_r, "波动范围", "h1", "rs"),
                 (rx, "词条名", "h2", "ls"), (r_range_r, "波动范围", "h3", "rs"))
        for hx, txt, tag, anc in heads:
            T(hx, at + TAB_HEAD_Y, txt, FS_HEAD, C_TITLE, "bold", anchor=anc,
              label="tbl.%s.%s" % (key, tag))
        c.line((P(PAD + 8), P(at + TAB_RULE2_Y), P(BASE_W - PAD - 8), P(at + TAB_RULE2_Y)),
               fill=C_LINE, width=max(1, P(0.6)))
        for side, rows, x0, range_r in (("L", rows_l, lx, l_range_r),
                                        ("R", rows_r, rx, r_range_r)):
            for i, row in enumerate(rows):
                yy = at + TAB_ROW0_Y + i * ROW_H
                lines = wrap(row.get("name") or "", FS_ROW, "regular", NAME_W - 8, 2)
                for j, ln in enumerate(lines):
                    T(x0, yy + j * 11, ln, FS_ROW, C_INK, "regular",
                      label="%s.%s.%d.%d" % (key, side, i, j))
                # 范围列右对齐到半区右边界：整列末位成一条线，不随数值宽窄漂移
                T(range_r, yy, row.get("range") or "", FS_ROW, color, "regular",
                  anchor="rs", label="%s.%s.%d.range" % (key, side, i))
        mark(at + th)
        return at + th + 8.0

    y = table("pos", "正面词条", C_PURPLE, data["tables"]["pos"], bottom[0])
    y = table("fus", "融合词条·正面", C_PURPLE, data["tables"]["fus"], y)
    neg_cols = data["tables"]["neg"]
    if (neg_cols.get("left") or neg_cols.get("right")):
        y = table("neg", "负面词条", C_RED, neg_cols, y)

    # ---------- [脚注] ----------
    ny = y + 4.0
    for j, note in enumerate(data.get("notes") or []):
        lines = wrap("* " + str(note), FS_NOTE, "regular", BASE_W - 2 * PAD - 8, 3)
        for q, ln in enumerate(lines):
            T(PAD, ny + q * 12, ln, FS_NOTE, C_GRAY, "regular",
              label="note.%d.%d" % (j, q))
        ny += 12.0 * len(lines) + 3.0
    mark(ny)

    # ---------- [页脚] ----------
    fy = ny + 8.0
    c.rounded_rect((P(PAD), P(fy - 3), P(PAD + 25), P(fy + 13)), radius=P(4),
                   fill=C_PC)
    T(PAD + 12.5, fy + 5, "PC", 8.5, "#FFFFFF", "bold", anchor="mm",
      label="foot.pc")
    T(PAD + 31, fy, "Warframe Rabbit *善用右键/长按提取文字", 9.0, C_GRAY,
      "regular", label="foot.brand")
    mark(fy + 16)

    c.img = c.img.crop((0, 0, width, P(bottom[0]) + P(12)))
    return c
