#!/bin/sh
# 2026-11-29 QQ 卡在 hotUpdate READY 状态（下载完 956.6M 更新包后不完成登录握手，
# 导致 SnowLuma "awaiting readiness" 一直等、个人机器人掉线）。
# 处理：删掉冗余的 .zip 下载包（解压目录保留，让 QQ 认为包已就绪、不重复下载），
#       然后重启 QQ 让它要么应用更新、要么带着当前版本正常登录。
set -e

V="/mnt/data17/pmos-store/QQ-config/versions"

echo "=== 删除前 ==="
du -sh "$V"/* 2>/dev/null

# 只删 zip；解压目录 3.2.35-54395 保留
rm -f "$V"/*.zip "$V"/*.zip.zip
echo "已删除 zip 包"

echo "=== 重启 QQ ==="
rc-service qq-login stop 2>&1 | tail -2 || true
i=0
while [ $i -lt 20 ]; do
    pgrep -x qq >/dev/null 2>&1 || break
    sleep 1
    i=$((i + 1))
done
for p in $(pgrep -x qq 2>/dev/null); do kill -9 "$p" 2>/dev/null || true; done
sleep 2

rc-service qq-login start 2>&1 | tail -4

echo "=== 删除后 ==="
du -sh "$V" 2>/dev/null
df -h / | tail -1
