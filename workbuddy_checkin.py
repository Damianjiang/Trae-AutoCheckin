#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WorkBuddy 每日自动签到（国内版 + 国际版，多账号），零第三方依赖。

流程对齐客户端与开源实现：
  1. 查签到活动状态（只读）
  2. 活动开启且今天没签，才 POST daily-checkin
  3. 回查 today_checked_in 确认到账
  4. 签到前后各查一次积分余额，给出「签到前 → 签到后（变动）」

用法：
    python workbuddy_checkin.py                # 用 config/workbuddy_gui_config.json
    WORKBUDDY_CONFIG='{"accounts":[...]}' python workbuddy_checkin.py
    python workbuddy_checkin.py --check        # 只查状态与余额，不领奖励
"""
import json
import os
import sys
import time
import urllib.request

import paths
import secure_store
import workbuddy_client as wb

RESULT_PREFIX = '@@RESULT@@'
BAD_STATUS = ('待重试', '失败', '异常', '未开放', '鉴权失败')
QYWX_URL = 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key='
PUSHPLUS_URL = 'https://www.pushplus.plus/send'


def bj():
    return wb.bj_now().strftime('%H:%M:%S')


def today_str():
    return wb.today_str()


def acct_key(acc):
    """与面板 acct_key 保持一致：区域|uid（避免国内/国际撞 uid），无 uid 用名称。"""
    uid = str(acc.get('uid') or '').strip()
    region = acc.get('region') or wb.region_of(acc.get('domain'))
    if uid:
        return '%s|%s' % (region, uid)
    return str(acc.get('name') or '').strip() or wb.account_identity(acc) or 'default'


def load_accounts():
    raw = os.environ.get('WORKBUDDY_CONFIG', '').strip()
    cfg = {}
    if raw:
        try:
            cfg = json.loads(raw)
        except Exception as exc:
            print('❌ [配置] WORKBUDDY_CONFIG 不是合法 JSON：%s' % exc, file=sys.stderr)
            return [], {}
    else:
        path = paths.workbuddy_config_file()
        if os.path.isfile(path):
            try:
                cfg = secure_store.load_config_file(path, {})
            except Exception as exc:
                print('⚠️ 读取 %s 失败：%s' % (path, exc), file=sys.stderr)
    accounts = [dict(a) for a in (cfg.get('accounts') or []) if isinstance(a, dict)]
    accounts = [a for a in accounts if a.get('enabled', True) and (
        a.get('accessToken') or a.get('refreshToken'))]
    if not accounts and not raw and not cfg.get('accounts'):
        local, errs = wb.read_local_accounts()
        accounts = local
        if errs and not local:
            print('⚠️ ' + '；'.join(errs), file=sys.stderr)
    return accounts, cfg


def load_state():
    path = paths.workbuddy_state_file()
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            state = json.load(fh)
    except Exception:
        state = {}
    if not isinstance(state, dict) or str(state.get('date') or '') != today_str():
        return {'date': today_str(), 'done': {}}
    if not isinstance(state.get('done'), dict):
        state['done'] = {}
    return state


def save_state(state):
    path = paths.workbuddy_state_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(state, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except Exception:
        pass


def mark_done(state, key, info):
    state.setdefault('done', {})[key] = info
    save_state(state)


def _retryable(message):
    text = str(message or '')
    return any(word in text for word in ('连不上', 'http 5', 'http 429', '非 JSON', 'timeout', 'timed out'))


def _fmt_credits(value):
    try:
        return '{:,.2f}'.format(float(value))
    except Exception:
        return str(value)


def _to_int(value, default=0):
    try:
        if value in (None, ''):
            return default
        return int(float(value))
    except Exception:
        return default


def _to_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or '').strip().lower() in ('true', '1', 'yes', 'ok')


def credit_change_text(before, after, delta, gained=None):
    """只按真实余额变动描述结果，不把活动每日额度当作本轮新增积分。"""
    parts = []
    if before is not None and after is not None:
        change = delta if delta is not None else round(float(after) - float(before), 2)
        parts.append('积分 %s → %s（%+.2f）' % (
            _fmt_credits(before), _fmt_credits(after), float(change)))
    elif after is not None:
        parts.append('当前积分 %s' % _fmt_credits(after))
    elif before is not None:
        parts.append('积分 %s' % _fmt_credits(before))
    elif gained:
        parts.append('接口发放 +%s 积分' % gained)
    return '，'.join(parts)


def _emit(result, lines):
    icon = result.get('icon') or '•'
    line = '%s [%s] %s：%s' % (icon, result.get('status'), result.get('name'),
                               result.get('detail'))
    print(line)
    lines.append(line)
    record = {k: v for k, v in result.items() if not k.startswith('_')}
    record['ok'] = result.get('status') in ('签到成功', '已签到')
    payload = json.dumps(record, ensure_ascii=False, sort_keys=True)
    print('%s %s' % (RESULT_PREFIX, payload))


def _base_result(acc, name):
    return {
        'name': name,
        'uid': str(acc.get('uid') or '-'),
        'uin': str(acc.get('uin') or ''),
        'region': acc.get('region') or wb.region_of(acc.get('domain')),
        'regionLabel': wb.region_label(acc.get('region') or wb.region_of(acc.get('domain'))),
        'icon': '❌',
        'status': '失败',
        'credits': '-',
        'creditsBefore': None,
        'creditsAfter': None,
        'creditsDelta': None,
        'gained': None,
        'streakDays': None,
        'detail': '',
    }


def check_one(acc, cache, dry_run=False):
    name = wb.account_name(acc)
    region_label = wb.region_label(acc.get('region') or wb.region_of(acc.get('domain')))
    result = _base_result(acc, name)
    print('')
    print('── 🧭 %s（%s）──' % (name, region_label))

    ok, msg = wb.ensure_access_token(acc, cache)
    if not ok:
        result.update(icon='🔑', status='鉴权失败', detail='登录态不可用：%s' % msg)
        return result

    before = wb.fetch_credits(acc, cache)
    if before is not None:
        result['creditsBefore'] = round(float(before), 2)

    try:
        status = wb.checkin_status(acc)
    except wb.UnauthorizedError as exc:
        ok, msg = wb.refresh_account(acc)
        if ok:
            wb._cache_put(acc, cache)
            before = wb.fetch_credits(acc, cache)
            if before is not None:
                result['creditsBefore'] = round(float(before), 2)
            try:
                status = wb.checkin_status(acc)
            except Exception as exc2:
                text = str(exc2)
                retry = _retryable(text)
                result.update(icon='⏳' if retry else '❌',
                              status='待重试' if retry else '失败',
                              detail='状态查询失败：%s' % text[:120])
                return result
        else:
            result.update(icon='🔑', status='鉴权失败',
                          detail='%s；自动续期失败：%s' % (exc, msg))
            return result
    except Exception as exc:
        text = str(exc)
        retry = _retryable(text)
        result.update(icon='⏳' if retry else '❌',
                      status='待重试' if retry else '失败',
                      detail='状态查询失败：%s' % text[:120])
        return result

    active = _to_bool(status.get('active'))
    today_done = _to_bool(status.get('today_checked_in'))
    daily_credit = _to_int(status.get('daily_credit'))
    today_credit = _to_int(status.get('today_credit') or daily_credit)
    streak = status.get('streak_days')
    print('📊 [状态] 活动开启: %s   今日已签: %s   今日积分: %s   连签: %s 天'
          % (active, today_done, daily_credit, streak))

    if dry_run:
        after = before
        result.update(
            icon='☑️' if today_done else '⏳',
            status='已签到' if today_done else '待签到',
            credits=after if after is not None else '-',
            creditsAfter=round(float(after), 2) if after is not None else None,
            streakDays=streak,
            detail='活动开启=%s，今日已签=%s，今日积分=%s，当前积分=%s' % (
                active, today_done, daily_credit,
                _fmt_credits(after) if after is not None else '未知'))
        return result

    if not active:
        result.update(icon='🚫', status='未开放', credits=before if before is not None else '-',
                      creditsAfter=round(float(before), 2) if before is not None else None,
                      detail='当前没有进行中的签到活动（今日无活动）')
        return result

    if today_done:
        after = wb.fetch_credits(acc, cache)
        if after is None:
            after = before
        result.update(icon='☑️', status='已签到',
                      credits=round(float(after), 2) if after is not None else '-',
                      creditsBefore=None,
                      creditsAfter=round(float(after), 2) if after is not None else None,
                      creditsDelta=None,
                      streakDays=streak,
                      gained=None,
                      detail='今日已签到（连签 %s 天），%s' % (
                          streak if streak is not None else '-',
                          credit_change_text(None, after, None, None) or '积分未知'))
        return result

    # 真正领取
    try:
        answer = wb.claim_daily(acc)
    except wb.UnauthorizedError:
        ok, msg = wb.refresh_account(acc)
        if not ok:
            result.update(icon='🔑', status='鉴权失败',
                          detail='签到被拒且自动续期失败：%s' % msg)
            return result
        wb._cache_put(acc, cache)
        before = wb.fetch_credits(acc, cache)
        if before is not None:
            result['creditsBefore'] = round(float(before), 2)
        try:
            answer = wb.claim_daily(acc)
        except Exception as exc:
            text = str(exc)
            retry = _retryable(text)
            result.update(icon='⏳' if retry else '❌',
                          status='待重试' if retry else '失败',
                          detail='签到请求失败：%s' % text[:120])
            return result
    except Exception as exc:
        text = str(exc)
        retry = _retryable(text)
        result.update(icon='⏳' if retry else '❌',
                      status='待重试' if retry else '失败',
                      detail='签到请求失败：%s' % text[:120])
        return result

    code = answer.code
    msg = answer.msg or '上游未说明'
    claim_data = wb.unwrap_data(answer.data)
    if code in (0, 200):
        # 回查确认到账，不盲信领取接口返回
        confirmed = True
        try:
            verify = wb.checkin_status(acc)
            confirmed = _to_bool(verify.get('today_checked_in'))
            if verify.get('streak_days') is not None:
                streak = verify.get('streak_days')
        except Exception:
            confirmed = False
        if not confirmed:
            result.update(icon='⏳', status='待重试',
                          detail='领取接口返回成功，但回查未确认今日已签，下轮自动重试')
            return result
        after = wb.fetch_credits(acc, cache)
        gained = _to_int(claim_data.get('credit') or claim_data.get('Credit')
                         or daily_credit or today_credit)
        delta = None
        if before is not None and after is not None:
            delta = round(float(after) - float(before), 2)
        result.update(
            icon='🎉', status='签到成功',
            credits=round(float(after), 2) if after is not None else (
                round(float(before), 2) if before is not None else '-'),
            creditsAfter=round(float(after), 2) if after is not None else None,
            creditsDelta=delta,
            gained=gained or None,
            streakDays=streak,
            detail='签到成功，%s' % (credit_change_text(
                before, after, delta, gained or None) or '积分未知'))
        return result
    if code in (1001, 10001) or any(word in msg for word in ('已签到', '明天再来')):
        after = wb.fetch_credits(acc, cache)
        if after is None:
            after = before
        result.update(icon='☑️', status='已签到',
                      credits=round(float(after), 2) if after is not None else '-',
                      creditsBefore=None,
                      creditsAfter=round(float(after), 2) if after is not None else None,
                      creditsDelta=None,
                      streakDays=streak,
                      gained=None,
                      detail='今日已签到（code %s），%s' % (
                          code,
                          credit_change_text(None, after, None, None) or '积分未知'))
        return result
    if code in (1002, 10002, 1003, 10003) or any(
            word in msg for word in ('不可参与', '不能参与', '无资格', '已结束', '未开启')):
        result.update(icon='🚫', status='未开放', credits=before if before is not None else '-',
                      creditsAfter=round(float(before), 2) if before is not None else None,
                      detail='本次签到不可用（code=%s）：%s' % (code, msg))
        return result
    if answer.http in (403, 429):
        result.update(icon='⏳', status='待重试',
                      detail='签到请求被限流/网关拒绝（http %s）：%s' % (answer.http, msg))
        return result
    result.update(icon='❌', status='失败', detail='签到失败（code=%s）：%s' % (code, msg))
    return result


def push_text(text, title):
    cfg = {}
    try:
        cfg_path = paths.workbuddy_config_file()
        if os.path.isfile(cfg_path):
            cfg = secure_store.load_config_file(cfg_path, {})
    except Exception:
        cfg = {}
    push = cfg.get('push') if isinstance(cfg.get('push'), dict) else {}
    qywx = (os.environ.get('QYWX_TOKEN') or push.get('qywxToken') or '').strip()
    plus = (os.environ.get('PLUSPLUS_TOKEN') or push.get('plusplusToken') or '').strip()
    if qywx:
        try:
            body = ((title + '\n') if title else '') + text
            raw = body.encode('utf-8')
            if len(raw) > 2000:
                body = raw[:2000].decode('utf-8', 'ignore')
            url = QYWX_URL + qywx.split('key=')[-1].strip()
            req = urllib.request.Request(url, data=json.dumps({
                'msgtype': 'text', 'text': {'content': body}}).encode('utf-8'),
                headers={'Content-Type': 'application/json'})
            res = json.loads(urllib.request.urlopen(req, timeout=10).read().decode('utf-8'))
            ok = res.get('errcode') == 0
            print('%s [企业微信] 推送%s' % ('✅' if ok else '❌', '成功' if ok else '失败'))
        except Exception as exc:
            print('❌ [企业微信] 推送异常: %s' % exc)
    if plus:
        try:
            req = urllib.request.Request(PUSHPLUS_URL, data=json.dumps({
                'token': plus, 'title': title, 'content': text, 'template': 'txt'}).encode('utf-8'),
                headers={'Content-Type': 'application/json'}, method='POST')
            urllib.request.urlopen(req, timeout=10)
            print('✅ [PushPlus] 推送成功')
        except Exception as exc:
            print('❌ [PushPlus] 推送失败: %s' % exc)


def main():
    dry_run = '--check' in sys.argv or '--check-only' in sys.argv
    accounts, cfg = load_accounts()
    if not accounts:
        print('❌ 没有可用的 WorkBuddy 账号：先在客户端登录后点「读取本机账号」，或手填凭据。')
        return 1
    state = load_state()
    cache = wb.load_cache()
    wb.apply_cache(accounts, cache)
    print('🧭 WorkBuddy 签到开始（%s），账号 %d 个' % (bj(), len(accounts)))
    results, lines = [], []
    for idx, acc in enumerate(accounts):
        key = acct_key(acc)
        rec = (state.get('done') or {}).get(key)
        if rec and not dry_run:
            name = wb.account_name(acc)
            # 本地 state 只是加速标记，汇报前必须回查上游实时签到状态与积分：
            # 已签过就直接说「今日已签到」，绝不把上一轮的积分变动/发放数当本轮新增
            live_status = None
            live_credits = None
            try:
                live_status = wb.checkin_status(acc)
                live_credits = wb.fetch_credits(acc, cache)
            except wb.UnauthorizedError:
                ok, msg = wb.refresh_account(acc)
                if ok:
                    wb._cache_put(acc, cache)
                    try:
                        live_status = wb.checkin_status(acc)
                        live_credits = wb.fetch_credits(acc, cache)
                    except Exception:                # noqa: BLE001
                        live_status = None
            except Exception:                        # noqa: BLE001
                live_status = None
            if live_status is not None:
                active = _to_bool(live_status.get('active'))
                done_today = _to_bool(live_status.get('today_checked_in'))
                after = live_credits
                if not active:
                    result = _base_result(acc, name)
                    result.update(icon='🚫', status='未开放',
                                  credits=round(float(after), 2) if after is not None else '-',
                                  creditsAfter=round(float(after), 2) if after is not None else None,
                                  detail='当前没有进行中的签到活动（今日无活动），%s' % (
                                      credit_change_text(None, after, None, None) or '积分未知'))
                    _emit(result, lines)
                    results.append(result)
                    continue
                if done_today:
                    streak = live_status.get('streak_days')
                    result = _base_result(acc, name)
                    result.update(icon='☑️', status='已签到',
                                  credits=round(float(after), 2) if after is not None else '-',
                                  creditsAfter=round(float(after), 2) if after is not None else None,
                                  streakDays=streak,
                                  detail='今日已签到（连签 %s 天，%s已完成），%s' % (
                                      streak if streak is not None else '-',
                                      rec.get('at') or '-',
                                      credit_change_text(None, after, None, None) or '积分未知'))
                    if after is not None:
                        rec = dict(rec)
                        rec['credits'] = round(float(after), 2)
                        rec['creditsAfter'] = round(float(after), 2)
                        mark_done(state, key, rec)
                    _emit(result, lines)
                    results.append(result)
                    continue
        if idx > 0:
            time.sleep(1.0)
        try:
            result = check_one(acc, cache, dry_run=dry_run)
        except Exception as exc:                             # noqa: BLE001
            result = _base_result(acc, wb.account_name(acc))
            result.update(icon='❌', status='异常', detail=str(exc))
        if not dry_run and result.get('status') in ('签到成功', '已签到', '未开放'):
            mark_done(state, key, {
                'status': result.get('status'),
                'credits': result.get('credits'),
                'creditsBefore': result.get('creditsBefore'),
                'creditsAfter': result.get('creditsAfter'),
                'creditsDelta': result.get('creditsDelta'),
                'gained': result.get('gained'),
                'streakDays': result.get('streakDays'),
                'at': bj(),
            })
            if result.get('status') in ('签到成功', '已签到'):
                for item in accounts:
                    if item is acc:
                        item['credits'] = result.get('credits')
                        item['creditsDate'] = today_str()
        _emit(result, lines)
        results.append(result)
        wb.save_cache(cache)

    ok_n = sum(1 for r in results if r.get('status') == '签到成功')
    already_n = sum(1 for r in results if r.get('status') == '已签到')
    inactive_n = sum(1 for r in results if r.get('status') == '未开放')
    bad_n = sum(1 for r in results if r.get('status') in BAD_STATUS and r.get('status') != '未开放')
    print('')
    print('🏁 WorkBuddy 签到完成：✅ 成功 %d  ☑️ 已签 %d  🚫 未开放/不可用 %d  ❌ 失败/待重试 %d'
          % (ok_n, already_n, inactive_n, bad_n))
    if results:
        summary = ['🧭 WorkBuddy 签到结果（%s）' % bj()]
        summary.extend(lines)
        push_text('\n'.join(summary), '🧭 WorkBuddy 自动签到')
    return 0


if __name__ == '__main__':
    sys.exit(main())
