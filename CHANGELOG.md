# 更新日志

## v1.6.3（2026-12-30）

- **密码存储加固**：WebUI 登录密码改为 **scrypt 加盐单向哈希**（n=32768, r=8, p=1，不存明文、不可逆），旧 PBKDF2-SHA256(210k) 记录登录成功后自动无感升级；密码支持 8~128 位任意字符（不再只有 6 位初始化码限制）。
- **敏感数据静态加密**：新增 `secure_store.py`——Windows 下用 DPAPI（绑定当前用户）加密，其它系统用 AES-256-GCM + 本地密钥文件(0600)。覆盖范围：
  - `data/worktrae_webui.json` 整文件加密（用户哈希、登录记录、封禁、审计）；
  - 账号配置 `config/*.json` 中的 refreshToken / accessToken / 设备私钥 / 推送令牌 / 接口令牌与通讯密码等字段；
  - `data/trae_token_cache.json`、`data/workbuddy_token_cache.json`、`data/trae_oauth_devices.json` 整文件加密；
  - 旧明文配置/缓存兼容读取，下次保存自动转为密文；桌面导出配置同样加密（仅本机导入）。
- **初始化流程加固**：一次性初始化码由 6 位数字改为 **10 位无歧义字母数字**，落盘只存哈希、仅在本进程内存显示（桌面「WebUI」页签），不再写入日志；重启面板自动重新生成；校验不区分大小写；新增全局失败限速（40 次 / 5 分钟，叠加单 IP 10 次 / 5 分钟）。
- **WebUI 默认只监听本机**：默认监听地址 `127.0.0.1`（局域网访问需显式改为 `0.0.0.0`）；响应头补充 COOP / CORP / X-Permitted-Cross-Domain-Policies。
- 修复桌面「配置导入」未解密旧加密字段的问题；清理 `write_json_atomic` 等未用代码。
- 插件版本同步升至 1.6.3（无功能变更）。

## v1.6.2（2026-12-30）

- **WebUI 视觉重做**：全新浅色 / 深色配色、渐变强调色、毛玻璃侧栏与顶栏、卡片悬浮过渡、渐变主按钮、头像与状态徽章；顶部新增常驻「外观」按钮，「系统设置」新增「外观与主题」卡片。
- **WebUI 外观自定义**：支持 浅色 / 深色 / 跟随系统 三档主题；7 种强调色（海蓝 / 星紫 / 松绿 / 琥珀 / 玫红 / 青蓝 / 石墨）与自定义取色；界面亮度 80%～120% 二次微调。设置保存在浏览器 localStorage，刷新保持。
- **开机自启动与首次签到可配置**：WebUI 系统设置新增「开机自启动与首次签到」卡片，经 `/api/settings/startup` 开关 Windows 启动项并与桌面面板同步；统一「设备启动 / 首次打开面板时自动补签」开关文案。
- **项目清理**：删除旧界面截图、临时画布与缓存目录；删除 `trae_gui.py` 未用常量 / 方法（`WEBLOGIN_SCRIPT`、`SWITCH_SCRIPT`、`COMPACT_WIDTH`、`toggle_theme`、`_switch_by_name`）与 `worktrae_webui.py` 未用 import，`.gitignore` 同步去掉失效条目。

## v1.6.1（2026-12-30）

- **桌面面板界面重做**：移除 `trae_ui.py` 自绘组件库（圆角卡片、渐变头部、图标胶囊、自绘按钮/开关/列表），全部改用原生 `ttk` 控件与标准布局：`ttk.Notebook` 四个页签（账号 / 设置 / WebUI / 运行日志）、`Treeview` 账号与用户列表、`LabelFrame` 分组表单、原生弹窗；保留浅色 / 深色主题与 Trae / WorkBuddy 切换。
- **新增桌面「WebUI」页签**：勾选「启用 WebUI 面板」即保存并启动（不再依赖顶部「保存配置」），可改监听地址 / 端口、查看运行状态与 6 位初始化码、一键「打开浏览器」。
- **新增桌面 WebUI 用户管理**：在「WebUI → WebUI 用户管理」直接查看 / 添加 / 编辑 / 启用停用 / 删除 WebUI 用户并重置密码，读写 `data/worktrae_webui.json`，不需要先进浏览器。
- **修复 WebUI 无法设置**：WebUI 服务端调用 `get_settings` / `update_schedule` / `update_api` / `update_webui`，桌面端原先只有 `webui_*` 方法，导致 `/api/settings` 返回 500、系统设置页打不开；已补齐后端方法别名，浏览器端定时、机器人接口与 WebUI 设置恢复正常。
- 修复矮窗口下设置页 / 账号页控件被挤出可视区的问题（收紧 pack 顺序与默认列表高度）。

## v1.6.0（2026-12-30）

- **更名 WorkTrae**：桌面面板标题 / 托盘 / 开机启动项 / 启动器 / 文档统一改为 WorkTrae。
- 新增 **WebUI 管理面板**（`worktrae_webui.py` + `webui/`，纯标准库，独立端口默认 `8792`）：
  - 桌面面板「设置 → WebUI 与接口」可开启 / 关闭 WebUI、设置监听地址与端口，保存后立即启停；首次启用生成 6 位初始化码（写入日志与设置页），用它在浏览器创建管理员账号。
  - 简洁 Apple 风格界面：浅色 / 深色 / 跟随系统，Lucide 图标（内联，离线可用），卡片、弹窗确认、Toast 提示，桌面与手机自适应。
  - 页面：概览（今日进度、状态、定时、账号、最近日志、立即签到）、账号、运行日志（自动刷新 / 复制）、安全中心、用户管理、系统设置（定时补签 / 机器人接口 / WebUI 服务）、个人中心（显示名与密码，不提供头像上传）。
  - 多用户与权限：管理员 / 操作员 / 只读；PBKDF2-HMAC-SHA256 加盐存储密码，HttpOnly + SameSite=Strict 会话 Cookie + CSRF Token，会话有效期可配。
  - 登录风控与封禁：按 IP 统计失败次数，达到阈值自动临时封禁，多次触发升级永久封禁；安全中心查看封禁列表、登录记录与操作审计，手动封禁 / 解封 IP，调整阈值 / 窗口 / 时长 / 自动转永久次数 / 信任代理头；初始化尝试单独限速。
- 新增 **机器人接口加密通讯**：面板接口与 AstrBot 插件都支持设置地址、端口、接口令牌与「通讯密码」；开启通讯密码后只接受 `POST /api/secure` 的 AES-256-GCM 加密信封（时间戳 ±300s + 一次性随机数防重放），明文请求一律 403，解密失败过多按 IP 暂时拦截。
- AstrBot 插件 **1.6.0**：配置新增 `api_host` / `api_port` / `api_password`（旧 `api_base` 配置自动兼容），`/trae ping`、`/trae ver` 显示加密通讯状态；插件新增 `secure.py`（纯标准库 AES-256-GCM）。
- 配置示例同步 `api.password` 与 `webui` 段；`paths.py` 新增 `webui_auth_file()`（`data/worktrae_webui.json`，存用户 / 封禁 / 登录记录）。

## v1.5.1（2026-12-29）

- 修复：WorkBuddy 签到结果不盲信本地 `state.json` 缓存。每轮先回查上游实时 `today_checked_in` 与积分余额，已签到账号如实报「今日已签到（连签 X 天）」并只显示当前真实积分，不再复述上一轮的 `+积分` 与余额变动；本地状态过期（上游未签）时自动走真实领取流程。
- 修复：签到文案不再把活动每日额度当作本轮新增积分；新领取的账号只展示真实「签到前 → 签到后（变动）」。
- WorkBuddy 账号管理：账号列表按「国内版 / 国际版」分组显示，增加「全部版本 / 国内版 / 国际版」筛选；切换账号确认框明确写出目标客户端与登录态路径，只结束并重启对应版本客户端，另一版本不受影响。
- AstrBot 插件 **1.5.1**：通报区分「✅ 签到完成」与「✅ 今日已签到（本次无新增领取）」，明细用 ☑️ 标已签到账号且只显示当前真实积分，不虚报「本次 +X」；同步 v4 文档说明。

## v1.5.0（2026-12-28）

- 界面：**重做桌面面板视觉**。新增 `trae_ui.py` 自绘组件库（圆角卡片、胶囊按钮、开关、状态胶囊、分段平台切换、自绘账号列表、统一弹窗基类），浅色 / 深色双主题统一重绘；头部改为品牌深色 Hero + 渐变装饰条，窄屏自动把状态胶囊移到第二行并压缩标题，工具栏按钮自动换行；设置页改为圆角卡片分组，日志页改为终端风格；添加 / 编辑 / 授权进度 / 重命名弹窗全部换成新组件。
- WorkBuddy 视图适配：账号行直接展示「国内版 / 国际版 + 登录域」，按平台切换空状态、提示与补签说明；添加账号弹窗国内版域名修正为 `www.workbuddy.cn`；「未开放」状态不再误标红；底栏「客户端当前」同时显示国内 / 国际两个客户端。
- AstrBot 插件 **1.5.0（按 v4 规范重写）**：
  - 移除已废弃的 `@register` 装饰器，改用 `Star` 子类自动注册 + 类文档字符串；
  - `/trae` 与 `/wb`（别名 `/workbuddy`）改用 `@filter.command_group` + 子指令别名 + 类型注解参数（`/trae log 50`、`/wb time 00:05`），发 `/trae` 不带子指令由 AstrBot 自动列出指令树；
  - 改用公共 API：`astrbot.api.event.MessageChain`、`StarTools.get_data_dir()`、`context.reload_star()`（低版本回退 `_star_manager`）；
  - `metadata.yaml` 版本加引号并补充 `display_name / short_desc / category / tags / social_link`，新增插件 `logo.png`；`_conf_schema.json` 为令牌增加 `secret` 遮罩与 `obvious_hint`；README 同步；
  - `/wb` 全部子指令与 `/trae` 对齐（st/qd/acc/log/time/sub/unsub/subs/auto/test/add/ping/reload/ver/help），帮助、定时、订阅提示按平台区分文案；已同步部署到本机 AstrBot 插件目录。
- 清理：删除旧版「配置生成器」（HTML 页面 / 本地中继 / 启动脚本）及其测试，删除旧截图、过期日志与 `__pycache__`，`.gitignore` 同步；新增 11 张新界面截图。
- 测试：移除配置生成器测试后剩余 55 项离线回归全部通过；新增界面冒烟验证（账号列表选择、凭据开关、按钮点击、主题切换、平台切换、签到结果回调、弹窗）。

## v1.4.0（2026-12-28）

- 新增：**主面板支持 WorkBuddy**，顶部一键切换 `Trae` / `WorkBuddy`；账号读取、添加、编辑、启停、删除、刷新积分、定时签到、自动补签、推送、运行日志全部对齐 Trae。
- 新增：**WorkBuddy 国内版 + 国际版混用**。按登录域自动选择 `www.codebuddy.cn` / `www.workbuddy.ai` 等计费基址；签到走 `checkin-activity-status` → `daily-checkin` → 回查确认，余额走 `get-user-resource` 资源包求和。
- 新增：**读取本机 WorkBuddy 登录态**。支持现行 `~/.workbuddy/auth/`、`~/.workbuddy-ai/auth/` 与旧 `CodeBuddyExtension` 目录；新版 `$wbEncrypted`（AES-256-GCM）字段通过客户端主程序取 at-rest 密钥后在本机内存中解密，纯标准库实现见 `wb_crypto.py`。
- 新增：**WorkBuddy 添加 / 切换账号**。支持浏览器授权（国内 / 国际）、手动填写 token、冷切换客户端登录态（备份 → 按原格式重新加密写回 → 重启 → 校验 uid，失败回滚），不动聊天数据库。
- 新增：**签到前后积分变动**。Trae / WorkBuddy 签到均记录 `creditsBefore / creditsAfter / creditsDelta / gained`，并输出 `@@RESULT@@` 结构化结果行。
- 新增：**AstrBot 插件 1.4.0 支持双平台**。新增 `/wb`（别名 `/workbuddy`）指令组，与 `/trae` 共用订阅、定时与通报；签到成功通报携带「积分 签到前 → 签到后（变动）」。
- 调整：**目录规整**。配置集中到 `config/`（`trae_gui_config.json`、`workbuddy_gui_config.json` 及 `*.example.json`），运行状态 / token 缓存 / 换号备份集中到 `data/`；旧根目录文件首次运行自动迁移。新增 `paths.py` 统一管理路径。
- 清理：移除根目录历史 `.bak-*` 备份、重复插件数据目录、缓存与旧换号备份。
- 新增：WorkBuddy 独立命令行脚本 `workbuddy_checkin.py`（`--check` 只读查看状态与余额）。
- 对齐开源实现（pi-workbuddy-hub / workbuddy-account-hub / magpie-workbuddy）加固：续期改走登录域 `https://{domain}/v2/plugin/auth/token/refresh`（`X-Auth-Refresh-Source: plugin`、兼容 `data.data` 响应、令牌轮换立即落盘）；积分优先新版 `get-user-resource-summary` 并回退旧接口；网关请求统一浏览器 UA 避免 403/10085；真实账号在客户端运行时禁止抢刷 refreshToken，同 uid 客户端已续期时直接采用新 token。
- 修复：WorkBuddy `daily-checkin` 对已签到账号实测返回 HTTP 400 + 业务码 `10001`（「今天已签到，请明天再来」），此前会当请求失败抛出；现在同时识别 `1001/10001` 与文案，归为「已签到」并正常展示积分，不再误报失败。

## v1.3.0（2026-12-05）

- 修复：AstrBot 插件的权限校验形同虚设。以前任何没开通通报的群和私聊都能直接 `/trae qd` 让面板签到、查状态日志；现在只有已开通通报的会话能用指令，其余会话只能发 `/trae sub` 和 `/trae help`，其他一律拒绝并提示先开通。
- 群聊按群号识别会话：开启隔离对话（`unique_session`）后同群任何成员都能用，不再只认开通人；`/trae unsub` 同样要群主或管理员，取消后整群失效。
- 插件升到 1.2.0：新增 `only_subscribed` 开关（默认开），关掉可退回旧行为。

## v1.2.9（2026-12-04）

- 插件升到 1.1.0：群里开通报（`/trae sub`）要求发言人是群主或群管理员，普通成员会被拒绝并提示改私聊，避免在别人的群里刷通报；私聊不限。
- `/trae test` 同样按群权限判断，普通成员不能借测试消息往所有订阅群发内容。
- 新增 `/trae reload`：机器人管理员在聊天里直接重载本插件，完成后回一条「✅ 重载完成」，不用开 WebUI。
- 权限查询优先用群成员信息，群信息缺失时回落到平台 `get_group_member_info`，查不到就按无权限处理。

## v1.2.8（2026-12-04）

- 新增：**本地 HTTP 接口**（`trae_api.py`，默认 `127.0.0.1:8791`）。面板把状态、账号、定时、日志和每轮签到事件暴露出去，供 AstrBot 之类的机器人远程调用，不再靠读文件。
  - `GET /api/ping`、`/api/status`、`/api/accounts`、`/api/logs`、`/api/events?since=N`；`POST /api/checkin`、`POST /api/schedule`。
  - 事件流按自增 id 落盘（`logs/api_events.jsonl`），带游标就能增量取，机器人重启不会重复推送。
  - `api.token` 留空时只接受本机请求；跨机使用可改 `host` 并设 token。
- 新增：**AstrBot 插件**（`astrbot/astrbot_plugin_trae_checkin`），走上面的端口通讯。
  - 指令：`/trae st`（状态进度）、`/trae qd`（立即签到）、`/trae log`、`/trae acc`、`/trae time [HH:MM]`、`/trae sub|unsub|subs`（通报订阅）、`/trae auto on|off`、`/trae test`、`/trae add`、`/trae ping`、`/trae ver`。
  - 每轮签到结束按结果推送：全部成功发「✅ 签到完成」，有失败发「⚠️ 未全部完成」并带失败账号与原因，进程起不来发「❌ 启动失败」。
  - 加账号仍然只能在客户端「读取本机账号」，插件里只给步骤说明——refreshToken 与设备私钥必须和本机客户端一致。
- 配置新增 `api` 段（`enabled` / `host` / `port` / `token`），旧配置读取时自动补默认值，不影响已有设置。
- 说明：本轮未使用真实账号或凭据，仓库内不含任何 token、设备私钥与运行日志。

## v1.2.7（2026-12-04）

- 默认签到时间改为 **00:02（晚上 12:02）**，跨天第一个时间片排队最少。旧配置里的时间不会被覆盖，需要的话在「定时与补签」里改成 00:02。
- 新增：**关闭窗口即收进托盘**。点 × 只隐藏窗口，定时签到与补签照常在后台跑；托盘图标左键 / 双击恢复面板，右键菜单有「显示面板 / 立即签到 / 退出」。纯 ctypes 调 `Shell_NotifyIcon`，没有引入 pystray 或 Pillow。
- 新增：**启动即补签**。打开面板时先查今天的签到状态，有账号没签就立刻跑一轮，不再等到定时点，也不用等到第二天。
- 新增：**单实例限制**。面板常驻后台后，重复双击启动不会再开出第二个进程，只会提示从托盘打开。
- 修复：**界面不支持小屏**。窗口原来写死 1100×780、最小 1000×720，手机远程桌面（800~1024 宽）下按钮被挤出屏幕、设置页底部够不着。
  - 开窗尺寸按屏幕算，最小可缩到 560×420。
  - 窄于 980 像素自动切紧凑布局：「保存配置 / 立即签到」另起一行，账号表隐藏 refreshToken 与设备号两列，表头收窄并加横向滚动条，页头副标题让位。
  - 设置页改为可滚动容器，控件再多也能滚到底；窄屏下长说明文字按窗口宽度重新折行。
  - 账号表底部提示改为独立一行并自动折行，不再和按钮抢位置。
- 性能：收进托盘后调度心跳从 15 秒放宽到 30 秒，后台基本不占 CPU。
- 说明：本轮未使用真实账号或凭据，仓库内不含任何 token、设备私钥与运行日志。

## v1.2.6（2026-12-04）

- 新增：**无界面常驻调度器 `trae_daemon.py`**，供服务器 / 无显卡 / 无桌面环境使用。定时器原本写在 `trae_gui.py` 的 tkinter `after()` 里，窗口一关调度就消失，无显示器的主机上窗口根本起不来；现在同一套「每日定时 + catch-up + 间隔补签」规则搬到了纯命令行进程，只依赖标准库，读同一份 `trae_gui_config.json`，日志仍写 `logs/YYYY-MM-DD.log`。
  - `--once` 立即签一轮（适合 crontab / 青龙），`--check` 只读查看今日状态，无参数则常驻。
  - 带单实例锁，避免 cron 和常驻进程同时跑；跨天状态按日期自动清空，不会把昨天的记录当成今天已签。
- 修复：**签到单轮耗时可能长达十几分钟**。单请求默认 30 秒超时，续期还要按「设备身份 × 客户端组合」串行重试，机房网络不通时每个组合都要干等到超时。
  - 默认只走 IPv4（`TRAE_FORCE_IPV4`），避免域名先解析出 AAAA、机房却无 IPv6 出口时每条连接都等到超时。
  - 单请求超时降到 12 秒（`TRAE_HTTP_TIMEOUT` 可调）；续期遇到网络不可达立即放弃换身份重试并回报原因，不再按客户端组合空转。
- 修复：非 Windows 主机把 `Linux` / 内核版本报进设备头，与签发 token 的桌面客户端不一致。设备头改为固定对齐 Windows（`TRAE_DEVICE_TYPE` / `TRAE_OS_VERSION` 可覆盖）。
- 面板：无 `DISPLAY` 时直接提示改用 `trae_daemon.py`，不再卡在 Tk 初始化。
- 新增 `deploy/`：systemd 单元、crontab 与青龙三种部署方式说明。
- 说明：本轮未使用真实账号或凭据，仓库内不含任何 token、设备私钥与运行日志。

## v1.2.5（2026-11-20）

- 修复：**切换客户端账号后 9074 冷却不会自动解除**。冷却原本只按账号键记录，账号切到客户端后签到设备号从「网页登录自造号」变成「客户端注册号」，旧号留下的冷却仍然生效，实测要白等 55 分钟。
  - 新增 `cooldown_device`：给账号记冷却时同时记下当时的签到设备号；`cooldown_gate()` 发现当前设备号已变就立刻清冷却并当轮重试，设备号不变则照旧等待。
  - 设备号不可信（自造号）时 9074 改用 3 分钟短冷却，只有客户端真实注册号才用完整冷却，减少无谓等待。
  - 面板：切换账号或自动补全 `checkinDeviceId` 后立即解除该账号冷却；补签定时器按最早冷却到点安排，不再干等一整段补签间隔。
  - 测试：新增 2 项回归（设备号变化解除冷却、同设备号保留冷却），全套 87 项通过。
  - 说明：本轮未使用真实账号或凭据，测试样本全部为占位假数据。

## v1.2.4（2026-11-17）

- 修复：**网页登录新增的账号次日签到必被判 9074（参与用户太多）**。
  - 根因：`trae_weblogin.py` 会自造一套设备身份（16 位号 + P-256 密钥对）去换 token。这套号能正常续期，但签到接口只认客户端注册过的真实号，自造号一律 9074；而旧代码把「续期身份」和「签到设备号」当成同一个字段（`realDeviceId`），发现它非空就不再纠正，于是天天 9074。
  - 现在拆成两个字段：`deviceId`/`realDeviceId` = **续期身份**（token 由它签发，绝不能被改），`checkinDeviceId` = **签到设备号**（必须是客户端真实注册号）。
  - 新增 `checkin_device_id()`：优先级为 配置值 > 本机登录该 uid 的客户端当前注册号 > `.trae_checkin_devices.json` 记住的上次可用号 > 账号自带号。本机客户端登录着该号时会自动纠正，无需人工填。
  - 新增 `account_real_device_ids()`：只认「storage 当前登录 uid == 账号 uid」的客户端**当前注册号**，同 storage 里别的账号残留的历史设备号不再被误用。
  - `rotate_device_id()` 改为只在签到维度换号：命中 9074 时在同账号的真实号之间切换，绝不改续期身份（改了续期会 20403/10101）。
  - `checkin_account()` / `claim_with_retry()` / `credits_summary()` / `fetch_credits()` 统一改用签到设备号发请求。
  - 面板：`checkinDeviceId` 加入子进程载荷白名单并在每次签到前现算；「读取本机账号」遇到已自带签发密钥的账号时，把客户端真号写进 `checkinDeviceId` 而不是覆盖 `realDeviceId`；账号列表设备号列显示实际用于签到的号。
  - `trae_weblogin.py`：登录成功时自动带上本机客户端注册号；本机没有该号的客户端时明确提示「签到可能 9074，请在客户端登录一次」。
  - 测试：新增 5 项回归（真实号优先、记忆兜底、换号不动续期身份、账号处理不改续期身份、claim 请求携带签到号），全套 85 项通过。
  - 实测（2026-11-17）：测试账号用 `aha-0123456789abcdef0123456789abcdef` 领取返回 `code=0` 并到账；回查已签，积分 164.46。
- 新增 `python trae_checkin.py --check-devices` 自检：逐账号打印「续期身份 / 签到设备号（来源）/ 今日状态 / 结论」，只读不发 claim，发版或换机后先跑一遍即可确认没有账号会掉进 9074。
- 伪造层升级为与客户端同构（`main.js` 反向确认：设备号由客户端 `iCubeDeviceRegister` 向设备登记服务注册后拿到 `guaranteedDeviceId = aha-<32hex>`，**不是本地能算出来的**）：
  - `trae_weblogin.gen_device()` 改为 `aha-` + 32 位十六进制，machineId 优先取本机真实 `telemetry.machineId`；
  - 新增 `stable_aha_device_id()` / `machine_fingerprint()`，自造兜底号也统一成 `aha-` 格式；
  - 实测排除：`aha-` 号无法由 machineId / devDeviceId / sqmId / hostname / `device_id_str` 哈希派生（0 命中）；网页登录的 `ExchangeToken` 只写 `DeviceInfo`，**不会**把设备登记进签到服务。故「纯自造号必 9074」是服务端设计，README 已写明唯一的可靠前提。

## v1.2.3（2026-11-15）

- 新增界面截图（`screenshots/`），README 增加「界面预览」一节。
- 整理：清掉运行期缓存与日志，截图统一命名。

## v1.2.2（2026-11-15）

- 「从浏览器获取」新增授权进度窗：显示等待时长与状态，可「重新打开浏览器」、「取消授权」；授权完成或失败都会立刻关窗。
- 备注名留空时自动使用登录账号的昵称（云端资料）。
- 账号列表支持右键菜单：重命名备注、编辑凭据、切换到此账号、启用/停用、复制 UID、刷新列表、删除。
- 操作栏新增「重命名」；删除按钮移到末尾。

## v1.2.1（2026-11-15）

- 去掉「批量登录」页：入口统一收到「添加账号」。
- 「添加账号」改为二选一：**从浏览器获取**（授权登录后自动入库）或 **手动填写**（粘贴 refreshToken）。
- 积分显示：刷新期间显示「…」占位，不再先闪一次旧缓存；拉到的新积分会写回配置，下次启动直接用它再自动刷新。
- 面板启动、签到完成后都会自动刷新一次积分。

## v1.2.0（2026-11-15）

- 修复：**「刷新」不会更新积分**。列表里的积分原本取自签到当时的本地记录，点多少次都不会变；现在刷新会逐个账号请求 `user_current_entitlement_list` 拉实时余额，token 过期时自动续期一次再查，结果按日期缓存展示。
- 新增 `parse_credits()` / `fetch_credits()`：积分解析与带续期的实时查询，附 4 项离线用例（小结优先、data 包装、包列表兜底、缺失返回 None）。
- 定时保障：只有自动签到**真的启动成功**才记 `lastAutoDate`；失败改成 5 分钟后重试，避免一次配置问题吞掉当天。
- 多账号间隔改为相邻 1 秒（`TRAE_GAP_SEC` 可调），启动随机抖动默认关闭，定点更准时。
- 面板新增「刷新」按钮：重读配置、合并续期后的 token、补齐绑定并重画列表。
- 清理：删除未使用的函数与导入（`local_device_keys`、`aes_cbc_decrypt`、`is_km_value`、`save_device`、`delete_device` 及两处多余 import）。
- 新增「账号绑定」：添加/编辑账号时可指定绑定到哪个客户端（Trae CN / TRAE SOLO CN），并一键读取该号在本机的设备密钥；面板启动时自动为缺绑定/缺密钥的账号补全。
- 面板：账号列表新增「绑定客户端」列；切换账号按账号绑定选择客户端，不再固定 Trae CN。
- 整理：精简模块头注释与装饰性分隔线，移除与外部项目的对照说明；删除多语言 README、打赏二维码与使用边界声明；重写 README。
- 修复：**同一设备号、不同客户端导致续期 20403 `Token device not match`**。Trae CN 与 TRAE SOLO CN 会注册同一个设备号却各有一套密钥，旧逻辑只按设备号匹配，取到了另一台客户端的私钥，续期必然被拒。现在 `identity_candidates()` 会列出所有候选身份（环境变量 > 账号自带 > 本机正在登录该号的身份 > 同设备号身份），`ensure_token()` 逐个尝试，被 20403/10101/20405 拒掉就换下一套，签成功的那套会回写进账号，后续直接命中。
- 修复：`trae_km` 不再 `from trae_checkin import ...`（会把签到脚本当第二个模块再加载一次，重复执行配置层并打印 "no usable fields" 噪音），AES 解密改为自带实现，并与 `trae_get_token` 交叉校验。
- 面板：签到结束后自动把续期轮换后的新 token 合并回配置，避免「切换客户端账号」时把已失效的 refreshToken 写进客户端。
- 实测：原先报 20403 的账号已能正常签到，复跑均为「今日已签到，跳过」。
- 新增 `trae_weblogin.py`：**免客户端的网页登录**。自造设备身份（16 位设备号 + P-256 密钥对，纯标准库导出 PKCS#8/SPKI PEM），走官网 OAuth 回环换 `refreshToken`，无需安装或启动 Trae。17388 被占时自动换端口（回调 URI 带真实端口）。
- 新增 `trae_km.py`：`storage.json` 的 Km 编解码，含 AES-128 加密方向（FIPS-197 向量校验）。密钥调度与机器无关，因此可离线写出「客户端认得的登录态」。
- 新增 `trae_switch.py`：**一键换号（冷切换）**。结束客户端 → 备份载体 → 以现有 `storage.json` 为骨架重写 `icube.cloudide` / `usertag` / `icube-dc:*` 三键并抹掉旧号权益快照 → 拉起客户端 → 核对落盘 uid，不符自动回滚。
- 新增 `trae_autologin.py`：隔离配置目录启动客户端并精确关闭（只认自己的 `--user-data-dir` 进程树），作为换号兜底方案；子进程环境会剔除 `ELECTRON_RUN_AS_NODE` 等会污染 Electron 的变量。
- 面板：新增「批量登录」页（逐号网页授权 + 自动入库 + 可选自动签到）；账号列表新增「切换到此账号」与客户端当前账号显示。
- 面板：老账号只存 `refreshToken` 时，换号会按设备号到客户端里取回密钥对，无需重新登录。
- 测试：新增 `tests/test_switch_km.py`（17 项：AES 向量、Km 往返与篡改检测、三键合成、密钥回退、载体探测、PKCE 设备、隔离目录），原有 23 项回归继续通过。
- 说明：本轮未执行真实换号与真实登录；Km 合成、密钥导出与关闭流程均已离线验证。

## v1.1.0（2026-11-13）

- 新增 `TRAE_CONFIG` 统一 JSON 配置层：签到与积分监控脚本都可从单变量读取账号、设备、推送和调度配置，同时继续兼容原有环境变量。
- 新增 Windows「配置生成器」：支持读取本机 Trae 凭据、导入旧配置、生成 `TRAE_CONFIG`，并保留账号级设备证明、`realDeviceId`、`icubeAuth` 和 `storagePath` 字段。
- `refreshToken-only` 账号现在可直接加载，并在首次运行时走原有自动换 AT 流程；签到脚本的续期设备证明和积分监控均优先使用账号级 `realDeviceId`。
- 安全加固：配置适配日志只输出变量名，不输出凭据值或前缀；Windows GBK 控制台不再因新日志崩溃。
- 配置页下载敏感 JSON 需要二次确认，清空表单同步清空导入框、账号、设备名称/型号/品牌和旧凭据。
- 本地 relay 增加 Host/Origin/Referer 校验、`X-Frame-Options: DENY`、CSP `frame-ancestors 'none'`、一次性提取令牌和多标签页租约；跨站 iframe 无法触发凭据提取或关闭中继。
- Windows 重复启动复用同一实例；端口探测移除 `SO_REUSEADDR`，HTTP server 使用原子 bind，避免被已有监听器误导。
- 启动 VBS 改为可审阅的 ASCII + CRLF 文本，并在 `.gitattributes` 中固定文本属性。
- 测试：新增配置层、GBK、导入导出、relay 生命周期、iframe、双标签、端口占用和 Windows 启动回归；`55` 项测试及子测试通过，Python/Node 语法、敏感扫描与 `git diff --check` 通过。
- 说明：本轮未调用真实 Trae 刷新或签到接口，未读取真实 Trae storage，未包含账号、Token 或设备凭据。

## v1.0.9（2026-11-04）

- 修复：签到状态解析只读取 `credits`。当服务端返回 `credits=0`、`extra_credits>0` 时，本地会把本次签到积分误显示为 0。
- 行为：新增统一的 `reward_credits()` 解析入口；`credits > 0` 时使用 `credits`，否则使用正的 `extra_credits`。两个字段是并列分量，绝不相加；缺失、字符串、布尔和负数等异常值不会进入展示。
- 测试：新增 7 项离线回归，覆盖 `credits > 0`、`credits=0 + extra_credits>0`、两者并存、缺失/字符串/负数异常、状态查询及报告路径；测试总数 23 项，`py_compile`、`unittest`、`git diff --check` 通过。
- 说明：本轮未使用真实账号，未发送真实签到请求。

## v1.0.8（2026-10-27）

- 修复：**`TRAE_BATCH=<数字>` 必崩** —— `pick_batch()` 在非早窗时段取用了从未定义的 `size`，只要把 `TRAE_BATCH` 设成 `1` / `2` / 任意数字，且当前不在早窗时段，整轮签到直接 `NameError` 退出。
  - 默认 `all` 与早窗全签两条路径提前 return，所以默认配置下从未暴露；
  - 该行是「早窗全签」快路径重构时被误删的，`git log -S size` 可追到 `4ca5697` 的原始实现；
  - 现按原实现恢复 `size = max(1, int(raw))`，并对非法值（如 `TRAE_BATCH=abc`）降级为 1，不再抛错打断整轮签到。
- 测试：新增 8 项 `pick_batch` 离线回归测试（数量截断、超量收敛、非法值降级、`all` 全签、早窗全签、北京时间轮换、空列表），全部通过；`py_compile` 与 `ruff --select F821` 无告警。
- 说明：本轮未使用真实账号，未发送真实签到请求。

## v1.0.7（2026-10-27）

- 修复：签到领取接口的 `9004` 与 `9095` 都表示「本设备今日已签到」，现在统一按已签成功处理，不再把 `9004` 误判为失败。
  - 覆盖 `claim_with_retry` 与 `checkin_account` 两处分类；
  - 新增 4 项离线回归测试，分别验证 9004 / 9095 在领取与账号结果中的分类。
- 增强：积分监控新增只读接口 `POST /trae/api/v2/pay/ide_user_ent_usage`（请求体 `{"require_usage":true}`）。
  - 解析 `user_entitlement_pack_list[]` 的 `expire_time`、`quota.credits_limit`、`usage.credits_amount`；
  - 自动跳过已耗尽积分包，按到期时间排序并显示「最早到期包」；
  - 查询失败时不影响原有余额/已用查询，签到主流程完全不受影响。
- 测试：新增 8 项离线回归测试，全部通过；`compileall` 与 `git diff --check` 通过。
- 说明：本轮未使用真实账号，未发送真实签到请求。

## v1.0.6（2026-10-21）

- 新增：GitHub Actions 工作流 `.github/workflows/daily.yml`（默认只开手动触发，schedule 需 fork 后自行取消注释）；
  - 用 Actions Cache 持久化 `.trae_token_cache.json` / `.trae_device_ids.json` / `.trae_checkin_state.json`；
  - 缓存内容用 `TRAE_CACHE_KEY` 加密，避免轮换后的 refreshToken 以明文进入 Cache；
  - 解决 Actions 每次全新环境导致 refreshToken 轮换后下一次运行失效的问题。
- 兼容：PushPlus token 继续优先识别 `PLUSPLUS_TOKEN`，同时支持 `PLUSHPLUS_TOKEN` / `PUSHPLUS_TOKEN` 别名；
- 文档：README 补充 Actions 部署步骤、Secrets 清单与 `TRAE_CACHE_KEY` 说明。


## v1.0.5（2026-10-16）

- 修复：**中国版账号的令牌到期读不出来**（与上游 issue #263 同款问题）。
  - 中国版 JWT 把到期写在自定义声明 `TokenExpireAt`（且可能是**字符串**），旧的只认标准 `exp`，读出来是 0 —— 缓存里的有效期与自动续期节奏一起坏，且不报任何错；
  - 现在按 `exp` → `TokenExpireAt` → `tokenExpireAt` 顺序读取，数字 / 字符串都认，秒 / 毫秒按量级归一；
  - `trae_checkin.py` 与 `trae_credit_monitor.py` 两处同步修正。

## v1.0.4（2026-10-13）

- 修复：签到结束后**逐账号明细也打印到终端**（此前只进推送，没配推送时终端只有「失败 1」这种计数，看不出原因）。排障请直接看这几行。

## v1.0.3（2026-10-13）

- 新增：**领取后同设备号回查确认** —— claim 返回 `code:0` 不再直接判成功（当日已签过的账号对任何 device_id 都回 0，属于假成功）。现在以同设备号回查 `checked_in` 是否翻转为准，未确认就不报成功、交给下一轮 cron，避免亮绿灯但实际没到账。
- 新增开关 `TRAE_VERIFY_CLAIM`（默认 `1`），设 `0` 可关闭该回查。

## v1.0.2（2026-10-09）

- 修正对 9074（「当前参与用户太多」）的理解与处理：它绝大多数不是限流，而是**设备号不对**。
  实测同账号同时刻对照：脚本自动生成的设备号 → `9074`，客户端真实注册号 → 通过设备检查。
- `x-device-id` 一律优先使用客户端真实注册过的设备号（storage.json 里
  `iCubeAuthInfo://icube-dc:<数字>` 键名中的那串数字）。
- 设备号长度校验放宽为 12~20 位十进制：15 位的真实号不再被丢弃（16 位只是观察，不是规则）。
- 命中 9074 后不再生成假号重试，只在**真实设备号之间**切换；换不到就冷却等下轮 cron。
- `trae_get_token.py --accounts` 现在会给每个账号自动带上 `realDeviceId`。
- `trae_credit_monitor.py` 同样优先使用客户端真实设备号。

## v1.0.1（2026-10-09）

- 启动即拦截 token 错配（accessToken / refreshToken 填成同一个值或填反）。
- TRAE_ACCOUNTS JSON 解析失败时给出更友好的格式示例。
- README 补充「鉴权失败（硬失败）」排查说明。

## v1.0.0（2026-10-04）

- 首个公开版本：多账号每日签到、token 自动续期、9074 处理、企业微信 / PushPlus 推送。
