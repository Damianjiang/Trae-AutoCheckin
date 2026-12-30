# -*- coding: utf-8 -*-
"""敏感数据静态加密（零第三方依赖）。

- Windows：使用系统 DPAPI（CryptProtectData，绑定当前 Windows 用户），
  配置文件/缓存离开本机或换用户后无法解密，避免 token、私钥、WebUI 数据明文落盘。
- 其它系统：使用 AES-256-GCM + 本地随机密钥文件（data/.local_secret.key，权限 0600）。
- 旧版明文配置/缓存可直接读取，下次保存时自动转为密文；密文带 `dpapi:v1:` / `aes:v1:` 前缀。
"""
import base64
import copy
import ctypes
import json
import os
import secrets

PREFIX_DPAPI = 'dpapi:v1:'
PREFIX_AES = 'aes:v1:'
ENC_MARK = '$worktrae_encrypted'

# 配置文件里需要加密的字段名（递归匹配，不区分所在层级）
SECRET_KEYS = frozenset({
    'refreshToken', 'accessToken',
    'deviceKeyPem', 'devicePubPem', 'machineId',
    'keyPem', 'pubPem', 'privateKeyPem', 'publicKeyPem',
    'private_key', 'public_key', 'scalar',
    'qywxToken', 'plusplusToken', 'token', 'password',
})


def is_protected(value):
    return isinstance(value, str) and value.startswith((PREFIX_DPAPI, PREFIX_AES))


def _dpapi(raw, protect):
    if os.name != 'nt':
        return None
    try:
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [('cbData', wintypes.DWORD),
                        ('pbData', ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR, ctypes.c_void_p,
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(DATA_BLOB)]
        crypt32.CryptProtectData.restype = wintypes.BOOL
        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(DATA_BLOB)]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p

        in_buf = ctypes.create_string_buffer(raw, max(1, len(raw)))
        blob_in = DATA_BLOB(len(raw), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = DATA_BLOB()
        if protect:
            ok = crypt32.CryptProtectData(
                ctypes.byref(blob_in), 'WorkTrae', None, None, None, 0x01,
                ctypes.byref(blob_out))
        else:
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(blob_in), None, None, None, None, 0x01,
                ctypes.byref(blob_out))
        if not ok:
            return None
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)
    except Exception:
        return None


def _local_key_file():
    try:
        import paths
        base = paths.DATA_DIR
    except Exception:
        base = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
    return os.path.join(base, '.local_secret.key')


def _local_key():
    path = _local_key_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, 'rb') as fh:
            data = fh.read()
        if len(data) == 32:
            return data
    except OSError:
        pass
    key = secrets.token_bytes(32)
    tmp = path + '.tmp'
    with open(tmp, 'wb') as fh:
        fh.write(key)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return key


def _aes_protect(raw):
    try:
        from wb_crypto import AESGCM
        nonce = secrets.token_bytes(12)
        ciphertext, tag = AESGCM(_local_key()).encrypt(nonce, raw)
        return base64.b64encode(nonce + tag + ciphertext).decode('ascii')
    except Exception:
        return None


def _aes_unprotect(token):
    from wb_crypto import AESGCM
    raw = base64.b64decode(token)
    nonce, tag, ciphertext = raw[:12], raw[12:28], raw[28:]
    return AESGCM(_local_key()).decrypt(nonce, ciphertext, tag)


def protect_text(text):
    if not isinstance(text, str) or not text:
        return text
    if is_protected(text):
        return text
    raw = text.encode('utf-8')
    if os.name == 'nt':
        enc = _dpapi(raw, True)
        if enc is not None:
            return PREFIX_DPAPI + base64.b64encode(enc).decode('ascii')
    enc = _aes_protect(raw)
    if enc:
        return PREFIX_AES + enc
    raise RuntimeError('无法加密敏感数据（DPAPI/AES 均不可用）')


def unprotect_text(value):
    if not isinstance(value, str) or not value:
        return value
    if value.startswith(PREFIX_DPAPI):
        try:
            raw = _dpapi(base64.b64decode(value[len(PREFIX_DPAPI):]), False)
            return raw.decode('utf-8') if raw is not None else ''
        except Exception:
            return ''
    if value.startswith(PREFIX_AES):
        try:
            return _aes_unprotect(value[len(PREFIX_AES):]).decode('utf-8')
        except Exception:
            return ''
    return value


def _walk(value, fn):
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in SECRET_KEYS and isinstance(item, str) and item:
                out[key] = fn(item)
            else:
                out[key] = _walk(item, fn)
        return out
    if isinstance(value, list):
        return [_walk(item, fn) for item in value]
    return value


def protect_obj(obj):
    return _walk(copy.deepcopy(obj), protect_text)


def unprotect_obj(obj):
    return _walk(copy.deepcopy(obj), unprotect_text)


def _atomic_write(path, payload_text):
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        fh.write(payload_text)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def load_config_file(path, default=None):
    """读取账号配置：旧明文可直接读，敏感字段带加密前缀会自动解密。"""
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            raw = json.load(fh)
    except Exception:
        return copy.deepcopy(default) if default is not None else {}
    if isinstance(raw, dict) and isinstance(raw.get(ENC_MARK), str):
        raw = _load_wrapper(raw, default)
    if not isinstance(raw, dict):
        return copy.deepcopy(default) if default is not None else {}
    return unprotect_obj(raw)


def save_config_file(path, cfg):
    """保存账号配置：敏感字段加密后再落盘；加密失败会抛异常（绝不退回明文）。"""
    secured = protect_obj(cfg)
    _atomic_write(path, json.dumps(secured, ensure_ascii=False, indent=2))


def _load_wrapper(raw, default=None):
    text = unprotect_text(raw.get(ENC_MARK) or '')
    if not text:
        return copy.deepcopy(default) if default is not None else {}
    try:
        return json.loads(text)
    except Exception:
        return copy.deepcopy(default) if default is not None else {}


def load_encrypted_json(path, default=None):
    """读取整体加密的 JSON 文件；兼容旧明文 JSON。"""
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            raw = json.load(fh)
    except Exception:
        return copy.deepcopy(default) if default is not None else {}
    if isinstance(raw, dict) and isinstance(raw.get(ENC_MARK), str):
        raw = _load_wrapper(raw, default)
    if isinstance(raw, dict):
        return raw
    return copy.deepcopy(default) if default is not None else {}


def save_encrypted_json(path, obj):
    """把整个 JSON 对象加密后写入单个文件（WebUI 用户库、token 缓存等）。"""
    text = json.dumps(obj, ensure_ascii=False, separators=(',', ':'))
    token = protect_text(text)
    if not is_protected(token):
        raise RuntimeError('无法加密数据')
    _atomic_write(path, json.dumps({ENC_MARK: token}, ensure_ascii=True))
