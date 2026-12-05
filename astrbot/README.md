# AstrBot 插件：Trae 自动签到助手

面板开一个本地 HTTP 接口（`trae_api.py`，默认 `127.0.0.1:8791`），插件通过它远程签到、读状态日志，并在每轮结束后把结果推到群或私聊。

```
Trae 面板（托盘常驻） ── HTTP :8791 ──> AstrBot 插件 ──> QQ 群 / 私聊
```

## 部署

1. 面板跑起来（`启动签到面板.vbs`），托盘图标在就行，窗口可以关
2. 拷插件目录：

```powershell
Copy-Item -Recurse .\astrbot\astrbot_plugin_trae_checkin "$env:USERPROFILE\.astrbot\data\plugins\"
```

3. AstrBot WebUI 里重载插件
4. 群里发 `/trae sub` 订阅通报，`/trae ping` 看连通

## 指令

| 指令 | 作用 |
| --- | --- |
| `/trae st` | 状态、今日进度、账号、下次定时 |
| `/trae qd` | 立刻签到 |
| `/trae log [n]` | 最近日志 |
| `/trae acc` | 账号与余额 |
| `/trae time` / `/trae time 00:02` | 查看 / 修改定时（管理员） |
| `/trae sub` / `unsub` / `subs` | 通报订阅 |
| `/trae auto on\|off` | 自动通报开关（管理员） |
| `/trae test` / `ping` / `ver` | 测试通报 / 连通 / 版本 |
| `/trae reload` | 重载本插件（管理员） |
| `/trae add` | 加账号说明（只能在客户端加） |

`st` 也认 `status`、`状态`、`stut`；`qd` 也认 `checkin`、`签到`。

群里开通报（`sub`）或发测试消息要求是群主 / 群管理员，普通成员会被拒，避免在别人群里刷屏；私聊直接开。

## 会话校验

插件只对**已开通通报**的群聊 / 私聊开放。没在 `notify_targets` 里的会话只能发 `/trae sub` 和 `/trae help`，其余指令（签到、状态、日志、账号、定时、通报开关、重载）一律拒绝并提示先开通，避免任意群或陌生人直接调用面板。

开启隔离对话后群会话会被改写成「成员ID_群号」，同群不同人的 `unified_msg_origin` 不一样，所以群聊会再按 `event.get_group_id()` 兜底匹配，同群任何成员都能用，取消订阅后整群失效。

不想要这道限制，可以在插件配置里把 `only_subscribed` 关掉。

通报三种情况：✅ 全部完成、⚠️ 有账号失败（附账号与原因）、❌ 签到进程起不来。`notify_on_success` / `notify_on_failure` 可单独关。

## 配置

插件配置在 AstrBot WebUI 里改，常用项：

- `api_base`：面板地址，默认 `http://127.0.0.1:8791`
- `api_token`：面板设了 token 才需要填
- `notify_targets`：`/trae sub` 自动写入，一般不手填
- `checkin_anyone`：关掉后只有管理员能 `/trae qd`

面板侧配置在 `trae_gui_config.json`：

```json
"api": {"enabled": true, "host": "127.0.0.1", "port": 8791, "token": ""}
```

`token` 留空只接受本机请求；跨机就把 `host` 改 `0.0.0.0` 并设一个随机 token，插件里填同一个。

## 接口

`GET /api/ping｜status｜accounts｜logs?limit=N｜events?since=N`，`POST /api/checkin｜schedule`。
事件流落盘 `logs/api_events.jsonl`，按自增 id 增量取，插件重启不会重复推送。
