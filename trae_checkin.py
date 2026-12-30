#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Trae AutoCheckin · Trae 每日自动签到（抗 9074 限流版）
────────────────────────────────────────────────────────────
一个零依赖的 Trae 积分签到脚本：缓存 token、自动续期、多账号轮签、
当日去重、限流熔断，签到结果推送到企业微信 / PushPlus。

✨ 特性
  • 零依赖     仅用 Python 标准库，无需 pip 安装（解密桌面端凭据时才需 cryptography）
  • Token 缓存 复用未过期的 accessToken，失效才用 refreshToken 续期
  • 链式续期   refreshToken 会轮换，脚本自动回写最新值，长期不失效
  • 多账号     TRAE_ACCOUNTS(JSON) / TRAE_REFRESH_TOKEN[_N] / 桌面端凭据 三种配法均可
  • 自动解密   直接读 Trae 客户端 storage.json，免抓包免手抄 token
  • 稳定设备   优先使用客户端真实注册的设备号（storage.json 键名里的 Aha 号），跨运行不漂移
  • 一轮全签   默认每轮把所有未签账号全签掉，9074 时在真实设备号之间切换
  • 抗 9074    请求体带 req_source + 设备头，且 x-device-id 必须是客户端真实注册过的号
  • 失败让路   本轮没签成的交给下一轮 cron 补签，不硬轰、不拖其它账号下水
  • 积分余额   签到后用 entitlement 接口查真实余额，推送里直接给数字
  • 微信推送   企业微信群机器人 / PushPlus，多账号结果一目了然

🛡 抗 9074 限流要点
  • 强制直连，不走系统代理 / Clash —— 多账号共用一个出口 IP 最容易触发限流
  • 只发一个小写 x-device-id —— 同时发大小写两个头会被风控判为异常客户端
  • 每账号每轮只发 1 次 claim —— 9074 是按时间窗口排队，当场连发反而延长惩罚窗口
  • 不再连坐：某个账号 9074 只给自己记冷却，其余账号继续签
    （想恢复旧行为一个被限就全体收工，设 TRAE_CIRCUIT=1）
  • 当日状态文件 .trae_checkin_state.json —— 已签成功的账号后续运行零请求
  • HTTP 429/5xx 与 code=9074 同等对待；账号间真发过 claim 才错峰 12~25s
  • 续期带设备证明（纯标准库 ECDSA P-256 签名）：新版 ExchangeToken 缺了会报 20405
  • 9074 绝大多数是「设备号不对」——实测同账号同时刻对照：生成的号 → 9074，
    客户端真实注册号 → 通过设备检查；所以脚本只使用真实号，不再生成假号兜底
  • 换号只在真实号之间切换，换不了就按账号记冷却（早窗 12 分钟 / 平时 55 分钟），冷却内零请求
  • 早窗(TRAE_PEAK_HOURS，默认 0 点)自动一轮全签，其余时段每小时轮 1 个
  • cron 建议 00:23 起跑（避开 00:00~00:10 整点高峰），启动后再随机抖 0~20s
  • 实测 00:00~00:10 是全天最高峰（整点所有人一起签），cron 别用 0 分；
    本脚本启动后再随机抖 0~20s，避免同一定时任务的多个部署互相撞车
  • 设备号优先用客户端真实号（storage.json 的 iCubeAuthInfo://icube-dc 键），拿不到才生成

📦 环境变量
  TRAE_ACCOUNTS            多账号 JSON 数组（推荐），字段见下
  TRAE_REFRESH_TOKEN       第 1 个账号的 refreshToken（兼容旧部署，accessToken 自动换取）
  TRAE_REFRESH_TOKEN_2~_9  第 2~9 个账号的 refreshToken（可选）
  TRAE_ACCESS_TOKEN        单账号 accessToken（可选）
  TRAE_ICUBE_AUTH          桌面端加密凭据串（可选，自动解密）
  TRAE_STORAGE_PATH        storage.json 路径（可选，自动读取并解密）
  TRAE_DEVICE_ID[_N]       设备号（可选；优先用客户端真实设备号，本机读不到时才用这个值）
  TRAE_BATCH               每轮签几个账号（可选，默认 all 一轮全签；设 1 按小时轮换）
  TRAE_JITTER              启动随机抖动（可选，默认关；设 1 开启 0~20s 等待）
  TRAE_GAP_SEC             账号之间的间隔秒数（可选，默认 1）
  TRAE_COOLDOWN_MIN        平时 9074 冷却分钟数（可选，默认 55）
  TRAE_PEAK_HOURS          早窗小时（可选，默认 0；支持 0 / 0,23 / 0-1）
  TRAE_PEAK_COOLDOWN_MIN   早窗内冷却分钟数（可选，默认 12）
  TRAE_CIRCUIT             设 1 恢复旧熔断：一个账号 9074 就全体收工（默认关）
  TRAE_ROTATE              9074 后在真实设备号之间切换（可选，默认开；设 0 关闭）
  TRAE_VERIFY_CLAIM        领取后同设备号回查确认（可选，默认开；设 0 关闭）
  TRAE_DEVICE_BRAND        设备品牌请求头（可选，默认不发，对应桌面端 device_model）
  TRAE_DEVICE_KEY_PEM      设备 ECDSA 私钥（新版续期必需，--export-keys 导出）
  TRAE_DEVICE_PUB_PEM      设备 ECDSA 公钥（新版续期必需，同上）
  TRAE_MACHINE_ID          设备 machineId（建议和上面一起填）
  TRAE_UID[_N]             账号标识（可选，仅用于日志）
  TRAE_ONLY                只跑指定账号：序号 / uid / 名字（可选）
  CLAIM_TRIES              单轮 claim 重试次数（可选，默认 1，调大反而更容易被限）
  TRAE_TOKEN_CACHE         token 缓存文件路径（可选，默认 /ql/data/config/ 或脚本同目录）
  TRAE_ACCOUNT_DIR         账号 JSON 所在目录（可选，用于回写轮换后的 refreshToken）
  QYWX_TOKEN               企业微信群机器人 Webhook key（可选，也兼容 WECHAT_WEBHOOK）
  PLUSPLUS_TOKEN           PushPlus token（可选；兼容 PLUSHPLUS_TOKEN / PUSHPLUS_TOKEN）

  TRAE_ACCOUNTS 每个账号对象支持的字段：
    accessToken / refreshToken  明文 token（可只给 refreshToken，脚本自动换取）
    icubeAuth                  桌面端 storage.json 里的加密串（自动解密）
    storagePath                storage.json 路径（自动读取并解密）
    uid                        账号标识（用于缓存键与日志）
    deviceId                   设备号（可选；建议留空，脚本自动用客户端真实设备号）
    realDeviceId               客户端真实设备号（trae_get_token.py --accounts 自动带上）
    name                       备注（可选）

🚀 使用方法（青龙面板）
  1. 脚本放入 /ql/data/scripts/，环境变量填好 TRAE_ACCOUNTS 与 QYWX_TOKEN
  2. 定时任务：python /ql/data/scripts/trae_checkin.py
     早窗主力：  23 0 * * *     ← 实测 00:15~00:45 连续签成，早窗自动一轮全签
     其余补签：  7,37 * * * *   ← 冷却 12 分钟到点就补，签成了就不再请求
  3. 想一轮全签（多账号少、能接受慢一点）设 TRAE_BATCH=all，靠熔断+错峰兜底；
     积分查询另用 trae_credit_monitor.py

🎛 运行模式
  一轮全签（默认）   不设 TRAE_BATCH，把所有未签账号一轮签完（9074 时在真实设备号间切换）
  按小时轮签         TRAE_BATCH=1 每轮只签 1 个账号，按北京时间小时轮换
  手动指定           TRAE_ONLY=3 只签第 3 个；也可填 uid 或 name
  当日去重           已签成功的账号当天不再请求接口，重复触发定时任务不浪费额度

📌 特别说明
  • 签接口按「设备号」维度判断今日是否已签；x-device-id 必须是客户端真实注册过的
    那串十进制数字（位数不固定，15/16 位都见过），生成的号会被拒成 9074。
  • 一个真实设备号一天只能签一个账号；N 个账号需要 N 个客户端真号。
  • refreshToken 是轮换链：每次续期都会产生新值，脚本会写回缓存与账号文件，
    请勿在多处同时使用同一账号，否则会互相使对方 token 失效。
  • 只有"refreshToken 也续期失败"才算硬失败；限流等软失败会照常推送结果。
────────────────────────────────────────────────────────────
"""

import base64, glob, hashlib, json, os, platform, random, re, socket, sys, time, urllib.request, urllib.error


# ══════════════════ TRAE_CONFIG 统一适配层 ══════════════════
# 配置生成器产出的 TRAE_CONFIG（JSON）在此统一翻译成旧环境变量，其余代码零改动：
#   • 未设置 / 为空 / JSON 非法 → 不做任何事，原有环境变量与默认值照常生效
#   • 已设置 → 仅把「有值」的字段写入 os.environ（生成器只输出非默认值），
#     即 TRAE_CONFIG 优先于同名旧变量；未覆盖的旧变量不受影响
# 本板块必须位于所有 os.getenv 之前（含下方模块级常量）。
def _apply_trae_config():
    def _config_log(message, stream=None):
        """配置层日志必须兼容 Windows GBK 控制台，失败时用替换字符降级。"""
        stream = stream or sys.stdout
        try:
            stream.write(message + '\n')
            stream.flush()
        except UnicodeEncodeError:
            encoding = getattr(stream, 'encoding', None) or 'ascii'
            safe = message.encode(encoding, 'replace').decode(encoding)
            stream.write(safe + '\n')
            stream.flush()

    raw = os.getenv('TRAE_CONFIG', '').strip()
    if not raw:
        return
    try:
        cfg = json.loads(raw)
    except Exception as e:
        _config_log('[WARN] [TRAE_CONFIG] invalid JSON (%s); existing environment left unchanged'
                    % type(e).__name__, sys.stderr)
        return
    if not isinstance(cfg, dict):
        _config_log('[WARN] [TRAE_CONFIG] root value is not an object; existing environment left unchanged',
                    sys.stderr)
        return

    set_names = set()
    overridden = []   # 只记录变量名，凭据值绝不能进入日志

    def put(name, value):
        if value is None:
            return
        if isinstance(value, bool):
            value = '1' if value else '0'
        value = str(value).strip()
        if value:
            old = os.environ.get(name)
            if old is not None and old != value:
                overridden.append(name)
            os.environ[name] = value
            set_names.add(name)

    # 顶层标量
    for key, env in (('clientId', 'TRAE_CLIENT_ID'),
                     ('tokenCache', 'TRAE_TOKEN_CACHE'),
                     ('accountDir', 'TRAE_ACCOUNT_DIR'),
                     ('storagePath', 'TRAE_STORAGE_PATH')):
        put(env, cfg.get(key))

    # 设备证明与设备描述
    dev = cfg.get('device') or {}
    if isinstance(dev, dict):
        for key, env in (('keyPem', 'TRAE_DEVICE_KEY_PEM'),
                         ('pubPem', 'TRAE_DEVICE_PUB_PEM'),
                         ('machineId', 'TRAE_MACHINE_ID'),
                         ('deviceId', 'TRAE_DEVICE_ID'),
                         ('name', 'TRAE_DEVICE_NAME'),
                         ('model', 'TRAE_DEVICE_MODEL'),
                         ('brand', 'TRAE_DEVICE_BRAND')):
            put(env, dev.get(key))

    # 推送
    push = cfg.get('push') or {}
    if isinstance(push, dict):
        put('QYWX_TOKEN', push.get('qywxToken'))
        put('PLUSPLUS_TOKEN', push.get('plusplusToken'))

    # 调度
    sch = cfg.get('schedule') or {}
    if isinstance(sch, dict):
        for key, env in (('only', 'TRAE_ONLY'),
                         ('batch', 'TRAE_BATCH'),
                         ('peakHours', 'TRAE_PEAK_HOURS'),
                         ('cooldownMin', 'TRAE_COOLDOWN_MIN'),
                         ('peakCooldownMin', 'TRAE_PEAK_COOLDOWN_MIN'),
                         ('claimTries', 'CLAIM_TRIES'),
                         ('jitter', 'TRAE_JITTER'),
                         ('rotate', 'TRAE_ROTATE'),
                         ('verifyClaim', 'TRAE_VERIFY_CLAIM'),
                         ('circuit', 'TRAE_CIRCUIT')):
            put(env, sch.get(key))

    # 账号：重新序列化成旧版 TRAE_ACCOUNTS JSON 数组（字段名已兼容，直接透传）。
    # accessToken / icubeAuth / storagePath 都是原脚本支持的独立凭据来源。
    accs = cfg.get('accounts')
    if isinstance(accs, list):
        items = [dict(a) for a in accs
                 if isinstance(a, dict) and any(
                     str(a.get(key) or '').strip()
                     for key in ('refreshToken', 'accessToken', 'icubeAuth', 'storagePath'))]
        if items:
            val = json.dumps(items, ensure_ascii=False)
            old = os.environ.get('TRAE_ACCOUNTS')
            if old is not None and old != val:
                overridden.append('TRAE_ACCOUNTS')
            os.environ['TRAE_ACCOUNTS'] = val
            set_names.add('TRAE_ACCOUNTS')

    # 成功摘要：对齐原脚本「配置决策点打一行」的习惯（未配置时保持静默）
    if set_names:
        _config_log('[OK] [TRAE_CONFIG] translated %d fields -> %s'
                    % (len(set_names), ', '.join(sorted(set_names))))
        if overridden:
            _config_log('[WARN] [TRAE_CONFIG] overrode existing variables: %s'
                        % ', '.join(sorted(set(overridden))), sys.stderr)
    else:
        _config_log('[WARN] [TRAE_CONFIG] no usable fields; existing environment left unchanged',
                    sys.stderr)


_apply_trae_config()

UgHost = 'https://api.trae.cn'
OAuthHost = 'https://api.trae.com.cn'
ClientID = 'en1oxy7wnw8j9n'          # 旧客户端 / 旧 token 用
ClientIDIde = os.getenv('TRAE_CLIENT_ID', '').strip() or 'ono9krqynydwx5'   # 桌面端实测值（新版续期必须）
IdeVersion = '1.107.1'
UA = 'Trae/%s' % IdeVersion
EP_STATUS = UgHost + '/trae/api/v2/ug/checkin_credits/status'
EP_CLAIM = UgHost + '/trae/api/v2/ug/checkin_credits/claim'
EP_EXCHANGE = OAuthHost + '/cloudide/api/v3/trae/oauth/ExchangeToken'
EP_EXCHANGE_PROOF = UgHost + '/trae/api/v3/oauth/ExchangeToken'   # 新版：必须带设备证明
EP_ENTITLE = UgHost + '/trae/api/v2/pay/user_current_entitlement_list'
AUTH_FAIL_CODES = (1001, 1002, 401, 403)    # 未认证 / token 失效 / 鉴权类 HTTP
RATE_HTTP_CODES = (429, 500, 502, 503, 504)
RATE_CODE = 9074                            # 参与用户太多（排队限流，可重试）
REAL_DEVICE_SOURCES = ('配置', '上次可用', '客户端注册')   # 可直接签到的真实设备号来源
SHORT_COOLDOWN_MIN = 3                      # 设备号不可信时的短冷却（分钟）
REQ_SOURCE = 1                              # 客户端签到请求体固定带 {"req_source":1}
REQ_BODY = '{"req_source": %d}' % REQ_SOURCE
# 9004 / 9095 都表示「本设备今日已签到」，不是失败。
ALREADY_CODES = (9004, 9095)
QYWX_URL = 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key='
PUSHPLUS_URL = 'https://www.pushplus.plus/send'

# 企业微信 / PushPlus 推送配置（留空则不推送）
PLUSPLUS_TOKEN = (os.getenv('PLUSPLUS_TOKEN') or os.getenv('PLUSHPLUS_TOKEN') or os.getenv('PUSHPLUS_TOKEN') or '').strip()
QYWX_TOKEN = os.getenv('QYWX_TOKEN') or os.getenv('WECHAT_WEBHOOK') or ''

HERE = os.path.dirname(os.path.abspath(__file__))
# 配置/运行数据统一收进 config/ 与 data/；单独拷贝本脚本到青龙时仍回退到同目录旧文件名
try:
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import paths as _paths
    DEVICE_ID_FILE = _paths.trae_device_ids_file()
    # 签到专用设备号（客户端真实注册号）：与续期身份分开记，客户端登录态变了也不丢。
    CHECKIN_DEVICE_FILE = _paths.trae_checkin_devices_file()
    STATE_FILE = _paths.trae_state_file()
    # 刷新后的 token 缓存：Trae 每次续期都会轮换 refreshToken，青龙里
    # TRAE_ACCOUNTS 是静态的，必须靠本文件记住最新的 token 对，否则会越刷越失效。
    TOKEN_CACHE_FILE = _paths.trae_token_cache_file()
except Exception:
    DEVICE_ID_FILE = os.path.join(HERE, '.trae_device_ids.json')
    CHECKIN_DEVICE_FILE = os.path.join(HERE, '.trae_checkin_devices.json')
    STATE_FILE = os.path.join(HERE, '.trae_checkin_state.json')
    TOKEN_CACHE_FILE = os.path.join(HERE, '.trae_token_cache.json')

import secure_store as _secure_store


# ══════════════════ tc 解密（仅读桌面端凭据时用得到） ══════════════════
SALT_A = bytes([82, 9, 106, 213, 48, 54, 165, 56, 191, 64, 163, 158, 129, 243, 215, 251,
                124, 227, 57, 130, 155, 47, 255, 135, 52, 142, 67, 68, 196, 222, 233, 203,
                84, 123, 148, 50, 166, 194, 35, 61, 238, 76, 149, 11, 66, 250, 195, 78,
                8, 46, 161, 102, 40, 217, 36, 178, 118, 91, 162, 73, 109, 139, 209, 37])
SALT_B = bytes([31, 221, 168, 51, 136, 7, 199, 49, 177, 18, 16, 89, 39, 128, 236, 95,
                96, 81, 127, 169, 25, 181, 74, 13, 45, 229, 122, 159, 147, 201, 156, 239,
                160, 224, 59, 77, 174, 42, 245, 176, 200, 235, 187, 60, 131, 83, 153, 97,
                23, 43, 4, 126, 186, 119, 214, 38, 225, 105, 20, 99, 85, 33, 12, 125])
SALT_C = bytes([191, 192, 216, 250, 122, 246, 220, 97, 31, 254, 98, 27, 8, 72, 71, 176,
                135, 99, 96, 18, 127, 101, 203, 104, 211, 102, 191, 125, 37, 72, 150, 156,
                51, 229, 121, 35, 17, 153, 141, 177, 110, 131, 150, 128, 172, 255, 254, 6,
                18, 140, 55, 62, 236, 249, 135, 64, 135, 12, 117, 4, 89, 149, 168, 209])
SALT_D = bytes([246, 204, 26, 232, 232, 70, 129, 109, 223, 146, 169, 242, 23, 241, 105, 145,
                50, 196, 165, 42, 254, 120, 3, 54, 244, 207, 209, 85, 53, 6, 138, 106,
                175, 148, 31, 204, 186, 186, 165, 182, 87, 142, 49, 10, 39, 110, 26, 154,
                86, 56, 173, 125, 18, 64, 198, 225, 99, 99, 83, 82, 191, 134, 76, 170])
SALT_AES = bytes(a ^ b for a, b in zip(SALT_A, SALT_B))
SALT_AES_PRIVATE = bytes(a ^ b for a, b in zip(SALT_C, SALT_D))
STORAGE_KEY = 'iCubeAuthInfo://icube.cloudide'


def enc_type_of(header):
    if header[0:6] == bytes([0x74, 0x63, 0x05, 0x10, 0x00, 0x00]):
        return 'AES'
    if header[0:6] == bytes([18, 57, 32, 32, 2, 3]):
        return 'AES_PRIVATE'
    return 'UNKNOWN'


def key_iv_of(random_bytes, enc_type):
    salt = SALT_AES_PRIVATE if enc_type == 'AES_PRIVATE' else SALT_AES
    final_hash = hashlib.sha512(hashlib.sha512(random_bytes).digest() + salt).digest()
    return final_hash[0:16], final_hash[16:32]


def decrypt_storage_value(base64_value):
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError:
        raise SystemExit('❌ 解密 icubeAuth/storage.json 需要 cryptography，'
                         '请 pip install cryptography；'
                         '或改用 accessToken/refreshToken 方式配置账号（零依赖）')
    buf = base64.b64decode(base64_value)
    enc_type = enc_type_of(buf[0:6])
    if enc_type == 'UNKNOWN':
        raise ValueError('未知的加密类型 (前 6 字节=%s)' % buf[0:6].hex())
    key, iv = key_iv_of(buf[6:38], enc_type)
    dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    decrypted = dec.update(buf[38:]) + dec.finalize()
    stored_hash, plaintext = decrypted[0:64], decrypted[64:]
    # 桌面端写盘用 PKCS7 填充，去掉填充后再校验与解析（旧的非零填充一并兼容）
    pad = plaintext[-1] if plaintext else 0
    if 1 <= pad <= 16:
        plaintext = plaintext[:-pad]
    else:
        plaintext = plaintext.rstrip(b'\x00').rstrip()
    if stored_hash != hashlib.sha512(plaintext).digest():
        raise ValueError('SHA-512 校验失败，解密可能不正确')
    return plaintext.decode('utf-8')


_DEVICE_ID_RE = re.compile(r'^(?:\d{12,20}|aha-[0-9a-fA-F]{8,64})$')


def is_valid_device_id(d):
    """设备号是否是客户端真实注册过的那串标识。

    旧版客户端是 12~20 位十进制数字；新版客户端（如 TRAE SOLO CN）会写成
    aha-<十六进制>。两种都要认，否则会拿错设备密钥续期并报 20403。
    """
    return bool(_DEVICE_ID_RE.match(str(d or '').strip()))


def dc_device_id(storage):
    """取客户端真实设备号：storage.json 里 iCubeAuthInfo://icube-dc:<设备号> 键。

    也兼容「键名是 iCubeAuthInfo://icube-dc、号写在值里」的写法。
    取不到返回空串（不会回退生成号）。"""
    for k, v in storage.items():
        if k.startswith('iCubeAuthInfo://icube-dc:'):
            d = k[len('iCubeAuthInfo://icube-dc:'):].strip()
            if is_valid_device_id(d):
                return d
        elif k.rstrip(':') == 'iCubeAuthInfo://icube-dc' and is_valid_device_id(v):
            return str(v).strip()
    return ''


def storage_paths():
    """本机所有 Trae 客户端的 storage.json（IDE 与 SOLO 各自保存一份设备身份）。"""
    home = os.path.expanduser('~')
    names = ('Trae CN', 'TRAE SOLO CN', 'TRAE SOLO', 'Trae')
    sub = ('User', 'globalStorage', 'storage.json')
    candidates = []
    env = os.getenv('TRAE_STORAGE_PATH', '').strip()
    if env:
        candidates.append(env)
    appdata = os.environ.get('APPDATA') or os.path.join(home, 'AppData', 'Roaming')
    for n in names:
        candidates.append(os.path.join(appdata, n, *sub))
    lib = os.path.join(home, 'Library', 'Application Support')
    for n in names:
        candidates.append(os.path.join(lib, n, *sub))
    for base in (home, os.path.join(home, '.config')):
        for n in ('.trae-cn', '.trae', 'Trae CN', 'TRAE SOLO CN'):
            candidates.append(os.path.join(base, n, *sub))
    out = []
    for p in candidates:
        if p and os.path.isfile(p) and p not in out:
            out.append(p)
    return out


def find_storage_json():
    """自动探测桌面端 storage.json 路径（Windows / macOS / Linux），找不到返回 None。"""
    paths = storage_paths()
    return paths[0] if paths else None


def load_from_storage(storage_path):
    """返回 (解密后的登录凭据, 客户端真实设备号)。"""
    with open(storage_path, 'r', encoding='utf-8') as fh:
        storage = json.load(fh)
    enc = (storage.get(STORAGE_KEY) or '').strip()
    if not enc:
        raise ValueError('storage.json 里找不到 %s' % STORAGE_KEY)
    if enc.startswith('{'):
        return json.loads(enc), dc_device_id(storage)
    return json.loads(decrypt_storage_value(enc)), dc_device_id(storage)


# ══════════════════ 缓存文件 ══════════════════
def _cache_path():
    p = os.environ.get('TRAE_TOKEN_CACHE', '').strip()
    if p:
        return p
    for cand in ('/ql/data/config/.trae_token_cache.json', TOKEN_CACHE_FILE):
        d = os.path.dirname(cand)
        if d and os.path.isdir(d):
            return cand
    return TOKEN_CACHE_FILE


def load_cache():
    try:
        d = _secure_store.load_encrypted_json(_cache_path(), {})
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_cache(cache):
    try:
        path = _cache_path()
        d = os.path.dirname(path)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        _secure_store.save_encrypted_json(path, cache)
    except Exception as e:
        print('⚠️  [缓存] 写入失败:', e)


def put_cache(cache, acc):
    """把（续期后的）token 对写进缓存，并立即落盘——轮换链断不得。"""
    key = _acct_key(acc)
    if not (key and acc.get('accessToken')):
        return
    cache[key] = {'accessToken': acc['accessToken'],
                  'refreshToken': acc.get('refreshToken', ''),
                  'expiresAt': _jwt_exp(acc['accessToken']),
                  'updatedAt': int(time.time())}
    save_cache(cache)


def apply_cache(accounts, cache=None):
    """用缓存里更新的 token 覆盖静态环境变量里的旧 token。

    缓存里可能残留历史键（如 账号1 / 1 / uid 三种写法），所以按 accessToken 里的
    uid 归位，同 uid 取有效期最大的那条 —— 否则旧键里的过期 token 会把新 token 覆盖掉。
    """
    cache = load_cache() if cache is None else cache
    if not cache:
        return accounts
    by_uid = {}
    for k, rec in cache.items():
        if not isinstance(rec, dict):
            continue
        at = rec.get('accessToken') or ''
        rt = rec.get('refreshToken') or ''
        if not (at and rt):
            continue
        u = _jwt_uid(at) or str(k)
        exp = int(rec.get('expiresAt') or 0)
        if u not in by_uid or exp > by_uid[u][0]:
            by_uid[u] = (exp, rec)
    hit = 0
    for a in accounts:
        rec = None
        for key in (_acct_key(a), str(a.get('uid') or '').strip()):
            if key and key in by_uid:
                rec = by_uid[key][1]
                break
        if rec and rec.get('accessToken'):
            # 只有缓存里的 token 比环境变量里的更新（有效期更大）才覆盖，
            # 否则环境变量里刚换上的新 token 会被旧缓存顶回去。
            if int(rec.get('expiresAt') or 0) >= _jwt_exp(a.get('accessToken') or ''):
                a['accessToken'] = rec['accessToken']
                if rec.get('refreshToken'):
                    a['refreshToken'] = rec['refreshToken']
                hit += 1
    if hit:
        print('🔁 [缓存] 已用上次续期的 token 覆盖 %d 个账号' % hit)
    return accounts


# ══════════════════ 时间与当日状态 ══════════════════
def bj_now():
    return time.gmtime(time.time() + 8 * 3600)


def bj():
    return time.strftime('%Y-%m-%d %H:%M:%S', bj_now())


def today_str():
    return time.strftime('%Y-%m-%d', bj_now())


def load_state():
    """返回 {'date': 'YYYY-MM-DD', 'done': {key: {...}}, 'cooldown': {key: 'YYYY-MM-DD HH:MM'}}。
    跨天自动清空。"""
    try:
        with open(STATE_FILE, 'r', encoding='utf-8') as fh:
            st = json.load(fh)
    except Exception:
        st = {}
    if st.get('date') != today_str():
        st = {'date': today_str(), 'done': {}, 'cooldown': {}, 'cooldown_device': {}}
    st.setdefault('done', {})
    st.setdefault('cooldown', {})
    st.setdefault('cooldown_device', {})
    return st


def save_state(st):
    try:
        with open(STATE_FILE, 'w', encoding='utf-8') as fh:
            json.dump(st, fh, ensure_ascii=False, indent=2)
    except Exception as e:
        print('⚠️  [状态] 写入失败:', e)


def mark_done(key, info):
    st = load_state()
    st['done'][str(key)] = info
    try:
        with open(STATE_FILE, 'w', encoding='utf-8') as fh:
            json.dump(st, fh, ensure_ascii=False, indent=2)
    except Exception as e:
        print('⚠️  [状态] 写入失败:', e)


def cooldown_minutes():
    """9074 后冷却多久：早窗短冷却（默认 12 分钟），平时长冷却（默认 55 分钟）。"""
    env = 'TRAE_PEAK_COOLDOWN_MIN' if in_peak_hour() else 'TRAE_COOLDOWN_MIN'
    try:
        return max(1, int(os.getenv(env, str(PEAK_COOLDOWN_MIN if in_peak_hour() else COOLDOWN_MIN))))
    except Exception:
        return PEAK_COOLDOWN_MIN if in_peak_hour() else COOLDOWN_MIN


def set_cooldown(key, minutes, device=''):
    """9074 后给该账号记冷却，并记下当时用的设备号。

    设备号是 9074 的决定性变量：客户端切到该账号后签到号会变，
    旧冷却必须能在设备号变化时自动解除（见 cooldown_gate）。
    """
    st = load_state()
    st['cooldown'][str(key)] = time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time() + minutes * 60))
    st['cooldown_device'][str(key)] = str(device or '')
    save_state(st)


def clear_cooldown(key):
    st = load_state()
    st['cooldown'].pop(str(key), None)
    st['cooldown_device'].pop(str(key), None)
    save_state(st)


def cooldown_left(key, state=None):
    """返回该账号还剩多少秒冷却；没在冷却返回 0。"""
    st = state if state is not None else load_state()
    until = (st.get('cooldown') or {}).get(str(key)) or ''
    try:
        ts = time.mktime(time.strptime(until, '%Y-%m-%d %H:%M'))
    except Exception:
        return 0
    return max(0, int(ts - time.time()))


def _acct_key(acc):
    """账号唯一键：uid > _name > name。用于 token 缓存与当日状态，绝不能撞键，
    否则多账号会互相覆盖（曾导致 refreshToken-only 模式 5 个账号共用空键）。"""
    return (str(acc.get('uid') or '').strip()
            or str(acc.get('_name') or '').strip()
            or str(acc.get('name') or '').strip()
            or 'default')


def cooldown_gate(acc):
    """冷却检查：签到设备号变了就解除冷却。

    9074 是设备维度拒绝，客户端刚被切到该账号时设备号会从「网页登录自造号」
    变成「客户端注册号」，旧号留下的冷却对新号没有意义。之前这里只按账号键
    判断冷却，导致切完客户端仍要干等 55 分钟（实测踩过）。
    """
    key = _acct_key(acc)
    st = load_state()
    left = cooldown_left(key, st)
    if left <= 0:
        return 0
    try:
        cur, _src = checkin_device_id(acc, acc.get('deviceId', ''), want_source=True, quiet=True)
    except Exception:
        return left
    recorded = str((st.get('cooldown_device') or {}).get(str(key)) or '')
    if str(cur or '') != recorded:
        clear_cooldown(key)
        print('🔓 [冷却] %s 的签到设备号已更新（%s → %s），解除冷却，本轮重试'
              % (acc.get('_name') or acc.get('name') or key,
                 recorded or '未记录', cur or '-'))
        return 0
    return left


# ══════════════════ 日志与图标 ══════════════════
BOX = 52


def _wlen(s):
    """按显示宽度计数：中文/emoji 占 2 列，方框才对得齐。"""
    n = 0
    for ch in s:
        o = ord(ch)
        n += 2 if (0x1100 <= o <= 0x115F or 0x2E80 <= o <= 0xA4CF or 0xAC00 <= o <= 0xD7A3
                   or 0xF900 <= o <= 0xFAFF or 0xFE30 <= o <= 0xFE6F or 0xFF00 <= o <= 0xFF60
                   or 0x1F300 <= o <= 0x1FAFF) else 1
    return n


def log_cell(s):
    body = ' ' + s
    print('║' + body + ' ' * max(0, BOX - _wlen(body)) + '║')


def log_box(lines, top=''):
    print()
    print('╔' + '═' * BOX + '╗')
    for s in ([top] if top else []) + list(lines):
        log_cell(s)
    print('╚' + '═' * BOX + '╝')


def log_title(total):
    log_box(['🕒 启动时间: ' + bj(), '👥 账号数量: %s' % total],
            '🤖 Trae SOLO 每日签到脚本（多账号）')


def log_head(title):
    body = ' ' + title
    print()
    print('┌' + '─' * BOX + '┐')
    print('│' + body + ' ' * max(0, BOX - _wlen(body)) + '│')
    print('└' + '─' * BOX + '┘')


# ══════════════════ HTTP（强制直连，不走系统代理） ══════════════════
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# 服务器上的两个高频坑：
#   1) 机房常只给 IPv4，域名却先解析出 AAAA，连 IPv6 要一直等到超时；
#   2) 默认 30s 超时 × 多套身份 × 多组客户端 = 一次签到卡十几分钟。
# 因此默认只走 IPv4、单请求 12s 封顶，可用环境变量改回。
try:
    HTTP_TIMEOUT = max(3, int(os.getenv('TRAE_HTTP_TIMEOUT', '12') or 12))
except ValueError:
    HTTP_TIMEOUT = 12


def _force_ipv4():
    if os.getenv('TRAE_FORCE_IPV4', '1').strip() in ('0', 'off', 'false', 'False'):
        return
    if getattr(socket, '_trae_ipv4_only', False):
        return
    _orig = socket.getaddrinfo

    def ipv4_only(host, port, family=0, type=0, proto=0, flags=0):
        infos = _orig(host, port, family, type, proto, flags)
        kept = [i for i in infos if i[0] == socket.AF_INET]
        return kept or infos

    socket.getaddrinfo = ipv4_only
    socket._trae_ipv4_only = True


_force_ipv4()


def _post(url, headers, body='{}', timeout=None):
    req = urllib.request.Request(url, data=(body.encode('utf-8') if isinstance(body, str) else body),
                                 headers=headers, method='POST')
    try:
        with _opener.open(req, timeout=timeout or HTTP_TIMEOUT) as resp:
            return resp.status, resp.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode('utf-8', 'replace')
    except Exception as e:
        return -1, str(e)


def ug_headers(token, device_id):
    # 与桌面端 _applyUgDeviceHeaders 对齐：缺这些设备头会被服务端拒成 9074
    headers = {'Authorization': 'Cloud-IDE-JWT ' + token, 'X-User-Region': 'CN',
               'User-Agent': UA, 'Content-Type': 'application/json'}
    if device_id:
        headers['x-device-id'] = device_id
    # 服务器跑 Linux 时别把 Linux/内核版本报上去：token 是桌面客户端签的，
    # 设备头和工作台对不上会被当异常终端。可用 TRAE_DEVICE_TYPE / TRAE_OS_VERSION 覆盖。
    if platform.system() == 'Windows':
        os_name, os_ver = 'Windows', platform.version() or '10.0.19045'
    else:
        os_name, os_ver = 'Windows', '10.0.19045'
    headers['x-device-type'] = os.getenv('TRAE_DEVICE_TYPE', '').strip() or os_name
    headers['x-os-version'] = os.getenv('TRAE_OS_VERSION', '').strip() or os_ver
    headers['x-app-version'] = IdeVersion
    brand = os.getenv('TRAE_DEVICE_BRAND', '').strip()
    if brand:
        headers['x-device-brand'] = brand
    return headers


# ══════════════════ 设备证明（纯标准库 ECDSA P-256） ══════════════════
# Trae 新版 ExchangeToken 要求带设备签名，缺了会返回 20405 Device proof required。
P256_P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
P256_A = P256_P - 3
P256_N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
P256_GX = 0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296
P256_GY = 0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5


def _der_tlv(buf, i):
    tag = buf[i]; i += 1
    ln = buf[i]; i += 1
    if ln & 0x80:
        n = ln & 0x7f
        ln = int.from_bytes(buf[i:i + n], 'big'); i += n
    return tag, buf[i:i + ln], i + ln


def _pem_der(pem):
    body = ''.join(l.strip() for l in pem.splitlines() if '---' not in l)
    return base64.b64decode(body)


def ec_private_scalar(pem):
    """从 PKCS#8 / SEC1 PEM 里取出 P-256 私钥标量。"""
    der = _pem_der(pem)
    try:
        _, body, _ = _der_tlv(der, 0)
        i = 0
        _, _, i = _der_tlv(body, i)
        _, _, i = _der_tlv(body, i)
        _, octs, i = _der_tlv(body, i)
        _, inner, _ = _der_tlv(octs, 0)
        j = 0
        _, _, j = _der_tlv(inner, j)
        _, d, j = _der_tlv(inner, j)
        return int.from_bytes(d, 'big')
    except Exception:
        _, body, _ = _der_tlv(der, 0)
        i = 0
        _, _, i = _der_tlv(body, i)
        _, d, i = _der_tlv(body, i)
        return int.from_bytes(d, 'big')


def _ec_add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % P256_P == 0:
        return None
    if p1 == p2:
        lam = (3 * x1 * x1 + P256_A) * pow(2 * y1, -1, P256_P) % P256_P
    else:
        lam = (y2 - y1) * pow(x2 - x1, -1, P256_P) % P256_P
    x3 = (lam * lam - x1 - x2) % P256_P
    return x3, (lam * (x1 - x3) - y1) % P256_P


def _ec_mul(k, pt):
    r = None
    while k:
        if k & 1:
            r = _ec_add(r, pt)
        pt = _ec_add(pt, pt)
        k >>= 1
    return r


def _der_sig(r, s):
    def enc(x):
        b = x.to_bytes(32, 'big').lstrip(b'\x00') or b'\x00'
        if b[0] & 0x80:
            b = b'\x00' + b
        return b'\x02' + bytes([len(b)]) + b
    body = enc(r) + enc(s)
    return b'\x30' + bytes([len(body)]) + body


def ec_sign(pem, data):
    """ECDSA P-256 / SHA-256 签名，返回 base64(DER)。低 s 归一化，与客户端一致。"""
    d = ec_private_scalar(pem)
    z = int.from_bytes(hashlib.sha256(data).digest(), 'big')
    while True:
        k = int.from_bytes(os.urandom(32), 'big') % (P256_N - 1) + 1
        x1, _ = _ec_mul(k, (P256_GX, P256_GY))
        r = x1 % P256_N
        if r == 0:
            continue
        s = (pow(k, -1, P256_N) * (z + r * d)) % P256_N
        if s == 0:
            continue
        if s > P256_N // 2:
            s = P256_N - s
        return base64.b64encode(_der_sig(r, s)).decode('ascii')


def _decode_storage_json(value):
    """解 storage.json 里的 Km 值：优先纯标准库的 trae_km，退回 cryptography 版。

    两台客户端（IDE / SOLO）会注册**同一个设备号但不同的密钥对**，要判断「这份身份
    属于哪个号」就必须读到各自的当前登录 uid，所以这里必须能解。
    """
    text = str(value or '').strip()
    if text.startswith('{'):
        return json.loads(text)
    try:
        import trae_km                       # 同目录时有则用（零依赖，青龙里可能没有）
        return trae_km.decode_json(text)
    except Exception:
        pass
    return json.loads(decrypt_storage_value(text))


def local_device_identities():
    """扫描本机所有客户端的 iCubeAuthInfo://icube-dc:* 设备身份。

    一个客户端可能保存多份设备身份（IDE 与 SOLO 各一份，旧号与新号并存），
    所以全部收上来，后续按账号自己的设备号精确匹配，避免拿错私钥导致 20403。

    实测坑：Trae CN 与 TRAE SOLO CN 的设备号可能是**同一串**（都由机器派生），
    但各自生成了不同的密钥对 —— 只按设备号匹配会拿到另一台客户端的私钥，
    续期直接 20403 Token device not match。因此这里顺带记下每个客户端当前
    登录的 uid 与产品名，供上层按「谁登录的是这个号」优先匹配。
    """
    found = []
    for sp in storage_paths():
        try:
            with open(sp, 'r', encoding='utf-8') as fh:
                storage = json.load(fh)
        except Exception:
            continue
        if not isinstance(storage, dict):
            continue
        machine_id = (storage.get('telemetry.machineId') or '').strip()
        try:
            product = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(sp))))
        except Exception:
            product = ''
        uid = ''
        try:
            creds = _decode_storage_json(storage.get(STORAGE_KEY))
            uid = str((creds or {}).get('userId') or '').strip()
        except Exception:
            uid = ''
        primary = dc_device_id(storage)
        for key, value in storage.items():
            if not key.startswith('iCubeAuthInfo://icube-dc:'):
                continue
            did = key[len('iCubeAuthInfo://icube-dc:'):].strip()
            if not is_valid_device_id(did) or not value:
                continue
            try:
                dev = _decode_storage_json(value.strip())
            except Exception:
                continue
            priv = (dev.get('privateKeyPEM') or '').strip()
            pub = (dev.get('publicKeyPEM') or '').strip()
            if not (priv and pub):
                continue
            found.append({'deviceId': did, 'privateKeyPem': priv,
                          'publicKeyPem': pub, 'machineId': machine_id,
                          'uid': uid, 'product': product, 'from': sp,
                          'primary': bool(primary) and did == primary})
    return found

def norm_pem(v):
    """把环境变量里字面量的 \\n 还原成真换行（复制粘贴友好）。"""
    v = (v or '').strip()
    if '\\n' in v and '\n' not in v:
        v = v.replace('\\n', '\n')
    return v


def identity_candidates(acc):
    """续期可尝试的设备身份，按可信度排序。

    顺序：环境变量 > 账号自带 > **本机正在登录这个号**的客户端身份 > 同设备号的身份。
    最后这层排序是关键：Trae CN 与 TRAE SOLO CN 会注册同一个设备号却各有一套密钥，
    只按设备号匹配就会拿到另一台客户端的私钥，续期报 20403 Token device not match。
    """
    out, seen = [], set()

    def add(tag, keys, device_id='', machine_id=''):
        if not keys:
            return
        priv = norm_pem(str(keys.get('privateKeyPem') or ''))
        pub = norm_pem(str(keys.get('publicKeyPem') or ''))
        did = str(device_id or keys.get('deviceId') or '').strip()
        if not (priv and pub):
            return
        signature = (did, pub[-48:])
        if signature in seen:
            return
        seen.add(signature)
        out.append({'tag': tag, 'deviceId': did, 'privateKeyPem': priv,
                    'publicKeyPem': pub,
                    'machineId': str(machine_id or keys.get('machineId') or '').strip()})

    add('环境变量', {'deviceId': os.getenv('TRAE_DEVICE_ID', ''),
                 'privateKeyPem': os.getenv('TRAE_DEVICE_KEY_PEM', ''),
                 'publicKeyPem': os.getenv('TRAE_DEVICE_PUB_PEM', ''),
                 'machineId': os.getenv('TRAE_MACHINE_ID', '')})
    add('账号自带', {'deviceId': str(acc.get('_realDid') or acc.get('deviceId') or ''),
                 'privateKeyPem': acc.get('deviceKeyPem') or '',
                 'publicKeyPem': acc.get('devicePubPem') or '',
                 'machineId': acc.get('machineId') or ''})

    uid = str(acc.get('uid') or '').strip()
    want = str(acc.get('_realDid') or acc.get('deviceId') or '').strip()

    def rank(item):
        uid_hit = bool(uid) and str(item.get('uid') or '') == uid
        did_hit = bool(want) and str(item.get('deviceId') or '') == want
        return (0 if uid_hit else 1, 0 if did_hit else 1)

    for item in sorted(local_device_identities(), key=rank):
        add('%s/%s' % (item.get('product') or '本机', item.get('deviceId')), item)
    return out


def device_keys_for(acc):
    """取设备证明材料：环境变量 > 账号字段 > 登录该号的本机客户端身份 > 同设备号身份。"""
    candidates = identity_candidates(acc)
    if not candidates:
        return None
    best = candidates[0]
    return {'deviceId': best['deviceId'], 'privateKeyPem': best['privateKeyPem'],
            'publicKeyPem': best['publicKeyPem'], 'machineId': best['machineId']}


def device_proof(path, refresh_token, keys, client_id=None, platform_code='IDE_PC'):
    """构造 (DeviceProof, DeviceInfo)，供新版 ExchangeToken 使用。"""
    ts = int(time.time())
    nonce = os.urandom(16).hex()
    canonical = '\n'.join(['POST', path, client_id or ClientID, refresh_token, str(ts), nonce])
    proof = {'Timestamp': ts, 'Nonce': nonce,
             'Signature': ec_sign(keys['privateKeyPem'], canonical.encode('utf-8'))}
    info = {'DeviceID': keys.get('deviceId') or '', 'MachineID': keys.get('machineId') or '',
            'PlatformCode': platform_code, 'DeviceType': 'PC',
            'DeviceName': os.getenv('TRAE_DEVICE_NAME', '').strip() or platform.node() or 'PC',
            'DeviceModel': os.getenv('TRAE_DEVICE_MODEL', '').strip(),
            'ClientVersion': IdeVersion, 'DevicePublicKey': keys['publicKeyPem'],
            'DeviceBrand': os.getenv('TRAE_DEVICE_BRAND', '').strip(), 'DeviceCPU': '',
            'OSInfo': platform.system() or 'Windows', 'OSVersion': platform.release() or ''}
    return proof, info


# ══════════════════ Token 工具 ══════════════════
def refresh(refresh_token, keys=None):
    """用 refreshToken 换新 accessToken；Trae 会同时轮换 refreshToken。

    新版接口要求带设备证明（DeviceProof + DeviceInfo），缺了会返回 20405；
    这里优先走带证明的新端点，没有设备材料时退回旧端点（会失败但错误更清楚）。
    """
    if keys and keys.get('privateKeyPem') and keys.get('publicKeyPem'):
        path = '/trae/api/v3/oauth/ExchangeToken'
        last = None
        # (ClientID, PlatformCode) 组合链：
        #   ① 桌面端实测钥匙 + IDE_PC（TRAE 线）
        #   ② 旧 ClientID + IDE_PC（旧 token 兜底）
        #   ③ SOLO 线：en1oxy7wnw8j9n + SOLO_PC（TRAE SOLO 客户端签发的 token）
        combos = [(ClientIDIde, 'IDE_PC')]
        for pair in ((ClientID, 'IDE_PC'), (ClientID, 'SOLO_PC')):
            if pair not in combos:
                combos.append(pair)
        for cid, pcode in combos:
            try:
                proof, info = device_proof(path, refresh_token, keys, cid, pcode)
            except Exception as e:
                return None, None, '设备签名失败（检查设备私钥）: %s' % e
            body = json.dumps({'ClientID': cid, 'ClientSecret': '', 'RefreshToken': refresh_token,
                               'DeviceInfo': info, 'DeviceProof': proof, 'IDEVersion': IdeVersion})
            status, text = _post(EP_EXCHANGE_PROOF, {'Content-Type': 'application/json',
                                                     'x-cloudide-token': ''}, body)
            if status < 0:
                # 连不上（超时 / DNS / 无出网）换 ClientID 也没用，立刻收工别耗着
                return None, None, '网络不可达：%s' % text[:120]
            if status < 400:
                break
            last = (status, text)
            # 10101 不匹配 / 20403 设备不匹配 → 换下一组「钥匙×产品线」再试
            if '10101' not in text and '20403' not in text:
                break
        else:
            status, text = last or (status, text)
    else:
        body = json.dumps({'ClientID': ClientID, 'RefreshToken': refresh_token,
                           'ClientSecret': '-', 'UserID': ''})
        status, text = _post(EP_EXCHANGE, {'Content-Type': 'application/json',
                                           'Accept': 'application/json', 'User-Agent': UA}, body)
    if status >= 400 or status < 0:
        return None, None, 'refresh http=%s %s' % (status, _explain_refresh_err(text))
    try:
        res = json.loads(text)['Result']
        return res.get('Token'), res.get('RefreshToken'), 'ok'
    except Exception as e:
        return None, None, 'parse refresh: %s %s' % (e, text[:200])


def _explain_refresh_err(text):
    """把 Trae 的错误码翻译成人话，方便排错。"""
    try:
        err = (json.loads(text).get('ResponseMetadata') or {}).get('Error') or {}
        code = err.get('Code')
        dirty = ((err.get('Data') or {}).get('__Message.error')) or err.get('Message') or ''
    except Exception:
        return text[:200]
    hint = {20101: 'refreshToken 已失效或被轮换掉了，请重新提取',
            10101: 'refreshToken 与客户端不匹配（可能被别处轮换过、或来自另一条产品线的客户端），请重新提取',
            20405: '服务端要求设备证明：请配置 TRAE_DEVICE_KEY_PEM / TRAE_DEVICE_PUB_PEM / TRAE_DEVICE_ID',
            20403: '设备与 token 不匹配：确认设备密钥是从签发该 token 的同一台机器导出的',
            }.get(code, '')
    return 'code=%s %s%s' % (code, dirty, ('（%s）' % hint) if hint else '')


def _jwt_uid(token):
    try:
        parts = token.split('.')
        pad = parts[1] + '=' * (-len(parts[1]) % 4)
        return str(json.loads(base64.urlsafe_b64decode(pad)).get('data', {}).get('id', ''))
    except Exception:
        return ''


def _jwt_exp(token):
    """读 JWT 到期（秒）：优先标准 exp，其次中国版自定义 TokenExpireAt / tokenExpireAt。

    中国版的令牌把到期写在自定义声明里且可能是**字符串**（issue #263 实测），
    旧的只看 exp 的读法会静默落 0 —— 缓存里的有效期与续期节奏一起坏。
    声明值数字 / 字符串都认，秒与毫秒按量级归一；读不到返回 0。
    """
    try:
        parts = token.split('.')
        pad = parts[1] + '=' * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(pad))
    except Exception:
        return 0
    for claim in ('exp', 'TokenExpireAt', 'tokenExpireAt'):
        raw = payload.get(claim)
        if raw is None or raw == '':
            continue
        try:
            value = float(str(raw).strip())
        except Exception:
            continue
        if value <= 0:
            continue
        if value > 100000000000:      # 毫秒量级 → 秒
            value = value / 1000.0
        return int(value)
    return 0


def ensure_token(acc, cache):
    """accessToken 缺失时续期；返回 (ok, msg)。

    会按 `identity_candidates()` 逐个试设备身份：服务端在设备不匹配时返回
    20403 / 10101 / 20405（都不消耗 refreshToken），换下一套身份再签即可；
    签名成功的那一套会被回写进 acc（设备号 + 密钥对），后续签到就直接用它。
    """
    if not acc.get('refreshToken'):
        return False, '无 refreshToken，无法刷新'
    candidates = identity_candidates(acc)
    if not candidates:
        new_at, new_rt, msg = refresh(acc['refreshToken'], None)
        if not new_at:
            return False, msg
        acc['accessToken'] = new_at
        if new_rt:
            acc['refreshToken'] = new_rt
        put_cache(cache, acc)
        persist_tokens(acc)
        return True, '已刷新 accessToken（无设备身份，走旧端点）'

    errors = []
    for keys in candidates:
        new_at, new_rt, msg = refresh(acc['refreshToken'], keys)
        if new_at:
            acc['accessToken'] = new_at
            if new_rt:
                acc['refreshToken'] = new_rt
            did = keys.get('deviceId') or ''
            if did:
                acc['deviceId'] = did
                acc['_realDid'] = did
            acc['deviceKeyPem'] = keys['privateKeyPem']
            acc['devicePubPem'] = keys['publicKeyPem']
            if keys.get('machineId'):
                acc['machineId'] = keys['machineId']
            put_cache(cache, acc)
            persist_tokens(acc)
            print('🔑 [刷新] 设备身份命中：%s（%s）' % (keys['tag'], did or '无设备号'))
            return True, '已刷新 accessToken（%s）' % keys['tag']
        errors.append('%s → %s' % (keys['tag'], msg))
        # 只有「设备/客户端不匹配」才值得换一套身份；网络或限流换身份也没用
        if not any(code in str(msg) for code in ('20403', '10101', '20405')):
            break
    if len(errors) > 1:
        print('⚠️  [刷新] 试过 %d 套设备身份都失败' % len(errors))
    return False, '续期失败：' + '；'.join(errors[:3])


def persist_tokens(acc):
    """若本机存有该账号的凭据文件 trae-<uid>*.json，把续期结果写回去。
    目录可用 TRAE_ACCOUNT_DIR 指定，默认取脚本所在目录（青龙下通常没有该文件，
    静默跳过即可，token 仍会保存在 .trae_token_cache.json 里）。"""
    uid = str(acc.get('uid', '') or '').strip()
    if not uid:
        return
    files = []
    for d in [os.getenv('TRAE_ACCOUNT_DIR', '').strip(), HERE]:
        if d and os.path.isdir(d):
            files += glob.glob(os.path.join(d, 'trae-%s*.json' % uid))
    if not files:
        return
    fp = files[0]
    try:
        with open(fp, 'r', encoding='utf-8') as fh:
            d = json.load(fh)
        node = d['auth'] if 'auth' in d else d
        node['accessToken'] = acc['accessToken']
        node['refreshToken'] = acc.get('refreshToken', '')
        with open(fp, 'w', encoding='utf-8') as fh:
            json.dump(d, fh, ensure_ascii=False, indent=2)
        print('💾 [持久化] 已更新 %s' % os.path.basename(fp))
    except Exception as e:
        print('⚠️ [持久化] 写回失败: %s' % e)


# ══════════════════ 设备号 ══════════════════
def stable_device_id(seed):
    """由账号特征生成一个固定的 16 位数字设备号（1000000000000000 ~ 9999999999999999）。
    种子用稳定账号键，绝不能用 accessToken —— 它每次续期都会变。"""
    h = hashlib.sha256(seed.encode('utf-8')).digest()
    return str(int.from_bytes(h[:8], 'big') % (10 ** 16 - 10 ** 15) + 10 ** 15)


def stable_aha_device_id(seed):
    """由账号特征生成 `aha-<32 位十六进制>` 设备号 —— 与新版客户端同格式。

    旧版客户端用 16 位数字，2.x 之后（storage 里 `has_device_id_updated_to_aha=true`）
    统一成 aha- 前缀。签到服务端对两种格式的历史号都认，但新造的号只有这个格式
    才和客户端写出来的一模一样，不会一眼看出是拼凑的。
    """
    digest = hashlib.sha256(('aha:' + str(seed)).encode('utf-8')).hexdigest()
    return 'aha-' + digest[:32]


def machine_fingerprint():
    """本机客户端记录的 `telemetry.machineId`（真实机器指纹），读不到返回空串。

    自造设备身份时用它，能和一整台真实机器的指纹对得上；
    不填的话就是纯随机的 32 位 hex，和真实客户端的取值风格不同。
    """
    for sp in storage_paths():
        try:
            with open(sp, 'r', encoding='utf-8') as fh:
                storage = json.load(fh)
        except Exception:
            continue
        if isinstance(storage, dict):
            mid = str(storage.get('telemetry.machineId') or '').strip()
            if mid:
                return mid
    return ''


def load_device_ids():
    try:
        with open(DEVICE_ID_FILE, 'r', encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return {}


def save_device_ids(ids):
    try:
        with open(DEVICE_ID_FILE, 'w', encoding='utf-8') as fh:
            json.dump(ids, fh, ensure_ascii=False, indent=2)
    except Exception as e:
        print('⚠️  [设备号] 持久化失败: %s' % e)


def load_checkin_devices():
    try:
        with open(CHECKIN_DEVICE_FILE, 'r', encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_checkin_devices(data):
    try:
        tmp = CHECKIN_DEVICE_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, CHECKIN_DEVICE_FILE)
    except Exception as e:
        print('⚠️  [设备号] 签到号持久化失败: %s' % e)


def real_device_ids():
    """扫描本机所有 Trae 客户端 storage.json，返回真实注册过的设备号（去重）。"""
    out = []
    for item in local_device_identities():
        did = item['deviceId']
        if did not in out:
            out.append(did)
    return out


def account_real_device_ids(acc):
    """本机客户端里**确实属于这个账号**的注册设备号，按可信度排序。

    只认两件事：storage 当前登录 uid == 账号 uid，且该设备号是这台客户端的
    **当前注册号**（dc_device_id，即 iCubeAuthInfo://icube-dc:<号> 里最新的那个）。
    同一份 storage 里还会残留别的账号曾登录时留下的 icube-dc 键 —— 那些是历史号，
    算进来会把签到请求发到别人的设备号上（照样 9074，还可能签错）。
    账号 uid 为空时返回 []（宁可用账号自带号，也不乱拿别人的号）。
    """
    uid = str(acc.get('uid') or '').strip()
    if not uid:
        return []
    out = []
    for item in local_device_identities():
        if str(item.get('uid') or '') != uid or not item.get('primary'):
            continue
        did = str(item.get('deviceId') or '').strip()
        if is_valid_device_id(did) and did not in out:
            out.append(did)
    return out


def rotate_device_id(acc):
    """9074 后换一个**同账号在本机客户端注册过的其它真实设备号**再试。

    只动签到用的设备号（checkinDeviceId），绝不碰续期身份（_realDid/deviceId + 密钥）：
    后者是 token 签发时绑定的，改了就续期 20403/10101（实测）。
    本机找不到第二个真实号时返回 None，交给冷却等下一轮（继续烧假号只会更黑）。
    """
    key = _acct_key(acc)
    name = acc.get('_name') or acc.get('name') or key
    cur = str(acc.get('checkinDeviceId') or acc.get('deviceId') or '').strip()
    for d in account_real_device_ids(acc):
        if d != cur:
            acc['checkinDeviceId'] = d
            print('🔄 [设备号] %s 换用本机为它注册的另一个真实设备号 %s' % (name, d))
            return d
    print('ℹ️  [设备号] %s 没有可切换的其它真实设备号，请在本机 Trae 客户端登录该账号后重试'
          % name)
    return None


def local_foreign_device(acc, did):
    """did 是否本机客户端登记、却属于别的账号的设备号（本机ID）。

    本机 storage 里的 icube-dc 号是「本机身份」：当前登着的账号之外，别的账号拿它
    签到等于共用本机设备号 —— 一台设备一天只能签一个账号，先签的把份额领走，
    后签的只会被判 9095/9074。同一账号的客户端注册号已经由 account_real_device_ids()
    处理，不会走到这里。本机没见过的号（别的机器上的真号）返回 False，仍可兜底。
    """
    did = str(did or '').strip()
    if not is_valid_device_id(did):
        return False
    uid = str(acc.get('uid') or '').strip()
    for item in local_device_identities():
        if str(item.get('deviceId') or '') != did:
            continue
        if uid and str(item.get('uid') or '') != uid:
            return True
    return False


def generated_checkin_device_id(acc):
    """按账号固定生成一个独立签到设备号（aha-...），与续期身份彻底分开。

    没有本机客户端注册号的账号（网页登录加的号）不能再退回「账号自带」设备号：
    那通常是网页登录的共享身份或本机ID，多个账号共用等于同一台设备，一天只能签
    一个账号。这里用账号键做种子生成固定号并存进 .trae_device_ids.json 的
    'checkin:<uid>' 键，同一账号跨天不变、多个账号互不相同。
    """
    key = 'checkin:' + _acct_key(acc)
    ids = load_device_ids()
    did = str(ids.get(key) or '').strip()
    if is_valid_device_id(did):
        return did
    did = stable_aha_device_id(key)
    while did in ids.values():
        did = stable_aha_device_id(key + ':' + os.urandom(8).hex())
    ids[key] = did
    save_device_ids(ids)
    return did


def checkin_device_id(acc, manual='', want_source=False, quiet=False):
    """签到请求里 x-device-id 的取值 —— **每个账号一个专属设备号，不共用**。

    与续期身份刻意分开：网页登录自造的号能续期（token 正是它签发的），
    签到号按可信度取值：
      1) 配置里的 checkinDeviceId（且确实是本机给这个账号注册的号）；
      2) 本机登录着这个 uid 的客户端当前设备号（**自动纠正，无需人工配置**）；
      3) 上次确认过的签到号（.trae_checkin_devices.json，客户端登录态变了也不丢）；
      4) realDeviceId / deviceId（别的机器上的真号也能过，作为兜底）；
         但如果是本机登记、却属于别的账号的号（本机ID / 网页登录共享身份），
         绝不拿来签这个账号 —— 同一设备一天只能签一个账号；
      5) 以上都没有时，按账号生成一个独立的 aha- 签到号（绝不复用本机ID）。

    want_source=True 时返回 (设备号, 来源标签)，供 --check-devices 自检用。
    """
    key = _acct_key(acc)
    explicit = str(acc.get('checkinDeviceId') or '').strip()
    owned = account_real_device_ids(acc)

    def done(value, source):
        return (value, source) if want_source else value

    if is_valid_device_id(explicit) and (not owned or explicit in owned):
        gen = str(load_device_ids().get('checkin:' + key) or '').strip()
        return done(explicit, '专属签到号' if explicit == gen else '配置')
    if owned:
        if is_valid_device_id(explicit) and explicit not in owned and not quiet:
            print('⚠️  [设备号] %s 配的签到号 %s 不是本机给它的注册号，自动改用 %s'
                  % (acc.get('_name') or acc.get('uid') or '?', explicit, owned[0]))
        remember = load_checkin_devices()
        if remember.get(key) != owned[0]:
            remember[key] = owned[0]
            save_checkin_devices(remember)
        return done(owned[0], '客户端注册')
    remembered = str(load_checkin_devices().get(key) or '').strip()
    if is_valid_device_id(remembered):
        return done(remembered, '上次可用')
    real = str(acc.get('_realDid') or '').strip()
    if is_valid_device_id(real) and not local_foreign_device(acc, real):
        return done(real, '账号自带')
    if is_valid_device_id(manual) and not local_foreign_device(acc, manual):
        return done(str(manual).strip(), '账号自带')
    return done(generated_checkin_device_id(acc), '专属签到号')


def assign_distinct_checkin_devices(accounts):
    """给同一轮的多个账号分配互不相同的签到设备号。

    签到奖励按「设备 + 天」发放：多个账号共用客户端同一个设备号时，先签的把当天
    份额领走，后签的只会收到 9095「今日已签到」，实际一分不到账（状态接口里
    checked_in 仍是 false）。这里保留各账号自己的号，撞车或没有专属真实号时，
    分配按账号固定生成的独立签到号（绝不复用本机ID/别的账号的号）。
    """
    used = set()
    for acc in accounts:
        name = acc.get('_name') or acc.get('name') or acc.get('uid') or '?'
        cur = str(acc.get('checkinDeviceId') or '').strip()
        owned = account_real_device_ids(acc)
        picked = ''
        for did in [cur] + owned:
            if not is_valid_device_id(did) or did in used:
                continue
            if did == cur and owned and did not in owned:
                continue
            picked = did
            break
        if not picked:
            picked = generated_checkin_device_id(acc)
            if picked in used:
                # 同一账号在列表里重复出现：不占新号，沿用已分配的即可
                acc['checkinDeviceId'] = picked
                continue
            print('🆔 [设备号] %s 没有专属真实设备号，分配独立签到号 %s' % (name, picked))
        elif cur and picked != cur:
            print('🔀 [设备号] %s 的 %s 本轮已被别的账号占用，改用 %s' % (name, cur, picked))
        acc['checkinDeviceId'] = picked
        used.add(picked)


def ug_device_id(acc):
    """签到/积分这些 UG 接口统一用的 x-device-id。"""
    return str(acc.get('checkinDeviceId') or acc.get('deviceId') or '').strip()


def device_id_for(acc, manual=''):
    """续期/身份用途的设备号：客户端真实设备号(_realDid) > 手动 > 持久化 > 生成。

    注意：签到不要用它，用 checkin_device_id()。两者在「网页登录自造身份」的账号上
    会是两个不同的号 —— 用错了就是本次 9074 的根因。"""
    real = str(acc.get('_realDid') or '').strip()
    if is_valid_device_id(real):
        return real
    if is_valid_device_id(manual):
        return str(manual).strip()
    seed = _acct_key(acc)
    ids = load_device_ids()
    if seed in ids:
        return ids[seed]
    new_id = stable_aha_device_id(seed)
    ids[seed] = new_id
    save_device_ids(ids)
    return new_id


# ══════════════════ 账号读取 ══════════════════
def parse_hours(spec):
    """把 '0' / '0,23' / '0-1' 解析成小时集合，解析不了就返回空集合。"""
    hours = set()
    for part in (spec or '').replace('，', ',').split(','):
        part = part.strip()
        if '-' in part:
            a, _, b = part.partition('-')
            if a.strip().isdigit() and b.strip().isdigit():
                hours |= {h % 24 for h in range(int(a), int(b) + 1)}
        elif part.isdigit():
            hours.add(int(part) % 24)
    return hours


def in_peak_hour(now=None):
    """是否处于早窗（TRAE_PEAK_HOURS，默认 0 点）——实测 00:15~00:45 最容易签成。"""
    return (now or bj_now()).tm_hour in parse_hours(os.getenv('TRAE_PEAK_HOURS', '0'))


def pick_batch(pending):
    """每轮默认只签 1 个账号，按北京时间小时轮换 —— 9074 是服务端按出口 IP 的
    排队限流，一轮只打一个号最稳；配上每小时一跑，全天自然把每个号都轮一遍。
    TRAE_BATCH=all 一轮全签（靠账号间错峰 + 熔断兜底），TRAE_BATCH=2 一轮签 2 个。"""
    raw = os.getenv('TRAE_BATCH', '').strip().lower()
    if raw in ('all', '0', ''):
        return pending          # 默认一轮全签，9074 自动换号兜底
    if pending and in_peak_hour():
        return pending        # 早窗容量最松，一轮把剩下的全签掉（账号间照常错峰）
    try:
        size = max(1, int(raw))
    except ValueError:
        size = 1              # 非法值按 1 处理，不允许抛错打断整轮签到
    start = bj_now().tm_hour % max(1, len(pending))
    return (pending[start:] + pending[:start])[:size]


def pick(d, *candidates):
    for c in candidates:
        if c in d and d[c]:
            return d[c]
    return ''


def normalize(d, src, name='', real=''):
    """把各种来源的凭据统一成内部结构。

    设备相关字段（deviceId / deviceKeyPem / devicePubPem / machineId）会原样带出来 ——
    不同账号可能绑在不同机器上，续期时必须用**签发它的那台机器的设备密钥**。

    注意 deviceId 与 checkinDeviceId 是两回事：
      • deviceId（以及 realDeviceId）是**签发 token 的那套设备身份**，续期必须用它；
      • checkinDeviceId 是签到时塞进 x-device-id 的**客户端真实注册号**，
        网页登录自造的号能续期但会被签到接口拒成 9074，所以单独记一份。
    """
    return {'accessToken': pick(d, 'accessToken', 'token', 'access_token'),
            'refreshToken': pick(d, 'refreshToken', 'refresh_token'),
            'deviceId': pick(d, 'deviceId', 'device_id'),
            'deviceKeyPem': pick(d, 'deviceKeyPem', 'device_key_pem'),
            'devicePubPem': pick(d, 'devicePubPem', 'device_pub_pem'),
            'machineId': pick(d, 'machineId', 'machine_id'),
            'checkinDeviceId': pick(d, 'checkinDeviceId', 'checkin_device_id'),
            'uid': str(pick(d, 'uid', 'userId', 'user_id')),
            '_src': src, '_name': name, '_realDid': real}


def build_account(raw, name):
    # 1) 明文 token 2) 桌面端加密凭据 3) storage.json 4) 仅 refreshToken
    if raw.get('accessToken'):
        return normalize(raw, 'accounts.json(明文token)', name or raw.get('uid', name),
                         str(raw.get('realDeviceId') or ''))
    if raw.get('icubeAuth'):
        return normalize(
            json.loads(decrypt_storage_value(raw['icubeAuth'].strip())),
            'accounts.json(icubeAuth)',
            name,
            str(raw.get('realDeviceId') or ''),
        )
    if raw.get('storagePath'):
        d, detected_real = load_from_storage(raw['storagePath'])
        explicit_real = str(raw.get('realDeviceId') or '').strip()
        return normalize(d, raw['storagePath'], name, explicit_real or detected_real)
    if raw.get('refreshToken'):
        return normalize(raw, 'accounts.json(refreshToken)',
                         name or raw.get('uid', name),
                         str(raw.get('realDeviceId') or ''))
    raise ValueError(
        '账号 %s 缺少 accessToken / refreshToken / icubeAuth / storagePath'
        % (name or '(未命名)')
    )


def from_env_only():
    """兼容旧脚本部署：只给 TRAE_REFRESH_TOKEN（_2.._9 后缀 = 多账号），
    accessToken 留空由后续流程自动续期换取，真正零依赖。"""
    rts = []
    for i in range(1, 10):
        name = 'TRAE_REFRESH_TOKEN' if i == 1 else 'TRAE_REFRESH_TOKEN_%d' % i
        v = os.getenv(name, '').strip()
        if v:
            rts.append((i, v))
    if not rts or os.getenv('TRAE_ACCESS_TOKEN'):
        return []
    accs = []
    for i, rt in rts:
        idx = '' if i == 1 else '_%d' % i
        accs.append({'accessToken': os.getenv('TRAE_ACCESS_TOKEN%s' % idx, '').strip(),
                     'refreshToken': rt,
                     'deviceId': os.getenv('TRAE_DEVICE_ID%s' % idx, '').strip(),
                     'uid': os.getenv('TRAE_UID%s' % idx, '').strip(),
                     'name': os.getenv('TRAE_NAME%s' % idx, '') or '账号%d' % i})
    print('🔁 [兼容] 从 TRAE_REFRESH_TOKEN* 读到 %d 个账号，accessToken 将自动续期换取' % len(accs))
    return accs


def filter_only(accounts):
    """TRAE_ONLY 支持按序号(从1开始)、uid 或名字过滤，便于青龙拆分定时任务错峰签到。"""
    only = os.getenv('TRAE_ONLY', '').strip()
    if not only:
        return accounts
    picked = [a for i, a in enumerate(accounts)
              if only in (str(i + 1), str(a.get('uid')), a.get('_name') or a.get('name') or '')]
    if picked:
        print('🎯 [筛选] TRAE_ONLY=%s -> 仅处理 %d 个账号' % (only, len(picked)))
        return picked
    print('⚠️ [筛选] TRAE_ONLY=%s 未匹配到账号，将处理全部' % only, file=sys.stderr)
    return accounts


def load_accounts():
    # 1) 多账号：TRAE_ACCOUNTS 为 JSON 数组（推荐，全部走环境变量）
    raw_list = os.getenv('TRAE_ACCOUNTS', '').strip()
    if raw_list:
        try:
            data = json.loads(raw_list)
        except Exception as e:
            print('❌ [凭据] TRAE_ACCOUNTS 不是合法 JSON: %s' % e, file=sys.stderr)
            print('   格式示例: [{"refreshToken":"AbCd...0000","uid":"账号1"}]', file=sys.stderr)
            print('   注意用英文双引号；推荐运行 trae_get_token.py --accounts 自动生成整行。', file=sys.stderr)
            sys.exit(1)
        data = [data] if isinstance(data, dict) else data
        accounts = []
        for i, raw in enumerate(data):
            try:
                accounts.append(build_account(raw, raw.get('name', '账号%d' % (i + 1))))
            except Exception as e:
                print('❌ [凭据] 账号%d 加载失败: %s' % (i + 1, e), file=sys.stderr)
        accounts = filter_only(apply_cache(accounts))
        if accounts:
            return accounts
        print('❌ [凭据] TRAE_ACCOUNTS 中没有任何可用账号。', file=sys.stderr)
        sys.exit(1)

    # 2) 兼容旧部署：TRAE_REFRESH_TOKEN[_N]
    accs = from_env_only()
    if accs:
        return filter_only(apply_cache(accs))

    # 3) 单账号：环境变量直给
    storage_path = os.getenv('TRAE_STORAGE_PATH', '').strip()
    if not storage_path:
        storage_path = find_storage_json() or ''
    if os.getenv('TRAE_ACCESS_TOKEN') or os.getenv('TRAE_ICUBE_AUTH') or storage_path:
        if os.getenv('TRAE_ICUBE_AUTH'):
            acc = normalize(json.loads(decrypt_storage_value(os.getenv('TRAE_ICUBE_AUTH').strip())),
                            '环境变量 TRAE_ICUBE_AUTH')
        elif storage_path:
            d, real = load_from_storage(storage_path)
            acc = normalize(d, storage_path, '', real)
        else:
            access_token = os.getenv('TRAE_ACCESS_TOKEN', '').strip()
            refresh_token = os.getenv('TRAE_REFRESH_TOKEN', '').strip()
            if access_token and refresh_token and access_token == refresh_token:
                print('❌ [凭据] TRAE_ACCESS_TOKEN 和 TRAE_REFRESH_TOKEN 不能填成同一个值：'\
                      'accessToken 是 eyJ 开头的长 JWT，refreshToken 形如 xxx=.18dxxx，两串完全不同。', file=sys.stderr)
                print('   单账号推荐只填 TRAE_REFRESH_TOKEN（脚本会自动换取 accessToken）；'\
                      '请用 trae_get_token.py 重新提取。', file=sys.stderr)
                sys.exit(1)
            if access_token and refresh_token and not access_token.startswith('eyJ') and refresh_token.startswith('eyJ'):
                print('❌ [凭据] 两个变量可能填反了：TRAE_ACCESS_TOKEN 应以 eyJ 开头，'\
                      '而 TRAE_REFRESH_TOKEN 不是。请把两串互换后重试。', file=sys.stderr)
                sys.exit(1)
            acc = {'accessToken': access_token,
                   'refreshToken': refresh_token,
                   'deviceId': os.getenv('TRAE_DEVICE_ID', ''),
                   'uid': os.getenv('TRAE_UID', ''),
                   'name': os.getenv('TRAE_NAME', '环境变量账号')}
        acc['deviceId'] = os.getenv('TRAE_DEVICE_ID', '')
        acc['_name'] = acc.get('name', '') or acc.get('uid', '')
        return [acc]

    print('❌ [凭据] 未找到账号配置。可选写法：TRAE_ACCOUNTS(JSON数组，推荐) / '
          'TRAE_REFRESH_TOKEN(_2.._9) / TRAE_ACCESS_TOKEN+TRAE_REFRESH_TOKEN / '
          'TRAE_ICUBE_AUTH / TRAE_STORAGE_PATH', file=sys.stderr)
    sys.exit(1)


# ══════════════════ 签到接口 ══════════════════
def reward_credits(payload):
    """返回本次签到可展示的积分数：credits 优先，否则 extra_credits；两者不相加。"""
    credits = payload.get('credits')
    extra_credits = payload.get('extra_credits')
    credits = credits if isinstance(credits, int) and not isinstance(credits, bool) else 0
    extra_credits = extra_credits if isinstance(extra_credits, int) and not isinstance(extra_credits, bool) else 0
    if credits > 0:
        return credits
    return extra_credits if extra_credits > 0 else 0


def status_of(token, device_id):
    """返回 (checked_in, credits, enable, code, raw)；查询不通时前三项为 None。
    请求体必须带 req_source（客户端同款），空体会被服务端拒成 9074。"""
    status, text = _post(EP_STATUS, ug_headers(token, device_id), REQ_BODY)
    try:
        d = json.loads(text)
    except Exception:
        return None, None, None, -1, text
    code = d.get('code', -1)
    if status >= 400:
        return None, None, None, code, text
    return (bool(d.get('checked_in', False)), reward_credits(d), d.get('enable', False), code, text)


def claim(token, device_id):
    """签到领取积分一次，以业务 code 为准：0 成功 / 9004、9095 今日已签 / 9074 限流可重试。
    返回 (http, code, message, 本次积分)。"""
    status, text = _post(EP_CLAIM, ug_headers(token, device_id), REQ_BODY)
    try:
        body = json.loads(text)
    except Exception:
        return status, '?', text, None
    points = ((body.get('data') or {}).get('points')) if isinstance(body.get('data'), dict) else None
    return status, body.get('code', -1), body.get('message') or text[:120], points


def is_rate(code, status):
    return code == RATE_CODE or status in RATE_HTTP_CODES


def claim_with_retry(acc, cache):
    """每账号每轮只发 1 次 claim（CLAIM_TRIES 可调大，但一般没必要）。
    9074 属服务端排队限流，短时间内反复轰会被延长惩罚，失败即收工交给下轮 cron；
    code=1001 时先续期 token 再立即重试（不占退避）。返回 (ok, code, msg, 本次积分)。"""
    try:
        tries = max(1, int(os.getenv('CLAIM_TRIES', '1')))
    except Exception:
        tries = 1
    last = ('?', '')
    for attempt in range(1, tries + 1):
        status, code, msg, points = claim(acc['accessToken'], ug_device_id(acc))
        last = (code, msg)
        if code == 0:
            return True, code, msg, points
        if code in ALREADY_CODES:
            return False, code, msg, None
        if code in AUTH_FAIL_CODES and acc.get('refreshToken'):
            print('🔑 [claim] 检测到 code=%s，尝试刷新 token ...' % code)
            ok, rmsg = ensure_token(acc, cache)
            if not ok:
                return False, code, rmsg, None
            acc['checkinDeviceId'] = checkin_device_id(acc, acc.get('deviceId', ''))
            continue
        if not is_rate(code, status):
            return False, code, msg
        if attempt < tries:
            wait = random.randint(4, 9)
            print('⏳ [限流] 第%d次被限，%ds 后重试（或交给下轮 cron）...' % (attempt, wait))
            time.sleep(wait)
            continue
        print('⏳ [限流] 本轮放弃，等下轮 cron 自动补签')
    return False, last[0], last[1], None


def parse_credits(payload):
    """从权益接口返回里算剩余积分：usage_summary 优先，包列表兜底。查不到返回 None。"""
    root = (payload or {}).get('data') if isinstance(payload, dict) else None
    root = root or payload or {}
    if not isinstance(root, dict):
        return None
    summary = root.get('usage_summary') or {}
    try:
        total_amount = float(summary.get('total_amount') or 0)
        consumed = float(summary.get('consumed_amount') or 0)
        if total_amount > 0:
            return total_amount - consumed
    except Exception:
        pass
    try:
        packs = root.get('user_entitlement_pack_list') or []
        total, found = 0.0, False
        for item in packs:
            quota = ((item.get('entitlement_base_info') or {}).get('quota') or {})
            limit = quota.get('credits_limit') or 0
            used = (item.get('usage') or {}).get('credits_amount') or 0
            if limit > 0:
                found = True
                total += max(limit - used, 0)
        return total if found else None
    except Exception:
        return None


def credits_summary(acc):
    """查询当前积分余额；查不到返回 None。"""
    status, text = _post(EP_ENTITLE, ug_headers(acc['accessToken'], ug_device_id(acc)),
                         '{"require_usage": true}', 15)
    try:
        return parse_credits(json.loads(text))
    except Exception:
        return None


def fetch_credits(acc, cache=None, timeout=15):
    """实时查积分，token 过期时续期一次再查；全程失败返回 None。"""
    def query():
        status, text = _post(EP_ENTITLE, ug_headers(acc['accessToken'], ug_device_id(acc)),
                             '{"require_usage": true}', timeout)
        try:
            return parse_credits(json.loads(text)), status
        except Exception:
            return None, status

    value, status = query()
    if value is not None:
        return value
    if not acc.get('refreshToken'):
        return None
    if not (status in AUTH_FAIL_CODES or status in (401, 403)):
        return None
    ok, _msg = ensure_token(acc, cache if cache is not None else load_cache())
    if not ok:
        return None
    value, _status = query()
    return value


# ══════════════════ 推送 ══════════════════
def notify_key():
    return QYWX_TOKEN.split('key=')[-1].strip()


def notify(text, title=''):
    """企业微信群机器人，纯文本；返回是否发送。"""
    key = notify_key()
    if not key:
        return False
    try:
        body = ('%s\n%s' % (title, text)) if title else text
        raw = body.encode('utf-8')
        if len(raw) > 2000:
            body = raw[:2000].decode('utf-8', 'ignore')
        req = urllib.request.Request(QYWX_URL + key,
                                    data=json.dumps({'msgtype': 'text',
                                                     'text': {'content': body}}).encode('utf-8'),
                                    headers={'Content-Type': 'application/json'})
        res = json.loads(urllib.request.urlopen(req, timeout=10).read().decode('utf-8'))
        ok = res.get('errcode') == 0
        print('%s [企业微信] 推送%s errcode=%s' % ('✅' if ok else '❌', '成功' if ok else '失败', res.get('errcode')))
        return ok
    except Exception as e:
        print('❌ [企业微信] 推送异常: %s' % e)
        return False


def notify_pushplus(title, content):
    if not PLUSPLUS_TOKEN:
        return
    try:
        req = urllib.request.Request(PUSHPLUS_URL,
                                    data=json.dumps({'token': PLUSPLUS_TOKEN, 'title': title,
                                                     'content': content, 'template': 'txt'}).encode('utf-8'),
                                    headers={'Content-Type': 'application/json'}, method='POST')
        urllib.request.urlopen(req, timeout=10)
        print('✅ [PushPlus] 推送成功')
    except Exception as e:
        print('❌ [PushPlus] 推送失败: %s' % e)


def push(title, text):
    notify(text, title)
    notify_pushplus(title, text)


# ══════════════════ 单个账号处理 ══════════════════
def checkin_account(acc, cache):
    name = acc.get('_name') or acc.get('name') or acc.get('uid') or '(未知)'
    result = {'name': name, 'uid': acc.get('uid', '-'), 'icon': '✅',
              'status': '失败', 'credits': '-', 'detail': '', '_claimed': False,
              'credits_before': None, 'credits_after': None,
              'credits_delta': None, 'gained': None}

    if not acc.get('accessToken'):
        ok, msg = ensure_token(acc, cache) if acc.get('refreshToken') else (False, '解密后无 token')
        if not ok:
            result['status'] = 'token失效' if acc.get('refreshToken') else '无token'
            result['detail'] = msg
            return result

    acc['checkinDeviceId'], dev_src = checkin_device_id(
        acc, acc.get('deviceId', ''), want_source=True)
    print('📱 [设备号] %s: %s（%s）' % (name, acc['checkinDeviceId'], dev_src))
    renew = str(acc.get('_realDid') or acc.get('deviceId') or '').strip()
    if renew and renew != acc['checkinDeviceId']:
        # 自造身份（网页登录）能续期但签不了到，这里分开显示便于排查
        print('    ↳ 续期身份仍用 %s（token 由它签发，不能换）' % renew)
    log_head('📡 %s 签到状态查询' % name)

    checked_in, credits, enable, code, raw = status_of(acc['accessToken'], acc['checkinDeviceId'])
    if code in AUTH_FAIL_CODES and acc.get('refreshToken'):
        print('🔑 [刷新] 检测到 code=%s 鉴权失败，尝试刷新 token ...' % code)
        ok, msg = ensure_token(acc, cache)
        if ok:
            print('✅ [刷新] token 已更新')
            acc['checkinDeviceId'] = checkin_device_id(acc, acc.get('deviceId', ''))
            checked_in, credits, enable, code, raw = status_of(acc['accessToken'], acc['checkinDeviceId'])
        else:
            print('❌ [刷新] 失败: %s' % msg)
    print('📊 [状态] 今日已签: %s   积分: %s   开放: %s' % (checked_in, credits, enable))

    if checked_in:
        pts = credits_summary(acc)
        result['icon'] = '☑️'
        result['status'] = '已签到'
        result['credits'] = pts if pts is not None else credits
        if pts is not None:
            result['credits_after'] = round(float(pts), 2)
        result['detail'] = ('今日已签，积分余额 %s' % _fmt(result['credits'])) if pts is not None \
            else '今日已签，积分 %s' % credits
        print('☑️  [结果] 今日已签到')
        return result
    # 状态查询拿到鉴权失败（刷新后仍 1001）→ 硬失败，绝不浪费 claim 请求
    if code in AUTH_FAIL_CODES:
        result['icon'] = '🔑'
        result['status'] = '鉴权失败'
        result['detail'] = 'token 无效且自动续期失败，需重新登录取新 refreshToken'
        print('❌ [结果] 鉴权失败（硬失败）')
        return result
    # 状态查询本身不通（HTTP 异常 / 非 JSON）→ 先不发 claim，等下一轮
    if checked_in is None:
        result['icon'] = '⏳'
        result['status'] = '待重试'
        result['detail'] = '状态查询未成功，本轮不发起 claim：%s' % (raw or '')[:70]
        print('⏳ [结果] 状态不可用，跳过 claim')
        return result
    # 服务端明确 enable=false 且鉴权正常 → 该账号确实没开放签到，
    # 继续发 claim 只会白烧限流额度并拖累其它账号，直接判定未开放。
    if enable is False:
        result['icon'] = '🚫'
        result['status'] = '未开放'
        result['detail'] = '该账号未开放签到（enable=false），不再重复请求'
        print('🚫 [结果] 未开放签到')
        mark_done(_acct_key(acc), {'status': '未开放', 'credits': '-', 'at': bj()})
        return result

    # 签到前先记一次余额：成功后用「签到前 → 签到后」给准确变动
    pts_before = None
    if os.getenv('TRAE_TRACK_CREDITS', '1').strip() != '0':
        try:
            pts_before = credits_summary(acc)
        except Exception:
            pts_before = None
        if pts_before is not None:
            result['credits_before'] = round(float(pts_before), 2)

    result['_claimed'] = True          # 只有真正发过 claim 才需要账号间错峰
    ok, code, msg, gained = claim_with_retry(acc, cache)
    if code == RATE_CODE and os.getenv('TRAE_ROTATE', '1').strip() != '0':
        # 9074 绝大多数是「设备号不对」：只有能换到客户端真实注册过的另一个号才值得重试；
        # 换成生成的假号必然还是 9074（实测），所以 rotate_device_id 不再造假号。
        if rotate_device_id(acc):
            ok, code, msg, gained = claim_with_retry(acc, cache)
    if code == RATE_CODE:
        # 设备号不是客户端注册号时判不了「真限流」还是「号不对」：给短冷却，
        # 让客户端切到该账号后（设备号变化）尽快补签；真号才用长冷却。
        real_now = dev_src in REAL_DEVICE_SOURCES or \
            acc['checkinDeviceId'] in account_real_device_ids(acc)
        set_cooldown(_acct_key(acc), cooldown_minutes() if real_now else SHORT_COOLDOWN_MIN,
                     acc['checkinDeviceId'])
    if ok:
        # claim 的 code=0 可能是假成功：当日已签过的账号对任何 device_id 都回 0
        # （上游实测）。所以「真领到」以**同一个 device_id 回查** checked_in 是否翻转
        # 为准；没翻转就不报成功，交给下一轮 cron，避免亮绿灯但实际什么都没到账。
        confirmed = False
        if os.getenv('TRAE_VERIFY_CLAIM', '1').strip() != '0':
            checked_after, _, _, code_after, _ = status_of(acc['accessToken'], acc['checkinDeviceId'])
            confirmed = checked_after is True
            if not confirmed:
                result['icon'] = '⏳'
                result['status'] = '待确认'
                result['credits'] = credits if credits is not None else '-'
                result['detail'] = ('领取接口返回成功，但同设备号回查未确认（已签=%s，查询码=%s）——'
                                    '本轮不判定签到成功，下轮自动重试') % (checked_after, code_after)
                set_cooldown(_acct_key(acc),
                             cooldown_minutes() if dev_src in REAL_DEVICE_SOURCES else SHORT_COOLDOWN_MIN,
                             acc['checkinDeviceId'])
                print('⏳ [结果] 未确认到账，转下轮')
                return result
        pts = credits_summary(acc)
        result['status'] = '签到成功'
        result['gained'] = gained if gained else None
        gain = ('，本次 +%s 积分' % _fmt(gained)) if gained else ''
        if pts is not None:
            result['credits'] = round(float(pts), 2)
            result['credits_after'] = round(float(pts), 2)
            if pts_before is not None:
                delta = round(float(pts) - float(pts_before), 2)
                result['credits_delta'] = delta
                result['detail'] = '签到成功%s，积分 %s → %s（%+.2f）' % (
                    gain, _fmt(pts_before), _fmt(pts), delta)
            else:
                result['detail'] = '签到成功%s，当前余额 %s' % (gain, _fmt(pts))
        else:
            _, credits_after, _, _, _ = status_of(acc['accessToken'], acc['checkinDeviceId'])
            result['credits'] = credits_after if credits_after is not None else credits
            if credits_after is not None:
                result['credits_after'] = round(float(credits_after), 2)
                if pts_before is not None:
                    delta = round(float(credits_after) - float(pts_before), 2)
                    result['credits_delta'] = delta
                    result['detail'] = '签到成功（已回查确认），积分 %s → %s（%+.2f）' % (
                        _fmt(pts_before), _fmt(credits_after), delta)
                else:
                    result['detail'] = '签到成功（已回查确认），积分 %s → %s' % (
                        credits, _fmt(result['credits']))
            else:
                result['detail'] = '签到成功（已回查确认），积分 %s → %s' % (
                    credits, _fmt(result['credits']))
        print('🎉 [结果] 签到成功（已回查确认）')
    elif code in ALREADY_CODES:
        result['icon'] = '☑️'
        result['status'] = '已签到'
        result['credits'] = credits
        result['detail'] = '今日已签到(%s)' % code
        print('☑️  [结果] 今日已签到')
    elif code == RATE_CODE:
        result['icon'] = '⏳'
        result['status'] = '待重试'
        result['detail'] = '参与用户太多(9074)，本轮未签成，下轮 cron 自动补签'
        print('⏳ [结果] %s' % result['detail'])
    else:
        result['icon'] = '❌'
        result['status'] = '失败'
        result['detail'] = 'code=%s: %s' % (code, msg)
        print('❌ [结果] 签到失败: %s' % msg)
    return result


def _fmt(v):
    try:
        return '{:,.2f}'.format(float(v))
    except Exception:
        return str(v)


# ══════════════════ 主流程 ══════════════════
SOFT = ('待重试',)               # 限流类，冷却到点由 cron 补签，不算失败
DEAD = ('未开放', '鉴权失败')      # 需要人工处理
COOLDOWN_MIN = 55                # 平时 9074 冷却分钟数（实测 8 小时后仍未解除，一小时一试）
PEAK_COOLDOWN_MIN = 12           # 早窗内的短冷却，好让下一轮还在窗口里补签
GAP_MIN, GAP_MAX = 1, 1          # 账号之间固定错开 1 秒（TRAE_GAP_SEC 可改）


def device_report():
    """自检：每个账号用哪个设备号、今天是否已签、能不能签。只读，不发 claim。

    用法：python trae_checkin.py --check-devices
    面板里也有对应提示；发版前先跑一遍，能确认没有任何账号会掉进 9074。
    """
    accounts = load_accounts()
    if not accounts:
        print('⚠️ 没有可用账号（检查 TRAE_CONFIG / TRAE_ACCOUNTS）')
        return
    print('本机客户端：')
    print('  机器指纹 machineId = %s' % (machine_fingerprint() or '(读不到)'))
    for sp in storage_paths():
        print('  - %s' % sp)
    bad = 0
    for acc in accounts:
        name = acc.get('_name') or acc.get('name') or acc.get('uid')
        uid = str(acc.get('uid') or '')
        did, src = checkin_device_id(acc, acc.get('deviceId', ''), want_source=True)
        renew = str(acc.get('_realDid') or acc.get('deviceId') or '')
        detail = ''
        try:
            if acc.get('accessToken'):
                checked, credits, enable, code, _ = status_of(acc['accessToken'], did)
                detail = '今日已签=%s  积分=%s  开放=%s' % (checked, credits, enable)
                if code not in (0, -1):
                    detail += '（查询码 %s，token 可能已过期，首轮会自动续期）' % code
            else:
                detail = '无 accessToken，首轮自动续期后再查'
        except Exception as exc:                            # noqa: BLE001
            detail = '查询异常：%s' % exc
        ready = src in ('配置', '客户端注册', '上次可用', '账号自带')
        if src == '专属签到号':
            verdict = 'ℹ️ 使用独立签到号（不在本机客户端注册号里；若仍 9074 请在本机客户端登录该账号）'
        elif ready:
            verdict = '✅ 可以签到'
        else:
            bad += 1
            verdict = '⚠️ 本机没有这个号的客户端注册号，签到会 9074'
        print('─' * 58)
        print('账号：%s（UID %s）' % (name, uid or '-'))
        print('  续期身份：%s（token 由它签发，不能换）' % (renew or '未配置'))
        print('  签到设备号：%s（来源：%s）' % (did, src))
        print('  状态：%s' % detail)
        print('  结论：%s' % verdict)
    print('─' * 58)
    if bad:
        print('⚠️ %d 个账号没有真实设备号：在该账号登录一次 Trae 客户端后重跑本命令' % bad)
    else:
        print('✅ 全部账号的签到设备号都可用')


def live_status_and_credits(acc, cache):
    """实时复核签到状态与当前积分（按需续期 token）。

    返回 (checked_in, credits, enable, error)；查询失败对应项为 None。
    """
    if not acc.get('accessToken'):
        if not acc.get('refreshToken'):
            return None, None, None, '无可用 token'
        ok, msg = ensure_token(acc, cache)
        if not ok:
            return None, None, None, '续期失败：%s' % msg
    try:
        acc['checkinDeviceId'] = checkin_device_id(acc, acc.get('deviceId', ''))
        checked, _reward, enable, code, _raw = status_of(
            acc['accessToken'], acc['checkinDeviceId'])
    except Exception as exc:                                # noqa: BLE001
        return None, None, None, '状态查询异常：%s' % exc
    if code in AUTH_FAIL_CODES and acc.get('refreshToken'):
        ok, msg = ensure_token(acc, cache)
        if not ok:
            return None, None, None, '续期失败：%s' % msg
        try:
            acc['checkinDeviceId'] = checkin_device_id(acc, acc.get('deviceId', ''))
            checked, _reward, enable, code, _raw = status_of(
                acc['accessToken'], acc['checkinDeviceId'])
        except Exception as exc:                            # noqa: BLE001
            return None, None, None, '状态查询异常：%s' % exc
    try:
        balance = fetch_credits(acc, cache)
    except Exception:                                       # noqa: BLE001
        balance = None
    if checked is None:
        return None, balance, enable, '状态查询失败（code=%s）' % code
    return checked, balance, enable, ''


def main():
    if '--check-devices' in sys.argv:
        device_report()
        return
    accounts = load_accounts()
    assign_distinct_checkin_devices(accounts)
    cache = load_cache()
    log_title(len(accounts))

    results, pending = [], []
    state = load_state()
    for acc in accounts:
        key = _acct_key(acc)
        name = acc.get('_name') or acc.get('name') or key
        rec = (state.get('done') or {}).get(key)
        if rec:
            # 本地 done 只是加速标记：汇报前必须回查上游实时状态与余额，
            # 绝不能把上一轮记录里的旧积分当成本次结果回放给群/面板。
            checked, balance, enable, err = live_status_and_credits(acc, cache)
            credit_num = round(float(balance), 2) if balance is not None else None
            credit_text = _fmt(credit_num) if credit_num is not None else '余额查询失败'
            if checked is True:
                results.append({'name': name, 'uid': acc.get('uid', '-'), 'icon': '☑️',
                                'status': '已签到',
                                'credits': credit_num if credit_num is not None else '-',
                                'credits_before': None,
                                'credits_after': credit_num,
                                'credits_delta': None,
                                'gained': None,
                                'detail': '今日已签到（%s 已完成），当前积分 %s（实时）' % (
                                    rec.get('at', '-'), credit_text)})
                if credit_num is not None:
                    rec = dict(rec)
                    rec['credits'] = credit_num
                    rec['credits_after'] = credit_num
                    mark_done(key, rec)
                print('☑️  [%s] 今日已签到（实时复核），积分 %s' % (name, credit_text))
                continue
            if checked is False and enable is False:
                results.append({'name': name, 'uid': acc.get('uid', '-'), 'icon': '🚫',
                                'status': '未开放',
                                'credits': credit_num if credit_num is not None else '-',
                                'credits_before': None,
                                'credits_after': credit_num,
                                'credits_delta': None,
                                'gained': None,
                                'detail': '该账号未开放签到（enable=false），当前积分 %s（实时）'
                                          % credit_text})
                print('🚫 [%s] 未开放签到（实时复核），积分 %s' % (name, credit_text))
                continue
            if checked is None:
                results.append({'name': name, 'uid': acc.get('uid', '-'), 'icon': '☑️',
                                'status': '已签到',
                                'credits': credit_num if credit_num is not None else '-',
                                'credits_before': None,
                                'credits_after': credit_num,
                                'credits_delta': None,
                                'gained': None,
                                'detail': '今日已完成（%s，本地记录）；实时复核未成功：%s；'
                                          '当前积分 %s' % (rec.get('at', '-'),
                                                            err or '状态查询失败', credit_text)})
                print('☑️  [%s] 今日已完成（本地记录，实时复核失败），积分 %s'
                      % (name, credit_text))
                continue
            print('🔄 [复核] %s 上游显示今日未签到，重新检查' % name)
        left = cooldown_gate(acc)
        if left > 0:
            print('⏳ [冷却] %s 9074 冷却中，还剩 %d 分钟，本轮跳过'
                  % (name, (left + 59) // 60))
        else:
            pending.append(acc)
    if not pending:
        if any(cooldown_left(_acct_key(a)) > 0 for a in accounts):
            print('⏳ 全部待签账号都在冷却中，等冷却到点由 cron 补签')
        else:
            print('✅ 全部账号今日均已完成，无需请求接口')

    batch = pick_batch(pending)
    if len(batch) < len(pending):
        names = '、'.join(a.get('_name') or a.get('name') or _acct_key(a) for a in batch)
        print('🎚  [轮签] 本轮只签 %s（其余交给后续 cron，避开整点排队限流）' % names)
    if batch and os.getenv('TRAE_JITTER', '0').strip() not in ('0', '', 'off'):
        wait = random.randint(0, 20)
        print('🎲 [错峰] 随机等待 %d 秒再请求…' % wait)
        time.sleep(wait)

    # 账号间隔：默认 1 秒（TRAE_GAP_SEC 可调），让相邻请求不完全同时到达
    try:
        gap_base = max(1, int(os.getenv('TRAE_GAP_SEC', '1').strip() or 1))
    except ValueError:
        gap_base = 1
    prev_claimed = False
    for idx, acc in enumerate(batch):
        # 只有上一次真的发过 claim 才需要错峰；纯只读的 status 查询不必等待，
        # 否则"全部已签到"的巡检也要白等一分多钟。
        if idx > 0 and prev_claimed:
            gap = gap_base + random.choice((0, 0, 1))
            print('\n⏳ [间隔] 等待 %d 秒后处理下一个账号...' % gap)
            time.sleep(gap)
        try:
            r = checkin_account(acc, cache)
            if r['status'] == '待重试':
                # 实测 9074 是按账号/时间片的容量门，与出口 IP 无关，
                # 所以不再"连坐"：失败的记冷却，后面的账号继续签。
                # 想恢复旧行为（一个被限就全体收工）设 TRAE_CIRCUIT=1。
                results.append(r)
                if os.getenv('TRAE_CIRCUIT', '0').strip() == '1':
                    rest = len(batch) - idx - 1
                    if rest > 0:
                        print('⏭  [熔断] 命中限流，跳过剩余 %d 个账号，等下一轮 cron' % rest)
                    break
                prev_claimed = True     # 刚发过 claim，下一个账号照常错峰
                continue
            if r['status'] in ('签到成功', '已签到'):
                mark_done(_acct_key(acc), {
                    'status': r['status'], 'credits': r.get('credits'),
                    'credits_before': r.get('credits_before'),
                    'credits_after': r.get('credits_after'),
                    'credits_delta': r.get('credits_delta'),
                    'gained': r.get('gained'),
                    'at': bj()})
            prev_claimed = bool(r.get('_claimed'))
            results.append(r)
        except Exception as e:
            prev_claimed = False
            results.append({'name': acc.get('_name', '?'), 'uid': acc.get('uid', '-'),
                            'icon': '❌', 'status': '异常', 'credits': '-', 'detail': str(e)})

    ok_n = sum(1 for r in results if r['status'] == '签到成功')
    already_n = sum(1 for r in results if r['status'] == '已签到')
    soft_n = sum(1 for r in results if r['status'] in SOFT)
    dead_n = sum(1 for r in results if r['status'] in DEAD)
    fail_n = len(results) - ok_n - already_n - soft_n - dead_n

    log_box(['✅ 成功 %d  ☑️ 已签 %d  ⏳ 待重试 %d  ❌ 失败 %d' % (ok_n, already_n, soft_n, fail_n + dead_n),
             '🕒 结束时间: %s' % bj()], '🏁 Trae SOLO 签到完成')

    out = ['🕒 时间：%s' % bj(),
           '✅ 成功 %d  ☑️ 已签 %d  ⏳ 待重试 %d  ❌ 失败 %d' % (ok_n, already_n, soft_n, fail_n + dead_n)]
    for r in results:
        out.append('%s %s(%s): %s | %s' % (r['icon'], r['name'], r['uid'], r['status'], r['detail']))
    # 逐账号明细也打到终端：只看汇总框时「失败 1」看不出原因，排障必须先能看到它
    for r in results:
        print('%s [%s] %s：%s' % (r['icon'], r['status'], r['name'], r['detail']))
    # 给面板 / AstrBot 的机器可读结果（含签到前、签到后积分与变动）
    for r in results:
        payload = {
            'vendor': 'trae',
            'name': r.get('name'),
            'uid': r.get('uid', '-'),
            'status': r.get('status'),
            'ok': r.get('status') not in ('待重试', '失败', '异常', '未开放', '鉴权失败'),
            'credits': r.get('credits'),
            'creditsBefore': r.get('credits_before'),
            'creditsAfter': r.get('credits_after'),
            'creditsDelta': r.get('credits_delta'),
            'gained': r.get('gained'),
            'detail': r.get('detail') or '',
        }
        print('@@RESULT@@ ' + json.dumps(payload, ensure_ascii=False, sort_keys=True))
    push('🤖 Trae SOLO 多账号签到', '\n'.join(out))


if __name__ == '__main__':
    main()
