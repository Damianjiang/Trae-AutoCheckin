"""项目目录约定：配置放 config/，运行状态与缓存放 data/，日志放 logs/。

旧版本把 .trae_*.json / trae_gui_config.json 散落在仓库根目录，这里统一收拢；
首次访问时若新位置没有文件、根目录又有旧文件，会自动迁移过去。
"""
import os
import shutil

ROOT = os.path.dirname(os.path.abspath(__file__))
CONFIG_DIR = os.path.join(ROOT, 'config')
DATA_DIR = os.path.join(ROOT, 'data')
LOG_DIR = os.path.join(ROOT, 'logs')
BACKUP_DIR = os.path.join(DATA_DIR, 'backups')

TRAE_CONFIG_NAME = 'trae_gui_config.json'
WORKBUDDY_CONFIG_NAME = 'workbuddy_gui_config.json'


def ensure_dir(path):
    os.makedirs(path, exist_ok=True)
    return path


def ensure_layout():
    ensure_dir(CONFIG_DIR)
    ensure_dir(DATA_DIR)
    ensure_dir(LOG_DIR)
    return ROOT


def migrate_legacy_file(legacy_name, target):
    """根目录旧文件还在、新位置没有时搬过去；新位置已有则保留新文件。"""
    legacy = os.path.join(ROOT, legacy_name)
    if os.path.exists(target) or not os.path.isfile(legacy):
        return False
    ensure_dir(os.path.dirname(target))
    try:
        shutil.move(legacy, target)
        return True
    except Exception:
        return False


def migrate_legacy_dir(legacy_name, target):
    legacy = os.path.join(ROOT, legacy_name)
    if os.path.exists(target) or not os.path.isdir(legacy):
        return False
    ensure_dir(os.path.dirname(target))
    try:
        shutil.move(legacy, target)
        return True
    except Exception:
        return False


def config_path(name, legacy_name=None):
    ensure_layout()
    target = os.path.join(CONFIG_DIR, name)
    if legacy_name:
        migrate_legacy_file(legacy_name, target)
    return target


def data_path(name, legacy_name=None):
    ensure_layout()
    target = os.path.join(DATA_DIR, name)
    if legacy_name:
        migrate_legacy_file(legacy_name, target)
    return target


def trae_config_file():
    return config_path(TRAE_CONFIG_NAME, 'trae_gui_config.json')


def workbuddy_config_file():
    return config_path(WORKBUDDY_CONFIG_NAME)


def trae_state_file():
    return data_path('trae_checkin_state.json', '.trae_checkin_state.json')


def trae_token_cache_file():
    return data_path('trae_token_cache.json', '.trae_token_cache.json')


def trae_device_ids_file():
    return data_path('trae_device_ids.json', '.trae_device_ids.json')


def trae_checkin_devices_file():
    return data_path('trae_checkin_devices.json', '.trae_checkin_devices.json')


def trae_oauth_devices_file():
    return data_path('trae_oauth_devices.json', '.trae_oauth_devices.json')


def trae_switch_backups_dir():
    ensure_layout()
    target = os.path.join(BACKUP_DIR, 'trae_switch')
    migrate_legacy_dir('.trae_switch_backups', target)
    return target


def trae_profiles_dir():
    ensure_layout()
    target = os.path.join(DATA_DIR, 'trae_profiles')
    migrate_legacy_dir('.trae_profiles', target)
    return target


def workbuddy_state_file():
    return data_path('workbuddy_checkin_state.json')


def workbuddy_token_cache_file():
    return data_path('workbuddy_token_cache.json')


def workbuddy_backups_dir():
    ensure_layout()
    return os.path.join(BACKUP_DIR, 'workbuddy')


def daemon_lock_file():
    return data_path('trae_daemon.lock', '.trae_daemon.lock')


def api_events_file():
    ensure_layout()
    return os.path.join(LOG_DIR, 'api_events.jsonl')


def webui_auth_file():
    return data_path('worktrae_webui.json')


ensure_layout()
