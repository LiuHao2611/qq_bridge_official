# -*- coding: utf-8 -*-
"""DNS 保活降噪行为测试（2026-11-30）。

起因：线上告警面板被 ``official_dns_keepwarm_fail`` 糊满 ——
本次进程生命周期 5343 轮 tick 里 1365 条 WARN，全是 ``[Errno -3] Try again``。
真因是单发丢包（dnsmasq 带 ``--clear-on-reload``，链路抖动清缓存重查时撞上 UDP 丢包），
不是持续故障，业务侧 ``official_send_connect_retry`` 同期只有 29 次。

所以契约变成三条，本文件逐条钉死（**全程无网络**，用假 loop 直接驱动）：
  1. 单轮内短重试：第一次失败、第二次成功 → 该域名判 ok，且**一条 WARN 都没有**；
  2. 连续失败 < 阈值 → 打 ``official_dns_keepwarm_miss``（INFO），不打 WARN；
  3. 连续失败 >= 阈值 → 打 WARN 且带 ``streak``；随后成功 → 打 ``recovered``。
"""
from __future__ import annotations

import asyncio
import importlib.util
import logging
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MOD = ROOT / "src/plugins/qq_bridge/channel/dns_keepwarm.py"


def _load():
    """单文件直载（模块内有 ImportError 兜底，不依赖插件包初始化）。"""
    spec = importlib.util.spec_from_file_location("dns_keepwarm_under_test", MOD)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


class FakeLoop:
    """按脚本返回成功/失败的 getaddrinfo 替身。

    ``plan[domain]`` 是该域名依次调用时的返回值：True=成功，False=抛 EAI_AGAIN。
    用完之后重复最后一个，避免测试里写死次数太脆。
    """

    def __init__(self, plan: dict[str, list[bool]]) -> None:
        self.plan = plan
        self.calls: dict[str, int] = {}

    async def getaddrinfo(self, domain, port, type=0):  # noqa: A002,A003 — 对齐 loop 签名
        i = self.calls.get(domain, 0)
        self.calls[domain] = i + 1
        seq = self.plan.get(domain, [True])
        ok = seq[i] if i < len(seq) else seq[-1]
        if not ok:
            raise OSError(-3, "Try again")
        return [(2, 1, 6, "", ("127.0.0.1", port))]


def _events(caplog, name):
    """从捕获的日志里挑出某事件名的记录。"""
    return [r for r in caplog.records if name in r.getMessage()]


@pytest.fixture()
def mod(monkeypatch):
    m = _load()
    monkeypatch.setattr(m, "_RETRY_DELAY", 0, raising=False)  # 测试里不等 0.25s
    m._fail_streak.clear()
    return m


def test_transient_failure_is_saved_by_single_retry(mod, caplog):
    """第一次失败、重试成功 → 判 ok，且绝不产生 WARN（这是降噪的核心诉求）。"""
    caplog.set_level(logging.DEBUG, logger=mod.log.name)
    loop = FakeLoop({"api.sgroup.qq.com": [False, True], "api.bot.qq.com": [True]})

    res = asyncio.run(mod.warm_once(loop))

    assert res == {"api.sgroup.qq.com": True, "api.bot.qq.com": True}
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    # 两次解析都发生过，证明重试真的执行了
    assert loop.calls["api.sgroup.qq.com"] == 2
    assert mod._fail_streak["api.sgroup.qq.com"] == 0


def test_streak_below_threshold_logs_info_not_warn(mod, caplog):
    """重试后仍失败，但没到阈值 → INFO(miss)，不进告警面板。"""
    caplog.set_level(logging.DEBUG, logger=mod.log.name)
    loop = FakeLoop({"api.sgroup.qq.com": [False], "api.bot.qq.com": [True]})

    asyncio.run(mod.warm_once(loop))
    assert mod._fail_streak["api.sgroup.qq.com"] == 1
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert len(_events(caplog, "official_dns_keepwarm_miss")) == 1


def test_streak_reaching_threshold_escalates_to_warning(mod, caplog):
    """连续 3 轮都失败（每轮已重试）→ 升 WARN，并带 streak=3。"""
    caplog.set_level(logging.DEBUG, logger=mod.log.name)
    loop = FakeLoop({"api.sgroup.qq.com": [False], "api.bot.qq.com": [True]})

    for _ in range(3):
        asyncio.run(mod.warm_once(loop))

    warns = _events(caplog, "official_dns_keepwarm_fail")
    assert len(warns) == 1, "阈值前不应有 WARN，达到阈值才打一条"
    assert warns[0].levelno == logging.WARNING
    # 事件是 jlog 出来的 dict，日志正文是它的 repr —— 按 dict 形态断言
    assert "'streak': 3" in warns[0].getMessage()
    assert mod._fail_streak["api.sgroup.qq.com"] == 3


def test_recovery_logged_and_streak_reset(mod, caplog):
    """故障恢复 → 打 recovered(after=N) 且计数归零，避免下一轮重复报恢复。"""
    caplog.set_level(logging.DEBUG, logger=mod.log.name)
    # 注意：每次失败会在单轮内重试（吃满 1+_COLD_RETRY 条计划，当前 = 3），
    # 所以「连续 3 轮失败」需要 9 条 False，之后成功一次才触发 recovered
    per_run = 1 + mod._COLD_RETRY
    loop = FakeLoop({"api.sgroup.qq.com": [False] * (per_run * 3) + [True],
                     "api.bot.qq.com": [True]})

    for _ in range(4):
        asyncio.run(mod.warm_once(loop))

    rec = _events(caplog, "official_dns_keepwarm_recovered")
    assert len(rec) == 1
    assert "'after': 3" in rec[0].getMessage()
    assert mod._fail_streak["api.sgroup.qq.com"] == 0

    # 再成功一轮不应再打 recovered（否则每 45s 刷一条恢复，同样糊屏）
    caplog.clear()
    asyncio.run(mod.warm_once(loop))
    assert not _events(caplog, "official_dns_keepwarm_recovered")


def test_retry_count_and_delay_contract():
    """重试次数/等待/阈值都由常量与环境变量控制，且不引入 TCP 建连。

    这里必须用**未被 fixture 改过**的模块实例（fixture 会把 _RETRY_DELAY 置 0 提速）。
    """
    fresh = _load()
    assert fresh._COLD_RETRY >= 1, "至少要有一次重试，否则单发丢包直接算失败"
    assert fresh._RETRY_DELAY > 0
    assert fresh._RETRY_BACKOFF >= 1, "退避倍数不得小于 1（否则越重试越快，等于没退避）"
    assert fresh._warn_after() == 3
    src = MOD.read_text(encoding="utf-8")
    # 硬契约：保活只解析、不建连（守门脚本也查这条）
    assert ".connect(" not in src and "create_connection" not in src
