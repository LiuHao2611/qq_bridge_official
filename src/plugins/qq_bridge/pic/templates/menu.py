# -*- coding: utf-8 -*-
"""pic/templates/menu.py —— 帮助总菜单图（2026-12-02 重做：双列网格 + 重新分区）。

为什么重做（2026-12-02 用户「发菜单出来没啥变化，而且乱七八糟，重新整理重做」）
--------------------------------------------------------------------------
旧版是**单列 28 项长图**，三个硬伤：
  1. 6 个 Warframe 查询命令（掉落/遗物/配卡/金垃圾/结合目标）混进了「摸鱼小游戏」组
     —— 分类错误，看着乱；
  2. 单列一条到底，手机上要划很久，扫读困难；
  3. 玩家发「菜单」命中的是 game_tools 的 60+ 行纯文本 HELP（不是这张图），
     所以改这里玩家看不到。

重做后：
  * **双列网格**（参照 aimenu.py 的度量优先 cell），高度约减半，一屏能看更多；
  * **按用途重新分区**：AI 创作 / 群聊小游戏 / 二游攻略 / 星际战甲 / 任务与图库 / 其它，
    每类各归其位，Warframe 命令不再混进小游戏；
  * 群玩入口放在「群聊小游戏」组首位，一眼可见。

内容分两套（保持 API 兼容）：
  * GENERAL_ITEMS —— 一般菜单（所有人可见）；
  * OWNER_ITEMS   —— 主人专属。
两套都可由配置页（常规·菜单与帮助）自定义：
  * 标题/副标题/页脚：PIC_MENU_* / PIC_MENU_OWNER_*；
  * 条目高级自定义：PIC_MENU_ITEMS / PIC_MENU_OWNER_ITEMS，
    格式 `icon|标题|描述`，多条用 `;` 分隔，分组用 `#分组名`。

布局硬规则（card-design skill）：度量优先、禁手写坐标凑间距、列网格固定起点、
高度内容驱动、间距 token 统一为 4 的倍数。
"""
from __future__ import annotations

from ..canvas import Canvas
from ..theme import Theme
from .. import decor, widgets as w
from .. import icons as _icons

# ---- 布局 token（4 的倍数，全卡统一）----
COL_GAP = 20          # 左右两列间距（≥ 20px 字号的 10px 阈值）
ICON_G = 28           # 线性图标本体尺寸（直接落卡，不套徽章）
ICON_TEXT_GAP = 12    # 图标与文字间距
CELL_H = 82           # 单个菜单格子高度（两行：标题 + 描述）
GROUP_GAP = 8         # 分组之间额外留白
FS_TITLE = 17         # 条目标题字号（相对基准）
FS_DESC = 13          # 条目说明字号
HEADER_H = 100
FOOTER_H = 68         # 末组两行文字 + 右下角贴纸，留够防压字


#: 一般菜单（所有人可见）—— (icon, 标题, 描述) 或 {"section": "分组名"}。
#: 口径与 game_tools.HELP / intent.HELP_TEXT 对齐（人话，别打斜杠）。
GENERAL_ITEMS = (
    {"section": "AI 创作"},
    ("wand", "生图", "发一句话，我给你画出来"),
    ("image", "改图", "先发张图，再说怎么改"),
    ("arrow_up", "高清放大", "把糊图放大变清晰"),
    ("square", "扩图", "往四边扩一块"),
    ("triangle", "视频", "给句描述，生成短视频"),
    {"section": "群聊小游戏"},
    ("list", "群玩菜单", "骰子/猜拳/卧底/海龟汤等12种"),
    ("circle", "猜数字", "1-100 猜大小"),
    ("star", "仓鼠运势", "运势/抽签，每日固定"),
    ("clock", "仓鼠黄历", "宜忌+紫卡+任务"),
    ("diamond", "模拟开卡", "娱乐开一张紫卡"),
    ("check", "成语接龙", "接龙 一心一意"),
    ("circle", "24点", "四个数字凑 24"),
    ("question", "答题", "二游知识问答"),
    {"section": "二游攻略"},
    ("book", "角色图鉴", "角色 卡卡罗 鸣潮"),
    ("list", "配队推荐", "配队 忌炎"),
    ("bolt", "养成路线", "养成 胡桃"),
    ("triangle", "当期副本", "副本 鸣潮"),
    {"section": "星际战甲"},
    ("globe", "突击·奸商·裂隙", "#突击 #奸商 #裂隙"),
    ("list", "赏金详情", "地球/金星/火卫二/扎里曼赏金 全任务+奖励"),
    ("sword", "市价查询", "#价格 <物品> #紫卡 <武器>"),
    ("diamond", "紫卡全面", "#紫卡全面 <武器> 分析卡"),
    ("star", "紫卡排行", "#紫卡排行 热度榜"),
    ("round_square", "Wiki·翻译", "#wiki #翻译"),
    {"section": "任务与图库"},
    ("clock", "我的任务", "查进度，回编号重发"),
    ("image", "历史图库", "翻历史图，回编号看原图"),
    ("pause", "队列", "看排队情况"),
    ("cross", "取消任务", "撤掉你投的"),
    {"section": "其它"},
    ("diamond", "换主题", "深色/浅色/按时段自动"),
    ("question", "帮助", "把这份清单再发一遍"),
)

#: 主人专属菜单（仅主人可见）—— 管理类命令。
OWNER_ITEMS = (
    {"section": "主人专属"},
    ("bolt", "主项目任务", "看后台在跑啥"),
    ("arrow_right", "生图监听", "开·关 私聊提醒"),
    ("check", "监控告警", "开·关 失败提醒"),
    ("round_square", "插队", "把任务提到最前"),
    ("circle", "清空队列", "一键清空排队任务"),
)

#: 向后兼容别名（旧调用/旧测试用 DEFAULT_ITEMS 指代一般菜单）
DEFAULT_ITEMS = GENERAL_ITEMS

#: 标题 / 副标题 / 页脚默认文案
DEFAULT_TITLE = "我能干啥"
DEFAULT_SUBTITLE = "直接说人话就行，别老打斜杠"
DEFAULT_FOOTER = "闲聊免开尊口，要图直说就完事儿喵~"
DEFAULT_OWNER_SUBTITLE = "主人菜单 · 说人话就行，别老打斜杠"
DEFAULT_OWNER_FOOTER = "这些都是主人专属活儿，别人使唤不动我~"


def parse_items(spec: str):
    """解析配置项（字符串）→ items 列表；空/非法返回 None（调用方回退默认）。

    spec 形态：`wand|生图|发一句话;image|改图;发张图;#任务;clock|我的任务|查进度`
      * 条目：`icon|标题|描述`（描述可省，标题必填）；
      * 分组：以 `#` 开头 → {"section": 名称}；
      * icon 非法（不在 icons.ICONS）→ 回退为 circle（不因配错而崩）。
    """
    s = (spec or "").strip()
    if not s:
        return None
    out = []
    for raw in s.split(";"):
        seg = raw.strip()
        if not seg:
            continue
        if seg.startswith("#"):
            name = seg[1:].strip()
            if name:
                out.append({"section": name})
            continue
        parts = [p.strip() for p in seg.split("|")]
        title = parts[1] if len(parts) > 1 else parts[0]
        icon = parts[0] if len(parts) > 0 else "circle"
        desc = parts[2] if len(parts) > 2 else ""
        if not title:
            continue
        if not _icons.exists(icon):
            icon = "circle"
        out.append({"icon": icon, "title": title, "desc": desc})
    return out or None


def _wrap(text: str, size: int, role: str, max_w: int, max_lines: int = 1) -> list:
    """按像素宽度折行（度量优先，禁估算），最多 max_lines 行；末行超宽截断加「…」。"""
    lines: list = []
    cur = ""
    for ch in (text or ""):
        if cur and Canvas.text_width(cur + ch, size, role) > max_w:
            lines.append(cur)
            cur = ch
            if len(lines) >= max_lines:
                break
        else:
            cur += ch
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if lines:
        last = lines[-1]
        while Canvas.text_width(last, size, role) > max_w and len(last) > 1:
            last = last[:-1]
        if last != lines[-1]:
            lines[-1] = last + "…"
    return lines


def _group(items) -> list[tuple[str | None, list]]:
    """把 items 切成 [(分组名|None, [条目...]), ...]；无 #section 的单组名为 None。"""
    groups: list[tuple[str | None, list]] = []
    cur: list = []
    name: str | None = None
    for it in items:
        if isinstance(it, dict) and it.get("section") is not None:
            if cur:
                groups.append((name, cur))
                cur = []
            name = str(it["section"])
        else:
            cur.append(it)
    if cur:
        groups.append((name, cur))
    return groups


def _rows(n: int) -> int:
    return (n + 1) // 2


def _cell(c: Canvas, t: Theme, x: int, y: int, col_w: int,
          icon: str, title: str, desc: str, fs_title: int, fs_desc: int) -> None:
    """单个菜单格子：线性图标 + 标题（粗）+ 说明（灰），全部按像素度量定位。"""
    cy = y + CELL_H // 2
    try:
        _icons.draw(c, icon, x + ICON_G // 2, cy, ICON_G, t.accent, style="line")
    except Exception:  # noqa: BLE001 — 图标名非法静默跳过，不崩整图
        pass
    tx = x + ICON_G + ICON_TEXT_GAP
    tw = max(1, col_w - ICON_G - ICON_TEXT_GAP)
    tlines = _wrap(title, t.fs(fs_title), "bold", tw, 1)
    ty = y + CELL_H // 2 - 12
    for ln in tlines:
        c.text((tx, ty), ln, size=t.fs(fs_title), color=t.text, role="bold", anchor="lm")
        ty += t.fs(fs_title) + 2
    dlines = _wrap(desc, t.fs(fs_desc), "regular", tw, 1)
    dy = y + CELL_H // 2 + 12
    for ln in dlines:
        c.text((tx, dy), ln, size=t.fs(fs_desc), color=t.text_sub, anchor="lm")
        dy += t.fs(fs_desc) + 2


def build(
    t: Theme,
    items=None,
    title: str = DEFAULT_TITLE,
    subtitle: str = DEFAULT_SUBTITLE,
    footer: str = DEFAULT_FOOTER,
    owner: bool = False,
    width: int | None = None,
) -> Canvas:
    """渲染双列网格帮助菜单图（高度内容驱动）。"""
    if items is None:
        items = list(GENERAL_ITEMS) + (list(OWNER_ITEMS) if owner else [])
    groups = _group(items)

    width = int(width or getattr(t, "width", 800) or 800)
    pad = int(getattr(t, "pad", 24) or 24)
    pad_in = pad * 2
    inner_w = width - pad_in * 2
    col_w = (inner_w - COL_GAP) // 2
    col_x = [pad_in, pad_in + col_w + COL_GAP]

    # 高度内容驱动：每个有分组名的组占 28（section_label），每组行数 × CELL_H
    body_h = sum((28 if gname else 0) + _rows(len(gitems)) * CELL_H + GROUP_GAP
                 for gname, gitems in groups)
    h = pad + HEADER_H + body_h + FOOTER_H + pad

    c = Canvas(width, h, t.bg, theme=t)
    decor.background(c, t, tpl="menu")
    w.card(c, t, (pad, pad, width - pad, h - pad))

    n_total = sum(len(gitems) for _, gitems in groups)
    right = ("%d 项" % n_total) + (" · 主人" if owner else "")
    y = w.header(c, t, pad_in, pad + 24, title, subtitle=subtitle, right=right)
    y += 8

    for gname, gitems in groups:
        if gname:
            y = w.section_label(c, t, pad_in, y + 6, gname)
        i = 0
        while i < len(gitems):
            for col in range(2):
                if i >= len(gitems):
                    break
                it = gitems[i]
                if isinstance(it, dict):
                    icon, title_, desc = it.get("icon", "circle"), it.get("title", ""), it.get("desc", "")
                else:
                    icon, title_, desc = (list(it) + ["", ""])[:3]
                _cell(c, t, col_x[col], y, col_w, icon, title_, desc, FS_TITLE, FS_DESC)
                i += 1
            y += CELL_H
        y += GROUP_GAP

    w.footer(c, t, pad_in, h - pad - 20, footer)
    # 不放 decor.corner 右下贴纸：菜单是信息密集清单，角落大贴纸（size=min(w,h)*0.3）
    # 会压住最后一组条目与页脚（2026-12-02 浅色实拍抓到星星遮住「其它」组与页脚）。
    # card-design 红线：图形压字=触线；信息卡优先可读，装饰贴纸在这里一律不画。
    return c
