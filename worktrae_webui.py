"""WorkTrae WebUI：浏览器管理面板、多用户权限、登录风控与 IP 封禁（纯标准库）。

- 独立 HTTP 服务（默认 8792），与机器人接口（trae_api.py，默认 8791）互不影响
- 用户 / 封禁 / 登录记录保存在 data/worktrae_webui.json（整体加密落盘）
- 角色：admin（管理员）/ operator（操作员）/ viewer（只读）
- 登录风控：统计窗口内失败次数达到阈值自动临时封禁，多次后转永久封禁；支持手动封禁 / 解封
- 密码不存明文，用 scrypt 加盐单向哈希（旧 PBKDF2 登录时自动升级）；
  会话 Cookie 为 HttpOnly + SameSite=Strict，并带 CSRF Token
"""

import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import secure_store

WEBUI_VERSION = '1.2'
DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 8792
COOKIE_NAME = 'wt_session'
MAX_BODY_BYTES = 512 * 1024

BJ_TZ = timezone(timedelta(hours=8))

ROLE_ADMIN = 'admin'
ROLE_OPERATOR = 'operator'
ROLE_VIEWER = 'viewer'
ROLE_LABELS = {
    ROLE_ADMIN: '管理员',
    ROLE_OPERATOR: '操作员',
    ROLE_VIEWER: '只读',
}

ROLE_PERMS = {
    ROLE_ADMIN: ('view', 'checkin', 'schedule', 'settings_api', 'settings_webui',
                 'users', 'security'),
    ROLE_OPERATOR: ('view', 'checkin', 'schedule'),
    ROLE_VIEWER: ('view',),
}

DEFAULT_SETTINGS = {
    'maxFailures': 5,        # 窗口内失败次数达到后自动封禁
    'failureWindowMin': 10,  # 失败统计窗口（分钟）
    'autoBanEnabled': True,  # 自动封禁开关
    'banMinutes': 30,        # 临时封禁时长（分钟）
    'permanentAfter': 3,     # 第 N 次自动封禁升级为永久封禁
    'trustProxy': False,     # 是否信任 X-Forwarded-For / X-Real-IP
    'sessionHours': 24,      # 登录会话有效期（小时）
}

PBKDF2_ITERATIONS = 600000
SCRYPT_N = 1 << 15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 128 * 1024 * 1024
SETUP_CODE_LEN = 10
SETUP_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
USERNAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{2,31}$')
HOST_RE = re.compile(r'^[A-Za-z0-9.\-:]{1,64}$')

LOGIN_LOG_LIMIT = 300
AUDIT_LIMIT = 200


def now_iso():
    return datetime.now(BJ_TZ).isoformat(timespec='seconds')


def _parse_iso(text):
    try:
        moment = datetime.fromisoformat(str(text or ''))
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=BJ_TZ)
    return moment


def permissions_for(role):
    return list(ROLE_PERMS.get(role or ROLE_VIEWER, ROLE_PERMS[ROLE_VIEWER]))


def normalize_ip(value):
    text = str(value or '').strip()
    if not text:
        return ''
    if text.startswith('::ffff:'):
        text = text[7:]
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        return ''


# ══════════════════════════════════════════════════════════════
# 密码与校验
# ══════════════════════════════════════════════════════════════
def hash_password(password):
    """单向加盐哈希（优先 scrypt 内存硬算法，环境不支持时回退 PBKDF2 600k）。"""
    pwd = str(password).encode('utf-8')
    salt = secrets.token_bytes(16)
    try:
        digest = hashlib.scrypt(pwd, salt=salt, n=SCRYPT_N, r=SCRYPT_R,
                                p=SCRYPT_P, dklen=32, maxmem=SCRYPT_MAXMEM)
        return 'scrypt$%d$%d$%d$%s$%s' % (SCRYPT_N, SCRYPT_R, SCRYPT_P,
                                         salt.hex(), digest.hex())
    except Exception:
        digest = hashlib.pbkdf2_hmac('sha256', pwd, salt, PBKDF2_ITERATIONS)
        return 'pbkdf2_sha256$%d$%s$%s' % (PBKDF2_ITERATIONS, salt.hex(), digest.hex())


def verify_password(password, stored):
    """校验密码：兼容旧版 pbkdf2_sha256$ 记录。"""
    try:
        parts = str(stored or '').split('$')
        pwd = str(password).encode('utf-8')
        if parts[0] == 'scrypt' and len(parts) == 6:
            n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
            salt = bytes.fromhex(parts[4])
            expect = bytes.fromhex(parts[5])
            mem = max(SCRYPT_MAXMEM, 128 * n * r * 2 + 1024 * 1024)
            digest = hashlib.scrypt(pwd, salt=salt, n=n, r=r, p=p,
                                    dklen=len(expect), maxmem=mem)
            return hmac.compare_digest(digest, expect)
        if parts[0] == 'pbkdf2_sha256' and len(parts) == 4:
            iterations = int(parts[1])
            salt = bytes.fromhex(parts[2])
            expect = bytes.fromhex(parts[3])
            digest = hashlib.pbkdf2_hmac('sha256', pwd, salt, iterations)
            return hmac.compare_digest(digest, expect)
        return False
    except Exception:
        return False


def password_needs_rehash(stored):
    parts = str(stored or '').split('$')
    if parts[0] != 'scrypt' or len(parts) != 6:
        return True
    try:
        return int(parts[1]) < SCRYPT_N or int(parts[2]) < SCRYPT_R
    except (TypeError, ValueError):
        return True


def _generate_setup_code():
    return ''.join(secrets.choice(SETUP_ALPHABET) for _ in range(SETUP_CODE_LEN))


_DUMMY_HASH = ''


def _burn_password_check(password):
    """用户名不存在时也算一遍哈希，避免通过响应时间枚举账号。"""
    global _DUMMY_HASH
    if not _DUMMY_HASH:
        _DUMMY_HASH = hash_password('worktrae-dummy-password-check')
    verify_password(password, _DUMMY_HASH)


def validate_username(username):
    if not USERNAME_RE.match(str(username or '')):
        return '用户名需为 3~32 位字母、数字、下划线、点或短横线，且以字母或数字开头'
    return ''


def validate_password(password):
    text = str(password or '')
    if len(text) < 8:
        return '密码至少 8 位'
    if len(text) > 128:
        return '密码最长 128 位'
    if text.strip() != text:
        return '密码首尾不能有空格'
    return ''


def validate_role(role):
    if role not in ROLE_LABELS:
        return '角色只能是管理员、操作员或只读'
    return ''


def validate_host(host):
    text = str(host or '').strip()
    if not text or not HOST_RE.match(text):
        return '监听地址格式不正确（例如 0.0.0.0、127.0.0.1 或局域网 IP）'
    return ''


def validate_port(port):
    try:
        value = int(port)
    except (TypeError, ValueError):
        return None, '端口需要是整数'
    if not 1 <= value <= 65535:
        return None, '端口范围 1~65535'
    return value, ''


def public_user(user):
    role = user.get('role') or ROLE_VIEWER
    return {
        'id': user.get('id') or '',
        'username': user.get('username') or '',
        'displayName': user.get('displayName') or user.get('username') or '',
        'role': role,
        'roleLabel': ROLE_LABELS.get(role, ROLE_LABELS[ROLE_VIEWER]),
        'enabled': bool(user.get('enabled', True)),
        'createdAt': user.get('createdAt') or '',
        'updatedAt': user.get('updatedAt') or '',
        'lastLoginAt': user.get('lastLoginAt') or '',
        'lastLoginIp': user.get('lastLoginIp') or '',
    }


def _default_data():
    return {
        'version': 2,
        'setupCodeHash': '',
        'users': [],
        'bans': [],
        'autoBans': {},
        'loginLog': [],
        'audit': [],
        'settings': dict(DEFAULT_SETTINGS),
    }


def _token_hash(token):
    return hashlib.sha256(str(token or '').encode('utf-8')).hexdigest()


# ══════════════════════════════════════════════════════════════
# 账号 / 封禁 / 会话存储
# ══════════════════════════════════════════════════════════════
class AuthStore:
    """用户、封禁、登录记录与内存会话。所有公开方法线程安全。"""

    def __init__(self, path):
        self.path = path
        self._lock = threading.RLock()
        self._sessions = {}      # token_hash -> session
        self._ip_fails = {}      # ip -> [timestamp, ...]
        self._setup_code = ''    # 仅在本进程内存里保留明文，落盘只存哈希
        self._data = self._load()

    # ---------- 持久化 ----------
    def _load(self):
        data = _default_data()
        disk = secure_store.load_encrypted_json(self.path, None)
        if isinstance(disk, dict):
            if 'version' in disk:
                data['version'] = disk['version']
            if isinstance(disk.get('setupCodeHash'), str):
                data['setupCodeHash'] = disk['setupCodeHash']
            for key in ('users', 'bans', 'loginLog', 'audit'):
                if isinstance(disk.get(key), list):
                    data[key] = disk[key]
            if isinstance(disk.get('autoBans'), dict):
                data['autoBans'] = {str(k): int(v or 0)
                                    for k, v in disk['autoBans'].items()}
            if isinstance(disk.get('settings'), dict):
                data['settings'].update(disk['settings'])
        data['settings'] = self._clean_settings(data.get('settings'))
        return data

    @staticmethod
    def _clean_settings(raw):
        out = dict(DEFAULT_SETTINGS)
        raw = raw if isinstance(raw, dict) else {}
        for key, (lo, hi) in (('maxFailures', (1, 50)), ('failureWindowMin', (1, 1440)),
                              ('banMinutes', (1, 43200)), ('permanentAfter', (1, 50)),
                              ('sessionHours', (1, 720))):
            try:
                value = int(raw.get(key, out[key]))
            except (TypeError, ValueError):
                value = out[key]
            out[key] = max(lo, min(hi, value))
        for key in ('autoBanEnabled', 'trustProxy'):
            out[key] = bool(raw.get(key, out[key]))
        return out

    def _save_locked(self):
        try:
            directory = os.path.dirname(self.path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            secure_store.save_encrypted_json(self.path, self._data)
        except Exception:
            pass

    # ---------- 查询 ----------
    @property
    def settings(self):
        with self._lock:
            return dict(self._data.get('settings') or DEFAULT_SETTINGS)

    def settings_public(self):
        return self.settings

    def initialized(self):
        with self._lock:
            return bool(self._data.get('users'))

    def setup_code(self):
        """当前进程里尚未初始化的初始化码（落盘只保存哈希，重启后重新生成）。"""
        with self._lock:
            if self._data.get('users'):
                return ''
            return self._setup_code

    def ensure_setup_code(self):
        """没有用户时生成 / 返回一次性初始化码（10 位字母数字）；已有用户则清掉。"""
        with self._lock:
            if self._data.get('users'):
                changed = False
                if self._data.get('setupCodeHash'):
                    self._data['setupCodeHash'] = ''
                    changed = True
                if self._setup_code:
                    self._setup_code = ''
                    changed = True
                if changed:
                    self._save_locked()
                return ''
            if self._setup_code and self._data.get('setupCodeHash'):
                return self._setup_code
            code = _generate_setup_code()
            self._setup_code = code
            self._data['setupCodeHash'] = hash_password(code)
            self._data['version'] = 2
            self._save_locked()
            return code

    def create_first_admin(self, code, username, password, display_name='', ip=''):
        with self._lock:
            if self._data.get('users'):
                return {'ok': False, 'error': 'already_initialized',
                        'message': '管理员账号已经初始化过了'}
            expect_hash = str(self._data.get('setupCodeHash') or '')
            sent = str(code or '').strip().upper()
            if not expect_hash or not sent or not verify_password(sent, expect_hash):
                return {'ok': False, 'error': 'bad_setup_code',
                        'message': '初始化码不正确，请查看桌面面板「WebUI」页签里的一次性初始化码'}
            username = str(username or '').strip()
            error = validate_username(username) or validate_password(password)
            if error:
                return {'ok': False, 'error': 'invalid', 'message': error}
            moment = now_iso()
            user = {
                'id': secrets.token_hex(6),
                'username': username,
                'displayName': str(display_name or '').strip()[:32] or username,
                'role': ROLE_ADMIN,
                'passwordHash': hash_password(password),
                'enabled': True,
                'createdAt': moment,
                'updatedAt': moment,
                'passwordChangedAt': moment,
                'lastLoginAt': moment,
                'lastLoginIp': normalize_ip(ip),
            }
            self._data['users'].append(user)
            self._data['setupCodeHash'] = ''
            self._setup_code = ''
            self._log_login_locked(ip, username, True, '初始化管理员账号')
            self._audit_locked('setup', username, '创建初始管理员账号', ip)
            self._save_locked()
            return {'ok': True, 'user': public_user(user)}

    def list_users(self):
        with self._lock:
            return [public_user(u) for u in self._data.get('users', [])]

    def _find_user_locked(self, user_id):
        for user in self._data.get('users', []):
            if user.get('id') == user_id:
                return user
        return None

    def _find_username_locked(self, username):
        target = str(username or '').strip().lower()
        for user in self._data.get('users', []):
            if str(user.get('username') or '').lower() == target:
                return user
        return None

    def _enabled_admins_locked(self, exclude_id=None):
        return [u for u in self._data.get('users', [])
                if u.get('role') == ROLE_ADMIN and u.get('enabled', True)
                and u.get('id') != exclude_id]

    # ---------- 用户管理 ----------
    def create_user(self, actor, username, password, role, display_name=''):
        username = str(username or '').strip()
        role = str(role or ROLE_VIEWER).strip()
        error = (validate_username(username) or validate_password(password)
                 or validate_role(role))
        if error:
            return {'ok': False, 'error': 'invalid', 'message': error}
        with self._lock:
            if self._find_username_locked(username):
                return {'ok': False, 'error': 'exists', 'message': '用户名已存在'}
            moment = now_iso()
            user = {
                'id': secrets.token_hex(6),
                'username': username,
                'displayName': str(display_name or '').strip()[:32] or username,
                'role': role,
                'passwordHash': hash_password(password),
                'enabled': True,
                'createdAt': moment,
                'updatedAt': moment,
                'passwordChangedAt': moment,
                'lastLoginAt': '',
                'lastLoginIp': '',
            }
            self._data['users'].append(user)
            self._audit_locked('user_create', actor,
                               '创建用户 %s（%s）' % (username, ROLE_LABELS.get(role, role)))
            self._save_locked()
            return {'ok': True, 'user': public_user(user), 'message': '用户已创建'}

    def update_user(self, actor_id, actor_name, user_id, patch):
        patch = patch if isinstance(patch, dict) else {}
        with self._lock:
            user = self._find_user_locked(user_id)
            if user is None:
                return {'ok': False, 'error': 'not_found', 'message': '用户不存在'}
            is_self = user.get('id') == actor_id
            changes = []
            if 'role' in patch:
                role = str(patch.get('role') or '').strip()
                error = validate_role(role)
                if error:
                    return {'ok': False, 'error': 'invalid', 'message': error}
                if (user.get('role') == ROLE_ADMIN and role != ROLE_ADMIN
                        and not self._enabled_admins_locked(exclude_id=user.get('id'))):
                    return {'ok': False, 'error': 'last_admin',
                            'message': '至少需要保留一个启用的管理员账号'}
                if is_self and role != user.get('role'):
                    return {'ok': False, 'error': 'self_role',
                            'message': '不能修改当前登录账号自己的角色'}
                if role != user.get('role'):
                    user['role'] = role
                    changes.append('角色改为%s' % ROLE_LABELS.get(role, role))
            if 'enabled' in patch:
                enabled = bool(patch.get('enabled'))
                if not enabled and is_self:
                    return {'ok': False, 'error': 'self_disable',
                            'message': '不能停用当前登录的账号'}
                if (not enabled and user.get('role') == ROLE_ADMIN
                        and not self._enabled_admins_locked(exclude_id=user.get('id'))):
                    return {'ok': False, 'error': 'last_admin',
                            'message': '至少需要保留一个启用的管理员账号'}
                if enabled != bool(user.get('enabled', True)):
                    user['enabled'] = enabled
                    changes.append('启用账号' if enabled else '停用账号')
                    if not enabled:
                        self._destroy_user_sessions_locked(user.get('id'))
            if 'displayName' in patch:
                name = str(patch.get('displayName') or '').strip()[:32]
                if not name:
                    name = user.get('username') or ''
                if name != user.get('displayName'):
                    user['displayName'] = name
                    changes.append('显示名改为 %s' % name)
            if patch.get('password'):
                if is_self:
                    return {'ok': False, 'error': 'self_password',
                            'message': '修改自己的密码请到「个人中心」'}
                error = validate_password(patch.get('password'))
                if error:
                    return {'ok': False, 'error': 'invalid', 'message': error}
                user['passwordHash'] = hash_password(patch.get('password'))
                user['passwordChangedAt'] = now_iso()
                self._destroy_user_sessions_locked(user.get('id'))
                changes.append('重置密码')
            if changes:
                user['updatedAt'] = now_iso()
                self._audit_locked('user_update', actor_name,
                                   '更新用户 %s：%s' % (user.get('username'), '，'.join(changes)))
                self._save_locked()
            return {'ok': True, 'user': public_user(user), 'message': '用户已更新'}

    def delete_user(self, actor_id, actor_name, user_id):
        with self._lock:
            user = self._find_user_locked(user_id)
            if user is None:
                return {'ok': False, 'error': 'not_found', 'message': '用户不存在'}
            if user.get('id') == actor_id:
                return {'ok': False, 'error': 'self_delete',
                        'message': '不能删除当前登录的账号'}
            if (user.get('role') == ROLE_ADMIN and user.get('enabled', True)
                    and not self._enabled_admins_locked(exclude_id=user.get('id'))):
                return {'ok': False, 'error': 'last_admin',
                        'message': '至少需要保留一个启用的管理员账号'}
            self._data['users'] = [u for u in self._data.get('users', [])
                                   if u.get('id') != user_id]
            self._destroy_user_sessions_locked(user_id)
            self._audit_locked('user_delete', actor_name,
                               '删除用户 %s' % user.get('username'))
            self._save_locked()
            return {'ok': True, 'message': '用户已删除'}

    def update_display_name(self, user_id, display_name):
        with self._lock:
            user = self._find_user_locked(user_id)
            if user is None:
                return {'ok': False, 'message': '用户不存在'}
            name = str(display_name or '').strip()[:32]
            if not name:
                return {'ok': False, 'message': '显示名不能为空'}
            user['displayName'] = name
            user['updatedAt'] = now_iso()
            self._audit_locked('profile', user.get('username'), '修改显示名为 %s' % name)
            self._save_locked()
            return {'ok': True, 'user': public_user(user), 'message': '资料已更新'}

    def change_password(self, user_id, old_password, new_password):
        with self._lock:
            user = self._find_user_locked(user_id)
            if user is None:
                return {'ok': False, 'message': '用户不存在'}
            if not verify_password(old_password, user.get('passwordHash')):
                return {'ok': False, 'error': 'bad_password', 'message': '当前密码不正确'}
            error = validate_password(new_password)
            if error:
                return {'ok': False, 'error': 'invalid', 'message': error}
            if str(old_password) == str(new_password):
                return {'ok': False, 'error': 'same_password',
                        'message': '新密码不能与当前密码相同'}
            user['passwordHash'] = hash_password(new_password)
            user['passwordChangedAt'] = now_iso()
            user['updatedAt'] = now_iso()
            self._destroy_user_sessions_locked(user_id)
            self._audit_locked('password', user.get('username'), '修改了自己的密码')
            self._save_locked()
            return {'ok': True, 'message': '密码已更新，请重新登录'}

    # ---------- 登录与风控 ----------
    def _active_ban_locked(self, ip):
        bans = self._data.setdefault('bans', [])
        now = datetime.now(BJ_TZ)
        active = []
        changed = False
        for ban in bans:
            if ban.get('type') == 'temporary':
                expires = _parse_iso(ban.get('expiresAt'))
                if expires is not None and expires <= now:
                    changed = True
                    continue
            active.append(ban)
        if changed:
            self._data['bans'] = active
            self._save_locked()
        for ban in active:
            if normalize_ip(ban.get('ip')) == ip:
                return ban
        return None

    def _public_ban_locked(self, ban):
        out = {
            'ip': ban.get('ip') or '',
            'type': ban.get('type') or 'temporary',
            'reason': ban.get('reason') or '',
            'by': ban.get('by') or '',
            'createdAt': ban.get('createdAt') or '',
            'expiresAt': ban.get('expiresAt') or '',
            'remainingMinutes': None,
        }
        if out['type'] == 'temporary':
            expires = _parse_iso(out['expiresAt'])
            if expires is not None:
                remain = int((expires - datetime.now(BJ_TZ)).total_seconds() // 60) + 1
                out['remainingMinutes'] = max(0, remain)
        return out

    @staticmethod
    def _ban_message(ban):
        if ban.get('type') == 'permanent':
            return '该 IP 已被永久封禁，请联系管理员解封'
        expires = _parse_iso(ban.get('expiresAt'))
        if expires is not None:
            remain = max(1, int((expires - datetime.now(BJ_TZ)).total_seconds() // 60) + 1)
            if remain >= 60:
                return '该 IP 已被临时封禁，约 %d 小时后自动解封' % ((remain + 59) // 60)
            return '该 IP 已被临时封禁，约 %d 分钟后自动解封' % remain
        return '该 IP 已被封禁'

    def _remaining_attempts_locked(self, ip):
        settings = self._data.get('settings') or DEFAULT_SETTINGS
        if not settings.get('autoBanEnabled', True):
            return None
        fails = self._ip_fails.get(ip) or []
        window = max(1, int(settings.get('failureWindowMin') or 10)) * 60
        now = time.time()
        fails = [t for t in fails if now - t <= window]
        self._ip_fails[ip] = fails
        return max(0, int(settings.get('maxFailures') or 5) - len(fails))

    def _record_failure_locked(self, ip, username):
        settings = self._data.get('settings') or DEFAULT_SETTINGS
        now = time.time()
        window = max(1, int(settings.get('failureWindowMin') or 10)) * 60
        fails = [t for t in (self._ip_fails.get(ip) or []) if now - t <= window]
        fails.append(now)
        self._ip_fails[ip] = fails
        if not settings.get('autoBanEnabled', True):
            return None
        max_failures = max(1, int(settings.get('maxFailures') or 5))
        if len(fails) < max_failures:
            return None
        self._ip_fails[ip] = []
        auto_bans = self._data.setdefault('autoBans', {})
        count = int(auto_bans.get(ip) or 0) + 1
        auto_bans[ip] = count
        permanent_after = max(1, int(settings.get('permanentAfter') or 3))
        moment = now_iso()
        if count >= permanent_after:
            ban = {
                'ip': ip,
                'type': 'permanent',
                'reason': '登录失败次数过多（自动封禁，第 %d 次）' % count,
                'by': 'system',
                'createdAt': moment,
                'expiresAt': '',
            }
        else:
            minutes = max(1, int(settings.get('banMinutes') or 30))
            ban = {
                'ip': ip,
                'type': 'temporary',
                'reason': '登录失败次数过多（自动封禁，第 %d 次）' % count,
                'by': 'system',
                'createdAt': moment,
                'expiresAt': (datetime.now(BJ_TZ) + timedelta(minutes=minutes))
                .isoformat(timespec='seconds'),
            }
        bans = [b for b in self._data.get('bans', [])
                if normalize_ip(b.get('ip')) != ip]
        bans.append(ban)
        self._data['bans'] = bans
        self._audit_locked('auto_ban', 'system',
                           '自动封禁 %s（%s）' % (ip, '永久' if ban['type'] == 'permanent'
                                                 else '%d 分钟' % int(settings.get('banMinutes') or 30)))
        return ban

    def _clear_failures_locked(self, ip):
        self._ip_fails.pop(ip, None)

    def _log_login_locked(self, ip, username, ok, reason):
        log = self._data.setdefault('loginLog', [])
        log.append({
            'ts': now_iso(),
            'ip': normalize_ip(ip) or str(ip or ''),
            'username': str(username or '')[:64],
            'ok': bool(ok),
            'reason': str(reason or '')[:120],
        })
        if len(log) > LOGIN_LOG_LIMIT:
            self._data['loginLog'] = log[-LOGIN_LOG_LIMIT:]

    def _audit_locked(self, action, actor, detail, ip=''):
        items = self._data.setdefault('audit', [])
        items.append({
            'ts': now_iso(),
            'action': str(action or ''),
            'actor': str(actor or ''),
            'detail': str(detail or '')[:200],
            'ip': normalize_ip(ip) or str(ip or ''),
        })
        if len(items) > AUDIT_LIMIT:
            self._data['audit'] = items[-AUDIT_LIMIT:]

    def attempt_login(self, ip, username, password, user_agent=''):
        ip = normalize_ip(ip) or str(ip or '')
        username = str(username or '').strip()[:64]
        password = str(password or '')[:256]
        with self._lock:
            ban = self._active_ban_locked(ip)
            if ban is not None:
                self._log_login_locked(ip, username, False, 'IP 已被封禁')
                self._save_locked()
                return {'ok': False, 'error': 'banned',
                        'message': self._ban_message(ban),
                        'ban': self._public_ban_locked(ban)}
            user = self._find_username_locked(username)
            ok = False
            if user is not None:
                ok = verify_password(password, user.get('passwordHash'))
            else:
                # 用户不存在时也做一次同成本的哈希校验，避免靠响应时间枚举账号
                _burn_password_check(password)
            if not ok:
                self._log_login_locked(ip, username, False, '用户名或密码错误')
                ban = self._record_failure_locked(ip, username)
                self._save_locked()
                if ban is not None:
                    return {'ok': False, 'error': 'banned',
                            'message': self._ban_message(ban),
                            'ban': self._public_ban_locked(ban)}
                remaining = self._remaining_attempts_locked(ip)
                message = '用户名或密码错误'
                if remaining is not None:
                    message += '（再失败 %d 次将自动封禁该 IP）' % remaining
                return {'ok': False, 'error': 'invalid_credentials',
                        'message': message, 'remaining': remaining}
            if not user.get('enabled', True):
                self._log_login_locked(ip, username, False, '账号已停用')
                self._save_locked()
                return {'ok': False, 'error': 'disabled',
                        'message': '账号已停用，请联系管理员'}
            self._clear_failures_locked(ip)
            if password_needs_rehash(user.get('passwordHash')):
                # 旧 PBKDF2 记录或低参数 scrypt 登录成功时无感升级哈希
                user['passwordHash'] = hash_password(password)
                user['passwordChangedAt'] = now_iso()
                self._audit_locked('password_upgrade', username,
                                   '登录成功，密码哈希已升级为 scrypt')
            user['lastLoginAt'] = now_iso()
            user['lastLoginIp'] = ip
            self._log_login_locked(ip, username, True, '登录成功')
            session = self._create_session_locked(user, ip, user_agent)
            self._save_locked()
            return {'ok': True, 'user': public_user(user), 'csrf': session['csrf'],
                    'token': session['token'], 'expiresAt': session['expiresAt'],
                    'hours': session['hours']}

    def start_session(self, user_id, ip='', user_agent=''):
        with self._lock:
            user = self._find_user_locked(user_id)
            if user is None or not user.get('enabled', True):
                return None
            return self._create_session_locked(user, normalize_ip(ip), user_agent)

    def _create_session_locked(self, user, ip, user_agent):
        hours = max(1, int((self._data.get('settings') or {}).get('sessionHours') or 24))
        token = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(24)
        now = datetime.now(BJ_TZ)
        expires = now + timedelta(hours=hours)
        self._sessions[_token_hash(token)] = {
            'userId': user.get('id'),
            'csrf': csrf,
            'createdAt': now.isoformat(timespec='seconds'),
            'expiresAt': expires.isoformat(timespec='seconds'),
            'ip': ip,
            'ua': str(user_agent or '')[:200],
        }
        return {'token': token, 'csrf': csrf,
                'expiresAt': expires.isoformat(timespec='seconds'), 'hours': hours}

    def _prune_sessions_locked(self):
        now = datetime.now(BJ_TZ)
        expired = []
        for key, sess in self._sessions.items():
            expires = _parse_iso(sess.get('expiresAt'))
            if expires is None or expires <= now:
                expired.append(key)
        for key in expired:
            self._sessions.pop(key, None)

    def get_session(self, token):
        if not token:
            return None
        key = _token_hash(token)
        with self._lock:
            self._prune_sessions_locked()
            sess = self._sessions.get(key)
            if sess is None:
                return None
            user = self._find_user_locked(sess.get('userId'))
            if user is None or not user.get('enabled', True):
                self._sessions.pop(key, None)
                return None
            out = dict(sess)
            out['tokenHash'] = key
            out['user'] = public_user(user)
            return out

    def destroy_session(self, token):
        if not token:
            return
        with self._lock:
            self._sessions.pop(_token_hash(token), None)

    def _destroy_user_sessions_locked(self, user_id):
        for key in [k for k, s in self._sessions.items()
                    if s.get('userId') == user_id]:
            self._sessions.pop(key, None)

    # ---------- 封禁管理 ----------
    def list_bans(self):
        with self._lock:
            # 触发一次过期清理
            self._active_ban_locked('')
            return [self._public_ban_locked(b)
                    for b in sorted(self._data.get('bans', []),
                                    key=lambda x: str(x.get('createdAt') or ''),
                                    reverse=True)]

    def ban_ip(self, ip, minutes=0, reason='', by='admin', actor_ip=''):
        target = normalize_ip(ip)
        if not target:
            return {'ok': False, 'error': 'invalid_ip', 'message': 'IP 地址格式不正确'}
        try:
            minutes = int(minutes or 0)
        except (TypeError, ValueError):
            return {'ok': False, 'error': 'invalid', 'message': '封禁时长需要是整数'}
        if minutes < 0 or minutes > 525600:
            return {'ok': False, 'error': 'invalid', 'message': '封禁时长范围 0~525600 分钟'}
        moment = now_iso()
        if minutes == 0:
            ban = {'ip': target, 'type': 'permanent',
                   'reason': str(reason or '').strip()[:120] or '管理员手动封禁',
                   'by': str(by or 'admin'), 'createdAt': moment, 'expiresAt': ''}
        else:
            ban = {'ip': target, 'type': 'temporary',
                   'reason': str(reason or '').strip()[:120] or '管理员手动封禁',
                   'by': str(by or 'admin'), 'createdAt': moment,
                   'expiresAt': (datetime.now(BJ_TZ) + timedelta(minutes=minutes))
                   .isoformat(timespec='seconds')}
        with self._lock:
            bans = [b for b in self._data.get('bans', [])
                    if normalize_ip(b.get('ip')) != target]
            bans.append(ban)
            self._data['bans'] = bans
            for key in [k for k, s in self._sessions.items()
                        if normalize_ip(s.get('ip')) == target]:
                self._sessions.pop(key, None)
            self._audit_locked('ban', by, '封禁 %s（%s）：%s' % (
                target, '永久' if minutes == 0 else '%d 分钟' % minutes, ban['reason']),
                actor_ip)
            self._save_locked()
            return {'ok': True, 'ban': self._public_ban_locked(ban),
                    'message': '已封禁 %s' % target}

    def unban_ip(self, ip, by='admin', actor_ip=''):
        target = normalize_ip(ip)
        if not target:
            return {'ok': False, 'error': 'invalid_ip', 'message': 'IP 地址格式不正确'}
        with self._lock:
            before = len(self._data.get('bans', []))
            self._data['bans'] = [b for b in self._data.get('bans', [])
                                  if normalize_ip(b.get('ip')) != target]
            removed = before - len(self._data['bans'])
            self._data.setdefault('autoBans', {}).pop(target, None)
            self._ip_fails.pop(target, None)
            if removed:
                self._audit_locked('unban', by, '解封 %s' % target, actor_ip)
                self._save_locked()
            return {'ok': True, 'removed': removed,
                    'message': '已解封 %s' % target if removed else '该 IP 当前没有封禁记录'}

    def list_login_log(self, limit=120):
        with self._lock:
            items = list(self._data.get('loginLog', []))
        items.reverse()
        return items[:max(1, min(500, int(limit or 120)))]

    def list_audit(self, limit=100):
        with self._lock:
            items = list(self._data.get('audit', []))
        items.reverse()
        return items[:max(1, min(500, int(limit or 100)))]

    def update_settings(self, patch, by='admin', ip=''):
        patch = patch if isinstance(patch, dict) else {}
        with self._lock:
            current = dict(self._data.get('settings') or DEFAULT_SETTINGS)
            rules = {
                'maxFailures': (1, 50, '失败次数阈值'),
                'failureWindowMin': (1, 1440, '统计窗口（分钟）'),
                'banMinutes': (1, 43200, '临时封禁时长（分钟）'),
                'permanentAfter': (1, 50, '自动转永久次数'),
                'sessionHours': (1, 720, '会话有效期（小时）'),
            }
            for key, (lo, hi, label) in rules.items():
                if key not in patch:
                    continue
                try:
                    value = int(patch.get(key))
                except (TypeError, ValueError):
                    return {'ok': False, 'error': 'invalid',
                            'message': '%s 需要是整数' % label}
                if not lo <= value <= hi:
                    return {'ok': False, 'error': 'invalid',
                            'message': '%s 需在 %d~%d 之间' % (label, lo, hi)}
                current[key] = value
            for key in ('autoBanEnabled', 'trustProxy'):
                if key in patch:
                    current[key] = bool(patch.get(key))
            self._data['settings'] = current
            self._audit_locked('security_settings', by, '更新安全设置', ip)
            self._save_locked()
            return {'ok': True, 'settings': dict(current), 'message': '安全设置已保存'}


# ══════════════════════════════════════════════════════════════
# HTTP 服务
# ══════════════════════════════════════════════════════════════
STATIC_FILES = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/index.html': ('index.html', 'text/html; charset=utf-8'),
    '/style.css': ('style.css', 'text/css; charset=utf-8'),
    '/app.js': ('app.js', 'application/javascript; charset=utf-8'),
    '/icons.js': ('icons.js', 'application/javascript; charset=utf-8'),
    '/favicon.svg': ('favicon.svg', 'image/svg+xml'),
}

CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
       "script-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; "
       "frame-ancestors 'none'")


def default_static_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'webui')


class WorkTraeWebUIServer:
    """WebUI HTTP 服务跑在后台线程，backend 提供状态查询与配置更新能力。"""

    def __init__(self, backend, auth, host=DEFAULT_HOST, port=DEFAULT_PORT,
                 static_dir=None, on_log=None):
        self.backend = backend
        self.auth = auth
        self.host = str(host or DEFAULT_HOST)
        self.port = int(port or DEFAULT_PORT)
        self.static_dir = static_dir or default_static_dir()
        self.on_log = on_log
        self.httpd = None
        self._thread = None
        self._setup_attempts = {}   # ip -> [timestamp, ...]
        self._setup_global = []     # 全体 IP 失败时间戳（防分布式爆破初始化码）
        self._setup_lock = threading.Lock()

    def log(self, message, level='info'):
        if self.on_log is not None:
            try:
                self.on_log(message, level)
            except Exception:
                pass

    def start(self):
        if self.httpd is not None:
            return True
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'
            server_version = 'WorkTraeWebUI/' + WEBUI_VERSION
            timeout = 30        # 空闲 / 慢连接最多 30 秒，避免长期占用线程

            def log_message(self, fmt, *args):
                pass

            def do_GET(self):
                self._dispatch('GET')

            def do_POST(self):
                self._dispatch('POST')

            # ---------- 基础 ----------
            def _dispatch(self, method):
                self._raw_body = b''
                if method == 'POST':
                    try:
                        length = int(self.headers.get('Content-Length') or 0)
                    except (TypeError, ValueError):
                        length = 0
                    if length > MAX_BODY_BYTES:
                        self.close_connection = True
                        self._json(413, {'ok': False, 'error': 'payload too large'})
                        return
                    if length > 0:
                        # 一次性读完请求体，避免未消费的字节污染 keep-alive 的下一条请求
                        try:
                            self._raw_body = self.rfile.read(length)
                        except Exception:
                            self._raw_body = b''
                            self.close_connection = True
                    # 同源校验：浏览器跨站 POST 会带 Origin，必须与 Host 一致
                    origin = (self.headers.get('Origin') or '').strip()
                    if origin:
                        try:
                            origin_host = urlparse(origin).netloc.lower()
                        except Exception:
                            origin_host = ''
                        host = (self.headers.get('Host') or '').strip().lower()
                        if not origin_host or origin_host != host:
                            self._json(403, {'ok': False, 'error': 'bad_origin',
                                             'message': '请求来源校验失败'})
                            return
                try:
                    parsed = urlparse(self.path)
                    path = parsed.path or '/'
                    query = parse_qs(parsed.query)
                    if path.startswith('/api/'):
                        self._api(method, path.rstrip('/') or '/', query)
                    elif method == 'GET':
                        self._static(path)
                    else:
                        self._json(405, {'ok': False, 'error': 'method not allowed'})
                except Exception as exc:                      # noqa: BLE001
                    server.log('WebUI 请求异常 %s：%s' % (self.path, exc), 'error')
                    try:
                        self._json(500, {'ok': False, 'error': '服务器内部错误'})
                    except Exception:
                        pass

            def _common_headers(self):
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('X-Frame-Options', 'DENY')
                self.send_header('Referrer-Policy', 'no-referrer')
                self.send_header('Permissions-Policy',
                                 'geolocation=(), microphone=(), camera=()')
                self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
                self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
                self.send_header('X-Permitted-Cross-Domain-Policies', 'none')
                self.send_header('Content-Security-Policy', CSP)

            def _json(self, status, payload, extra=None):
                data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-store')
                self._common_headers()
                for key, value in (extra or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                try:
                    self.wfile.write(data)
                except Exception:
                    pass

            def _static(self, path):
                entry = STATIC_FILES.get(path)
                if entry is None:
                    self._json(404, {'ok': False, 'error': 'not found'})
                    return
                name, ctype = entry
                target = os.path.join(server.static_dir, name)
                try:
                    with open(target, 'rb') as fh:
                        data = fh.read()
                except OSError:
                    self._json(404, {'ok': False, 'error': 'not found'})
                    return
                self.send_response(200)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-cache')
                self._common_headers()
                self.end_headers()
                try:
                    self.wfile.write(data)
                except Exception:
                    pass

            def _read_json(self):
                raw = getattr(self, '_raw_body', b'') or b''
                if not raw:
                    return {}
                try:
                    data = json.loads(raw.decode('utf-8'))
                except Exception:
                    return {}
                return data if isinstance(data, dict) else {}

            def _client_ip(self):
                peer = self.client_address[0] if self.client_address else ''
                settings = server.auth.settings
                if settings.get('trustProxy'):
                    xff = (self.headers.get('X-Forwarded-For') or '').strip()
                    if xff:
                        first = normalize_ip(xff.split(',')[0].strip())
                        if first:
                            return first
                    real = normalize_ip((self.headers.get('X-Real-IP') or '').strip())
                    if real:
                        return real
                return normalize_ip(peer) or str(peer or '')

            def _session_token(self):
                raw = self.headers.get('Cookie') or ''
                if not raw:
                    return ''
                jar = SimpleCookie()
                try:
                    jar.load(raw)
                except Exception:
                    return ''
                morsel = jar.get(COOKIE_NAME)
                return morsel.value if morsel is not None else ''

            def _is_https(self):
                if self.headers.get('X-Forwarded-Proto', '').strip().lower() == 'https':
                    if server.auth.settings.get('trustProxy'):
                        return True
                return False

            def _cookie_header(self, token, max_age):
                header = ('%s=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d'
                          % (COOKIE_NAME, token, int(max_age)))
                if self._is_https():
                    header += '; Secure'
                return header

            def _current_session(self):
                token = self._session_token()
                if not token:
                    return None
                return server.auth.get_session(token)

            def _has_perm(self, session, perm):
                if session is None:
                    return False
                return perm in permissions_for(session['user'].get('role'))

            # ---------- 路由 ----------
            def _api(self, method, path, query):
                if path == '/api/public':
                    if method != 'GET':
                        return self._json(405, {'ok': False, 'error': 'method not allowed'})
                    return self._json(200, {
                        'ok': True, 'name': 'WorkTrae', 'version': WEBUI_VERSION,
                        'initialized': server.auth.initialized(),
                    })
                if path == '/api/setup':
                    if method != 'POST':
                        return self._json(405, {'ok': False, 'error': 'method not allowed'})
                    return self._handle_setup()
                if path == '/api/login':
                    if method != 'POST':
                        return self._json(405, {'ok': False, 'error': 'method not allowed'})
                    return self._handle_login()
                if path == '/api/logout':
                    if method != 'POST':
                        return self._json(405, {'ok': False, 'error': 'method not allowed'})
                    return self._handle_logout()

                session = self._current_session()
                if session is None:
                    return self._json(401, {'ok': False, 'error': 'unauthorized',
                                            'message': '登录已失效，请重新登录'})
                if method == 'POST':
                    sent = (self.headers.get('X-CSRF-Token') or '').strip()
                    if not sent or not hmac.compare_digest(sent, str(session.get('csrf') or '')):
                        return self._json(403, {'ok': False, 'error': 'csrf',
                                                'message': '请求校验失败，请刷新页面重试'})
                user = session['user']
                role = user.get('role')
                perms = permissions_for(role)

                if path == '/api/session' and method == 'GET':
                    return self._json(200, {
                        'ok': True, 'user': user, 'permissions': perms,
                        'csrf': session.get('csrf') or '',
                        'expiresAt': session.get('expiresAt') or '',
                    })

                if path == '/api/status' and method == 'GET':
                    if 'view' not in perms:
                        return self._forbidden()
                    data = server.backend.status()
                    if not isinstance(data, dict):
                        data = {}
                    data = dict(data)
                    data['ok'] = True
                    return self._json(200, data)

                if path == '/api/accounts' and method == 'GET':
                    if 'view' not in perms:
                        return self._forbidden()
                    vendor = str((query.get('vendor') or [''])[0] or '').strip() or None
                    if vendor not in (None, 'trae', 'workbuddy', 'all'):
                        return self._json(400, {'ok': False, 'error': 'bad_vendor',
                                                'message': '未知平台'})
                    fresh = str((query.get('fresh') or [''])[0] or '').strip().lower() in (
                        '1', 'true', 'yes', 'on')
                    try:
                        accounts = server.backend.accounts(vendor, fresh=fresh)
                    except TypeError:
                        try:
                            accounts = server.backend.accounts(vendor)
                        except TypeError:
                            accounts = server.backend.accounts()
                    return self._json(200, {'ok': True, 'vendor': vendor,
                                            'fresh': fresh,
                                            'accounts': accounts or []})

                if path == '/api/logs' and method == 'GET':
                    if 'view' not in perms:
                        return self._forbidden()
                    limit = _to_int((query.get('limit') or [80])[0], 80)
                    limit = max(1, min(500, limit))
                    return self._json(200, {'ok': True,
                                            'lines': server.backend.logs(limit) or []})

                if path == '/api/checkin' and method == 'POST':
                    if 'checkin' not in perms:
                        return self._forbidden()
                    body = self._read_json()
                    vendor = str(body.get('vendor') or '').strip()
                    if vendor not in ('trae', 'workbuddy'):
                        return self._json(400, {'ok': False, 'error': 'bad_vendor',
                                                'message': '未知平台'})
                    try:
                        result = server.backend.trigger('WebUI · %s' % user.get('username'),
                                                        vendor)
                    except Exception as exc:              # noqa: BLE001
                        result = {'ok': False, 'error': str(exc)}
                    return self._json(200, result if isinstance(result, dict)
                                      else {'ok': False, 'error': '面板没有返回结果'})

                if path == '/api/settings' and method == 'GET':
                    if 'schedule' not in perms:
                        return self._forbidden()
                    try:
                        full = server.backend.get_settings()
                    except Exception as exc:              # noqa: BLE001
                        return self._json(500, {'ok': False, 'error': str(exc)})
                    if role == ROLE_ADMIN:
                        return self._json(200, full)
                    return self._json(200, {'ok': True,
                                            'schedule': full.get('schedule') or {},
                                            'startup': full.get('startup') or {}})

                if path == '/api/schedule' and method == 'POST':
                    if 'schedule' not in perms:
                        return self._forbidden()
                    body = self._read_json()
                    try:
                        result = server.backend.update_schedule(body)
                    except Exception as exc:              # noqa: BLE001
                        result = {'ok': False, 'error': str(exc)}
                    return self._json(200 if result.get('ok') else 400, result)

                if path == '/api/settings/api' and method == 'POST':
                    if 'settings_api' not in perms:
                        return self._forbidden()
                    body = self._read_json()
                    try:
                        result = server.backend.update_api(body)
                    except Exception as exc:              # noqa: BLE001
                        result = {'ok': False, 'error': str(exc)}
                    return self._json(200 if result.get('ok') else 400, result)

                if path == '/api/settings/webui' and method == 'POST':
                    if 'settings_webui' not in perms:
                        return self._forbidden()
                    body = self._read_json()
                    try:
                        result = server.backend.update_webui(body)
                    except Exception as exc:              # noqa: BLE001
                        result = {'ok': False, 'error': str(exc)}
                    return self._json(200 if result.get('ok') else 400, result)

                if path == '/api/settings/startup' and method == 'POST':
                    if 'schedule' not in perms:
                        return self._forbidden()
                    body = self._read_json()
                    try:
                        result = server.backend.update_startup(body)
                    except Exception as exc:              # noqa: BLE001
                        result = {'ok': False, 'error': str(exc)}
                    return self._json(200 if result.get('ok') else 400, result)

                if path == '/api/me/profile' and method == 'POST':
                    body = self._read_json()
                    result = server.auth.update_display_name(
                        user.get('id'), body.get('displayName'))
                    return self._json(200 if result.get('ok') else 400, result)

                if path == '/api/me/password' and method == 'POST':
                    body = self._read_json()
                    result = server.auth.change_password(
                        user.get('id'), body.get('oldPassword'),
                        body.get('newPassword'))
                    if result.get('ok'):
                        # 所有会话已销毁，清掉当前 Cookie
                        result['reauth'] = True
                        return self._json(200, result, extra={
                            'Set-Cookie': self._cookie_header('', 0)})
                    return self._json(400, result)

                # ---------- 用户管理 ----------
                if path == '/api/users':
                    if 'users' not in perms:
                        return self._forbidden()
                    if method == 'GET':
                        return self._json(200, {'ok': True,
                                                'users': server.auth.list_users()})
                    body = self._read_json()
                    result = server.auth.create_user(
                        user.get('username'), body.get('username'),
                        body.get('password'), body.get('role'),
                        body.get('displayName'))
                    return self._json(200 if result.get('ok') else 400, result)

                if path == '/api/users/update' and method == 'POST':
                    if 'users' not in perms:
                        return self._forbidden()
                    body = self._read_json()
                    result = server.auth.update_user(
                        user.get('id'), user.get('username'),
                        str(body.get('id') or ''), body)
                    return self._json(200 if result.get('ok') else 400, result)

                if path == '/api/users/delete' and method == 'POST':
                    if 'users' not in perms:
                        return self._forbidden()
                    body = self._read_json()
                    result = server.auth.delete_user(
                        user.get('id'), user.get('username'),
                        str(body.get('id') or ''))
                    return self._json(200 if result.get('ok') else 400, result)

                # ---------- 安全中心 ----------
                if path == '/api/security':
                    if 'security' not in perms:
                        return self._forbidden()
                    if method == 'GET':
                        return self._json(200, {
                            'ok': True,
                            'bans': server.auth.list_bans(),
                            'loginLog': server.auth.list_login_log(120),
                            'audit': server.auth.list_audit(80),
                            'settings': server.auth.settings_public(),
                        })

                if path == '/api/security/ban' and method == 'POST':
                    if 'security' not in perms:
                        return self._forbidden()
                    body = self._read_json()
                    result = server.auth.ban_ip(
                        body.get('ip'), body.get('minutes') or 0,
                        body.get('reason') or '', by=user.get('username'),
                        actor_ip=self._client_ip())
                    return self._json(200 if result.get('ok') else 400, result)

                if path == '/api/security/unban' and method == 'POST':
                    if 'security' not in perms:
                        return self._forbidden()
                    body = self._read_json()
                    result = server.auth.unban_ip(
                        body.get('ip'), by=user.get('username'),
                        actor_ip=self._client_ip())
                    return self._json(200 if result.get('ok') else 400, result)

                if path == '/api/security/settings' and method == 'POST':
                    if 'security' not in perms:
                        return self._forbidden()
                    body = self._read_json()
                    result = server.auth.update_settings(
                        body, by=user.get('username'), ip=self._client_ip())
                    return self._json(200 if result.get('ok') else 400, result)

                return self._json(404, {'ok': False, 'error': 'not found'})

            def _forbidden(self):
                return self._json(403, {'ok': False, 'error': 'forbidden',
                                        'message': '当前账号没有权限执行这个操作'})

            def _handle_setup(self):
                if server.auth.initialized():
                    return self._json(409, {'ok': False, 'error': 'already_initialized',
                                            'message': '管理员账号已经初始化过了'})
                ip = self._client_ip()
                if server._setup_blocked(ip):
                    return self._json(429, {'ok': False, 'error': 'too_many_attempts',
                                            'message': '尝试次数过多，请稍后再试'})
                body = self._read_json()
                result = server.auth.create_first_admin(
                    body.get('code'), body.get('username'), body.get('password'),
                    body.get('displayName'), ip=ip)
                if not result.get('ok'):
                    if result.get('error') == 'bad_setup_code':
                        server._note_setup_failure(ip)
                    return self._json(400, result)
                session = server.auth.start_session(
                    result['user']['id'], ip, self.headers.get('User-Agent') or '')
                if session is None:
                    return self._json(500, {'ok': False, 'error': 'session_failed',
                                            'message': '创建会话失败'})
                return self._json(200, {
                    'ok': True, 'user': result['user'],
                    'permissions': permissions_for(result['user']['role']),
                    'csrf': session['csrf'],
                }, extra={'Set-Cookie': self._cookie_header(
                    session['token'], session['hours'] * 3600)})

            def _handle_login(self):
                ip = self._client_ip()
                body = self._read_json()
                result = server.auth.attempt_login(
                    ip, body.get('username'), body.get('password'),
                    self.headers.get('User-Agent') or '')
                if not result.get('ok'):
                    status = 403 if result.get('error') == 'banned' else 401
                    if result.get('error') == 'disabled':
                        status = 403
                    return self._json(status, result)
                token = result.pop('token')
                hours = int(result.pop('hours') or 24)
                return self._json(200, {
                    'ok': True, 'user': result['user'],
                    'permissions': permissions_for(result['user']['role']),
                    'csrf': result['csrf'], 'expiresAt': result['expiresAt'],
                }, extra={'Set-Cookie': self._cookie_header(token, hours * 3600)})

            def _handle_logout(self):
                token = self._session_token()
                if token:
                    server.auth.destroy_session(token)
                return self._json(200, {'ok': True, 'message': '已退出登录'},
                                  extra={'Set-Cookie': self._cookie_header('', 0)})

        try:
            self.httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        except OSError:
            self.httpd = None
            return False
        self.httpd.daemon_threads = True
        self._thread = threading.Thread(target=self.httpd.serve_forever,
                                        kwargs={'poll_interval': 0.2}, daemon=True)
        self._thread.start()
        return True

    def stop(self):
        httpd = self.httpd
        self.httpd = None
        if httpd is None:
            return
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:
            pass

    # ---------- 初始化尝试限速（未初始化阶段） ----------
    def _setup_blocked(self, ip):
        now = time.time()
        with self._setup_lock:
            items = [t for t in (self._setup_attempts.get(ip) or [])
                     if now - t <= 300]
            self._setup_attempts[ip] = items
            self._setup_global = [t for t in self._setup_global if now - t <= 300]
            return len(items) >= 10 or len(self._setup_global) >= 40

    def _note_setup_failure(self, ip):
        now = time.time()
        with self._setup_lock:
            items = [t for t in (self._setup_attempts.get(ip) or [])
                     if now - t <= 300]
            items.append(now)
            self._setup_attempts[ip] = items
            self._setup_global = [t for t in self._setup_global if now - t <= 300]
            self._setup_global.append(now)
            # 顺手清理过期的 IP 记录
            for key in list(self._setup_attempts.keys()):
                kept = [t for t in self._setup_attempts[key] if now - t <= 300]
                if kept:
                    self._setup_attempts[key] = kept
                else:
                    self._setup_attempts.pop(key, None)


def _to_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
