"""面板的本地 HTTP 接口，给 AstrBot 之类的机器人用，只依赖标准库。

支持两种通讯方式：
  • 明文模式：X-Trae-Token / X-WorkTrae-Token 令牌，或未设令牌时仅本机访问
  • 加密模式：在面板设置「通讯密码」后，只接受 /api/secure 的 AES-256-GCM 加密请求，
    请求内含时间戳与一次性随机数（防重放）；明文接口一律拒绝
"""

import base64
import copy
import hashlib
import hmac
import json
import os
import threading
import time
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

API_VERSION = '1.2'
DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 8791

SECURE_PATH = '/api/secure'
SECURE_AAD = b'worktrae-secure-v1'
SECURE_MAX_SKEW = 300          # 请求时间戳允许的偏差（秒）
SECURE_REPLAY_TTL = 600        # 随机数去重缓存时长（秒）
SECURE_FAIL_LIMIT = 8          # 同一 IP 连续解密失败上限
SECURE_FAIL_WINDOW = 600       # 失败统计窗口（秒）
SECURE_MAX_BODY = 64 * 1024    # 加密请求体上限（防大包消耗纯 Python AES 解密）
PLAIN_FAIL_LIMIT = 20          # 同一 IP 明文令牌校验失败上限
PLAIN_FAIL_WINDOW = 600        # 明文失败统计窗口（秒）

BJ_TZ = timezone(timedelta(hours=8))


def _now_iso():
    return datetime.now(BJ_TZ).isoformat(timespec='seconds')


# ══════════════════════════════════════════════════════════════
# 加密通讯（与 AstrBot 插件 secure.py 保持一致）
# ══════════════════════════════════════════════════════════════
def comm_key(password):
    """由通讯密码派生 32 字节 AES-256 密钥。"""
    return hashlib.sha256(('worktrae-comm-v1:' + str(password)).encode('utf-8')).digest()


def seal_payload(password, obj):
    """把 JSON 对象用 AES-256-GCM 加密，返回 base64(nonce + ciphertext + tag)。"""
    import wb_crypto
    nonce = os.urandom(12)
    plain = json.dumps(obj, ensure_ascii=False).encode('utf-8')
    cipher, tag = wb_crypto.AESGCM(comm_key(password)).encrypt(nonce, plain, SECURE_AAD)
    return base64.b64encode(nonce + cipher + tag).decode('ascii')


def open_payload(password, blob):
    """解密 seal_payload 生成的密文并解析回 JSON 对象。"""
    import wb_crypto
    raw = base64.b64decode(str(blob or '').encode('ascii'), validate=True)
    if len(raw) < 12 + 16:
        raise ValueError('payload too short')
    nonce, cipher, tag = raw[:12], raw[12:-16], raw[-16:]
    plain = wb_crypto.AESGCM(comm_key(password)).decrypt(nonce, cipher, tag, SECURE_AAD)
    return json.loads(plain.decode('utf-8'))


# ══════════════════════════════════════════════════════════════
# 事件流
# ══════════════════════════════════════════════════════════════
class EventLog:
    """按自增 id 追加事件，外部带游标增量取；内存留最近 keep 条，落盘 JSONL。"""

    def __init__(self, path, keep=500, max_bytes=2 * 1024 * 1024):
        self.path = path
        self.keep = keep
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._items = []
        self._seq = 0
        self._load()

    def _load(self):
        try:
            with open(self.path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        item = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(item, dict):
                        continue
                    self._items.append(item)
                    self._seq = max(self._seq, int(item.get('id') or 0))
        except FileNotFoundError:
            pass
        except Exception:
            self._items = []
        if len(self._items) > self.keep:
            self._items = self._items[-self.keep:]

    def add(self, kind, data=None):
        with self._lock:
            self._seq += 1
            item = {'id': self._seq, 'ts': _now_iso(), 'kind': kind, 'data': data or {}}
            self._items.append(item)
            if len(self._items) > self.keep:
                self._items = self._items[-self.keep:]
            self._write(item)
            return item

    def _write(self, item):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, 'a', encoding='utf-8') as f:
                f.write(json.dumps(item, ensure_ascii=False) + '\n')
            if os.path.getsize(self.path) > self.max_bytes:
                self._compact()
        except Exception:
            pass

    def _compact(self):
        tmp = self.path + '.tmp'
        try:
            with open(tmp, 'w', encoding='utf-8') as f:
                for item in self._items:
                    f.write(json.dumps(item, ensure_ascii=False) + '\n')
            os.replace(tmp, self.path)
        except Exception:
            pass

    def since(self, cursor=0, limit=50):
        with self._lock:
            return [copy.deepcopy(i) for i in self._items if int(i.get('id') or 0) > cursor][:limit]

    def cursor(self):
        with self._lock:
            return self._seq


# ══════════════════════════════════════════════════════════════
# HTTP 服务
# ══════════════════════════════════════════════════════════════
class TraeApiServer:
    """HTTP 服务跑在后台线程，backend 提供 status/accounts/trigger/schedule/set_schedule/logs。"""

    def __init__(self, backend, host=DEFAULT_HOST, port=DEFAULT_PORT, token='', events=None,
                 password=''):
        self.backend = backend
        self.host = host
        self.port = int(port)
        self.token = str(token or '')
        self.password = str(password or '')
        self.events = events
        self.httpd = None
        self._thread = None
        self._secure_lock = threading.Lock()
        self._secure_nonces = {}
        self._secure_fails = {}
        self._plain_fails = {}

    def start(self):
        if self.httpd is not None:
            return True
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'
            server_version = 'TraeApi/' + API_VERSION

            def log_message(self, fmt, *args):      # 静默：日志已经在面板里
                pass

            def do_GET(self):
                self._dispatch('GET')

            def do_POST(self):
                self._dispatch('POST')

            def _dispatch(self, method):
                try:
                    parsed = urlparse(self.path)
                    path = parsed.path.rstrip('/') or '/'
                    if path == SECURE_PATH:
                        self._handle_secure(method)
                        return
                    if server.password:
                        self._json(403, {'ok': False, 'error': 'encrypted communication required',
                                         'hint': '面板已开启通讯密码，请使用 /api/secure 加密通讯'})
                        return
                    query = parse_qs(parsed.query)
                    if not server._authorized(self, query):
                        ip = self.client_address[0] if self.client_address else ''
                        if server._plain_blocked(ip):
                            self._json(429, {'ok': False, 'error': 'too many failed attempts'})
                        else:
                            server._plain_fail(ip)
                            self._json(403, {'ok': False, 'error': 'forbidden'})
                        return
                    body = self._read_body() if method == 'POST' else {}
                    status, payload = server.route(method, path, query, body)
                    self._json(status, payload)
                except Exception as e:                  # noqa: BLE001
                    self._json(500, {'ok': False, 'error': str(e)})

            def _handle_secure(self, method):
                if method != 'POST':
                    self._json(405, {'ok': False, 'error': 'method not allowed'})
                    return
                ip = self.client_address[0] if self.client_address else ''
                if server._secure_blocked(ip):
                    self._json(429, {'ok': False, 'error': 'too many failed attempts'})
                    return
                length = int(self.headers.get('Content-Length') or 0)
                if length <= 0 or length > SECURE_MAX_BODY:
                    self._json(400, {'ok': False, 'error': 'bad request'})
                    return
                raw = self.rfile.read(length)
                try:
                    outer = json.loads(raw.decode('utf-8'))
                    if not isinstance(outer, dict):
                        raise ValueError('bad envelope')
                    env = open_payload(server.password, outer.get('pkg'))
                    if not isinstance(env, dict):
                        raise ValueError('bad payload')
                    ts = int(env.get('ts') or 0)
                    if abs(int(time.time()) - ts) > SECURE_MAX_SKEW:
                        raise ValueError('timestamp expired')
                    nonce = str(env.get('nonce') or '')
                    if not 8 <= len(nonce) <= 128:
                        raise ValueError('bad nonce')
                    if not server._secure_accept_nonce(nonce):
                        raise ValueError('replayed request')
                    if server.token:
                        sent = str(env.get('token') or '')
                        if not hmac.compare_digest(sent, server.token):
                            server._secure_fail(ip)
                            sealed = seal_payload(server.password, {'status': 403, 'data': {
                                'ok': False, 'error': 'forbidden',
                                'message': '接口令牌不一致'}})
                            self._json(200, {'ok': True, 'pkg': sealed})
                            return
                    inner_method = str(env.get('method') or 'GET').upper()
                    if inner_method not in ('GET', 'POST'):
                        raise ValueError('bad method')
                    target = urlparse(str(env.get('path') or '/'))
                    query = parse_qs(target.query)
                    body = env.get('body') if isinstance(env.get('body'), dict) else {}
                    status, payload = server.route(inner_method, target.path, query, body)
                    sealed = seal_payload(server.password, {'status': status, 'data': payload})
                    self._json(200, {'ok': True, 'pkg': sealed})
                except Exception:                       # noqa: BLE001
                    server._secure_fail(ip)
                    self._json(403, {'ok': False, 'error': 'secure decode failed'})

            def _read_body(self):
                length = int(self.headers.get('Content-Length') or 0)
                if length <= 0:
                    return {}
                raw = self.rfile.read(length)
                try:
                    data = json.loads(raw.decode('utf-8'))
                    return data if isinstance(data, dict) else {}
                except Exception:
                    return {}

            def _json(self, status, payload):
                data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(data)

        try:
            self.httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        except OSError:
            self.httpd = None
            return False
        self.httpd.daemon_threads = True
        self._thread = threading.Thread(target=self.httpd.serve_forever,
                                        kwargs={'poll_interval': 0.4}, daemon=True)
        self._thread.start()
        return True

    def stop(self):
        if self.httpd is None:
            return
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        except Exception:
            pass
        self.httpd = None

    def _authorized(self, handler, query):
        if self.token:
            sent = (handler.headers.get('X-WorkTrae-Token') or '').strip()
            if not sent:
                sent = (handler.headers.get('X-Trae-Token') or '').strip()
            if not sent:
                sent = (query.get('token') or [''])[0].strip()
            return hmac.compare_digest(sent, self.token)
        # 没设 token 时只允许本机访问
        peer = handler.client_address[0] if handler.client_address else ''
        return peer in ('127.0.0.1', '::1', 'localhost')

    # ---------- 加密通讯防护 ----------
    def _plain_blocked(self, ip):
        now = time.time()
        with self._secure_lock:
            fails = [t for t in self._plain_fails.get(ip, [])
                     if now - t <= PLAIN_FAIL_WINDOW]
            self._plain_fails[ip] = fails
            return len(fails) >= PLAIN_FAIL_LIMIT

    def _plain_fail(self, ip):
        now = time.time()
        with self._secure_lock:
            fails = [t for t in self._plain_fails.get(ip, [])
                     if now - t <= PLAIN_FAIL_WINDOW]
            fails.append(now)
            self._plain_fails[ip] = fails
            if len(self._plain_fails) > 200:
                for key in list(self._plain_fails.keys()):
                    kept = [t for t in self._plain_fails[key]
                            if now - t <= PLAIN_FAIL_WINDOW]
                    if kept:
                        self._plain_fails[key] = kept
                    else:
                        self._plain_fails.pop(key, None)

    def _secure_blocked(self, ip):
        now = time.time()
        with self._secure_lock:
            fails = [t for t in self._secure_fails.get(ip, [])
                     if now - t <= SECURE_FAIL_WINDOW]
            self._secure_fails[ip] = fails
            return len(fails) >= SECURE_FAIL_LIMIT

    def _secure_fail(self, ip):
        now = time.time()
        with self._secure_lock:
            fails = [t for t in self._secure_fails.get(ip, [])
                     if now - t <= SECURE_FAIL_WINDOW]
            fails.append(now)
            self._secure_fails[ip] = fails
            if len(self._secure_fails) > 200:
                for key in list(self._secure_fails.keys()):
                    kept = [t for t in self._secure_fails[key]
                            if now - t <= SECURE_FAIL_WINDOW]
                    if kept:
                        self._secure_fails[key] = kept
                    else:
                        self._secure_fails.pop(key, None)

    def _secure_accept_nonce(self, nonce):
        now = time.time()
        with self._secure_lock:
            if len(self._secure_nonces) > 5000:
                self._secure_nonces = {k: v for k, v in self._secure_nonces.items()
                                       if now - v <= SECURE_REPLAY_TTL}
            if nonce in self._secure_nonces:
                return False
            self._secure_nonces[nonce] = now
            return True

    # ---------- 路由 ----------
    def route(self, method, path, query, body):
        path = path.rstrip('/') or '/'
        if path == '/api/ping':
            return 200, {'ok': True, 'api': API_VERSION, 'time': _now_iso()}

        if path == '/api/status' and method == 'GET':
            return 200, self.backend.status()

        if path == '/api/accounts' and method == 'GET':
            vendor = str((query.get('vendor') or [''])[0] or '').strip() or None
            fresh = str((query.get('fresh') or [''])[0] or '').strip().lower() in (
                '1', 'true', 'yes', 'on')
            try:
                accounts = self.backend.accounts(vendor, fresh=fresh)
            except TypeError:
                try:
                    accounts = self.backend.accounts(vendor)
                except TypeError:
                    accounts = self.backend.accounts()
            return 200, {'ok': True, 'vendor': vendor, 'fresh': fresh,
                         'accounts': accounts}

        if path == '/api/schedule':
            if method == 'GET':
                return 200, {'ok': True, **self.backend.schedule()}
            text = str(body.get('time') or '').strip()
            result = self.backend.set_schedule(text)
            return (200 if result.get('ok') else 400), result

        if path == '/api/checkin' and method == 'POST':
            reason = str(body.get('reason') or '外部触发')[:60]
            vendor = str(body.get('vendor') or '').strip() or None
            try:
                return 200, self.backend.trigger(reason, vendor)
            except TypeError:
                return 200, self.backend.trigger(reason)

        if path == '/api/events' and method == 'GET':
            if self.events is None:
                return 200, {'ok': True, 'events': [], 'cursor': 0}
            cursor = _to_int((query.get('since') or [0])[0])
            limit = min(200, max(1, _to_int((query.get('limit') or [50])[0], 50)))
            return 200, {'ok': True, 'events': self.events.since(cursor, limit),
                         'cursor': self.events.cursor()}

        if path == '/api/logs' and method == 'GET':
            limit = min(500, max(1, _to_int((query.get('limit') or [50])[0], 50)))
            return 200, {'ok': True, 'lines': self.backend.logs(limit)}

        return 404, {'ok': False, 'error': 'not found'}


def _to_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
