# qq_bridge_official 长期红线（精简版）
> 细节四处：功能索引 `FEATURES.md`｜游戏侧红线 `MEMORY_REDLINES.md`｜运维 13 章 `docs/生产环境说明_手机服务器_2026-11-21.md`｜当日日志 `YYYY-MM-DD.md`。改模块前先查对应文件。

## A. 手机服务器（小米6/sagit，唯一生产环境）
- 红线原话：「就在这个手机上部署纯linux…别再让我选…别再让我装这个装那个…一次弄好」⇒ 只此机、纯 Linux 直跑；不给换机选择题、不装 apk/买硬件；障碍自查，仅物理不可逆操作时找用户。
- 分区：boot=sde40、system=sde43(5G)、userdata=sda17(112.1G,LABEL=data)。`/` 是 loop0p2 挂 sde43 仅 4.6G ⇒ sda17 已启用：fstab `UUID=cb80bfe3-... /mnt/data17 ext4 defaults,nofail 0 2` + `rc-update add localmount boot`（pmOS 默认未启用，须 boot 早于 default 的 qq-*）。脚本 `deploy/phone/data17-mount.sh`。WiFi `FourSeasons_Plus_XA` 仅 5GHz ⇒ `802-11-wireless.band` 留空(auto)。
- 🚨 qq-login 必须以 pmos 起 QQ（`deploy/phone/qq-login.init`）：root 跑会 ① `$HOME=/root` 无登录态秒退 ② snowluma-native(pmos) ptrace 读不到 root 的 `/proc/<pid>/environ` → `EACCES COMPONENT_LOAD_FAILED` → 个人 bot 掉线。改法 `setsid su -s /bin/sh pmos -c "exec env ... qq"`，日志重定向留 su 外层。
- 🚨 QQ 冷启动到「消息通道可用」要 4~6 分钟（进程 12~40s 就起）。期间 `awaiting readiness`/`unavailable status=-1` 正常，**别重启 QQ**。hotUpdate 956.6M 包，`deploy/phone/qq-clear-update.sh` 删 zip 省 566M 不触发重下。
- 🚨 不能迁/杀：`debian-root` 1.3G 是 QQ 程序目录；`.config/QQ`（已迁 `/mnt/data17/pmos-store/QQ-config`）+ `snowluma-native` 绑登录态，动它们要重新扫码。`qq-login` status=stopped ≠ QQ 死了；`snowluma-native` init 原话「绝不重启/杀 QQ」。
- 产物 `D:/AI/tools/pmdocker/output/`：`boot.img e2b6eb87`、`boot-rndis.img c4f6ae59`（usb0=172.16.42.1/16 SSH 救急口）、`pmos-xiaomi-sagit.zip d7caba3c`。pmOS v26.06=Alpine+OpenRC+6.0.0。
- 网络：WiFi 静态 `192.168.0.50/24`(gw .1,DNS 223.5.5.5)+`cloned-mac-address=02:53:41:47:49:54`（不固定则随机 MAC 被当新设备）；USB RNDIS `172.16.42.1`(电脑 .2)。sudo=123456。无 RTC 回 1970 ⇒ `/etc/local.d/50-wifi.start` 拉网+校时（不校时 TLS 全红）。
- ✅ A-MSDU 停摆根治：ath10k 补丁编进 `ath10k_core.ko.xz`(md5 913e7eb3c007b9fd613a2dfa75f3eba0)开机加载；断连解药 `nmcli connection up`(8~12s)，**不是** rebind/重启/reapply。
- 🚨 vdev hang（长跑约 7.5h）：**绝不能 rmmod/modprobe「温和重置」**→ `msa info req rejected: 90`→ wlan0 消失；一旦 msa rejected 唯一解=USB SSH→`sudo reboot`。**别把 rebind 写回看门狗/开机脚本**。
- 看门狗 `/etc/init.d/wifi-watchdogd`(default,10s/轮,开机 sleep90s)：网关 2 轮不通→`nmcli connection up`；仅 wlan0 消失才 reboot(≥8 轮+无 usb0+30min 限一次)。
- 🚨 重启后 `online:false`/`bots:[]` 且仅一次 `Failed to get gateway info` = 适配器一命不续，真因「DNS 热≠射频醒」。**别反复 restart 赌运气**——先 `nc -z -w5 api.sgroup.qq.com 443`，通了再 restart 一次。`qq-bridge.init` 三守卫（路由/三子域逐个解析/真实 TCP443）。gateway 走 `api.sgroup.qq.com`，只验 `bots.qq.com` 兜不住。
- 🚨 纯文字+按钮回复慢=DNS 冷解析（getaddrinfo 冷 2.5~5s），**不是 httpx timeout**。已修 `channel/dns_keepwarm.py`(45s,开关 `OFFICIAL_DNS_KEEPWARM`)+`qq_interaction.py` ACK 后台 `_schedule_ack`。守门 `tools/check_official_slow_reply_fix_20261127.py`17/17。发送侧重试别动。
- 🚨 `official_dns_keepwarm_fail` 不是故障：`[Errno -3]`=EAI_AGAIN 瞬时丢包（约 12.8% 解析撞上），无业务影响。已改单轮退避两次(0.4→1.2s)、连续 3 轮才 WARN、偶发降 `keepwarm_miss`(INFO)、恢复补 `keepwarm_recovered`。8097 按级别取数，降 INFO 即清屏。**别重启/关保活**。
- 装包：`apk` 不可用→全走 `~/venv`；轮子必须 musllinux(`--platform musllinux_1_2_aarch64 --abi cp314 --abi abi3 --abi none`)→scp→`pip install --no-index --find-links`。
- 手机无 `rsync/curl/sqlite3/ss`；`ps` 不支持 `-p/lstart`（用 `-o pid,etime,args`）；`rc-status` 别加 sudo。日志面板 `http://192.168.0.50:8091`。
- 硬件：满电鼓包→限充 80-85%/拆电池；摘壳散热；数据外部备份+外部存活监控。
- 🚨 电量/充电取不到是内核问题，别从前端找：`/sys/class/power_supply/` 空；`qcom-fg … Couldn't read CHG base address from dt`→`probe -22`；唯一电信号 `/sys/class/udc/a800000.usb/state=configured`（只证线在位枚举，**不等于充电中**）。`server/phone_status.py` 注释须纯 ASCII（走 ssh stdin，非 ASCII SyntaxError；`test_remote_script_is_ascii_only` 拦）。

## B. 手机端生产部署
- 代码 `/home/pmos/qq_bridge`，venv `/home/pmos/venv`。开机自启 `networkmanager sshd nftables syslog crond logview qq-bridge qq-doupo-agent qq-snowluma snowluma-native qq-login`。
- qq-bridge 8081(Bot 1906371548) `command_background=yes`+pidfile；qq-doupo-agent 8765 本机 `DOUPO_AGENT_URL=http://127.0.0.1:8765`。
- 🚨 裸机必写 `.env`：`DOUPO_DATA_PATH`/`XIUXIAN_DATA_PATH`/`QQ_BRIDGE_CACHE_DIR`（曾致老玩家重新入道）。库路径=`Path(DATA_PATH).with_suffix('.sqlite')`。生产 `select count(*) from players`≥4。
- 🚨 部署后必跑 `python tools/phone_deploy.py drift`（verify 只看 `.deployed` 会漏推）。drift=本地 `src/**/*.py` md5 vs 手机全量；`tools/` 不上手机正常。
- 🚨 push 自带 restart 撞常驻 `qq-service-watchdogd` 全停全启→crashed+15min 冷却。用 `push ... --no-restart` 落位→手动 `sudo sh /usr/local/bin/qq-service-restart-all`。手机有 test_*.py，改测试也要 push。
- 两机器人：个人 `/home/pmos/qq_bridge_snowluma`(venv `.venv`)；官方 `/home/pmos/qq_bridge`(venv `/home/pmos/venv`)。共用登录态 `/mnt/data17/pmos-store/QQ-config`。都在根分区（仅 1.2G），大数据放 `/mnt/data17`。

## C. 斗破代码结构与 200KB 闸
- 🚨 单文件 >204800B 被 `.githooks/lib/gate.sh` 拦（存量棘轮只对 HEAD 已超标放宽）。`core.py` 204725B（剩 75B）、`commands.py` 202711B（剩 2KB）、`config.py` 贴线、`skill_book_data.py` ~180KB ⇒ **新逻辑必须开新文件**。
- 新逻辑落点范例：`skill_view.py`（斗技查看唯一口径）、`skill_book_data.py`（斗技书数据）。
- 🚨 `commands.py` **不能 import card**（card 已 `from . import commands`，循环导入）。要出图走 `card.py` 主动调用。
- 斗技数值真源：`skills.skill_mult(entry, lv) = entry["dmg"]*(1+0.2*(lv-1))`，被 `core.damage_schedule` 调用=战斗取招真源；卡面再乘暴击期望 `1+crit/100*0.5`，未计目标防御。`core.SKILL_MAX_BY_RANK={"黄":5,"玄":6,"地":7,"天":8}`；`core.skill_up_cost` 按 `SKILL_COST_MUL_BY_RANK` 缩放。`p["skills"]` 缺省 1 ⇒ **游戏没有 Lv0**，「0级到满级」数值上就是 Lv1→满级。
- ⚠️ `commands.cmd_skill_info` 旧算法用 `hit["dmg"]`（倍率 1.3）而 `config.SKILL_BY_NAME` 有 `dmg_mult`(1.5)，两套数会打架 ⇒ 统一走 `skill_view.dmg_at`。

## D. 主项目路由层（11-29 拆分，改前必读）
- `server/routers.py` 从 470KB 拆 5 模块，现 2KB 门面：`routers_core.py`(facade+**唯一 `api` 对象**+helper)/`routers_qq.py`/`routers_t2i.py`/`routers_projects.py`/`routers_misc.py`。
- 🚨 `api` 只在 core 一次；**绝不新建 APIRouter 再 include**——老端点靠「先 del `api.routes` 旧实现、再同装饰器重注册」覆盖，include 会让旧实现复活双注册。
- 🚨 del 循环与重注册**必须同模块相邻**；路径可能是常量名(`@api.post(_T2I_GEN_PATH)`)；`_creative_extras.register(api)` 批量块按注释钉同族模块。拆错症状=端点消失（`POST /api/v1/projects` 丢过一次）。
- 不变量：路由集合一致+同路径首段分组后组内注册顺序一致（防通配抢先）。`routers_projects.py` 163.8KB 贴闸门。
- ⚠️ 拆分留下失效 import：`test_qq_bridge_service_safety.py` 原 `from routers import _run_ps1`（已修）。值得全仓扫 `from routers import`。

## E. 主项目看板（8099 `/qq-bridge`；官方独立页 `/qq-official`）
- 链路：Vue `src/`→`npm run build`→`frontend/dist`→`web_app.py`(8099 标准库 HTTP，静态+反代 `/api/v1`)→`server/main.py`(7788 FastAPI)。端点真源 `src/qqEndpoint.js`；服务清单真源 `server/routers_qq.py::_QQ_PHONE_SERVICES`。
- 🚨 后端用**受管后台任务**启动（Bash run_in_background）；`Start-Process`/`nohup` 继承 job object→subprocess rc=5 stderr 空。重启：`taskkill //F` 子树→`cd server && ./.venv/Scripts/python.exe main.py > /d/AI/logs/manju_backend.log 2>&1`→日志出现 `[ROUTE-AUDIT] OK: all 13 critical routes`。重启前确认 ComfyUI `:8188/queue` 空。uvicorn 无 --reload，改 `server/*.py` 必须重启。
- 服务卡「物理位置」路径由 `_QQ_PHONE_SERVICES[].paths` 下发，前端只渲染。接口 `{code,data}` 包装，取值走 `data.services`。sudo 口令只走 stdin(`sudo -S -p ''`)，绝不进 argv/日志/回复。
- 🚨 改 `server/phone_status.py` 只重启 7788 没用：`web_app.py` 自己处理 `/api/phone/status`，**必须重启 8099**，cwd=`D:/AI/manju_agent`。
- 🚨 官方页状态栏字段口径见 `server/phone_status.py`+`QQOfficialConsole.vue`；`电—` tooltip 引后端 `battery_reason` 码，文案不写死前端。守门 `tests/unit/test_phone_status.py`+变异反证 `tools/probe_phone_status_charging_20261130.py`4/4。
- 🚨 状态栏 10 项固定宽度槽位：`.sb-i{flex:0 0 auto;overflow:hidden;white-space:nowrap}`+`.w-ip/rate/bat/chg/time/tz/temp/cpu/mem/up` 各 px（电量·供电两状态两套，按 11.5px 实测，不随 `--app-font-size`）。整条 854px；加项配槽位；顶栏变宽会挤它。守门 `test_qq_official_statusbar.py`4。
- 🚨 官方页三段控件「控制台/SSH 控制端/WiFi 管理」(`.cb-tabs`)。SSH 页 `PhoneSshConsole.vue`→`POST /api/phone/ssh`→`phone_ops.ssh_console()`（多行/cwd 保持/sudo 喂口令）。**没做进 iframe 内置侧边栏**（第三方混淆 SPA；外加竖栏会和自带 64px 栏并成两条）。来源门禁默认只许 loopback，局域网需 `.env::PHONE_SSH_ALLOW_LAN=1`。守门 `test_phone_ssh_console.py`20。
- 🚨 WiFi 页签：断网时 WiFi IP 不通，走 USB RNDIS `172.16.42.1`。`phone_ops` 有 `HOST_WIFI/HOST_USB`+`_resolve_host(auto)`（先短探 WiFi 3s 不通退 USB）；只认语义 `usb/rndis|wifi/wlan`，**裸 IP/任意串归 auto**。`wifi_connect` **必须 sudo**，sudo 口令+WiFi 密码 stdin 两行，不进 argv/审计/返回；连接名白名单+shlex。🚨 扫描须 `sudo nmcli ... --rescan yes`（默认读缓存常剩 1 个），rescan 5~8s ⇒ `_scan_wifi_networks` TTL 25s 缓存（>前端 15s 轮询）、按 host 隔离、过滤空 SSID 去重。端点 `POST /api/phone/wifi`(status|connect，透传 force_scan)。守门 `test_phone_wifi_console.py`23+E2E `tests/verify_wifi_console.mjs`22。🚨 密码框必须在列表**顶部**+`scrollTop=0`+`focus()`。
- 🚨 WiFi 页交互重做=「连接指挥中心」（commit `3250ced`）：状态条+搜索/排序(当前恒置顶)+右侧一键重连+折叠救急指引。**别退回同权重白卡平铺**。E2E 钩子 fragile：`已连接` 按钮 textContent 必须恰好无空白（`/^已连接$/`）、`.wf-pw-ssid` 别改名。
- 🚨 WiFi 页视觉=Windows 11 / Fluent（commit `ec4b614`）：**别再用 Material 大紫渐变/四色图标块**。令牌 `--w-accent`(亮 #0067c0/暗 #4cc2ff)、`--w-radius-card:8px`/`--w-radius-ctl:4px`、`--w-ease` 弹簧；Segoe UI Variable 字阶+面包屑；Mica 淡蓝洗+Win11 Toggle；Segmented/InfoBar/Expander。视觉大改仍 22/22 PASS。

## F. 斗破玩家可见反馈口径（细节见 MEMORY_REDLINES.md / FEATURES.md）
- 连服丹只给合计值：`commands.py::_pill_total_line` 从存档前后差算一行输出；一次性事件才回退最后一枚且压平单行。禁 `receipts[]` 逐枚编号。守门 `test_three_player_visible_fixes_20261128.py`8/8。
- 「我的斗技」卡顶焚血散持有量，每行 chip 走 `core.skill_up_cost/skill_max` 真源（满级「已满」）；自动爬塔结算列「层数奖励」+「宝箱开出」名称×数量。
- 周副本一条口令连打 7 层：`commands.py::cmd_weekly` 单调用循环 1~7 层，每层重派生 rng+傀儡，失败清暂存+力竭扣血、通关一次性 commit。守门 `test_doupo_weekly.py`。
- canonical 口令「纳戒」不是「背包」：菜单/按钮/CARD_SELF/_PLAN/REPLY_CARD_KEY/卡面/回执全「纳戒」；`背包/包裹/行囊` 仅手打别名，禁进 ALL_BUTTON_CMDS。守门 `test_doupo_buttons.py`。
- 材料图标：125 种材料 1:1 有图（`doupo_item_icons/` 共 241 张），`card.py` 五类详情卡全带 `image`；守门 `test_doupo_item_icons.py`（含「去掉 image 后不得仍画 icon 盒」反证）。

## G. 个人机器人 qq_bridge_snowluma（8082，独立仓库 JiQiRenBot）
- 纯私聊最高声明第6条：入站 `bot.py::_block_group_messages` matcher 前丢弃，出站 `group_switch.install_outbound_guard()` 挂 `Bot.call_api`，白名单空 fail-closed。口径 `GROUP_ENABLED=false`+`GROUP_WHITELIST=` 空。
- 11-30 只读例外（6.1）：纯私聊下只捡群表情包入库。`bot.py::_harvest_group_stickers` 注册在 `_block_group_messages` **之前**，只 `ensure_future` 不抛不吞；开关 `STICKER_GROUP_HARVEST`(默认 true)。守门 `scripts/verify_group_gate.py`16。
- 🚨 `bot.py` 读 `Config` 用 `sys.modules.get(...)`，**绝不能 import**（load_plugins 前 import 插件包→启动失败）。
- 🚨 改前先 `md5sum` 比 HEAD 与线上：`bot.py`/`config.py` 线上曾各多一块 `auto_push`，拿 HEAD 基线会静默删线上功能。CRLF 为主夹少量 LF，按行插入沿用锚点行行尾。
- 🚨 新增手机端监听端口必须写 `/etc/nftables.d/NN_xxx.nft`（input policy drop，白名单仅 22/8081/8090/8091/6081/53）。加 8082 没放行→页面连不上。修法 `nft -f ...`（追加）；**禁用** `rc-service nftables reload`。
- 表情包面：`sticker_api.py` 5 路由 8082 `/api/qq/stickers*`，前端 `StickerManager.vue` 由 8099「🖼 表情包」拉起。`stickers.py` 只读写单例 `sticker_lib`。md5 只当索引键查表，不拼路径。

## H. 本机推送（详见用户级记忆）
- 🚨 `github.com` 常整段不可达（curl 000/push 502）但 `api.github.com` 200 ⇒ 走 Git Data API：blobs→trees(`base_tree`=远端 tree)→commits(parent=远端 HEAD)→PATCH refs。令牌 `git credential fill`（不打印）。**复核口径=API tree sha == 本地 `HEAD^{tree}`**；**别 reset --hard**。
- 大改动（100+ blob）用 `tmp/github_api_push_parallel.py` 8 路并发，串行会超时；422 多是远程 HEAD 已变，重跑即过。先去 `git push`（保同 SHA），失败走 API。
