# qq_bridge_official 红线索引（精简）
> 细节四处：`AGENTS.md`(功能/交付纪律)｜`MEMORY_REDLINES.md`(游戏§0-28)｜`docs/生产环境说明_手机服务器_2026-11-21.md`(运维13章)｜当日日志 `YYYY-MM-DD.md`。改模块前先查对应文件。

## 最高声明
原 NapCat 机器人代码只读禁改；官方机器人是独立副本，禁在共享层加 channel 分支。凭据只写 `.env`，绝不进日志/文档/提交/回复。推送只推 `LiuHao2611/qq_bridge_official`（非只读 qq_bridge）。

## A. 生产=手机（小米6/sagit，唯一环境）
纯 Linux 直跑只此机，障碍自查、仅物理不可逆找用户。SSH `pmos@192.168.0.50`(sudo 123456)，断网走 USB `172.16.42.1`；日志面板 `:8091`。
- 🚨 QQ 必须以 pmos 起(`deploy/phone/qq-login.init`)；root 跑=无登录态+ptrace EACCES→个人 bot 掉线。冷启动 4~6min 才可用，期间别重启。禁迁/杀 `.config/QQ`/`debian-root`/`snowluma-native`。
- 🚨 WiFi ath10k 补丁已编内核；断连解药 `nmcli connection up`(非 rebind)。vdev hang(~7.5h)绝不 rmmod/modprobe，msa rejected 唯一解=USB SSH→reboot。重启后 `online:false`=射频未醒，先 `nc -z -w5 api.sgroup.qq.com 443` 通了再 restart 一次，别反复赌。回复慢=DNS 冷解析，保活别关。
- 装包走 musllinux 轮子→venv；无 rsync/curl/sqlite3/ss；ps 用 `-o pid,etime,args`。电量取不到是内核问题别查前端。硬件鼓包→限充 80-85%/拆电池/摘壳散热。

## B. 手机端部署
代码 `/home/pmos/qq_bridge`+venv `/home/pmos/venv`；个人 bot 在 `/home/pmos/qq_bridge_snowluma`(venv `.venv`)。🚨 裸机必写 `.env` 的 DOUPO/XIUXIAN_DATA_PATH+QQ_BRIDGE_CACHE_DIR(否则老玩家重入道)。🚨 部署后必跑 `phone_deploy.py drift`；push 用 `--no-restart`→手动 `qq-service-restart-all`(撞看门狗全停全启)。drift 只审 `src/**/*.py`，改 tests 也要 push。

## C. 200KB 闸
单文件 >204800B 被 `.githooks/lib/gate.sh` 拦；core/commands/config 贴线⇒新逻辑开新文件。`commands.py` 禁 import card(循环)。斗技真源 `skills.skill_mult=dmg*(1+0.2*(lv-1))`；无 Lv0。玩家可见细节见 MEMORY_REDLINES.md。

## D. 路由层(主项目)
`server/routers.py` 拆 5 模块；`api` 对象只在 `routers_core.py` 一次，禁新建 APIRouter include——端点靠「del 旧 routes+同装饰器重注册」覆盖且须同模块相邻。

## E. 看板(8099 `/qq-bridge`；官方独立页 `/qq-official`)
链路 Vue→dist→web_app.py(8099)→main.py(7788)。改 phone_status/phone_ops 必重启 8099(它自己处理 `/api/phone/status`)，cwd=D:/AI/manju_agent。后端用受管后台任务启动，禁 Start-Process/nohup。WiFi 页 Win11/Fluent 三版收敛别回退，主 Toggle 只控列表显示禁绑 radio。SSH/WiFi 凭据+sudo 只走 stdin。新增手机端口必写 nftables.d 白名单(禁 reload)。USB reboot/diagnose 已双闸受控。

## F. 个人机器人 snowluma(8082)
纯私聊最高声明：入站 matcher 前丢弃群消息，出站挂 Bot.call_api 白名单空 fail-closed；唯一例外=只捡群表情包入库。`bot.py` 读 Config 用 sys.modules.get 禁 import。改前 md5 比 HEAD(线上曾多 auto_push)；CRLF 为主。表情包 8082 `/api/qq/stickers*`，前端由 8099 拉起。

## G. GitHub 推送
github.com 常整段 000 但 api.github.com 200⇒走 Git Data API(blobs→trees→commits→PATCH refs)，令牌 `git credential fill` 不打印。复核=API tree sha==本地 HEAD^{tree}，别 reset --hard。大改 8 路并发。
🚨 先绕环境代理：`http(s)_proxy=127.0.0.1:55925` 对 github 一律 CONNECT 502，必须 `env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy` 再跑；api 直连 200、github.com 仍超时，正常。令牌是 GCM 里的 `ghp_` PAT，`/user` 401 即凭据已死(非权限/非头格式)，`.env` 无备份 ⇒ 只能等用户换新 PAT，别反复重试。
✅ **2026-12-09 起首选 SSH，HTTPS/GCM 那条路已废**：本机 `~/.ssh/id_ed25519` 已注册到 LiuHao2611 账号，remote 已改 `git@github.com:LiuHao2611/qq_bridge_official.git`，`git push` 直接可推（22 与 443 都通），不再需要 PAT / 代理绕过 / api_push。GCM 现状：store 里无可用口令，`git credential fill` 每次弹 GUI 授权框 ⇒ 非交互环境必卡死（`credential.interactive=false` / `GCM_INTERACTIVE=never` / `GIT_TERMINAL_PROMPT=0` 全都没用）；带 path 的 fill 更是恒定失败（GCM 只为无 path 的 `https://github.com` 存过凭据）。key 未注册时表现为 `Permission denied (publickey)`，TCP 通不代表认证通。
🚨 **force push 前必须先证明「远端无独有内容」**：逐笔比 tree（`git log --format="%T %h" origin/main ^<base>` 对本地同区间），再拿**本地对应快照**与 `origin/main` 做 `git diff --stat`，**为空**才可推 `--force-with-lease=<branch>:<期望远端SHA>`。2026-12-09 实例：远端 11 笔全是本地前 10 笔的 API 重建镜像（tree 逐笔相同，多出的一笔只是把同一份 memory 拆开），diff 为空 ⇒ 安全覆盖，避免 11 个重复镜像提交进历史。**SHA 不等不代表内容不同**，判据永远是 tree。

## H. 卡片门禁
`check_boxes` 拦不住肉眼问题：同列右缘成线/表头步进/标题距边/胶囊穿字四类单独查+模板登记 panels/pills。列宽行高内容驱动禁写死；textbbox 留 1px 容差。手机 venv 已装 pytest 9.2.0；门禁脚本不进部署包。🚨 信息密集卡（如菜单）禁 `decor.corner` 角落贴纸——会压末组/页脚，调 footer_block 治不了（贴纸与正文都随 h 走）；菜单卡门禁 `tools/check_menu_card.py` M10 锁死。🚨 折行禁劈数字（`170%` 不能断成 `1`/`70%`）、禁孤行标点：`doupo_style.wrap_cjk` 才是斗破折行入口（ASCII 连续串整体不可切），**别改 `Canvas.wrap`**（战甲/签到卡都会受影响）；门禁 `check_doupo_typography.wrap_problems()` 扫 205 档宽×7 文案。🚨 **测试里禁抄版式常量**（`PAD/POOL_PAD/BADGE_PAD` 一律从模板读）——`test_faction_card` 抄了 `PAD=28`，模板改 36 后假报三条「徽章未右锚」。🚨 页边无墨迹阈值必须**低于自家外框**：`card_shell` 回纹外框画在 10px，12px 阈值会把它判成出血（现用 8px + 反向断言「10px 必须有框」）。

## I. 群聊小玩法 group_fun(2026-12-01,12功能·零LLM)
`src/plugins/qq_bridge/group_fun/`(零主包依赖·回调注入)：骰子/猜拳/真心话/大冒险/谜语/答案之书/今日一言/运势签/急转弯/飞花令/卧底/海龟汤。入口 `/群玩` + 裸词规范名(单字不裸触发防误吞)。🚨 全确定性禁 LLM(用户永久红线)，避开 game_tools 已有5游戏(猜数字/抽签/成语接龙/24点/答题)与 ai_mode 6个LLM游戏。临时态内存 SessionStore TTL15min；战绩落 sqlite `stats` 真列(wins/losses/draws/plays,无JSON blob)。路由在 `__init__.py` 签到块后关键词门禁前；AI 模式放行必须直接 `await _handle_group_fun(); return`(不能改写 `/群玩 ` 前缀往下走→末尾 `_handle_ai_chat` 会吞；不能 return 交 game_tools matcher)。门禁 `tools/check_group_fun.py`(C1~12,+反例selftest)，测试 `tests/test_group_fun.py` 22例。本机用 `py -3 -m pytest`(默认 python 无 pytest)。全量 pytest 22 collection error=测试模块级 mock nonebot 污染，既有问题非回归。

## K. Warframe 赏金详情卡(2026-12-07)
`地球/金星/火卫二/扎里曼/圣所/六人组赏金` 6 口令(+9 别名，**一律带「赏金」后缀**防误吞)→`bounty_detail` 模板，单地点**全量**任务+全量奖励(一览卡只 top2 且排除隔离库)。数据 `warframe.bounty_detail_data(place,payload,official,fetch_icons)`(夹具入口+离线开关)；任务名 `_BOUNTY_NAMES`→WFA词库→objective，禁新增硬编码表；编号=`索引+1` 禁重排(火卫二隔离库必是赏金7/8/9)。🚨 修三个既有真 bug：①`_wfwiki_payload` 全局 `replace('\"','"')` 把物品名里的转义引号降级(`"\"秩序\"残留物"`)→bountyBoard 整体解析失败且静默吞→地球MOD/金星债券**恒空**(11-08「奖励内容呢」根因)，必须逐块 `json.loads('"'+b+'"')`；②`_bounty_download_icon` 只认PNG，MOD图是JPG→永不缓存每次重下(单张6.6s，一页60+图首帧76~112s)，改按magic认PNG/JPEG/GIF；③一览卡页脚早就写「使用地球赏金…查具体细节」但功能没做，现已实现(文案「六人组」→「六人组赏金」对齐口令)。门禁 `tools/check_bounty_detail.py` B1~B10+4反例(🚨写B1只查源码含地点名会被**别名表同名键**蒙混，必须限定 `_BOUNTY_DETAIL_PLACES` 块内)；测试 14 例含 RSC 含引号回归。详情卡奖励 **3 列**不是 4 列(4列文字区139px会截断「Gara 头部神经元 蓝图」)。首帧成本=图标冷下载(复用 `data/warframe_icons`)，部署后须在**手机端**预热；handler 数据超时90s/渲染30s。

## J. 斗技考据口径(2026-12-03 固化)
🚨 判据=**施术者是谁**，不是地名共现(旧口径漏掉云韵化名期「神秘女人」「黑袍人」全部技)。台账 `tools/canon_ledger.json`(skill/faction/actor/chapter/anchor，anchor 必须正文逐字)；门禁 `canon_ledger_problems`+`novel_quote_verbatim_problems`+`faction_attribution_problems`(source 里写地名会被误判归属，写「敌方城池」不写具体族名)。全本 `D:/AI/manju_agent/_novel_doupo_20261118/斗破苍穹_全本.txt`：1684 标题/**362 重复章号+391 回退**⇒章号只作锚点，引用写「第N章「章名」」。前期 8 派进度与顺序在 `docs/前期宗门斗技补录计划_2026-12-03.md`(云岚宗25/狼头7/公会5/蛇人族6/漠铁3/萧家14/毒宗7/慕兰谷4 ✅ 前期8派已核完)。反向漏记(原著有却标「原著无载·游戏自设」)比漏记更糟，必逐条核。毒宗这轮还查出一类更隐蔽的：**描述照技名硬编、与正文画面不符**(天阴毒手写成近身掌、千幻毒泉写成地上冒泉眼)，加引文时必须同时核画面。🚨 玩家可见文案（`desc`/`gate`，以及会被 `desc_with_source` 拼到描述开头的 `source`）**禁写考据声明**——门禁 `check_skill_catalog.player_text_problems()` 扫 原著/游戏自设/游戏补/正文/考据 等词，反例 28 条。🚨 `factions.skills` 里**禁写「原著无载」**——`_clean_faction_text` 的 `_META_PHRASE_RE` 会当出戏词剥掉，剥完只剩半句括注，`test_skill_book` 报「代码里有、图鉴里没有」。🚨 **原著本子有 500 处 `**` 掩码**（化血大法→`化血**`、焚天炎掌→`焚天**`），按技名逐字搜会 0 命中→误判「非原著」清掉真技（反向漏记，比漏记更糟）。门禁 `masked_name_problems()` 只查尾部掩码（`**劲`/`**法`/`**宗` 会误命中普通叙述）；已借此抓出化血大法/焚天炎掌两条。🚨 `desc` 开头别再复述 `source` 的主语——source 会当前置状语，会变成「魂殿四天尊血河的成名斗技，魂殿四天尊血河的看家本事：…」重复署名，只有真渲染才看得出。🚨 通用池 `source` 禁点名某一家（`common_pool_problems` 反向硬拦 萧家/云岚宗/魂殿… ），写成「各宗门武馆通传」。
