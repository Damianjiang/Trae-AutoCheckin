#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Trae 自动签到 · 无界面常驻调度器（服务器 / 无显卡环境专用）

桌面面板（trae_gui.py）的定时逻辑跑在 tkinter 的 after() 里，窗口一关调度就没了；
无显示器的服务器连窗口都开不起来。这个脚本把同一套定时/补签规则搬到纯命令行，
只依赖标准库，读同一个 trae_gui_config.json，签到结果写同一份日志。

用法：
    python3 trae_daemon.py            # 常驻，按配置里的时间自动签到 + 补签
    python3 trae_daemon.py --once     # 立刻签一次就退出（给 cron 用）
    python3 trae_daemon.py --check    # 只看今天签没签，不发请求

环境变量：
    TRAE_GUI_CONFIG   指定配置文件路径（默认脚本同目录 trae_gui_config.json）
    TRAE_HTTP_TIMEOUT 单请求超时秒数（默认 12）
    TRAE_FORCE_IPV4   默认 1，只走 IPv4；服务器有 IPv6 出口可设 0
"""
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    import paths as _paths
    _cfg_default = _paths.trae_config_file()
    LOG_DIR = _paths.LOG_DIR
    LOCK_FILE = _paths.daemon_lock_file()
    STATE_FILE = _paths.trae_state_file()
    _wb_cfg = _paths.workbuddy_config_file()
    WB_STATE_FILE = _paths.workbuddy_state_file()
except Exception:
    _cfg_default = os.path.join(HERE, 'trae_gui_config.json')
    LOG_DIR = os.path.join(HERE, 'logs')
    LOCK_FILE = os.path.join(HERE, '.trae_daemon.lock')
    STATE_FILE = os.path.join(HERE, '.trae_checkin_state.json')
    _wb_cfg = os.path.join(HERE, 'config', 'workbuddy_gui_config.json')
    WB_STATE_FILE = os.path.join(HERE, 'data', 'workbuddy_checkin_state.json')
CFG_FILE = os.getenv('TRAE_GUI_CONFIG', '').strip() or _cfg_default
WB_CFG_FILE = os.getenv('WORKBUDDY_GUI_CONFIG', '').strip() or _wb_cfg
CHECKIN = os.path.join(HERE, 'trae_checkin.py')
WB_CHECKIN = os.path.join(HERE, 'workbuddy_checkin.py')
TICK_SEC = 30
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
CST = timezone(timedelta(hours=8))


def now():
    return datetime.now(CST)


def stamp():
    return now().strftime('%H:%M:%S')


def log(msg, echo=True):
    line = msg if msg == '' else '[%s] %s' % (stamp(), msg)
    if echo:
        print(line, flush=True)
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(os.path.join(LOG_DIR, now().strftime('%Y-%m-%d.log')), 'a', encoding='utf-8') as fh:
            fh.write(line + '\n')
    except Exception:
        pass


# ---------- 单实例 ----------
def pid_alive(pid):
    if pid <= 0:
        return False
    if os.name == 'nt':
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            code = ctypes.c_ulong()
            ok = k32.GetExitCodeProcess(handle, ctypes.byref(code))
            k32.CloseHandle(handle)
            return bool(ok) and code.value == 259      # STILL_ACTIVE
        except Exception:
            return False
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def acquire_lock():
    for _ in range(2):
        try:
            fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                with open(LOCK_FILE, 'r', encoding='utf-8') as fh:
                    other = int((fh.read() or '0').strip() or 0)
            except Exception:
                other = 0
            if other and pid_alive(other):
                log('已有调度进程在运行（PID %d），本次退出' % other)
                return False
            try:
                os.remove(LOCK_FILE)
            except OSError:
                pass
    log('拿不到运行锁（%s），本次退出' % LOCK_FILE)
    return False


def release_lock():
    try:
        os.remove(LOCK_FILE)
    except OSError:
        pass


# ---------- 配置 ----------
def load_cfg():
    with open(CFG_FILE, 'r', encoding='utf-8') as fh:
        return json.load(fh)


def save_cfg(cfg):
    tmp = CFG_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, CFG_FILE)


def schedule_of(cfg):
    sch = cfg.get('schedule') or {}
    return {
        'time': str(sch.get('time') or '00:02'),
        'retryEnabled': bool(sch.get('retryEnabled', True)),
        'retryIntervalMin': int(sch.get('retryIntervalMin') or 60),
        'retryMax': int(sch.get('retryMax') or 6),
        'retryDeadline': str(sch.get('retryDeadline') or '23:30'),
        'catchUp': bool(sch.get('catchUp', True)),
    }


def parse_hhmm(text, default=(0, 2)):
    try:
        hh, mm = str(text).replace('：', ':').split(':')[:2]
        hh, mm = int(hh), int(mm)
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return hh, mm
    except Exception:
        pass
    return default


def enabled_accounts(cfg):
    return [a for a in (cfg.get('accounts') or []) if a.get('enabled', True)]


def acct_key(acc):
    # 与 trae_checkin._acct_key 完全一致，否则查不到当日签到状态会重复请求接口
    return (str(acc.get('uid') or '').strip()
            or str(acc.get('_name') or '').strip()
            or str(acc.get('name') or '').strip()
            or 'default')


def done_keys():
    # 状态文件跨天必须视为空：trae_checkin.load_state 是按 date 自动清空的，
    # 这里若照抄旧文件，第二天会误判「已签」直接跳过。
    try:
        with open(STATE_FILE, 'r', encoding='utf-8') as fh:
            st = json.load(fh)
    except Exception:
        return {}
    if str(st.get('date') or '') != now().strftime('%Y-%m-%d'):
        return {}
    return st.get('done') or {}


def count_done(cfg):
    done = done_keys()
    accounts = enabled_accounts(cfg)
    return sum(1 for a in accounts if acct_key(a) in done), len(accounts)


def all_done(cfg):
    done, total = count_done(cfg)
    return total > 0 and done >= total


# ---------- WorkBuddy（国内 / 国际） ----------
def load_wb_cfg():
    with open(WB_CFG_FILE, 'r', encoding='utf-8') as fh:
        return json.load(fh)


def save_wb_cfg(cfg):
    tmp = WB_CFG_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, WB_CFG_FILE)


def wb_enabled_accounts(cfg):
    return [a for a in (cfg.get('accounts') or [])
            if a.get('enabled', True) and (a.get('accessToken') or a.get('refreshToken'))]


def wb_acct_key(acc):
    # 与 workbuddy_checkin.acct_key 保持一致：区域|uid，避免国内/国际撞键
    uid = str(acc.get('uid') or '').strip()
    domain = str(acc.get('domain') or '').strip().lower()
    region = acc.get('region') or (
        'global' if (domain.endswith('.workbuddy.ai') or domain == 'workbuddy.ai'
                     or domain.endswith('.codebuddy.ai') or domain == 'codebuddy.ai') else 'cn')
    if uid:
        return '%s|%s' % (region, uid)
    return str(acc.get('name') or '').strip() or 'default'


def wb_done_keys():
    try:
        with open(WB_STATE_FILE, 'r', encoding='utf-8') as fh:
            st = json.load(fh)
    except Exception:
        return {}
    if str(st.get('date') or '') != now().strftime('%Y-%m-%d'):
        return {}
    return st.get('done') or {}


def wb_count_done(cfg):
    done = wb_done_keys()
    accounts = wb_enabled_accounts(cfg)
    return sum(1 for a in accounts if wb_acct_key(a) in done), len(accounts)


def wb_all_done(cfg):
    done, total = wb_count_done(cfg)
    return total > 0 and done >= total


def build_wb_payload(cfg):
    accounts = []
    for acc in wb_enabled_accounts(cfg):
        item = {}
        for key in ('accessToken', 'refreshToken', 'uid', 'uin', 'name', 'nickname',
                    'region', 'domain', 'source', 'client', 'enterpriseId'):
            value = str(acc.get(key) or '').strip()
            if value:
                item[key] = value
        try:
            expires = int(acc.get('expiresAt') or 0)
        except Exception:
            expires = 0
        if expires:
            item['expiresAt'] = expires
        accounts.append(item)
    payload = {}
    if accounts:
        payload['accounts'] = accounts
    push = {k: v for k, v in (cfg.get('push') or {}).items() if str(v or '').strip()}
    if push:
        payload['push'] = push
    return payload


def run_wb_checkin(reason):
    if not os.path.isfile(WB_CHECKIN):
        log('[WorkBuddy] ❌ 找不到 workbuddy_checkin.py，无法签到')
        return False, -1
    try:
        cfg = load_wb_cfg()
        payload = build_wb_payload(cfg)
    except Exception as e:
        log('[WorkBuddy] ❌ 读取配置失败：%s' % e)
        return False, -1
    accounts = payload.get('accounts') or []
    if not accounts:
        log('[WorkBuddy] ❌ 没有可用账号')
        return False, -1
    env = os.environ.copy()
    env.pop('WORKBUDDY_CONFIG', None)
    env['WORKBUDDY_CONFIG'] = json.dumps(payload, ensure_ascii=False)
    push = payload.get('push') or {}
    if push.get('qywxToken'):
        env['QYWX_TOKEN'] = str(push['qywxToken'])
    if push.get('plusplusToken'):
        env['PLUSPLUS_TOKEN'] = str(push['plusplusToken'])
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUNBUFFERED'] = '1'
    log('')
    log('▶ [WorkBuddy] 开始签到（%s），启用账号 %d 个' % (reason, len(accounts)))
    try:
        proc = subprocess.Popen([sys.executable, '-u', WB_CHECKIN], cwd=HERE, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=CREATE_NO_WINDOW)
    except Exception as e:
        log('[WorkBuddy] ❌ 启动签到进程失败：%s' % e)
        return False, -1
    for raw in iter(proc.stdout.readline, b''):
        line = raw.decode('utf-8', 'replace').rstrip('\r\n')
        if line.strip():
            print(line, flush=True)
            log(line, echo=False)
    proc.wait()
    code = proc.returncode
    log('⏹ [WorkBuddy] 本轮结束：退出码 %s' % code)
    return True, code


# ---------- 交给签到脚本的配置 ----------
def build_payload(cfg):
    """与面板的 build_trae_config 保持一致：只送非空字段，设备号按账号真实注册号现算。"""
    try:
        import trae_checkin as checkin
    except Exception:
        checkin = None
    accounts = []
    for acc in cfg.get('accounts') or []:
        if not acc.get('enabled', True):
            continue
        item = {}
        for key in ('refreshToken', 'accessToken', 'uid', 'name', 'deviceId',
                    'realDeviceId', 'checkinDeviceId', 'deviceKeyPem', 'devicePubPem', 'machineId'):
            value = str(acc.get(key) or '').strip()
            if value:
                item[key] = value
        if checkin is not None:
            try:
                import contextlib
                import io
                with contextlib.redirect_stdout(io.StringIO()):
                    owned = checkin.account_real_device_ids(acc)
                # 只补空值，不覆盖账号自己的号：同一台机器上的多个账号会共用
                # 客户端设备号，签到奖励按设备每天只发一次，共用就互相顶掉。
                if owned and not str(item.get('checkinDeviceId') or '').strip():
                    item['checkinDeviceId'] = owned[0]
            except Exception:
                pass
        if item.get('refreshToken') or item.get('accessToken'):
            accounts.append(item)
    if accounts and checkin is not None:
        try:
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                checkin.assign_distinct_checkin_devices(accounts)
        except Exception:
            pass
    payload = {}
    if accounts:
        payload['accounts'] = accounts
    device = {k: v for k, v in (cfg.get('device') or {}).items() if str(v or '').strip()}
    if device:
        payload['device'] = device
    push = {k: v for k, v in (cfg.get('push') or {}).items() if str(v or '').strip()}
    if push:
        payload['push'] = push
    return payload


def run_checkin(reason):
    """跑一轮签到，逐行转进日志与 stdout。返回 (是否启动成功, 退出码)。"""
    if not os.path.isfile(CHECKIN):
        log('❌ 找不到 trae_checkin.py，无法签到')
        return False, -1
    try:
        cfg = load_cfg()
        payload = build_payload(cfg)
    except Exception as e:
        log('❌ 读取配置失败：%s' % e)
        return False, -1
    accounts = payload.get('accounts') or []
    if not accounts:
        log('❌ 没有可用账号（缺 refreshToken / accessToken）')
        return False, -1

    env = os.environ.copy()
    for key in ('TRAE_CONFIG', 'TRAE_ACCOUNTS', 'TRAE_ONLY'):
        env.pop(key, None)
    env['TRAE_CONFIG'] = json.dumps(payload, ensure_ascii=False)
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUNBUFFERED'] = '1'
    env.setdefault('TRAE_FORCE_IPV4', '1')

    log('')
    log('▶ 开始签到（%s），启用账号 %d 个' % (reason, len(accounts)))
    try:
        proc = subprocess.Popen([sys.executable, '-u', CHECKIN], cwd=HERE, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                creationflags=CREATE_NO_WINDOW)
    except Exception as e:
        log('❌ 启动签到进程失败：%s' % e)
        return False, -1
    for raw in iter(proc.stdout.readline, b''):
        line = raw.decode('utf-8', 'replace').rstrip('\r\n')
        if line.strip():
            print(line, flush=True)
            log(line, echo=False)
    proc.wait()
    code = proc.returncode
    if code == 0:
        log('⏹ 本轮结束：退出码 0')
    else:
        log('⚠️ 本轮结束：退出码 %s' % code)
    return True, code


# ---------- 调度 ----------
def scheduled_today(sch):
    hh, mm = parse_hhmm(sch['time'])
    return now().replace(hour=hh, minute=mm, second=0, microsecond=0)


def tick(ctx):
    cur = now()
    today = cur.strftime('%Y-%m-%d')
    if ctx['retry_date'] != today:
        ctx['retry_date'] = today
        ctx['retry_count'] = 0
        ctx['retry_at'] = None

    try:
        cfg = load_cfg()
    except Exception as e:
        log('⚠️ 配置读取失败，稍后重试：%s' % e)
        return
    sch = schedule_of(cfg)
    target = scheduled_today(sch)

    # 1) 每日定时
    if str(cfg.get('lastAutoDate') or '') != today and cur >= target:
        if all_done(cfg):
            cfg['lastAutoDate'] = today
            save_cfg(cfg)
            log('今日账号均已签到，跳过定时任务')
        elif sch['catchUp'] or cur < target + timedelta(minutes=15):
            ok, _code = run_checkin('每日定时 %02d:%02d' % parse_hhmm(sch['time']))
            if ok:
                cfg = load_cfg()
                cfg['lastAutoDate'] = today
                save_cfg(cfg)
                log('到达定时时间 %02d:%02d，已开始自动签到' % parse_hhmm(sch['time']))
            else:
                log('⚠️ 自动签到未能启动，5 分钟后重试')
                ctx['retry_at'] = cur + timedelta(minutes=5)

    # 2) 补签
    if sch['retryEnabled'] and ctx['retry_at'] is None and not all_done(cfg):
        if ctx['retry_count'] < sch['retryMax'] and str(cfg.get('lastAutoDate') or '') == today:
            ctx['retry_at'] = cur + timedelta(minutes=sch['retryIntervalMin'])
            log('已安排自动补签：%s（今日第 %d/%d 次）'
                % (ctx['retry_at'].strftime('%H:%M'), ctx['retry_count'] + 1, sch['retryMax']))

    if ctx['retry_at'] and cur >= ctx['retry_at']:
        ctx['retry_at'] = None
        cfg = load_cfg()
        sch = schedule_of(cfg)
        hh, mm = parse_hhmm(sch['retryDeadline'], (23, 30))
        deadline = cur.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if cur >= deadline:
            log('已过补签截止时间，今日不再自动重试')
        elif ctx['retry_count'] >= sch['retryMax']:
            log('已达到最大补签次数（%s 次），今日停止自动重试' % sch['retryMax'])
        elif all_done(cfg):
            log('今日账号均已签到，取消补签')
        else:
            ctx['retry_count'] += 1
            log('开始自动补签（第 %d 次）' % ctx['retry_count'])
            run_checkin('自动补签 第%d次' % ctx['retry_count'])


def tick_wb(ctx):
    """WorkBuddy（国内 / 国际混用）的定时 + 补签，规则与 Trae 完全一致。"""
    cur = now()
    today = cur.strftime('%Y-%m-%d')
    if ctx['retry_date'] != today:
        ctx['retry_date'] = today
        ctx['retry_count'] = 0
        ctx['retry_at'] = None
    try:
        cfg = load_wb_cfg()
    except Exception as e:
        log('⚠️ [WorkBuddy] 配置读取失败，稍后重试：%s' % e)
        return
    if not wb_enabled_accounts(cfg):
        return
    sch = schedule_of(cfg)
    target = scheduled_today(sch)

    if str(cfg.get('lastAutoDate') or '') != today and cur >= target:
        if wb_all_done(cfg):
            cfg['lastAutoDate'] = today
            save_wb_cfg(cfg)
            log('今日 WorkBuddy 账号均已签到，跳过定时任务')
        elif sch['catchUp'] or cur < target + timedelta(minutes=15):
            ok, _code = run_wb_checkin('每日定时 %02d:%02d' % parse_hhmm(sch['time']))
            if ok:
                cfg = load_wb_cfg()
                cfg['lastAutoDate'] = today
                save_wb_cfg(cfg)
                log('到达定时时间 %02d:%02d，已开始 WorkBuddy 自动签到'
                    % parse_hhmm(sch['time']))
            else:
                log('⚠️ WorkBuddy 自动签到未能启动，5 分钟后重试')
                ctx['retry_at'] = cur + timedelta(minutes=5)

    if sch['retryEnabled'] and ctx['retry_at'] is None and not wb_all_done(cfg):
        if ctx['retry_count'] < sch['retryMax'] and str(cfg.get('lastAutoDate') or '') == today:
            ctx['retry_at'] = cur + timedelta(minutes=sch['retryIntervalMin'])
            log('已安排 WorkBuddy 自动补签：%s（今日第 %d/%d 次）'
                % (ctx['retry_at'].strftime('%H:%M'), ctx['retry_count'] + 1, sch['retryMax']))

    if ctx['retry_at'] and cur >= ctx['retry_at']:
        ctx['retry_at'] = None
        cfg = load_wb_cfg()
        sch = schedule_of(cfg)
        hh, mm = parse_hhmm(sch['retryDeadline'], (23, 30))
        deadline = cur.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if cur >= deadline:
            log('已过补签截止时间，今日不再重试 WorkBuddy')
        elif ctx['retry_count'] >= sch['retryMax']:
            log('已达到最大补签次数（%s 次），今日停止重试 WorkBuddy' % sch['retryMax'])
        elif wb_all_done(cfg):
            log('今日 WorkBuddy 账号均已签到，取消补签')
        else:
            ctx['retry_count'] += 1
            log('开始 WorkBuddy 自动补签（第 %d 次）' % ctx['retry_count'])
            run_wb_checkin('自动补签 第%d次' % ctx['retry_count'])


def main():
    argv = sys.argv[1:]
    if '--check' in argv:
        cfg = load_cfg()
        done, total = count_done(cfg)
        log('Trae 今日已签 %d/%d' % (done, total))
        for acc in enabled_accounts(cfg):
            log(' - %s：%s' % (acc.get('name') or acc.get('uid'),
                              '已签' if acct_key(acc) in done_keys() else '未签'))
        if os.path.isfile(WB_CFG_FILE):
            try:
                wcfg = load_wb_cfg()
                wdone, wtotal = wb_count_done(wcfg)
                if wtotal:
                    log('WorkBuddy 今日已签 %d/%d' % (wdone, wtotal))
                    wstate = wb_done_keys()
                    for acc in wb_enabled_accounts(wcfg):
                        log(' - [WorkBuddy] %s：%s' % (acc.get('name') or acc.get('uid'),
                                                      '已签' if wb_acct_key(acc) in wstate else '未签'))
            except Exception as e:
                log('⚠️ WorkBuddy 配置读取失败：%s' % e)
        return 0

    if '--once' in argv:
        ok, code = run_checkin('手动 / cron')
        result = ok and code == 0
        if os.path.isfile(WB_CFG_FILE):
            try:
                if wb_enabled_accounts(load_wb_cfg()):
                    wok, wcode = run_wb_checkin('手动 / cron')
                    result = result and wok and wcode == 0
            except Exception as e:
                log('⚠️ WorkBuddy 配置读取失败：%s' % e)
                result = False
        return 0 if result else 1

    if not acquire_lock():
        return 1
    try:
        cfg = load_cfg()
        done, total = count_done(cfg)
        sch = schedule_of(cfg)
        log('')
        log('🤖 Trae / WorkBuddy 签到调度器已启动（PID %d）' % os.getpid())
        log('   定时 %s · 补签 %s · Trae 今日已签 %d/%d · 配置 %s'
            % (sch['time'], '开启' if sch['retryEnabled'] else '关闭', done, total, CFG_FILE))
        if os.path.isfile(WB_CFG_FILE):
            try:
                wcfg = load_wb_cfg()
                wdone, wtotal = wb_count_done(wcfg)
                if wtotal:
                    log('   WorkBuddy 今日已签 %d/%d · 配置 %s' % (wdone, wtotal, WB_CFG_FILE))
            except Exception:
                pass
        ctx = {'retry_date': None, 'retry_count': 0, 'retry_at': None}
        ctx_wb = {'retry_date': None, 'retry_count': 0, 'retry_at': None}
        while True:
            try:
                tick(ctx)
            except KeyboardInterrupt:
                raise
            except Exception as e:
                log('⚠️ 调度异常：%s' % e)
            try:
                tick_wb(ctx_wb)
            except KeyboardInterrupt:
                raise
            except Exception as e:
                log('⚠️ WorkBuddy 调度异常：%s' % e)
            time.sleep(TICK_SEC)
    except KeyboardInterrupt:
        log('收到中断，调度器退出')
        return 0
    finally:
        release_lock()


if __name__ == '__main__':
    sys.exit(main())
