# Trae 自动签到助手（AstrBot 插件）

把 Trae 签到面板接到 QQ：查状态、远程签到、把每轮结果推到群或私聊。

## 前置

面板在跑（托盘常驻即可），接口默认 `127.0.0.1:8791`。跨机使用就在面板 `trae_gui_config.json` 里把 `api.host` 改 `0.0.0.0`、设一个 `api.token`，本插件填同样的地址和 token。

## 指令

| 指令 | 作用 |
| --- | --- |
| `/trae st` | 状态与今日进度 |
| `/trae qd` | 立刻签到 |
| `/trae log [n]` | 最近日志 |
| `/trae acc` | 账号与余额 |
| `/trae time [HH:MM]` | 查看 / 修改定时 |
| `/trae sub` / `unsub` / `subs` | 通报订阅 |
| `/trae auto on\|off` | 自动通报开关 |
| `/trae test` / `ping` / `ver` | 测试 / 连通 / 版本 |
| `/trae reload` | 重载本插件（管理员） |
| `/trae add` | 加账号说明 |

群里开通报（`sub`）或取消通报（`unsub`）、发测试消息要求是群主 / 群管理员，普通成员会被拒，避免在别人群里刷屏；私聊直接开。

## 会话校验

只对已开通通报的群聊 / 私聊开放。没在 `notify_targets` 里的会话只能发 `/trae sub`、`/trae help`，其余指令（`qd`、`st`、`log`、`acc`、`time`、`auto`、`test`、`reload`、`ping`、`ver`）一律拒绝并提示先开通。

- 群聊按 `event.get_group_id()` 匹配，开启隔离对话（`unique_session`）后同群不同成员也能用，不会只认开通人。
- 取消订阅后整个会话立即失效。
- 想恢复旧行为，把配置里的 `only_subscribed` 关掉即可。

## 加账号

只能在装了 Trae 客户端的机器上用面板「读取本机账号」。refreshToken 和设备私钥必须与客户端一致，远程填的换设备就 20403，所以这里不做远程加号。

## 数据

`data/plugin_data/astrbot_plugin_trae_checkin/state.json` 只存事件游标，重装插件不会重复推老消息。
