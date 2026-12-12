# -*- coding: utf-8 -*-
"""素材配额水位守门（2026-12-12）

用户原话：「素材配额仍是硬顶 100 张，优化这个问题，不要再出现」。

线上证据（qq_bridge_error.log 2026-12-12）：
    17:36:46 material_prepare_hedged after_ms=1200
    17:36:48 material_prepare_failed code=40035007 markdown image quota exceeded
    17:36:48 material_quota_exceeded_healing
    17:36:58 quota_vacancy_done before=100 need=16 deleted=16 orphans=8

撞顶之后才发现，代价是：那次 prepare 失败、清 16 张花 10 秒、紧接着
17:37:20 的「wk 适应」直接降级成纯文字。**被动救火**永远慢一拍。

改法：
  1. 水位 TARGET_KEEP=48（离 100 有一倍余量），本地 LRU 上限与之相等；
  2. 新增后台水位巡检 `kick_sweep`，10 分钟节流、单飞、**不阻塞发送**；
  3. 撞顶兜底保留原样（只腾 16 个空位，快），慢的活交给巡检。

守的行为：
  A. 常量自洽（水位 == 本地上限，且远低于官方硬顶）；
  B. 巡检能把官方 100 张清回 48；
  C. 巡检幂等（已在 48 以内不再删）；
  D. 节流生效（10 分钟内不重复起任务）；
  E. 巡检失败不影响上传；
  F. 撞顶路径仍只腾 16 个（玩家等图时不许变慢）。

运行：py -3 -m pytest tests/test_media_quota_sweep.py -q
"""
from __future__ import annotations

import asyncio
import importlib.util
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MA = REPO / "src/plugins/qq_bridge/channel/media_asset.py"


def _load():
    spec = importlib.util.spec_from_file_location("_ma_quota_sweep", str(MA))
    m = importlib.util.module_from_spec(spec)
    sys.modules["_ma_quota_sweep"] = m
    spec.loader.exec_module(m)
    return m


ma = _load()


class _FakeActionFailed(Exception):
    def __init__(self, code):
        super().__init__("ActionFailed code=%s" % code)
        self.code = code
        self.body = {"code": code, "message": "test"}


class _URL:
    def __init__(self, s):
        self.s = s

    def __truediv__(self, part):
        return _URL(self.s.rstrip("/") + "/" + str(part).strip("/"))

    def joinpath(self, *parts):
        u = self
        for p in parts:
            u = u / str(p)
        return u

    def update_query(self, **kw):
        q = "&".join("%s=%s" % (k, v) for k, v in kw.items())
        return _URL(self.s + ("?" if "?" not in self.s else "&") + q)

    def __str__(self):
        return self.s


class _Req:
    def __init__(self, method, url, **kw):
        self.method = method
        self.url = _URL(str(url))
        self.raw_url = str(url)
        self.kw = kw

    def __getattr__(self, item):
        return self.kw.get(item)


class _Adapter:
    def get_api_base(self):
        return _URL("https://api.sgroup.qq.com/")


class _Bot:
    """只实现巡检需要的那三个端点；prepare 直接成功。"""

    def __init__(self, total=100, keep_ids=(), list_fails=False):
        self.adapter = _Adapter()
        self.keep_ids = set(keep_ids)
        self.deleted = []
        self.list_calls = 0
        self.list_fails = list_fails
        self.prepare_calls = 0
        self.images = ([{"image_id": "orphan%03d" % i, "created_at": 1000 + i}
                        for i in range(total - len(keep_ids))]
                       + [{"image_id": k, "created_at": 5000 + i}
                          for i, k in enumerate(keep_ids)])

    async def _request(self, req):
        if req.method == "POST" and "media-images/prepare" in req.raw_url:
            self.prepare_calls += 1
            return {"upload_id": "up", "presigned_url": "https://cos/put"}
        if req.method == "GET" and "media-images" in req.raw_url:
            self.list_calls += 1
            if self.list_fails:
                raise RuntimeError("list boom")
            # 删过的要反映出去，否则循环判断失真
            alive = [im for im in self.images
                     if im["image_id"] not in set(self.deleted)]
            return {"images": alive, "next_cursor": "", "total": len(alive)}
        if req.method == "DELETE" and "/delete" in req.raw_url:
            iid = req.raw_url.rstrip("/").rsplit("/", 2)[-2]
            self.deleted.append(iid)
            return {}
        if req.method == "POST" and "media-images/complete" in req.raw_url:
            return {"url": "qqbot-media://image/v1/T", "image_id": "new"}
        raise AssertionError("unexpected %s %s" % (req.method, req.raw_url))


def _wire(bot, keep=()):
    """替换 _new_request/_store/image_meta/_http_put 与巡检状态，退出全恢复。"""
    orig = (ma._new_request, ma._store, ma.image_meta, ma._http_put,
            ma._last_sweep, ma._sweep_task, ma._SWEEP_DELETE_GAP)
    d = tempfile.mkdtemp(prefix="ma_sweep_")
    store = ma.MaterialStore(path=Path(d) / "media_assets.json")
    for i, iid in enumerate(keep):
        store.put("md5_%d" % i, {"image_id": iid, "url": "u", "width": 6, "height": 4})

    class W:
        def __enter__(self):
            ma._new_request = lambda method, url, **kw: _Req(method, url, **kw)
            ma._store = store
            ma.image_meta = lambda data: (6, 4, "image/png")
            ma._http_put = lambda url, data, ct: asyncio.sleep(0, result=200)
            ma._last_sweep = 0.0
            ma._sweep_task = None
            ma._SWEEP_DELETE_GAP = 0.0     # 测试里不等
            return store

        def __exit__(self, *_):
            (ma._new_request, ma._store, ma.image_meta, ma._http_put,
             ma._last_sweep, ma._sweep_task, ma._SWEEP_DELETE_GAP) = orig

    return W()


# ---------------- A. 常量自洽 ----------------
def test_watermark_leaves_real_headroom():
    """水位必须给突发留出足够余量——真实速率约 10 分钟 10 张卡，
    留 40 张意味着「5 分钟涌入 40 张」才会撞顶，不现实。"""
    assert ma.TARGET_KEEP <= ma.OFFICIAL_QUOTA - 40, (
        "水位离硬顶不足 40 张，一次突发就会撞顶")
    assert ma.TARGET_KEEP >= 40, (
        "水位太低会把一两天的历史卡图素材删掉（历史消息里的图会失效）")
    assert ma.MAX_MATERIALS == ma.TARGET_KEEP, (
        "本地 LRU 上限必须等于水位：本地淘汰才是主动删的驱动力，"
        "两者不等时官方库会被孤儿顶到上限而本地还没开始删")
    assert ma.QUOTA_VACANCY_TARGET < ma.TARGET_KEEP


# ---------------- B. 巡检清回水位 ----------------
def test_sweep_clears_down_to_watermark():
    bot = _Bot(total=100)
    with _wire(bot):
        asyncio.run(ma._sweep_loop(bot))
    assert len(bot.deleted) == 100 - ma.TARGET_KEEP, (
        "应清到水位 %d，实际删了 %d 张" % (ma.TARGET_KEEP, len(bot.deleted)))
    assert len(bot.images) - len(bot.deleted) == ma.TARGET_KEEP


def test_sweep_orphans_first_and_keeps_local():
    keep = tuple("keep%02d" % i for i in range(10))
    bot = _Bot(total=100, keep_ids=keep)
    with _wire(bot, keep=keep):
        asyncio.run(ma._sweep_loop(bot))
    assert len(bot.deleted) == 100 - ma.TARGET_KEEP
    assert not (set(bot.deleted) & set(keep)), "删了本地仍在引用的素材"


# ---------------- C. 幂等 ----------------
def test_sweep_noop_when_below_watermark():
    bot = _Bot(total=20)
    with _wire(bot):
        asyncio.run(ma._sweep_loop(bot))
    assert bot.deleted == [], "已在低水位却还在删：%s" % bot.deleted[:5]


# ---------------- D. 节流 ----------------
def test_kick_sweep_throttled():
    bot = _Bot(total=100)
    with _wire(bot):
        async def go():
            ma.kick_sweep(bot)
            first, t1 = ma._last_sweep, ma._sweep_task
            ma.kick_sweep(bot)          # 10 分钟内再踢
            return first, t1, ma._last_sweep, ma._sweep_task
        first, t1, second_ts, t2 = asyncio.run(go())
    assert first > 0, "首次必须触发（_last_sweep 初值 0）"
    assert second_ts == first, "节流失效，时间戳被刷新"
    assert t2 is t1, "节流失效，起了第二个巡检任务"


def test_kick_sweep_rearms_after_interval():
    bot = _Bot(total=100)
    with _wire(bot):
        async def go():
            ma.kick_sweep(bot)
            ma._last_sweep = 0.0        # 模拟 10 分钟已过
            ma._sweep_task = None
            ma.kick_sweep(bot)
            return ma._last_sweep
        ts = asyncio.run(go())
    assert ts > 0, "间隔到期后必须能再次触发"


def test_kick_sweep_noop_outside_loop():
    """同步上下文（脚本收尾）里 kick 不该抛异常，也不该污染节流状态。"""
    bot = _Bot(total=100)
    with _wire(bot):
        ma.kick_sweep(bot)      # 无运行中的 loop
        assert ma._last_sweep == 0.0
        assert ma._sweep_task is None


# ---------------- E. 巡检失败不影响上传 ----------------
def test_sweep_failure_does_not_break_upload():
    bot = _Bot(total=100, list_fails=True)

    async def go():
        return await ma.ensure_material(bot, b"\x89PNG\r\n\x1a\n" + b"x" * 100)

    with _wire(bot):
        item = asyncio.run(go())
    assert item.get("url") == "qqbot-media://image/v1/T", item


# ---------------- F. 撞顶路径仍是快路径 ----------------
def test_quota_hit_still_frees_only_vacancy_target():
    """玩家正等图时不许改成「清到水位」——那是几十秒的事。"""
    bot = _Bot(total=100)
    with _wire(bot):
        n = asyncio.run(ma._quota_vacancy(bot))
    assert n == ma.QUOTA_VACANCY_TARGET, (
        "撞顶兜底应只腾 %d 个空位，实际 %d" % (ma.QUOTA_VACANCY_TARGET, n))
