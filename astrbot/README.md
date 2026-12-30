# AstrBot 插件：WorkTrae 自动签到助手

面板开一个本地 HTTP 接口（`trae_api.py`，默认 `127.0.0.1:8791`），插件通过它远程签到、读状态日志，并在每轮结束后把结果推到群或私聊。

```
签到面板（托盘常驻） ── HTTP :8791（可加密通讯） ──> AstrBot 插件 ──> QQ 群 / 私聊
```

插件按 **AstrBot v4** 规范编写（`Star` 自动注册、`@filter.command_group` 指令组、`_conf_schema.json` 配置表单、`StarTools.get_data_dir()` 数据目录、`context.reload_star()` 重载），要求 `astrbot_version: ">=4.16,<5"`。

## 部署

1. 面板跑起来（`启动签到面板.vbs`），托盘图标在就行，窗口可以关
2. 拷插件目录：

```powershell
Copy-Item -Recurse .\astrbot\astrbot_plugin_trae_checkin "$env:USERPROFILE\.astrbot\data\plugins\" -Force
```

3. AstrBot WebUI 里重载插件（或在聊天里发 `/trae reload`）
4. 群里发 `/trae sub`（或 `/wb sub`）订阅通报，`/trae ping` 看连通

## 指令

`/trae` 操作 Trae，`/wb`（别名 `/workbuddy`）操作 WorkBuddy；两边共用同一份通报订阅、定时与自动通报开关。
每个子指令都带中文别名（如 `/wb 状态`、`/trae 签到`），发 `/trae` 或 `/wb` 不带子指令时 AstrBot 会列出指令树。

| 指令 | 作用 |
| --- | --- |
| `/trae st` 或 `/wb st` | 对应平台的状态、今日进度、账号、下次定时 |
| `/trae qd` 或 `/wb qd` | 立刻签到对应平台 |
| `/trae acc` 或 `/wb acc` | 对应平台账号与余额 |
| `/trae log [条数]` 或 `/wb log [条数]` | 最近日志（两平台共用日志流） |
| `/trae time` / `/trae time 00:02` | 查看 / 修改定时（管理员，两平台共用） |
| `/trae sub` / `unsub` / `subs` | 通报订阅 |
| `/trae auto on\|off` | 自动通报开关（管理员） |
| `/trae test` / `ping` / `ver` | 测试通报 / 连通 / 版本 |
| `/trae reload` | 重载本插件（管理员） |
| `/trae add` 或 `/wb add` | 对应平台加账号说明（只能在客户端 / 面板加） |
| `/trae help` 或 `/wb help` | 帮助 |

通报按上游实时状态区分「✅ 签到成功（新增领取）」与「☑️ 今日已签到（本次无新增领取）」：新领取的账号带 **签到前积分 → 签到后积分（变动）**，已签到账号只显示当前真实积分，不虚报新增积分；WorkBuddy 还会标注国内版 / 国际版。

群里开通报（`sub`）或发测试消息要求是群主 / 群管理员，普通成员会被拒，避免在别人群里刷屏；私聊直接开。

## 会话校验

插件只对**已开通通报**的群聊 / 私聊开放。没在 `notify_targets` 里的会话只能发 `sub` 和 `help`，其余指令（签到、状态、日志、账号、定时、通报开关、重载）一律拒绝并提示先开通，避免任意群或陌生人直接调用面板。

开启隔离对话后群会话会被改写成「成员ID_群号」，同群不同人的 `unified_msg_origin` 不一样，所以群聊会再按 `event.get_group_id()` 兜底匹配，同群任何成员都能用，取消订阅后整群失效。

不想要这道限制，可以在插件配置里把 `only_subscribed` 关掉。

通报三种情况：✅ 全部完成、⚠️ 有账号失败（附账号与原因）、❌ 签到进程起不来。`notify_on_success` / `notify_on_failure` 可单独关。

## 配置

插件配置在 AstrBot WebUI 里改，常用项：

- `api_host`：WorkTrae 面板地址，默认 `127.0.0.1`
- `api_port`：面板接口端口，默认 `8791`
- `api_token`：接口令牌，面板设了才需要填
- `api_password`：通讯密码（至少 8 位），填写后所有请求改用 AES-256-GCM 加密通道并防重放；留空则明文通讯
- `notify_targets`：`/trae sub` 自动写入，一般不手填
- `checkin_anyone`：关掉后只有管理员能 `/trae qd` / `/wb qd`

面板侧在「设置 → WebUI 与接口 → 机器人接口」里配置，与插件一一对应（配置保存在 `config/trae_gui_config.json` 的 `api` 段，并同步到 `config/workbuddy_gui_config.json`）：

```json
"api": {"enabled": true, "host": "127.0.0.1", "port": 8791, "token": "", "password": ""}
```

`token` 留空只接受本机请求；跨机就把 `host` 改 `0.0.0.0` 并设一个随机 token，插件里填同一个。再设一个相同的 `password`（通讯密码）即开启加密通讯：请求体为 `POST /api/secure`，内含 AES-256-GCM 密文、时间戳与一次性随机数，面板会拒绝明文请求与重放请求。

## 接口

`GET /api/ping｜status｜accounts?vendor=trae|workbuddy｜logs?limit=N｜events?since=N`，`POST /api/checkin｜schedule`；`POST /api/checkin` 可带 `{"vendor":"trae"|"workbuddy","reason":"..."}`。
开启通讯密码后，以上接口只能通过 `POST /api/secure` 加密信封访问（明文接口返回 403）；信封协议见 `secure.py`。
`/api/status` 同时返回 `vendors.trae` 与 `vendors.workbuddy` 两份进度；顶层字段保持与当前选中平台一致，兼容旧版插件。
事件流落盘 `logs/api_events.jsonl`，按自增 id 增量取，插件重启不会重复推送；`run_done` / `run_error` 事件带 `vendor`、`label` 和每个账号的 `status / regionLabel / creditsBefore / creditsAfter / creditsDelta / gained`。
