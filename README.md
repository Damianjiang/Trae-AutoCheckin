# Trae 自动签到 · 多账号管理面板

Trae（Trae CN / TRAE SOLO CN）每日签到、多账号管理、免客户端加号、一键换号。
Windows 桌面面板 / 命令行 / 服务器常驻三种用法，零第三方依赖，Python 3.8+。

**本项目由 AI 开发。**

> [最新发行版](https://github.com/Damianjiang/Trae-AutoCheckin/releases/latest)：解压后双击 `启动签到面板.vbs`，无需装依赖。

![Python](https://img.shields.io/badge/Python-3.8%2B-3776ab?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Windows-10%2F11-0078d4?logo=windows)
![Deps](https://img.shields.io/badge/dependencies-none-2ea44f)
![License](https://img.shields.io/badge/license-MIT-blue)

<p align="center">
  <img src="screenshots/01-account-list-dark.png" alt="账号列表（深色主题）" width="860">
</p>

## 功能

- **每日自动签到**：默认 00:02 到点自动签，启动失败 5 分钟后重试，签不上按间隔补签，结果落盘可查
- **服务器常驻**：`trae_daemon.py` 无界面运行，定时与补签规则同面板，带单实例锁
- **关窗不退出**：点 × 收进托盘照常签到，托盘可显示面板 / 立即签到 / 退出
- **小屏自适应**：手机远程桌面也能用，窄屏切紧凑布局，设置页可滚动
- **多账号**：相邻账号错开 1 秒（`TRAE_GAP_SEC` 可调），避开 9074 排队限流
- **免客户端加号**：网页授权登录，本地自造设备身份，不用开关 Trae
- **一键换号 / 账号绑定**：把任意账号写进客户端并重启，失败自动回滚；设备密钥按客户端绑定，专治 20403
- **推送**：企业微信机器人 / PushPlus，或用 AstrBot 插件把结果发到 QQ
- **深色 / 浅色面板**：卡片式界面，选择会记住

## 快速开始

### 面板（推荐）

1. 安装 Python 3.8+（勾选 *Add Python to PATH*）
2. 双击 `启动签到面板.vbs`
3. 「账号列表」→「读取本机账号」
4. 点「立即签到」，之后交给定时任务即可

关窗只是收进托盘，要真正退出请右键托盘图标选「退出」。

### 命令行 / 青龙

```bash
python trae_checkin.py                     # 凭据走 TRAE_ACCOUNTS 环境变量（JSON 数组）
python trae_get_token.py --accounts        # 从本机客户端生成 TRAE_ACCOUNTS
python trae_get_token.py --export-keys     # 只导出设备密钥
```

### 服务器 / 无桌面

签到是纯标准库 + HTTPS，不需要显卡或浏览器：

```bash
python3 trae_daemon.py           # 常驻，到点签到 + 自动补签
python3 trae_daemon.py --once    # 签一轮就退出（crontab / 青龙）
python3 trae_daemon.py --check   # 只看今天签没签
```

部署细节见 [`deploy/部署说明.md`](deploy/部署说明.md)。机房网络差可调 `TRAE_HTTP_TIMEOUT`（默认 12 秒）、`TRAE_FORCE_IPV4`（默认只走 IPv4）。

> Windows 服务器「注销」会结束图形进程，这种情况用 `trae_daemon.py` 挂计划任务，或保持断开连接不注销。

## 加账号

| 方式 | 适合场景 | 入口 |
| :-- | :-- | :-- |
| 读取本机账号 | 已在客户端登录过 | 面板「读取本机账号」 |
| 从浏览器获取 | 客户端没登过 / 想加小号 | 「添加账号」→「从浏览器获取」 |
| 手动填写 | 从别的机器导出的 refreshToken | 「添加账号」→「手动填写」 |

浏览器登录只要手机号 + 短信验证码，全程在浏览器完成，不会启动或关闭你正在用的 Trae。选中一行后可右键：重命名、编辑凭据、切换账号、启用/停用、复制 UID、删除。

## 设备号与状态码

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

面板在 `127.0.0.1:8791` 开接口，插件在 `astrbot/`：

```powershell
Copy-Item -Recurse .\astrbot\astrbot_plugin_trae_checkin "$env:USERPROFILE\.astrbot\data\plugins\"
```

重载插件后，群里发 `/trae sub` 订阅通报（需要群主或管理员，私聊不限），`/trae st` 看进度，`/trae qd` 立即签一轮，`/trae reload` 重载插件，签完自动推「✅ 完成」或「⚠️ 未全部完成（附原因）」。插件只对已开通通报的会话开放，没开通的群和私聊只能用 `/trae sub` 与 `/trae help`。加账号仍只能在客户端操作。详见 [astrbot/README.md](astrbot/README.md)。

## 目录

```text
trae_gui.py             # 桌面面板
启动签到面板.vbs         # 双击启动（自动找 Python）
trae_checkin.py         # 签到主脚本
trae_daemon.py          # 无界面常驻调度器
trae_api.py             # 面板 HTTP 接口
astrbot/                # AstrBot 插件
trae_weblogin.py        # 网页登录加号
trae_switch.py          # 换号（冷切换 + 回滚）
trae_get_token.py       # 本机凭据 / 设备密钥提取
deploy/                 # systemd / crontab
tests/                  # 离线回归测试
```

运行期文件（账号配置、token 缓存、备份、设备私钥）都在 `.gitignore` 里。

## 免责声明

仅供个人学习与自动化实践，请遵守 Trae 官方用户协议；账号异常、积分变动等后果由使用者自行承担，勿用于商业用途或批量注册。

## License

[MIT](LICENSE)
