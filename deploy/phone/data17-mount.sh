#!/bin/sh
# 2026-11-29 把手机 112G userdata 分区（/dev/sda17）做成持久化数据盘。
# 背景：根 / 是 loop0p2 挂在 5G 的 /dev/sde43 上，4.6G 用掉 97%；
#       而 sda17 112.1G（LABEL=data）从未被 pmOS 使用，只躺着 Android 空目录。
# 幂等：重复跑不会重复写 fstab。
set -e

UUID="cb80bfe3-6e79-46c3-9a19-5308f515a4ef"
MP="/mnt/data17"
FSTAB="/etc/fstab"

if grep -q "$UUID" "$FSTAB" 2>/dev/null; then
    echo "FSTAB_ALREADY_HAS_UUID"
else
    cp "$FSTAB" "${FSTAB}.bak-$(date +%Y%m%d%H%M%S)"
    cat >> "$FSTAB" <<EOF

# 2026-11-29 手机 112G userdata 分区（原 Android /data，已由 pmOS 接管做数据盘）
# 用途：归档大件 + 运行时目录迁移，缓解 4.6G loop 根分区（/dev/sde43）空间压力。
# nofail 必须保留：分区异常时不得阻塞开机。
UUID=$UUID  $MP  ext4  defaults,nofail  0 2
EOF
    echo "FSTAB_WRITTEN"
fi

mkdir -p "$MP"
if mountpoint -q "$MP"; then
    echo "ALREADY_MOUNTED"
else
    mount "$MP"
    echo "MOUNTED_NOW"
fi

# localmount 在 boot runlevel 跑 mount -a，保证 default 阶段的服务启动前已挂好
rc-update add localmount boot 2>&1 | tail -1

df -h "$MP" | tail -1
