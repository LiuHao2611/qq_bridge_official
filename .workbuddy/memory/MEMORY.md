# qq_bridge_official 长期红线（精简版）
> 细节三处：功能索引 `FEATURES.md`｜游戏侧红线 `MEMORY_REDLINES.md`｜运维 13 章 `docs/生产环境说明_手机服务器_2026-11-21.md`｜当日日志 `YYYY-MM-DD.md`。改任何模块前先查对应文件。

## A. 手机服务器（小米6/sagit，唯一生产环境）
- 红线原话：「就在这个手机上部署纯linux…别再让我选其他的东西…别再让我装这个装那个…直接给我一次弄好」⇒ 只此机、真·纯 Linux 直跑（非 Android/Termux）；不给换机/LineageOS 选择题、不让装 apk/买硬件；障碍自查，仅物理不可逆操作时找用户。
- 分区：boot=sde40、system=sde43(5G)、userdata=sda17(112.1G，LABEL=data)。根 `/` 是 loop0p2 挂 sde43 只有 4.6G ⇒ **2026-11-29 起 sda17 已正式启用**：fstab `UUID=cb80bfe3-... /mnt/data17 ext4 defaults,nofail 0 2` + `rc-update add localmount boot`（pmOS 默认没启用 localmount，不加它 fstab 等于摆设；放 boot 阶段才早于 default 的 qq-*）。脚本 `deploy/phone/data17-mount.sh`。现根分区 72%（1.2G 可用），数据盘 105G 可用。WiFi `FourSeasons_Plus_XA` 仅 5GHz ⇒ `802-11-wireless.band` 必须留空(auto)，钉 bg 永连不上。
- 🚨 **qq-login 必须以 pmos 身份启动 QQ**（`deploy/phone/qq-login.init`）：root 跑 QQ 会 ① `$HOME=/root` 里没有登录态 → QQ 秒退（qq.log 只剩 `not mini app.`）② snowluma-native（pmos）ptrace 注入 root 进程读不到 `/proc/<pid>/environ` → `EACCES ... COMPONENT_LOAD_FAILED` → 个人 bot 掉线。改法 `setsid su -s /bin/sh pmos -c "exec env DISPLAY/LD_LIBRARY_PATH ... qq"`，日志重定向留 su 外层。
- 🚨 **QQ 冷启动到「消息通道可用」要 4~6 分钟**（进程 12~40s 就起，别混）。这期间 snowluma 打 `awaiting readiness` / `private-message reporting unavailable status=-1` 是**正常等待，别重启 QQ**（打断握手白等一轮）。hotUpdate 会下 956.6M 包（`deploy/phone/qq-clear-update.sh` 删 zip 省 566M 不触发重下）。
- 🚨 **不能迁/不能杀的**：`debian-root` 1.3G 是 QQ 程序目录；`debian-root` + `.config/QQ`（已迁 `/mnt/data17/pmos-store/QQ-config`）+ `snowluma-native` 全绑 QQ 登录态，动它们就要重新扫码。`qq-login` 服务 status 显示 stopped ≠ QQ 死了（QQ 由 ptrace 注入方接管继续跑），`snowluma-native` init 第 6-8 行原话「绝不重启/杀 QQ」。
- 产物 `D:/AI/tools/pmdocker/output/`：`boot.img e2b6eb87`、`boot-rndis.img c4f6ae59`（唯一 usb0=172.16.42.1/16，SSH 救急入口）、`pmos-xiaomi-sagit.zip d7caba3c`。pmOS v26.06=Alpine+OpenRC+6.0.0。
- 网络：WiFi 静态 `192.168.0.50/24`(gw .1,DNS 223.5.5.5)+`cloned-mac-address=02:53:41:47:49:54`（不固定则开机随机 MAC 被路由当新设备）；USB RNDIS `172.16.42.1`(电脑侧 .2)。sudo=123456。无 RTC 开机回 1970 ⇒ `/etc/local.d/50-wifi.start` 拉网+校时（不校时 TLS 全红）。
- ✅ A-MSDU 停摆根治：ath10k 分片补丁编进 `ath10k_core.ko.xz`(md5 913e7eb3c007b9fd613a2dfa75f3eba0)开机自动加载；断连解药=`nmcli connection up`(8~12s)，**不是** rebind/重启/reapply。日常不插 USB。
- 🚨 vdev hang（长跑约 7.5h）：**绝不能先 rmmod/modprobe「温和重置」**→ 触发 `msa info req rejected: 90`→ wlan0 整段消失；一旦 msa rejected 唯一解=USB SSH→`sudo reboot`。**任何情况下别把 rebind 写回看门狗/开机脚本**（v1 看门狗是元凶）。
- 现行看门狗 `/etc/init.d/wifi-watchdogd`(default,10s/轮,开机 sleep90s)：网关 2 轮不通→`nmcli connection up`；仅 wlan0 消失才 reboot(≥8 轮+无 usb0+30min 限一次)。旧 crontab 已删。
- 🚨 重启后 `online:false`/`bots:[]` 且仅一次 `Failed to get gateway info` = 适配器一命不续，真因「DNS 热≠射频醒」。**别反复 restart 赌运气**——先 `nc -z -w5 api.sgroup.qq.com 443`，通了再 restart 一次。`qq-bridge.init` 三守卫（路由/三子域逐个可解析/真实 TCP443），脚本入库 `deploy/phone/qq-bridge.init`（改它要同步）。gateway 走 `api.sgroup.qq.com`，只验 `bots.qq.com` 兜不住。
- 🚨「纯文字+按钮回复慢」根因=DNS 冷解析，**不是 httpx timeout**（11-27 定案，getaddrinfo 冷 2.5~5s）。已修 `channel/dns_keepwarm.py`(45s，开关 `OFFICIAL_DNS_KEEPWARM`)+`qq_interaction.py` ACK 后台 `_schedule_ack`。守门 `tools/check_official_slow_reply_fix_20261127.py`(17/17)。发送侧重试策略别动（`_is_connect_phase_error` 已覆盖 gaierror/ConnectError，改次数有重复投递风险）。
- 🚨 **`official_dns_keepwarm_fail` 不是故障**（2026-11-30）：`[Errno -3]`=EAI_AGAIN 瞬时丢包，线上约 12.8% 的解析会撞上（dnsmasq 带 `--clear-on-reload`，链路一抖清缓存重查时丢一包），同期 `official_send_connect_retry` 仅 29 次 ⇒ 业务无影响。已改为单轮退避重试两次（0.4→1.2s）、**连续 3 轮**才升 WARN、偶发降 `keepwarm_miss`(INFO)、恢复补 `keepwarm_recovered`。8097 控制台「最近告警」按日志级别取数，降级到 INFO 即自动清屏。**别把它当故障去重启/关保活**；关掉会退回回复慢 5s。
- 装包铁律：`apk` 不可用→全走 `~/venv`；轮子必须 **musllinux**(`--platform musllinux_1_2_aarch64 --abi cp314 --abi abi3 --abi none`，abi3 必带)→scp→`pip install --no-index --find-links`。
- 手机无 `rsync/curl/sqlite3/ss`；`ps` 不支持 `-p/lstart`(用 `-o pid,etime,args`，且 >1h 的 etime 形如 `4h16` 不可解析)；`rc-status` 别加 sudo。日志面板 `http://192.168.0.50:8091`(自研 logview)。
- 硬件：长期满电鼓包→限充 80-85%/拆电池；摘壳散热；数据外部备份+外部存活监控。

## B. 手机端生产部署
- 代码 `/home/pmos/qq_bridge`，venv `/home/pmos/venv`。开机自启 `networkmanager sshd nftables syslog crond logview qq-bridge qq-doupo-agent qq-snowluma snowluma-native qq-login`。
- qq-bridge 8081(Bot 1906371548)，`command_background=yes`+pidfile 必填；qq-doupo-agent 8765 本机，`DOUPO_AGENT_URL=http://127.0.0.1:8765`。
- 🚨 裸机必写 `.env`：`DOUPO_DATA_PATH=.../data/doupo/doupo.json`、`XIUXIAN_DATA_PATH`、`QQ_BRIDGE_CACHE_DIR`（曾致老玩家被要求重新入道）。库路径由 `Path(DATA_PATH).with_suffix('.sqlite')` 推导，**别另开 DB_PATH**。生产 `select count(*) from players`≥4 行。
- 🚨 部署后必跑 `python tools/phone_deploy.py drift`（verify 只看 `.deployed` 清单会漏推，11-23 周本事故）。drift=本地 `src/**/*.py` md5 vs 手机全量；`tools/` 不上手机属正常差异。
- 🚨 部署撞车：`push` 自带 restart 会撞常驻 `qq-service-watchdogd` 全停全启→crashed+15min 冷却。用 `push ... --no-restart` 落位再手动 `sudo sh /usr/local/bin/qq-service-restart-all`；已 crashed 直接全停全启。手机有 test_*.py，改测试也要 push 否则 drift 不过。

## C. 主项目路由层结构（2026-11-29 拆分，改它之前必读）
- `server/routers.py` 从 470KB 单文件拆成 5 个模块，现在是 2KB 聚合门面：`routers_core.py`（facade + **唯一的 `api` 对象** + 共享 helper）/ `routers_qq.py` / `routers_t2i.py` / `routers_projects.py` / `routers_misc.py`。
- 🚨 `api` 只在 core 存在一次；**绝不新建 APIRouter 再 include**——老端点靠「先 `del api.routes` 里的旧实现、再用相同装饰器重注册」覆盖，include 会让旧实现复活变双注册。
- 🚨 「del 旧路由的 for 循环」与它下面那条重注册**必须同模块且相邻**；装饰器路径可能是常量名（`@api.post(_T2I_GEN_PATH)`）；`_creative_extras.register(api)` 这类批量注册块按注释标记钉在同族模块。拆错的症状是端点直接消失（`POST /api/v1/projects` 丢过一次）。
- 验证不变量：路由集合一致 + **同路径首段分组后组内注册顺序一致**（防通配抢先匹配）。
- `routers_projects.py` 163.8KB 已贴 200KB 闸门，再加端点前先拆。pre-commit 闸门：单文件 >204800B 直接拦（存量棘轮只对 HEAD 里已超标文件放宽）。

## D. 主项目看板（8099 `/qq-bridge`，用户「核心机器人操作页面」）
- 2026-11-29 起该页**只服务个人机器人**：4 张服务卡（QQ 登录页 6081 / SnowLuma 协议端 5099 / 个人机器人 8082 / 日志面板 8091），官方机器人（8081 / 8765）的对话/配置/任务中心/Warframe 全部搬走，页面不再请求 8081。官方有独立页面。
- 链路：Vue `src/` → `npm run build` → `frontend/dist` → `web_app.py`(8099 标准库 HTTP，托管静态+反代 `/api/v1`) → `server/main.py`(7788 FastAPI)。端点唯一真源 `src/qqEndpoint.js`；服务清单唯一真源 `server/routers_qq.py::_QQ_PHONE_SERVICES`。
- 🚨 后端必须用**受管后台任务**启动（Bash `run_in_background`）：由工具链 `Start-Process`/`nohup` 拉起会继承 Windows job object 限制，所有 subprocess 返回 rc=5 且 stderr 全空（曾误判为 ssh/PATH 问题）。重启流程：`taskkill //F` 子树（子先父后）→ `cd server && ./.venv/Scripts/python.exe main.py > /d/AI/logs/manju_backend.log 2>&1` → 日志出现 `[ROUTE-AUDIT] OK: all 13 critical routes` 即就绪；重启前先确认 ComfyUI `:8188/queue` 为空（会打断在途生图）。`uvicorn` **无 --reload**，改 `server/*.py` 必须重启。
- 服务卡「物理位置」弹窗（2026-11-30）：每条服务在手机上的绝对路径由 `server/routers_qq.py::_QQ_PHONE_SERVICES[].paths` 下发，前端只渲染不拼接 —— 挪目录只改那一张表。接口返回体有 `{code,data}` 包装，取值走 `data.services`。
- sudo 口令只走 stdin（`sudo -S -p ''`），绝不进 argv/日志/回复正文。`.env` 里 `QQ_PHONE_HOST/USER/SUDO_PASSWORD`。

## E. 斗破玩家可见反馈口径
- **连服丹只给合计值**（2026-11-29 用户纠正「别搞那么多，展示合计值就够了」）：`commands.py::_pill_total_line` 从存档前后差算 hp/mp/exp/luck/PCT_BONUS/五维/ascend，一行输出；破境/兽火/丹纹等一次性事件才回退最后一枚且压平单行。禁 `receipts[]` 逐枚编号列表。真回包 `💊 连服【气修丹】3 枚，斗气 +4200（4200/17400）`。守门 `tests/test_three_player_visible_fixes_20261128.py` 8/8（M4 逐枚编号回潮红 2）。
- 「我的斗技」卡顶显示焚血散持有量，每行 chip 走 `core.skill_up_cost/core.skill_max` 真源（满级「已满」）；自动爬塔结算同时列「层数奖励」+「宝箱开出」具体名称×数量。
- **周副本一条口令自动连打 7 层**（2026-11-29 用户「改成自动挑战，口令和展示都不变，只调后台」）：`commands.py::cmd_weekly` 单调用内循环 1~7 层直到通关/失败，每层重新派生 rng+傀儡（战损跨层生效），文案逐字沿用、只去掉「发周副本挑战第 N 层」提示；失败仍清暂存+力竭扣血、通关仍一次性 commit。禁退回单层手打。守门 `tests/test_doupo_weekly.py::test_command_auto_clears_all_seven_floors_in_one_call`。
- **canonical 口令是「纳戒」不是「背包」**（2026-11-29 用户「背包改成纳戒，包括所有按钮也要改」）：菜单 MENU_GROUPS / 按钮 cmd+label / CARD_SELF / _PLAN / REPLY_CARD_KEY / 卡面标题 / 全部玩家回执一律「纳戒」；`背包/包裹/行囊` 只作手打输入别名（matcher+REPLY_ALIAS+CARD_ALIASES），**禁再进按钮全集 ALL_BUTTON_CMDS**（零双份口令）。守门 `tests/test_doupo_buttons.py::test_bag_renamed_to_najie_canonical_with_legacy_aliases`。

## F. 个人机器人 qq_bridge_snowluma（8082，独立仓库 JiQiRenBot）
- 纯私聊是最高声明第 6 条：入站 `bot.py::_block_group_messages` 在 matcher 前丢弃，出站 `group_switch.install_outbound_guard()` 挂 `Bot.call_api`，白名单空即 fail-closed。开关唯一口径 `GROUP_ENABLED=false` + `GROUP_WHITELIST=` 空。
- 2026-11-30 用户授权只读例外（第 6.1 条）：纯私聊下**只捡群表情包**入库。`bot.py::_harvest_group_stickers` 必须注册在 `_block_group_messages` **之前**，只 `ensure_future` 收集、不抛异常不吞事件；开关 `STICKER_GROUP_HARVEST`（默认 true）。守门 `scripts/verify_group_gate.py` 16 项。
- 🚨 `bot.py` 里读 `Config` 必须用 `sys.modules.get(...)`，**绝不能 import** —— 违反「load_plugins 前不得 import 插件包」会让进程启动即失败。
- 🚨 改这些文件和线上对齐前先 `md5sum` 比 HEAD 与线上：`bot.py`/`config.py` 线上曾各多一块 `auto_push`（11-29 主动推送总闸），拿 HEAD 当基线会静默删掉线上功能。且仓库文件 CRLF 为主夹少量 LF，整篇重写会让 git 记成整文件重写 → 按行插入、沿用锚点行行尾。
- 🚨 **新增任何手机端监听端口，必须同步写 `/etc/nftables.d/NN_xxx.nft`**：`input` 链 `policy drop`，白名单原只有 22/8081/8090/8091/6081/53。2026-11-30 加表情包接口时 8082 没放行，服务明明起了、页面却连不上（`Test-NetConnection` False，弹窗只显示「读不到表情库」）。修法＝新增文件后 `nft -f /etc/nftables.d/NN_xxx.nft`（table/chain 已存在时是**追加**规则）；**禁用** `rc-service nftables reload`（清空重载会打断现有连接）。
- 表情包管理面（2026-11-30）：`sticker_api.py` 5 个路由挂 8082 `/api/qq/stickers*`（清单/取图/上传裸字节/改情绪·备注/删除），前端 `StickerManager.vue` 由 8099 面板「🖼 表情包」按钮拉起。`stickers.py` 的管理方法**只读写模块级单例 `sticker_lib`**，否则选用逻辑拿着旧索引继续发已删的图。上传与自动收集共用同一套体积/尺寸校验，不另开口径。md5 只当索引键查表，绝不拼路径。
