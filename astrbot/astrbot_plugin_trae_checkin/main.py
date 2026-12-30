"""WorkTrae 自动签到助手（AstrBot 插件）。

通过签到面板的 HTTP 接口（trae_api.py，默认 127.0.0.1:8791）远程查询状态、
触发签到、读取日志与账号，并把每轮签到结果通报到已订阅的会话。

通讯方式：
  • 明文：填写面板地址（api_host / api_port）、接口令牌（api_token）
  • 加密：填写通讯密码（api_password）后，自动改用 /api/secure 的
    AES-256-GCM 加密通道（带时间戳与随机数防重放），与面板设置里的通讯密码一致即可

插件按 AstrBot v4 规范编写：继承 ``Star`` 自动注册，``@filter.command_group``
声明 ``/trae`` 与 ``/wb``（别名 ``/workbuddy``）两个指令组，子指令用别名与类型
注解声明参数，配置由 ``_conf_schema.json`` 生成。
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools

try:  # AstrBot v4 公共导出；老版本回退到内部模块
    from astrbot.api.event import MessageChain
except ImportError:  # pragma: no cover
    from astrbot.core.message.message_event_result import MessageChain

try:
    from . import secure as SECURE
except Exception:  # noqa: BLE001
    try:
        import secure as SECURE  # type: ignore
    except Exception:  # noqa: BLE001
        try:
            import importlib.util as _ilu
            _spec = _ilu.spec_from_file_location(
                "worktrae_plugin_secure",
                os.path.join(os.path.dirname(os.path.abspath(__file__)), "secure.py"))
            SECURE = _ilu.module_from_spec(_spec)
            _spec.loader.exec_module(SECURE)
        except Exception:  # noqa: BLE001
            SECURE = None

PLUGIN_NAME = "astrbot_plugin_trae_checkin"
PLUGIN_VERSION = "1.6.4"
BJ_TZ = timezone(timedelta(hours=8))
VENDOR_NAMES = {"trae": "Trae", "workbuddy": "WorkBuddy"}


def _help_text(vendor: str = "trae") -> str:
    cmd = "wb" if vendor == "workbuddy" else "trae"
    other = "trae" if vendor == "workbuddy" else "wb"
    title = "🧭 WorkTrae · WorkBuddy 自动签到助手" if vendor == "workbuddy" else "🌿 WorkTrae · Trae 自动签到助手"
    return "\n".join([
        title,
        "",
        "只对已开通通报的群聊 / 私聊开放：未开通时只能发 %s sub 与 %s help，其余指令会被拒绝。" % (cmd, cmd),
        "Trae 用 /trae …，WorkBuddy 用 /wb …（/workbuddy 同义）；另一平台用 /%s …。" % other,
        "",
        "/%s st · 面板状态与今日进度" % cmd,
        "/%s qd · 立刻签到一轮" % cmd,
        "/%s acc · 账号与余额" % cmd,
        "/%s log [条数] · 最近运行日志" % cmd,
        "/%s time [HH:MM] · 查看 / 修改定时" % cmd,
        "/%s sub · 当前会话接收通报" % cmd,
        "/%s unsub · 取消当前会话通报" % cmd,
        "/%s subs · 通报会话列表" % cmd,
        "/%s auto on|off · 开关自动通报" % cmd,
        "/%s test · 发一条测试通报" % cmd,
        "/%s add · 怎么加账号" % cmd,
        "/%s ping · 测接口连通" % cmd,
        "/%s reload · 重载本插件" % cmd,
        "/%s ver · 版本信息" % cmd,
        "",
        "签到结果按上游实时状态区分「签到成功 / 今日已签到」，只报真实积分余额与变动，不虚报新增积分；WorkBuddy 账号标注国内版 / 国际版。",
        "群里开通或取消通报需要群主或管理员，私聊发送即可。",
    ])


def _split_umo(target: str) -> tuple[str, str, str]:
    """拆 platform:message_type:session_id，格式不对时返回空串。"""
    parts = str(target or "").split(":", 2)
    if len(parts) != 3:
        return "", "", ""
    return parts[0], parts[1], parts[2]


def _as_id(value: Any) -> Any:
    text = str(value or "").strip()
    return int(text) if text.isdigit() else text


def _fmt_ts(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "-"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return text
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=BJ_TZ)
    return moment.astimezone(BJ_TZ).strftime("%m-%d %H:%M")


def _fmt_credit(value: Any) -> str:
    try:
        return "{:,.2f}".format(float(value))
    except (TypeError, ValueError):
        return str(value)


class ApiError(Exception):
    """面板接口不可用或返回异常。"""


class TraeCheckinPlugin(Star):
    """Trae / WorkBuddy 自动签到助手

    远程触发 Trae 与 WorkBuddy 签到、查询面板状态与账号余额、读取运行日志，
    并在每轮签到结束后把结果通报到订阅的群聊或私聊。
    """

    # 未开通通报的会话只放行开通与帮助，其余指令一律拒绝
    OPEN_ACTIONS = ("sub", "help")

    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config: AstrBotConfig = config if config is not None else {}
        self._task: asyncio.Task | None = None
        self._cursor = 0
        self._data_file = self._resolve_data_file()
        self._load_state()

    # ---------- 配置与数据 ----------
    def _cfg(self, key: str, default: Any = None) -> Any:
        value = self.config.get(key, default)
        return default if value is None else value

    @property
    def api_host(self) -> str:
        return str(self._cfg("api_host", "127.0.0.1") or "127.0.0.1").strip()

    @property
    def api_port(self) -> int:
        try:
            return int(self._cfg("api_port", 8791) or 8791)
        except (TypeError, ValueError):
            return 8791

    @property
    def api_base(self) -> str:
        cfg = self.config if isinstance(self.config, dict) else {}
        try:
            has_new = ("api_host" in cfg) or ("api_port" in cfg)
        except TypeError:
            has_new = False
        if has_new:
            host, port = self.api_host, self.api_port
        else:
            # 兼容旧版配置：只填了 api_base 时从 URL 里拆出地址与端口
            raw = str(self._cfg("api_base", "") or "").strip()
            host, port = "127.0.0.1", 8791
            if raw:
                parsed = urlparse(raw if "://" in raw else "http://" + raw)
                host = parsed.hostname or host
                port = parsed.port or port
        if ":" in host and not host.startswith("["):
            host = "[%s]" % host
        return "http://%s:%d" % (host, int(port))

    @property
    def api_token(self) -> str:
        return str(self._cfg("api_token", "") or "")

    @property
    def api_password(self) -> str:
        return str(self._cfg("api_password", "") or "")

    @property
    def targets(self) -> list[str]:
        raw = self._cfg("notify_targets", []) or []
        return [str(item).strip() for item in raw if str(item).strip()]

    def _save_config(self) -> None:
        try:
            self.config.save_config()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Trae 插件保存配置失败：%s", exc)

    def _resolve_data_file(self) -> str:
        try:
            data_dir = StarTools.get_data_dir()
        except Exception:  # noqa: BLE001
            try:
                data_dir = StarTools.get_data_dir(PLUGIN_NAME)
            except Exception:  # noqa: BLE001
                data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        os.makedirs(str(data_dir), exist_ok=True)
        return os.path.join(str(data_dir), "state.json")

    def _load_state(self) -> None:
        try:
            with open(self._data_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self._cursor = int(data.get("cursor") or 0)
        except Exception:  # noqa: BLE001
            self._cursor = 0

    def _save_state(self) -> None:
        try:
            with open(self._data_file, "w", encoding="utf-8") as fh:
                json.dump({"cursor": self._cursor}, fh, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            pass

    # ---------- 面板接口 ----------
    def _request(self, path: str, method: str = "GET", payload: dict | None = None,
                 timeout: int = 6) -> dict:
        if self.api_password:
            return self._secure_request(path, method, payload, timeout)
        url = self.api_base + path
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.api_token:
            req.add_header("X-WorkTrae-Token", self.api_token)
            req.add_header("X-Trae-Token", self.api_token)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                raise ApiError("面板拒绝了请求（接口令牌不一致，或面板已开启通讯密码需要填写）") from exc
            raise ApiError("面板返回 HTTP %s" % exc.code) from exc
        except urllib.error.URLError as exc:
            raise ApiError("连不上面板 %s（%s）" % (self.api_base, exc.reason)) from exc
        except Exception as exc:  # noqa: BLE001
            raise ApiError(str(exc)) from exc

    def _secure_request(self, path: str, method: str = "GET", payload: dict | None = None,
                        timeout: int = 6) -> dict:
        if SECURE is None:
            raise ApiError("插件缺少 secure.py，无法使用加密通讯")
        try:
            envelope = SECURE.make_envelope(self.api_password, method, path,
                                            payload or {}, self.api_token)
        except Exception as exc:  # noqa: BLE001
            raise ApiError("构造加密请求失败：%s" % exc) from exc
        data = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.api_base + "/api/secure", data=data, method="POST")
        req.add_header("Accept", "application/json")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                outer = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                raise ApiError("面板拒绝了加密请求（通讯密码不一致，或失败次数过多被暂时拦截）") from exc
            raise ApiError("面板返回 HTTP %s" % exc.code) from exc
        except urllib.error.URLError as exc:
            raise ApiError("连不上面板 %s（%s）" % (self.api_base, exc.reason)) from exc
        except Exception as exc:  # noqa: BLE001
            raise ApiError(str(exc)) from exc
        try:
            inner = SECURE.open_envelope(self.api_password, outer)
        except Exception as exc:  # noqa: BLE001
            raise ApiError("响应解密失败（通讯密码不一致或响应被篡改）") from exc
        status = int(inner.get("status") or 200)
        result = inner.get("data") if isinstance(inner.get("data"), dict) else {}
        if status == 403 and result.get("error") == "forbidden":
            raise ApiError("面板拒绝了请求：接口令牌不一致")
        if status >= 400 and not result.get("error"):
            raise ApiError("面板返回 HTTP %s" % status)
        return result

    async def _api(self, path: str, method: str = "GET", payload: dict | None = None,
                   timeout: int = 6) -> dict:
        return await asyncio.to_thread(self._request, path, method, payload, timeout)

    # ---------- 生命周期 ----------
    async def initialize(self) -> None:
        self._task = asyncio.create_task(self._poll_loop())
        logger.info("WorkTrae 签到助手已加载，面板 %s（%s），通报会话 %d 个",
                    self.api_base, "加密通讯" if self.api_password else "明文通讯",
                    len(self.targets))

    async def terminate(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
        logger.info("Trae / WorkBuddy 签到助手已停止")

    # ---------- 事件轮询与通报 ----------
    async def _poll_loop(self) -> None:
        await asyncio.sleep(5)
        while True:
            try:
                await self._poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.debug("Trae 事件轮询失败：%s", exc)
            interval = int(self._cfg("poll_interval", 10) or 10)
            await asyncio.sleep(max(3, min(60, interval)))

    async def _poll_once(self) -> None:
        result = await self._api("/api/events?since=%d&limit=50" % self._cursor)
        remote = int(result.get("cursor") or 0)
        if remote < self._cursor:  # 面板事件文件被清过，游标从头来
            logger.info("面板事件游标回退（%s -> 0），重新同步", self._cursor)
            self._cursor = 0
            self._save_state()
            result = await self._api("/api/events?since=0&limit=50")
        events = result.get("events") or []
        if not events:
            return
        for event in events:
            self._cursor = max(self._cursor, int(event.get("id") or 0))
            try:
                await self._handle_event(event)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Trae 事件处理失败：%s", exc)
        self._save_state()

    async def _handle_event(self, event: dict) -> None:
        kind = str(event.get("kind") or "")
        if kind not in ("run_done", "run_error") or not self.targets:
            return
        data = event.get("data") or {}
        vendor = str(data.get("vendor") or "trae")
        label = str(data.get("label") or VENDOR_NAMES.get(vendor, vendor))
        if kind == "run_done":
            all_done = bool(data.get("allDone"))
            if all_done and not bool(self._cfg("notify_on_success", True)):
                return
            if not all_done and not bool(self._cfg("notify_on_failure", True)):
                return
            text = self._format_run(data, event.get("ts"))
        else:
            if not bool(self._cfg("notify_on_failure", True)):
                return
            text = "❌ %s 签到进程启动失败\n原因：%s\n%s\n%s" % (
                label, data.get("reason") or "未知", data.get("error") or "",
                _fmt_ts(event.get("ts")))
        await self._broadcast(text)

    async def _broadcast(self, text: str) -> None:
        dead = []
        for target in self.targets:
            try:
                ok = await self.context.send_message(target, MessageChain().message(text))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Trae 通报发送异常 %s：%s", target, exc)
                ok = False
            if not ok:
                dead.append(target)
        if dead:
            # 会话被踢出群 / 机器人被移除后一直发失败，清掉免得每轮都卡
            self.config["notify_targets"] = [t for t in self.targets if t not in dead]
            self._save_config()
            logger.warning("Trae 通报会话失效，已移除：%s", ", ".join(dead))

    # ---------- 文案 ----------
    def _credit_suffix(self, item: dict) -> str:
        """只展示上游真实余额与本次真实变动，不把每日额度当本轮新增。"""
        before = item.get("creditsBefore")
        after = item.get("creditsAfter")
        delta = item.get("creditsDelta")
        gained = item.get("gained")
        fresh = item.get("status") == "签到成功"
        parts = []
        if fresh and before is not None and after is not None:
            text = "积分 %s → %s" % (_fmt_credit(before), _fmt_credit(after))
            if delta is not None:
                try:
                    text += "（%+.2f）" % float(delta)
                except (TypeError, ValueError):
                    pass
            parts.append(text)
        elif after is not None:
            parts.append("积分 %s" % _fmt_credit(after))
        elif item.get("credits") not in (None, "", "-"):
            parts.append("积分 %s" % _fmt_credit(item.get("credits")))
        if fresh and delta is None and gained not in (None, "", 0):
            parts.append("本次发放 +%s" % _fmt_credit(gained))
        return (" · " + " · ".join(parts)) if parts else ""

    def _format_run(self, data: dict, ts: Any) -> str:
        accounts = data.get("accounts") or []
        done = data.get("done")
        total = data.get("total")
        all_done = bool(data.get("allDone"))
        vendor = str(data.get("vendor") or "trae")
        label = str(data.get("label") or VENDOR_NAMES.get(vendor, vendor))
        statuses = [str(item.get("status") or "") for item in accounts]
        fresh = statuses.count("签到成功")
        already = statuses.count("已签到")
        if all_done and fresh == 0 and already > 0:
            head = "✅ %s 今日已签到（本次无新增领取）" % label
        elif all_done:
            head = "✅ %s 签到完成" % label
        else:
            head = "⚠️ %s 签到未全部完成" % label
        lines = [
            head,
            "时间：%s" % _fmt_ts(ts),
            "触发：%s" % (data.get("reason") or "未知"),
            "进度：%s/%s%s" % (done, total, "（全部已签到）" if all_done else ""),
        ]
        if data.get("summary"):
            lines.append("摘要：%s" % data["summary"])
        if accounts and bool(self._cfg("detail_accounts", True)):
            lines.append("明细：")
            for item in accounts[:20]:
                status = str(item.get("status") or "")
                ok = bool(item.get("ok"))
                if status == "签到成功":
                    mark = "✅"
                elif status == "已签到":
                    mark = "☑️"
                elif status == "未开放":
                    mark = "🚫"
                else:
                    mark = "✅" if ok else "❌"
                detail = str(item.get("detail") or "").strip()
                name = item.get("name") or "账号"
                if item.get("regionLabel"):
                    name = "%s（%s）" % (name, item.get("regionLabel"))
                suffix = self._credit_suffix(item)
                show_status = "今日已签到（本次未重复领取）" if status == "已签到" else status
                line = "%s %s · %s%s" % (mark, name, show_status, suffix)
                if detail and (not ok or not suffix):
                    line += "（%s）" % detail[:80]
                lines.append(line)
        return "\n".join(lines)

    def _format_status(self, status: dict, vendor: str = "trae") -> str:
        panel = status.get("panel") or {}
        progress = status.get("progress") or {}
        sch = status.get("schedule") or {}
        done = progress.get("done")
        total = progress.get("total")
        all_done = bool(progress.get("allDone"))
        state = "签到中" if panel.get("running") else "在线"
        label = VENDOR_NAMES.get(vendor, vendor)
        lines = [
            "🟢 %s 面板 %s %s" % (label, state, status.get("version") or ""),
            "今日 %s · 进度 %s/%s%s" % (status.get("today") or "-", done, total,
                                      "（全部签到）" if all_done else ""),
            "定时 %s · 下次 %s" % (sch.get("time") or "-",
                                 _fmt_ts(sch.get("nextRun")) or "-"),
            "补签：%s，每 %s 分钟最多 %s 次，截止 %s" % (
                "开" if sch.get("retryEnabled") else "关",
                sch.get("retryIntervalMin"), sch.get("retryMax"),
                sch.get("retryDeadline")),
        ]
        accounts = status.get("accounts") or []
        if accounts:
            lines.append("账号：")
            for acc in accounts[:30]:
                icon = {"done": "✅", "pending": "⏳",
                        "cooldown": "🕒", "off": "⏸"}.get(acc.get("state"), "•")
                name = acc.get("name") or "账号"
                if acc.get("regionLabel"):
                    name = "%s（%s）" % (name, acc.get("regionLabel"))
                line = "%s %s · %s" % (icon, name, acc.get("stateText") or "")
                if acc.get("credits") not in (None, ""):
                    line += " · 余额 %s" % acc.get("credits")
                if acc.get("cooldownMin"):
                    line += "（还剩 %s 分钟）" % acc.get("cooldownMin")
                lines.append(line)
        last = status.get("lastRun") or {}
        if last:
            lines.append("最近一轮：%s %s" % (_fmt_ts(last.get("at")),
                                            last.get("summary") or ""))
        return "\n".join(lines)

    # ---------- 指令实现（返回文本） ----------
    def _guard(self, event: AstrMessageEvent, vendor: str) -> str:
        """未开通通报的会话只放行 sub / help，其余返回拒绝提示。"""
        if self._session_allowed(event):
            return ""
        return self._deny_hint(vendor)

    async def _do_help(self, event: AstrMessageEvent, vendor: str) -> str:
        return _help_text(vendor)

    async def _do_status(self, event: AstrMessageEvent, vendor: str) -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        try:
            status = await self._api("/api/status")
        except ApiError as exc:
            return ("❌ %s\n\n面板可能没开。托盘图标里打开面板，"
                    "并确认接口端口没被防火墙挡住。" % exc)
        vendors = status.get("vendors") if isinstance(status, dict) else None
        if isinstance(vendors, dict) and vendors.get(vendor):
            info = vendors.get(vendor) or {}
            merged = dict(status)
            merged.update({
                "progress": info.get("progress") or {},
                "accounts": info.get("accounts") or [],
                "lastRun": info.get("lastRun"),
                "vendor": vendor,
                "vendorLabel": VENDOR_NAMES.get(vendor, vendor),
            })
            status = merged
        elif status.get("vendor") and status.get("vendor") != vendor:
            return ("⚠️ 面板当前上报的是 %s 数据，没有 %s 的数据；请确认面板已升级并切到该平台。"
                    % (status.get("vendorLabel") or status.get("vendor"),
                       VENDOR_NAMES.get(vendor, vendor)))
        if not status.get("progress"):
            cmd = "wb" if vendor == "workbuddy" else "trae"
            return "面板刚启动，还没整理出状态，过几秒再发 /%s st。" % cmd
        # 余额必须向面板实时查询，不能用状态快照里的缓存值
        try:
            fresh = await self._api("/api/accounts?vendor=%s&fresh=1" % vendor, timeout=90)
            fresh_accounts = fresh.get("accounts") or []
        except ApiError:
            fresh_accounts = []
        if fresh_accounts:
            status = dict(status)
            status["accounts"] = fresh_accounts
        return self._format_status(status, vendor)

    async def _do_checkin(self, event: AstrMessageEvent, vendor: str) -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        if not self._allow_checkin(event):
            return "⛔ 只有管理员能触发签到"
        try:
            result = await self._api("/api/checkin", "POST", {
                "reason": "QQ %s" % (event.get_sender_id() or ""),
                "vendor": vendor,
            })
        except ApiError as exc:
            return "❌ %s" % exc
        if not result.get("ok"):
            return "⚠️ %s" % (result.get("error") or "面板拒绝了这次请求")
        cmd = "wb" if vendor == "workbuddy" else "trae"
        tail = ("完成后会通报结果。" if self.targets
                else "当前没有订阅会话，想看结果先发 /%s sub。" % cmd)
        return "🚀 已通知面板开始 %s 签到，%s" % (VENDOR_NAMES.get(vendor, vendor), tail)

    async def _do_log(self, event: AstrMessageEvent, vendor: str, count: int = 0) -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        default = int(self._cfg("max_log_lines", 30) or 30)
        limit = max(5, min(200, int(count or 0) or default))
        try:
            result = await self._api("/api/logs?limit=%d" % limit)
        except ApiError as exc:
            return "❌ %s" % exc
        lines = result.get("lines") or []
        if not lines:
            return "今天还没有日志。"
        text = "\n".join(lines)
        if len(text) > 3000:
            text = text[-3000:]
        return "📄 最近 %d 行日志：\n%s" % (len(lines), text)

    async def _do_accounts(self, event: AstrMessageEvent, vendor: str) -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        cmd = "wb" if vendor == "workbuddy" else "trae"
        try:
            result = await self._api("/api/accounts?vendor=%s&fresh=1" % vendor, timeout=90)
        except ApiError as exc:
            return "❌ %s" % exc
        accounts = result.get("accounts") or []
        label = VENDOR_NAMES.get(vendor, vendor)
        if not accounts:
            return "%s 面板里还没有账号。发 /%s add 看怎么加。" % (label, cmd)
        lines = ["👥 %s 共 %d 个账号（余额实时查询）：" % (label, len(accounts))]
        for index, acc in enumerate(accounts[:30], 1):
            icon = {"done": "✅", "pending": "⏳",
                    "cooldown": "🕒", "off": "⏸"}.get(acc.get("state"), "•")
            name = acc.get("name") or "账号"
            if acc.get("regionLabel"):
                name = "%s（%s）" % (name, acc.get("regionLabel"))
            line = "%d. %s %s · %s" % (index, icon, name, acc.get("stateText") or "")
            if acc.get("credits") not in (None, ""):
                line += " · 余额 %s" % acc.get("credits")
            elif acc.get("creditsError"):
                line += " · 余额%s" % acc.get("creditsError")
            lines.append(line)
        return "\n".join(lines)

    async def _do_time(self, event: AstrMessageEvent, vendor: str, value: str = "") -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        cmd = "wb" if vendor == "workbuddy" else "trae"
        if not value:
            try:
                result = await self._api("/api/schedule")
            except ApiError as exc:
                return "❌ %s" % exc
            return "⏰ 定时签到：%s\n改时间发 /%s time 00:02" % (result.get("time") or "-", cmd)
        if not self._allow_admin(event):
            return "⛔ 只有管理员能改定时时间"
        try:
            result = await self._api("/api/schedule", "POST", {"time": value})
        except ApiError as exc:
            return "❌ %s" % exc
        if not result.get("ok"):
            return "⚠️ %s" % (result.get("error") or "改时间失败")
        return "✅ 定时签到已改为 %s，已写回面板配置" % result.get("time")

    async def _do_sub(self, event: AstrMessageEvent, vendor: str) -> str:
        if self._matching_targets(event):
            return "这个会话已经在通报列表里了，所有指令现在都能用。"
        ok, why = await self._can_manage(event, "开通通报")
        if not ok:
            return why
        umo = str(event.unified_msg_origin)
        targets = self.targets
        targets.append(umo)
        self.config["notify_targets"] = targets
        self._save_config()
        return "✅ 已订阅，签到结果会发到这里，所有指令已对当前会话开放。\n会话标识：%s" % umo

    async def _do_unsub(self, event: AstrMessageEvent, vendor: str) -> str:
        matched = self._matching_targets(event)
        if not matched:
            return "这个会话本来就没订阅。"
        ok, why = await self._can_manage(event, "取消通报")
        if not ok:
            return why
        self.config["notify_targets"] = [item for item in self.targets if item not in matched]
        self._save_config()
        return "✅ 已取消订阅，当前会话的指令也已停用。"

    async def _do_subs(self, event: AstrMessageEvent, vendor: str) -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        targets = self.targets
        if not targets:
            return "还没有订阅会话，在当前会话发 /trae sub（或 /wb sub）即可。"
        lines = ["📮 共 %d 个通报会话：" % len(targets)]
        lines += ["%d. %s" % (i, t) for i, t in enumerate(targets, 1)]
        return "\n".join(lines)

    async def _do_auto(self, event: AstrMessageEvent, vendor: str, mode: str = "") -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        if not self._allow_admin(event):
            return "⛔ 只有管理员能改通报开关"
        cmd = "wb" if vendor == "workbuddy" else "trae"
        text = str(mode or "").lower()
        if text in ("on", "开", "1", "true"):
            want = True
        elif text in ("off", "关", "0", "false"):
            want = False
        else:
            return ("用法：/%s auto on 或 /%s auto off\n当前：成功 %s · 失败 %s" % (
                cmd, cmd,
                "开" if self._cfg("notify_on_success", True) else "关",
                "开" if self._cfg("notify_on_failure", True) else "关"))
        self.config["notify_on_success"] = want
        self.config["notify_on_failure"] = want
        self._save_config()
        return "✅ 自动通报已%s" % ("打开" if want else "关闭")

    async def _do_test(self, event: AstrMessageEvent, vendor: str) -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        ok, why = await self._can_manage(event, "发送测试通报")
        if not ok:
            return why
        if not self.targets:
            cmd = "wb" if vendor == "workbuddy" else "trae"
            return "先发 /%s sub 订阅当前会话。" % cmd
        await self._broadcast("🧪 这是一条测试通报。\n时间：%s\n会话数：%d" % (
            _fmt_ts(datetime.now(BJ_TZ).isoformat(timespec="seconds")),
            len(self.targets)))
        return "已向 %d 个会话发送测试消息。" % len(self.targets)

    async def _do_add(self, event: AstrMessageEvent, vendor: str) -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        if vendor == "workbuddy":
            return ("WorkBuddy 账号要在装了客户端的机器上操作，机器人这边改不了：\n"
                    "1. 打开签到面板，切到 WorkBuddy\n"
                    "2. 点「读取本机账号」，自动解密国内版 / 国际版客户端登录态并入库\n"
                    "   或点「添加账号」→ 浏览器授权 / 手动填 token\n"
                    "3. 多账号就在客户端切到对应账号后重复第 2 步\n"
                    "4. 加完回这里发 /wb st 确认进度\n\n"
                    "面板按「国内版 / 国际版」分组管理，切换账号只会重写对应版本客户端的登录态，不会串版本。")
        return ("账号只能在客户端加，机器人这边改不了：\n"
                "1. 在装了 Trae 客户端的机器上打开签到面板\n"
                "2. 点「读取本机账号」，面板会从客户端配置里取 refreshToken 与设备号\n"
                "3. 多个账号就切到对应客户端账号后重复这一步\n"
                "4. 加完回这里发 /trae st 确认进度\n\n"
                "为什么不让机器人加：refreshToken 与设备私钥必须和本机客户端一致，"
                "远程填进去的换个设备就 20403。")

    async def _do_ping(self, event: AstrMessageEvent, vendor: str) -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        start = time.perf_counter()
        try:
            result = await self._api("/api/ping")
        except ApiError as exc:
            return "❌ %s" % exc
        cost = int((time.perf_counter() - start) * 1000)
        mode = "加密通讯（AES-256-GCM）" if self.api_password else "明文通讯"
        return ("✅ 面板在线，接口 v%s，往返 %d ms，%s\n地址：%s"
                % (result.get("api") or "?", cost, mode, self.api_base))

    async def _do_reload(self, event: AstrMessageEvent, vendor: str) -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        if not self._allow_admin(event):
            return "⛔ 只有机器人管理员能重载插件"
        asyncio.create_task(self._reload_later(str(event.unified_msg_origin)))
        return "🔄 正在重载插件，几秒后回一条结果。"

    async def _reload_later(self, umo: str) -> None:
        await asyncio.sleep(1)
        ok, err = False, "插件管理器不可用"
        try:
            reload_star = getattr(self.context, "reload_star", None)
            if reload_star is not None:
                ok, err = await reload_star(PLUGIN_NAME)
            else:
                manager = getattr(self.context, "_star_manager", None)
                if manager is not None:
                    ok, err = await manager.reload(PLUGIN_NAME)
        except Exception as exc:  # noqa: BLE001
            ok, err = False, str(exc)
        text = ("✅ 重载完成，插件 %s 已生效" % PLUGIN_VERSION if ok
                else "❌ 重载失败：%s" % (err or "未知错误"))
        try:
            await self.context.send_message(umo, MessageChain().message(text))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Trae 重载结果发送失败：%s", exc)

    async def _do_version(self, event: AstrMessageEvent, vendor: str) -> str:
        denied = self._guard(event, vendor)
        if denied:
            return denied
        panel = "未连接"
        try:
            result = await self._api("/api/ping")
            panel = "在线（接口 v%s）" % (result.get("api") or "?")
        except ApiError:
            pass
        mode = "已开启（AES-256-GCM）" if self.api_password else "未开启（明文）"
        return ("WorkTrae 插件 %s\n面板 %s\n地址 %s\n加密通讯 %s\n订阅 %d 个会话"
                % (PLUGIN_VERSION, panel, self.api_base, mode, len(self.targets)))

    # ---------- 指令组：/trae ----------
    @filter.command_group("trae")
    def trae(self):
        """Trae 自动签到：状态、远程签到、账号、日志与通报订阅"""

    @trae.command("st", alias={"status", "状态", "stut"})
    async def trae_st(self, event: AstrMessageEvent):
        """查看 Trae 面板状态与今日签到进度"""
        yield event.plain_result(await self._do_status(event, "trae"))

    @trae.command("qd", alias={"checkin", "签到"})
    async def trae_qd(self, event: AstrMessageEvent):
        """立刻触发一轮 Trae 签到"""
        yield event.plain_result(await self._do_checkin(event, "trae"))

    @trae.command("log", alias={"logs", "日志"})
    async def trae_log(self, event: AstrMessageEvent, count: int = 0):
        """查看最近运行日志，可带行数：/trae log 50"""
        yield event.plain_result(await self._do_log(event, "trae", count))

    @trae.command("acc", alias={"accounts", "账号"})
    async def trae_acc(self, event: AstrMessageEvent):
        """查看 Trae 账号列表与当前积分"""
        yield event.plain_result(await self._do_accounts(event, "trae"))

    @trae.command("time", alias={"时间"})
    async def trae_time(self, event: AstrMessageEvent, value: str = ""):
        """查看或修改每日定时签到时间：/trae time 00:02"""
        yield event.plain_result(await self._do_time(event, "trae", value))

    @trae.command("sub", alias={"订阅"})
    async def trae_sub(self, event: AstrMessageEvent):
        """让当前会话订阅签到通报并开放全部指令"""
        yield event.plain_result(await self._do_sub(event, "trae"))

    @trae.command("unsub", alias={"取消订阅"})
    async def trae_unsub(self, event: AstrMessageEvent):
        """取消当前会话的签到通报"""
        yield event.plain_result(await self._do_unsub(event, "trae"))

    @trae.command("subs", alias={"订阅列表"})
    async def trae_subs(self, event: AstrMessageEvent):
        """查看已订阅通报的会话列表"""
        yield event.plain_result(await self._do_subs(event, "trae"))

    @trae.command("auto", alias={"自动通报"})
    async def trae_auto(self, event: AstrMessageEvent, mode: str = ""):
        """开关自动通报：/trae auto on 或 off"""
        yield event.plain_result(await self._do_auto(event, "trae", mode))

    @trae.command("test", alias={"测试"})
    async def trae_test(self, event: AstrMessageEvent):
        """向已订阅会话发送一条测试通报"""
        yield event.plain_result(await self._do_test(event, "trae"))

    @trae.command("add", alias={"添加账号", "加号"})
    async def trae_add(self, event: AstrMessageEvent):
        """查看如何添加 Trae 账号"""
        yield event.plain_result(await self._do_add(event, "trae"))

    @trae.command("ping", alias={"连通"})
    async def trae_ping(self, event: AstrMessageEvent):
        """测试插件与签到面板的接口连通"""
        yield event.plain_result(await self._do_ping(event, "trae"))

    @trae.command("reload", alias={"重载"})
    async def trae_reload(self, event: AstrMessageEvent):
        """重载本插件（仅机器人管理员）"""
        yield event.plain_result(await self._do_reload(event, "trae"))

    @trae.command("ver", alias={"version", "版本"})
    async def trae_ver(self, event: AstrMessageEvent):
        """查看插件与面板版本信息"""
        yield event.plain_result(await self._do_version(event, "trae"))

    @trae.command("help", alias={"帮助", "?"})
    async def trae_help(self, event: AstrMessageEvent):
        """查看 Trae 签到指令帮助"""
        yield event.plain_result(await self._do_help(event, "trae"))

    # ---------- 指令组：/wb（别名 /workbuddy） ----------
    @filter.command_group("wb", alias={"workbuddy"})
    def wb(self):
        """WorkBuddy 自动签到：状态、远程签到、账号、日志与通报订阅"""

    @wb.command("st", alias={"status", "状态", "stut"})
    async def wb_st(self, event: AstrMessageEvent):
        """查看 WorkBuddy 面板状态与今日签到进度"""
        yield event.plain_result(await self._do_status(event, "workbuddy"))

    @wb.command("qd", alias={"checkin", "签到"})
    async def wb_qd(self, event: AstrMessageEvent):
        """立刻触发一轮 WorkBuddy 签到"""
        yield event.plain_result(await self._do_checkin(event, "workbuddy"))

    @wb.command("log", alias={"logs", "日志"})
    async def wb_log(self, event: AstrMessageEvent, count: int = 0):
        """查看最近运行日志，可带行数：/wb log 50"""
        yield event.plain_result(await self._do_log(event, "workbuddy", count))

    @wb.command("acc", alias={"accounts", "账号"})
    async def wb_acc(self, event: AstrMessageEvent):
        """查看 WorkBuddy 账号列表与当前积分"""
        yield event.plain_result(await self._do_accounts(event, "workbuddy"))

    @wb.command("time", alias={"时间"})
    async def wb_time(self, event: AstrMessageEvent, value: str = ""):
        """查看或修改每日定时签到时间：/wb time 00:02"""
        yield event.plain_result(await self._do_time(event, "workbuddy", value))

    @wb.command("sub", alias={"订阅"})
    async def wb_sub(self, event: AstrMessageEvent):
        """让当前会话订阅签到通报并开放全部指令"""
        yield event.plain_result(await self._do_sub(event, "workbuddy"))

    @wb.command("unsub", alias={"取消订阅"})
    async def wb_unsub(self, event: AstrMessageEvent):
        """取消当前会话的签到通报"""
        yield event.plain_result(await self._do_unsub(event, "workbuddy"))

    @wb.command("subs", alias={"订阅列表"})
    async def wb_subs(self, event: AstrMessageEvent):
        """查看已订阅通报的会话列表"""
        yield event.plain_result(await self._do_subs(event, "workbuddy"))

    @wb.command("auto", alias={"自动通报"})
    async def wb_auto(self, event: AstrMessageEvent, mode: str = ""):
        """开关自动通报：/wb auto on 或 off"""
        yield event.plain_result(await self._do_auto(event, "workbuddy", mode))

    @wb.command("test", alias={"测试"})
    async def wb_test(self, event: AstrMessageEvent):
        """向已订阅会话发送一条测试通报"""
        yield event.plain_result(await self._do_test(event, "workbuddy"))

    @wb.command("add", alias={"添加账号", "加号"})
    async def wb_add(self, event: AstrMessageEvent):
        """查看如何添加 WorkBuddy 账号"""
        yield event.plain_result(await self._do_add(event, "workbuddy"))

    @wb.command("ping", alias={"连通"})
    async def wb_ping(self, event: AstrMessageEvent):
        """测试插件与签到面板的接口连通"""
        yield event.plain_result(await self._do_ping(event, "workbuddy"))

    @wb.command("reload", alias={"重载"})
    async def wb_reload(self, event: AstrMessageEvent):
        """重载本插件（仅机器人管理员）"""
        yield event.plain_result(await self._do_reload(event, "workbuddy"))

    @wb.command("ver", alias={"version", "版本"})
    async def wb_ver(self, event: AstrMessageEvent):
        """查看插件与面板版本信息"""
        yield event.plain_result(await self._do_version(event, "workbuddy"))

    @wb.command("help", alias={"帮助", "?"})
    async def wb_help(self, event: AstrMessageEvent):
        """查看 WorkBuddy 签到指令帮助"""
        yield event.plain_result(await self._do_help(event, "workbuddy"))

    # ---------- 权限 ----------
    def _session_allowed(self, event: AstrMessageEvent) -> bool:
        if not bool(self._cfg("only_subscribed", True)):
            return True
        return self._is_subscribed(event)

    @staticmethod
    def _deny_hint(vendor: str = "trae") -> str:
        cmd = "wb" if vendor == "workbuddy" else "trae"
        return ("⛔ 当前会话还没开通通报。\n"
                "插件只对已开通通报的群聊 / 私聊开放，先发 /%s sub 开通："
                "群里需要群主或管理员，私聊直接发即可。" % cmd)

    def _is_subscribed(self, event: AstrMessageEvent) -> bool:
        return bool(self._matching_targets(event))

    def _matching_targets(self, event: AstrMessageEvent) -> list[str]:
        """找出当前会话对应的通报目标。

        开启隔离对话后群会话会被改写成「成员ID_群号」，同群不同人的 UMO 并不相同，
        因此群聊再按 event.get_group_id() 兜底匹配，避免只有开通人本人能用。
        """
        targets = self.targets
        umo = str(event.unified_msg_origin or "")
        if umo and umo in targets:
            return [umo]
        group_id = str(event.get_group_id() or "")
        if not group_id:
            return []
        matched = []
        for target in targets:
            _, message_type, session_id = _split_umo(target)
            if message_type != "GroupMessage":
                continue
            if (session_id == group_id
                    or session_id.endswith("_" + group_id)
                    or session_id.endswith("%" + group_id)):
                matched.append(target)
        return matched

    def _allow_admin(self, event: AstrMessageEvent) -> bool:
        admins = [str(x).strip() for x in (self._cfg("admin_ids", []) or [])
                  if str(x).strip()]
        sender = str(event.get_sender_id() or "")
        is_admin = False
        try:
            is_admin = bool(event.is_admin())
        except Exception:  # noqa: BLE001
            pass
        if admins:
            return sender in admins or is_admin
        return is_admin

    def _allow_checkin(self, event: AstrMessageEvent) -> bool:
        if bool(self._cfg("checkin_anyone", True)):
            return True
        return self._allow_admin(event)

    async def _can_manage(self, event: AstrMessageEvent, action: str = "这个操作"):
        """群聊里要求群主/管理员；私聊不限；机器人管理员始终放行。"""
        group_id = str(event.get_group_id() or "")
        if not group_id:
            return True, ""
        if self._allow_admin(event):
            return True, ""
        sender = str(event.get_sender_id() or "")
        group = getattr(event.message_obj, "group", None)
        owner = str(getattr(group, "group_owner", "") or "") if group else ""
        admins = [str(x) for x in (getattr(group, "group_admins", None) or [])] if group else []
        if (owner and sender == owner) or sender in admins:
            return True, ""
        raw = getattr(event.message_obj, "raw_message", None)
        sender_info = raw.get("sender") if isinstance(raw, dict) else None
        if isinstance(sender_info, dict) and str(sender_info.get("role") or "") in ("owner", "admin"):
            return True, ""
        bot = getattr(event, "bot", None)
        if bot is not None:
            try:
                info = await bot.call_action("get_group_member_info",
                                             group_id=_as_id(group_id),
                                             user_id=_as_id(sender), no_cache=True)
                if isinstance(info, dict) and str(info.get("role") or "") in ("owner", "admin"):
                    return True, ""
            except Exception as exc:  # noqa: BLE001
                logger.debug("Trae 查询群成员身份失败：%s", exc)
        return False, ("⛔ 群里%s需要群主或管理员权限。\n"
                       "私聊我直接发就行。" % action)
