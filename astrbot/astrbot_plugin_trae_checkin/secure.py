"""WorkTrae 接口加密通讯（纯标准库 AES-256-GCM + 时间戳 / 随机数防重放）。

与面板 trae_api.py 的 /api/secure 协议一致：
  1. 用通讯密码派生 32 字节密钥：SHA256("worktrae-comm-v1:" + password)
  2. 把 {v, ts, nonce, method, path, body, token} 用 AES-256-GCM 加密后 base64
  3. POST 到 {api_base}/api/secure，请求体 {"v": 1, "pkg": "..."}
  4. 响应同样是 {"ok": true, "pkg": "..."}，解密后得到 {status, data}
"""

import base64
import hashlib
import hmac
import json
import os
import struct
import time

AAD = b'worktrae-secure-v1'

_SBOX = bytes((
    0x63, 0x7c, 0x77, 0x7b, 0xf2, 0x6b, 0x6f, 0xc5, 0x30, 0x01, 0x67, 0x2b, 0xfe, 0xd7, 0xab, 0x76,
    0xca, 0x82, 0xc9, 0x7d, 0xfa, 0x59, 0x47, 0xf0, 0xad, 0xd4, 0xa2, 0xaf, 0x9c, 0xa4, 0x72, 0xc0,
    0xb7, 0xfd, 0x93, 0x26, 0x36, 0x3f, 0xf7, 0xcc, 0x34, 0xa5, 0xe5, 0xf1, 0x71, 0xd8, 0x31, 0x15,
    0x04, 0xc7, 0x23, 0xc3, 0x18, 0x96, 0x05, 0x9a, 0x07, 0x12, 0x80, 0xe2, 0xeb, 0x27, 0xb2, 0x75,
    0x09, 0x83, 0x2c, 0x1a, 0x1b, 0x6e, 0x5a, 0xa0, 0x52, 0x3b, 0xd6, 0xb3, 0x29, 0xe3, 0x2f, 0x84,
    0x53, 0xd1, 0x00, 0xed, 0x20, 0xfc, 0xb1, 0x5b, 0x6a, 0xcb, 0xbe, 0x39, 0x4a, 0x4c, 0x58, 0xcf,
    0xd0, 0xef, 0xaa, 0xfb, 0x43, 0x4d, 0x33, 0x85, 0x45, 0xf9, 0x02, 0x7f, 0x50, 0x3c, 0x9f, 0xa8,
    0x51, 0xa3, 0x40, 0x8f, 0x92, 0x9d, 0x38, 0xf5, 0xbc, 0xb6, 0xda, 0x21, 0x10, 0xff, 0xf3, 0xd2,
    0xcd, 0x0c, 0x13, 0xec, 0x5f, 0x97, 0x44, 0x17, 0xc4, 0xa7, 0x7e, 0x3d, 0x64, 0x5d, 0x19, 0x73,
    0x60, 0x81, 0x4f, 0xdc, 0x22, 0x2a, 0x90, 0x88, 0x46, 0xee, 0xb8, 0x14, 0xde, 0x5e, 0x0b, 0xdb,
    0xe0, 0x32, 0x3a, 0x0a, 0x49, 0x06, 0x24, 0x5c, 0xc2, 0xd3, 0xac, 0x62, 0x91, 0x95, 0xe4, 0x79,
    0xe7, 0xc8, 0x37, 0x6d, 0x8d, 0xd5, 0x4e, 0xa9, 0x6c, 0x56, 0xf4, 0xea, 0x65, 0x7a, 0xae, 0x08,
    0xba, 0x78, 0x25, 0x2e, 0x1c, 0xa6, 0xb4, 0xc6, 0xe8, 0xdd, 0x74, 0x1f, 0x4b, 0xbd, 0x8b, 0x8a,
    0x70, 0x3e, 0xb5, 0x66, 0x48, 0x03, 0xf6, 0x0e, 0x61, 0x35, 0x57, 0xb9, 0x86, 0xc1, 0x1d, 0x9e,
    0xe1, 0xf8, 0x98, 0x11, 0x69, 0xd9, 0x8e, 0x94, 0x9b, 0x1e, 0x87, 0xe9, 0xce, 0x55, 0x28, 0xdf,
    0x8c, 0xa1, 0x89, 0x0d, 0xbf, 0xe6, 0x42, 0x68, 0x41, 0x99, 0x2d, 0x0f, 0xb0, 0x54, 0xbb, 0x16,
))
_RCON = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36)
_R = 0xE1000000000000000000000000000000


def _xtime(a):
    a <<= 1
    return (a ^ 0x11b) if a & 0x100 else a


_MUL2 = bytes(_xtime(i) & 0xff for i in range(256))
_MUL3 = bytes((_xtime(i) ^ i) & 0xff for i in range(256))


class AES256:
    def __init__(self, key):
        if len(key) != 32:
            raise ValueError('AES-256 needs a 32-byte key')
        w = [list(key[4 * i:4 * i + 4]) for i in range(8)]
        for i in range(8, 60):
            temp = list(w[i - 1])
            if i % 8 == 0:
                temp = temp[1:] + temp[:1]
                temp = [_SBOX[b] for b in temp]
                temp[0] ^= _RCON[i // 8 - 1]
            elif i % 8 == 4:
                temp = [_SBOX[b] for b in temp]
            prev = w[i - 8]
            w.append([prev[j] ^ temp[j] for j in range(4)])
        self.rk = [w[r * 4:(r + 1) * 4] for r in range(15)]

    def encrypt_block(self, block):
        cols = [list(block[4 * c:4 * c + 4]) for c in range(4)]
        for c in range(4):
            for r in range(4):
                cols[c][r] ^= self.rk[0][c][r]
        sbox = _SBOX
        m2, m3 = _MUL2, _MUL3
        for rnd in range(1, 14):
            shifted = [[sbox[cols[(c + r) % 4][r]] for r in range(4)] for c in range(4)]
            for c in range(4):
                a0, a1, a2, a3 = shifted[c]
                key = self.rk[rnd][c]
                cols[c] = [
                    m2[a0] ^ m3[a1] ^ a2 ^ a3 ^ key[0],
                    a0 ^ m2[a1] ^ m3[a2] ^ a3 ^ key[1],
                    a0 ^ a1 ^ m2[a2] ^ m3[a3] ^ key[2],
                    m3[a0] ^ a1 ^ a2 ^ m2[a3] ^ key[3],
                ]
        shifted = [[sbox[cols[(c + r) % 4][r]] for r in range(4)] for c in range(4)]
        out = bytearray(16)
        for c in range(4):
            key = self.rk[14][c]
            for r in range(4):
                out[4 * c + r] = shifted[c][r] ^ key[r]
        return bytes(out)


def _gf_mul(x, y):
    z = 0
    v = y
    for i in range(128):
        if (x >> (127 - i)) & 1:
            z ^= v
        if v & 1:
            v = (v >> 1) ^ _R
        else:
            v >>= 1
    return z


def _ghash(h_int, aad, ciphertext):
    x = 0

    def feed(data):
        nonlocal x
        for i in range(0, len(data), 16):
            block = data[i:i + 16]
            if len(block) < 16:
                block = block + b'\x00' * (16 - len(block))
            x = _gf_mul(x ^ int.from_bytes(block, 'big'), h_int)

    feed(aad)
    feed(ciphertext)
    tail = struct.pack('>QQ', len(aad) * 8, len(ciphertext) * 8)
    x = _gf_mul(x ^ int.from_bytes(tail, 'big'), h_int)
    return x.to_bytes(16, 'big')


class AESGCM:
    def __init__(self, key):
        self._aes = AES256(key)
        self._h = int.from_bytes(self._aes.encrypt_block(b'\x00' * 16), 'big')

    def _crypt(self, nonce, data, first_counter=2):
        prefix = nonce[:12]
        counter = first_counter
        out = bytearray()
        for i in range(0, len(data), 16):
            stream = self._aes.encrypt_block(prefix + (counter & 0xffffffff).to_bytes(4, 'big'))
            chunk = data[i:i + 16]
            out.extend(bytes(a ^ b for a, b in zip(chunk, stream)))
            counter = (counter + 1) & 0xffffffff
        return bytes(out)

    def encrypt(self, nonce, plaintext, aad=b''):
        if len(nonce) != 12:
            raise ValueError('GCM nonce must be 12 bytes')
        ciphertext = self._crypt(nonce, plaintext)
        tag = bytes(a ^ b for a, b in zip(
            _ghash(self._h, aad, ciphertext),
            self._aes.encrypt_block(nonce + b'\x00\x00\x00\x01')))
        return ciphertext, tag

    def decrypt(self, nonce, ciphertext, tag, aad=b''):
        if len(nonce) != 12:
            raise ValueError('GCM nonce must be 12 bytes')
        expect = bytes(a ^ b for a, b in zip(
            _ghash(self._h, aad, ciphertext),
            self._aes.encrypt_block(nonce + b'\x00\x00\x00\x01')))
        if not hmac.compare_digest(expect, tag):
            raise ValueError('AES-GCM authentication failed')
        return self._crypt(nonce, ciphertext)


def comm_key(password):
    return hashlib.sha256(('worktrae-comm-v1:' + str(password)).encode('utf-8')).digest()


def seal(password, obj):
    nonce = os.urandom(12)
    plain = json.dumps(obj, ensure_ascii=False).encode('utf-8')
    cipher, tag = AESGCM(comm_key(password)).encrypt(nonce, plain, AAD)
    return base64.b64encode(nonce + cipher + tag).decode('ascii')


def unseal(password, blob):
    raw = base64.b64decode(str(blob or '').encode('ascii'), validate=True)
    if len(raw) < 12 + 16:
        raise ValueError('payload too short')
    nonce, cipher, tag = raw[:12], raw[12:-16], raw[-16:]
    plain = AESGCM(comm_key(password)).decrypt(nonce, cipher, tag, AAD)
    return json.loads(plain.decode('utf-8'))


def make_envelope(password, method, path, body=None, token=''):
    """构造加密请求体：{"v": 1, "pkg": "..."}。"""
    payload = {
        'v': 1,
        'ts': int(time.time()),
        'nonce': os.urandom(16).hex(),
        'method': str(method or 'GET').upper(),
        'path': str(path or '/'),
        'body': body if isinstance(body, dict) else {},
        'token': str(token or ''),
    }
    return {'v': 1, 'pkg': seal(password, payload)}


def open_envelope(password, outer):
    """解密响应，返回 {status, data}。"""
    if not isinstance(outer, dict):
        raise ValueError('bad response')
    inner = unseal(password, outer.get('pkg'))
    if not isinstance(inner, dict):
        raise ValueError('bad response payload')
    return inner
