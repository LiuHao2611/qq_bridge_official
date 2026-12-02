# -*- coding: utf-8 -*-
"""pic/templates/riven_recommend.py —— 紫卡洗卡词条推荐卡（照 Rabbit 参考卡逐区复刻）。

2026-11-30 严格对齐参考卡（用户「禁止遗漏，背景除外」）：
    [标题]   紫色放大镜图标 + 「紫卡洗卡词条推荐」（居中，深青色）
    [警示]   浅红底红框红字「【注意】洗卡先问大佬……」（两行）
    [面板]   **武器真实图标** + 武器名+流派描述 + 右灰「基础面板·未装 MOD·未计进化」
             七列：模式/暴击率/暴击倍率/触发率/射速/弹丸 / 发/基础伤害 / 发
             普通行 + 下一行伤害构成
             [蓝条] 有社区配卡时显示「*当前武器有配卡指南，使用"配卡指南 X"查看」
    [击杀]   柱状图标 + 「基于击杀效率计算的推荐词条」
             正面 top8 **两列**（[1]-[4] / [5]-[8]，词条+收益）
             右「推荐负面词条」3 条（[1]变焦/[2]弹药最大值/[3]武器后坐力，**无伤害影响列**）
    [市场]   三栏：左「正面词条」[T0/T1/T2] + 价差；中「推荐/普通负面」
             （含「普通负面（存疑）」子块 + 置信度）；右「致命项」（红）
    [脚注]   4 条（Rabbit 参考卡逐字）
    [页脚]   PC 青底圆角标签 +「Warframe Rabbit」+「禁用右键/长按提取文字」

数据纪律：价差来自真实 WFM 挂牌（带词条池 vs 基准池，同分位中位差），
击杀收益来自裸面板边际 DPS（装填/弹匣走持续 DPS）；接口失败如实标注，
绝不填假数、绝不写「暂无」糊过去。背景（淡粉兔耳底纹）按要求不画。
"""
from __future__ import annotations

import logging
import math

from PIL import Image

from .. import fonts
from .. import weapon_icons
from ..canvas import Canvas
from ..theme import Theme

logger = logging.getLogger("qq_bridge")

BASE_W = 600.0
DESIGN_H = 2600.0

C_BG = "#F3F1ED"
C_INK = "#1A191C"
C_GOLD = "#9B7414"
C_BRAND = "#735787"
C_TITLE = "#1F5C7A"      # 参考卡标题深青色
C_BLUE = "#3A6EA5"
C_PANEL = "#F5F8FC"
C_PANEL_ED = "#CBD8E8"
C_RED = "#C0392B"
C_REDBG = "#FBE9E7"
C_RED2 = "#A33B2E"
C_GREEN = "#3F7A5A"
C_GRAY = "#7F7E7A"
C_SUB = "#9C9890"
C_PC = "#1AA5A5"         # 页脚 PC 青底
C_CONF = "#9C9890"       # 置信度标注灰

PAD = 16.0
#: 三栏列网格（一经定义全卡不变；见 card-design「列网格」）
COL1_X, COL1_W = PAD, 200.0
COL2_X, COL2_W = 228.0, 196.0
COL3_X, COL3_W = 436.0, 148.0
#: 击杀效率正面两列（参考卡 [1]-[4] / [5]-[8]）；两列等宽，收益列表头右缘才不会一高一低
KILL_L_X, KILL_L_W = PAD, 126.0
KILL_R_X, KILL_R_W = PAD + 150.0, 126.0
#: 负面词条区起点（右侧）
NEG_X, NEG_W = 316.0, BASE_W - PAD - 316.0
#: 行高/字号 token（4 的倍数）
LH_ROW = 19.0
FS_NAME, FS_VAL, FS_HEAD = 11.6, 10.6, 10.0
#: 正面必须 ≥ 后端候选数（``riven_recommend`` 已扩到 8），每列 4 条
_MAX_ROWS_POS, _MAX_ROWS_NEG, _MAX_ROWS_DOUBT, _MAX_ROWS_DEAD = 8, 3, 16, 3


def _font(role: str, size: int):
    return fonts.load(role, max(4, int(size)))


def _fm(v) -> str:
    """价差显示：整数不带小数位，非整数保留一位。"""
    try:
        f = float(v or 0)
    except (TypeError, ValueError):
        return "0"
    return ("%.0f" % f) if abs(f - round(f)) < 1e-9 else ("%.1f" % f)


def build(t: Theme, data: dict | None = None, width: int | None = None,
          boxes: list | None = None, **kw) -> Canvas:
    data = data or {}
    width = int(width or getattr(t, "width", 800) or 800)
    S = width / BASE_W
    c = Canvas(width, int(DESIGN_H * S), C_BG, theme=t)
    d = c.draw
    _boxes = boxes if boxes is not None else []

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

    def wrap(text, size, role, max_w):
        return c.wrap(str(text), size * S, role, P(max_w))

    def fit(text, size, role, max_w) -> str:
        """单行截断（列内文本超宽用省略号，保证行高恒定、不挤压相邻列）。"""
        s = str(text)
        if tw(s, size, role) <= max_w:
            return s
        while s and tw(s + "…", size, role) > max_w:
            s = s[:-1]
        return s + "…"

    bot = [0.0]

    def mark(y):
        bot[0] = max(bot[0], float(y))

    # ---------- 错误态 ----------
    if data.get("status") != "ok":
        msg = data.get("msg") or "生成失败"
        _brand_title(c, P, T, d, tw)
        al = wrap(msg, 13, "bold", BASE_W - 2 * PAD - 26)[:4]
        ay = 58.0
        ah = 12.0 + len(al) * 20.0
        c.rounded_rect((P(PAD), P(ay), P(BASE_W - PAD), P(ay + ah)), radius=P(8),
                       fill=C_REDBG, outline=C_RED, width=max(1, P(1.2)))
        for i, ln in enumerate(al):
            T(PAD + 13, ay + 12 + i * 20, ln, 13, C_RED, "bold")
        _finish(c, P, ay + ah + 10, width)
        return c

    # ---------- [标题] ----------
    _brand_title(c, P, T, d, tw)
    mark(46)

    # ---------- [警示] ----------
    # 手动断成两段（而不是交给自动换行）：两行长度接近，避免第二行只剩「词条选择都会不同。」
    # 的孤行、右侧留一大片空白（2026-12-01 肉眼看图确认）。
    alert_lines = ("【注意】洗卡先问大佬，不要直接按推荐顺序洗卡，搭配的战甲、武器流派不同，词条",
                   "选择都会不同。")
    al = list(alert_lines)
    ah = 14.0 + len(al) * 20.0 + 12.0
    ay = 56.0
    c.rounded_rect((P(PAD), P(ay), P(BASE_W - PAD), P(ay + ah)), radius=P(8),
                   fill=C_REDBG, outline=C_RED, width=max(1, P(1.2)))
    for i, ln in enumerate(al):
        T(PAD + 13, ay + 14 + i * 20, ln, 13, C_RED, "bold")
    mark(ay + ah + 12)

    # ---------- [武器面板] ----------
    panel = (data.get("panel") or {}).get("normal") or {}
    is_inc = bool(data.get("is_incarnon"))
    py = bot[0]
    ph = 104.0 + (24.0 if is_inc else 0.0)
    c.rounded_rect((P(PAD), P(py), P(BASE_W - PAD), P(py + ph)), radius=P(7),
                   fill=C_PANEL, outline=C_PANEL_ED, width=max(1, P(1.0)))

    wtxt = data.get("weapon") or "武器"
    desc = data.get("weapon_desc") or ""
    # 武器真实图标（DE 官方图鉴缓存）：参考卡的「太始弓」名字左侧有弓的图标。
    # 只做同步缓存命中，绝不在这里外呼；缺图就按无图标排版，不画几何方块冒充。
    name_x = PAD + 12
    icon_h = 18.0
    try:
        _ip = weapon_icons.icon_cache_path(data.get("weapon_icon"))
    except Exception:  # noqa: BLE001 — 图源异常不影响出卡
        _ip = None
    if _ip is not None:
        try:
            _im = Image.open(_ip).convert("RGBA")
            _bb = _im.getchannel("A").getbbox()
            if _bb:
                _im = _im.crop(_bb)
            _scale = min(P(icon_h) / _im.height, P(24) / _im.width)
            _iw, _ih = max(1, int(round(_im.width * _scale))), max(1, int(round(_im.height * _scale)))
            _im = _im.resize((_iw, _ih), Image.LANCZOS)
            _ix, _iy = P(PAD + 12), P(py + 4)
            c.img.paste(_im, (_ix, _iy), _im)
            _boxes.append(("weapon.icon", _ix, _iy, _ix + _iw, _iy + _ih))
            name_x = PAD + 12 + _iw / S + 8.0
        except Exception:  # noqa: BLE001 — 坏图按无图标处理
            name_x = PAD + 12
    T(name_x, py + 20, "%s %s" % (wtxt, desc), 14.5, C_BRAND, "bold")
    T(BASE_W - PAD - 12, py + 20, "基础面板 · 未装 MOD · 未计进化", 10.0, C_GRAY,
      "regular", anchor="rs")

    hy = py + 40
    cols = ["模式", "暴击率", "暴击倍率", "触发率",
            "攻速" if panel.get("is_melee") else "射速", "弹丸 / 发", "基础伤害 / 发"]
    mode_w = 48.0
    val_l = PAD + 12 + mode_w
    colw = (BASE_W - PAD - 12 - val_l) / 6.0
    # 同一列的表头与数值必须共用**同一个左锚点**。
    # 旧写法两边都用 ``anchor="ms"`` 居中：表头 3~6 个汉字、数值 2~6 个字符，
    # 宽度不同 ⇒ 居中后左缘各偏 10~25px，整排看起来像没对齐的浮点数。
    T(PAD + 12, hy, cols[0], FS_HEAD, C_BLUE, "bold", label="ph.mode")
    for i, h in enumerate(cols[1:]):
        T(val_l + colw * i, hy, h, FS_HEAD, C_BLUE, "bold", label="ph.%d" % i)
    ry = hy + 21

    def _row(label, vals):
        nonlocal ry
        T(PAD + 12, ry, label, 12.0, C_INK, "regular", label="pv.mode")
        for i, v in enumerate(vals):
            T(val_l + colw * i, ry, v, 11.6, C_INK, "regular", label="pv.%d" % i)
        ry += 24

    _row("普通", [panel.get("cc", "—"), panel.get("cm", "—"), panel.get("status", "—"),
                  panel.get("fr", "—"), panel.get("shots", "—"), panel.get("base", "—")])
    inc = (data.get("panel") or {}).get("incarnon")
    if is_inc:
        _row("灵化", ([inc.get(k, "—") for k in ("cc", "cm", "status", "fr", "shots", "base")]
                      if inc else ["未收录"] * 6))

    T(PAD + 12, ry + 2, "普通：" + (panel.get("comp") or "—"), 10.6, C_GRAY, "regular")
    mark(py + ph + 12)

    # ---------- [配卡指南蓝条] ----------
    # 只在**真的查得到**这把武器的社区配卡时显示（见 recommend_data.guide_hint），
    # 绝不无条件画一条「当前武器有配卡指南」骗人。
    guide_hint = data.get("guide_hint") or ""
    if guide_hint:
        gy = bot[0]
        gh = 28.0
        c.rounded_rect((P(PAD), P(gy), P(BASE_W - PAD), P(gy + gh)), radius=P(5),
                       fill="#F3F8FB", outline="#BFD8E5", width=max(1, P(0.8)))
        c.rect((P(PAD), P(gy), P(PAD + 3), P(gy + gh)), C_TITLE)
        T(PAD + 12, gy + gh / 2.0, guide_hint, 10.6, C_TITLE, "regular",
          anchor="lm", label="guide.hint")
        mark(gy + gh + 12)

    # ---------- [击杀效率] ----------
    ky = bot[0]
    _block_title(c, T, P, ky, "基于击杀效率计算的推荐词条")
    kb = ky + 28
    ke = data.get("kill_eff") or {}
    pos = ke.get("pos") or []
    negn = ke.get("neg") or []

    # 正面 8 条两列：[1]-[4] 左 / [5]-[8] 右（参考卡布局）
    T(PAD, kb, "正面词条", 12.4, C_GOLD, "bold")
    T(KILL_L_X, kb + 18, "词条", FS_HEAD, C_GRAY, "regular")
    T(KILL_L_X + KILL_L_W, kb + 18, "收益", FS_HEAD, C_GRAY, "regular", anchor="rs")
    T(KILL_R_X, kb + 18, "词条", FS_HEAD, C_GRAY, "regular")
    T(KILL_R_X + KILL_R_W, kb + 18, "收益", FS_HEAD, C_GRAY, "regular", anchor="rs")
    ly_l = kb + 34
    ly_r = kb + 34
    if pos:
        for i, it in enumerate(pos[:_MAX_ROWS_POS]):
            col = 0 if i < 4 else 1
            x, w = (KILL_L_X, KILL_L_W) if col == 0 else (KILL_R_X, KILL_R_W)
            y = ly_l if col == 0 else ly_r
            fusion = "（融合）" if it.get("fusion") else ""
            nm = "[%d]%s%s" % (i + 1, it.get("zh", ""), fusion)
            T(x, y, fit(nm, FS_NAME, "regular", w - 42), FS_NAME,
              C_GOLD if fusion else C_BRAND, "regular", label="kill.pos.%d" % i)
            T(x + w, y, "+%.1f%%" % float(it.get("gain", 0.0)), FS_VAL,
              C_BRAND, "bold", anchor="rs", label="kill.gain.%d" % i)
            if col == 0:
                ly_l += LH_ROW
            else:
                ly_r += LH_ROW
    else:
        for ln in wrap(ke.get("na") or "该武器暂无可用词条基准", 10.0, "regular",
                       KILL_L_W - 8)[:2]:
            T(KILL_L_X, ly_l, ln, 10.0, C_GRAY, "regular")
            ly_l += 16

    # 推荐负面词条（右侧，3 条，**无伤害影响列**）
    T(NEG_X, kb, "推荐负面词条", 12.4, C_GOLD, "bold")
    T(NEG_X, kb + 18, "词条", FS_HEAD, C_GRAY, "regular")
    ny = kb + 34
    if negn:
        for i, z in enumerate(negn[:3]):
            T(NEG_X, ny, "[%d]%s" % (i + 1, z), FS_NAME, C_INK, "regular",
              label="kill.neg.%d" % i)
            ny += LH_ROW
    else:
        T(NEG_X, ny, "—", FS_NAME, C_GRAY, "regular")
        ny += LH_ROW
    mark(max(ly_l, ly_r, ny) + 10)

    # ---------- [市场价差] ----------
    my = bot[0]
    _block_title(c, T, P, my, "基于市场价差的推荐词条")
    mb = my + 28
    market = data.get("market") or {}

    def mkt_head(x, w, y, left="词条", right="挂牌价差"):
        """列头（**必须显式传 y**：早期版本用外层 ``mb`` 导致每个子块都画回区块顶部）。"""
        T(x, y, left, FS_HEAD, C_GRAY, "regular")
        T(x + w, y, right, FS_HEAD, C_GRAY, "regular", anchor="rs")
        return y + 17

    def mkt_row(x, w, y, name, price, name_color, price_color, bold=False, tag=None,
                tag_color=C_GOLD, conf=None, label=None):
        """一行「左词条 + 右价差」；``conf`` 为置信度标注（如「置信度 24%」）。"""
        role = "bold" if bold else "regular"
        pw = tw(price, FS_VAL, "bold")
        tag_s = "[%s]" % tag if tag else ""
        tag_w = tw(tag_s, FS_NAME, "bold") if tag_s else 0.0
        nm = fit(name, FS_NAME, role, w - pw - tag_w - 9)
        pre = (label + ".") if label else ""
        if tag_s:
            T(x, y, tag_s, FS_NAME, tag_color, "bold", label=pre + "tag")
        T(x + tag_w + 3, y, nm, FS_NAME, name_color, role, label=pre + "name")
        T(x + w, y, price, FS_VAL, price_color, "bold", anchor="rs", label=pre + "price")
        if conf:
            T(x + w, y + 13, conf, 9.0, C_CONF, "regular", anchor="rs", label=pre + "conf")

    def price_of(it):
        return "%+.1fp/%+.0f%%" % (float(it.get("delta", 0)), float(it.get("pct", 0)))

    def conf_of(it):
        n = it.get("k") or 0
        # 置信度口径与 riven_price._confidence 一致：n=20 约满、封顶 99
        if not n:
            return None
        conf = min(99, int(round(100.0 * (1.0 - math.exp(-n / 8.0)))))
        return "置信度 %d%%" % conf

    if not market.get("ok"):
        err = market.get("err") or "市场数据不可用"
        for ln in wrap(err, 10.6, "regular", BASE_W - 2 * PAD)[:3]:
            T(PAD, mb + 6, ln, 10.6, C_RED, "regular")
            mb += 16
        mark(mb + 16)
    else:
        posm = [x for x in (market.get("pos") or []) if x.get("tier") != "致命"]
        y1 = mb
        T(COL1_X, y1, "正面词条", 12.4, C_GOLD, "bold")
        y1 += 22
        y1 = mkt_head(COL1_X, COL1_W, y1)
        if posm:
            for i, it in enumerate(posm[:_MAX_ROWS_POS]):
                mkt_row(COL1_X, COL1_W, y1, it.get("zh", ""), price_of(it),
                        C_INK, C_RED2, tag=it.get("tier"), label="mkt.pos.%d" % i)
                y1 += LH_ROW
        else:
            T(COL1_X, y1, "无显著溢价词条", FS_NAME, C_GRAY, "regular")
            y1 += LH_ROW

        # 中栏：参考卡只画「普通负面（存疑）」一栏（两张实拍都如此）。
        # 旧代码凭空分出「推荐负面 / 普通负面」两组，是把推测当成了参考卡结构。
        y2 = mb
        T(COL2_X, y2, "推荐 / 普通负面", 12.4, C_GOLD, "bold")
        y2 += 22
        doubt = (market.get("neg") or {}).get("doubt") or []
        if doubt:
            T(COL2_X, y2, "普通负面（存疑）", 10.8, C_GRAY, "bold")
            y2 += 21
            y2 = mkt_head(COL2_X, COL2_W, y2)
            for i, it in enumerate(doubt[:_MAX_ROWS_DOUBT]):
                # 前缀按词条极性走：参考卡「+后坐」就是正极性词条，
                # 不能像旧写法一样一律写死 "-"。
                sign_txt = "+" if it.get("positive") else "-"
                mkt_row(COL2_X, COL2_W, y2, sign_txt + it.get("zh", ""), price_of(it),
                        C_INK, C_INK, conf=conf_of(it), label="mkt.doubt.%d" % i)
                y2 += LH_ROW + (10 if conf_of(it) else 0)

        # 右栏：致命项（洗到也不加价的正面词条）
        y3 = mb
        T(COL3_X, y3, "致命项", 12.4, C_RED, "bold")
        y3 += 22
        y3 = mkt_head(COL3_X, COL3_W, y3)
        deadly = market.get("deadly") or []
        if deadly:
            for i, it in enumerate(deadly[:_MAX_ROWS_DEAD]):
                mkt_row(COL3_X, COL3_W, y3, "+" + it.get("zh", ""), price_of(it),
                        C_RED, C_RED, label="mkt.dead.%d" % i)
                y3 += LH_ROW
        else:
            n_pos = len([x for x in (market.get("pos") or []) if x.get("tier") != "致命"])
            T(COL3_X, y3, fit("无（%d 条均有溢价）" % n_pos, FS_NAME, "regular", COL3_W),
              FS_NAME, C_GRAY, "regular")
            y3 += LH_ROW
        mark(max(y1, y2, y3) + 8)

    # ---------- [脚注] ----------
    ny2 = bot[0] + 6
    for note in data.get("notes") or []:
        for ln in wrap("* " + note, 10.0, "regular", BASE_W - 2 * PAD)[:2]:
            T(PAD, ny2, ln, 10.0, C_GRAY, "regular")
            ny2 += 15
        ny2 += 2
    mark(ny2 + 2)

    # ---------- [页脚] ----------
    fy = bot[0] + 8
    # PC 青底圆角标签
    tag_w = tw("PC", 10.0, "bold") + 12
    c.rounded_rect((P(PAD), P(fy - 4), P(PAD + tag_w), P(fy + 14)), radius=P(4), fill=C_PC)
    T(PAD + tag_w / 2, fy + 5, "PC", 10.0, "#FFFFFF", "bold", anchor="mm")
    T(PAD + tag_w + 8, fy + 5, "Warframe Rabbit", 10.2, C_GRAY, "regular")
    T(BASE_W - PAD, fy + 5, "禁用右键/长按提取文字", 9.6, C_SUB, "regular", anchor="rs")
    mark(fy + 24)

    _finish(c, P, bot[0], width)
    return c


# ---------------------------------------------------------------------------
# 局部绘制
# ---------------------------------------------------------------------------
def _brand_title(c: Canvas, P, T, d, tw) -> None:
    """居中品牌标题（紫色放大镜图标 + 文案，深青色）。

    正常态与错误态**必须**共用这一套：早期错误态另写了一份左对齐无图标标题，
    同一张卡两种外观（2026-11-16 实拍发现）。
    """
    title = "紫卡洗卡词条推荐"
    icon_s, tsize = 22.0, 23
    total_w = icon_s + 9 + tw(title, tsize, "bold")
    sx = (BASE_W - total_w) / 2
    # 放大镜：紫色圆 + 手柄
    cx, cy, r = sx + icon_s * 0.42, 13 + icon_s * 0.42, icon_s * 0.30
    c.ellipse((P(cx - r), P(cy - r), P(cx + r), P(cy + r)), outline=C_BRAND, width=max(2, P(2.2)))
    c.line((P(cx + r * 0.72), P(cy + r * 0.72), P(sx + icon_s * 0.92), P(13 + icon_s * 0.92)),
           fill=C_BRAND, width=max(2, P(2.4)))
    T(sx + icon_s + 9, 13 + icon_s * 0.5 + 8, title, tsize, C_TITLE, "bold")


def _finish(c: Canvas, P, bottom: float, width: int) -> None:
    c.img = c.img.crop((0, 0, width, max(20, P(bottom) + 12)))


def _block_title(c, T, P, y: float, text: str) -> None:
    """区块标题：参考卡的「柱状图」线性图标 + 金色加粗标题。

    旧写法用 ``✦`` 字符当图标：字体缺字形时变豆腐块，且形状和参考卡完全不同。
    这里用纯几何画三根高低不同的柱子 + 底座，零字体依赖。
    """
    ix, iy, iw, ih = PAD, y + 5, 11, 12
    d = c.draw
    d.line((P(ix), P(iy + ih), P(ix + iw), P(iy + ih)), fill=C_GOLD,
           width=max(1, P(1.0)))
    for k, h in enumerate((5.0, 9.0, 7.0)):
        bx = ix + 1.0 + k * 3.5
        d.rectangle((P(bx), P(iy + ih - h), P(bx + 2), P(iy + ih)),
                    outline=C_GOLD, width=max(1, P(0.8)))
    T(PAD + 19, y + 11, text, 15, C_GOLD, "bold")
