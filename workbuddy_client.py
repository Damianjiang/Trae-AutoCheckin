# -*- coding: utf-8 -*-
"""WorkBuddy（国内版 / 国际版）客户端登录态与接口封装，零第三方依赖。

参考开源实现（pi-workbuddy-hub / workbuddy-account-hub）整理：
  • 桌面端登录态文件：~/.workbuddy/auth/workbuddy-desktop.info（国内）
                      ~/.workbuddy-ai/auth/workbuddy-desktop-ai.info（国际）
    兼容旧目录 %LOCALAPPDATA%\\CodeBuddyExtension\\Data\\Public\\auth\\
  • 5.6+ 客户端把 token / 昵称等加密成 {"$wbEncrypted":1,"envelope":"..."}，
    密钥通过 ELECTRON_RUN_AS_NODE=1 运行客户端主程序向原生模块索取。
  • 国内版计费基址 www.codebuddy.cn，国际版 www.workbuddy.ai（按签发域选择）。
  • 签到：先查 checkin-activity-status，未签再 POST daily-checkin，最后回查确认。
  • 余额：get-user-resource 里逐资源包累加剩余积分。
"""
import base64
import copy
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

import paths
from wb_crypto import AESGCM

BJ_TZ = timezone(timedelta(hours=8))
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

AUTH_FILENAMES = ('workbuddy-desktop.info', 'workbuddy-desktop-ai.info',
                  'Tencent-Cloud.coding-copilot.info')
REGION_CN = 'cn'
REGION_GLOBAL = 'global'
REGION_LABELS = {REGION_CN: '国内版', REGION_GLOBAL: '国际版'}

CLIENT_UA = 'CLI/2.63.2 CodeBuddy/2.63.2'
# 官方网关 WAF 对非浏览器 UA 的 Bearer 请求可能返回 403/10085（workbuddy-account-hub 实测）
BROWSER_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36')
JSON_TIMEOUT = 15

CN_BILLING_BASES = ('https://copilot.tencent.com', 'https://www.codebuddy.cn',
                    'https://www.workbuddy.cn')
GLOBAL_BASE = 'https://www.workbuddy.ai'
GLOBAL_CODEBUDDY_BASE = 'https://www.codebuddy.ai'

# 官方接口同时存在 /v2/... 与不带 v2 的两套路径，按可用性依次回退
CHECKIN_STATUS_PATHS = ('/v2/billing/meter/checkin-activity-status',
                        '/billing/meter/checkin-activity-status',
                        '/v2/billing/meter/checkin-status',
                        '/billing/meter/checkin-status')
DAILY_CHECKIN_PATHS = ('/v2/billing/meter/daily-checkin',
                       '/billing/meter/daily-checkin')
CREDITS_SUMMARY_PATH = '/billing/meter/get-user-resource-summary'
CREDITS_OLD_PATHS = ('/v2/billing/meter/get-user-resource',
                     '/billing/meter/get-user-resource')
ENTERPRISE_CREDITS_PATH = '/billing/meter/get-enterprise-user-usage'
REFRESH_PATH = '/v2/plugin/auth/token/refresh'
OAUTH_STATE_PATH = '/v2/plugin/auth/state?platform=workbuddy'
OAUTH_TOKEN_PATH = '/v2/plugin/auth/token?state='
OAUTH_PROFILE_PATH = '/v2/plugin/login/account'

SENSITIVE_KEYS = ('accessToken', 'refreshToken', 'nickname', 'phoneNumber', 'email')
DEFAULT_ENCRYPTED_PATHS = ('account.nickname', 'auth.accessToken', 'auth.refreshToken')

_AT_REST_CACHE = {'secret': None, 'key': None, 'origin': '', 'error': ''}


class WorkBuddyError(Exception):
    pass


class UnauthorizedError(WorkBuddyError):
    pass


# ══════════════════════════════════════════════════════
# 通用小工具
# ══════════════════════════════════════════════════════
def now_ms():
    return int(time.time() * 1000)


def bj_now():
    return datetime.now(BJ_TZ)


def today_str():
    return bj_now().strftime('%Y-%m-%d')


def _home():
    return os.path.expanduser('~')


def region_of(domain):
    lowered = str(domain or '').strip().lower()
    if lowered.endswith('.workbuddy.ai') or lowered == 'workbuddy.ai':
        return REGION_GLOBAL
    if lowered.endswith('.codebuddy.ai') or lowered == 'codebuddy.ai':
        return REGION_GLOBAL
    return REGION_CN


def default_domain(region):
    return 'www.workbuddy.ai' if region == REGION_GLOBAL else 'www.workbuddy.cn'


def billing_bases(region, domain=''):
    if region == REGION_GLOBAL:
        lowered = str(domain or '').lower()
        if lowered.endswith('codebuddy.ai'):
            return (GLOBAL_CODEBUDDY_BASE, GLOBAL_BASE)
        return (GLOBAL_BASE, GLOBAL_CODEBUDDY_BASE)
    return CN_BILLING_BASES


def region_label(region):
    return REGION_LABELS.get(region, region or '-')


def account_identity(acc):
    return '%s|%s' % (acc.get('region') or region_of(acc.get('domain')),
                      str(acc.get('uid') or '').strip())


def account_name(acc):
    return str(acc.get('name') or acc.get('nickname') or acc.get('uid') or 'WorkBuddy').strip()


def _fmt_num(value):
    try:
        return '{:,.2f}'.format(float(value))
    except Exception:
        return str(value)


# ══════════════════════════════════════════════════════
# at-rest 密钥与字段加解密
# ══════════════════════════════════════════════════════
def _derive_key(secret):
    return hashlib.sha256(str(secret).encode('utf-8')).digest()


def _key_id(key):
    return hashlib.sha256(key).hexdigest()[:16]


def _key_matches_device(key):
    for folder in ('.workbuddy', '.workbuddy-ai'):
        path = os.path.join(_home(), folder, 'keyblob')
        try:
            blob = json.load(open(path, 'r', encoding='utf-8'))
            slots = blob.get('slots') or []
            want = slots[0].get('protectorKeyId') if slots else None
            if want:
                return _key_id(key) == want
        except Exception:
            continue
    return None


def _versioned_executables(root):
    versions_dir = os.path.join(root, 'versions')
    try:
        versions = [e for e in os.listdir(versions_dir)
                    if os.path.isdir(os.path.join(versions_dir, e))]
    except Exception:
        return []
    current = None
    try:
        import re
        text = open(os.path.join(root, 'activation.record'), 'r', encoding='utf-8').read()
        m = re.search(r'\b(\d+\.\d+\.\d+(?:\.\d+)?)\b', text)
        current = m.group(1) if m else None
    except Exception:
        pass
    def _sort_key(name):
        try:
            parts = tuple(int(x) for x in name.split('.'))
        except Exception:
            parts = (0,)
        return (0 if name == current else 1, tuple(-x for x in parts))
    out = []
    for version in sorted(versions, key=_sort_key):
        for name in ('WorkBuddy-app.exe', 'WorkBuddyAI-app.exe'):
            exe = os.path.join(versions_dir, version, name)
            if os.path.isfile(exe):
                out.append(exe)
    return out


def _looks_like_electron(exe):
    folder = os.path.dirname(exe)
    return (os.path.isfile(os.path.join(folder, 'resources', 'app.asar'))
            or os.path.isfile(os.path.join(folder, 'icudtl.dat')))


def app_executable_candidates():
    """桌面端真正的 Electron 主程序候选（不是根目录的 .NET 启动器）。"""
    explicit = os.environ.get('WORKBUDDY_APP_EXECUTABLE', '').strip()
    candidates = [explicit] if explicit else []
    if os.name == 'nt':
        bases = [os.environ.get('LOCALAPPDATA', ''),
                 os.environ.get('ProgramFiles', ''),
                 os.environ.get('ProgramFiles(x86)', ''),
                 os.environ.get('ProgramW6432', '')]
        for base in bases:
            if not base:
                continue
            for sub in (('Programs', 'WorkBuddy'), ('WorkBuddy',),
                        ('Programs', 'WorkBuddyAI'), ('WorkBuddyAI',)):
                root = os.path.join(base, *sub)
                candidates.extend(_versioned_executables(root))
                for name in ('WorkBuddy.exe', 'WorkBuddyAI.exe'):
                    exe = os.path.join(root, name)
                    if os.path.isfile(exe) and _looks_like_electron(exe):
                        candidates.append(exe)
    elif sys.platform == 'darwin':
        for bundle in ('/Applications/WorkBuddy.app', '/Applications/WorkBuddy AI.app'):
            exe = os.path.join(bundle, 'Contents', 'MacOS', 'Electron')
            if os.path.isfile(exe):
                candidates.append(exe)
    else:
        for exe in ('/opt/WorkBuddy/workbuddy', '/opt/WorkBuddyAI/workbuddy',
                    os.path.join(_home(), '.local', 'bin', 'workbuddy')):
            if os.path.isfile(exe):
                candidates.append(exe)
    seen, out = set(), []
    for item in candidates:
        if item and item not in seen and os.path.isfile(item):
            seen.add(item)
            out.append(item)
    return out


def _extract_secret_from_app():
    if os.name != 'nt':
        return None
    source = ("try{process.stdout.write(process._linkedBinding("
              "'electron_browser_workbuddy_storage').loggerGet())}"
              "catch(e){process.exitCode=3;process.stderr.write(String(e&&e.message||e))}")
    env = dict(os.environ)
    env['ELECTRON_RUN_AS_NODE'] = '1'
    errors = []
    for exe in app_executable_candidates():
        try:
            proc = subprocess.run([exe, '-e', source], capture_output=True, env=env,
                                  timeout=12, creationflags=CREATE_NO_WINDOW)
        except Exception as exc:
            errors.append('%s：%s' % (exe, exc))
            continue
        text = (proc.stdout or b'').decode('utf-8', 'replace').strip()
        if not text or not text.startswith(('{', '"')):
            errors.append('%s：输出不是 JSON' % os.path.basename(exe))
            continue
        try:
            payload = json.loads(text)
            if isinstance(payload, str):
                payload = json.loads(payload)
            secret = payload.get('atRestSecretKey') if isinstance(payload, dict) else ''
        except Exception:
            secret = ''
        if secret:
            return secret
        errors.append('%s：没有 atRestSecretKey' % os.path.basename(exe))
    _AT_REST_CACHE['error'] = '；'.join(errors) or '未找到 WorkBuddy 桌面端主程序'
    return None


def at_rest_secret():
    if _AT_REST_CACHE['secret']:
        return _AT_REST_CACHE['secret']
    from_env = os.environ.get('WORKBUDDY_AT_REST_KEY', '').strip()
    if from_env:
        _AT_REST_CACHE.update(secret=from_env, origin='env')
        return from_env
    for path in (os.path.join(_home(), '.workbuddy-account-hub', 'at-rest-key'),
                 os.path.join(_home(), '.workbuddy', 'at-rest-key')):
        try:
            text = open(path, 'r', encoding='utf-8').read().strip()
            if text:
                _AT_REST_CACHE.update(secret=text, origin='file')
                return text
        except Exception:
            continue
    secret = _extract_secret_from_app()
    if secret:
        _AT_REST_CACHE.update(secret=secret, origin='app', error='')
    return secret


def at_rest_key(required=True):
    if _AT_REST_CACHE['key']:
        return _AT_REST_CACHE['key']
    secret = at_rest_secret()
    if not secret:
        if not required:
            return None
        raise WorkBuddyError('拿不到 WorkBuddy at-rest 密钥：未安装客户端或客户端版本不兼容。'
                             '可设置 WORKBUDDY_AT_REST_KEY 后重试。'
                             + ('（%s）' % _AT_REST_CACHE['error'] if _AT_REST_CACHE['error'] else ''))
    key = _derive_key(secret)
    _AT_REST_CACHE['key'] = key
    return key


def key_status_text():
    secret = at_rest_secret()
    if not secret:
        return '未取到 at-rest 密钥（读取加密登录态前需要本机已安装 WorkBuddy 客户端）'
    origin = {'app': '读自桌面端', 'env': '环境变量', 'file': '密钥文件'}.get(
        _AT_REST_CACHE.get('origin'), '未知')
    matches = _key_matches_device(at_rest_key())
    verdict = '与本机 keyblob 匹配' if matches is True else (
        '与本机 keyblob 不匹配' if matches is False else '本机 keyblob 未校验')
    return '已就绪（%s，%s）' % (origin, verdict)


def _length_prefixed(value):
    raw = value.encode('utf-8') if isinstance(value, str) else value
    return len(raw).to_bytes(4, 'big') + raw


def _build_aad(key_id, framing='field'):
    frame, code = (b'WBEV1', 0x02) if framing == 'field' else (b'WBEF1', 0x01)
    return (b'WB-AAD\x00' + b'\x01' + _length_prefixed(frame) + _length_prefixed(b'sym-v1')
            + (1).to_bytes(4, 'big') + _length_prefixed(key_id) + bytes((code, 0x00, 0x00)))


def _is_encrypted(value):
    return isinstance(value, dict) and value.get('$wbEncrypted') == 1 and isinstance(
        value.get('envelope'), str)


def decrypt_field(field, key):
    env_raw = field['envelope']
    env = None
    try:
        text = base64.b64decode(env_raw).decode('utf-8')
        if text.lstrip().startswith('{'):
            env = json.loads(text)
    except Exception:
        pass
    if env is None:
        env = json.loads(env_raw)
    suite = env.get('suite', 1)
    if suite != 1:
        raise WorkBuddyError('不支持的 WorkBuddy 登录态加密版本：%s' % suite)
    nonce = base64.b64decode(env['nonce'])
    tag = base64.b64decode(env['authTag'])
    ciphertext = base64.b64decode(env['ciphertext'])
    if len(ciphertext) > 6 and ciphertext[:3] == b'WBE':
        ciphertext = ciphertext[6:]
    key_id = env.get('keyId') or _key_id(key)
    aes = AESGCM(key)
    last = None
    for framing in ('field', 'file'):
        try:
            return aes.decrypt(nonce, ciphertext, tag, _build_aad(key_id, framing)).decode('utf-8')
        except Exception as exc:
            last = exc
    raise WorkBuddyError('登录态字段解密失败（密钥不匹配或数据损坏）：%s' % last)


def encrypt_field(plaintext, key):
    nonce = os.urandom(12)
    key_id = _key_id(key)
    ciphertext, tag = AESGCM(key).encrypt(nonce, str(plaintext).encode('utf-8'),
                                          _build_aad(key_id, 'field'))
    envelope = {
        'suite': 1,
        'keyId': key_id,
        'nonce': base64.b64encode(nonce).decode('ascii'),
        'authTag': base64.b64encode(tag).decode('ascii'),
        'ciphertext': base64.b64encode(ciphertext).decode('ascii'),
    }
    return {
        '$wbEncrypted': 1,
        'envelope': base64.b64encode(json.dumps(envelope, separators=(',', ':')).encode('utf-8')).decode('ascii'),
    }


def read_field(value, key):
    if isinstance(value, str):
        return value
    if _is_encrypted(value):
        if key is None:
            return None
        return decrypt_field(value, key)
    return None


def _decrypt_document(doc, key):
    """原地解密整份登录态文档，返回被加密过的字段路径列表。"""
    paths_out = []

    def walk(node, prefix):
        if isinstance(node, dict):
            if _is_encrypted(node):
                plain = decrypt_field(node, key)
                paths_out.append(prefix)
                return plain
            return {k: walk(v, ('%s.%s' % (prefix, k)) if prefix else k)
                    for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, '%s[%d]' % (prefix, i)) for i, v in enumerate(node)]
        return node

    result = walk(doc, '')
    return result, paths_out


def _seal_at_paths(doc, key, field_paths):
    """按字段路径把明文重新包成 $wbEncrypted 信封。"""
    if not key:
        raise WorkBuddyError('写入加密登录态需要 at-rest 密钥')
    out = copy.deepcopy(doc)
    for path in field_paths:
        parts = path.split('.')
        node = out
        ok = True
        for part in parts[:-1]:
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                ok = False
                break
        if not ok or not isinstance(node, dict):
            continue
        leaf = parts[-1]
        value = node.get(leaf)
        if isinstance(value, str) and value != '' and not _is_encrypted(value):
            node[leaf] = encrypt_field(value, key)
    return out


# ══════════════════════════════════════════════════════
# 本机登录态读取
# ══════════════════════════════════════════════════════
def auth_dirs():
    dirs = [os.path.join(_home(), '.workbuddy', 'auth'),
            os.path.join(_home(), '.workbuddy-ai', 'auth')]
    local = os.environ.get('LOCALAPPDATA') or os.path.join(_home(), 'AppData', 'Local')
    roaming = os.environ.get('APPDATA') or os.path.join(_home(), 'AppData', 'Roaming')
    dirs.append(os.path.join(local, 'CodeBuddyExtension', 'Data', 'Public', 'auth'))
    if roaming != local:
        dirs.append(os.path.join(roaming, 'CodeBuddyExtension', 'Data', 'Public', 'auth'))
    return dirs


def auth_file_candidates():
    explicit = os.environ.get('WORKBUDDY_AUTH_FILE', '').strip()
    if explicit:
        return [explicit]
    out = []
    for folder in auth_dirs():
        for name in AUTH_FILENAMES:
            path = os.path.join(folder, name)
            if path not in out:
                out.append(path)
    return out


def live_auth_file(region):
    """当前版本客户端实际读取的登录态文件路径（优先新目录）。"""
    explicit = os.environ.get('WORKBUDDY_AUTH_FILE', '').strip()
    if explicit:
        return explicit
    if region == REGION_GLOBAL:
        current = os.path.join(_home(), '.workbuddy-ai', 'auth', 'workbuddy-desktop-ai.info')
        legacy_names = ('workbuddy-desktop-ai.info', 'workbuddy-desktop.info',
                        'Tencent-Cloud.coding-copilot.info')
    else:
        current = os.path.join(_home(), '.workbuddy', 'auth', 'workbuddy-desktop.info')
        legacy_names = ('workbuddy-desktop.info', 'Tencent-Cloud.coding-copilot.info')
    if os.path.isfile(current) or os.path.isdir(os.path.dirname(current)):
        return current
    local = os.environ.get('LOCALAPPDATA') or os.path.join(_home(), 'AppData', 'Local')
    roaming = os.environ.get('APPDATA') or os.path.join(_home(), 'AppData', 'Roaming')
    for base in (local, roaming):
        for name in legacy_names:
            legacy = os.path.join(base, 'CodeBuddyExtension', 'Data', 'Public', 'auth', name)
            if os.path.isfile(legacy):
                return legacy
    return current


def _read_json_file(path):
    with open(path, 'r', encoding='utf-8') as fh:
        return json.load(fh)


def _account_from_doc(doc, key, file_path, enc_paths=None, source='读取本机客户端'):
    """把一份解密的登录态文档转成面板账号对象。"""
    auth = doc.get('auth') if isinstance(doc.get('auth'), dict) else {}
    account = doc.get('account') if isinstance(doc.get('account'), dict) else {}
    access = auth.get('accessToken')
    if not isinstance(access, str) or not access:
        return None
    refresh = auth.get('refreshToken') if isinstance(auth.get('refreshToken'), str) else ''
    domain = str(auth.get('domain') or '').strip()
    uid = str(account.get('uid') or '').strip()
    uin = str(account.get('uin') or '').strip()
    expires = auth.get('expiresAt') or 0
    try:
        expires = int(expires)
    except Exception:
        expires = 0
    if expires and expires < 10 ** 12:
        expires *= 1000
    region = region_of(domain)
    nickname = str(account.get('nickname') or '').strip()
    allowed = set(DEFAULT_ENCRYPTED_PATHS) | {'account.phoneNumber', 'account.email'}
    sealed_paths = [p for p in (enc_paths or []) if p in allowed]
    return {
        'uid': uid,
        'uin': uin,
        'name': nickname or uin or uid[:8] or 'WorkBuddy',
        'nickname': nickname,
        'region': region,
        'domain': domain or default_domain(region),
        'accessToken': access,
        'refreshToken': refresh,
        'expiresAt': expires,
        'enabled': True,
        'source': source,
        'client': 'WorkBuddy AI' if region == REGION_GLOBAL else 'WorkBuddy',
        'clientFile': file_path,
        'accountMeta': account,
        'authMeta': auth,
        'enterpriseId': str(account.get('enterpriseId') or account.get('enterprise_id')
                            or account.get('tenantId') or '').strip(),
        'encryptedFields': sealed_paths or list(DEFAULT_ENCRYPTED_PATHS),
    }


def read_local_accounts():
    """读取本机 WorkBuddy（国内版 + 国际版）登录态。

    返回 (accounts, errors)。只读，不修改客户端文件；旧版明文登录态与新版
    `$wbEncrypted` 加密登录态都支持。
    """
    accounts, errors = [], []
    seen = set()
    candidates = [p for p in auth_file_candidates() if os.path.isfile(p)]
    if not candidates:
        return [], ['未找到 WorkBuddy 登录态（先在客户端登录一次）']
    key = None
    key_error = ''
    for path in candidates:
        try:
            raw = _read_json_file(path)
        except Exception as exc:
            errors.append('%s 读取失败：%s' % (os.path.basename(path), exc))
            continue
        sealed = '$wbEncrypted' in json.dumps(raw, ensure_ascii=False)
        if sealed and key is None:
            try:
                key = at_rest_key()
            except Exception as exc:
                key_error = str(exc)
        if sealed and key is None:
            errors.append('%s 已加密，但拿不到 at-rest 密钥：%s'
                          % (os.path.basename(path), key_error))
            continue
        try:
            doc, enc_paths = (raw, [])
            if sealed:
                doc, enc_paths = _decrypt_document(raw, key)
            account = _account_from_doc(doc, key, path, enc_paths=enc_paths)
        except Exception as exc:
            errors.append('%s 解析失败：%s' % (os.path.basename(path), exc))
            continue
        if not account:
            continue
        ident = account_identity(account)
        if ident in seen:
            continue
        seen.add(ident)
        accounts.append(account)
    return accounts, errors


def describe_live():
    """当前客户端登录的账号（用于界面底部展示）。"""
    out = {}
    for region in (REGION_CN, REGION_GLOBAL):
        path = live_auth_file(region)
        info = {'region': region, 'loggedIn': False, 'uid': '', 'uin': '',
                'nickname': '', 'domain': '', 'file': path}
        try:
            raw = _read_json_file(path)
            account = raw.get('account') or {}
            auth = raw.get('auth') or {}
            info['uid'] = str(account.get('uid') or '')
            info['uin'] = str(account.get('uin') or '')
            info['domain'] = str(auth.get('domain') or '')
            info['loggedIn'] = bool(info['uid'])
            if info['loggedIn']:
                key = at_rest_key(required=False)
                nick = account.get('nickname')
                if isinstance(nick, str):
                    info['nickname'] = nick
                elif key is not None and _is_encrypted(nick):
                    try:
                        info['nickname'] = decrypt_field(nick, key)
                    except Exception:
                        info['nickname'] = ''
        except Exception:
            pass
        out[region] = info
    return out


# ══════════════════════════════════════════════════════
# HTTP 接口
# ══════════════════════════════════════════════════════
def _force_ipv4_once():
    if os.environ.get('WORKBUDDY_FORCE_IPV4', '1').strip() in ('0', 'false', 'off'):
        return
    if getattr(socket, '_wb_ipv4_patched', False):
        return
    original = socket.getaddrinfo
    def ipv4_only(host, port, family=0, type=0, proto=0, flags=0):
        return original(host, port, socket.AF_INET, type, proto, flags)
    socket.getaddrinfo = ipv4_only
    socket._wb_ipv4_patched = True


def _http(url, method='GET', headers=None, body=None, timeout=JSON_TIMEOUT):
    _force_ipv4_once()
    data = body.encode('utf-8') if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', 'replace')
            return resp.status, raw
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode('utf-8', 'replace')
        except Exception:
            raw = ''
        return exc.code, raw


class ApiAnswer:
    def __init__(self, http, text):
        self.http = int(http or 0)
        self.raw = text or ''
        self.json = False
        self.code = 0
        self.msg = ''
        self.data = {}
        try:
            doc = json.loads(self.raw)
            if isinstance(doc, dict):
                self.json = True
                self.code = doc.get('code', 0)
                if isinstance(self.code, str) and self.code.lstrip('-').isdigit():
                    self.code = int(self.code)
                self.msg = str(doc.get('message') or doc.get('msg') or '')
                data = doc.get('data')
                self.data = data if isinstance(data, dict) else {}
        except Exception:
            self.msg = self.raw[:120]


def _parse_sse_json(text):
    """有些接口返回 data: {...} 的流式包装，兼容一下。"""
    for line in str(text or '').splitlines():
        line = line.strip()
        if line.startswith('data:'):
            piece = line[5:].strip()
            if piece and piece != '[DONE]':
                try:
                    return json.loads(piece)
                except Exception:
                    continue
    return None


def _api_headers(account):
    headers = {
        'Authorization': 'Bearer %s' % account.get('accessToken', ''),
        'Accept': 'application/json',
        'Content-Type': 'application/json',
        'User-Agent': BROWSER_UA,
    }
    uid = str(account.get('uid') or '').strip()
    if uid:
        headers['X-User-Id'] = uid
    domain = str(account.get('domain') or '').strip()
    if domain:
        headers['X-Domain'] = domain
    enterprise = str(account.get('enterpriseId') or '').strip()
    if enterprise:
        headers['X-Enterprise-Id'] = enterprise
        headers['X-Tenant-Id'] = enterprise
    return headers


def unwrap_data(data):
    """兼容 { data: {...} } 与 { data: { data: {...} } } 两种信封。"""
    if not isinstance(data, dict):
        return {}
    inner = data.get('data')
    if isinstance(inner, dict) and any(
            key in inner for key in ('accessToken', 'access_token', 'credit', 'Credit',
                                     'streak_days', 'streakDays', 'credit_delayed',
                                     'today_checked_in', 'todayCheckedIn', 'active',
                                     'total_credits')):
        return inner
    return data


def _jwt_payload(token):
    try:
        part = str(token or '').split('.')[1]
        part += '=' * (-len(part) % 4)
        data = json.loads(base64.urlsafe_b64decode(part))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def billing_request(account, paths, body='{}', method='POST'):
    """依次尝试计费基址 / 路径，遇到网关错误（404/405/5xx/非 JSON）才换下一个。"""
    region = account.get('region') or region_of(account.get('domain'))
    bases = billing_bases(region, account.get('domain'))
    last = None
    for base in bases:
        for path in paths:
            try:
                http, text = _http(base + path, method=method,
                                   headers=_api_headers(account), body=body)
            except Exception as exc:
                last = exc
                continue
            answer = ApiAnswer(http, text)
            if answer.http in (404, 405) or answer.http >= 500 or not answer.json:
                last = answer
                continue
            return answer
    if isinstance(last, Exception):
        raise WorkBuddyError('连不上 WorkBuddy 接口：%s' % last)
    if last is not None and last.json:
        return last
    raise WorkBuddyError('WorkBuddy 接口返回了非 JSON（可能是网关拦截）')


def checkin_status(account):
    answer = billing_request(account, CHECKIN_STATUS_PATHS)
    if answer.http == 401:
        raise UnauthorizedError('登录态失效（http 401），需要重新登录该账号')
    if answer.http >= 400 or answer.code not in (0, None, 200):
        raise WorkBuddyError('查询签到状态失败（http %s / code %s）：%s'
                             % (answer.http, answer.code, answer.msg or answer.raw[:80]))
    return unwrap_data(answer.data)


def claim_daily(account):
    answer = billing_request(account, DAILY_CHECKIN_PATHS)
    if answer.http == 401:
        raise UnauthorizedError('签到请求被拒（http 401），登录态已失效')
    if answer.http == 429:
        raise WorkBuddyError('签到请求失败（http 429）：%s' % (answer.msg or answer.raw[:80]))
    if answer.http >= 500:
        raise WorkBuddyError('签到请求失败（http %s）：%s' % (answer.http, answer.msg or answer.raw[:80]))
    # 已签到/不可参与会以 HTTP 400 + 业务码返回（实测 code=10001 "今天已签到，请明天再来"），
    # 这类 JSON 响应要交给上层按业务码归类，不能直接当网络失败抛掉
    if answer.http >= 400 and not answer.json:
        raise WorkBuddyError('签到请求失败（http %s）：%s' % (answer.http, answer.raw[:80]))
    return answer


def _package_remain(raw):
    def precise(key):
        val = raw.get(key + 'Precise')
        if isinstance(val, str) and val.strip() != '':
            try:
                return float(val)
            except Exception:
                pass
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
        val = raw.get(key)
        if isinstance(val, str) and val.strip() != '':
            try:
                return float(val)
            except Exception:
                pass
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
        return None

    has_cycle = ('CycleCapacityRemain' in raw or 'CycleCapacityRemainPrecise' in raw)
    value = precise('CycleCapacityRemain' if has_cycle else 'CapacityRemain')
    if value is None:
        value = precise('CapacityRemain')
    return max(0.0, value or 0.0)


def _num(value):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip() != '':
        try:
            return float(value.strip())
        except Exception:
            return None
    return None


def _parse_summary_credits(data):
    """新版 get-user-resource-summary：data.TotalCredits 就是可用总积分。"""
    data = data if isinstance(data, dict) else {}
    total = _num(data.get('TotalCredits'))
    if total is not None and total >= 0:
        return total
    for key in ('Packages', 'CreditGroups'):
        items = data.get(key)
        if not isinstance(items, list):
            continue
        vals = []
        for item in items:
            if not isinstance(item, dict):
                continue
            value = None
            for field in ('CycleRemainCapacity', 'CycleRemainCapacityPrecise',
                          'CapacityRemain', 'CapacityRemainPrecise',
                          'CycleRemain', 'Remain'):
                value = _num(item.get(field))
                if value is not None:
                    break
            if value is not None:
                vals.append(value)
        if vals:
            return sum(vals)
    return None


def _parse_old_credits(data):
    """旧版 get-user-resource：data.Response.Data.Accounts 或 data.Accounts。"""
    data = data if isinstance(data, dict) else {}
    response = data.get('Response')
    inner = response.get('Data') if isinstance(response, dict) else None
    accounts = data.get('Accounts')
    if not isinstance(accounts, list) and isinstance(inner, dict):
        accounts = inner.get('Accounts')
    if isinstance(accounts, list):
        return sum(_package_remain(item) for item in accounts if isinstance(item, dict))
    if isinstance(inner, dict):
        dosage = _num(inner.get('TotalDosage'))
        if dosage is not None:
            return dosage
    return None


def fetch_credits(account, cache=None):
    """当前可用积分（优先新版 summary，回退旧版资源包求和）；失败返回 None。"""
    def lookup():
        # 0) 企业成员：limitNum - credit
        if str(account.get('enterpriseId') or '').strip():
            try:
                answer = billing_request(account, (ENTERPRISE_CREDITS_PATH,))
                if answer.http == 401:
                    return None, True
                if answer.http < 400 and answer.code in (0, None, 200):
                    wrapper = answer.data.get('Data') if isinstance(answer.data, dict) else None
                    inner = wrapper if isinstance(wrapper, dict) else (
                        answer.data if isinstance(answer.data, dict) else {})
                    limit = _num(inner.get('limitNum')) or _num(inner.get('LimitNum'))
                    used = _num(inner.get('credit')) or _num(inner.get('Credit'))
                    if limit is not None and used is not None:
                        return max(0.0, limit - used), False
            except Exception:
                pass
        # 1) 新版聚合接口（不带 /v2）；WAF 拒绝时回退旧接口
        try:
            answer = billing_request(account, (CREDITS_SUMMARY_PATH,))
            if answer.http == 401:
                return None, True
            if answer.http < 400 and answer.code in (0, None, 200):
                value = _parse_summary_credits(answer.data)
                if value is not None:
                    return value, False
        except Exception:
            pass
        # 2) 旧版资源包接口（/v2 与不带 v2 都试）
        try:
            answer = billing_request(account, CREDITS_OLD_PATHS)
            if answer.http == 401:
                return None, True
            if answer.http < 400 and answer.code in (0, None, 200):
                value = _parse_old_credits(answer.data)
                if value is not None:
                    return value, False
        except Exception:
            pass
        return None, False

    try:
        value, need_refresh = lookup()
        if need_refresh and account.get('refreshToken'):
            ok, _msg = refresh_account(account)
            if ok:
                _cache_put(account, cache)
                value, _ = lookup()
        return round(float(value), 2) if value is not None else None
    except Exception:
        return None


def client_running(region):
    """本机对应版本 WorkBuddy 客户端是否在运行。"""
    names = _client_process_names(region)
    if os.name == 'nt':
        for name in names:
            try:
                proc = subprocess.run(
                    ['tasklist', '/FI', 'IMAGENAME eq %s' % name, '/NH'],
                    capture_output=True, timeout=6, creationflags=CREATE_NO_WINDOW)
                text = (proc.stdout or b'').decode('utf-8', 'replace').lower()
                if name.lower() in text:
                    return True
            except Exception:
                pass
        return False
    try:
        proc = subprocess.run(['pgrep', '-f', 'workbuddy'], capture_output=True, timeout=3)
        return proc.returncode == 0
    except Exception:
        return False


def _adopt_live_account_token(account):
    """同 uid 的客户端登录态里已有更新 token 时，直接采用，避免重复消耗 refreshToken。"""
    region = account.get('region') or region_of(account.get('domain'))
    uid = str(account.get('uid') or '').strip()
    if not uid:
        return False
    path = live_auth_file(region)
    if not os.path.isfile(path):
        return False
    try:
        raw = _read_json_file(path)
        raw_uid = str((raw.get('account') or {}).get('uid') or '')
        if raw_uid and raw_uid != uid:
            return False
        sealed = '$wbEncrypted' in json.dumps(raw, ensure_ascii=False)
        key = at_rest_key() if sealed else None
        if sealed:
            doc, enc_paths = _decrypt_document(raw, key)
        else:
            doc, enc_paths = raw, []
        live = _account_from_doc(doc, key, path, enc_paths=enc_paths)
    except Exception:
        return False
    if not live or str(live.get('uid') or '') != uid:
        return False
    if not live.get('accessToken'):
        return False
    if live.get('expiresAt') and int(live['expiresAt']) <= now_ms() + 60_000:
        return False
    try:
        cur_exp = int(account.get('expiresAt') or 0)
        live_exp = int(live.get('expiresAt') or 0)
        if cur_exp and live_exp and live_exp < cur_exp:
            return False       # 不让客户端旧 token 覆盖面板里更新的 token
    except Exception:
        pass
    account['accessToken'] = live['accessToken']
    if live.get('refreshToken'):
        account['refreshToken'] = live['refreshToken']
    if live.get('expiresAt'):
        account['expiresAt'] = live['expiresAt']
    if live.get('domain'):
        account['domain'] = live['domain']
        account['region'] = region_of(live['domain'])
    if isinstance(live.get('authMeta'), dict):
        meta = account.get('authMeta')
        if not isinstance(meta, dict):
            meta = {}
        meta.update(live['authMeta'])
        account['authMeta'] = meta
    return True


def _sync_live_auth_tokens(account):
    """续期成功后，若客户端未运行且当前登录的就是这个号，同步写回客户端登录态。

    refreshToken 一旦轮换，客户端手里的旧 RT 就作废；写回可避免下次打开客户端被强制登出。
    只在客户端未运行、文件 uid 一致时操作，失败不影响续期结果（新 token 已落盘缓存）。
    """
    region = account.get('region') or region_of(account.get('domain'))
    uid = str(account.get('uid') or '').strip()
    if not uid or client_running(region):
        return False
    path = live_auth_file(region)
    if not os.path.isfile(path):
        return False
    try:
        raw = _read_json_file(path)
        if str((raw.get('account') or {}).get('uid') or '') != uid:
            return False
        sealed = '$wbEncrypted' in json.dumps(raw, ensure_ascii=False)
        key = at_rest_key() if sealed else None
        auth = raw.setdefault('auth', {})
        if sealed:
            auth['accessToken'] = encrypt_field(account.get('accessToken', ''), key)
            if account.get('refreshToken'):
                auth['refreshToken'] = encrypt_field(account['refreshToken'], key)
        else:
            auth['accessToken'] = account.get('accessToken', '')
            if account.get('refreshToken'):
                auth['refreshToken'] = account['refreshToken']
        meta = account.get('authMeta') if isinstance(account.get('authMeta'), dict) else {}
        for key_name in ('expiresAt', 'expiresIn', 'refreshExpiresIn', 'refreshExpiresAt',
                         'lastRefreshTime', 'tokenType', 'sessionState', 'scope', 'domain'):
            val = meta.get(key_name)
            if val not in (None, ''):
                auth[key_name] = val
        auth['expiresAt'] = account.get('expiresAt', auth.get('expiresAt', 0))
        if account.get('domain'):
            auth['domain'] = account['domain']
        auth['lastRefreshTime'] = now_ms()
        tmp = path + '.trae_tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(raw, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def refresh_account(account):
    """用 refreshToken 换新 token，成功返回 (True, '') 并原地更新账号。

    协议对齐官方客户端日志（workbuddy-account-hub 逆向）：
      POST https://{auth.domain}/v2/plugin/auth/token/refresh
      headers: X-Domain / X-Refresh-Token / X-Auth-Refresh-Source: plugin
      响应可能是 { data: { data: { accessToken, refreshToken, expiresIn, ... } } }
    旧 refreshToken 成功即作废，因此成功后调用方必须立刻落盘（_cache_put 会原子写）。
    """
    refresh_token = str(account.get('refreshToken') or '').strip()
    if not refresh_token:
        return False, '没有 refreshToken'
    region = account.get('region') or region_of(account.get('domain'))
    domain = str(account.get('domain') or '').strip() or default_domain(region)
    uid = str(account.get('uid') or '').strip()
    # 同 uid 的客户端若已自己续期，先直接采用它的新 token，避免争抢同一个 refreshToken
    if uid and _adopt_live_account_token(account):
        return True, ''
    # 与官方客户端争抢同一个 refreshToken 会让客户端被强制登出（account-hub 实测风险）
    if uid:
        try:
            live = live_auth_file(region)
            if os.path.isfile(live):
                live_doc = _read_json_file(live)
                live_uid = str((live_doc.get('account') or {}).get('uid') or '')
                if live_uid == uid and client_running(region):
                    return False, '该账号正登录在运行中的 WorkBuddy 客户端里，续期会和客户端争抢 refreshToken；请先退出客户端再试'
        except Exception:
            pass
    url = 'https://%s%s' % (domain, REFRESH_PATH)
    last_error = '续期接口不可用'
    auth_error = ''
    for source in ('plugin', 'workbuddy'):
        headers = {
            'Content-Type': 'application/json',
            'Accept': 'application/json',
            'User-Agent': BROWSER_UA,
            'X-Domain': domain,
            'X-Refresh-Token': refresh_token,
            'X-Auth-Refresh-Source': source,
        }
        try:
            http, text = _http(url, method='POST', headers=headers, body='{}')
        except Exception as exc:
            last_error = str(exc)
            continue
        answer = ApiAnswer(http, text)
        if http in (401, 403) and answer.json:
            auth_error = 'refreshToken 已被上游拒绝（http %d），需要重新登录该账号' % http
            continue
        if http == 404:
            last_error = '续期端点不存在（http 404，%s）' % url
            continue
        if http >= 500 or not answer.json:
            last_error = ('http %s' % http) if http >= 500 else (answer.msg or '非 JSON')
            continue
        if answer.code == 12153:
            return False, 'refreshToken 已被服务端拒绝（12153）：%s' % (
                answer.msg or '需要重新登录该账号')
        if http >= 400 or answer.code not in (0, None, 200):
            last_error = answer.msg or ('code=%s' % answer.code)
            continue
        data = unwrap_data(answer.data)
        access = data.get('accessToken') or data.get('access_token')
        if not isinstance(access, str) or not access:
            last_error = '续期返回里没有 accessToken'
            continue
        now = now_ms()
        account['accessToken'] = access
        new_refresh = data.get('refreshToken') or data.get('refresh_token')
        if isinstance(new_refresh, str) and new_refresh.strip():
            account['refreshToken'] = new_refresh.strip()
        new_domain = data.get('domain')
        if isinstance(new_domain, str) and new_domain.strip():
            account['domain'] = new_domain.strip()
            account['region'] = region_of(new_domain.strip())
            domain = account['domain']
        meta = account.get('authMeta')
        if not isinstance(meta, dict):
            meta = {}
        for key in ('accessToken', 'refreshToken', 'expiresIn', 'refreshExpiresIn',
                    'tokenType', 'sessionState', 'domain', 'lastRefreshTime'):
            val = data.get(key)
            if val is not None and val != '':
                meta[key] = val
        meta['accessToken'] = account['accessToken']
        if account.get('refreshToken'):
            meta['refreshToken'] = account['refreshToken']
        meta['domain'] = account.get('domain') or domain
        meta['lastRefreshTime'] = now
        expires_in = data.get('expiresIn') or data.get('expires_in') or meta.get('expiresIn')
        try:
            exp_sec = int(expires_in) if expires_in else 0
        except Exception:
            exp_sec = 0
        if exp_sec > 0:
            account['expiresAt'] = now + exp_sec * 1000
            meta['expiresAt'] = account['expiresAt']
        else:
            expires_at = data.get('expiresAt') or data.get('expires_at')
            if isinstance(expires_at, (int, float)) and expires_at:
                account['expiresAt'] = int(expires_at) if expires_at > 10 ** 12 else int(expires_at * 1000)
                meta['expiresAt'] = account['expiresAt']
        rexp_in = (data.get('refreshExpiresIn') or data.get('refresh_expires_in')
                   or meta.get('refreshExpiresIn'))
        try:
            rexp_sec = int(rexp_in) if rexp_in else 0
        except Exception:
            rexp_sec = 0
        if rexp_sec > 0:
            meta['refreshExpiresAt'] = now + rexp_sec * 1000
        account['authMeta'] = meta
        _sync_live_auth_tokens(account)
        return True, ''
    return False, auth_error or last_error


def needs_refresh(account):
    expires = account.get('expiresAt') or 0
    try:
        expires = int(expires)
    except Exception:
        expires = 0
    if expires <= 0:
        # 没有到期时间时：有 accessToken 先用；没有才立即续期，避免无谓消耗已轮换的 RT
        return not bool(str(account.get('accessToken') or '').strip())
    return expires <= now_ms() + 60_000


def ensure_access_token(account, cache=None):
    """token 缺失或快过期时续期一次；返回 (ok, message)。"""
    if str(account.get('accessToken') or '').strip() and not needs_refresh(account):
        return True, ''
    if not str(account.get('refreshToken') or '').strip():
        if account.get('accessToken'):
            return True, ''
        return False, '缺少 accessToken 与 refreshToken'
    ok, msg = refresh_account(account)
    if ok:
        _cache_put(account, cache)
    return ok, msg


# ══════════════════════════════════════════════════════
# 浏览器 OAuth 登录
# ══════════════════════════════════════════════════════
def oauth_base(region):
    # 与 pi-workbuddy-hub 实测流程一致：国内用 codebuddy.cn，国际用 workbuddy.ai
    return GLOBAL_BASE if region == REGION_GLOBAL else 'https://www.codebuddy.cn'


def oauth_start(region):
    base = oauth_base(region)
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    try:
        http, text = _http(base + OAUTH_STATE_PATH, method='POST', headers=headers, body='{}')
    except Exception as exc:
        raise WorkBuddyError('连不上 %s，无法开始登录（%s）' % (base, exc))
    answer = ApiAnswer(http, text)
    if not answer.json:
        raise WorkBuddyError('登录服务返回了非 JSON（http %s）' % http)
    state = str(answer.data.get('state') or answer.data.get('State') or '')
    if not state:
        raise WorkBuddyError('登录服务没有签发 state（http %s）' % http)
    auth_url = str(answer.data.get('authUrl') or answer.data.get('auth_url')
                   or answer.data.get('url') or '')
    if not auth_url:
        auth_url = '%s/login?state=%s' % (base, state)
    return {'region': region, 'base': base, 'state': state, 'auth_url': auth_url}


def _find_str(obj, keys):
    if isinstance(obj, dict):
        for key in keys:
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return str(val)
        for val in obj.values():
            found = _find_str(val, keys)
            if found:
                return found
    elif isinstance(obj, list):
        for val in obj:
            found = _find_str(val, keys)
            if found:
                return found
    return ''


def _fetch_profile(base, access_token, domain=''):
    headers = {'Authorization': 'Bearer ' + access_token, 'Accept': 'application/json'}
    if domain:
        headers['X-Domain'] = domain
    try:
        http, text = _http(base + OAUTH_PROFILE_PATH, method='GET', headers=headers)
        answer = ApiAnswer(http, text)
        if answer.json:
            return answer.data
    except Exception:
        pass
    return {}


def oauth_poll(session):
    """轮询一次登录结果：返回 {'done': False} 或 {'done': True, 'account': {...}}。"""
    base = session['base']
    state = session['state']
    region = session['region']
    try:
        http, text = _http(base + OAUTH_TOKEN_PATH + urllib.parse.quote(state),
                           method='GET', headers={'Accept': 'application/json'})
    except Exception:
        return {'done': False}
    try:
        doc = json.loads(text)
    except Exception:
        doc = _parse_sse_json(text)
    if not isinstance(doc, dict):
        return {'done': False}
    code = doc.get('code', -1)
    if code not in (0, 200):
        return {'done': False}
    data = doc.get('data') if isinstance(doc.get('data'), dict) else {}
    access = _find_str(data, ('accessToken', 'access_token', 'AccessToken'))
    if not access:
        return {'done': False}
    refresh = _find_str(data, ('refreshToken', 'refresh_token', 'RefreshToken'))
    payload = _jwt_payload(access)
    domain = _find_str(data, ('domain', 'Domain'))
    if not domain:
        iss = str(payload.get('iss') or '')
        if '://' in iss:
            domain = iss.split('://', 1)[1].split('/', 1)[0]
    domain = domain or default_domain(region)
    expires_in = data.get('expiresIn') or data.get('expires_in')
    expires_at = data.get('expiresAt') or data.get('expires_at')
    if isinstance(expires_at, (int, float)) and expires_at:
        expires = int(expires_at) if expires_at > 10 ** 12 else int(expires_at * 1000)
    elif isinstance(expires_in, (int, float)) and expires_in > 0:
        expires = now_ms() + int(expires_in) * 1000
    else:
        expires = 0
    profile = _fetch_profile(base, access, domain)
    uid = (_find_str(profile, ('uid', 'userId', 'UserId', 'user_id'))
           or str(payload.get('sub') or payload.get('uid') or ''))
    uin = _find_str(profile, ('uin', 'Uin')) or str(payload.get('uin') or '')
    nickname = (_find_str(profile, ('nickname', 'nickName', 'NickName', 'screenName', 'name'))
                or str(payload.get('nickname') or payload.get('preferred_username') or ''))
    account_meta = {
        'uid': uid, 'uin': uin, 'nickname': nickname,
        'type': _find_str(profile, ('type', 'accountType')) or '',
        'lastLogin': True, 'logOutEnable': False,
    }
    avatar = _find_str(profile, ('avatarUrl', 'avatar_url', 'avatar'))
    if avatar:
        account_meta['avatarUrl'] = avatar
    auth_meta = {
        'accessToken': access, 'refreshToken': refresh, 'expiresAt': expires,
        'expiresIn': int(expires_in) if isinstance(expires_in, (int, float)) else 0,
        'tokenType': 'Bearer', 'domain': domain, 'lastRefreshTime': now_ms(),
    }
    enterprise = _find_str(profile, ('enterpriseId', 'EnterpriseId', 'enterprise_id'))
    region = region_of(domain)
    account = {
        'uid': uid or ('wb-' + hashlib.sha1(access.encode()).hexdigest()[:12]),
        'uin': uin,
        'name': nickname or uin or (uid[:8] if uid else 'WorkBuddy'),
        'nickname': nickname,
        'region': region,
        'domain': domain,
        'accessToken': access,
        'refreshToken': refresh,
        'expiresAt': expires,
        'enabled': True,
        'source': '浏览器授权登录',
        'client': 'WorkBuddy AI' if region == REGION_GLOBAL else 'WorkBuddy',
        'accountMeta': account_meta,
        'authMeta': auth_meta,
        'enterpriseId': enterprise,
        'encryptedFields': list(DEFAULT_ENCRYPTED_PATHS),
    }
    return {'done': True, 'account': account}


# ══════════════════════════════════════════════════════
# token 缓存（续期后换新 token 时落盘，面板再合并回配置）
# ══════════════════════════════════════════════════════
def _cache_file():
    return paths.workbuddy_token_cache_file()


def load_cache():
    try:
        data = _read_json_file(_cache_file())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_cache(cache):
    try:
        target = _cache_file()
        os.makedirs(os.path.dirname(target), exist_ok=True)
        tmp = target + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(cache, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, target)
        return True
    except Exception:
        return False


def _cache_put(account, cache=None):
    book = cache if isinstance(cache, dict) else load_cache()
    item = {
        'uid': account.get('uid', ''),
        'region': account.get('region', ''),
        'accessToken': account.get('accessToken', ''),
        'refreshToken': account.get('refreshToken', ''),
        'expiresAt': account.get('expiresAt', 0),
        'domain': account.get('domain', ''),
        'updatedAt': now_ms(),
    }
    if isinstance(account.get('authMeta'), dict) and account.get('authMeta'):
        item['authMeta'] = account.get('authMeta')
    book[account_identity(account)] = item
    # refreshToken 成功即轮换：每次更新必须立刻原子落盘，避免进程中断丢失新 RT
    save_cache(book)


def apply_cache(accounts, cache=None):
    """把缓存里续期后的新 token 合并回面板账号列表；返回变更条数。"""
    book = cache if isinstance(cache, dict) else load_cache()
    if not book:
        return 0
    changed = 0
    for acc in accounts or []:
        item = book.get(account_identity(acc))
        if not isinstance(item, dict):
            continue
        new_at = str(item.get('accessToken') or '')
        old_at = str(acc.get('accessToken') or '')
        new_exp = int(item.get('expiresAt') or 0)
        old_exp = int(acc.get('expiresAt') or 0)
        if new_at and (new_at != old_at or new_exp > old_exp):
            acc['accessToken'] = new_at
            if item.get('refreshToken'):
                acc['refreshToken'] = item['refreshToken']
            if new_exp:
                acc['expiresAt'] = new_exp
            if item.get('domain'):
                acc['domain'] = item['domain']
            meta = item.get('authMeta')
            if isinstance(meta, dict) and meta:
                target_meta = acc.setdefault('authMeta', {})
                if isinstance(target_meta, dict):
                    for key, val in meta.items():
                        if val not in (None, ''):
                            target_meta[key] = val
                else:
                    acc['authMeta'] = dict(meta)
            changed += 1
    return changed


# ══════════════════════════════════════════════════════
# 切换客户端账号
# ══════════════════════════════════════════════════════
def _client_process_names(region):
    return ('WorkBuddyAI.exe', 'WorkBuddyAI-app.exe') if region == REGION_GLOBAL else (
        'WorkBuddy.exe', 'WorkBuddy-app.exe')


def _client_launcher(region):
    local = os.environ.get('LOCALAPPDATA') or ''
    names = ('WorkBuddyAI.exe',) if region == REGION_GLOBAL else ('WorkBuddy.exe',)
    product = 'WorkBuddyAI' if region == REGION_GLOBAL else 'WorkBuddy'
    bases = [local, os.environ.get('ProgramFiles', ''), os.environ.get('ProgramFiles(x86)', '')]
    for base in bases:
        if not base:
            continue
        for sub in (('Programs', product), (product,)):
            launcher = os.path.join(base, *sub, names[0])
            if os.path.isfile(launcher):
                return launcher
    if region == REGION_GLOBAL:
        for exe in app_executable_candidates():
            if 'workbuddyai' in os.path.basename(exe).lower():
                return exe
    else:
        for exe in app_executable_candidates():
            if 'workbuddyai' not in os.path.basename(exe).lower():
                return exe
    return ''


def _kill_client(region, log=None):
    for name in _client_process_names(region):
        try:
            subprocess.run(['taskkill', '/F', '/IM', name, '/T'], capture_output=True,
                           timeout=10, creationflags=CREATE_NO_WINDOW)
        except Exception:
            pass
    time.sleep(1.2)
    (log or (lambda m, lv='dim': None))('已结束正在运行的 %s 进程' % (
        'WorkBuddy AI' if region == REGION_GLOBAL else 'WorkBuddy'), 'dim')


def _launch_client(region, log=None):
    launcher = _client_launcher(region)
    if not launcher:
        return False, '找不到 WorkBuddy 启动程序，请手动打开客户端'
    try:
        flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(
            subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        subprocess.Popen([launcher], cwd=os.path.dirname(launcher),
                         creationflags=flags, close_fds=True)
        (log or (lambda m, lv='dim': None))('已启动 %s' % os.path.basename(launcher), 'dim')
        return True, ''
    except Exception as exc:
        return False, '启动客户端失败：%s' % exc


def _build_auth(target, key, sealed):
    auth = copy.deepcopy(target.get('authMeta') or {})
    auth['accessToken'] = target.get('accessToken', auth.get('accessToken', ''))
    auth['refreshToken'] = target.get('refreshToken', auth.get('refreshToken', ''))
    auth['expiresAt'] = target.get('expiresAt', auth.get('expiresAt', 0))
    auth['domain'] = target.get('domain') or auth.get('domain') or default_domain(
        target.get('region') or REGION_CN)
    auth.setdefault('tokenType', 'Bearer')
    auth['lastRefreshTime'] = now_ms()
    if sealed:
        paths_to_seal = [p for p in (target.get('encryptedFields') or DEFAULT_ENCRYPTED_PATHS)
                         if p.startswith('auth.')]
        if not paths_to_seal:
            paths_to_seal = ['auth.accessToken', 'auth.refreshToken']
        doc = {'auth': auth}
        auth = _seal_at_paths(doc, key, paths_to_seal)['auth']
    return auth


def switch_to(account, others=None, relaunch=True, log=None):
    """把 WorkBuddy 桌面端切换到指定账号（只换登录态，不动聊天数据库）。

    返回 {'ok': bool, 'message': str, 'backup': str, 'uid': str, 'region': str}。
    """
    log = log or (lambda m, lv='dim': None)
    region = account.get('region') or region_of(account.get('domain'))
    uid = str(account.get('uid') or '').strip()
    if not account.get('accessToken'):
        return {'ok': False, 'message': '该账号没有 accessToken，请先重新登录或读取本机账号'}
    target_file = live_auth_file(region)
    backup_dir = os.path.join(paths.workbuddy_backups_dir(),
                              bj_now().strftime('%Y%m%d-%H%M%S-%f') + '-' + region)
    backup_file = ''
    live_raw = None
    live_sealed = False
    try:
        if os.path.isfile(target_file):
            os.makedirs(backup_dir, exist_ok=True)
            backup_file = os.path.join(backup_dir, os.path.basename(target_file))
            shutil.copy2(target_file, backup_file)
            live_raw = _read_json_file(target_file)
            live_sealed = '$wbEncrypted' in json.dumps(live_raw, ensure_ascii=False)
    except Exception as exc:
        return {'ok': False, 'message': '读取当前登录态失败：%s' % exc, 'backup': backup_file}

    key = None
    if live_raw is None:
        # 新建登录态文件：新版客户端按加密信封读取，能取到密钥就按加密格式写
        try:
            key = at_rest_key()
            live_sealed = True
        except Exception:
            live_sealed = False
    if live_sealed:
        try:
            key = key or at_rest_key()
        except Exception as exc:
            return {'ok': False, 'message': '当前登录态是加密格式，但取不到 at-rest 密钥：%s' % exc,
                    'backup': backup_file}

    # 目标账号条目（按它原本的加密字段重新封装）
    field_paths = account.get('encryptedFields') or list(DEFAULT_ENCRYPTED_PATHS)
    target_meta = copy.deepcopy(account.get('accountMeta') or {})
    target_meta.setdefault('uid', uid)
    if account.get('uin'):
        target_meta.setdefault('uin', str(account['uin']))
    if account.get('nickname'):
        target_meta.setdefault('nickname', account['nickname'])
    target_meta['lastLogin'] = True
    target_entry_plain = target_meta
    if live_sealed:
        seal_paths = field_paths or ['account.nickname']
        if not any(p.startswith('account.') for p in seal_paths):
            seal_paths = list(seal_paths) + ['account.nickname']
        doc = {'account': copy.deepcopy(target_entry_plain)}
        target_entry = _seal_at_paths(doc, key, seal_paths)['account']
    else:
        target_entry = copy.deepcopy(target_entry_plain)

    # allAccounts：保留当前实况里的其他账号，补齐本机已保存过的同区域账号
    merged = []
    seen = set()
    for entry in ((live_raw or {}).get('allAccounts') or []):
        if not isinstance(entry, dict):
            continue
        eu = str(entry.get('uid') or '')
        if not eu or eu == uid or eu in seen:
            continue
        seen.add(eu)
        merged.append(copy.deepcopy(entry))
    for other in (others or []):
        ou = str(other.get('uid') or '')
        oregion = other.get('region') or region_of(other.get('domain'))
        if not ou or ou == uid or oregion != region or ou in seen:
            continue
        seen.add(ou)
        ometa = copy.deepcopy(other.get('accountMeta') or {'uid': ou})
        if live_sealed:
            opaths = [p for p in (other.get('encryptedFields') or DEFAULT_ENCRYPTED_PATHS)
                      if p.startswith('account.')] or ['account.nickname']
            ometa = _seal_at_paths({'account': ometa}, key, opaths)['account']
        merged.append(ometa)
    merged.append(target_entry)

    out = copy.deepcopy(live_raw) if isinstance(live_raw, dict) else {}
    out['account'] = target_entry
    out['auth'] = _build_auth(account, key, live_sealed)
    out['accounts'] = [target_entry]
    out['allAccounts'] = merged

    # 先结束客户端再写登录态，避免运行中的客户端把刚写入的新账号覆盖回旧账号
    if relaunch:
        _kill_client(region, log)
    try:
        os.makedirs(os.path.dirname(target_file), exist_ok=True)
        tmp = target_file + '.trae_tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(out, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, target_file)
    except Exception as exc:
        return {'ok': False, 'message': '写入登录态失败：%s' % exc, 'backup': backup_file}

    # 回读确认 uid
    try:
        check = _read_json_file(target_file)
        got_uid = str((check.get('account') or {}).get('uid') or '')
        if got_uid != uid:
            raise WorkBuddyError('回读 uid 不一致（%s != %s）' % (got_uid, uid))
    except Exception as exc:
        if backup_file:
            try:
                shutil.copy2(backup_file, target_file)
            except Exception:
                pass
        return {'ok': False, 'message': '切换后校验失败，已回滚：%s' % exc, 'backup': backup_file}

    log('登录态已写入：%s' % target_file, 'dim')
    if relaunch:
        ok, err = _launch_client(region, log)
        if not ok:
            return {'ok': True, 'message': '登录态已切换为「%s」，但%s' % (
                account_name(account), err), 'backup': backup_file, 'uid': uid, 'region': region}
    return {
        'ok': True,
        'message': '已把 %s 客户端切换到「%s」（UID %s）%s' % (
            'WorkBuddy AI' if region == REGION_GLOBAL else 'WorkBuddy',
            account_name(account), uid,
            '，并已重启客户端' if relaunch else '，重启客户端后生效'),
        'backup': backup_file,
        'uid': uid,
        'region': region,
    }
