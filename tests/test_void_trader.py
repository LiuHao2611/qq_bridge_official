# -*- coding: utf-8 -*-
"""奸商口令：容量与行为守门。

守的是用户感受得到的行为：
  1. 没营业只回文本，绝不出卡；
  2. 营业卡只含官方当前货单字段（名/图标/价格），不混入第三方预测；
  3. 图标缺失不画占位，整单降级文本；
  4. 口令表保持「奸商 / 虚空商人」不变。
"""
from __future__ import annotations

import asyncio
import io
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src" / "plugins"))

from qq_bridge.game_tools import void_trader as vt  # noqa: E402
import qq_bridge.game_tools as gt  # noqa: E402
from qq_bridge.pic.templates import void_trader as tpl  # noqa: E402


def _png(seed: int = 0) -> bytes:
    im = Image.new("RGBA", (32, 32), (seed * 30 % 255, 80, 160, 255))
    b = io.BytesIO()
    im.save(b, format="PNG")
    return b.getvalue()


def _data(n: int = 3, missing_icon: bool = False) -> dict:
    items = []
    for i in range(n):
        items.append({
            "name": "测试物品%d" % i,
            "category": "MOD" if i % 2 == 0 else "其他",
            "credits": 1000 * (i + 1),
            "ducats": 10 * (i + 1),
            "icon": None if (missing_icon and i == 0) else _png(i),
        })
    return {"title": "Baro Ki'Teer", "location": "水神中继站", "remain": "1天",
            "items": items, "counts": {}, "source": "官方数据"}


class _Bot:
    def __init__(self):
        self.sent = []
        self.calls = []

    async def send(self, event, text, **kw):
        self.sent.append(str(text))
        return {"message_id": 1}

    async def call_api(self, name, **kw):
        self.calls.append((name, kw))
        return None


def test_01_reply_kind_only_active_goes_card():
    assert vt.reply_kind({"active": True}) == "card"
    assert vt.reply_kind({"active": False}) == "text"
    assert vt.reply_kind(None) == "text"


def test_02_inactive_status_text_has_no_card_marker(monkeypatch):
    async def fake_worldstate():
        return {"voidtraders": {"data": [{
            "name": "Baro Ki'Teer", "location": "Mercury/Larunda Relay",
            "start": 2000000000, "end": 2000000100, "active": False,
        }]}}

    monkeypatch.setattr(vt._wf, "_worldstate", fake_worldstate)
    monkeypatch.setattr(vt._wf, "_now", lambda: 1000)
    st = asyncio.run(vt.status())
    assert st["active"] is False
    assert "还没来" in st["text"]
    assert "@" not in st["text"]


def test_03_inactive_handler_sends_text_only(monkeypatch):
    bot = _Bot()

    async def fake_status():
        return {"active": False, "text": "还没来"}

    monkeypatch.setattr(vt, "status", fake_status)
    seen = []
    monkeypatch.setattr(gt, "_send_guide",
                        lambda *a, **kw: seen.append("card"))
    asyncio.run(gt._send_void_trader(bot, object()))
    assert bot.sent == ["还没来"]
    assert not seen
    assert bot.calls == []


def test_04_card_data_requires_active(monkeypatch):
    monkeypatch.setattr(vt, "status", lambda: {"active": False})
    assert asyncio.run(vt.card_data({"active": False})) is None


def test_05_card_data_uses_wfwiki_inventory(monkeypatch):
    st = {"active": True, "name": "Baro Ki'Teer", "location": "水神中继站",
          "end": 2000000100}
    html = "<html></html>"
    payload = {"voidTrader": {"active": True, "inventory": [
        {"name": "火焰装填 Prime", "ducats": 350, "credits": 175000,
         "icon": "/images/worldstate-items/A.png"},
        {"name": "库娃守护面罩", "ducats": 500, "credits": 200000,
         "icon": "https://content.warframe.com/x.png"},
    ]}}

    async def fake_html():
        return html

    monkeypatch.setattr(vt._wf, "_wfwiki_html", fake_html)
    monkeypatch.setattr(vt._wf, "_wfwiki_payload", lambda _h: payload)
    monkeypatch.setattr(vt._wf, "_now", lambda: 1000)

    async def fake_icon(url):
        return _png(len(url))

    monkeypatch.setattr(vt, "_icon_bytes", fake_icon)
    data = asyncio.run(vt.card_data(st))
    assert data is not None
    assert len(data["items"]) == 2
    assert [i["name"] for i in data["items"]] == ["火焰装填 Prime", "库娃守护面罩"]
    assert data["items"][0]["category"] == "MOD"
    assert data["items"][1]["category"] == "外观"
    assert all(i["icon"] for i in data["items"])
    assert all(i["ducats"] > 0 and i["credits"] > 0 for i in data["items"])


def test_06_missing_icon_kills_whole_card(monkeypatch):
    st = {"active": True, "name": "Baro", "location": "水神中继站", "end": 1}
    payload = {"voidTrader": {"inventory": [
        {"name": "A", "ducats": 1, "credits": 1, "icon": "a"},
        {"name": "B", "ducats": 1, "credits": 1, "icon": "b"},
    ]}}

    async def fake_html():
        return "x"

    async def fake_icon(url):
        return _png(1) if url == "a" else None

    monkeypatch.setattr(vt._wf, "_wfwiki_html", fake_html)
    monkeypatch.setattr(vt._wf, "_wfwiki_payload", lambda _h: payload)
    monkeypatch.setattr(vt, "_icon_bytes", fake_icon)
    assert asyncio.run(vt.card_data(st)) is None


def test_07_missing_inventory_icon_falls_back_to_page_image_index(monkeypatch):
    st = {"active": True, "name": "Baro", "location": "水神中继站", "end": 1}
    page = ('<img src="/images/worldstate-items/Real.abc.webp" alt=""/>'
            '<span class="min-w-0 text-fg">火焰装填 Prime</span>')
    payload = {"voidTrader": {"inventory": [
        {"name": "火焰装填 Prime", "ducats": 350, "credits": 175000, "icon": ""},
    ]}}

    async def fake_html():
        return page

    async def fake_icon(url):
        return _png(len(url)) if url.endswith("Real.abc.webp") else None

    monkeypatch.setattr(vt._wf, "_wfwiki_html", fake_html)
    monkeypatch.setattr(vt._wf, "_wfwiki_payload", lambda _h: payload)
    monkeypatch.setattr(vt, "_icon_bytes", fake_icon)
    data = asyncio.run(vt.card_data(st))
    assert data is not None
    assert data["items"][0]["icon_url"].endswith("Real.abc.webp")
    assert data["items"][0]["icon"]


def test_08_card_template_raises_on_missing_icon():
    from qq_bridge.pic import resolve_theme
    with pytest.raises(ValueError, match="图标缺失"):
        tpl.build(resolve_theme(None, "星际战甲·虚空商人"),
                  data=_data(missing_icon=True))


def test_09_card_has_no_prediction_words():
    src = (ROOT / "src" / "plugins" / "qq_bridge" / "game_tools" /
           "void_trader.py").read_text(encoding="utf-8")
    # 只审「营业卡数据构造」这一段：未营业时的纯文本提示里出现「奸商 预测」
    # 是合法的口令引导，不能因新增函数 docstring 改变 split 边界就误报。
    body = src.split("async def card_data", 1)[-1]
    for bad in ("预测", "下期", "上次日期", "间隔", "概率"):
        assert bad not in body


def test_11_community_notes_only_on_exact_name(monkeypatch):
    """评分/标签/评价来自用户截图转录；名字不命中必须留空，不许编造。"""
    st = {"active": True, "name": "Baro", "location": "水神中继站",
          "start": 1000, "end": 2000}
    payload = {"voidTrader": {"inventory": [
        {"name": "低温弹头 Prime", "ducats": 350, "credits": 110000, "icon": "a"},
        {"name": "完全陌生物品", "ducats": 10, "credits": 1000, "icon": "b"},
    ]}}
    monkeypatch.setattr(vt._wf, "_wfwiki_html", lambda: asyncio.sleep(0, result="x"))
    monkeypatch.setattr(vt._wf, "_wfwiki_payload", lambda _h: payload)
    monkeypatch.setattr(vt._wf, "_now", lambda: 1500)
    monkeypatch.setattr(vt, "_icon_bytes", lambda u: asyncio.sleep(0, result=_png(1)))
    data = asyncio.run(vt.card_data(st))
    assert data is not None
    hit, miss = data["items"]
    assert hit["rating"] == 5 and "步枪冰" in hit["tags"] and "托里德" in hit["note"]
    assert miss["rating"] is None and miss["tags"] == "" and miss["note"] == ""
    assert abs(data["remain_ratio"] - 0.5) < 1e-6


def test_12_notes_source_is_transcription():
    notes = vt._notes()
    assert len(notes) >= 20
    assert notes[vt._note_key("低温弹头Prime")]["rating"] == 5
    src = (ROOT / "src" / "plugins" / "qq_bridge" / "game_tools" /
           "assets" / "void_trader_notes.json").read_text(encoding="utf-8")
    assert "截图" in src and "不是官方数据" in src
    assert vt._category("中纪 O1 遗物") == "遗物"
    assert vt._category("虚空余货") == "加成器"


def test_10_commands_keep_alias():
    src = (ROOT / "src" / "plugins" / "qq_bridge" / "game_tools" /
           "__init__.py").read_text(encoding="utf-8")
    assert 'cmd in ("奸商", "虚空商人")' in src
