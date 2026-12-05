"""Trae 自动签到面板的 AstrBot 插件：远程签到、查状态日志、结果通报。"""

from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools, register
from astrbot.core.message.message_event_result import MessageChain

PLUGIN_NAME = "astrbot_plugin_trae_checkin"
PLUGIN_VERSION = "1.2.0"
BJ_TZ = timezone(timedelta(hours=8))

HELP_TEXT = """🌿 Trae 自动签到助手

只对已开通通报的群聊 / 私聊开放。当前会话没开通时，除 /trae sub 与 /trae help 外的指令都会被拒绝。

/trae st · 面板状态与今日进度
/trae qd · 立刻签到一轮
/trae log [条数] · 最近运行日志
/trae acc · 账号与余额
/trae time · 查看定时时间
/trae time 00:02 · 改定时时间
/trae sub · 当前会话接收通报
/trae unsub · 取消当前会话通报
/trae subs · 通报会话列表
/trae auto on|off · 开关自动通报
/trae test · 发一条测试消息
/trae add · 怎么加账号
/trae ping · 测接口连通
/trae reload · 重载本插件
/trae ver · 版本信息

群里开通或取消通报需要群主或管理员，私聊发送即可。"""

SUB_ALIASES = {
    "help": "help", "帮助": "help", "?": "help",
    "st": "status", "status": "status", "状态": "status", "stut": "status",
    "qd": "checkin", "checkin": "checkin", "签到": "checkin",
    "log": "log", "logs": "log", "日志": "log",
    "acc": "accounts", "accounts": "accounts", "账号": "accounts",
    "time": "time", "时间": "time",
    "sub": "sub", "订阅": "sub",
    "unsub": "unsub", "取消订阅": "unsub",
    "subs": "subs", "订阅列表": "subs",
    "auto": "auto", "自动通报": "auto",
    "test": "test", "测试": "test",
    "ping": "ping", "连通": "ping",
    "add": "add", "添加账号": "add", "加号": "add",
    "reload": "reload", "重载": "reload",
    "ver": "version", "version": "version", "版本": "version",
}


class ApiError(Exception):
    """面板接口不可用或返回异常。"""


@register(PLUGIN_NAME, "Damianjiang", "Trae 自动签到助手（端口通讯）",
          PLUGIN_VERSION, "https://github.com/Damianjiang/Trae-AutoCheckin")
class TraeCheckinPlugin(Star):
    # 未开通通报的会话只放行开通与帮助，其余指令一律拒绝
    OPEN_ACTIONS = ("sub", "help")

    def __init__(self, context: Context, config: AstrBotConfig = None):
        super().__init__(context)
        self.config: AstrBotConfig = config or {}
        self._task: asyncio.Task | None = None
        self._cursor = 0
        self._data_file = self._resolve_data_file()
        self._load_state()

    # ---------- 配置 ----------
    def _cfg(self, key, default=None):
        value = self.config.get(key, default)
        return default if value is None else value

    @property
    def api_base(self) -> str:
        return str(self._cfg("api_base", "http://127.0.0.1:8791")).rstrip("/")

    @property
    def api_token(self) -> str:
        return str(self._cfg("api_token", "") or "")

    @property
    def targets(self) -> list[str]:
        raw = self._cfg("notify_targets", []) or []
        return [str(item).strip() for item in raw if str(item).strip()]

    def _save_config(self):
        try:
            self.config.save_config()
        except Exception as exc:                        # noqa: BLE001
            logger.warning("Trae 插件保存配置失败：%s", exc)

    def _resolve_data_file(self) -> str:
        try:
            data_dir = StarTools.get_data_dir(PLUGIN_NAME)
        except Exception:                               # noqa: BLE001
            data_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        os.makedirs(data_dir, exist_ok=True)
        return os.path.join(str(data_dir), "state.json")

    def _load_state(self):
        try:
            with open(self._data_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._cursor = int(data.get("cursor") or 0)
        except Exception:                               # noqa: BLE001
            self._cursor = 0

    def _save_state(self):
        try:
            with open(self._data_file, "w", encoding="utf-8") as f:
                json.dump({"cursor": self._cursor}, f, ensure_ascii=False)
        except Exception:                               # noqa: BLE001
            pass

    # ---------- 面板接口 ----------
    def _request(self, path, method="GET", payload=None, timeout=6):
        url = self.api_base + path
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.api_token:
            req.add_header("X-Trae-Token", self.api_token)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ApiError("面板返回 HTTP %s" % exc.code) from exc
        except urllib.error.URLError as exc:
            raise ApiError("连不上面板 %s（%s）" % (self.api_base, exc.reason)) from exc
        except Exception as exc:                        # noqa: BLE001
            raise ApiError(str(exc)) from exc

    async def _api(self, path, method="GET", payload=None):
        return await asyncio.to_thread(self._request, path, method, payload)

    # ---------- 生命周期 ----------
    async def initialize(self):
        self._task = asyncio.create_task(self._poll_loop())
        logger.info("Trae 签到助手已加载，面板 %s，通报会话 %d 个",
                    self.api_base, len(self.targets))

    async def terminate(self):
        if self._task and not self._task.done():
            self._task.cancel()
        logger.info("Trae 签到助手已停止")

    # ---------- 事件轮询 ----------
    async def _poll_loop(self):
        await asyncio.sleep(5)
        while True:
            try:
                await self._poll_once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:                    # noqa: BLE001
                logger.debug("Trae 事件轮询失败：%s", exc)
            interval = int(self._cfg("poll_interval", 10) or 10)
            await asyncio.sleep(max(3, min(60, interval)))

    async def _poll_once(self):
        result = await self._api("/api/events?since=%d&limit=50" % self._cursor)
        remote = int(result.get("cursor") or 0)
        if remote < self._cursor:               # 面板事件文件被清过，游标从头来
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
            except Exception as exc:                    # noqa: BLE001
                logger.warning("Trae 事件处理失败：%s", exc)
        self._save_state()

    async def _handle_event(self, event):
        kind = str(event.get("kind") or "")
        if kind not in ("run_done", "run_error") or not self.targets:
            return
        data = event.get("data") or {}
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
            text = "❌ Trae 签到进程启动失败\n原因：%s\n%s\n%s" % (
                data.get("reason") or "未知", data.get("error") or "",
                _fmt_ts(event.get("ts")))
        await self._broadcast(text)

    async def _broadcast(self, text):
        dead = []
        for target in self.targets:
            try:
                ok = await self.context.send_message(target, MessageChain().message(text))
            except Exception as exc:                    # noqa: BLE001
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
    def _format_run(self, data, ts):
        accounts = data.get("accounts") or []
        done = data.get("done")
        total = data.get("total")
        all_done = bool(data.get("allDone"))
        head = "✅ Trae 签到完成" if all_done else "⚠️ Trae 签到未全部完成"
        lines = [
            head,
            "时间：%s" % _fmt_ts(ts),
            "触发：%s" % (data.get("reason") or "未知"),
            "进度：%s/%s%s" % (done, total, "（全部签到）" if all_done else ""),
        ]
        if data.get("summary"):
            lines.append("摘要：%s" % data["summary"])
        if accounts and bool(self._cfg("detail_accounts", True)):
            lines.append("明细：")
            for item in accounts[:20]:
                mark = "✅" if item.get("ok") else "❌"
                detail = str(item.get("detail") or "").strip()
                line = "%s %s · %s" % (mark, item.get("name") or "账号",
                                       item.get("status") or "")
                if detail and not item.get("ok"):
                    line += "（%s）" % detail[:80]
                lines.append(line)
        return "\n".join(lines)

    def _format_status(self, status):
        panel = status.get("panel") or {}
        progress = status.get("progress") or {}
        sch = status.get("schedule") or {}
        done = progress.get("done")
        total = progress.get("total")
        all_done = bool(progress.get("allDone"))
        state = "签到中" if panel.get("running") else "在线"
        lines = [
            "🟢 Trae 面板 %s %s" % (state, status.get("version") or ""),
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
            for acc in accounts[:20]:
                icon = {"done": "✅", "pending": "⏳",
                        "cooldown": "🕒", "off": "⏸"}.get(acc.get("state"), "•")
                line = "%s %s · %s" % (icon, acc.get("name") or "账号",
                                       acc.get("stateText") or "")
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

    # ---------- 指令 ----------
    @filter.command("trae")
    async def trae(self, event: AstrMessageEvent):
        parts = str(event.message_str or "").strip().split()
        sub = parts[1].lower() if len(parts) > 1 else "help"
        args = parts[2:]
        action = SUB_ALIASES.get(sub, "")
        if not action:
            yield event.plain_result("没有这个子指令：%s\n\n%s" % (sub, HELP_TEXT))
            return
        if not self._session_allowed(event, action):
            yield event.plain_result(self._deny_hint())
            return
        handler = getattr(self, "_cmd_" + action)
        text = await handler(event, args)
        if text:
            yield event.plain_result(text)

    async def _cmd_help(self, event, args):
        return HELP_TEXT

    async def _cmd_status(self, event, args):
        try:
            status = await self._api("/api/status")
        except ApiError as exc:
            return ("❌ %s\n\n面板可能没开。托盘图标里打开面板，"
                    "并确认接口端口没被防火墙挡住。" % exc)
        if not status.get("progress"):
            return "面板刚启动，还没整理出状态，过几秒再发 /trae st。"
        return self._format_status(status)

    async def _cmd_checkin(self, event, args):
        if not self._allow_checkin(event):
            return "⛔ 只有管理员能触发签到"
        try:
            result = await self._api("/api/checkin", "POST",
                                     {"reason": "QQ %s" % (event.get_sender_id() or "")})
        except ApiError as exc:
            return "❌ %s" % exc
        if not result.get("ok"):
            return "⚠️ %s" % (result.get("error") or "面板拒绝了这次请求")
        tail = ("完成后会通报结果。" if self.targets
                else "当前没有订阅会话，想看结果先发 /trae sub。")
        return "🚀 已通知面板开始签到，%s" % tail

    async def _cmd_log(self, event, args):
        limit = _to_int(args[0] if args else None,
                        int(self._cfg("max_log_lines", 30)))
        limit = max(5, min(200, limit))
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

    async def _cmd_accounts(self, event, args):
        try:
            result = await self._api("/api/accounts")
        except ApiError as exc:
            return "❌ %s" % exc
        accounts = result.get("accounts") or []
        if not accounts:
            return "面板里还没有账号。发 /trae add 看怎么加。"
        lines = ["👥 共 %d 个账号：" % len(accounts)]
        for index, acc in enumerate(accounts[:30], 1):
            icon = {"done": "✅", "pending": "⏳",
                    "cooldown": "🕒", "off": "⏸"}.get(acc.get("state"), "•")
            line = "%d. %s %s · %s" % (index, icon, acc.get("name") or "账号",
                                       acc.get("stateText") or "")
            if acc.get("credits") not in (None, ""):
                line += " · 余额 %s" % acc.get("credits")
            lines.append(line)
        return "\n".join(lines)

    async def _cmd_time(self, event, args):
        if not args:
            try:
                result = await self._api("/api/schedule")
            except ApiError as exc:
                return "❌ %s" % exc
            return "⏰ 定时签到：%s\n改时间发 /trae time 00:02" % (result.get("time") or "-")
        if not self._allow_admin(event):
            return "⛔ 只有管理员能改定时时间"
        try:
            result = await self._api("/api/schedule", "POST", {"time": args[0]})
        except ApiError as exc:
            return "❌ %s" % exc
        if not result.get("ok"):
            return "⚠️ %s" % (result.get("error") or "改时间失败")
        return "✅ 定时签到已改为 %s，已写回面板配置" % result.get("time")

    async def _cmd_sub(self, event, args):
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

    async def _cmd_unsub(self, event, args):
        matched = self._matching_targets(event)
        if not matched:
            return "这个会话本来就没订阅。"
        ok, why = await self._can_manage(event, "取消通报")
        if not ok:
            return why
        targets = [item for item in self.targets if item not in matched]
        self.config["notify_targets"] = targets
        self._save_config()
        return "✅ 已取消订阅，当前会话的指令也已停用。"

    async def _cmd_subs(self, event, args):
        targets = self.targets
        if not targets:
            return "还没有订阅会话，在当前会话发 /trae sub 即可。"
        lines = ["📮 共 %d 个通报会话：" % len(targets)]
        lines += ["%d. %s" % (i, t) for i, t in enumerate(targets, 1)]
        return "\n".join(lines)

    async def _cmd_auto(self, event, args):
        if not self._allow_admin(event):
            return "⛔ 只有管理员能改通报开关"
        text = (args[0].lower() if args else "")
        if text in ("on", "开", "1", "true"):
            want = True
        elif text in ("off", "关", "0", "false"):
            want = False
        else:
            return ("用法：/trae auto on 或 /trae auto off\n当前：成功 %s · 失败 %s" % (
                "开" if self._cfg("notify_on_success", True) else "关",
                "开" if self._cfg("notify_on_failure", True) else "关"))
        self.config["notify_on_success"] = want
        self.config["notify_on_failure"] = want
        self._save_config()
        return "✅ 自动通报已%s" % ("打开" if want else "关闭")

    async def _cmd_test(self, event, args):
        ok, why = await self._can_manage(event, "发送测试通报")
        if not ok:
            return why
        if not self.targets:
            return "先发 /trae sub 订阅当前会话。"
        await self._broadcast("🧪 这是一条测试通报。\n时间：%s\n会话数：%d" % (
            _fmt_ts(datetime.now(BJ_TZ).isoformat(timespec="seconds")),
            len(self.targets)))
        return "已向 %d 个会话发送测试消息。" % len(self.targets)

    async def _cmd_ping(self, event, args):
        start = time.perf_counter()
        try:
            result = await self._api("/api/ping")
        except ApiError as exc:
            return "❌ %s" % exc
        cost = int((time.perf_counter() - start) * 1000)
        return ("✅ 面板在线，接口 v%s，往返 %d ms\n地址：%s"
                % (result.get("api") or "?", cost, self.api_base))

    async def _cmd_add(self, event, args):
        return ("账号只能在客户端加，机器人这边改不了：\n"
                "1. 在装了 Trae 客户端的机器上打开签到面板\n"
                "2. 点「读取本机账号」，面板会从客户端配置里取 refreshToken 与设备号\n"
                "3. 多个账号就切到对应客户端账号后重复这一步\n"
                "4. 加完回这里发 /trae st 确认进度\n\n"
                "为什么不让机器人加：refreshToken 与设备私钥必须和本机客户端一致，"
                "远程填进去的换个设备就 20403。")

    async def _cmd_reload(self, event, args):
        if not self._allow_admin(event):
            return "⛔ 只有机器人管理员能重载插件"
        asyncio.create_task(self._reload_later(str(event.unified_msg_origin)))
        return "🔄 正在重载插件，几秒后回一条结果。"

    async def _reload_later(self, umo):
        await asyncio.sleep(1)
        ok, err = False, "插件管理器不可用"
        try:
            manager = getattr(self.context, "_star_manager", None)
            if manager is not None:
                ok, err = await manager.reload(PLUGIN_NAME)
        except Exception as exc:                        # noqa: BLE001
            ok, err = False, str(exc)
        text = ("✅ 重载完成，插件 %s 已生效" % PLUGIN_VERSION if ok
                else "❌ 重载失败：%s" % (err or "未知错误"))
        try:
            await self.context.send_message(umo, MessageChain().message(text))
        except Exception as exc:                        # noqa: BLE001
            logger.warning("Trae 重载结果发送失败：%s", exc)

    async def _cmd_version(self, event, args):
        panel = "未连接"
        try:
            result = await self._api("/api/ping")
            panel = "在线（接口 v%s）" % (result.get("api") or "?")
        except ApiError:
            pass
        return ("插件 %s\n面板 %s\n地址 %s\n订阅 %d 个会话"
                % (PLUGIN_VERSION, panel, self.api_base, len(self.targets)))

    # ---------- 权限 ----------
    def _session_allowed(self, event: AstrMessageEvent, action: str) -> bool:
        """未开通通报的会话只能用 sub / help，其余指令统一拒绝。"""
        if action in self.OPEN_ACTIONS:
            return True
        if not bool(self._cfg("only_subscribed", True)):
            return True
        return self._is_subscribed(event)

    @staticmethod
    def _deny_hint() -> str:
        return ("⛔ 当前会话还没开通通报。\n"
                "插件只对已开通通报的群聊 / 私聊开放，先发 /trae sub 开通："
                "群里需要群主或管理员，私聊直接发即可。")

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
        except Exception:                               # noqa: BLE001
            pass
        if admins:
            return sender in admins or is_admin
        return is_admin

    def _allow_checkin(self, event: AstrMessageEvent) -> bool:
        if bool(self._cfg("checkin_anyone", True)):
            return True
        return self._allow_admin(event)

    async def _can_manage(self, event: AstrMessageEvent, action="这个操作"):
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
            except Exception as exc:                    # noqa: BLE001
                logger.debug("Trae 查询群成员身份失败：%s", exc)
        return False, ("⛔ 群里%s需要群主或管理员权限。\n"
                       "私聊我直接发就行。" % action)


def _split_umo(target: str):
    """拆 platform:message_type:session_id，格式不对时返回空串。"""
    parts = str(target or "").split(":", 2)
    if len(parts) != 3:
        return "", "", ""
    return parts[0], parts[1], parts[2]


def _as_id(value):
    text = str(value or "").strip()
    return int(text) if text.isdigit() else text


def _to_int(value, default):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _fmt_ts(value) -> str:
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
