#!/bin/sh
# 2026-11-29 把 QQ 的数据目录（登录态 + 缓存 + 资源包，413M 且持续增长）迁到 112G 数据盘。
# 为什么必须迁：根 / 只有 4.6G（loop 挂在 5G 的 sde43 上），QQ 一启动就写 Cache/global，
# 把根分区顶到 90%，随后 QQ 自身 hotUpdate 报 ENOSPC 卡在 "awaiting readiness"，
# SnowLuma 注入不到登录态 → 个人机器人 1564106943 掉线。
# 原路径改成符号链接，路径对 QQ 完全透明，登录态字节不变，不需要重新扫码。
set -e

SRC="/home/pmos/.config/QQ"
DST="/mnt/data17/pmos-store/QQ-config"

if [ -L "$SRC" ]; then
    echo "SKIP_ALREADY_LINK -> $(readlink "$SRC")"
    exit 0
fi
if [ ! -d "$SRC" ]; then
    echo "ABORT_SRC_MISSING"
    exit 1
fi
if [ -e "$DST" ]; then
    echo "ABORT_DST_EXISTS $DST"
    exit 1
fi

echo "=== 1) 停 QQ（保留 Xvfb）==="
rc-service qq-login stop 2>&1 | tail -3 || true

# 等 QQ 主进程真正退出（否则文件还在写）
i=0
while [ $i -lt 20 ]; do
    if ! pgrep -x qq >/dev/null 2>&1; then break; fi
    sleep 1
    i=$((i + 1))
done
if pgrep -x qq >/dev/null 2>&1; then
    echo "FORCE_KILL_QQ"
    for p in $(pgrep -x qq); do kill -9 "$p" 2>/dev/null || true; done
    sleep 2
fi

echo "=== 2) 迁移数据目录 ==="
SIZE=$(du -sh "$SRC" 2>/dev/null | cut -f1)
mv "$SRC" "$DST"
ln -s "$DST" "$SRC"
echo "MOVED $SIZE -> $DST"

echo "=== 3) 起 QQ ==="
rc-service qq-login start 2>&1 | tail -6

echo "--- 结果 ---"
df -h / /mnt/data17 | tail -2
ls -ld "$SRC"
