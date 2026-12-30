# WorkTrae 自动签到助手（AstrBot 插件）

把 WorkTrae 签到面板接到 QQ 等平台：查状态、远程签到、看账号余额与日志，并把每轮签到结果推到群或私聊。
支持 Trae（`/trae`）与 WorkBuddy（`/wb`，别名 `/workbuddy`），两边共用同一份通报订阅、定时与日志。

插件按 **AstrBot v4** 规范编写：继承 `Star` 自动注册（不再使用已废弃的 `@register`），
用 `@filter.command_group` 声明指令组、子指令别名与类型注解参数，配置表单由 `_conf_schema.json` 生成。

## 前置

面板在跑（托盘常驻即可），接口默认 `127.0.0.1:8791`。跨机使用就在面板「设置 → WebUI 与接口 → 机器人接口」
里把监听地址改 `0.0.0.0`、设一个接口令牌，本插件填同样的地址、端口与令牌；再填一个相同的「通讯密码」
即可开启 AES-256-GCM 加密通讯（带时间戳与随机数防重放，明文请求会被面板拒绝）。

## 安装

```powershell
Copy-Item -Recurse .\astrbot\astrbot_plugin_trae_checkin "$env:USERPROFILE\.astrbot\data\plugins\" -Force
```

复制后在 AstrBot WebUI「插件」页重载本插件，或直接发 `/trae reload`（机器人管理员）。

## 指令

`/trae` 操作 Trae，`/wb`（别名 `/workbuddy`）操作 WorkBuddy。子指令支持中文别名，例如 `/wb 状态`、`/trae 签到`。

| 指令 | 作用 |
| --- | --- |
| `/trae st` 或 `/wb st` | 对应平台的状态、今日进度、账号与下次定时（别名 `status` / `状态`） |
| `/trae qd` 或 `/wb qd` | 立刻签到对应平台（别名 `checkin` / `签到`） |
| `/trae acc` 或 `/wb acc` | 对应平台账号与余额（别名 `accounts` / `账号`） |
| `/trae log [条数]` 或 `/wb log [条数]` | 最近日志（两平台共用日志流） |
| `/trae time` / `/trae time 00:02` | 查看 / 修改定时（管理员，两平台共用） |
| `/trae sub` / `unsub` / `subs` | 通报订阅 |
| `/trae auto on\|off` | 自动通报开关（管理员） |
| `/trae test` / `ping` / `ver` | 测试通报 / 连通 / 版本 |
| `/trae reload` | 重载本插件（管理员） |
| `/trae add` 或 `/wb add` | 对应平台加账号说明（只能在客户端 / 面板加） |
| `/trae help` 或 `/wb help` | 查看帮助 |

通报按上游实时状态区分「✅ 签到成功（新增领取）」与「☑️ 今日已签到（本次无新增领取）」：新领取的账号显示「积分 签到前 → 签到后（变动）」，已签到的账号只显示当前真实积分，不虚报新增积分；WorkBuddy 账号会标注国内版 / 国际版。

群里开通报（`sub`）、取消通报（`unsub`）或发测试消息要求是群主 / 群管理员，普通成员会被拒，避免在别人群里刷屏；私聊直接开。

## 会话校验

只对已开通通报的群聊 / 私聊开放。没在 `notify_targets` 里的会话只能发 `/trae sub`、`/trae help`、`/wb sub`、`/wb help`，其余指令一律拒绝并提示先开通。

- 群聊按 `event.get_group_id()` 匹配，开启隔离对话（`unique_session`）后同群不同成员也能用，不会只认开通人。
- 取消订阅后整个会话立即失效。
- 想恢复旧行为，把配置里的 `only_subscribed` 关掉即可。

## 配置

在 AstrBot WebUI 的插件配置里修改：

- `api_host`：WorkTrae 面板地址，默认 `127.0.0.1`
- `api_port`：面板接口端口，默认 `8791`
- `api_token`：面板设了接口令牌才需要填（密码框遮罩）
- `api_password`：通讯密码（密码框遮罩）；填写后自动改用 AES-256-GCM 加密通道，与面板「通讯密码」一致（至少 8 位）；留空为明文
- `poll_interval`：事件轮询间隔（3~60 秒）
- `notify_targets`：`/trae sub` 自动写入，一般不手填
- `only_subscribed`：只允许已开通通报的会话使用指令（默认开）
- `checkin_anyone`：允许所有人用 `/trae qd` / `/wb qd`；关掉后只有管理员能触发
- `admin_ids`：额外管理员 ID 列表
- `max_log_lines`：`log` 默认行数

> 旧版只有 `api_base` 的配置仍可继续使用：插件在没有 `api_host` / `api_port` 时会从 `api_base` 里解析地址与端口。

## 加账号

只能在装了客户端的机器上用面板「读取本机账号」。Trae 的 refreshToken 和设备私钥必须与客户端一致，远程填的换设备就 20403；WorkBuddy 可在面板里读取本机（国内版 / 国际版）登录态、浏览器授权或手动填 token，列表按「国内版 / 国际版」分组筛选，切换账号只重写对应版本客户端登录态。所以这里不做远程加号。

## 数据

`data/plugin_data/astrbot_plugin_trae_checkin/state.json`（由 `StarTools.get_data_dir()` 解析）只存事件游标，重装插件不会重复推老消息。
