# Trae / WorkBuddy 自动签到 · 多账号管理面板

Trae（Trae CN / TRAE SOLO CN）与 WorkBuddy（国内版 / 国际版 WorkBuddy AI）每日签到、多账号管理、账号切换、本地接口与 AstrBot 通报。
Windows 桌面面板 / 命令行 / 服务器常驻三种用法，零第三方依赖，Python 3.8+。

**本项目由 AI 开发。**

> [最新发行版](https://github.com/Damianjiang/Trae-AutoCheckin/releases/latest)：解压后双击 `启动签到面板.vbs`，无需装依赖。

![Python](https://img.shields.io/badge/Python-3.8%2B-3776ab?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Windows-10%2F11-0078d4?logo=windows)
![Deps](https://img.shields.io/badge/dependencies-none-2ea44f)
![License](https://img.shields.io/badge/license-MIT-blue)

## 功能

- **全新界面**：自绘圆角卡片、胶囊按钮、开关与账号列表，浅色 / 深色双主题；终端风格运行日志；重做的添加 / 编辑 / 授权进度弹窗；窄屏自动切紧凑布局（最低 560×420）
- **主面板一键切换 Trae / WorkBuddy**：顶部平台分段开关切换，账号、状态、积分、日志与定时统一管理；两个平台的定时签到互不影响
- **WorkBuddy 国内版 / 国际版分组管理**：按登录域识别国内（`www.workbuddy.cn`）与国际（`www.workbuddy.ai`），账号列表按版本分组并可筛选「全部 / 国内版 / 国际版」；切换账号只重写目标版本客户端的登录态，不会串版本；支持 `checkin-activity-status` / `daily-checkin` 全流程与余额查询
- **WorkBuddy 本机账号读取**：自动读取 `~/.workbuddy/auth/`、`~/.workbuddy-ai/auth/`（兼容旧 `CodeBuddyExtension` 目录），明文与新版 `$wbEncrypted`（AES-256-GCM）登录态都能在本机解密
- **WorkBuddy 多入口加号**：读取本机账号、浏览器授权（国内 / 国际）、手动粘贴 token
- **WorkBuddy 一键换号**：备份并重写对应版本客户端登录态（按原格式重新加密），重启客户端并校验 uid；只换身份，不动聊天记录
- **每日自动签到**：默认 00:02 到点自动签，启动失败 5 分钟后重试，签不上按间隔补签，结果落盘可查
- **真实签到状态与积分**：每轮先回查上游实时 `today_checked_in` 与余额，区分「签到成功 / 今日已签到（本次不重复领取）/ 未开放」；只报真实积分余额与变动，不把活动每日额度当本轮新增
- **服务器常驻**：`trae_daemon.py` 无界面运行，同时调度 Trae 与 WorkBuddy；WorkBuddy 也可单跑 `workbuddy_checkin.py`
- **关窗不退出**：点 × 收进托盘照常签到，托盘可显示面板 / 立即签到 / 退出
- **多账号 / 深色浅色主题 / 开机自启 / 配置导入导出**
- **推送**：企业微信机器人 / PushPlus，或用 AstrBot 插件把结果发到 QQ
- **AstrBot v4 插件**：`/trae` 与 `/wb`（别名 `/workbuddy`）两套指令组，子指令支持中文别名与类型注解参数，完整适配 WorkBuddy
- **目录规整**：配置在 `config/`，状态缓存与备份在 `data/`，日志在 `logs/`

## 快速开始

### 面板（推荐）

1. 安装 Python 3.8+（勾选 *Add Python to PATH*）
2. 双击 `启动签到面板.vbs`
3. 「账号列表」→「读取本机账号」
4. 点「立即签到」，之后交给定时任务即可

顶部 `Trae` / `WorkBuddy` 分段开关切换平台；首次切到 WorkBuddy 且列表为空时会自动读取本机国内版 / 国际版登录态。关窗只是收进托盘，要真正退出请右键托盘图标选「退出」。双击账号行可编辑，右键有重命名、切换、复制 UID、删除等操作。

### 命令行 / 青龙

```bash
python trae_checkin.py                     # 凭据走 TRAE_ACCOUNTS 环境变量（JSON 数组）
python trae_get_token.py --accounts        # 从本机客户端生成 TRAE_ACCOUNTS
python trae_get_token.py --export-keys     # 只导出设备密钥

python workbuddy_checkin.py --check        # WorkBuddy 只查状态与余额，不领奖励
python workbuddy_checkin.py                # 用 config/workbuddy_gui_config.json 签到
```

### 服务器 / 无桌面

签到是纯标准库 + HTTPS，不需要显卡或浏览器：

```bash
python3 trae_daemon.py           # 常驻，同时调度 Trae 与 WorkBuddy
python3 trae_daemon.py --once    # 签一轮就退出（crontab / 青龙）
python3 trae_daemon.py --check   # 只看今天签没签
```

部署细节见 [`deploy/部署说明.md`](deploy/部署说明.md)。机房网络差可调 `TRAE_HTTP_TIMEOUT`（默认 12 秒）、`TRAE_FORCE_IPV4`（默认只走 IPv4）。

> Windows 服务器「注销」会结束图形进程，这种情况用 `trae_daemon.py` 挂计划任务，或保持断开连接不注销。

## 加账号

| 平台 | 方式 | 说明 |
| :-- | :-- | :-- |
| Trae | 读取本机账号 | 已在客户端登录过，自动提取 refreshToken 与设备号 |
| Trae | 从浏览器获取 / 手动填写 | 客户端没登过 / 想加小号 |
| WorkBuddy | 读取本机账号 | 自动解密国内版 + 国际版客户端登录态 |
| WorkBuddy | 浏览器授权（国内 / 国际） | 无需开客户端，扫码/网页登录后自动入库 |
| WorkBuddy | 手动填写 | 粘贴 accessToken / refreshToken，需选择所属版本（国内版 / 国际版） |

选中一行后可右键：重命名、编辑凭据、切换账号、启用/停用、复制 UID、删除。

## WorkBuddy 说明

- 国内版客户端数据目录：`~/.workbuddy/auth/workbuddy-desktop.info`；国际版：`~/.workbuddy-ai/auth/workbuddy-desktop-ai.info`（兼容旧 `%LOCALAPPDATA%\CodeBuddyExtension\Data\Public\auth\`）
- 新版客户端 5.6+ 把 token / 昵称等保存为 `{"$wbEncrypted":1,...}`（AES-256-GCM）。面板只在读取本机账号 / 切换账号时通过客户端主程序取本机 at-rest 密钥，并在内存中解密，不把密钥写入配置；加解密实现见 `wb_crypto.py`
- 换号只重写对应客户端的登录态文件并重启客户端，不读不写 `workbuddy.db`，各账号聊天记录按 uid 隔离保留
- 签到流程：查活动状态 → 未签才领取 → 回查确认 → 查签到前后余额；国际版没有活动时如实报「未开放」

## Trae 设备号与状态码

续期身份（`deviceId` + 密钥）和签到设备号（`checkinDeviceId`）是两套东西：前者改了续期就 20403，后者必须是客户端真实注册号，自造号一律 9074。本项目优先复用「本机正登录该 uid 的客户端注册号」，其次上次可用号。

```bash
python trae_checkin.py --check-devices   # 逐账号看续期身份 / 签到设备号 / 今日状态
```

| 码 | 含义 | 处理 |
| :-- | :-- | :-- |
| `9004` / `9095` | 今日已签到 | 正常 |
| `9074` | 排队限流 | 自动换号重签或等冷却补签 |
| `20403` | token 与设备不匹配 | 面板里给该账号绑定客户端并读取设备密钥 |
| `20405` | 缺设备证明 | `python trae_get_token.py --export-keys` |
| `10101` / `20101` | refreshToken 失效 | 重新登录该账号 |

## 接入 AstrBot（QQ）

面板在 `127.0.0.1:8791` 开接口，插件在 `astrbot/astrbot_plugin_trae_checkin`（AstrBot v4 规范，`astrbot_version: ">=4.16,<5"`）：

```powershell
Copy-Item -Recurse .\astrbot\astrbot_plugin_trae_checkin "$env:USERPROFILE\.astrbot\data\plugins\" -Force
```

在 AstrBot WebUI 重载插件（或发 `/trae reload`）后，群里发 `/trae sub`（或 `/wb sub`）订阅通报（需要群主或管理员，私聊不限）。
Trae 用 `/trae st|qd|acc|log|add|time|sub|unsub|subs|auto|test|ping|reload|ver|help`，WorkBuddy 用 `/wb …`（别名 `/workbuddy`），子指令支持中文别名（`/wb 状态`、`/trae 签到`）。每轮签到结束自动推「✅ 签到完成 / 今日已签到（本次无新增领取）」或「⚠️ 未全部完成（附原因）」，按上游实时状态区分新增领取与已签到，只显示真实积分余额与变动。加账号仍只能在客户端/面板操作。详见 [astrbot/README.md](astrbot/README.md)。

## 目录

```text
trae_gui.py             # 桌面面板（Trae / WorkBuddy 切换）
trae_ui.py              # 界面组件库（圆角卡片/按钮/开关/账号列表/弹窗）
启动签到面板.vbs         # 双击启动（自动找 Python）
trae_checkin.py         # Trae 签到主脚本
workbuddy_checkin.py    # WorkBuddy 签到主脚本（国内 / 国际）
workbuddy_client.py     # WorkBuddy 登录态读取 / 加解密 / 接口 / 换号
wb_crypto.py            # 纯标准库 AES-256-GCM
paths.py                # config / data / logs 路径与旧文件迁移
trae_daemon.py          # 无界面常驻调度器（Trae + WorkBuddy）
trae_api.py             # 面板 HTTP 接口（给 AstrBot）
astrbot/                # AstrBot v4 插件
trae_weblogin.py        # 网页登录加号
trae_switch.py          # Trae 换号（冷切换 + 回滚）
trae_get_token.py       # 本机凭据 / 设备密钥提取
trae_credit_monitor.py  # 只读积分监控（命令行）
config/                 # 配置文件（真实配置不入库，附 *.example.json）
data/                   # 运行状态、token 缓存、换号备份（不入库）
logs/                   # 每日运行日志（不入库）
deploy/                 # systemd / crontab
tests/                  # 离线回归测试
```

运行期文件（账号配置、token 缓存、备份、设备私钥）都在 `.gitignore` 里；旧版本散落在根目录的 `.trae_*.json` 会在首次运行时自动迁移到 `data/`，`trae_gui_config.json` 自动迁移到 `config/`。

## 免责声明

仅供个人学习与自动化实践，请遵守 Trae / WorkBuddy 官方用户协议；账号异常、积分变动等后果由使用者自行承担，勿用于商业用途或批量注册。

## License

[MIT](LICENSE)
