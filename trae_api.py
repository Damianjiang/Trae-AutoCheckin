"""面板的本地 HTTP 接口，给 AstrBot 之类的机器人用，只依赖标准库。"""

import copy
import json
import os
import threading
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

API_VERSION = '1.1'
DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 8791

BJ_TZ = timezone(timedelta(hours=8))


def _now_iso():
    return datetime.now(BJ_TZ).isoformat(timespec='seconds')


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

    def __init__(self, backend, host=DEFAULT_HOST, port=DEFAULT_PORT, token='', events=None):
        self.backend = backend
        self.host = host
        self.port = int(port)
        self.token = str(token or '')
        self.events = events
        self.httpd = None
        self._thread = None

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
                    query = parse_qs(parsed.query)
                    if not server._authorized(self, query):
                        self._json(403, {'ok': False, 'error': 'forbidden'})
                        return
                    body = self._read_body() if method == 'POST' else {}
                    status, payload = server.route(method, parsed.path, query, body)
                    self._json(status, payload)
                except Exception as e:                  # noqa: BLE001
                    self._json(500, {'ok': False, 'error': str(e)})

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
            sent = (handler.headers.get('X-Trae-Token') or '').strip()
            if not sent:
                sent = (query.get('token') or [''])[0].strip()
            return sent == self.token
        # 没设 token 时只允许本机访问
        peer = handler.client_address[0] if handler.client_address else ''
        return peer in ('127.0.0.1', '::1', 'localhost')

    # ---------- 路由 ----------
    def route(self, method, path, query, body):
        path = path.rstrip('/') or '/'
        if path == '/api/ping':
            return 200, {'ok': True, 'api': API_VERSION, 'time': _now_iso()}

        if path == '/api/status' and method == 'GET':
            return 200, self.backend.status()

        if path == '/api/accounts' and method == 'GET':
            vendor = str((query.get('vendor') or [''])[0] or '').strip() or None
            try:
                accounts = self.backend.accounts(vendor)
            except TypeError:
                accounts = self.backend.accounts()
            return 200, {'ok': True, 'vendor': vendor, 'accounts': accounts}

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
