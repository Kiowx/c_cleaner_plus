# -*- coding: utf-8 -*-
"""
C盘强力清理工具 v0.8.6
PySide6 + PySide6-Fluent-Widgets (Fluent2 UI)
包含：常规清理(支持拖拽排序与自定义规则)、大文件扫描、重复文件、空文件夹、无效快捷方式等
"""

import os, sys, time, ctypes, threading, subprocess, queue, json, winreg, re, heapq, shutil
from . import cleaner_core, estimation
from .maintenance_ui import PreviewDialog, ReviewPackDialog, MaintenancePage
from .checkup_ui import CheckupPage, open_tool
from collections import Counter, defaultdict
from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal, QObject, QPoint, QRect, QRectF, QMetaObject, Slot, QFileInfo, QSize, QTimer, QAbstractTableModel, QModelIndex, QEvent, QMimeData, QLocale
from PySide6.QtGui import QFont, QFontMetrics, QIcon, QColor, QPainter, QDrag, QPixmap, QRegion, QTextCursor, QAction
from qfluentwidgets import isDarkTheme, themeColor, qconfig
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QAbstractItemView, QTableWidgetItem, QStyledItemDelegate,
    QTreeWidget, QTreeWidgetItem, QHeaderView,
    QFileIconProvider, QFileDialog, QLabel, QSystemTrayIcon, QMenu, QInputDialog, QSizePolicy
)

from qfluentwidgets import (
    FluentIcon as FIF,
    setTheme, Theme, setThemeColor, setFontFamilies, setFont, getFont,
    NavigationItemPosition, MSFluentWindow, NavigationInterface, NavigationBar,
    PushButton, PrimaryPushButton, ComboBox, SwitchButton,
    CheckBox, SpinBox, ProgressBar,
    TitleLabel, CaptionLabel, StrongBodyLabel, BodyLabel,
    IconWidget, TableWidget, TableView, TextEdit, CardWidget,
    RoundMenu, MenuAnimationType, Action, MessageBox, InfoBar, InfoBarPosition, ScrollArea,
    SearchLineEdit, MessageBoxBase, LineEdit, ToolButton, TransparentPushButton, TransparentToolButton, SegmentedWidget
)
from qfluentwidgets.common.router import qrouter

_FluentMessageBox = MessageBox
_FluentInfoBar = InfoBar

def _urlopen(url, timeout):
    from urllib.request import urlopen

    return urlopen(url, timeout=timeout)

def _runtime_i18n_host(parent):
    if parent is None:
        return None
    if hasattr(parent, "tr_text") and hasattr(parent, "language_pack"):
        return parent
    try:
        win = parent.window()
        if hasattr(win, "tr_text") and hasattr(win, "language_pack"):
            return win
    except Exception:
        pass
    return None

def _runtime_tr(parent, text):
    if text is None:
        return text
    raw = str(text)
    host = _runtime_i18n_host(parent)
    pack = getattr(host, "language_pack", None)
    if not pack:
        return raw
    if getattr(host, "_runtime_i18n_pack_ref", None) is not pack:
        try:
            host._runtime_i18n_pack_ref = pack
            host._runtime_i18n_keys = None
            host._runtime_i18n_cache = {}
        except Exception:
            pass
    cache = getattr(host, "_runtime_i18n_cache", None)
    if isinstance(cache, dict) and raw in cache:
        return cache[raw]
    exact = pack.get(raw)
    if exact is not None:
        result = str(exact)
        if isinstance(cache, dict):
            cache[raw] = result
        return result
    if not re.search(r"[\u4e00-\u9fff]", raw):
        return raw
    if re.search(r"[A-Za-z]:\\|\\\\|/", raw):
        return raw
    translated = raw
    keys = getattr(host, "_runtime_i18n_keys", None)
    if keys is None:
        keys = sorted(
            (key for key in pack if isinstance(key, str) and re.search(r"[\u4e00-\u9fff]", key)),
            key=len,
            reverse=True,
        )
        try:
            host._runtime_i18n_keys = keys
        except Exception:
            pass
    for key in keys:
        if len(key) >= 3 and key in translated:
            translated = translated.replace(key, str(pack.get(key, key)))
    if isinstance(cache, dict):
        if len(cache) >= 2048:
            cache.clear()
        cache[raw] = translated
    return translated

def MessageBox(title, content, parent=None, *args, **kwargs):
    return _FluentMessageBox(
        _runtime_tr(parent, title),
        _runtime_tr(parent, content),
        parent,
        *args,
        **kwargs,
    )

class _RuntimeInfoBar:
    def __init__(self, wrapped):
        self._wrapped = wrapped

    def __getattr__(self, name):
        return getattr(self._wrapped, name)

    def _call(self, name, *args, **kwargs):
        parent = kwargs.get("parent")
        if parent is None and len(args) >= 3 and isinstance(args[2], QWidget):
            parent = args[2]
        items = list(args)
        if len(items) >= 1:
            items[0] = _runtime_tr(parent, items[0])
        if len(items) >= 2:
            items[1] = _runtime_tr(parent, items[1])
        return getattr(self._wrapped, name)(*items, **kwargs)

    def success(self, *args, **kwargs):
        return self._call("success", *args, **kwargs)

    def warning(self, *args, **kwargs):
        return self._call("warning", *args, **kwargs)

    def error(self, *args, **kwargs):
        return self._call("error", *args, **kwargs)

    def info(self, *args, **kwargs):
        return self._call("info", *args, **kwargs)

InfoBar = _RuntimeInfoBar(_FluentInfoBar)

# ══════════════════════════════════════════════════════════
#  版本与更新配置
# ══════════════════════════════════════════════════════════
CURRENT_VERSION = "0.8.6"
UPDATE_JSON_URL = "https://gitee.com/kio0/c_cleaner_plus/raw/master/update.json"
APP_SCHEDULED_TASK_PREFIX = "C盘强力清理工具 - "
APP_AUTOSTART_TASK_NAME = "C盘强力清理工具 开机自启"
SCHED_S_TASK_HAS_NOT_RUN = 0x00041303
SIDEBAR_STYLE_LABELS = {
    "horizontal": "横向",
    "vertical": "纵向"
}
THEME_MODE_LABELS = {
    "auto": "跟随系统",
    "light": "浅色",
    "dark": "深色"
}
LANGUAGE_MODE_LABELS = {
    "auto": "跟随系统",
    "zh_cn": "简体中文",
    "en_us": "English"
}
LANGUAGE_MANIFEST_URL = "https://raw.githubusercontent.com/Kiowx/c_cleaner_plus/refs/heads/main/i18n/manifest.json"
LANGUAGE_PACK_URLS = {}

from qfluentwidgets.components.widgets.table_view import TableItemDelegate

SESSION_LOG_MAX_LINES = 1200
_session_log_lines = []
_session_log_lock = threading.Lock()
_sampled_error_counts = {}
_sampled_error_lock = threading.Lock()
_memory_trim_lock = threading.Lock()
_last_memory_trim_ts = 0.0
MEMORY_TRIM_COOLDOWN_SEC = 8.0

def source_root_dir():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def source_entry_point():
    return os.path.join(source_root_dir(), "main.py")


def resource_path(relative_path):
    if getattr(sys, '_MEIPASS', None): return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(source_root_dir(), relative_path)

def append_session_log_line(text):
    line = str(text or "").rstrip()
    if not line:
        return
    with _session_log_lock:
        _session_log_lines.append(line)
        overflow = len(_session_log_lines) - SESSION_LOG_MAX_LINES
        if overflow > 0:
            del _session_log_lines[:overflow]

def get_session_log_text():
    with _session_log_lock:
        return "\n".join(_session_log_lines)

def format_exception_text(e):
    return f"{type(e).__name__}: {e}"

def log_background_error(context, e):
    line = f"[{time.strftime('%H:%M:%S')}] [{context}] {format_exception_text(e)}"
    append_session_log_line(line)
    print(line, file=sys.stderr)

def log_sampled_background_error(context, e, limit=6):
    key = str(context or "").strip() or "后台异常"
    with _sampled_error_lock:
        count = _sampled_error_counts.get(key, 0)
        _sampled_error_counts[key] = count + 1
        should_log = count < max(1, int(limit))
    if should_log:
        log_background_error(key, e)

def trim_process_memory(force=False):
    import gc

    global _last_memory_trim_ts
    with _memory_trim_lock:
        now = time.time()
        if not force and (now - _last_memory_trim_ts) < MEMORY_TRIM_COOLDOWN_SEC:
            return False
        _last_memory_trim_ts = now

    try:
        gc.collect()
        handle = ctypes.windll.kernel32.GetCurrentProcess()
        ctypes.windll.psapi.EmptyWorkingSet(handle)
        return True
    except Exception as e:
        log_sampled_background_error("内存压缩", e, limit=3)
        return False

def append_error_sample(errors, message, limit=8):
    if len(errors) < limit:
        errors.append(message)

def emit_error_summary(log_fn, prefix, errors, total_count):
    for msg in errors:
        log_fn(f"[{prefix}] {msg}")
    extra = max(0, int(total_count or 0) - len(errors))
    if extra > 0:
        log_fn(f"[{prefix}] 另有 {extra} 条异常未展开")

def write_text_file_atomic(path, text, encoding="utf-8", durable=False):
    import tempfile

    target = os.path.abspath(os.path.expandvars(path))
    parent = os.path.dirname(target)
    if parent:
        os.makedirs(parent, exist_ok=True)

    fd = None
    tmp_path = ""
    try:
        fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".tmp", dir=parent or None, text=True)
        try:
            with os.fdopen(fd, "w", encoding=encoding, newline="") as f:
                f.write(text)
                f.flush()
                if durable:
                    os.fsync(f.fileno())
            os.replace(tmp_path, target)
        finally:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
    except Exception:
        if tmp_path:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise

def write_json_file_atomic(path, payload, ensure_ascii=False, indent=2, durable=False):
    text = json.dumps(payload, ensure_ascii=ensure_ascii, indent=indent)
    write_text_file_atomic(path, text, encoding="utf-8", durable=durable)

def read_json_file(path, default=None, expected_type=None, log_context="读取 JSON"):
    fallback = default() if callable(default) else default
    try:
        if not path or not os.path.exists(path):
            return fallback
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        if expected_type is not None and not isinstance(payload, expected_type):
            return fallback
        return payload
    except Exception as e:
        log_background_error(log_context, e)
        return fallback

def scheduled_preset_path(config_dir=None):
    base_dir = os.path.abspath(os.path.expandvars(config_dir or get_runtime_config_dir()))
    return os.path.join(base_dir, "scheduled_task_presets.json")

def load_scheduled_task_presets(config_dir=None):
    path = scheduled_preset_path(config_dir)
    return read_json_file(path, default={}, expected_type=dict, log_context="读取定时任务预设失败")

def save_scheduled_task_presets(presets, config_dir=None):
    path = scheduled_preset_path(config_dir)
    try:
        write_json_file_atomic(path, presets if isinstance(presets, dict) else {}, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        log_background_error("保存定时任务预设失败", e)
        return False

def get_scheduled_task_preset(task_name, config_dir=None):
    full_name = _normalize_task_name(task_name)
    presets = load_scheduled_task_presets(config_dir)
    preset = presets.get(full_name)
    return preset if isinstance(preset, dict) else {}

def set_scheduled_task_preset(task_name, preset, config_dir=None):
    full_name = _normalize_task_name(task_name)
    presets = load_scheduled_task_presets(config_dir)
    if preset:
        presets[full_name] = preset
    else:
        presets.pop(full_name, None)
    return save_scheduled_task_presets(presets, config_dir)

def delete_scheduled_task_preset(task_name, config_dir=None):
    full_name = _normalize_task_name(task_name)
    presets = load_scheduled_task_presets(config_dir)
    if full_name in presets:
        presets.pop(full_name, None)
        return save_scheduled_task_presets(presets, config_dir)
    return True

def _normalize_task_name(name):
    text = str(name or "").strip() or "自动常规清理"
    if text.startswith(APP_SCHEDULED_TASK_PREFIX):
        return text
    return APP_SCHEDULED_TASK_PREFIX + text

def _validate_schedule_time(time_text):
    text = str(time_text or "").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if not m:
        return ""
    hour = int(m.group(1))
    minute = int(m.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return ""
    return f"{hour:02d}:{minute:02d}"

def _get_background_python():
    exe = os.path.abspath(sys.executable)
    if getattr(sys, "frozen", False):
        return exe
    base = os.path.basename(exe).lower()
    if base == "python.exe":
        pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.exists(pyw):
            return pyw
    return exe

def build_app_launch_command(extra_args=None):
    if getattr(sys, "frozen", False):
        args = [os.path.abspath(sys.executable)]
    else:
        args = [_get_background_python(), source_entry_point()]
    if extra_args:
        args.extend(extra_args)
    return subprocess.list2cmdline(args)

def build_scheduled_clean_command(permanent_delete=True, features=None, task_name=""):
    if getattr(sys, "frozen", False):
        args = [os.path.abspath(sys.executable), "--scheduled-clean"]
    else:
        args = [_get_background_python(), source_entry_point(), "--scheduled-clean"]
    if task_name:
        args.extend(["--scheduled-task-name", _normalize_task_name(task_name)])
    if not permanent_delete:
        args.append("--scheduled-recycle")
    if features:
        for f in sorted(features):
            args.append(f"--feature-{f}")
    return subprocess.list2cmdline(args)

def _weekday_label_to_code(label):
    mapping = {
        "周一": "MON",
        "周二": "TUE",
        "周三": "WED",
        "周四": "THU",
        "周五": "FRI",
        "周六": "SAT",
        "周日": "SUN",
    }
    return mapping.get(str(label or "").strip(), "MON")

def scheduled_log_dir(config_dir):
    return os.path.join(config_dir, "scheduled_logs")

def _run_hidden_command(args):
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW
    )

def is_app_auto_start_enabled():
    result = _run_hidden_command(["schtasks", "/Query", "/TN", APP_AUTOSTART_TASK_NAME])
    return result.returncode == 0

def set_app_auto_start_enabled(enabled):
    if enabled:
        cmd = [
            "schtasks", "/Create",
            "/TN", APP_AUTOSTART_TASK_NAME,
            "/TR", build_app_launch_command(),
            "/SC", "ONLOGON",
            "/RL", "HIGHEST",
            "/F"
        ]
        result = _run_hidden_command(cmd)
        if result.returncode == 0:
            return True, "开机自启已开启"
    else:
        result = _run_hidden_command(["schtasks", "/Delete", "/TN", APP_AUTOSTART_TASK_NAME, "/F"])
        if result.returncode == 0:
            return True, "开机自启已关闭"

    err = (result.stderr or result.stdout or "").strip() or "未知错误"
    return False, err

def create_scheduled_clean_task(task_name, schedule_type, time_text="", weekday_label="周一", permanent_delete=True, features=None, schedule_interval=1):
    full_name = _normalize_task_name(task_name)
    command_text = build_scheduled_clean_command(permanent_delete=permanent_delete, features=features, task_name=full_name)
    cmd = ["schtasks", "/Create", "/TN", full_name, "/TR", command_text, "/RL", "HIGHEST", "/F"]
    try:
        interval = max(1, int(schedule_interval or 1))
    except Exception:
        interval = 1

    schedule_key = str(schedule_type or "").strip().lower()
    if schedule_key == "daily":
        valid_time = _validate_schedule_time(time_text)
        if not valid_time:
            return False, "每日任务需要填写有效时间（HH:MM）", full_name
        cmd.extend(["/SC", "DAILY", "/MO", str(interval), "/ST", valid_time])
    elif schedule_key == "weekly":
        valid_time = _validate_schedule_time(time_text)
        if not valid_time:
            return False, "每周任务需要填写有效时间（HH:MM）", full_name
        cmd.extend(["/SC", "WEEKLY", "/MO", str(interval), "/D", _weekday_label_to_code(weekday_label), "/ST", valid_time])
    elif schedule_key == "hourly":
        valid_time = _validate_schedule_time(time_text)
        if not valid_time:
            return False, "每小时任务需要填写有效起始时间（HH:MM）", full_name
        cmd.extend(["/SC", "HOURLY", "/MO", str(interval), "/ST", valid_time])
    elif schedule_key == "minute":
        valid_time = _validate_schedule_time(time_text)
        if not valid_time:
            return False, "每分钟任务需要填写有效起始时间（HH:MM）", full_name
        cmd.extend(["/SC", "MINUTE", "/MO", str(interval), "/ST", valid_time])
    elif schedule_key == "logon":
        cmd.extend(["/SC", "ONLOGON"])
    else:
        return False, "不支持的任务触发方式", full_name

    result = _run_hidden_command(cmd)
    if result.returncode == 0:
        return True, "定时任务创建成功", full_name
    err = (result.stderr or result.stdout or "").strip() or "未知错误"
    return False, err, full_name

def delete_scheduled_app_task(task_name):
    full_name = _normalize_task_name(task_name)
    result = _run_hidden_command(["schtasks", "/Delete", "/TN", full_name, "/F"])
    if result.returncode == 0:
        return True, "定时任务已删除"
    err = (result.stderr or result.stdout or "").strip() or "未知错误"
    return False, err

def run_scheduled_app_task(task_name):
    full_name = _normalize_task_name(task_name)
    result = _run_hidden_command(["schtasks", "/Run", "/TN", full_name])
    if result.returncode == 0:
        return True, "定时任务已触发执行"
    err = (result.stderr or result.stdout or "").strip() or "未知错误"
    return False, err

def scheduled_task_result_code(value):
    try:
        if isinstance(value, str):
            value = int(value.strip(), 0)
        return int(value) & 0xFFFFFFFF
    except (TypeError, ValueError):
        return None

def scheduled_task_has_not_run(value):
    return scheduled_task_result_code(value) == SCHED_S_TASK_HAS_NOT_RUN

def normalize_scheduled_task_item(item):
    normalized = dict(item or {})
    if scheduled_task_has_not_run(normalized.get("LastTaskResult")):
        normalized["LastRunTime"] = ""
    return normalized

def format_scheduled_task_result(value):
    if scheduled_task_has_not_run(value):
        return "尚未运行"
    return str(value if value is not None else "").strip() or "未知"

def list_scheduled_app_tasks():
    prefix = APP_SCHEDULED_TASK_PREFIX.lower()
    try:
        import win32com.client
        service = win32com.client.Dispatch('Schedule.Service')
        service.Connect()
        folder = service.GetFolder('\\')
        tasks = folder.GetTasks(0)
        
        results = []
        for i in range(1, tasks.Count + 1):
            task = tasks.Item(i)
            name = task.Name
            if not name.lower().startswith(prefix):
                continue
                
            state_map = {1: "Disabled", 2: "Queued", 3: "Ready", 4: "Running"}
            state = state_map.get(task.State, "Unknown")

            def format_time(dt):
                try:
                    if not dt or dt.year < 1900:
                        return ""
                    return dt.strftime("%Y-%m-%d %H:%M")
                except Exception:
                    return ""

            next_run = format_time(task.NextRunTime)
            last_result = task.LastTaskResult
            last_run = "" if scheduled_task_has_not_run(last_result) else format_time(task.LastRunTime)
            
            triggers_list = []
            df = task.Definition
            for j in range(1, df.Triggers.Count + 1):
                tr = df.Triggers.Item(j)
                t_type = tr.Type
                cls = {
                    1: "MSFT_TaskDailyTrigger",
                    2: "MSFT_TaskWeeklyTrigger",
                    3: "MSFT_TaskMonthlyTrigger",
                    4: "MSFT_TaskMonthlyDOWTrigger",
                    5: "MSFT_TaskIdleTrigger",
                    6: "MSFT_TaskRegistrationTrigger",
                    7: "MSFT_TaskBootTrigger",
                    8: "MSFT_TaskLogonTrigger",
                    9: "MSFT_TaskSessionStateChangeTrigger",
                    11: "MSFT_TaskTimeTrigger"
                }.get(t_type, "Unknown")
                
                start_time = ""
                try:
                    boundary = tr.StartBoundary
                    if boundary:
                        m = re.search(r"T(\d{2}):(\d{2})", boundary)
                        if m:
                            start_time = f"{m.group(1)}:{m.group(2)}"
                except Exception:
                    pass
                    
                days = ""
                days_interval = 0
                weeks_interval = 0
                interval = ""
                
                try:
                    rep = tr.Repetition
                    if rep and rep.Interval:
                        interval = rep.Interval
                except Exception:
                    pass
                    
                if t_type == 1:
                    try:
                        days_interval = tr.DaysInterval
                    except Exception:
                        pass
                elif t_type == 2:
                    try:
                        weeks_interval = tr.WeeksInterval
                        mask = tr.DaysOfWeek
                        days_list = []
                        mask_map = [
                            (1, "Sunday"),
                            (2, "Monday"),
                            (4, "Tuesday"),
                            (8, "Wednesday"),
                            (16, "Thursday"),
                            (32, "Friday"),
                            (64, "Saturday")
                        ]
                        for m_val, m_name in mask_map:
                            if mask & m_val:
                                days_list.append(m_name)
                        days = ",".join(days_list)
                    except Exception:
                        pass
                        
                triggers_list.append({
                    "Class": cls,
                    "Start": start_time,
                    "Days": days,
                    "DaysInterval": days_interval,
                    "WeeksInterval": weeks_interval,
                    "Interval": interval
                })
                
            results.append(normalize_scheduled_task_item({
                "Name": name,
                "State": state,
                "NextRunTime": next_run,
                "LastRunTime": last_run,
                "LastTaskResult": last_result,
                "Triggers": triggers_list
            }))
        return results
    except Exception as e:
        log_sampled_background_error("COM读取定时任务失败，退回到PowerShell", e)

    prefix_esc = APP_SCHEDULED_TASK_PREFIX.replace("'", "''")
    ps_script = f"""
$tasks = Get-ScheduledTask -ErrorAction SilentlyContinue | Where-Object {{ $_.TaskName -like '{prefix_esc}*' }} | ForEach-Object {{
    $task = $_
    $info = Get-ScheduledTaskInfo -TaskName $task.TaskName -TaskPath $task.TaskPath -ErrorAction SilentlyContinue
    $triggers = @()
    foreach ($trigger in @($task.Triggers)) {{
        $cls = [string]$trigger.CimClass.CimClassName
        $start = ''
        try {{
            if ($trigger.StartBoundary) {{
                $start = ([datetime]$trigger.StartBoundary).ToString('HH:mm')
            }}
        }} catch {{}}
        $days = ''
        try {{
            if ($trigger.DaysOfWeek) {{
                $days = [string]$trigger.DaysOfWeek
            }}
        }} catch {{}}
        $daysInterval = ''
        try {{
            if ($trigger.DaysInterval) {{
                $daysInterval = [int]$trigger.DaysInterval
            }}
        }} catch {{}}
        $weeksInterval = ''
        try {{
            if ($trigger.WeeksInterval) {{
                $weeksInterval = [int]$trigger.WeeksInterval
            }}
        }} catch {{}}
        $interval = ''
        try {{
            if ($trigger.Repetition -and $trigger.Repetition.Interval) {{
                $interval = [string]$trigger.Repetition.Interval
            }}
        }} catch {{}}
        $triggers += [pscustomobject]@{{
            Class = $cls
            Start = $start
            Days = $days
            DaysInterval = $daysInterval
            WeeksInterval = $weeksInterval
            Interval = $interval
        }}
    }}
    [pscustomobject]@{{
        Name = $task.TaskName
        State = [string]$task.State
        NextRunTime = if ($info -and $info.NextRunTime -and $info.NextRunTime -gt [datetime]::MinValue) {{ $info.NextRunTime.ToString('yyyy-MM-dd HH:mm') }} else {{ '' }}
        LastRunTime = if ($info -and $info.LastRunTime -and $info.LastRunTime -gt [datetime]::MinValue) {{ $info.LastRunTime.ToString('yyyy-MM-dd HH:mm') }} else {{ '' }}
        LastTaskResult = if ($info) {{ [int]$info.LastTaskResult }} else {{ 0 }}
        Triggers = $triggers
    }}
}}
$tasks | Sort-Object Name | ConvertTo-Json -Compress -Depth 5
"""
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW
    )
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "").strip() or "无法读取定时任务列表")
    payload = result.stdout.strip()
    if not payload:
        return []
    data = json.loads(payload)
    if isinstance(data, dict):
        data = [data]
    return [normalize_scheduled_task_item(item) for item in data if isinstance(item, dict)]

def format_scheduled_trigger_text(triggers):
    if not isinstance(triggers, list):
        return "未知"
    parts = []
    day_map = {
        "Monday": "周一",
        "Tuesday": "周二",
        "Wednesday": "周三",
        "Thursday": "周四",
        "Friday": "周五",
        "Saturday": "周六",
        "Sunday": "周日",
    }

    def _format_repetition_interval(interval_text):
        text = str(interval_text or "").strip().upper()
        if not text:
            return ""
        m = re.fullmatch(r"P(?:0DT)?(?:(\d+)H)?(?:(\d+)M)?(?:0S)?", text)
        if not m:
            m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?", text)
        if not m:
            return ""
        hours = int(m.group(1) or 0)
        minutes = int(m.group(2) or 0)
        if hours and not minutes:
            return f"每 {hours} 小时"
        if minutes and not hours:
            return f"每 {minutes} 分钟"
        if hours and minutes:
            return f"每 {hours} 小时 {minutes} 分钟"
        return ""

    for trigger in triggers:
        if not isinstance(trigger, dict):
            continue
        cls = str(trigger.get("Class", "")).strip()
        start = str(trigger.get("Start", "")).strip()
        days = str(trigger.get("Days", "")).strip()
        days_interval = int(trigger.get("DaysInterval") or 0) if str(trigger.get("DaysInterval", "")).strip() else 0
        weeks_interval = int(trigger.get("WeeksInterval") or 0) if str(trigger.get("WeeksInterval", "")).strip() else 0
        interval = str(trigger.get("Interval", "")).strip().upper()
        repetition_text = _format_repetition_interval(interval)
        if repetition_text:
            parts.append(f"{repetition_text} {start}".strip() if start else repetition_text)
        elif cls == "MSFT_TaskDailyTrigger":
            prefix = "每天" if days_interval <= 1 else f"每 {days_interval} 天"
            parts.append(f"{prefix} {start}".strip() if start else prefix)
        elif cls == "MSFT_TaskWeeklyTrigger":
            day_text = day_map.get(days, days or "每周")
            prefix = "每周" if weeks_interval <= 1 else f"每 {weeks_interval} 周"
            parts.append(f"{prefix} {day_text} {start}".strip())
        elif cls == "MSFT_TaskLogonTrigger":
            parts.append("登录时")
        else:
            parts.append(start or cls or "未知")
    return "、".join(part for part in parts if part) or "未知"

def _normalize_version_text(version):
    if not version:
        return ""
    return str(version).strip().lstrip("vV")

def _is_prerelease(version):
    v = _normalize_version_text(version).lower()
    return bool(re.search(r"(alpha|beta|rc|test)", v))

def _version_key(version):
    v = _normalize_version_text(version).lower()
    if not v:
        return ((0, 0, 0), -1, 0)

    base_part, sep, pre_part = v.partition("-")
    nums = [int(x) for x in re.findall(r"\d+", base_part)]
    while len(nums) < 3:
        nums.append(0)
    nums = tuple(nums[:3])

    if not sep:
        return (nums, 3, 0)  # 稳定版权重最高

    pre = pre_part.strip()
    n_match = re.search(r"(\d+)", pre)
    n = int(n_match.group(1)) if n_match else 0
    if "alpha" in pre:
        rank = 0
    elif "beta" in pre:
        rank = 1
    elif "rc" in pre:
        rank = 2
    else:
        rank = 0
    return (nums, rank, n)

def _extract_relaxed_json_string(text, key):
    pattern = rf'"{re.escape(key)}"\s*:\s*"'
    m = re.search(pattern, text, re.S)
    if not m:
        return None

    i = m.end()
    buf = []
    escaped = False
    while i < len(text):
        ch = text[i]
        if escaped:
            buf.append(ch)
            escaped = False
            i += 1
            continue
        if ch == "\\":
            buf.append(ch)
            escaped = True
            i += 1
            continue
        if ch == '"':
            tail = text[i + 1:]
            if re.match(r"\s*(,|\})", tail, re.S):
                raw = "".join(buf)
                try:
                    return json.loads(f'"{raw}"')
                except Exception:
                    return raw.replace("\\n", "\n").replace('\\"', '"')
            # 宽松模式：把未转义的内部引号视为正文内容
            buf.append('\\"')
            i += 1
            continue
        buf.append(ch)
        i += 1
    return None

def _extract_relaxed_json_bool(text, key):
    m = re.search(rf'"{re.escape(key)}"\s*:\s*(true|false)', text, re.I | re.S)
    if not m:
        return None
    return m.group(1).lower() == "true"

def _load_update_payload(text):
    try:
        return json.loads(text)
    except Exception:
        # 兼容 update.json 中 changelog 混入未转义双引号的情况
        fallback = {}
        for key in ("version", "tag", "name", "url", "download_url", "download", "changelog", "notes", "desc"):
            val = _extract_relaxed_json_string(text, key)
            if val is not None:
                fallback[key] = val
        prerelease = _extract_relaxed_json_bool(text, "prerelease")
        if prerelease is not None:
            fallback["prerelease"] = prerelease
        return fallback if fallback else None

class FluentOnlyCheckDelegate(TableItemDelegate):
    def paint(self, painter, option, index):
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setClipping(True)
        painter.setClipRect(option.rect)
        option.rect.adjust(0, self.margin, 0, -self.margin)

        from qfluentwidgets.common.style_sheet import isDarkTheme
        isHover = self.hoverRow == index.row()
        isPressed = self.pressedRow == index.row()
        isAlternate = index.row() % 2 == 0 and self.parent().alternatingRowColors()
        isDark = isDarkTheme()
        c = 255 if isDark else 0
        
        target_alpha = 0
        if index.row() not in self.selectedRows:
            if isPressed: target_alpha = 9 if isDark else 6
            elif isHover: target_alpha = 12
            elif isAlternate: target_alpha = 5
        else:
            if isPressed: target_alpha = 15 if isDark else 9
            elif isHover: target_alpha = 25
            else: target_alpha = 17

        # Smooth alpha interpolation
        if not hasattr(self, "_animated_alphas"):
            self._animated_alphas = {}
        row = index.row()
        if row not in self._animated_alphas:
            self._animated_alphas[row] = float(target_alpha)
        
        curr = self._animated_alphas[row]
        diff = target_alpha - curr
        if abs(diff) > 0.1:
            step = diff / 6.0
            if abs(step) < 0.5:
                step = 0.5 if diff > 0 else -0.5
            curr = min(float(target_alpha), curr + step) if diff > 0 else max(float(target_alpha), curr + step)
            self._animated_alphas[row] = curr
            QTimer.singleShot(16, self.parent().viewport().update)
        else:
            self._animated_alphas[row] = float(target_alpha)
            curr = float(target_alpha)

        alpha = int(curr)

        if index.data(Qt.ItemDataRole.BackgroundRole): painter.setBrush(index.data(Qt.ItemDataRole.BackgroundRole))
        else: painter.setBrush(QColor(c, c, c, alpha))
        self._drawBackground(painter, option, index)

        if (index.row() in self.selectedRows and index.column() == 0 and self.parent().horizontalScrollBar().value() == 0):
            self._drawIndicator(painter, option, index)

        # Check for badge drawing
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "").strip()
        is_badge = False
        bg_color = None
        fg_color = None
        
        if text in ("系统", "System"):
            is_badge = True
            bg_color = QColor(254, 240, 240) if not isDark else QColor(74, 30, 30)
            fg_color = QColor(245, 108, 108) if not isDark else QColor(253, 156, 156)
        elif text in ("高风险", "High Risk") or "高风险" in text:
            is_badge = True
            bg_color = QColor(255, 248, 231) if not isDark else QColor(74, 52, 20)
            fg_color = QColor(217, 119, 6) if not isDark else QColor(245, 158, 11)
        elif text in ("未知", "Unknown"):
            is_badge = True
            bg_color = QColor(253, 246, 236) if not isDark else QColor(74, 48, 20)
            fg_color = QColor(230, 162, 60) if not isDark else QColor(245, 190, 100)
        elif text in ("外部", "External"):
            is_badge = True
            bg_color = QColor(236, 245, 255) if not isDark else QColor(20, 48, 74)
            fg_color = QColor(64, 158, 255) if not isDark else QColor(102, 177, 255)
        elif text in ("用户", "User", "常用", "Common", "常规", "Normal"):
            is_badge = True
            bg_color = QColor(240, 249, 235) if not isDark else QColor(24, 48, 24)
            fg_color = QColor(103, 194, 58) if not isDark else QColor(133, 206, 97)

        if is_badge:
            from PySide6.QtCore import QRect
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            font = painter.font()
            font.setBold(True)
            painter.setFont(font)
            fm = painter.fontMetrics()
            text_width = fm.horizontalAdvance(text)
            text_height = fm.height()
            
            badge_w = text_width + 16
            badge_h = text_height + 6
            cell_rect = option.rect
            badge_x = cell_rect.x() + (cell_rect.width() - badge_w) // 2
            badge_y = cell_rect.y() + (cell_rect.height() - badge_h) // 2
            badge_rect = QRect(badge_x, badge_y, badge_w, badge_h)
            
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg_color)
            painter.drawRoundedRect(badge_rect, 4, 4)
            
            painter.setPen(fg_color)
            painter.drawText(badge_rect, int(Qt.AlignmentFlag.AlignCenter), text)
            painter.restore()
            
            if index.data(Qt.ItemDataRole.CheckStateRole) is not None:
                self._drawCheckBox(painter, option, index)
            painter.restore()
            return

        if index.data(Qt.ItemDataRole.CheckStateRole) is not None:
            self._drawCheckBox(painter, option, index)

        painter.restore()
        model = index.model()
        orig_check = model.data(index, Qt.ItemDataRole.CheckStateRole)
        if orig_check is not None: model.setData(index, None, Qt.ItemDataRole.CheckStateRole)
        QStyledItemDelegate.paint(self, painter, option, index)
        if orig_check is not None: model.setData(index, orig_check, Qt.ItemDataRole.CheckStateRole)


class LeftAlignedPushButton(PushButton):
    """Keep Fluent button style, but render text left-aligned."""
    def __init__(self, text="", parent=None):
        try:
            super().__init__(parent=parent)
        except TypeError:
            super().__init__("", parent)
        self._display_text = ""
        self.setText(text)

    def setText(self, text):
        self._display_text = text or ""
        super().setText("")
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self._display_text:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setPen(self.palette().buttonText().color())
        text_rect = self.rect().adjusted(12, 0, -24, 0)
        painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), self._display_text)
        rect = QRectF(self.width() - 22, self.height() / 2 - 5, 10, 10)
        if isDarkTheme():
            FIF.ARROW_DOWN.render(painter, rect)
        else:
            FIF.ARROW_DOWN.render(painter, rect, fill="#646464")


class SizeTableWidgetItem(QTableWidgetItem):
    def __lt__(self, other):
        if isinstance(other, QTableWidgetItem):
            left = self.data(Qt.ItemDataRole.UserRole)
            right = other.data(Qt.ItemDataRole.UserRole)
            if left is not None and right is not None:
                try:
                    return int(left) < int(right)
                except Exception:
                    pass
        return super().__lt__(other)

# ══════════════════════════════════════════════════════════
#  支持完美拖拽排序的 TableWidget
# ══════════════════════════════════════════════════════════
class DragSortTableWidget(TableWidget):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropOverwriteMode(False)
        self.setDropIndicatorShown(True)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)

    def startDrag(self, supportedActions):
            row = self.currentRow()
            if row == -1: 
                return

            rect = self.visualRect(self.model().index(row, 0))
            drag_width = min(self.viewport().width(), 550) 
            rect.setWidth(drag_width)
            
            pixmap = QPixmap(rect.size())
            pixmap.fill(Qt.GlobalColor.transparent)
            
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            
            bg_color = QColor(43, 43, 43, 230) if isDarkTheme() else QColor(255, 255, 255, 230)
            
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg_color)
            painter.drawRoundedRect(pixmap.rect(), 6, 6)
            
            painter.setClipRect(pixmap.rect())
            self.viewport().render(painter, QPoint(0, 0), QRegion(rect))
            
            painter.setPen(themeColor())
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(0, 0, pixmap.width() - 1, pixmap.height() - 1, 6, 6)
            painter.end()

            drag = QDrag(self)
            drag.setMimeData(self.model().mimeData(self.selectedIndexes()))
            drag.setPixmap(pixmap)
            drag.setHotSpot(QPoint(40, pixmap.height() // 2))
            drag.exec(supportedActions)

    def dropEvent(self, event):
        if event.source() != self:
            super().dropEvent(event)
            return

        source_row = self.currentRow()
        if source_row == -1: 
            event.ignore()
            return

        try: pos = event.position().toPoint()
        except AttributeError: pos = event.pos()

        target_index = self.indexAt(pos)
        if not target_index.isValid():
            target_row = self.rowCount()
        else:
            target_row = target_index.row()
            rect = self.visualRect(target_index)
            if pos.y() > rect.center().y(): target_row += 1

        if source_row == target_row or source_row + 1 == target_row:
            event.ignore(); return

        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()

        self.insertRow(target_row)
        insert_source = source_row if target_row > source_row else source_row + 1
            
        for col in range(self.columnCount()):
            item = self.takeItem(insert_source, col)
            if item: self.setItem(target_row, col, item)
        
        self.removeRow(insert_source)
        self.selectRow(target_row if target_row < source_row else target_row - 1)


class CleanRulesTableView(TableView):
    MIME_TYPE = "application/x-cdisk-clean-rule-row"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._drag_enabled = True
        self._press_pos = None
        self._press_row = -1
        self._drag_started = False
        self._drag_shadow = None
        self._drag_shadow_offset = QPoint(40, 18)
        self._range_anchor = None
        self._shift_range_pressed = False
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragDropOverwriteMode(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)

    def setDragEnabled(self, enable):
        self._drag_enabled = bool(enable)
        super().setDragEnabled(bool(enable))

    def dragEnabled(self):
        return self._drag_enabled

    def _event_pos(self, event):
        return event.position().toPoint() if hasattr(event, 'position') else event.pos()

    def _build_drag_pixmap(self, row):
        if self.model() is None or row < 0 or row >= self.model().rowCount():
            return None
        rect = self.visualRect(self.model().index(row, 0))
        if not rect.isValid() or rect.height() <= 0:
            return None
        drag_width = min(self.viewport().width(), 550)
        rect.setWidth(drag_width)

        pixmap = QPixmap(rect.size())
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg_color = QColor(43, 43, 43, 230) if isDarkTheme() else QColor(255, 255, 255, 230)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg_color)
        painter.drawRoundedRect(pixmap.rect(), 6, 6)
        painter.setClipRect(pixmap.rect())
        self.viewport().render(painter, QPoint(0, 0), QRegion(rect))
        painter.setPen(themeColor())
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(0, 0, pixmap.width() - 1, pixmap.height() - 1, 6, 6)
        painter.end()
        return pixmap

    def _show_drag_shadow(self, row, global_pos):
        pixmap = self._build_drag_pixmap(row)
        if pixmap is None:
            return
        if self._drag_shadow is None:
            self._drag_shadow = QLabel(None)
            self._drag_shadow.setWindowFlags(Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint)
            self._drag_shadow.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self._drag_shadow.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._drag_shadow.setPixmap(pixmap)
        self._drag_shadow.resize(pixmap.size())
        self._drag_shadow.move(global_pos - self._drag_shadow_offset)
        self._drag_shadow.show()

    def _update_drag_shadow(self, global_pos):
        if self._drag_shadow is not None:
            self._drag_shadow.move(global_pos - self._drag_shadow_offset)

    def _hide_drag_shadow(self):
        if self._drag_shadow is not None:
            self._drag_shadow.hide()

    def _move_row_by_pos(self, source_row, pos):
        target_index = self.indexAt(pos)
        if not target_index.isValid():
            target_row = self.model().rowCount()
        else:
            target_row = target_index.row()
            rect = self.visualRect(target_index)
            if pos.y() > rect.center().y():
                target_row += 1

        if target_row in (source_row, source_row + 1):
            return False

        if self.model().moveRows(QModelIndex(), source_row, 1, QModelIndex(), target_row):
            final_row = target_row if target_row <= source_row else target_row - 1
            self.selectRow(final_row)
            return True
        return False

    def _apply_shift_range_checkbox(self, start_row, end_row, checked):
        model = self.model()
        if model is None or not hasattr(model, "set_all_checked"):
            return
        first, last = sorted((start_row, end_row))
        rows = [row for row in range(max(0, first), min(last + 1, model.rowCount()))
                if not self.isRowHidden(row)]
        model.set_all_checked(checked, rows)
        self.setCurrentIndex(model.index(end_row, 0))
        self.selectRow(end_row)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._shift_range_pressed = False
            self._press_pos = None
            self._press_row = -1
            self._drag_started = False
            idx = self.indexAt(self._event_pos(event))
            model = self.model()
            if idx.isValid() and idx.column() == 0 and hasattr(model, "row_at"):
                # Track the rule itself: numeric row positions change on sorting and reload.
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier and self._range_anchor is not None:
                    anchor_row = next((row for row in range(model.rowCount())
                                       if model.row_at(row) is self._range_anchor), None)
                    if anchor_row is not None and not self.isRowHidden(anchor_row):
                        self._apply_shift_range_checkbox(anchor_row, idx.row(), self._range_anchor.checked)
                        self._shift_range_pressed = True
                        event.accept()
                        return
                self._range_anchor = model.row_at(idx.row())
            if idx.isValid() and idx.column() != 0 and self._drag_enabled:
                self._press_pos = self._event_pos(event)
                self._press_row = idx.row()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._shift_range_pressed:
            event.accept()
            return
        if self._drag_enabled and self._press_pos is not None and self._press_row >= 0 and (event.buttons() & Qt.MouseButton.LeftButton):
            pos = self._event_pos(event)
            global_pos = event.globalPosition().toPoint() if hasattr(event, 'globalPosition') else self.viewport().mapToGlobal(pos)
            if (pos - self._press_pos).manhattanLength() >= QApplication.startDragDistance():
                if not self._drag_started:
                    self._drag_started = True
                    anchor_col = 1 if self.model() is not None and self.model().columnCount() > 1 else 0
                    if self.model() is not None and 0 <= self._press_row < self.model().rowCount():
                        self.setCurrentIndex(self.model().index(self._press_row, anchor_col))
                        self.selectRow(self._press_row)
                        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                        self._show_drag_shadow(self._press_row, global_pos)
                self._update_drag_shadow(global_pos)
                event.accept()
                return
        if self._drag_started:
            global_pos = event.globalPosition().toPoint() if hasattr(event, 'globalPosition') else self.viewport().mapToGlobal(self._event_pos(event))
            self._update_drag_shadow(global_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._shift_range_pressed:
            self._shift_range_pressed = False
            event.accept()
            return
        handled = False
        if self._drag_enabled and self._drag_started and self._press_row >= 0:
            handled = self._move_row_by_pos(self._press_row, self._event_pos(event))
            self.viewport().unsetCursor()
            self._hide_drag_shadow()
            event.accept()
        else:
            self._hide_drag_shadow()
        self._press_pos = None
        self._press_row = -1
        self._drag_started = False
        if handled:
            return
        super().mouseReleaseEvent(event)

    def startDrag(self, supportedActions):
        return

    def dragMoveEvent(self, event):
        if self._drag_enabled and event.mimeData().hasFormat(self.MIME_TYPE):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        if not self._drag_enabled or event.source() != self or not event.mimeData().hasFormat(self.MIME_TYPE):
            super().dropEvent(event)
            return

        try:
            source_row = int(bytes(event.mimeData().data(self.MIME_TYPE)).decode("utf-8"))
        except Exception:
            source_row = self.currentIndex().row()
        if source_row < 0:
            event.ignore()
            return

        if self._move_row_by_pos(source_row, self._event_pos(event)):
            event.acceptProposedAction()
            return
        event.ignore()

# ══════════════════════════════════════════════════════════
#  Windows API / 工具
# ══════════════════════════════════════════════════════════
FOF_ALLOWUNDO = 0x0040; FOF_NOCONFIRMATION = 0x0010; FOF_SILENT = 0x0004; FOF_NOERRORUI = 0x0400

class SHFILEOPSTRUCT(ctypes.Structure):
    _pack_ = 1 if ctypes.sizeof(ctypes.c_void_p) == 4 else 8
    _fields_ = [("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint), ("pFrom", ctypes.c_wchar_p), ("pTo", ctypes.c_wchar_p),
                ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", ctypes.c_int), ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_wchar_p)]

def send_to_recycle_bin(path):
    op=SHFILEOPSTRUCT(); op.hwnd=None; op.wFunc=0x0003; op.pFrom=path+"\0\0"; op.pTo=None
    op.fFlags=FOF_ALLOWUNDO|FOF_NOCONFIRMATION|FOF_SILENT|FOF_NOERRORUI
    op.fAnyOperationsAborted=0; op.hNameMappings=None; op.lpszProgressTitle=None
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))==0 and op.fAnyOperationsAborted==0

def recycle_reviewed_batch(items, validate, stop) -> dict[str, tuple[str, str]]:
    """Queue one Shell operation and verify each file at its deletion callback."""
    import pythoncom
    from win32com.server.exception import COMException
    from win32com.server.policy import DesignatedWrapPolicy
    from win32com.shell import shell, shellcon

    pending = {os.path.normcase(item["path"]): item for item in items}
    outcomes = {}
    recycle_on_delete = 0x00080000  # FOFX_RECYCLEONDELETE
    add_undo_record = 0x20000000  # FOFX_ADDUNDORECORD
    abort = -2147467260  # E_ABORT

    def stopped():
        return stop is not None and stop.is_set()

    class RecycleSink(DesignatedWrapPolicy):
        _com_interfaces_ = [shell.IID_IFileOperationProgressSink]
        _public_methods_ = ["StartOperations", "FinishOperations", "PreDeleteItem", "PostDeleteItem",
                            "UpdateProgress", "ResetTimer", "PauseTimer", "ResumeTimer"]
        rejected = False
        current_path = None

        def __init__(self):
            self._wrap_(self)

        def ignore(self, *args):
            pass

        StartOperations = FinishOperations = UpdateProgress = ResetTimer = PauseTimer = ResumeTimer = ignore

        def PreDeleteItem(self, flags, shell_item):
            self.current_path = None
            if stopped():
                raise COMException(scode=abort)
            key = os.path.normcase(shell_item.GetDisplayName(shellcon.SIGDN_FILESYSPATH))
            item = pending.get(key)
            if item is None or item["path"] in outcomes:
                raise COMException(scode=abort)
            self.current_path = item["path"]
            if not flags & shellcon.TSF_DELETE_RECYCLE_IF_POSSIBLE:
                outcome = ("failed", "Windows 无法将此文件移入回收站，已保留该文件")
            else:
                outcome = validate(item)
            if outcome is not None:
                outcomes[self.current_path] = outcome
                self.rejected = True
                raise COMException(scode=abort)

        def PostDeleteItem(self, flags, shell_item, status, recycled_item):
            path, self.current_path = self.current_path, None
            if path is None or path in outcomes:
                return
            if not status & 0x80000000 and recycled_item is not None:
                outcomes[path] = ("deleted", "")
            else:
                outcomes[path] = ("failed", f"Windows 未确认移入回收站 (0x{status & 0xffffffff:08X})")

    error = "未能移入回收站"
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    try:
        pidls = {}
        for key, item in pending.items():
            if stopped():
                break
            path = item["path"]
            try:
                shell_item = shell.SHCreateItemFromParsingName(path, None, shell.IID_IShellItem)
                pidls[key] = shell.SHGetIDListFromObject(shell_item)
                del shell_item
            except pythoncom.com_error as exc:
                outcomes[path] = ("failed", f"无法打开回收站源文件：{exc}")
        pending = {key: item for key, item in pending.items() if item["path"] not in outcomes}
        # A veto cancels pending Shell operations. Only requeue files that
        # did not report an outcome, and verify those again before deletion.
        while pending and not stopped():
            sink = RecycleSink()
            operation = wrapped = None
            try:
                operation = pythoncom.CoCreateInstance(shell.CLSID_FileOperation, None,
                                                       pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IFileOperation)
                operation.SetOperationFlags(recycle_on_delete | add_undo_record | shellcon.FOF_WANTNUKEWARNING |
                                            shellcon.FOF_NOCONFIRMATION | shellcon.FOF_SILENT |
                                            shellcon.FOF_NOERRORUI | shellcon.FOF_NORECURSION)
                wrapped = pythoncom.WrapObject(sink, shell.IID_IFileOperationProgressSink)
                cookie = operation.Advise(wrapped)
                try:
                    operation.DeleteItems(shell.SHCreateShellItemArrayFromIDLists([pidls[key] for key in pending]))
                    operation.PerformOperations()
                    if operation.GetAnyOperationsAborted():
                        error = "回收站操作已中止"
                finally:
                    operation.Unadvise(cookie)
            except pythoncom.com_error as exc:
                error = f"回收站操作未完成：{exc}"
            finally:
                operation = wrapped = None
            pending = {key: item for key, item in pending.items() if item["path"] not in outcomes}
            if not sink.rejected:
                break
    finally:
        pythoncom.CoUninitialize()
    for item in pending.values():
        outcomes[item["path"]] = ("skipped", "清理已停止") if stopped() else ("failed", error)
    return outcomes


def is_admin():
    try: return ctypes.windll.shell32.IsUserAnAdmin()!=0
    except Exception: return False

def get_windows_accent_color():
    import winreg
    try:
        registry_key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM")
        value, regtype = winreg.QueryValueEx(registry_key, "AccentColor")
        winreg.CloseKey(registry_key)
        b = (value >> 16) & 0xff
        g = (value >> 8) & 0xff
        r = value & 0xff
        return QColor(r, g, b)
    except Exception:
        return QColor(0, 120, 212)

def human_size(n):
    s=float(n)
    for u in ("B","KB","MB","GB","TB"):
        if s<1024 or u=="TB": return f"{s:.2f} {u}"
        s/=1024
    return f"{n} B"

def safe_getsize(p):
    try: return os.path.getsize(p)
    except Exception: return 0

def _file_stat_signature(st):
    return (
        int(st.st_size),
        int(st.st_mtime_ns),
        int(st.st_dev),
        int(st.st_ino),
    )

def _stable_file_digest(path, expected_size=None, stop_event=None, chunk_size=1024 * 1024):
    import hashlib

    if not os.path.isfile(path):
        return False, "", (), "文件已不存在"
    if os.path.islink(path):
        return False, "", (), "文件已变为链接"
    try:
        before = os.stat(path, follow_symlinks=False)
        before_signature = _file_stat_signature(before)
        if expected_size is not None and before.st_size != int(expected_size):
            return False, "", (), "文件大小在扫描后发生变化"

        digest = hashlib.sha256()
        with open(path, "rb") as stream:
            if _file_stat_signature(os.fstat(stream.fileno())) != before_signature:
                return False, "", (), "文件在复核开始前发生变化"
            while True:
                if stop_event is not None and stop_event.is_set():
                    return False, "", (), "已取消重复文件复核"
                chunk = stream.read(max(64 * 1024, int(chunk_size or 0)))
                if not chunk:
                    break
                digest.update(chunk)
            if _file_stat_signature(os.fstat(stream.fileno())) != before_signature:
                return False, "", (), "文件在复核过程中发生变化"

        if _file_stat_signature(os.stat(path, follow_symlinks=False)) != before_signature:
            return False, "", (), "文件在复核完成后发生变化"
        return True, digest.hexdigest().lower(), before_signature, ""
    except Exception as e:
        return False, "", (), f"重复文件复核失败：{format_exception_text(e)}"

def validate_duplicate_deletion_candidate(
    path,
    expectation,
    stop_event=None,
    chunk_size=1024 * 1024,
    reference_cache=None,
):
    if not isinstance(expectation, dict):
        return False, "缺少重复文件复核信息"
    candidate_text = norm_path(path)
    reference_text = norm_path(expectation.get("reference", ""))
    candidate = os.path.abspath(candidate_text) if candidate_text else ""
    reference = os.path.abspath(reference_text) if reference_text else ""
    expected_digest = str(expectation.get("digest", "")).strip().lower()
    try:
        expected_size = int(expectation.get("size", -1))
    except (TypeError, ValueError):
        expected_size = -1
    if not candidate or not reference or expected_size < 0 or not expected_digest:
        return False, "重复文件复核信息不完整"
    if os.path.normcase(candidate) == os.path.normcase(reference):
        return False, "该文件是本组保留副本"
    if not os.path.isfile(candidate) or not os.path.isfile(reference):
        return False, "候选文件或保留副本已不存在"
    if os.path.islink(candidate) or os.path.islink(reference):
        return False, "候选文件或保留副本已变为链接"

    cache = reference_cache if isinstance(reference_cache, dict) else {}
    cache_key = (_normalize_safety_path(reference), expected_size, expected_digest)
    reference_signature = cache.get(cache_key)
    try:
        if reference_signature is None:
            ok, digest, reference_signature, reason = _stable_file_digest(
                reference,
                expected_size=expected_size,
                stop_event=stop_event,
                chunk_size=chunk_size,
            )
            if not ok:
                return False, reason
            if digest != expected_digest:
                return False, "保留副本内容与扫描结果不一致"
            cache[cache_key] = reference_signature
        else:
            if (
                not os.path.isfile(reference)
                or os.path.islink(reference)
                or _file_stat_signature(os.stat(reference, follow_symlinks=False)) != reference_signature
            ):
                cache.pop(cache_key, None)
                return False, "保留副本在复核后发生变化"

        ok, digest, _candidate_signature, reason = _stable_file_digest(
            candidate,
            expected_size=expected_size,
            stop_event=stop_event,
            chunk_size=chunk_size,
        )
        if not ok:
            return False, reason
        if digest != expected_digest:
            return False, "文件内容在扫描后不再相同"
        if _file_stat_signature(os.stat(reference, follow_symlinks=False)) != reference_signature:
            cache.pop(cache_key, None)
            return False, "保留副本在复核过程中发生变化"
        return True, ""
    except Exception as e:
        cache.pop(cache_key, None)
        return False, f"重复文件复核失败：{format_exception_text(e)}"

@dataclass
class DirectorySizeResult:
    size: int = 0
    complete: bool = True
    errors: int = 0
    cancelled: bool = False

def dir_size_detailed(path, stop_flag=None):
    """迭代统计目录大小，并明确返回取消及读取失败状态。"""
    result = DirectorySizeResult()
    stack = [path]
    while stack:
        if stop_flag is not None and stop_flag.is_set():
            result.cancelled = True
            result.complete = False
            break
        current = stack.pop()
        try:
            entries = os.scandir(current)
        except (OSError, ValueError, TypeError):
            result.errors += 1
            result.complete = False
            continue
        try:
            for entry in entries:
                if stop_flag is not None and stop_flag.is_set():
                    result.cancelled = True
                    result.complete = False
                    break
                try:
                    entry_stat = entry.stat(follow_symlinks=False)
                    file_attributes = int(getattr(entry_stat, "st_file_attributes", 0))
                    is_reparse_directory = bool(
                        file_attributes & 0x400 and file_attributes & 0x10
                    )
                    if entry.is_symlink() or is_reparse_directory:
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        result.size += int(entry_stat.st_size)
                except (OSError, ValueError):
                    result.errors += 1
                    result.complete = False
        except (OSError, ValueError):
            result.errors += 1
            result.complete = False
        finally:
            try:
                entries.close()
            except Exception:
                pass
        if result.cancelled:
            break
    return result

def dir_size(path, stop_flag=None):
    return dir_size_detailed(path, stop_flag=stop_flag).size

def estimate_rule_size(entry, stop_flag=None):
    rule = parse_rule_entry(entry)
    if not rule:
        return 0
    store = cleaner_core.current_store()
    conditions = store.get("conditions", {}) if store else {}
    result = estimation.estimate_group({0: rule}, stop_flag or threading.Event(), conditions,
                                       cleaner_core.Policy(), scan_protection())
    return result.sizes.get(0, 0) if result else 0


def scan_protection(*, deleting=False):
    # CandidateScan rejects reparse points, so enumeration can use normalized
    # names and one root snapshot. Deletion independently verifies live paths.
    exact, protected = _protected_system_paths()
    caches, files = _allowed_protected_cleanup_paths()
    protected_prefixes = tuple(root + os.sep for root in protected)
    cache_prefixes = tuple(root + os.sep for root in caches)

    def blocked(path):
        if path in exact or not os.path.splitdrive(path)[1].strip("\\/"):
            return True
        return (path.startswith(protected_prefixes) and path not in files and
                (deleting or path not in caches) and not path.startswith(cache_prefixes))

    if not deleting:
        return blocked

    def live_check(path):
        # Keep checking both the supplied path and its current resolution.
        # Only the lists of system roots and approved caches are task-local.
        try:
            original = _normalize_safety_path(path)
            resolved = _normalize_safety_path(os.path.realpath(path))
            return not original or not resolved or blocked(original) or blocked(resolved)
        except (OSError, ValueError):
            return True
    return live_check


def estimate_drive_limits(groups):
    limits = {}
    cached = _load_scan_cache()
    for root in groups:
        drive = os.path.splitdrive(root)[0].upper()
        if drive in limits:
            continue
        if not re.fullmatch(r"[A-Z]:", drive):
            limits[drive] = 2
            continue
        disk = cached.get(drive[0], {})
        media = disk.get("dtype") if isinstance(disk, dict) else None
        if media not in ("SSD", "HDD"):
            media = estimation.storage_type(drive)
        limits[drive] = {"SSD": 8, "HDD": 2}.get(media, 4)
    return limits


def _normalize_safety_path(path):
    raw = str(path or "").strip()
    if not raw:
        return ""
    return os.path.normcase(
        os.path.abspath(os.path.expandvars(raw))
    ).rstrip("\\/")

def _path_is_same_or_child(path, root):
    if not path or not root:
        return False
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False

def _protected_system_paths():
    """Return exact roots and descendant roots guarded from generic deletion."""
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    system_drive = os.environ.get("SystemDrive", "C:")
    recycle_bin_roots = set()
    try:
        for drive in get_available_drives():
            recycle_bin_roots.add(os.path.join(drive, "$Recycle.Bin"))
            recycle_bin_roots.add(os.path.join(drive, "$RECYCLE.BIN"))
    except Exception:
        recycle_bin_roots.add(os.path.join(system_drive + "\\", "$Recycle.Bin"))
    exact_roots = {
        system_root,
        os.path.join(system_root, "System32"),
        os.path.join(system_root, "SysWOW64"),
        os.environ.get("ProgramData", r"C:\ProgramData"),
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        os.path.join(system_drive + "\\", "Users"),
        os.environ.get("PUBLIC", r"C:\Users\Public"),
        os.environ.get("USERPROFILE"),
        os.environ.get("LOCALAPPDATA"),
    }
    exact_roots |= recycle_bin_roots
    descendant_roots = {
        system_root,
        os.environ.get("ProgramData", r"C:\ProgramData"),
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
    }
    return (
        {_normalize_safety_path(path) for path in exact_roots if path},
        {_normalize_safety_path(path) for path in descendant_roots if path},
    )

def _allowed_protected_cleanup_paths():
    """Return vetted cache containers inside otherwise protected roots."""
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    program_data = os.environ.get("ProgramData", r"C:\ProgramData")
    join = os.path.join
    directory_roots = {
        join(system_root, "Temp"),
        join(system_root, "Prefetch"),
        join(system_root, "Logs", "CBS"),
        join(system_root, "Logs", "DISM"),
        join(system_root, "LiveKernelReports"),
        join(system_root, "System32", "config", "systemprofile", "AppData", "Local", "Microsoft", "Windows", "WER"),
        join(system_root, "Minidump"),
        join(system_root, "SoftwareDistribution", "Download"),
        join(system_root, "SoftwareDistribution", "DeliveryOptimization"),
        join(program_data, "NVIDIA Corporation", "NV_Cache"),
    }
    exact_files = {
        join(system_root, "MEMORY.DMP"),
    }
    return (
        {_normalize_safety_path(path) for path in directory_roots},
        {_normalize_safety_path(path) for path in exact_files},
    )

def _is_vetted_cleanup_target(path):
    directory_roots, exact_files = _allowed_protected_cleanup_paths()
    if path in exact_files:
        return True
    return any(path != root and _path_is_same_or_child(path, root) for root in directory_roots)

def is_protected_system_path(path):
    """Reject drive roots and sensitive system descendants outside vetted caches."""
    try:
        raw = str(path or "").strip()
        if not raw:
            return True
        normalized = _normalize_safety_path(raw)
        if not normalized:
            return True
        drive, tail = os.path.splitdrive(normalized)
        if drive and tail in ("", "\\", "/"):
            return True
        if normalized.startswith("\\\\"):
            parts = [seg for seg in normalized.split("\\") if seg]
            if len(parts) <= 2:
                return True

        exact_roots, descendant_roots = _protected_system_paths()
        candidates = {normalized}
        real_path = _normalize_safety_path(os.path.realpath(os.path.expandvars(raw)))
        if real_path:
            candidates.add(real_path)

        for candidate in candidates:
            if candidate in exact_roots:
                return True
            for root in descendant_roots:
                if _path_is_same_or_child(candidate, root) and not _is_vetted_cleanup_target(candidate):
                    return True
        return False
    except Exception:
        return True

def delete_path(path, perm, log_fn):
    return cleaner_core.audit_deletion(path, perm, lambda: _delete_path_impl(path, perm, log_fn), log_fn)


def _delete_path_impl(path, perm, log_fn):
    import shutil
    import stat
    import sys
    
    def _make_writable_and_retry(func, p):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
            return True
        except Exception:
            return False

    try:
        if is_protected_system_path(path):
            log_fn(f"[安全拦截] 已拒绝删除受保护的系统关键路径: {path}")
            return False
        if not os.path.lexists(path): return True
        if not perm:
            if send_to_recycle_bin(path):
                if not os.path.lexists(path):
                    log_fn(f"[回收站] {path}")
                    return True
                log_fn(f"[回收站失败] {path} 仍存在")
            else:
                log_fn(f"[回收站失败] {path}")
            return False
            
        if os.path.isfile(path) or os.path.islink(path):
            try:
                os.remove(path)
            except Exception as e:
                if _make_writable_and_retry(os.remove, path):
                    return True
                if ctypes.windll.kernel32.MoveFileExW(path, None, 4):
                    log_fn(f"[延期粉碎] 发现内核级锁定，已安排在下次重启时销毁: {os.path.basename(path)}")
                    return True
                raise e
        else:
            delayed_paths = []
            failed_paths = []
            
            def handle_error(func, p, exc_info):
                if _make_writable_and_retry(func, p):
                    return
                if ctypes.windll.kernel32.MoveFileExW(p, None, 4):
                    log_fn(f"[延期粉碎] 锁定项已安排重启销毁: {os.path.basename(p)}")
                    delayed_paths.append(p)
                else:
                    failed_paths.append(p)
                    
            kwargs = {}
            if sys.version_info >= (3, 12):
                kwargs["onexc"] = handle_error
            else:
                kwargs["onerror"] = handle_error
            shutil.rmtree(path, **kwargs)
            
            if os.path.lexists(path):
                if ctypes.windll.kernel32.MoveFileExW(path, None, 4):
                    delayed_paths.append(path)
                else:
                    failed_paths.append(path)
                
        if not os.path.lexists(path):
            log_fn(f"[永久删除] 成功移除: {path}")
        elif 'failed_paths' in locals() and failed_paths:
            preview = failed_paths[:3]
            suffix = f" 等 {len(failed_paths)} 项" if len(failed_paths) > 3 else ""
            log_fn(f"[失败] 无法删除或安排重启删除: {', '.join(preview)}{suffix}")
            return False
        else:
            log_fn(f"[部分挂起] 包含内核驱动保护，请重启电脑完成彻底清理: {path}")
        return True
    except Exception as e: 
        log_fn(f"[失败] {path} -> {e}"); return False

def is_directory_empty(path, known_empty_dirs=None):
    with os.scandir(path) as entries:
        for item in entries:
            if item.is_file(follow_symlinks=False):
                return False
            if item.is_dir(follow_symlinks=False):
                if known_empty_dirs is None or item.path not in known_empty_dirs:
                    return False
        return True

def delete_empty_directory_safely(path, permanent_delete, log_fn, prefix="[空文件夹清理]"):
    try:
        if not os.path.isdir(path):
            log_fn(f"{prefix} 已跳过，目录不存在: {path}")
            return "missing"
        if not is_directory_empty(path):
            log_fn(f"{prefix} 已跳过，目录不再为空: {path}")
            return "not-empty"
    except Exception as e:
        log_fn(f"{prefix} 删除前复核失败: {path} -> {format_exception_text(e)}")
        return "failed"
    return "deleted" if delete_path(path, permanent_delete, log_fn) else "failed"

_LNK_HEADER_SIGNATURE = b"L\x00\x00\x00"
_LNK_HEADER_CLSID = b"\x01\x14\x02\x00\x00\x00\x00\x00\xC0\x00\x00\x00\x00\x00\x00F"

def _has_valid_lnk_header(data):
    if not isinstance(data, (bytes, bytearray)) or len(data) < 20:
        return False
    return data[:4] == _LNK_HEADER_SIGNATURE and data[4:20] == _LNK_HEADER_CLSID

def resolve_shortcut_target_info(path, log_context="解析快捷方式"):
    try:
        import win32com.client
        target = str(win32com.client.Dispatch("WScript.Shell").CreateShortCut(path).TargetPath or "").strip()
        if target:
            normalized = norm_path(target)
            return {"status": "resolved", "target": normalized or target, "detail": ""}
    except ImportError:
        pass
    except Exception as e:
        log_sampled_background_error(log_context, e)

    try:
        with open(path, "rb") as f:
            data = f.read()
    except Exception as e:
        log_sampled_background_error(log_context, e)
        return {"status": "unresolved", "target": "", "detail": "快捷方式无法读取"}

    m = re.search(rb"[a-zA-Z]:\\[^\x00\r\n\t]+", data)
    if m:
        # 收集所有候选路径，优先返回磁盘上真实存在的目标，
        # 避免贪婪匹配误抓到工作目录、图标路径或参数串。
        candidates = []
        for raw_match in re.findall(rb"[a-zA-Z]:\\[^\x00\r\n\t]+", data):
            text = raw_match.decode("mbcs", "ignore").strip().strip('"')
            if text:
                candidates.append(norm_path(text) or text)
        if candidates:
            chosen = next((p for p in candidates if os.path.exists(p)), candidates[0])
            return {"status": "resolved", "target": chosen, "detail": ""}

    if not _has_valid_lnk_header(data):
        return {"status": "invalid", "target": "", "detail": "快捷方式文件已损坏"}
    return {"status": "unresolved", "target": "", "detail": "快捷方式目标为空或暂不支持解析"}

def get_invalid_shortcut_detail(path, log_context="解析快捷方式"):
    info = resolve_shortcut_target_info(path, log_context=log_context)
    if info.get("status") == "invalid":
        return str(info.get("detail") or "快捷方式损坏或无法解析")
    target = str(info.get("target") or "").strip()
    if info.get("status") == "resolved" and target and not os.path.exists(target):
        return "指向缺失的文件或目录"
    return ""

def expand_env(p): return os.path.expandvars(p)

def get_available_drives():
    drives = []
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    for i in range(26):
        if bitmask & (1 << i): drives.append(chr(65 + i) + ":\\")
    return drives

_VALID_REGISTRY_PATH_RE = re.compile(
    r"^(HKLM|HKCU|HKCR|HKU|HKCC|HKEY_LOCAL_MACHINE|HKEY_CURRENT_USER|HKEY_CLASSES_ROOT|HKEY_USERS|HKEY_CURRENT_CONFIG)\\",
    re.IGNORECASE
)

@cleaner_core.tracked_resource("注册表清理")
def force_delete_registry(full_path, log_fn):
    """使用 Windows 原生 reg delete 命令进行强制递归删除，穿透力更强"""
    try:
        # 校验注册表路径格式，防止注入非法参数
        path_text = str(full_path or "").strip()
        if not path_text or not _VALID_REGISTRY_PATH_RE.match(path_text):
            log_fn(f"[强删注册表] 路径格式非法，已拒绝: {full_path}")
            return "failed"
        cmd = ['reg', 'delete', path_text, '/f']
        # creationflags=subprocess.CREATE_NO_WINDOW 防止弹黑框
        # 显式 gbk 解码（Windows 控制台默认中文编码），并加超时，避免受保护项导致挂起
        try:
            r = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="gbk",
                errors="replace",
                timeout=60,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            log_fn(f"[强删注册表] 操作超时(可能受系统保护): {path_text}")
            return "failed"
        if r.returncode == 0:
            log_fn(f"[强删注册表] 成功: {path_text}")
            return "deleted"
        else:
            err_msg = " ".join(
                part.strip().replace('\n', ' ')
                for part in ((r.stderr or ""), (r.stdout or ""))
                if part and part.strip()
            )
            err_lower = err_msg.lower()
            if ("系统找不到指定的注册表项或值" in err_msg or
                "unable to find the specified registry key or value" in err_lower or
                "找不到指定的注册表项" in err_msg):
                log_fn(f"[强删注册表] 已不存在: {path_text}")
                return "missing"
            elif ("拒绝访问" in err_msg or
                  "access is denied" in err_lower or
                  "denied" in err_lower or
                  "权限" in err_msg):
                log_fn(f"[强删注册表] 权限不足(可能受系统保护): {path_text} -> {err_msg}")
                return "denied"
            else:
                log_fn(f"[强删注册表] 删除失败: {path_text} -> {err_msg}")
                return "failed"
    except Exception as e:
        log_fn(f"[强删注册表] 异常: {e}")
        return "failed"

def _set_registry_value(root, subkey, name, value, value_type=winreg.REG_SZ):
    with winreg.CreateKey(root, subkey) as key:
        winreg.SetValueEx(key, name, 0, value_type, value)

def _notify_shell_assoc_changed(log_fn):
    try:
        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
        log_fn("[恢复关联] 已广播资源管理器关联刷新通知")
    except Exception as e:
        log_fn(f"[恢复关联] 广播关联刷新失败: {e}")

def restore_default_explorer_associations(log_fn):
    """恢复常见的资源管理器打开动作和可执行文件关联。"""
    try:
        assoc_values = [
            (winreg.HKEY_CLASSES_ROOT, r".exe", "", "exefile"),
            (winreg.HKEY_CLASSES_ROOT, r".exe", "Content Type", "application/x-msdownload"),
            (winreg.HKEY_CLASSES_ROOT, r".bat", "", "batfile"),
            (winreg.HKEY_CLASSES_ROOT, r".cmd", "", "cmdfile"),
            (winreg.HKEY_CLASSES_ROOT, r".com", "", "comfile"),
            (winreg.HKEY_CLASSES_ROOT, r".lnk", "", "lnkfile"),
            (winreg.HKEY_CLASSES_ROOT, r"exefile\shell\open\command", "", '"%1" %*'),
            (winreg.HKEY_CLASSES_ROOT, r"exefile\shell\runas\command", "", '"%1" %*'),
            (winreg.HKEY_CLASSES_ROOT, r"batfile\shell\open\command", "", '"%1" %*'),
            (winreg.HKEY_CLASSES_ROOT, r"cmdfile\shell\open\command", "", '"%1" %*'),
            (winreg.HKEY_CLASSES_ROOT, r"comfile\shell\open\command", "", '"%1" %*'),
            (winreg.HKEY_CLASSES_ROOT, r"lnkfile", "IsShortcut", ""),
            (winreg.HKEY_CLASSES_ROOT, r"Directory\shell", "", "none"),
            (winreg.HKEY_CLASSES_ROOT, r"Directory\shell\open", "", "none"),
            (winreg.HKEY_CLASSES_ROOT, r"Directory\shell\open\command", "", 'explorer.exe "%1"'),
            (winreg.HKEY_CLASSES_ROOT, r"Folder\shell", "", "none"),
            (winreg.HKEY_CLASSES_ROOT, r"Folder\shell\open", "", "none"),
            (winreg.HKEY_CLASSES_ROOT, r"Folder\shell\open\command", "", 'explorer.exe "%1"'),
            (winreg.HKEY_CLASSES_ROOT, r"Drive\shell", "", "none"),
            (winreg.HKEY_CLASSES_ROOT, r"Drive\shell\open", "", "none"),
            (winreg.HKEY_CLASSES_ROOT, r"Drive\shell\open\command", "", 'explorer.exe "%1"'),
        ]

        for root, subkey, name, value in assoc_values:
            _set_registry_value(root, subkey, name, value)
            label = f"{subkey}\\{name}" if name else subkey
            log_fn(f"[恢复关联] 已写入: {label}")

        cleanup_failures = []
        for path in (
            r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.exe\UserChoice",
            r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.bat\UserChoice",
            r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.cmd\UserChoice",
            r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.com\UserChoice",
            r"HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.lnk\UserChoice",
            r"HKCU\Software\Classes\.exe",
            r"HKCU\Software\Classes\.bat",
            r"HKCU\Software\Classes\.cmd",
            r"HKCU\Software\Classes\.com",
            r"HKCU\Software\Classes\.lnk",
            r"HKCU\Software\Classes\Directory\shell",
            r"HKCU\Software\Classes\Folder\shell",
            r"HKCU\Software\Classes\Drive\shell",
        ):
            state = force_delete_registry(path, log_fn)
            if state not in {"deleted", "missing"}:
                cleanup_failures.append((path, state))

        _notify_shell_assoc_changed(log_fn)
        if cleanup_failures:
            preview = "；".join(display_path(path) for path, _ in cleanup_failures[:3])
            extra = len(cleanup_failures) - min(len(cleanup_failures), 3)
            if extra > 0:
                preview = f"{preview}；另有 {extra} 项"
            log_fn(f"[恢复关联] 部分用户级覆盖项未能清理: {preview}")
            return False, f"默认关联基础项已恢复，但有 {len(cleanup_failures)} 个用户级覆盖项未能清理；请以管理员身份重试或手动处理"
        log_fn("[恢复关联] 默认资源管理器关联已恢复，并已广播刷新通知")
        return True, "默认资源管理器关联已恢复；如资源管理器仍异常，请手动重启 explorer.exe 或重新登录系统"
    except Exception as e:
        log_fn(f"[恢复关联] 失败: {e}")
        return False, f"恢复默认资源管理器关联失败: {e}"

SYSTEM_CONTEXT_MENU_VERBS = {
    "open", "opennewwindow", "openinnewprocess", "find", "runas", "cmd",
    "powershell", "pintohome", "pintohomefromtree", "sharing", "share",
    "properties", "includeinlibrary", "restorepreviousversions", "copyaspath",
    "giveaccessto", "takeownership", "openinsandbox"
}

SYSTEM_CONTEXT_MENU_DLL_HINTS = (
    "shell32.dll", "windows.storage.dll", "windows.ui.fileexplorer.dll",
    "propsys.dll", "shdocvw.dll", "zipfldr.dll"
)

def _query_registry_default(root, subkey):
    try:
        with winreg.OpenKey(root, subkey) as key:
            value, _ = winreg.QueryValueEx(key, "")
            return str(value or "").strip()
    except OSError:
        return ""

def _query_context_menu_source(target, sub_name):
    shell_key = f"{target}\\{sub_name}"
    command = _query_registry_default(winreg.HKEY_CLASSES_ROOT, shell_key + r"\command")
    if command:
        return command

    clsid = _query_registry_default(winreg.HKEY_CLASSES_ROOT, shell_key)
    if not clsid and re.fullmatch(r"\{[0-9a-fA-F\-]+\}", sub_name or ""):
        clsid = sub_name
    if clsid:
        source = _query_registry_default(winreg.HKEY_CLASSES_ROOT, rf"CLSID\{clsid}\InprocServer32")
        if source:
            return source
    return ""

def classify_context_menu_entry(target, sub_name):
    source = _query_context_menu_source(target, sub_name)
    lower_name = str(sub_name or "").strip().lower()
    lower_target = str(target or "").strip().lower()
    lower_source = norm_path(source).lower()
    system_root = os.environ.get("SystemRoot", r"C:\Windows").lower()

    is_system = False
    if lower_name in SYSTEM_CONTEXT_MENU_VERBS:
        is_system = True
    elif lower_source and lower_source.startswith(system_root):
        is_system = True
    elif any(hint in lower_source for hint in SYSTEM_CONTEXT_MENU_DLL_HINTS):
        is_system = True
    elif any(token in lower_target for token in ("directory\\shell", "folder\\shell", "drive\\shell")) and lower_name in {"open", "find", "runas"}:
        is_system = True

    if is_system:
        category = "系统"
        source_text = display_path(source) if source else "Windows 内置"
    elif source:
        category = "外部"
        source_text = display_path(source)
    else:
        category = "未知"
        source_text = "来源未识别"

    detail = f"{target} | 来源: {source_text}"
    return category, detail
    
def kill_app_processes(install_dir, log_fn):
    """强力猎杀目标目录下的所有运行中进程、Windows服务 以及 内核驱动"""
    if not install_dir or not os.path.exists(install_dir): return
    try:
        log_fn(f"[内核猎杀] 正在扫描并解除 '{install_dir}' 的进程与驱动锁定...")
        # 通过环境变量传递路径，避免字符串拼接导致的 PowerShell 注入
        ps_script = r"""
        $target = [regex]::Escape($env:_KILL_TARGET)

        # 1. 杀常规进程
        Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -match $target } | Stop-Process -Force -ErrorAction SilentlyContinue

        # 2. 停服务并删除
        Get-CimInstance Win32_Service -ErrorAction SilentlyContinue | Where-Object { $_.PathName -match $target } | ForEach-Object {
            Stop-Service -Name $_.Name -Force -ErrorAction SilentlyContinue
            & sc.exe delete $_.Name
        }

        # 3. 停内核驱动并删除
        Get-CimInstance Win32_SystemDriver -ErrorAction SilentlyContinue | Where-Object { $_.PathName -match $target } | ForEach-Object {
            & sc.exe stop $_.Name
            & sc.exe delete $_.Name
        }
        """
        env = os.environ.copy()
        env["_KILL_TARGET"] = install_dir
        subprocess.run(["powershell", "-NoProfile", "-Command", ps_script],
                       capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW, env=env)
    except Exception as e:
        log_fn(f"[内核猎杀] 异常: {e}")

def _extract_command_executable(command_text):
    text = str(command_text or "").strip()
    if not text:
        return ""
    if text.startswith('"'):
        end = text.find('"', 1)
        if end > 1:
            return text[1:end]
    m = re.match(r"([^\s]+)", text)
    return m.group(1) if m else ""

def _looks_like_install_root(path):
    p = norm_path(path)
    if not p:
        return False
    lower = p.lower()
    blacklist = (
        os.environ.get("SystemRoot", r"C:\Windows").lower(),
        os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "system32").lower(),
        os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "installer").lower()
    )
    if lower in blacklist:
        return False
    base = os.path.basename(lower)
    if base in {"uninstall.exe", "unins000.exe", "unins001.exe", "setup.exe", "update.exe"}:
        return False
    return True

def infer_install_location(name="", publisher="", install_location="", uninstall_cmd="", display_icon=""):
    direct = norm_path(install_location)
    if direct and os.path.isdir(direct):
        return direct

    candidates = []
    for raw in (display_icon, uninstall_cmd):
        exe_path = norm_path(_extract_command_executable(raw))
        if exe_path:
            candidates.append(exe_path)

    for candidate in candidates:
        if os.path.isdir(candidate) and _looks_like_install_root(candidate):
            return candidate
        parent = os.path.dirname(candidate)
        if parent and os.path.isdir(parent):
            uninstall_markers = {"uninstall.exe", "unins000.exe", "unins001.exe", "setup.exe", "update.exe"}
            if os.path.basename(candidate).lower() in uninstall_markers:
                if _looks_like_install_root(parent):
                    return parent
            if _looks_like_install_root(parent):
                return parent

    keywords = [str(name or "").strip(), str(publisher or "").strip()]
    keywords = [k for k in keywords if len(k) >= 3]
    roots = [
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")
    ]
    for root in roots:
        if not root or not os.path.isdir(root):
            continue
        try:
            for entry in os.scandir(root):
                if not entry.is_dir(follow_symlinks=False):
                    continue
                lower_name = entry.name.lower()
                if any(k.lower() in lower_name or lower_name in k.lower() for k in keywords):
                    return entry.path
        except Exception:
            pass
    return direct

def build_uninstall_command(command_text, prefer_silent=False, quiet_command=""):
    quiet_raw = str(quiet_command or "").strip()
    if prefer_silent and quiet_raw:
        return quiet_raw, "静默(注册表)"

    raw = str(command_text or "").strip()
    if not raw:
        return "", "无命令"
    if not prefer_silent:
        return raw, "标准"

    lower = raw.lower()
    exe_name = os.path.basename(_extract_command_executable(raw)).lower()

    if "msiexec" in lower:
        cmd = re.sub(r"(?i)(^|\s)/(i|package)(?=\s|\{)", r"\1/x", raw, count=1)
        if not re.search(r"(?i)(/q[nrb]?|/quiet)", cmd):
            cmd += " /qn /norestart"
        return cmd, "静默(MSI)"

    if exe_name.startswith("unins"):
        cmd = raw
        if "/verysilent" not in lower:
            cmd += " /VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
        return cmd, "静默(Inno)"

    if "nsis" in exe_name or "uninstall" in exe_name or "uninst" in exe_name:
        if "/s" not in lower:
            return raw + " /S", "静默(NSIS/通用)"
        return raw, "静默(NSIS/通用)"

    if "setup.exe" in exe_name or "installshield" in lower or "isscript" in lower:
        if "/s" not in lower:
            return raw + " /s", "静默(InstallShield)"
        return raw, "静默(InstallShield)"

    if "update.exe" in exe_name and "--uninstall" in lower:
        cmd = raw
        if "--silent" not in lower and "/silent" not in lower:
            cmd += " --silent"
        return cmd, "静默(Squirrel)"

    if "bundle" in exe_name or "burn" in lower or "wix" in lower:
        cmd = raw
        if "/quiet" not in lower:
            cmd += " /quiet /norestart"
        return cmd, "静默(Burn/WiX)"

    return raw, "标准"

@cleaner_core.tracked_uninstall
def run_uninstall_command(app_name, command_text, quiet_command="", prefer_silent=False, timeout_sec=1200, log_fn=None, prefix="[标准卸载]"):
    name = str(app_name or "").strip() or "未知软件"
    cmd, mode_text = build_uninstall_command(command_text, prefer_silent=prefer_silent, quiet_command=quiet_command)
    if not cmd:
        if log_fn:
            log_fn(f"{prefix} 跳过 {name}：未提供卸载命令")
        return "skipped", "未提供卸载命令"

    if log_fn:
        log_fn(f"{prefix} 正在调用{mode_text}卸载: {name}")
    try:
        # 不经过 cmd /c，直接交给 CreateProcess 解析命令行，
        # 避免卸载串中的 shell 元字符（& | > ^ 等）被重新解释造成命令注入。
        # 先自行展开环境变量，补足 cmd 原本会做的 %VAR% 替换。
        expanded_cmd = os.path.expandvars(cmd)
        proc = subprocess.Popen(
            expanded_cmd,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        try:
            proc.wait(timeout=max(30, int(timeout_sec)))
        except subprocess.TimeoutExpired:
            terminate_process_tree(proc.pid)
            msg = f"超时已终止（超过 {max(30, int(timeout_sec)) // 60} 分钟）"
            if log_fn:
                log_fn(f"{prefix} {msg}: {name}")
            return "failed", msg

        success_codes = {0, 3010, 1641}
        if proc.returncode not in success_codes:
            msg = f"返回码异常: {proc.returncode}"
            if log_fn:
                log_fn(f"{prefix} {msg}: {name}")
            return "failed", msg
        if proc.returncode in {3010, 1641} and log_fn:
            log_fn(f"{prefix} {name} 已完成，系统可能需要重启以完成收尾")
        return "ok", mode_text
    except Exception as e:
        msg = format_exception_text(e)
        if log_fn:
            log_fn(f"{prefix} 启动失败: {name} -> {msg}")
        return "failed", msg

def terminate_process_tree(pid):
    try:
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
    except Exception:
        pass

def scan_leftover_services(keywords, install_dir=""):
    results = []
    seen = set()
    install_dir_norm = norm_path(install_dir).lower()
    service_root = r"SYSTEM\CurrentControlSet\Services"
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, service_root)
    except OSError:
        return results

    try:
        count = winreg.QueryInfoKey(root)[0]
        for i in range(count):
            try:
                service_name = winreg.EnumKey(root, i)
                sub = winreg.OpenKey(root, service_name)
            except OSError:
                continue
            try:
                def _q(name):
                    try:
                        return str(winreg.QueryValueEx(sub, name)[0] or "")
                    except OSError:
                        return ""

                display_name = _q("DisplayName")
                image_path = norm_path(_q("ImagePath")).lower()
                start_name = _q("Start")
                type_raw = _q("Type")
                text_blob = " ".join([service_name.lower(), display_name.lower(), image_path])
                matched = bool(install_dir_norm and image_path and install_dir_norm in image_path)
                if not matched:
                    matched = any(kw in text_blob for kw in keywords if kw)
                if matched:
                    try:
                        type_val = int(type_raw, 0) if type_raw else 0
                    except Exception:
                        type_val = 0
                    service_kind = "驱动服务" if type_val & 0x1 or type_val & 0x2 else "Windows 服务"
                    reg_path = f"HKLM\\{service_root}\\{service_name}"
                    key = (service_name.lower(), reg_path.lower())
                    if key not in seen:
                        seen.add(key)
                        results.append({
                            "name": service_name,
                            "display": display_name or service_name,
                            "reg_path": reg_path,
                            "kind": service_kind,
                            "image_path": image_path,
                            "start": start_name
                        })
            finally:
                try:
                    winreg.CloseKey(sub)
                except OSError:
                    pass
    finally:
        try:
            winreg.CloseKey(root)
        except OSError:
            pass
    return results

def scan_leftover_tasks(keywords, install_dir=""):
    install_dir_norm = norm_path(install_dir).lower()
    results = []
    seen = set()
    ps_script = r"""
$tasks = Get-ScheduledTask -ErrorAction SilentlyContinue | ForEach-Object {
    [PSCustomObject]@{
        TaskName = $_.TaskName
        TaskPath = $_.TaskPath
        Actions  = (($_.Actions | ForEach-Object { ($_.Execute + ' ' + $_.Arguments).Trim() }) -join '; ')
    }
}
$tasks | ConvertTo-Json -Compress
"""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=12,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        if r.returncode != 0 or not r.stdout.strip():
            return results
        payload = json.loads(r.stdout)
        if isinstance(payload, dict):
            payload = [payload]
        for item in payload or []:
            task_name = str(item.get("TaskName", "")).strip()
            task_path = str(item.get("TaskPath", "\\")).strip() or "\\"
            actions = str(item.get("Actions", "")).strip()
            text_blob = " ".join([task_name.lower(), task_path.lower(), actions.lower()])
            matched = bool(install_dir_norm and install_dir_norm in norm_path(actions).lower())
            if not matched:
                matched = any(kw in text_blob for kw in keywords if kw)
            if matched and task_name:
                full_name = f"{task_path}{task_name}" if task_path.endswith("\\") else f"{task_path}\\{task_name}"
                key = full_name.lower()
                if key not in seen:
                    seen.add(key)
                    results.append({
                        "name": task_name,
                        "task_path": task_path,
                        "full_name": full_name,
                        "actions": actions
                    })
    except Exception:
        return results
    return results

@cleaner_core.tracked_resource("服务清理")
def delete_service_entry(service_name, reg_path, log_fn):
    ok = True
    try:
        subprocess.run(
            ["sc", "stop", service_name],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        r = subprocess.run(
            ["sc", "delete", service_name],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        if r.returncode == 0:
            log_fn(f"[删除服务] 成功: {service_name}")
        else:
            ok = False
            err = (r.stderr or r.stdout or "").strip()
            log_fn(f"[删除服务] 失败: {service_name} -> {err}")
    except Exception as e:
        ok = False
        log_fn(f"[删除服务] 异常: {service_name} -> {e}")

    reg_state = force_delete_registry(reg_path, log_fn) if reg_path else "deleted"
    reg_ok = reg_state in {"deleted", "missing"}
    return ok and reg_ok

@cleaner_core.tracked_resource("计划任务清理")
def delete_scheduled_task(full_name, log_fn):
    try:
        r = subprocess.run(
            ["schtasks", "/Delete", "/TN", full_name, "/F"],
            capture_output=True,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        if r.returncode == 0:
            log_fn(f"[删除计划任务] 成功: {full_name}")
            return True
        err = (r.stderr or r.stdout or "").strip()
        log_fn(f"[删除计划任务] 失败: {full_name} -> {err}")
        return False
    except Exception as e:
        log_fn(f"[删除计划任务] 异常: {full_name} -> {e}")
        return False

def scan_installed_software_entries(stop_event=None):
    software = []
    scan_errors = []
    error_count = 0
    keys = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall")
    ]

    for hkey, subkey_str in keys:
        if stop_event is not None and stop_event.is_set():
            break
        try:
            with winreg.OpenKey(hkey, subkey_str) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    if stop_event is not None and stop_event.is_set():
                        break
                    try:
                        sub_name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, sub_name) as sub_key:
                            try:
                                disp, _ = winreg.QueryValueEx(sub_key, "DisplayName")
                                if not disp:
                                    continue

                                def get_val(name):
                                    try:
                                        return winreg.QueryValueEx(sub_key, name)[0]
                                    except OSError:
                                        return ""

                                ver = get_val("DisplayVersion")
                                pub = get_val("Publisher")
                                cmd = get_val("UninstallString")
                                quiet_cmd = get_val("QuietUninstallString")
                                loc = get_val("InstallLocation")
                                d_icon = get_val("DisplayIcon")
                                icon_path = d_icon.split(',')[0].strip(' "') if d_icon else ""
                                inferred_loc = infer_install_location(disp, pub, loc, cmd, d_icon)
                                reg = f"{'HKLM' if hkey == winreg.HKEY_LOCAL_MACHINE else 'HKCU'}\\{subkey_str}\\{sub_name}"
                                meta = classify_uninstall_entry(disp, pub, inferred_loc or loc, reg)
                                software.append({
                                    "name": disp,
                                    "version": ver,
                                    "publisher": pub,
                                    "cmd": cmd,
                                    "quiet_cmd": quiet_cmd,
                                    "location": inferred_loc or loc,
                                    "reg": reg,
                                    "icon_path": icon_path,
                                    "category": meta["category"],
                                    "is_risky": meta["is_risky"],
                                    "risk_kind": meta["risk_kind"],
                                    "risk_reason": meta["risk_reason"]
                                })
                            except Exception as e:
                                error_count += 1
                                append_error_sample(scan_errors, f"{subkey_str}\\{sub_name} -> {format_exception_text(e)}")
                    except Exception as e:
                        error_count += 1
                        append_error_sample(scan_errors, f"{subkey_str} 第 {i + 1} 项读取失败 -> {format_exception_text(e)}")
        except Exception as e:
            error_count += 1
            append_error_sample(scan_errors, f"{subkey_str} 无法打开 -> {format_exception_text(e)}")

    seen = set()
    unique = []
    for item in software:
        dedupe_key = (item["name"], item["publisher"], item["location"])
        if dedupe_key not in seen:
            seen.add(dedupe_key)
            unique.append(item)

    unique.sort(key=lambda x: (0 if x["category"] == "用户" else 1, x["name"].lower()))
    return unique, scan_errors, error_count

# ══════════════════════════════════════════════════════════
#  类型检测 + 缓存
# ══════════════════════════════════════════════════════════
CACHE_FILE = os.path.join(os.environ.get("TEMP", "."), "cdisk_cleaner_cache.json")

_scan_threads_lock = threading.Lock()

def _normalize_drive_letter(drive_letter="C"):
    text = str(drive_letter or "").strip()
    if not text:
        return "C"
    drive = os.path.splitdrive(text)[0] or text
    drive = drive.rstrip("\\/ ")
    if drive.endswith(":"):
        drive = drive[:-1]
    return (drive[:1] or "C").upper()

def _load_scan_cache():
    raw = read_json_file(CACHE_FILE, default={}, expected_type=dict, log_context="读取扫描缓存")
    drives = raw.get("drives") if isinstance(raw, dict) else None
    if isinstance(drives, dict):
        return drives
    if isinstance(raw, dict) and "threads" in raw and "dtype" in raw:
        return {
            "C": {
                "threads": raw.get("threads", 4),
                "dtype": raw.get("dtype", "Unknown"),
                "ts": raw.get("ts", 0)
            }
        }
    return {}

def _save_scan_cache(drives):
    try:
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump({"drives": drives}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log_background_error("写入扫描缓存", e)

def detect_disk_type(drive_letter="C"):
    drive_letter = _normalize_drive_letter(drive_letter)
    try:
        ps_script = f"""
$partition = Get-Partition -DriveLetter {drive_letter} -ErrorAction SilentlyContinue
if (-not $partition) {{
    "Unknown"
    exit
}}

$disk = Get-Disk -Number $partition.DiskNumber -ErrorAction SilentlyContinue
if ($disk) {{
    if ($disk.MediaType) {{
        $disk.MediaType
        exit
    }}
    if ($disk.BusType -and $disk.BusType.ToString() -match 'NVMe') {{
        "SSD"
        exit
    }}
    if ($disk.FriendlyName -and $disk.FriendlyName -match 'SSD|NVMe|Solid') {{
        "SSD"
        exit
    }}
    if ($disk.Model -and $disk.Model -match 'SSD|NVMe|Solid') {{
        "SSD"
        exit
    }}
}}

$cim = Get-CimInstance Win32_DiskDrive -ErrorAction SilentlyContinue | Where-Object {{ $_.Index -eq $partition.DiskNumber }}
if ($cim) {{
    if ($cim.Model -and $cim.Model -match 'SSD|NVMe|Solid') {{
        "SSD"
        exit
    }}
    if ($cim.MediaType -and $cim.MediaType -match 'Fixed hard disk') {{
        "HDD"
        exit
    }}
}}

if ($disk -and $disk.BusType) {{
    if ($disk.BusType.ToString() -match 'SATA|SAS|RAID') {{
        "HDD"
        exit
    }}
}}

$physical = Get-PhysicalDisk -ErrorAction SilentlyContinue | Where-Object {{ $_.FriendlyName -eq $disk.FriendlyName -or $_.FriendlyName -eq $cim.Model }}
if ($physical -and $physical.MediaType) {{
    $physical.MediaType
    exit
}}

"Unknown"
"""
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True, text=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
        media = r.stdout.strip()
        if "SSD" in media or "Solid" in media: return "SSD"
        elif "HDD" in media or "Unspecified" in media: return "HDD"
        else: return "Unknown"
    except Exception: return "Unknown"

def get_scan_threads(drive_letter="C"):
    dtype = detect_disk_type(drive_letter)
    return {"SSD": 12, "HDD": 2, "Unknown": 4}.get(dtype, 4), dtype

def get_scan_threads_cached(drive_letter="C"):
    drive_letter = _normalize_drive_letter(drive_letter)
    with _scan_threads_lock:
        try:
            drives = _load_scan_cache()
            cache = drives.get(drive_letter, {})
            dtype = cache.get("dtype", "Unknown")
            ttl = 300 if dtype == "Unknown" else 86400
            if time.time() - cache.get("ts", 0) < ttl:
                return cache.get("threads", 4), cache.get("dtype", "Unknown")
        except Exception as e:
            log_background_error("读取线程缓存", e)
        threads, dtype = get_scan_threads(drive_letter)
        try:
            drives = _load_scan_cache()
            drives[drive_letter] = {"threads": threads, "dtype": dtype, "ts": time.time()}
            _save_scan_cache(drives)
        except Exception as e:
            log_background_error("更新线程缓存", e)
        return threads, dtype

def get_scan_threads_for_drives_cached(drives):
    letters = []
    seen = set()
    for drive in drives or []:
        letter = _normalize_drive_letter(drive)
        if letter not in seen:
            seen.add(letter)
            letters.append(letter)

    if not letters:
        return 4, "Unknown"

    stats = [get_scan_threads_cached(letter) for letter in letters]
    if len(stats) == 1:
        return stats[0]

    dtypes = [dtype for _, dtype in stats]
    total_threads = sum(threads for threads, _ in stats)
    threads = min(24, max(max(threads for threads, _ in stats), total_threads))

    if len(set(dtypes)) == 1:
        dtype = dtypes[0]
    elif "SSD" in dtypes and "HDD" in dtypes:
        dtype = "Mixed"
    else:
        dtype = "/".join(sorted(set(dtypes)))

    return threads, dtype

# ══════════════════════════════════════════════════════════
#  默认清理目标 (带 is_custom 标志位)
# ══════════════════════════════════════════════════════════
_cached_default_clean_targets = None

def default_clean_targets():
    global _cached_default_clean_targets
    if _cached_default_clean_targets is None:
        _cached_default_clean_targets = _build_default_clean_targets()
    return _cached_default_clean_targets

def _build_default_clean_targets():
    sr = os.environ.get("SystemRoot", r"C:\Windows")
    la = os.environ.get("LOCALAPPDATA", "")
    pd = os.environ.get("PROGRAMDATA", r"C:\ProgramData")
    up = os.environ.get("USERPROFILE", "")
    J = os.path.join

    return [
        ("用户临时文件", expand_env(r"%TEMP%"), "dir", True, "常见垃圾，安全", False),
        ("系统临时文件", J(sr, "Temp"), "dir", True, "可能需管理员", False),
        ("Prefetch", J(sr, "Prefetch"), "dir", False, "影响首次启动", False),
        ("CBS 日志", J(sr, "Logs", "CBS"), "dir", True, "较安全", False),
        ("DISM 日志", J(sr, "Logs", "DISM"), "dir", True, "较安全", False),
        ("LiveKernelReports", J(sr, "LiveKernelReports"), "dir", True, "内核转储", False),
        ("WER(用户)", J(la, "Microsoft", "Windows", "WER"), "dir", True, "崩溃报告", False),
        ("WER(系统)", J(sr, "System32", "config", "systemprofile", "AppData", "Local", "Microsoft", "Windows", "WER"), "dir", False, "需管理员", False),
        ("Minidump", J(sr, "Minidump"), "dir", True, "崩溃转储", False),
        ("MEMORY.DMP", J(sr, "MEMORY.DMP"), "file", False, "确认不调试时勾选", False),
        ("缩略图缓存", J(la, "Microsoft", "Windows", "Explorer"), "glob", True, "资源管理器缩略图数据库缓存", False, "thumbcache*.db"),
        
        ("D3DSCache", J(la, "D3DSCache"), "dir", False, "d3d着色器缓存", False),
        ("NVIDIA DX", J(la, "NVIDIA", "DXCache"), "dir", False, "NV着色器缓存", False),
        ("NVIDIA GL", J(la, "NVIDIA", "GLCache"), "dir", False, "NV OpenGL缓存", False),
        ("NVIDIA Compute", J(la, "NVIDIA", "ComputeCache"), "dir", False, "CUDA", False),
        ("NV_Cache", J(pd, "NVIDIA Corporation", "NV_Cache"), "dir", False, "NV CUDA/计算缓存", False),
        ("AMD DX", J(la, "AMD", "DxCache"), "dir", False, "AMD着色器缓存", False),
        ("AMD GL", J(la, "AMD", "GLCache"), "dir", False, "AMD OpenGL缓存", False),
        ("Steam Shader", J(la, "Steam", "steamapps", "shadercache"), "dir", False, "Steam", False),
        ("Steam 下载临时", J(la, "Steam", "steamapps", "downloading"), "dir", False, "下载残留", False),
        
        ("Edge Cache", J(la, "Microsoft", "Edge", "User Data", "Default", "Cache"), "dir", False, "浏览器", False),
        ("Edge Code", J(la, "Microsoft", "Edge", "User Data", "Default", "Code Cache"), "dir", False, "JS", False),
        ("Chrome Cache", J(la, "Google", "Chrome", "User Data", "Default", "Cache"), "dir", False, "浏览器", False),
        ("Chrome Code", J(la, "Google", "Chrome", "User Data", "Default", "Code Cache"), "dir", False, "JS", False),
        
        ("pip Cache", J(la, "pip", "Cache"), "dir", False, "Python 包缓存", False),
        ("NuGet Cache", J(la, "NuGet", "v3-cache"), "dir", False, ".NET 包缓存", False),
        ("npm Cache", J(la, "npm-cache"), "dir", False, "Node.js 包缓存", False),
        ("Yarn Cache", J(la, "Yarn", "Cache"), "dir", False, "Yarn 全局缓存", False),
        ("pnpm Store", J(la, "pnpm", "store"), "dir", False, "pnpm 内容寻址存储库", False),
        ("Go Build Cache", J(la, "go-build"), "dir", False, "Go 编译缓存", False),
        ("Cargo Cache", J(up, ".cargo", "registry", "cache"), "dir", False, "Rust 包下载缓存", False),
        ("Gradle Cache", J(up, ".gradle", "caches"), "dir", False, "Java/Android 构建缓存", False),
        ("Maven Repository", J(up, ".m2", "repository"), "dir", False, "Java 本地依赖库", False),
        ("Composer Cache", J(la, "Composer"), "dir", False, "PHP 包缓存", False),
        
        ("WU Download", J(sr, "SoftwareDistribution", "Download"), "dir", False, "更新缓存", False),
        ("Delivery Opt", J(sr, "SoftwareDistribution", "DeliveryOptimization"), "dir", False, "需管理员", False),
    ]

DEFAULT_EXCLUDES=[r"C:\Windows\WinSxS",r"C:\Windows\Installer",r"C:\Program Files",r"C:\Program Files (x86)"]
BIGFILE_SKIP_EXT={".sys"}
BIGFILE_OPTIONAL_SKIP_NAMES = {"pagefile.sys", "hiberfil.sys", "swapfile.sys", "memory.dmp"}
BIGFILE_OPTIONAL_SKIP_EXT = {
    ".vhd", ".vhdx", ".avhd", ".avhdx", ".vmdk", ".vdi", ".qcow", ".qcow2", ".ova", ".ovf"
}
DUPLICATE_GROUP_DISPLAY_LIMIT = 80
LOG_MAX_LINES = 400
UNINSTALL_TABLE_MAX_ROWS = 800
MORE_TABLE_MAX_ROWS = 1500
UI_BATCH_INTERVAL_MS = 30
UI_BATCH_CHUNK = 120
LEFTOVER_PROMPT_TIMEOUT_SEC = 600

def should_exclude(p, prefixes):
    if cleaner_core.active_policy().excluded(p):
        return True
    n = os.path.normcase(os.path.abspath(p))
    for e in prefixes:
        if not e:
            continue
        candidate = os.path.normcase(os.path.abspath(e))
        try:
            if os.path.commonpath([n, candidate]) == candidate:
                return True
        except ValueError:
            continue
    return False

# ══════════════════════════════════════════════════════════
#  多线程文件扫描
# ══════════════════════════════════════════════════════════
_SENTINEL = None

def _push_bigfile_result(results, item, result_limit):
    if result_limit and result_limit > 0:
        if len(results) < result_limit:
            heapq.heappush(results, item)
        elif item[0] > results[0][0]:
            heapq.heapreplace(results, item)
    else:
        results.append(item)

def should_skip_bigfile(path, skip_optional=False):
    name = os.path.basename(path).lower()
    ext = os.path.splitext(name)[1]
    if ext in BIGFILE_SKIP_EXT:
        return True
    if not skip_optional:
        return False
    if name in BIGFILE_OPTIONAL_SKIP_NAMES:
        return True
    if ext in BIGFILE_OPTIONAL_SKIP_EXT:
        return True
    return False

def _is_drive_root_path(path):
    try:
        norm = os.path.normpath(os.path.abspath(path))
        drive, tail = os.path.splitdrive(norm)
        return bool(drive) and tail in ("\\", "/")
    except Exception:
        return False

def _fast_mft_bigfile_exe_path():
    exe_name = "fast_large_files.exe"
    candidates = []

    bundle_dir = getattr(sys, "_MEIPASS", None)
    if bundle_dir:
        candidates.append(os.path.join(bundle_dir, exe_name))

    if getattr(sys, "frozen", False):
        candidates.append(os.path.join(os.path.dirname(sys.executable), exe_name))

    base = source_root_dir()
    candidates.extend([
        os.path.join(base, exe_name),
        os.path.join(base, "tools", "fast_large_files", "target", "release", exe_name),
        os.path.join(base, "tools", "fast_large_files", "target", "debug", exe_name),
    ])

    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    return None

def _scan_big_files_fast_mft(roots, min_b, excl, stop, result_limit=None, progress_cb=None, skip_optional=False):
    if os.name != "nt" or os.environ.get("C_CLEANER_PLUS_DISABLE_FAST_MFT"):
        return None

    policy = cleaner_core.active_policy()
    if policy.patterns:
        return None
    excl = list(excl or []) + policy.paths
    roots = [root for root in (roots or []) if not policy.excluded(root)]
    if not roots or not all(_is_drive_root_path(root) for root in roots):
        return None

    exe = _fast_mft_bigfile_exe_path()
    if not exe:
        return None

    cmd = [
        exe,
        "--min-bytes", str(int(min_b)),
        "--limit", str(int(result_limit or 0)),
        "--skip-optional", "1" if skip_optional else "0",
    ]
    for root in roots:
        cmd.extend(["--root", os.path.abspath(root)])
    for item in excl or []:
        if item:
            cmd.extend(["--exclude", os.path.abspath(os.path.expandvars(item))])

    if progress_cb:
        progress_cb(0)

    startupinfo = None
    creationflags = 0
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    except Exception:
        startupinfo = None
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            startupinfo=startupinfo,
            creationflags=creationflags,
        )
    except Exception as e:
        log_sampled_background_error("Fast MFT large-file launch", e)
        return None

    mft_wall_timeout = float(os.environ.get("C_CLEANER_PLUS_MFT_TIMEOUT", "60"))
    deadline = time.time() + mft_wall_timeout
    while True:
        try:
            out, err = proc.communicate(timeout=0.1)
            break
        except subprocess.TimeoutExpired:
            if stop.is_set():
                try:
                    proc.kill()
                    proc.communicate(timeout=1)
                except Exception:
                    pass
                return []
            if time.time() >= deadline:
                try:
                    proc.kill()
                    proc.communicate(timeout=1)
                except Exception:
                    pass
                log_sampled_background_error(
                    "Fast MFT large-file timeout",
                    RuntimeError(f"MFT helper exceeded {int(mft_wall_timeout)}s wall clock"),
                )
                return None

    if proc.returncode != 0:
        if err:
            log_sampled_background_error("Fast MFT large-file fallback", RuntimeError(err.strip()))
        return None

    results = []
    for line in (out or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
            size = int(row.get("size", 0))
            path = str(row.get("path", ""))
        except Exception as e:
            log_sampled_background_error("Fast MFT large-file parse", e)
            continue
        if not path or size < min_b:
            continue
        if should_skip_bigfile(path, skip_optional=skip_optional):
            continue
        _push_bigfile_result(results, (size, path), result_limit)

    results.sort(key=lambda x: (-x[0], os.path.normcase(x[1])))
    if progress_cb:
        progress_cb(len(results))
    return results

def _dir_worker(dir_queue, min_b, excl, stop_flag, results, counter, lock, result_limit=None, skip_optional=False):
    while True:
        try: dirpath = dir_queue.get(timeout=0.05)
        except queue.Empty: continue
        if dirpath is _SENTINEL:
            dir_queue.task_done()
            break
        if stop_flag.is_set():
            dir_queue.task_done()
            continue
        try: entries = os.scandir(dirpath)
        except Exception: dir_queue.task_done(); continue
        local_count = 0
        local_results = []
        try:
            for entry in entries:
                if stop_flag.is_set(): break
                try:
                    if entry.is_symlink() or cleaner_core.active_policy().excluded(entry.path): continue
                    if entry.is_dir(follow_symlinks=False):
                        if not should_exclude(entry.path, excl): dir_queue.put(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        if should_skip_bigfile(entry.path, skip_optional=skip_optional): continue
                        st = entry.stat(follow_symlinks=False)
                        local_count += 1
                        if st.st_size >= min_b:
                            _push_bigfile_result(local_results, (st.st_size, entry.path), result_limit)
                except Exception as e:
                    log_sampled_background_error("大文件扫描子项", e)
        finally:
            try: entries.close()
            except Exception as e:
                log_sampled_background_error("关闭目录句柄", e, limit=3)
        if local_count or local_results:
            with lock:
                counter[0] += local_count
                if result_limit and result_limit > 0:
                    for item in local_results:
                        _push_bigfile_result(results, item, result_limit)
                else:
                    results.extend(local_results)
        dir_queue.task_done()

def scan_big_files(roots, min_b, excl, stop, workers=4, result_limit=None, progress_cb=None, skip_optional=False):
    fast_results = _scan_big_files_fast_mft(
        roots,
        min_b,
        excl,
        stop,
        result_limit=result_limit,
        progress_cb=progress_cb,
        skip_optional=skip_optional,
    )
    if fast_results is not None:
        return fast_results

    dir_queue = queue.Queue(); results = []; counter = [0]; lock = threading.Lock()
    for root in roots:
        if not should_exclude(root, excl):
            dir_queue.put(root)
    threads = []
    for _ in range(workers):
        t = threading.Thread(
            target=_dir_worker,
            args=(dir_queue, min_b, excl, stop, results, counter, lock, result_limit, skip_optional),
            daemon=True
        )
        t.start(); threads.append(t)
    join_done = threading.Event()
    threading.Thread(target=lambda: (dir_queue.join(), join_done.set()), daemon=True).start()
    last_report = 0.0
    sent_stop_signal = False

    try:
        while not join_done.wait(0.1):
            now = time.time()
            if progress_cb and now - last_report >= 0.3:
                with lock:
                    scanned = counter[0]
                progress_cb(scanned)
                last_report = now
            if stop.is_set() and not sent_stop_signal:
                for _ in threads:
                    dir_queue.put(_SENTINEL)
                sent_stop_signal = True
    finally:
        # 确保无论正常退出还是异常退出，worker 线程都能收到终止信号
        if not sent_stop_signal:
            for _ in threads:
                dir_queue.put(_SENTINEL)
    for t in threads:
        t.join(timeout=2)
    results.sort(key=lambda x: (-x[0], os.path.normcase(x[1])))
    if progress_cb:
        with lock:
            scanned = counter[0]
        progress_cb(scanned)
    return results

def _walk_files_headless(roots, excl, workers, stop_event=None, ext_filter=None, collect_files=False, collect_dirs=False):
    """Standalone multi-threaded file/dir walker for headless (non-UI) scheduled jobs."""
    return walk_files_threaded(
        roots,
        excl,
        workers,
        stop_event=stop_event,
        ext_filter=ext_filter,
        collect_files=collect_files,
        collect_dirs=collect_dirs,
        file_result_mode="path",
        log_context="定时任务",
    )

def walk_files_threaded(roots, excl, workers, stop_event=None, ext_filter=None, collect_files=False, collect_dirs=False,
                        file_cb=None, dir_cb=None, file_result_mode="size_path", log_context="遍历目录"):
    dir_queue = queue.Queue()
    res_files = []
    res_dirs = []
    lock = threading.Lock()
    for r in roots:
        dir_queue.put(r)

    def _worker():
        while True:
            try:
                d = dir_queue.get(timeout=0.05)
            except queue.Empty:
                continue
            if d is _SENTINEL:
                dir_queue.task_done()
                break
            if stop_event is not None and stop_event.is_set():
                dir_queue.task_done()
                continue
            try:
                entries = os.scandir(d)
            except Exception as e:
                log_sampled_background_error(f"{log_context}遍历目录", e)
                dir_queue.task_done()
                continue
            try:
                for entry in entries:
                    if stop_event is not None and stop_event.is_set():
                        break
                    try:
                        if entry.is_symlink() or cleaner_core.active_policy().excluded(entry.path):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if not should_exclude(entry.path, excl):
                                dir_queue.put(entry.path)
                                if collect_dirs:
                                    with lock:
                                        res_dirs.append(entry.path)
                                if dir_cb:
                                    dir_cb(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            if ext_filter and not entry.name.lower().endswith(ext_filter):
                                continue
                            size = entry.stat(follow_symlinks=False).st_size
                            if collect_files:
                                with lock:
                                    if file_result_mode == "path":
                                        res_files.append(entry.path)
                                    else:
                                        res_files.append((size, entry.path))
                            if file_cb:
                                file_cb(size, entry.path)
                    except Exception as e:
                        log_sampled_background_error(f"{log_context}扫描条目", e)
            finally:
                try:
                    entries.close()
                except Exception as e:
                    log_sampled_background_error(f"{log_context}关闭扫描句柄", e, limit=3)
            dir_queue.task_done()

    threads = []
    for _ in range(workers):
        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        threads.append(t)
    join_done = threading.Event()
    threading.Thread(target=lambda: (dir_queue.join(), join_done.set()), daemon=True).start()
    sent_stop = False
    try:
        while not join_done.wait(0.1):
            if stop_event is not None and stop_event.is_set() and not sent_stop:
                for _ in threads:
                    dir_queue.put(_SENTINEL)
                sent_stop = True
    finally:
        if not sent_stop:
            for _ in threads:
                dir_queue.put(_SENTINEL)
    for t in threads:
        t.join(timeout=1)
    return res_files, res_dirs

class Sig(QObject):
    log=Signal(str); prog=Signal(int,int)
    big_clr=Signal(); done=Signal(str); big_add_batch=Signal(object)
    clean_log=Signal(str); clean_prog=Signal(int,int); clean_done=Signal(str)
    big_log=Signal(str)
    uninst_log=Signal(str); uninst_prog=Signal(int,int); uninst_done=Signal(str)
    more_log=Signal(str); more_prog=Signal(int,int); more_done=Signal(str)
    big_prog=Signal(int,int); big_done=Signal(str, str)
    big_scan_count=Signal(int)
    disk_ready=Signal(str,int); update_found=Signal(str, str, str)
    update_status=Signal(str, str, str)
    update_latest=Signal(str)
    more_clr=Signal(); more_add_batch=Signal(object)
    uninst_clr=Signal(); uninst_add_batch=Signal(object)

def style_table(tbl):
    setFont(tbl, 12, QFont.Weight.Normal)
    setFont(tbl.horizontalHeader(), 12, QFont.Weight.DemiBold)
    tbl.verticalHeader().setDefaultSectionSize(38)
    tbl.setItemDelegate(FluentOnlyCheckDelegate(tbl))

def append_capped_log(text_edit, text, max_lines=LOG_MAX_LINES):
    if text_edit is None:
        return

    text_edit.append(text)
    doc = text_edit.document()
    overflow = doc.blockCount() - max_lines
    if overflow <= 0:
        return

    cursor = QTextCursor(doc)
    cursor.movePosition(QTextCursor.MoveOperation.Start)
    cursor.movePosition(QTextCursor.MoveOperation.Down, QTextCursor.MoveMode.KeepAnchor, overflow)
    cursor.removeSelectedText()

def norm_path(text):
    if not text: return ""
    p=text.split(" |",1)[0].strip().strip('"').strip("'")
    p=expand_env(p).replace("/","\\")
    try: p=os.path.normpath(p)
    except Exception as e:
        log_sampled_background_error("规范化路径", e, limit=3)
    return p

def display_path(text):
    if not text:
        return ""
    p = str(text)
    if len(p) >= 2 and p[1] == ":":
        p = p[0].upper() + p[1:]
    return p

def open_explorer(p):
    p=norm_path(p)
    if not p: return
    try:
        if os.path.isfile(p): subprocess.Popen(["explorer","/select,",p])
        elif os.path.isdir(p): subprocess.Popen(["explorer",p])
        else:
            par=os.path.dirname(p)
            subprocess.Popen(["explorer",par if par and os.path.isdir(par) else p])
    except Exception as e:
        log_background_error("打开资源管理器", e)

def _completed_process_error_text(result):
    parts = []
    try:
        stdout = str(getattr(result, "stdout", "") or "").strip()
        stderr = str(getattr(result, "stderr", "") or "").strip()
        if stdout:
            parts.append(stdout)
        if stderr:
            parts.append(stderr)
    except Exception:
        pass
    return " | ".join(parts).strip()

def _remove_link_only(path):
    target = norm_path(path)
    if not target or not os.path.lexists(target):
        return
    if not _is_link_like_path(target):
        raise RuntimeError(f"拒绝删除非链接路径：{display_path(target)}")
    try:
        if os.path.isdir(target):
            result = subprocess.run(["cmd", "/c", "rmdir", target], capture_output=True, text=True, encoding="utf-8", errors="ignore")
            if result.returncode != 0 and os.path.lexists(target):
                raise RuntimeError(_completed_process_error_text(result) or "删除目录联接失败")
        else:
            os.remove(target)
    except Exception:
        raise

TOOLBOX_HISTORY_FILE = "toolbox_link_history.json"
TOOLBOX_HISTORY_MAX = 200
TOOLBOX_MIGRATION_JOURNAL_FILE = "toolbox_migration_journal.json"
TOOLBOX_MIGRATION_JOURNAL_VERSION = 1
_toolbox_history_lock = threading.RLock()
_toolbox_migration_lock = threading.RLock()

def _toolbox_history_path():
    return os.path.join(get_runtime_config_dir(), TOOLBOX_HISTORY_FILE)

def _load_link_history_unlocked():
    path = _toolbox_history_path()
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return data
    except Exception as e:
        log_background_error("读取迁移历史失败", e)
    return []

def load_link_history():
    with _toolbox_history_lock:
        return _load_link_history_unlocked()

def save_link_history(history):
    path = _toolbox_history_path()
    with _toolbox_history_lock:
        try:
            write_json_file_atomic(
                path,
                list(history or [])[-TOOLBOX_HISTORY_MAX:],
                ensure_ascii=False,
                indent=2,
            )
            return True
        except Exception as e:
            log_background_error("保存迁移历史失败", e)
            return False

def append_link_history(source, target, mode):
    with _toolbox_history_lock:
        history = _load_link_history_unlocked()
        history.append({
            "source": source,
            "target": target,
            "mode": mode,
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        })
        return save_link_history(history)

def remove_link_history(source, target):
    source_norm = os.path.normcase(os.path.abspath(norm_path(source)))
    target_norm = os.path.normcase(os.path.abspath(norm_path(target)))
    with _toolbox_history_lock:
        history = [
            item for item in _load_link_history_unlocked()
            if not (
                os.path.normcase(os.path.abspath(norm_path(item.get("source", "")))) == source_norm
                and os.path.normcase(os.path.abspath(norm_path(item.get("target", "")))) == target_norm
            )
        ]
        return save_link_history(history)

def _toolbox_migration_journal_path():
    return os.path.join(get_runtime_config_dir(), TOOLBOX_MIGRATION_JOURNAL_FILE)

def _migration_record_key(source, target, mode):
    import hashlib

    source_norm = os.path.normcase(os.path.abspath(norm_path(source)))
    target_norm = os.path.normcase(os.path.abspath(norm_path(target)))
    raw = f"{source_norm}\0{target_norm}\0{str(mode or '').strip().lower()}"
    return hashlib.sha256(raw.encode("utf-8", errors="surrogatepass")).hexdigest()

def _load_migration_journal_unlocked():
    payload = read_json_file(
        _toolbox_migration_journal_path(),
        default={},
        expected_type=dict,
        log_context="读取迁移断点记录失败",
    )
    if payload.get("version") != TOOLBOX_MIGRATION_JOURNAL_VERSION:
        return {}
    entries = payload.get("entries", {})
    return entries if isinstance(entries, dict) else {}

def _save_migration_journal_unlocked(entries):
    try:
        write_json_file_atomic(
            _toolbox_migration_journal_path(),
            {
                "version": TOOLBOX_MIGRATION_JOURNAL_VERSION,
                "entries": entries if isinstance(entries, dict) else {},
            },
            ensure_ascii=False,
            indent=2,
            durable=True,
        )
        return True
    except Exception as e:
        log_background_error("保存迁移断点记录失败", e)
        return False

def get_migration_record(source, target, mode):
    key = _migration_record_key(source, target, mode)
    with _toolbox_migration_lock:
        record = _load_migration_journal_unlocked().get(key)
        return dict(record) if isinstance(record, dict) else {}

def set_migration_record(source, target, mode, state, source_kind="directory"):
    key = _migration_record_key(source, target, mode)
    with _toolbox_migration_lock:
        entries = _load_migration_journal_unlocked()
        entries[key] = {
            "source": os.path.abspath(norm_path(source)),
            "target": os.path.abspath(norm_path(target)),
            "mode": str(mode or "").strip().lower(),
            "source_kind": str(source_kind or "directory"),
            "state": str(state or "moving"),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        return _save_migration_journal_unlocked(entries)

def clear_migration_record(source, target, mode):
    key = _migration_record_key(source, target, mode)
    with _toolbox_migration_lock:
        entries = _load_migration_journal_unlocked()
        entries.pop(key, None)
        return _save_migration_journal_unlocked(entries)

CACHE_MIGRATION_PRESETS = [
    {"category": "聊天软件", "name": "微信聊天文件", "path": r"%USERPROFILE%\Documents\WeChat Files", "reason": "聊天文件与缓存容易持续增长"},
    {"category": "聊天软件", "name": "企业微信文件", "path": r"%USERPROFILE%\Documents\WXWork", "reason": "企业微信文件与缓存通常占用较大"},
    {"category": "聊天软件", "name": "QQ 接收文件", "path": r"%USERPROFILE%\Documents\Tencent Files", "reason": "QQ 接收文件和缓存可迁移到数据盘"},
    {"category": "浏览器", "name": "Chrome 缓存", "path": r"%LOCALAPPDATA%\Google\Chrome\User Data\Default\Cache", "reason": "浏览器缓存可重新生成，适合迁移"},
    {"category": "浏览器", "name": "Chrome Code Cache", "path": r"%LOCALAPPDATA%\Google\Chrome\User Data\Default\Code Cache", "reason": "脚本缓存可重新生成"},
    {"category": "浏览器", "name": "Edge 缓存", "path": r"%LOCALAPPDATA%\Microsoft\Edge\User Data\Default\Cache", "reason": "浏览器缓存可重新生成，适合迁移"},
    {"category": "浏览器", "name": "Edge Code Cache", "path": r"%LOCALAPPDATA%\Microsoft\Edge\User Data\Default\Code Cache", "reason": "脚本缓存可重新生成"},
    {"category": "开发工具", "name": "npm 缓存", "path": r"%APPDATA%\npm-cache", "reason": "包管理缓存体积较大，可重新下载"},
    {"category": "开发工具", "name": "Yarn 缓存", "path": r"%LOCALAPPDATA%\Yarn\Cache", "reason": "包管理缓存体积较大，可重新下载"},
    {"category": "开发工具", "name": "pnpm Store", "path": r"%LOCALAPPDATA%\pnpm\store", "reason": "依赖包仓库通常增长很快"},
    {"category": "开发工具", "name": "pip 缓存", "path": r"%LOCALAPPDATA%\pip\Cache", "reason": "Python 包缓存可重新下载"},
    {"category": "开发工具", "name": "uv 缓存", "path": r"%LOCALAPPDATA%\uv\cache", "reason": "Python 依赖缓存可迁移"},
    {"category": "开发工具", "name": "Conda 包缓存", "path": r"%USERPROFILE%\.conda\pkgs", "reason": "Conda 包缓存体积通常较大"},
    {"category": "开发工具", "name": "Gradle 缓存", "path": r"%USERPROFILE%\.gradle\caches", "reason": "Gradle 依赖缓存可重新下载"},
    {"category": "开发工具", "name": "Maven 仓库", "path": r"%USERPROFILE%\.m2\repository", "reason": "Maven 依赖仓库常占用大量空间"},
    {"category": "开发工具", "name": "NuGet 包", "path": r"%USERPROFILE%\.nuget\packages", "reason": "NuGet 全局包目录适合迁移"},
    {"category": "开发工具", "name": "Cargo Registry", "path": r"%USERPROFILE%\.cargo\registry", "reason": "Rust 依赖缓存可重新获取"},
    {"category": "AI 模型", "name": "HuggingFace 缓存", "path": r"%USERPROFILE%\.cache\huggingface", "reason": "模型与数据集缓存体积通常很大"},
    {"category": "AI 模型", "name": "Torch 缓存", "path": r"%USERPROFILE%\.cache\torch", "reason": "模型权重缓存适合迁移"},
    {"category": "容器虚拟化", "name": "Docker WSL 数据", "path": r"%LOCALAPPDATA%\Docker\wsl", "reason": "容器数据占用可能很大，迁移前请确认 Docker 已退出"},
]

def cache_preset_categories():
    categories = []
    for item in CACHE_MIGRATION_PRESETS:
        category = item.get("category", "")
        if category and category not in categories:
            categories.append(category)
    return categories

def _expand_cache_preset_path(path):
    return os.path.abspath(norm_path(os.path.expandvars(str(path or "")))) if path else ""

def list_cache_migration_presets(category="全部", min_size_bytes=0, include_missing=False, log_fn=None, stop_event=None):
    selected_category = str(category or "全部")
    min_size = max(0, int(min_size_bytes or 0))
    results = []
    seen = set()

    def _log(message):
        if callable(log_fn):
            try:
                log_fn(message)
            except Exception as e:
                log_sampled_background_error("缓存预设日志", e, limit=3)

    for preset in CACHE_MIGRATION_PRESETS:
        if stop_event is not None and stop_event.is_set():
            break
        if selected_category != "全部" and preset.get("category") != selected_category:
            continue
        path = _expand_cache_preset_path(preset.get("path", ""))
        if not path:
            continue
        key = os.path.normcase(path)
        if key in seen:
            continue
        seen.add(key)

        exists = os.path.exists(path)
        if not exists and not include_missing:
            continue
        size = 0
        kind = "不存在"
        status = "未找到"
        if exists:
            kind = "目录" if os.path.isdir(path) else "文件"
            if _is_link_like_path(path):
                status = "已是链接"
            else:
                status = "可迁移"
                _log(f"[缓存预设] 正在估算: {display_path(path)}")
                try:
                    if os.path.isdir(path):
                        size_result = dir_size_detailed(path, stop_flag=stop_event)
                        size = size_result.size
                        if not size_result.complete and not size_result.cancelled:
                            status = "读取不完整"
                            _log(
                                f"[缓存预设] 读取不完整: {display_path(path)} -> "
                                f"{size_result.errors} 处失败"
                            )
                    else:
                        size = safe_getsize(path)
                except Exception as e:
                    status = "估算失败"
                    _log(f"[缓存预设] 估算失败: {display_path(path)} -> {format_exception_text(e)}")
            if stop_event is not None and stop_event.is_set():
                break
            if size < min_size:
                continue

        results.append({
            "category": preset.get("category", ""),
            "name": preset.get("name", ""),
            "path": path,
            "template_path": preset.get("path", ""),
            "reason": preset.get("reason", ""),
            "exists": exists,
            "size": int(size),
            "kind": kind,
            "status": status,
        })

    results.sort(key=lambda item: (not item.get("exists"), -int(item.get("size", 0)), item.get("category", ""), item.get("name", "")))
    if stop_event is not None and stop_event.is_set():
        return results, f"已取消，已列出 {len(results)} 个缓存候选项"
    if not results:
        return [], "未找到符合条件的常用缓存目录"
    total_size = sum(int(item.get("size", 0)) for item in results if item.get("exists"))
    return results, f"已找到 {len(results)} 个缓存候选项，合计约 {human_size(total_size)}"

def _is_junction_path(path):
    checker = getattr(os.path, "isjunction", None)
    if callable(checker):
        try:
            return bool(checker(path))
        except Exception:
            return False
    if os.name != "nt":
        return False
    try:
        getter = ctypes.windll.kernel32.GetFileAttributesW
        getter.argtypes = [ctypes.c_wchar_p]
        getter.restype = ctypes.c_uint32
        attrs = int(getter(str(path)))
        invalid = 0xFFFFFFFF
        return attrs != invalid and bool(attrs & 0x10) and bool(attrs & 0x400)
    except Exception:
        return False

def _is_link_like_path(path):
    try:
        return os.path.islink(path) or _is_junction_path(path)
    except Exception:
        return False

def _link_points_to_target(source, target):
    if not _is_link_like_path(source) or not os.path.exists(target):
        return False
    try:
        return os.path.samefile(source, target)
    except (OSError, ValueError, TypeError):
        try:
            source_real = os.path.normcase(os.path.abspath(os.path.realpath(source)))
            target_real = os.path.normcase(os.path.abspath(os.path.realpath(target)))
            return bool(source_real and target_real and source_real == target_real)
        except (OSError, ValueError, TypeError):
            return False

def _operation_record_matches(record, source, target, mode, states, source_kind=None):
    if not isinstance(record, dict) or record.get("state") not in set(states or ()):
        return False
    try:
        identity_matches = (
            os.path.normcase(os.path.abspath(norm_path(record.get("source", ""))))
            == os.path.normcase(os.path.abspath(norm_path(source)))
            and os.path.normcase(os.path.abspath(norm_path(record.get("target", ""))))
            == os.path.normcase(os.path.abspath(norm_path(target)))
            and str(record.get("mode", "")).strip().lower() == str(mode or "").strip().lower()
        )
        if not identity_matches:
            return False
        record_kind = str(record.get("source_kind", "")).strip().lower()
        if record_kind not in {"directory", "file"}:
            return False
        return source_kind is None or record_kind == str(source_kind).strip().lower()
    except Exception:
        return False

def _undo_record_matches(record, source, target, mode, source_kind=None):
    return _operation_record_matches(
        record,
        source,
        target,
        mode,
        {"undoing", "undo_moved"},
        source_kind=source_kind,
    )

def _undo_completed_record_matches(record, source, target, mode, source_kind=None):
    return _operation_record_matches(
        record,
        source,
        target,
        mode,
        {"undo_moved"},
        source_kind=source_kind,
    )

def undo_link_entry(source, target, mode, log_fn=None, stop_event=None):
    """安全撤销迁移；支持删除链接后或回移中断后的继续执行。"""
    def _log(message):
        if callable(log_fn):
            try:
                log_fn(message)
            except Exception:
                pass

    source_text = norm_path(source)
    target_text = norm_path(target)
    src = os.path.abspath(source_text) if source_text else ""
    dst = os.path.abspath(target_text) if target_text else ""
    selected_mode = str(mode or "").strip().lower()
    if not src or not dst:
        return False, "迁移历史中的源路径或目标路径无效"
    if selected_mode not in {"junction", "symlink"}:
        return False, "迁移历史中的链接模式无效"
    if stop_event is not None and stop_event.is_set():
        return False, "已取消"

    record = get_migration_record(src, dst, selected_mode)
    source_exists = os.path.lexists(src)
    target_exists = os.path.exists(dst)
    recorded_kind = str(record.get("source_kind", "")).strip().lower() if isinstance(record, dict) else ""
    undo_matches = _undo_record_matches(record, src, dst, selected_mode)
    undo_completed = _undo_completed_record_matches(record, src, dst, selected_mode)

    if undo_completed and source_exists and not target_exists and not _is_link_like_path(src):
        completed_kind = "directory" if os.path.isdir(src) else "file" if os.path.isfile(src) else ""
        if not completed_kind or completed_kind != recorded_kind:
            return False, "撤销断点记录与已恢复路径类型不一致"
        clear_migration_record(src, dst, selected_mode)
        _log(f"[撤销] 检测到上次回移已完成: {display_path(src)}")
        return True, f"已恢复: {display_path(src)}"
    if not target_exists:
        if undo_matches:
            return False, "迁移目标不存在，且撤销记录尚未标记完成，已保留断点供人工确认"
        return False, f"迁移目标不存在：{display_path(dst)}"
    if _is_link_like_path(dst):
        return False, f"迁移目标已变为链接，已拒绝撤销：{display_path(dst)}"

    source_kind = "directory" if os.path.isdir(dst) else "file"
    if recorded_kind and recorded_kind != source_kind and undo_matches:
        return False, "撤销断点记录与当前目标类型不一致"

    if source_exists and _is_link_like_path(src):
        if not _link_points_to_target(src, dst):
            return False, "源链接已不再指向迁移目标，已拒绝删除"
        if not set_migration_record(src, dst, selected_mode, "undoing", source_kind):
            return False, "无法保存撤销断点记录，已停止以避免无法安全恢复"
        _log(f"[撤销] 正在删除链接: {display_path(src)}")
        try:
            _remove_link_only(src)
        except Exception as e:
            return False, f"删除链接失败：{format_exception_text(e)}"
        undo_matches = True
    elif source_exists:
        if not undo_matches:
            return False, f"源路径已不是迁移链接，已拒绝覆盖：{display_path(src)}"
        if source_kind == "directory" and not os.path.isdir(src):
            return False, "撤销断点目标类型冲突，已拒绝继续"
        if source_kind == "file" and not os.path.isfile(src):
            return False, "撤销断点目标类型冲突，已拒绝继续"
    elif not undo_matches:
        return False, f"源链接不存在，且没有匹配的撤销断点记录：{display_path(src)}"

    if stop_event is not None and stop_event.is_set():
        return False, "已取消（撤销断点已保存，下次可继续）"

    _log(f"[撤销] 正在移回: {display_path(dst)} -> {display_path(src)}")
    if source_kind == "directory":
        ok, message = _move_directory_incremental(
            dst,
            src,
            log_fn=log_fn,
            stop_event=stop_event,
        )
    else:
        ok, message, _moved_size = _move_regular_file_resumable(
            dst,
            src,
            stop_event=stop_event,
        )
    if not ok:
        return False, f"移回未完成（下次可继续）：{message}"

    if not set_migration_record(src, dst, selected_mode, "undo_moved", source_kind):
        _log("[撤销] 数据已恢复，但保存最终撤销状态失败")
    if not clear_migration_record(src, dst, selected_mode):
        _log("[撤销] 已恢复数据，但清理撤销断点记录失败")
    _log(f"[撤销] 已恢复: {display_path(src)}")
    return True, f"已恢复: {display_path(src)}"

def build_space_saving_target_path(source_path, destination_root):
    src = norm_path(source_path)
    dst_root = norm_path(destination_root)
    if not src or not dst_root:
        return ""
    base_name = os.path.basename(src.rstrip("\\/"))
    return os.path.join(dst_root, base_name)

def build_mirrored_cache_target_path(source_path, destination_root):
    """在目标根目录下复刻源盘相对目录结构。"""
    source_text = norm_path(source_path)
    destination_text = norm_path(destination_root)
    if not source_text or not destination_text:
        return ""

    try:
        source = os.path.abspath(source_text)
        destination = os.path.abspath(destination_text)
        drive, tail = os.path.splitdrive(source)
        relative = tail.lstrip("\\/")
        if not relative:
            return ""

        if drive.startswith("\\\\"):
            unc_parts = [part for part in drive.strip("\\").split("\\") if part]
            relative = os.path.join("_UNC", *unc_parts, relative)

        target = os.path.abspath(os.path.join(destination, relative))
        destination_key = _normalize_safety_path(destination)
        target_key = _normalize_safety_path(target)
        if (
            not destination_key
            or not target_key
            or target_key == destination_key
            or not _path_is_same_or_child(target_key, destination_key)
        ):
            return ""
        return target
    except (OSError, ValueError, TypeError):
        return ""

def _symlink_mode_available():
    if is_admin():
        return True, "已具备管理员权限"
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\AppModelUnlock",
            0,
            winreg.KEY_READ
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AllowDevelopmentWithoutDevLicense")
            if value == 1:
                return True, "已开启 Windows 开发者模式"
    except Exception:
        pass
    return False, "需要管理员权限或开启 Windows 开发者模式"

SPACE_SAVING_ANALYSIS_TTL_SEC = 300

def _path_state_signature(path):
    try:
        st = os.stat(path, follow_symlinks=False)
        return {
            "size": int(st.st_size),
            "mtime_ns": int(st.st_mtime_ns),
            "device": int(st.st_dev),
            "inode": int(st.st_ino),
        }
    except (OSError, ValueError, TypeError):
        return {}

def _migration_record_matches(record, source, target, mode, source_kind=None):
    return _operation_record_matches(
        record,
        source,
        target,
        mode,
        {"moving", "moved"},
        source_kind=source_kind,
    )

def _reusable_analysis_size(plan, source, destination_root, target_path, mode):
    if not isinstance(plan, dict):
        return None
    try:
        analyzed_at = float(plan.get("analyzed_at", 0))
        if analyzed_at <= 0 or time.time() - analyzed_at > SPACE_SAVING_ANALYSIS_TTL_SEC:
            return None
        expected = (
            os.path.normcase(os.path.abspath(norm_path(source))),
            os.path.normcase(os.path.abspath(norm_path(destination_root))),
            os.path.normcase(os.path.abspath(norm_path(target_path))),
            str(mode or "").strip().lower(),
        )
        actual = (
            os.path.normcase(os.path.abspath(norm_path(plan.get("source", "")))),
            os.path.normcase(os.path.abspath(norm_path(plan.get("destination_root", "")))),
            os.path.normcase(os.path.abspath(norm_path(plan.get("target_path", "")))),
            str(plan.get("mode", "")).strip().lower(),
        )
        if (
            actual != expected
            or plan.get("source_signature") != _path_state_signature(source)
            or plan.get("source_size_complete") is not True
        ):
            return None
        size = int(plan.get("source_size", -1))
        return size if size >= 0 else None
    except (TypeError, ValueError, OSError):
        return None

def analyze_space_saving_plan(source_path, destination_root, link_mode="junction", stop_event=None):
    source_text = norm_path(source_path)
    destination_text = norm_path(destination_root)
    src = os.path.abspath(source_text) if source_text else ""
    dst_root = os.path.abspath(destination_text) if destination_text else ""
    plan = {
        "source": src,
        "destination_root": dst_root,
        "target_path": "",
        "source_kind": "",
        "source_size": 0,
        "source_size_text": "-",
        "source_size_complete": True,
        "source_size_errors": 0,
        "target_free": -1,
        "target_free_text": "未知",
        "permission_ok": True,
        "permission_text": "无需额外权限",
        "warnings": [],
        "mode": str(link_mode or "").strip().lower(),
        "analyzed_at": 0,
        "source_signature": {},
        "same_volume": False,
        "resume_in_progress": False,
    }
    if not src:
        return False, "源路径不能为空", plan
    if not dst_root:
        return False, "目标目录不能为空", plan
    if not os.path.isdir(dst_root):
        return False, "目标目录不存在", plan

    src_norm = os.path.normcase(src)
    dst_root_norm = os.path.normcase(dst_root)
    if src_norm == dst_root_norm:
        return False, "目标目录不能与源路径相同", plan
    if dst_root_norm.startswith(src_norm.rstrip("\\") + "\\"):
        return False, "目标目录不能位于源路径内部", plan
    if plan["mode"] not in {"junction", "symlink"}:
        return False, "未知的链接模式", plan

    target_path = build_space_saving_target_path(src, dst_root)
    plan["target_path"] = target_path
    if not target_path:
        return False, "无法计算目标路径", plan

    source_exists = os.path.exists(src)
    target_exists = os.path.lexists(target_path)
    record = get_migration_record(src, target_path, plan["mode"])
    resume_link_only = False

    if os.path.lexists(src) and _is_link_like_path(src):
        return False, "源路径已经是链接，无需重复迁移", plan

    if source_exists:
        is_dir = os.path.isdir(src)
        source_kind = "directory" if is_dir else "file"
        record_matches = _migration_record_matches(
            record, src, target_path, plan["mode"], source_kind=source_kind
        )
    elif target_exists and not _is_link_like_path(target_path):
        is_dir = os.path.isdir(target_path)
        source_kind = "directory" if is_dir else "file"
        record_matches = _migration_record_matches(
            record, src, target_path, plan["mode"], source_kind=source_kind
        )
        if not record_matches:
            return False, "源路径不存在，且没有匹配的迁移断点记录", plan
        resume_link_only = True
        plan["warnings"].append("源内容已完成迁移，将根据断点记录补创建链接")
    else:
        return False, "源路径不存在，且没有匹配的迁移断点记录", plan

    plan["source_kind"] = "目录" if is_dir else "文件"
    if target_exists and not resume_link_only:
        target_kind_matches = os.path.isdir(target_path) == is_dir
        if record_matches and target_kind_matches and not _is_link_like_path(target_path):
            if is_dir:
                plan["warnings"].append("目标目录已存在，将按断点续迁方式继续；冲突内容会先校验")
            else:
                plan["warnings"].append("目标文件已存在，将先校验是否为中断前已完成的副本")
        else:
            return False, f"目标已存在但没有匹配的迁移断点记录：{display_path(target_path)}", plan

    partial_exists = bool(
        not is_dir and os.path.lexists(_migration_partial_path(target_path))
    )
    resume_in_progress = bool(record_matches and (target_exists or partial_exists))
    plan["resume_in_progress"] = resume_in_progress

    if plan["mode"] == "junction" and not is_dir:
        return False, "目录联接只支持文件夹，请改用符号链接", plan
    if plan["mode"] == "symlink":
        ok, permission_text = _symlink_mode_available()
        plan["permission_ok"] = ok
        plan["permission_text"] = permission_text
        if not ok:
            plan["warnings"].append("当前环境创建符号链接可能失败")

    if stop_event is not None and stop_event.is_set():
        return False, "已取消", plan

    if resume_link_only:
        size = 0
    elif is_dir:
        size_result = dir_size_detailed(src, stop_flag=stop_event)
        plan["source_size_complete"] = bool(size_result.complete)
        plan["source_size_errors"] = int(size_result.errors)
        if size_result.cancelled:
            return False, "已取消", plan
        if not size_result.complete:
            plan["warnings"].append(f"有 {size_result.errors} 处内容无法读取，空间统计不完整")
            return False, "无法完整统计源目录，已停止迁移以避免空间判断失真", plan
        size = size_result.size
    else:
        try:
            size = os.path.getsize(src)
        except OSError as e:
            plan["source_size_complete"] = False
            plan["source_size_errors"] = 1
            return False, f"无法读取源文件大小：{format_exception_text(e)}", plan

    plan["source_size"] = int(size)
    plan["source_size_text"] = human_size(size)
    plan["source_signature"] = {} if resume_link_only else _path_state_signature(src)
    plan["analyzed_at"] = time.time()
    plan["same_volume"] = bool(source_exists and _paths_share_volume(src, dst_root))

    try:
        free = shutil.disk_usage(dst_root).free
    except Exception:
        free = -1
    plan["target_free"] = int(free) if free >= 0 else -1
    plan["target_free_text"] = human_size(free) if free >= 0 else "未知"
    if plan["same_volume"]:
        plan["warnings"].append("源路径与目标位于同一磁盘，迁移将优先使用快速重命名")
    elif free >= 0 and size > free:
        if resume_in_progress:
            plan["warnings"].append(
                "当前空间可能不足以一次完成，断点续迁会按文件动态检查并保留进度"
            )
        else:
            plan["warnings"].append(f"目标磁盘空间不足，仅剩 {human_size(free)}")
            return False, f"目标磁盘空间不足：需要 {human_size(size)}，仅剩 {human_size(free)}", plan

    lowered_src = src.lower()
    if any(part in lowered_src for part in ("\\desktop", "\\documents", "\\downloads")):
        plan["warnings"].append("源路径位于常用用户目录，迁移前请确认软件仍可正常访问")
    if any(part in lowered_src for part in ("\\program files", "\\windows", "\\programdata")):
        plan["warnings"].append("源路径位于系统或程序目录，迁移存在兼容性风险")

    return True, "分析完成，可以开始迁移", plan

MIGRATION_COPY_CHUNK_SIZE = 4 * 1024 * 1024
MIGRATION_SPACE_RECHECK_INTERVAL = 256 * 1024 * 1024
MIGRATION_FREE_SPACE_RESERVE = 32 * 1024 * 1024
MIGRATION_PARTIAL_SUFFIX = ".c_cleaner_plus.partial"

def _migration_partial_path(target_path):
    parent = os.path.dirname(target_path)
    name = os.path.basename(target_path)
    return os.path.join(parent, f".{name}{MIGRATION_PARTIAL_SUFFIX}")

def _files_equal_exact(left, right, stop_event=None, chunk_size=MIGRATION_COPY_CHUNK_SIZE):
    try:
        if (
            not os.path.isfile(left)
            or not os.path.isfile(right)
            or os.path.islink(left)
            or os.path.islink(right)
        ):
            return False, "路径不是可比较的普通文件"
        left_before = _file_stat_signature(os.stat(left, follow_symlinks=False))
        right_before = _file_stat_signature(os.stat(right, follow_symlinks=False))
        if left_before[0] != right_before[0]:
            return False, "文件大小不同"
        with open(left, "rb") as left_stream, open(right, "rb") as right_stream:
            while True:
                if stop_event is not None and stop_event.is_set():
                    return False, "已取消文件一致性校验"
                left_chunk = left_stream.read(chunk_size)
                right_chunk = right_stream.read(chunk_size)
                if left_chunk != right_chunk:
                    return False, "文件内容不同"
                if not left_chunk:
                    break
            if (
                _file_stat_signature(os.fstat(left_stream.fileno())) != left_before
                or _file_stat_signature(os.fstat(right_stream.fileno())) != right_before
            ):
                return False, "文件在校验过程中发生变化"
        if (
            _file_stat_signature(os.stat(left, follow_symlinks=False)) != left_before
            or _file_stat_signature(os.stat(right, follow_symlinks=False)) != right_before
        ):
            return False, "文件在校验后发生变化"
        return True, ""
    except Exception as e:
        return False, format_exception_text(e)

def _file_prefix_matches(source, partial, length, stop_event=None):
    remaining = max(0, int(length or 0))
    if remaining == 0:
        return True, ""
    try:
        with open(source, "rb") as source_stream, open(partial, "rb") as partial_stream:
            while remaining > 0:
                if stop_event is not None and stop_event.is_set():
                    return False, "已取消半成品校验"
                read_size = min(MIGRATION_COPY_CHUNK_SIZE, remaining)
                source_chunk = source_stream.read(read_size)
                partial_chunk = partial_stream.read(read_size)
                if source_chunk != partial_chunk or not source_chunk:
                    return False, "半成品内容与源文件不一致"
                remaining -= len(source_chunk)
        return remaining == 0, "" if remaining == 0 else "半成品长度异常"
    except Exception as e:
        return False, format_exception_text(e)

def _paths_share_volume(source, destination_parent):
    try:
        return os.stat(source, follow_symlinks=False).st_dev == os.stat(destination_parent).st_dev
    except (OSError, ValueError, TypeError):
        return False

def _copy_space_available(destination_parent, remaining_bytes):
    try:
        free = int(shutil.disk_usage(destination_parent).free)
    except Exception:
        return True, -1
    remaining = max(0, int(remaining_bytes or 0))
    if remaining == 0:
        return True, free
    reserve = min(MIGRATION_FREE_SPACE_RESERVE, max(1024 * 1024, remaining // 100))
    return free >= remaining + reserve, free

def _commit_partial_file_without_replace(partial_path, target_path):
    """原子提交半成品，绝不覆盖复制期间新出现的目标。"""
    if os.name == "nt":
        os.rename(partial_path, target_path)
        return
    os.link(partial_path, target_path)
    os.unlink(partial_path)

def _move_regular_file_resumable(source, target, stop_event=None):
    """移动普通文件；跨卷时使用可识别半成品并在完成后原子提交。"""
    source_path = os.path.abspath(norm_path(source))
    target_path = os.path.abspath(norm_path(target))
    if not os.path.isfile(source_path) or os.path.islink(source_path):
        return False, f"源文件不存在或不是普通文件：{display_path(source_path)}", 0

    target_parent = os.path.dirname(target_path)
    try:
        os.makedirs(target_parent, exist_ok=True)
        source_before = _file_stat_signature(os.stat(source_path, follow_symlinks=False))
    except Exception as e:
        return False, f"无法读取源文件状态：{format_exception_text(e)}", 0
    source_size = source_before[0]

    if os.path.lexists(target_path):
        if os.path.islink(target_path) or not os.path.isfile(target_path):
            return False, f"目标中已存在非普通文件：{display_path(target_path)}", 0
        same, reason = _files_equal_exact(source_path, target_path, stop_event=stop_event)
        if not same:
            return False, f"目标中已存在同名内容，且无法确认一致：{reason}", 0
        try:
            os.remove(source_path)
            return True, "已确认中断前复制完成，继续清理源文件", source_size
        except Exception as e:
            return False, f"已确认目标完整，但删除源文件失败：{format_exception_text(e)}", 0

    if stop_event is not None and stop_event.is_set():
        return False, "迁移已暂停，文件尚未移动", 0

    if _paths_share_volume(source_path, target_parent):
        try:
            os.rename(source_path, target_path)
            return True, "", source_size
        except OSError as e:
            if getattr(e, "winerror", None) not in {17} and getattr(e, "errno", None) not in {18}:
                return False, f"同卷移动失败：{format_exception_text(e)}", 0

    partial_path = _migration_partial_path(target_path)
    partial_size = 0
    partial_exists = os.path.lexists(partial_path)
    if partial_exists:
        if os.path.islink(partial_path) or not os.path.isfile(partial_path):
            return False, f"迁移半成品路径发生冲突：{display_path(partial_path)}", 0
        partial_size = safe_getsize(partial_path)
        if partial_size > source_size:
            return False, f"迁移半成品大于源文件，已停止：{display_path(partial_path)}", 0
        matches, reason = _file_prefix_matches(
            source_path,
            partial_path,
            partial_size,
            stop_event=stop_event,
        )
        if not matches:
            return False, f"迁移半成品无法安全续传：{reason}", 0
        try:
            if _file_stat_signature(os.stat(source_path, follow_symlinks=False)) != source_before:
                return False, "源文件在半成品校验过程中发生变化，已保留源文件", 0
        except Exception as e:
            return False, f"半成品校验后无法确认源文件状态：{format_exception_text(e)}", 0

    enough, free = _copy_space_available(target_parent, source_size - partial_size)
    if not enough:
        return False, (
            f"目标磁盘空间不足，剩余 {human_size(free)}，"
            f"仍需复制约 {human_size(source_size - partial_size)}"
        ), 0

    mode = "r+b" if partial_exists else "xb"
    try:
        with open(source_path, "rb") as source_stream, open(partial_path, mode) as partial_stream:
            if _file_stat_signature(os.fstat(source_stream.fileno())) != source_before:
                return False, "源文件在复制开始前发生变化", 0
            source_stream.seek(partial_size)
            partial_stream.seek(partial_size)
            partial_stream.truncate(partial_size)
            bytes_since_space_check = 0
            while True:
                if stop_event is not None and stop_event.is_set():
                    partial_stream.flush()
                    os.fsync(partial_stream.fileno())
                    return False, (
                        f"迁移已暂停，当前文件已复制 {human_size(partial_stream.tell())}，"
                        "下次可从半成品继续"
                    ), 0
                chunk = source_stream.read(MIGRATION_COPY_CHUNK_SIZE)
                if not chunk:
                    break
                if bytes_since_space_check >= MIGRATION_SPACE_RECHECK_INTERVAL:
                    remaining = max(0, source_size - partial_stream.tell())
                    enough, free = _copy_space_available(target_parent, remaining)
                    if not enough:
                        partial_stream.flush()
                        os.fsync(partial_stream.fileno())
                        return False, (
                            f"目标磁盘可用空间发生变化，剩余 {human_size(free)}，"
                            f"仍需复制约 {human_size(remaining)}；半成品已保留"
                        ), 0
                    bytes_since_space_check = 0
                partial_stream.write(chunk)
                bytes_since_space_check += len(chunk)
            partial_stream.flush()
            os.fsync(partial_stream.fileno())
            if _file_stat_signature(os.fstat(source_stream.fileno())) != source_before:
                return False, "源文件在复制过程中发生变化，已保留源文件", 0

        if _file_stat_signature(os.stat(source_path, follow_symlinks=False)) != source_before:
            return False, "源文件在复制完成后发生变化，已保留源文件", 0
        if safe_getsize(partial_path) != source_size:
            return False, "迁移半成品大小校验失败，已保留源文件", 0
        shutil.copystat(source_path, partial_path, follow_symlinks=False)
        try:
            _commit_partial_file_without_replace(partial_path, target_path)
        except FileExistsError:
            return False, (
                "目标文件在提交前被其他程序占用，已保留源文件和迁移半成品："
                f"{display_path(target_path)}"
            ), 0
        if _file_stat_signature(os.stat(source_path, follow_symlinks=False)) != source_before:
            return False, "源文件在提交目标后发生变化，已保留源文件", 0
        os.remove(source_path)
        return True, "", source_size
    except FileExistsError:
        return False, f"迁移半成品路径已被占用：{display_path(partial_path)}", 0
    except Exception as e:
        return False, f"文件迁移中断，半成品已保留：{format_exception_text(e)}", 0

def _move_directory_incremental(src, target_path, log_fn=None, stop_event=None, progress_fn=None):
    moved_count = 0
    moved_bytes = 0

    def _log(message):
        if callable(log_fn):
            try:
                log_fn(message)
            except Exception as e:
                log_sampled_background_error("工具箱日志", e, limit=3)

    def _progress(value, status=""):
        if callable(progress_fn):
            try:
                progress_fn(value, status)
            except Exception:
                pass

    def _paused_message():
        return (
            f"迁移已暂停：已迁移 {moved_count} 项（{human_size(moved_bytes)}），"
            "已完成部分保留在目标目录，下次可继续"
        )

    def _move_item(source_item, target_item):
        nonlocal moved_count, moved_bytes
        if stop_event is not None and stop_event.is_set():
            return False, _paused_message()

        if _is_link_like_path(source_item):
            if os.path.lexists(target_item):
                return False, f"目标中已存在同名链接内容：{display_path(target_item)}"
            try:
                shutil.move(source_item, target_item)
                size = 0
            except Exception as e:
                return False, f"链接迁移失败：{format_exception_text(e)}"
        elif os.path.isfile(source_item):
            ok, message, size = _move_regular_file_resumable(
                source_item,
                target_item,
                stop_event=stop_event,
            )
            if not ok:
                return False, message
        else:
            if os.path.lexists(target_item):
                return False, f"目标中已存在同名内容，已停止以避免覆盖：{display_path(target_item)}"
            try:
                shutil.move(source_item, target_item)
                size = 0
            except Exception as e:
                return False, f"迁移失败：{format_exception_text(e)}"

        moved_count += 1
        moved_bytes += max(0, int(size))
        if moved_count == 1 or moved_count % 100 == 0:
            text = f"已迁移 {moved_count} 项，累计 {human_size(moved_bytes)}"
            _log(f"[软链接] {text}")
            _progress(35 + min(40, moved_count // 50), text)
        return True, ""

    try:
        os.makedirs(target_path, exist_ok=True)
        for root, dirs, files in os.walk(src, topdown=True):
            if stop_event is not None and stop_event.is_set():
                return False, _paused_message()

            rel_path = os.path.relpath(root, src)
            target_dir = target_path if rel_path == "." else os.path.join(target_path, rel_path)
            if os.path.lexists(target_dir) and not os.path.isdir(target_dir):
                return False, f"目标中已存在同名文件，无法创建目录：{display_path(target_dir)}"
            os.makedirs(target_dir, exist_ok=True)

            for dirname in list(dirs):
                source_item = os.path.join(root, dirname)
                target_item = os.path.join(target_dir, dirname)
                if _is_link_like_path(source_item):
                    dirs.remove(dirname)
                    ok, message = _move_item(source_item, target_item)
                    if not ok:
                        return False, message
                    continue
                if os.path.lexists(target_item) and not os.path.isdir(target_item):
                    return False, f"目标中已存在同名文件，无法创建目录：{display_path(target_item)}"
                os.makedirs(target_item, exist_ok=True)

            for filename in files:
                ok, message = _move_item(
                    os.path.join(root, filename),
                    os.path.join(target_dir, filename),
                )
                if not ok:
                    return False, message

        for root, _dirs, _files in os.walk(src, topdown=False):
            if stop_event is not None and stop_event.is_set():
                return False, _paused_message()
            try:
                os.rmdir(root)
            except OSError:
                pass

        if os.path.exists(src):
            return False, (
                "迁移未完全结束：源目录仍有剩余内容，已迁移部分保留在目标目录，"
                "请处理剩余内容后重试"
            )

        text = f"目录内容迁移完成：共迁移 {moved_count} 项（{human_size(moved_bytes)}）"
        _log(f"[软链接] {text}")
        _progress(75, text)
        return True, text
    except Exception as e:
        return False, (
            "迁移已中断，已完成部分保留在目标目录，下次可继续："
            f"{format_exception_text(e)}"
        )

def create_space_saving_link(source_path, destination_root, link_mode="junction", log_fn=None,
                             stop_event=None, progress_fn=None, analysis_plan=None):
    source_text = norm_path(source_path)
    destination_text = norm_path(destination_root)
    src = os.path.abspath(source_text) if source_text else ""
    dst_root = os.path.abspath(destination_text) if destination_text else ""
    if not src:
        return False, "源路径不能为空", ""
    if not dst_root:
        return False, "目标目录不能为空", ""
    if not os.path.isdir(dst_root):
        return False, "目标目录不存在", ""

    src_norm = os.path.normcase(src)
    dst_root_norm = os.path.normcase(dst_root)
    if src_norm == dst_root_norm:
        return False, "目标目录不能与源路径相同", ""
    if dst_root_norm.startswith(src_norm.rstrip("\\") + "\\"):
        return False, "目标目录不能位于源路径内部", ""

    target_path = build_space_saving_target_path(src, dst_root)
    if not target_path:
        return False, "无法计算目标路径", ""
    if os.path.normcase(target_path) == src_norm:
        return False, "目标路径与源路径相同", target_path

    selected_mode = str(link_mode or "").strip().lower()
    if selected_mode not in {"junction", "symlink"}:
        return False, "未知的链接模式", target_path

    source_exists = os.path.exists(src)
    target_exists = os.path.lexists(target_path)
    migration_record = get_migration_record(src, target_path, selected_mode)
    resume_link_only = False

    if os.path.lexists(src) and _is_link_like_path(src):
        return False, "源路径已经是链接，无需重复迁移", target_path
    if source_exists:
        is_dir = os.path.isdir(src)
        source_kind = "directory" if is_dir else "file"
        record_matches = _migration_record_matches(
            migration_record,
            src,
            target_path,
            selected_mode,
            source_kind=source_kind,
        )
    elif target_exists and not _is_link_like_path(target_path):
        is_dir = os.path.isdir(target_path)
        source_kind = "directory" if is_dir else "file"
        record_matches = _migration_record_matches(
            migration_record,
            src,
            target_path,
            selected_mode,
            source_kind=source_kind,
        )
        if not record_matches:
            return False, "源路径不存在，且没有匹配的迁移断点记录", target_path
        resume_link_only = True
    else:
        return False, "源路径不存在，且没有匹配的迁移断点记录", target_path

    if selected_mode == "junction" and not is_dir:
        return False, "目录联接只支持文件夹，请改用符号链接", target_path

    resume_existing_target = False
    if target_exists and not resume_link_only:
        if (
            record_matches
            and os.path.isdir(target_path) == is_dir
            and not _is_link_like_path(target_path)
        ):
            resume_existing_target = True
        else:
            return False, f"目标已存在但没有匹配的迁移断点记录：{display_path(target_path)}", target_path
    partial_exists = bool(
        not is_dir and os.path.lexists(_migration_partial_path(target_path))
    )
    if source_exists and not target_exists and not record_matches and partial_exists:
        return False, f"发现没有断点记录的迁移半成品：{display_path(_migration_partial_path(target_path))}", target_path
    resume_in_progress = bool(record_matches and (target_exists or partial_exists))

    def _log(message):
        if callable(log_fn):
            try:
                log_fn(message)
            except Exception as e:
                log_sampled_background_error("工具箱日志", e, limit=3)

    def _progress(value, status=""):
        if callable(progress_fn):
            try:
                progress_fn(value, status)
            except Exception:
                pass

    _progress(10, "正在检查权限...")
    if selected_mode == "symlink":
        has_perm, permission_text = _symlink_mode_available()
        if not has_perm:
            return False, (
                "创建符号链接需要管理员权限或开启 Windows 开发者模式"
                f"（当前状态：{permission_text}）"
            ), target_path
    _log("[软链接] 权限检查通过")

    if not resume_link_only:
        _progress(15, "正在检查源路径体积...")
        if resume_existing_target:
            _log(f"[软链接] 检测到已有目标，将继续迁移剩余内容: {display_path(target_path)}")
        if stop_event is not None and stop_event.is_set():
            return False, "已取消", target_path

        same_volume = _paths_share_volume(src, dst_root)
        src_size = 0
        reused_analysis = False
        if not same_volume:
            src_size = _reusable_analysis_size(
                analysis_plan,
                src,
                dst_root,
                target_path,
                selected_mode,
            )
            reused_analysis = src_size is not None
            if reused_analysis:
                _log(f"[软链接] 已复用执行前分析估算: {human_size(src_size)}")
            elif is_dir:
                _log("[软链接] 正在计算源路径体积...")
                size_result = dir_size_detailed(src, stop_flag=stop_event)
                if size_result.cancelled:
                    return False, "已取消", target_path
                if not size_result.complete:
                    return False, (
                        f"无法完整统计源目录（{size_result.errors} 处读取失败），"
                        "已停止以避免空间判断失真"
                    ), target_path
                src_size = size_result.size
            else:
                try:
                    src_size = os.path.getsize(src)
                except OSError as e:
                    return False, f"无法读取源文件大小：{format_exception_text(e)}", target_path

            try:
                dst_free = shutil.disk_usage(dst_root).free
            except Exception:
                dst_free = -1
            if dst_free >= 0 and src_size > dst_free:
                if reused_analysis and is_dir and not resume_in_progress:
                    _log("[软链接] 缓存估算显示空间不足，正在重新确认剩余体积...")
                    size_result = dir_size_detailed(src, stop_flag=stop_event)
                    if size_result.cancelled:
                        return False, "已取消", target_path
                    if not size_result.complete:
                        return False, "无法完整复核剩余体积，已停止迁移", target_path
                    src_size = size_result.size
                if src_size > dst_free:
                    if resume_in_progress:
                        _log(
                            "[软链接] 剩余空间可能不足以一次完成，将按文件动态检查并保留断点进度"
                        )
                    else:
                        return False, (
                            f"目标磁盘空间不足：需要 {human_size(src_size)}，"
                            f"仅剩 {human_size(dst_free)}"
                        ), target_path
        else:
            _log("[软链接] 源路径与目标位于同一磁盘，将优先使用快速重命名")
    else:
        _log(f"[软链接] 检测到源内容已在目标目录，将直接补创建链接: {display_path(target_path)}")

    _progress(25, "正在迁移文件..." if not resume_link_only else "正在补创建链接...")
    operation_started = bool(resume_link_only)
    try:
        if stop_event is not None and stop_event.is_set():
            return False, "已取消", target_path

        if not resume_link_only:
            if not set_migration_record(
                src,
                target_path,
                selected_mode,
                "moving",
                source_kind,
            ):
                return False, "无法保存迁移断点记录，已停止迁移以避免无法安全续传", target_path
            operation_started = True
            _log(f"[软链接] 正在迁移源内容: {display_path(src)}")

            if is_dir:
                moved_fast = False
                if not target_exists and _paths_share_volume(src, dst_root):
                    try:
                        os.rename(src, target_path)
                        moved_fast = True
                        _log("[软链接] 已通过同卷原子重命名完成目录迁移")
                    except OSError as e:
                        _log(f"[软链接] 快速重命名不可用，将切换到逐项迁移: {format_exception_text(e)}")
                if not moved_fast:
                    ok, move_message = _move_directory_incremental(
                        src,
                        target_path,
                        log_fn=log_fn,
                        stop_event=stop_event,
                        progress_fn=progress_fn,
                    )
                    if not ok:
                        _log(f"[软链接] {move_message}")
                        return False, move_message, target_path
            else:
                ok, move_message, _moved_size = _move_regular_file_resumable(
                    src,
                    target_path,
                    stop_event=stop_event,
                )
                if not ok:
                    _log(f"[软链接] {move_message}")
                    return False, move_message, target_path

            if not set_migration_record(
                src,
                target_path,
                selected_mode,
                "moved",
                source_kind,
            ):
                _log("[软链接] 内容已迁移，但更新断点状态失败；原有断点仍可用于恢复")
            _log(f"[软链接] 已迁移到: {display_path(target_path)}")

        _progress(80, "正在创建链接...")
        if stop_event is not None and stop_event.is_set():
            return False, "迁移已暂停：内容已安全保留在目标目录，下次可继续补创建链接", target_path

        if selected_mode == "junction":
            result = subprocess.run(
                ["cmd", "/c", "mklink", "/J", src, target_path],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
            )
            if result.returncode != 0:
                raise RuntimeError(_completed_process_error_text(result) or "创建目录联接失败")
        else:
            os.symlink(target_path, src, target_is_directory=is_dir)

        _progress(95, "正在记录历史...")
        _log(f"[软链接] 已创建链接: {display_path(src)} -> {display_path(target_path)}")
        if not append_link_history(src, target_path, selected_mode):
            _log("[软链接] 链接已创建，但迁移历史保存失败")
        if not clear_migration_record(src, target_path, selected_mode):
            _log("[软链接] 链接已创建，但清理迁移断点记录失败")
        return True, "已完成迁移并创建链接", target_path
    except Exception as e:
        if os.path.lexists(src) and _is_link_like_path(src):
            try:
                _remove_link_only(src)
            except Exception as cleanup_error:
                _log(f"[软链接] 清理残留链接失败: {format_exception_text(cleanup_error)}")
        detail = format_exception_text(e)
        _log(f"[软链接] 创建失败: {detail}")
        if operation_started:
            return False, f"{detail}；已迁移内容保留在目标目录，下次可继续", target_path
        return False, detail, target_path

def migrate_cache_presets_batch(items, destination_root, log_fn=None,
                                stop_event=None, progress_fn=None):
    """串行迁移缓存候选项，并为每项保留独立断点和结果。"""
    candidates = [dict(item) for item in (items or []) if isinstance(item, dict)]
    destination_text = norm_path(destination_root)
    destination = os.path.abspath(destination_text) if destination_text else ""
    if not candidates:
        return [], "没有可迁移的缓存项"
    if not destination or not os.path.isdir(destination):
        return [], "批量目标根目录不存在"

    def _log(message):
        if callable(log_fn):
            try:
                log_fn(message)
            except Exception as e:
                log_sampled_background_error("缓存批量迁移日志", e, limit=3)

    def _progress(value, status=""):
        if callable(progress_fn):
            try:
                progress_fn(max(0, min(100, int(value))), status)
            except Exception:
                pass

    results = []
    target_keys = set()
    total = len(candidates)
    for index, item in enumerate(candidates):
        if stop_event is not None and stop_event.is_set():
            break

        source_text = norm_path(item.get("path", ""))
        source = os.path.abspath(source_text) if source_text else ""
        name = str(item.get("name") or os.path.basename(source.rstrip("\\/")) or "缓存项")
        target = build_mirrored_cache_target_path(source, destination)
        result = {
            "name": name,
            "source": source,
            "target": target,
            "status": "failed",
            "message": "",
        }

        if not source or not target:
            result["message"] = "无法生成安全的目录复刻目标路径"
            results.append(result)
            _log(f"[缓存批量迁移] 已跳过 {name}: {result['message']}")
            _progress((index + 1) * 100 // total, f"已处理 {index + 1}/{total}")
            continue

        source_key = _normalize_safety_path(source)
        target_key = _normalize_safety_path(target)
        if target_key in target_keys:
            result["message"] = f"批量目标路径冲突：{display_path(target)}"
            results.append(result)
            _log(f"[缓存批量迁移] 已跳过 {name}: {result['message']}")
            _progress((index + 1) * 100 // total, f"已处理 {index + 1}/{total}")
            continue
        target_keys.add(target_key)

        if _path_is_same_or_child(target_key, source_key):
            result["message"] = "目标路径不能位于源路径内部"
            results.append(result)
            _log(f"[缓存批量迁移] 已跳过 {name}: {result['message']}")
            _progress((index + 1) * 100 // total, f"已处理 {index + 1}/{total}")
            continue

        kind = str(item.get("kind", "")).strip()
        is_directory = kind == "目录" or (os.path.exists(source) and os.path.isdir(source))
        mode = "junction" if is_directory else "symlink"
        destination_parent = os.path.dirname(target)

        try:
            os.makedirs(destination_parent, exist_ok=True)
        except Exception as e:
            result["message"] = f"无法创建目标子目录：{format_exception_text(e)}"
            results.append(result)
            _log(f"[缓存批量迁移] {name} 失败: {result['message']}")
            _progress((index + 1) * 100 // total, f"已处理 {index + 1}/{total}")
            continue

        _log(
            f"[缓存批量迁移] {index + 1}/{total} {name}: "
            f"{display_path(source)} -> {display_path(target)}"
        )

        def _item_progress(value, status="", item_index=index, item_name=name):
            item_value = max(0, min(100, int(value or 0)))
            overall = int(((item_index + item_value / 100.0) / total) * 100)
            detail = f"{item_index + 1}/{total} {item_name}"
            if status:
                detail += f"：{status}"
            _progress(overall, detail)

        try:
            ok, message, actual_target = create_space_saving_link(
                source,
                destination_parent,
                mode,
                log_fn=log_fn,
                stop_event=stop_event,
                progress_fn=_item_progress,
            )
        except Exception as e:
            ok = False
            message = f"迁移失败：{format_exception_text(e)}"
            actual_target = target

        result["target"] = actual_target or target
        result["message"] = message
        if ok:
            result["status"] = "success"
            _log(f"[缓存批量迁移] {name} 完成")
        elif stop_event is not None and stop_event.is_set():
            result["status"] = "cancelled"
            _log(f"[缓存批量迁移] {name} 已暂停，可在下次继续")
        else:
            _log(f"[缓存批量迁移] {name} 失败: {message}")
        results.append(result)
        _progress((index + 1) * 100 // total, f"已处理 {index + 1}/{total}")

        if stop_event is not None and stop_event.is_set():
            break

    success_count = sum(1 for item in results if item.get("status") == "success")
    failed_count = sum(1 for item in results if item.get("status") == "failed")
    cancelled_count = sum(1 for item in results if item.get("status") == "cancelled")
    remaining_count = max(0, total - len(results))
    if cancelled_count or remaining_count or (stop_event is not None and stop_event.is_set()):
        message = (
            f"批量迁移已暂停：成功 {success_count}，失败 {failed_count}，"
            f"未完成 {cancelled_count + remaining_count}"
        )
    else:
        message = f"批量迁移完成：成功 {success_count}，失败 {failed_count}"
    return results, message

RECOMMENDED_LINK_SCAN_LIMIT = 24
RECOMMENDED_LINK_MIN_SIZE = 256 * 1024 * 1024
RECOMMENDED_LINK_EXCLUDE_NAMES = {
    "windows", "program files", "program files (x86)", "programdata",
    "users", "$recycle.bin", "system volume information",
}

def explain_link_candidate(name):
    lowered = str(name or "").strip().lower()
    if any(key in lowered for key in ("cache", "temp", "tmp", "logs", "log", "缓存", "日志")):
        return "缓存或日志目录，通常适合迁移"
    if any(key in lowered for key in ("node_modules", ".conda", ".gradle", ".nuget", ".cargo",
                                       "venv", ".venv", "__pycache__", ".m2", ".cache",
                                       "packages", "vendor", "pod")):
        return "开发依赖目录，体积大且可重新下载，适合迁移"
    if any(key in lowered for key in ("model", "models", "weights", "checkpoint", "transformers",
                                       "huggingface", "torch", "onnxruntime")):
        return "模型目录体积通常较大，迁移收益明显"
    if any(key in lowered for key in ("steamapps", "steam", "epic", "gog", "games",
                                       ".minecraft", "game", "网游")):
        return "游戏目录体积通常很大，迁移后不影响运行"
    if any(key in lowered for key in ("wechat", "weixin", "tencent", "qq", "微信", "腾讯")):
        return "聊天记录与缓存目录，体积通常持续增长，适合迁移"
    if any(key in lowered for key in ("android", ".android", "avd", "sdk")):
        return "Android 开发相关目录，体积通常较大"
    if any(key in lowered for key in ("download", "downloads", "library", "asset", "package",
                                       "backup", "bak", "备份")):
        return "素材或下载目录通常适合作为迁移候选项"
    if any(key in lowered for key in ("docker", ".docker", "wsl", "ubuntu", "distro")):
        return "容器或虚拟化环境目录，磁盘占用通常很大"
    return "目录体积较大，适合作为迁移候选项"

def recommend_link_targets(scan_roots, min_size_bytes=RECOMMENDED_LINK_MIN_SIZE, limit=RECOMMENDED_LINK_SCAN_LIMIT, log_fn=None, stop_event=None):
    if isinstance(scan_roots, (str, bytes, os.PathLike)):
        roots = [scan_roots]
    else:
        roots = list(scan_roots or [])
    normalized_roots = []
    for root in roots:
        path = os.path.abspath(norm_path(root))
        if path and os.path.isdir(path):
            normalized_roots.append(path)
    if not normalized_roots:
        return [], "扫描范围不能为空或目录不存在"

    def _log(message):
        if callable(log_fn):
            try:
                log_fn(message)
            except Exception as e:
                log_sampled_background_error("工具箱推荐日志", e, limit=3)

    results = []
    errors = []
    for root in normalized_roots:
        try:
            entries = sorted(os.scandir(root), key=lambda x: x.name.lower())
        except Exception as e:
            append_error_sample(errors, f"{display_path(root)} -> {format_exception_text(e)}")
            continue

        try:
            for entry in entries:
                if stop_event is not None and stop_event.is_set():
                    break
                try:
                    if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
                        continue
                    name = entry.name.strip()
                    if not name:
                        continue
                    if name.lower() in RECOMMENDED_LINK_EXCLUDE_NAMES:
                        continue
                    _log(f"[系统推荐] 正在分析: {display_path(entry.path)}")
                    size = dir_size(entry.path, stop_flag=stop_event)
                    if stop_event is not None and stop_event.is_set():
                        break
                    if size < int(min_size_bytes):
                        continue
                    results.append({
                        "name": name,
                        "path": entry.path,
                        "size": int(size),
                        "reason": explain_link_candidate(name),
                    })
                except Exception as e:
                    append_error_sample(errors, f"{display_path(entry.path)} -> {format_exception_text(e)}")
        finally:
            try:
                entries.close()
            except Exception:
                pass

    results.sort(key=lambda item: item["size"], reverse=True)
    if limit and len(results) > int(limit):
        results = results[:int(limit)]

    if stop_event is not None and stop_event.is_set():
        if results:
            return results, f"已取消，已分析 {len(results)} 个候选项"
        return [], "已取消"

    if errors:
        _log("[系统推荐] 部分目录分析失败")
        for item in errors:
            _log(f"[系统推荐] {item}")

    if not results:
        return [], "未找到合适的推荐目录"
    return results, f"已生成 {len(results)} 个推荐候选项"

DOWNLOAD_EXT_CATEGORIES = {
    "安装包": {".exe", ".msi", ".msix", ".msixbundle", ".appx", ".appxbundle"},
    "压缩包": {".zip", ".7z", ".rar", ".tar", ".gz", ".bz2", ".xz", ".iso"},
    "文档": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md"},
    "图片": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".svg"},
    "视频": {".mp4", ".mkv", ".mov", ".avi", ".wmv", ".flv", ".webm"},
    "音频": {".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg"},
    "临时下载": {".crdownload", ".part", ".tmp", ".download"},
}

def default_download_dirs():
    user = os.path.expandvars(r"%USERPROFILE%")
    candidates = [
        os.path.join(user, "Downloads"),
        os.path.join(user, "下载"),
        os.path.expandvars(r"%USERPROFILE%\OneDrive\Downloads"),
        os.path.expandvars(r"%USERPROFILE%\OneDrive\下载"),
    ]
    found = []
    seen = set()
    for path in candidates:
        path = norm_path(path)
        key = os.path.normcase(path)
        if path and key not in seen and os.path.isdir(path):
            found.append(path)
            seen.add(key)
    return found

def _format_mtime(ts):
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
    except Exception:
        return "-"

def classify_download_item(path, is_dir, size, mtime):
    name = os.path.basename(path.rstrip("\\/"))
    ext = os.path.splitext(name)[1].lower()
    category = "文件夹" if is_dir else "其他文件"
    if not is_dir:
        for cat, exts in DOWNLOAD_EXT_CATEGORIES.items():
            if ext in exts:
                category = cat
                break

    try:
        age_days = max(0, int((time.time() - float(mtime)) // 86400))
    except Exception:
        age_days = 0

    suggestions = []
    if category in {"安装包", "压缩包", "临时下载"}:
        suggestions.append("常见下载残留")
    if age_days >= 180:
        suggestions.append("超过 180 天未修改")
    elif age_days >= 90:
        suggestions.append("超过 90 天未修改")
    if size >= 1024 * 1024 * 1024:
        suggestions.append("体积超过 1 GB")
    elif size >= 300 * 1024 * 1024:
        suggestions.append("体积较大")
    if is_dir:
        suggestions.append("目录占用需确认内容")

    return category, "；".join(suggestions) if suggestions else "建议人工确认"

def scan_download_candidates(root_paths, min_size_bytes=0, min_age_days=0, include_dirs=True, limit=500, log_fn=None, stop_event=None):
    roots = []
    seen = set()
    for root in root_paths or []:
        path = norm_path(root)
        key = os.path.normcase(path)
        if path and os.path.isdir(path) and key not in seen:
            roots.append(path)
            seen.add(key)
    if not roots:
        roots = default_download_dirs()
    if not roots:
        return [], "未找到下载目录，请手动选择目录"

    def _log(message):
        if callable(log_fn):
            try:
                log_fn(message)
            except Exception:
                pass

    results = []
    errors = []
    min_size = max(0, int(min_size_bytes or 0))
    min_age = max(0, int(min_age_days or 0))

    for root in roots:
        if stop_event is not None and stop_event.is_set():
            break
        if cleaner_core.active_policy().excluded(root):
            continue
        _log(f"[下载整理] 正在扫描: {display_path(root)}")
        try:
            entries = sorted(os.scandir(root), key=lambda item: item.name.lower())
        except Exception as e:
            append_error_sample(errors, f"{display_path(root)} -> {format_exception_text(e)}")
            continue

        try:
            for entry in entries:
                if stop_event is not None and stop_event.is_set():
                    break
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                    if is_dir and not include_dirs:
                        continue
                    if entry.is_symlink() or cleaner_core.active_policy().excluded(entry.path):
                        continue
                    stat = entry.stat(follow_symlinks=False)
                    mtime = getattr(stat, "st_mtime", 0)
                    age_days = max(0, int((time.time() - float(mtime)) // 86400)) if mtime else 0
                    if min_age and age_days < min_age:
                        continue
                    size = dir_size(entry.path, stop_flag=stop_event) if is_dir else safe_getsize(entry.path)
                    if stop_event is not None and stop_event.is_set():
                        break
                    if size < min_size:
                        continue
                    category, suggestion = classify_download_item(entry.path, is_dir, size, mtime)
                    results.append({
                        "category": category,
                        "name": entry.name,
                        "path": entry.path,
                        "size": int(size),
                        "mtime_text": _format_mtime(mtime),
                        "age_days": age_days,
                        "kind": "目录" if is_dir else "文件",
                        "suggestion": suggestion,
                    })
                except Exception as e:
                    append_error_sample(errors, f"{display_path(entry.path)} -> {format_exception_text(e)}")
        finally:
            try:
                entries.close()
            except Exception:
                pass

    results.sort(key=lambda item: (item["category"] not in {"安装包", "压缩包", "临时下载"}, -item["size"], -item["age_days"]))
    if limit and len(results) > int(limit):
        results = results[:int(limit)]
    if errors:
        _log("[下载整理] 部分项目扫描失败")
        for item in errors:
            _log(f"[下载整理] {item}")
    if stop_event is not None and stop_event.is_set():
        return results, f"已取消，已列出 {len(results)} 个候选项"
    total = sum(int(item.get("size", 0)) for item in results)
    return results, f"已列出 {len(results)} 个下载候选项，合计约 {human_size(total)}"

@cleaner_core.tracked_operation("工具箱清理")
def delete_toolbox_paths(paths, permanent, log_fn=None, stop_event=None):
    ok = 0
    fail = 0
    for path in list(paths or []):
        if stop_event is not None and stop_event.is_set():
            break
        if delete_path(path, bool(permanent), log_fn or (lambda _text: None)):
            ok += 1
        else:
            fail += 1
    if stop_event is not None and stop_event.is_set():
        return False, f"已取消：成功 {ok}，失败 {fail}"
    return fail == 0, f"处理完成：成功 {ok}，失败 {fail}"

def add_exclusion_action(menu, path, parent):
    if not path or not os.path.isabs(path):
        return
    action = Action(FIF.CANCEL, "加入统一排除列表")
    def add():
        try:
            store = cleaner_core.current_store()
            if store is None:
                return
            entries = store.get("exclusions", [])
            normalized = os.path.normpath(path)
            if normalized not in entries:
                store.set("exclusions", entries + [normalized])
            InfoBar.success("已加入排除", normalized, parent=parent.window())
        except Exception as e:
            InfoBar.error("保存失败", str(e), parent=parent.window())
    action.triggered.connect(add)
    menu.addAction(action)


def apply_reviewed_rule_pack(window, rules, name):
    store = cleaner_core.current_store()
    dialog = ReviewPackDialog(rules, name, store, window)
    if not dialog.exec():
        return False
    previous = next((row["rules"] for row in store.packs(name) if row["active"]), [])
    previous_parsed = [parse_rule_entry(rule, force_custom=True) for rule in previous]
    incoming = [parse_rule_entry(rule, force_custom=True) for rule in dialog.review["rules"]]
    shared = {tuple(parse_rule_entry(rule, force_custom=True)) for pack in store.packs()
              if pack["active"] and pack["name"] != name for rule in pack["rules"]
              if parse_rule_entry(rule, force_custom=True)}
    removable = {tuple(rule) for rule in previous_parsed if rule and tuple(rule) not in shared}
    with window._targets_lock:
        original = list(window.targets)
        retained = [rule for rule in original if tuple(rule) not in removable]
        existing = {make_rule_key(rule[0], rule[1], rule[2], rule[6]) for rule in retained}
        for rule in incoming:
            if rule is None:
                continue
            key = make_rule_key(rule[0], rule[1], rule[2], rule[6])
            if key not in existing:
                retained.append(rule)
                existing.add(key)
        window.targets[:] = retained
    old_custom = [serialize_rule_entry(rule) for rule in original if rule[5]]
    old_state = build_saved_rule_state(original)
    try:
        write_json_file_atomic(window.custom_rules_path, [serialize_rule_entry(rule) for rule in retained if rule[5]], durable=True)
        write_json_file_atomic(window.config_path, build_saved_rule_state(retained), durable=True)
        store.activate_pack(name, dialog.review["rules"])
    except Exception:
        with window._targets_lock:
            window.targets[:] = original
        write_json_file_atomic(window.custom_rules_path, old_custom, durable=True)
        write_json_file_atomic(window.config_path, old_state, durable=True)
        window.pg_clean.reload_table()
        raise
    window.pg_clean.reload_table()
    InfoBar.success("规则包已应用", f"{name}：新增 {len(dialog.review['added'])}，删除 {len(dialog.review['removed'])}，变化 {len(dialog.review['changed'])}", parent=window)
    return True


def make_ctx(parent, table, pos, col):
    idx=table.indexAt(pos)
    if not idx.isValid(): return
    raw = table.item(idx.row(), col).text() if table.item(idx.row(), col) else ""
    n=norm_path(raw); ex=bool(n) and os.path.exists(n)
    m=RoundMenu(parent=parent)
    m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    def _copy_path():
        QApplication.clipboard().setText(raw)
        InfoBar.success("复制成功", raw, orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP, duration=2000, parent=parent.window())
    a1=Action(FIF.COPY,"复制");a1.triggered.connect(_copy_path);a1.setEnabled(bool(raw));m.addAction(a1); m.addSeparator()
    a2=Action(FIF.DOCUMENT,"打开"); a2.triggered.connect(lambda:subprocess.Popen(["explorer",n]) if n else None); a2.setEnabled(ex and os.path.isfile(n)); m.addAction(a2)
    a3=Action(FIF.FOLDER,"定位"); a3.triggered.connect(lambda:open_explorer(n)); a3.setEnabled(ex); m.addAction(a3)
    add_exclusion_action(m, n, parent)
    vp = table.viewport() if hasattr(table, "viewport") else table
    gp = vp.mapToGlobal(pos)
    QTimer.singleShot(0, lambda: m.exec(gp, ani=False, aniType=MenuAnimationType.NONE))

def make_check_item(checked=False):
    item = QTableWidgetItem()
    item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
    item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
    return item

def is_row_checked(table, row): return table.item(row, 0) is not None and table.item(row, 0).checkState() == Qt.CheckState.Checked
def set_row_checked(table, row, checked):
    if table.item(row, 0): table.item(row, 0).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

class PageFooterWidget(QWidget):
    """可复用的页面底部组件：进度条 + 状态标签 + 日志区"""
    def __init__(self, parent=None, auto_hide_log=False):
        super().__init__(parent)
        self._auto_hide_log = auto_hide_log
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        pg = QHBoxLayout()
        self.pb = ProgressBar()
        self.pb.setRange(0, 100)
        self.pb.setValue(0)
        self.pb.setFixedHeight(6)
        pg.addWidget(self.pb, 1)
        self.sl = CaptionLabel("就绪")
        self.sl.setFixedWidth(240)
        self.sl.setMinimumHeight(20)
        self.sl.setToolTip("就绪")
        pg.addWidget(self.sl)
        layout.addLayout(pg)

        self.log = TextEdit()
        self.log.setReadOnly(True)
        self.log.setUndoRedoEnabled(False)
        self.log.document().setMaximumBlockCount(LOG_MAX_LINES)
        self.log.setMaximumHeight(120)
        self.log.setFont(QFont("Consolas", 9))
        self.log.setPlaceholderText("操作日志...")
        if auto_hide_log:
            self.log.hide()
        layout.addWidget(self.log)

        self._apply_pb_style()
        qconfig.themeChanged.connect(self._apply_pb_style)
        qconfig.themeChangedFinished.connect(self._apply_pb_style)

    def _apply_pb_style(self):
        dark = isDarkTheme()
        bg = "rgba(255, 255, 255, 0.10)" if dark else "rgba(0, 0, 0, 0.08)"
        self.pb.setStyleSheet(f"""
            QProgressBar {{
                background-color: {bg};
                border: none;
                border-radius: 3px;
            }}
            QProgressBar::chunk {{
                background: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 0,
                                            stop: 0 #0078d4,
                                            stop: 0.5 #2b88d8,
                                            stop: 1 #0078d4);
                border-radius: 3px;
            }}
        """)
        log_bg = "rgba(255, 255, 255, 0.04)" if dark else "rgba(0, 0, 0, 0.02)"
        self.log.setStyleSheet(f"QTextEdit {{ background-color: {log_bg}; border-radius: 4px; }}")

    def show_log_if_hidden(self):
        if self._auto_hide_log and self.log.isHidden():
            self.log.show()

    def set_status(self, text, percent=None):
        display = text[:80] if text else ""
        if percent is not None and 0 <= percent <= 100:
            display = f"{display}  {percent}%" if display else f"{percent}%"
        self.sl.setToolTip(display)
        self.sl.setText(self.sl.fontMetrics().elidedText(display, Qt.TextElideMode.ElideRight, self.sl.width()))


@dataclass(slots=True)
class CleanRuleRow:
    src_idx: int
    name: str
    path: str
    type: str
    checked: bool
    note: str
    is_custom: bool
    pattern: str
    size: int | None = None
    duplicate_count: int = 1
    estimate_status: str = ""
    estimate_error: str = ""

    @property
    def key(self):
        return make_rule_key(self.name, self.path, self.type, self.pattern)

    def as_rule(self, checked=True):
        return (self.name, self.path, self.type, checked, self.note, self.is_custom, self.pattern)


class CleanRulesTableModel(QAbstractTableModel):
    headers = [" ", "项目", "路径", "说明", "大小"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._drag_enabled = True

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return 5

    def _tr(self, text):
        try:
            parent = self.parent()
            win = parent.window() if parent is not None and hasattr(parent, "window") else None
            if win is not None and hasattr(win, "tr_text"):
                return win.tr_text(text)
        except Exception:
            pass
        return text

    def _display_name(self, row):
        name = str(row.name or "")
        text = self._tr(name)
        return f"{text} ({self._tr('自定义')})" if row.is_custom else text

    @staticmethod
    def _display_path(row):
        return rule_display_target(
            row.path,
            row.type,
            row.pattern
        )

    def _size_text(self, row):
        if row.estimate_status:
            return self._tr(row.estimate_status)
        if row.size is None:
            return self._tr("未估算")
        return human_size(row.size) if row.size else "0 B"

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.CheckStateRole and col == 0:
            return Qt.CheckState.Checked if row.checked else Qt.CheckState.Unchecked

        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            if col == 1:
                return self._display_name(row)
            if col == 2:
                return self._display_path(row)
            if col == 3:
                return self._tr(row.note)
            if col == 4:
                return self._size_text(row)
            return ""

        if role == Qt.ItemDataRole.TextAlignmentRole and col == 4:
            return int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter)

        if role == Qt.ItemDataRole.BackgroundRole and row.duplicate_count > 1:
            return QColor(255, 193, 7, 34)

        if role == Qt.ItemDataRole.ToolTipRole:
            duplicate_tip = ""
            if row.duplicate_count > 1:
                duplicate_tip = f"{self._tr('重复目标：')} {self._tr('共有')} {row.duplicate_count} {self._tr('条规则指向同一清理目标')}\n"
            if col == 2:
                return duplicate_tip + self._display_path(row)
            if col == 3:
                return duplicate_tip + self._tr(row.note)
            if col == 1:
                return duplicate_tip + self._display_name(row)
            if col == 4:
                return row.estimate_error or self._size_text(row)

        if role == Qt.ItemDataRole.UserRole:
            return row

        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid():
            return False
        row = self._rows[index.row()]
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == 0:
            if isinstance(value, Qt.CheckState):
                checked = value == Qt.CheckState.Checked
            else:
                try:
                    checked = int(value) == int(Qt.CheckState.Checked)
                except Exception:
                    checked = bool(value)
            row.checked = checked
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
            return True
        return False

    def flags(self, index):
        if not index.isValid():
            flags = Qt.ItemFlag.ItemIsDropEnabled
            return flags if self._drag_enabled else Qt.ItemFlag.NoItemFlags

        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == 0:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        if self._drag_enabled:
            flags |= Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled
        return flags

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self._tr(self.headers[section])
        return super().headerData(section, orientation, role)

    def clear(self):
        if not self._rows:
            return
        self.beginResetModel()
        self._rows.clear()
        self.endResetModel()

    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def row_at(self, row):
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def all_checked(self, rows=None):
        if rows is None:
            rows = range(len(self._rows))
        rows = list(rows)
        return bool(rows) and all(self._rows[r].checked for r in rows if 0 <= r < len(self._rows))

    def set_all_checked(self, checked, rows=None):
        if not self._rows:
            return
        targets = list(range(len(self._rows))) if rows is None else [r for r in rows if 0 <= r < len(self._rows)]
        if not targets:
            return
        state = bool(checked)
        for r in targets:
            self._rows[r].checked = state
        top_left = self.index(min(targets), 0)
        bottom_right = self.index(max(targets), 0)
        self.dataChanged.emit(top_left, bottom_right, [Qt.ItemDataRole.CheckStateRole])

    def set_drag_enabled(self, enabled):
        self._drag_enabled = bool(enabled)

    def moveRows(self, sourceParent, sourceRow, count, destinationParent, destinationChild):
        if count != 1 or sourceParent.isValid() or destinationParent.isValid():
            return False
        if not (0 <= sourceRow < len(self._rows)):
            return False
        if destinationChild < 0:
            destinationChild = 0
        if destinationChild > len(self._rows):
            destinationChild = len(self._rows)
        if destinationChild in (sourceRow, sourceRow + 1):
            return False

        self.beginMoveRows(QModelIndex(), sourceRow, sourceRow, QModelIndex(), destinationChild)
        row = self._rows.pop(sourceRow)
        if destinationChild > sourceRow:
            destinationChild -= 1
        self._rows.insert(destinationChild, row)
        self.endMoveRows()
        return True

    def sort_by_mode(self, mode):
        if mode == 0:
            return
        if mode == 1:
            key_fn = lambda item: self._display_name(item).lower()
            reverse = False
        elif mode == 2:
            key_fn = lambda item: self._display_path(item).lower()
            reverse = False
        elif mode == 3:
            key_fn = lambda item: int(item.size or 0)
            reverse = True
        else:
            return

        self.layoutAboutToBeChanged.emit()
        self._rows.sort(key=key_fn, reverse=reverse)
        self.layoutChanged.emit()

    def sync_targets(self, sort_mode):
        if sort_mode == 0:
            return [
                (
                    row.name,
                    row.path,
                    row.type,
                    row.checked,
                    row.note,
                    row.is_custom,
                    row.pattern,
                )
                for row in self._rows
            ]
        return [
            (
                row.src_idx,
                (
                    row.name,
                    row.path,
                    row.type,
                    row.checked,
                    row.note,
                    row.is_custom,
                    row.pattern,
                ),
            )
            for row in self._rows
        ]

    def update_size_for_src_idx(self, src_idx, size_val):
        for row_idx, row in enumerate(self._rows):
            if row.src_idx != src_idx:
                continue
            row.size = size_val
            idx = self.index(row_idx, 4)
            self.dataChanged.emit(idx, idx, [Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole])
            break


def build_uninstall_risk_tip(category, is_risky=False, risk_reason=""):
    category = str(category or "用户")
    reason = str(risk_reason or "").strip()
    if category == "系统":
        return f"高风险：系统组件\n{reason}" if reason else "高风险：系统组件"
    if is_risky:
        return f"高风险：可能影响系统或其他软件\n{reason}" if reason else "高风险：可能影响系统或其他软件"
    return reason or "普通项目"


class LazyPagePlaceholder(QWidget):
    def __init__(self, route_key, parent=None):
        super().__init__(parent)
        self.setObjectName(route_key)


class DeferredPageMixin:
    def _init_deferred_stages(self, *stage_names):
        for stage in stage_names:
            setattr(self, f"_{stage}_initialized", False)
            setattr(self, f"_{stage}_pending", False)

    def _stage_ready(self, stage_name):
        return bool(getattr(self, f"_{stage_name}_initialized", False))

    def _ensure_stage(self, stage_name, immediate=False, delay=0, on_ready=None):
        initialized_attr = f"_{stage_name}_initialized"
        pending_attr = f"_{stage_name}_pending"
        if getattr(self, initialized_attr, False):
            return True
        if getattr(self, pending_attr, False) and not immediate:
            return False
        if not immediate:
            setattr(self, pending_attr, True)
            QTimer.singleShot(delay, lambda: self._ensure_stage(stage_name, immediate=True, delay=delay, on_ready=on_ready))
            return False
        setattr(self, pending_attr, False)
        try:
            if callable(on_ready):
                on_ready()
        except Exception:
            setattr(self, initialized_attr, False)
            setattr(self, pending_attr, False)
            raise
        setattr(self, initialized_attr, True)
        return True


class DriveSelector(QWidget):
    """可复用磁盘多选器，基于 CheckBox + RoundMenu(selectable=False) 实现不关闭菜单的连续多选"""
    selectionChanged = Signal()

    def __init__(self, default_checked=None, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.drives = get_available_drives()
        self.drive_checks = {}
        self.drive_states = {}
        self._containers = {}
        self._drive_pbars = {}
        self._menu_last_close = 0

        self.btn = LeftAlignedPushButton("磁盘: (未选择)")
        self.btn.setMinimumWidth(220)
        self.menu = RoundMenu(parent=self)

        for d in self.drives:
            checked = d in (default_checked or set())
            self.drive_states[d] = checked
            chk = CheckBox(d)
            chk.setChecked(checked)
            chk.toggled.connect(lambda checked, _d=d: self._on_toggled(_d, checked))
            
            space_str = ""
            used_ratio = 0.0
            try:
                import shutil
                usage = shutil.disk_usage(d)
                total_gb = usage.total / (1024**3)
                free_gb = usage.free / (1024**3)
                used_ratio = (usage.total - usage.free) / usage.total
                space_str = f"{free_gb:.0f}/{total_gb:.0f}G"
            except Exception:
                pass
                
            container = QWidget()
            container.setFixedHeight(36)
            row_layout = QHBoxLayout(container)
            row_layout.setContentsMargins(8, 0, 8, 0)
            row_layout.setSpacing(6)
            row_layout.addWidget(chk)
            
            if space_str:
                lbl = CaptionLabel(space_str)
                lbl.setTextColor(QColor(120, 120, 120))
                row_layout.addWidget(lbl)
                
                pbar = ProgressBar()
                pbar.setRange(0, 100)
                pbar.setValue(int(used_ratio * 100))
                pbar.setFixedHeight(4)
                pbar.setFixedWidth(36)
                self._drive_pbars[d] = (pbar, used_ratio)
                row_layout.addWidget(pbar)
                
            self.menu.addWidget(container, selectable=False)
            self.drive_checks[d] = chk
            self._containers[d] = container

        self.btn.clicked.connect(self._show_menu)
        layout.addWidget(self.btn)
        self._update_text()
        self._apply_drive_pbar_styles()
        qconfig.themeChanged.connect(self._apply_drive_pbar_styles)
        qconfig.themeChangedFinished.connect(self._apply_drive_pbar_styles)

    def _apply_drive_pbar_styles(self):
        dark = isDarkTheme()
        for d, (pbar, ratio) in self._drive_pbars.items():
            color = ("#ff6b6b" if dark else "#e81123") if ratio > 0.90 else ("#4fa8e8" if dark else "#0078d4")
            pbar.setStyleSheet(f"QProgressBar::chunk {{ background-color: {color}; border-radius: 2px; }}")

    def selected_drives(self):
        return [d for d, s in self.drive_states.items() if s]

    def set_drive_visible(self, drive, visible):
        if drive in self._containers:
            self._containers[drive].setVisible(visible)
            if not visible:
                self.drive_states[drive] = False
                self.drive_checks[drive].setChecked(False)
        self._update_text()

    def _on_toggled(self, drive, checked):
        self.drive_states[drive] = checked
        self._update_text()
        self.selectionChanged.emit()

    def _show_menu(self):
        if time.time() - self._menu_last_close < 0.2:
            return
        self.menu.exec(self.btn.mapToGlobal(QPoint(0, self.btn.height() + 2)))
        self._menu_last_close = time.time()

    def _update_text(self):
        sel = self.selected_drives()
        if not sel:
            txt = "磁盘: (未选择)"
        elif len(sel) == 1:
            txt = f"磁盘: {sel[0]}"
        else:
            txt = f"磁盘: {sel[0]} 等 {len(sel)} 个"
        self.btn.setText(txt)
        self.btn.setToolTip(f"已选磁盘: {', '.join(sel)}" if sel else "未选择磁盘")


class CheckableDictTableModel(QAbstractTableModel):
    def _coerce_check_state(self, value):
        if isinstance(value, Qt.CheckState):
            return value == Qt.CheckState.Checked
        try:
            return int(value) == int(Qt.CheckState.Checked)
        except Exception:
            return bool(value)

    def _set_checked_for_index(self, index, value):
        if not index.isValid() or index.column() != 0:
            return False
        row = self._rows[index.row()]
        row["checked"] = self._coerce_check_state(value)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
        return True


class BigFileTableModel(CheckableDictTableModel):
    headers = [" ", "文件名", "大小", "路径"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return 4

    def _tr(self, text):
        try:
            parent = self.parent()
            win = parent.window() if parent is not None and hasattr(parent, "window") else None
            if win is not None and hasattr(win, "tr_text"):
                return win.tr_text(text)
        except Exception:
            pass
        return text

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.CheckStateRole and col == 0:
            return Qt.CheckState.Checked if row["checked"] else Qt.CheckState.Unchecked

        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            if col == 1:
                return row["name"]
            if col == 2:
                return row["size_text"]
            if col == 3:
                return row["path"]
            return ""

        if role == Qt.ItemDataRole.TextAlignmentRole and col == 2:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        if role == Qt.ItemDataRole.ToolTipRole:
            if col == 3:
                return row["path"]
            if col == 1:
                return row["name"]

        if role == Qt.ItemDataRole.UserRole:
            return row

        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid():
            return False
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == 0:
            return self._set_checked_for_index(index, value)
        return False

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == 0:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self._tr(self.headers[section])
        return super().headerData(section, orientation, role)

    def clear(self):
        if not self._rows:
            return
        self.beginResetModel()
        self._rows.clear()
        self.endResetModel()

    def add_rows(self, rows):
        if not rows:
            return
        start = len(self._rows)
        end = start + len(rows) - 1
        self.beginInsertRows(QModelIndex(), start, end)
        self._rows.extend(rows)
        self.endInsertRows()

    def sort(self, column, order=Qt.SortOrder.AscendingOrder):
        reverse = order == Qt.SortOrder.DescendingOrder
        if column == 1:
            key_fn = lambda item: os.path.normcase(item["name"])
        elif column == 2:
            key_fn = lambda item: item["size"]
        elif column == 3:
            key_fn = lambda item: os.path.normcase(item["path"])
        else:
            return

        self.layoutAboutToBeChanged.emit()
        self._rows.sort(key=key_fn, reverse=reverse)
        self.layoutChanged.emit()

    def checked_paths(self):
        return [row["path"] for row in self._rows if row.get("checked") and row.get("path")]

    def all_checked(self):
        return bool(self._rows) and all(row.get("checked") for row in self._rows)

    def set_all_checked(self, checked):
        if not self._rows:
            return
        state = bool(checked)
        for row in self._rows:
            row["checked"] = state
        top_left = self.index(0, 0)
        bottom_right = self.index(len(self._rows) - 1, 0)
        self.dataChanged.emit(top_left, bottom_right, [Qt.ItemDataRole.CheckStateRole])

    def path_at(self, row):
        if 0 <= row < len(self._rows):
            return self._rows[row].get("path", "")
        return ""


class MoreCleanTableModel(CheckableDictTableModel):
    headers = [" ", "类型", "名称", "详细/大小", "路径(注册表键)"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return 5

    def _tr(self, text):
        try:
            parent = self.parent()
            win = parent.window() if parent is not None and hasattr(parent, "window") else None
            if win is not None and hasattr(win, "tr_text"):
                return win.tr_text(text)
        except Exception:
            pass
        return text

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.CheckStateRole and col == 0:
            return Qt.CheckState.Checked if row["checked"] else Qt.CheckState.Unchecked

        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            if col == 1:
                return self._tr(row["type"])
            if col == 2:
                return row["name"]
            if col == 3:
                return row["detail"]
            if col == 4:
                return row["path"]
            return ""

        if role == Qt.ItemDataRole.TextAlignmentRole and col == 1:
            return int(Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter)

        if role == Qt.ItemDataRole.ForegroundRole and col == 1:
            tp = row["type"]
            if tp == "系统":
                return QColor(196, 92, 32)
            if tp == "外部":
                return QColor(0, 120, 215) if not isDarkTheme() else QColor(120, 180, 255)
            if tp == "未知":
                return QColor(180, 120, 0)

        if role == Qt.ItemDataRole.ToolTipRole:
            if col in (2, 3, 4):
                return row["path"] if col == 4 else row["detail"] if col == 3 else row["name"]

        if role == Qt.ItemDataRole.UserRole:
            return row

        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid():
            return False
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == 0:
            return self._set_checked_for_index(index, value)
        return False

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == 0:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self._tr(self.headers[section])
        return super().headerData(section, orientation, role)

    def clear(self):
        if not self._rows:
            return
        self.beginResetModel()
        self._rows.clear()
        self.endResetModel()

    def add_rows(self, rows):
        if not rows:
            return
        start = len(self._rows)
        end = start + len(rows) - 1
        self.beginInsertRows(QModelIndex(), start, end)
        self._rows.extend(rows)
        self.endInsertRows()

    def all_checked(self):
        return bool(self._rows) and all(row.get("checked") for row in self._rows)

    def set_all_checked(self, checked):
        if not self._rows:
            return
        state = bool(checked)
        for row in self._rows:
            row["checked"] = state
        top_left = self.index(0, 0)
        bottom_right = self.index(len(self._rows) - 1, 0)
        self.dataChanged.emit(top_left, bottom_right, [Qt.ItemDataRole.CheckStateRole])

    def checked_entries(self):
        return [row for row in self._rows if row.get("checked")]

    def row_at(self, row):
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None


class UninstallTableModel(CheckableDictTableModel):
    headers = [" ", "分类", "名称", "版本", "发布者", "安装目录", "隐藏卸载命令"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []
        self._icon_provider = QFileIconProvider()
        self._default_icon = FIF.APPLICATION.icon()
        self._icon_cache = {"": self._default_icon}
        self._visible_rows = set()

    def _icon_for_path(self, icon_path):
        key = str(icon_path or "").strip()
        cached = self._icon_cache.get(key)
        if cached is not None:
            return cached
        icon = self._default_icon
        if key and os.path.exists(key):
            try:
                candidate = self._icon_provider.icon(QFileInfo(key))
                if not candidate.isNull():
                    icon = candidate
            except Exception:
                pass
        self._icon_cache[key] = icon
        return icon

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return len(self._rows)

    def columnCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return 7

    def _tr(self, text):
        try:
            parent = self.parent()
            win = parent.window() if parent is not None and hasattr(parent, "window") else None
            if win is not None and hasattr(win, "tr_text"):
                return win.tr_text(text)
        except Exception:
            pass
        return text

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = index.column()

        if role == Qt.ItemDataRole.CheckStateRole and col == 0:
            return Qt.CheckState.Checked if row["checked"] else Qt.CheckState.Unchecked

        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            if col == 1:
                return self._tr(row["category"])
            if col == 2:
                return row["name"]
            if col == 3:
                return row["version"]
            if col == 4:
                return row["publisher"]
            if col == 5:
                return row["location"]
            if col == 6:
                return row["cmd"]
            return ""

        if role == Qt.ItemDataRole.DecorationRole and col == 2:
            if index.row() not in self._visible_rows:
                return self._default_icon
            return self._icon_for_path(row.get("icon_path", ""))

        if role == Qt.ItemDataRole.ForegroundRole and col == 1:
            category = row["category"]
            if category == "系统":
                return QColor(196, 92, 32)
            if row.get("is_risky"):
                return QColor(180, 120, 0)
            return QColor(96, 96, 96)

        if role == Qt.ItemDataRole.ToolTipRole and col in (1, 2, 5):
            if col in (1, 2):
                return self._tr(build_uninstall_risk_tip(row.get("category", "用户"), row.get("is_risky", False), row.get("risk_reason", "")))
            return row.get("location", "")

        if role == Qt.ItemDataRole.UserRole:
            return row

        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid():
            return False
        if role == Qt.ItemDataRole.CheckStateRole and index.column() == 0:
            return self._set_checked_for_index(index, value)
        return False

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == 0:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
        return flags

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self._tr(self.headers[section])
        return super().headerData(section, orientation, role)

    def clear(self):
        if not self._rows:
            return
        self.beginResetModel()
        self._rows.clear()
        self._visible_rows.clear()
        self.endResetModel()

    def add_rows(self, rows):
        if not rows:
            return
        start = len(self._rows)
        end = start + len(rows) - 1
        self.beginInsertRows(QModelIndex(), start, end)
        self._rows.extend(rows)
        self.endInsertRows()

    def row_at(self, row):
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def set_visible_row_range(self, first_row, last_row):
        total = len(self._rows)
        if total <= 0:
            if self._visible_rows:
                self._visible_rows.clear()
            return
        first = max(0, int(first_row))
        last = min(total - 1, int(last_row))
        new_visible = set(range(first, last + 1)) if last >= first else set()
        if new_visible == self._visible_rows:
            return
        changed = self._visible_rows.symmetric_difference(new_visible)
        self._visible_rows = new_visible
        if not changed:
            return
        top = min(changed)
        bottom = max(changed)
        self.dataChanged.emit(self.index(top, 2), self.index(bottom, 2), [Qt.ItemDataRole.DecorationRole])


def toggle_select_all(tbl, btn, check_hidden=False):
    """切换表格全选/取消全选，并更新按钮文字和图标"""
    rows = list(range(tbl.rowCount())) if check_hidden else [
        r for r in range(tbl.rowCount()) if not tbl.isRowHidden(r)
    ]
    if not rows:
        return
    all_checked = all(is_row_checked(tbl, r) for r in rows)
    new_state = not all_checked
    for r in rows:
        set_row_checked(tbl, r, new_state)
    if new_state:
        btn.setText("取消全选")
        btn.setIcon(FIF.CLOSE)
    else:
        btn.setText("全选")
        btn.setIcon(FIF.ACCEPT)


def make_title_row(icon: FIF, text: str):
    row = QHBoxLayout(); row.setSpacing(8)
    iw = IconWidget(icon); iw.setFixedSize(24, 24); row.addWidget(iw)
    lbl = TitleLabel(text); setFont(lbl, 22, QFont.Weight.Bold); row.addWidget(lbl)
    row.addStretch(); return row

def make_settings_button(icon: FIF, text: str, on_click):
    action = TransparentPushButton(icon, text); action.setFixedHeight(30)
    action.clicked.connect(lambda checked=False: on_click())
    return action

def auto_policy_button_text():
    store = cleaner_core.current_store()
    policy = dict(cleaner_core.DEFAULT_AUTO_POLICY, **(store.get("auto_policy", {}) if store else {}))
    return "运行条件 · 已启用" if policy["enabled"] else "运行条件 · 未启用"

def duplicate_policy_button_text():
    store = cleaner_core.current_store()
    strategy = (store.get("duplicate_policy", {}) if store else {}).get("strategy", "path")
    return {"newest": "保留策略 · 最新修改", "oldest": "保留策略 · 最旧修改",
            "preferred": "保留策略 · 指定目录"}.get(strategy, "保留策略 · 按路径顺序")

RULE_GLOB_DEFAULT_PATTERN = "thumbcache*.db"
HIGH_RISK_GLOB_EXTENSIONS = {
    ".exe", ".dll", ".sys", ".msi", ".bat", ".cmd", ".ps1",
    ".reg", ".com", ".scr", ".drv", ".ocx"
}
RULE_STATE_FILE_VERSION = 2
RULE_STATE_KEY_MODE = "rule_token"

def normalize_rule_pattern(tp, pattern="", note=""):
    if tp != "glob":
        return ""

    raw = str(pattern or "").strip()
    if raw:
        return raw

    note_text = str(note or "").strip()
    if any(ch in note_text for ch in ("*", "?", "[")):
        return note_text

    return RULE_GLOB_DEFAULT_PATTERN

def parse_rule_entry(entry, force_custom=None):
    if not isinstance(entry, (list, tuple)) or len(entry) < 5:
        return None

    nm, pa, tp, en, nt = entry[0], entry[1], entry[2], entry[3], entry[4]
    if force_custom is None:
        is_custom = bool(entry[5]) if len(entry) >= 6 else False
    else:
        is_custom = bool(force_custom)

    pattern = normalize_rule_pattern(tp, entry[6] if len(entry) >= 7 else "", nt)
    return (nm, pa, tp, bool(en), nt, is_custom, pattern)

def serialize_rule_entry(entry):
    parsed = parse_rule_entry(entry)
    if not parsed:
        return None
    nm, pa, tp, en, nt, is_custom, pattern = parsed
    if tp == "glob":
        return [nm, pa, tp, en, nt, is_custom, pattern]
    return [nm, pa, tp, en, nt, is_custom]

def make_rule_key(nm, pa, tp, pattern=""):
    return (nm, pa, tp, normalize_rule_pattern(tp, pattern, ""))

def make_rule_target_key(entry):
    parsed = parse_rule_entry(entry)
    if not parsed:
        return None
    _, pa, tp, _, nt, _, pattern = parsed
    target = expand_env(pa)
    try:
        target = os.path.normcase(os.path.abspath(target))
    except Exception:
        target = os.path.normcase(str(target or ""))
    return (
        str(tp or "").strip().lower(),
        target,
        normalize_rule_pattern(tp, pattern, nt).lower() if tp == "glob" else "",
    )

def make_rule_state_base_key(entry):
    parsed = parse_rule_entry(entry)
    if not parsed:
        return ""
    nm, pa, tp, _, nt, is_custom, pattern = parsed
    payload = [
        str(nm or ""),
        str(pa or ""),
        str(tp or ""),
        str(nt or ""),
        bool(is_custom),
        normalize_rule_pattern(tp, pattern, nt),
    ]
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

def _make_rule_state_token(base_key, occurrence):
    return json.dumps([str(base_key or ""), int(occurrence or 0)], ensure_ascii=False, separators=(",", ":"))

def _iter_rule_state_entries(targets):
    counts = defaultdict(int)
    for entry in targets:
        parsed = parse_rule_entry(entry)
        if not parsed:
            continue
        base_key = make_rule_state_base_key(parsed)
        token = _make_rule_state_token(base_key, counts[base_key])
        counts[base_key] += 1
        yield token, parsed

def build_saved_rule_state(targets):
    order = []
    states = {}
    for token, parsed in _iter_rule_state_entries(targets):
        order.append(token)
        states[token] = bool(parsed[3])
    return {
        "version": RULE_STATE_FILE_VERSION,
        "key_mode": RULE_STATE_KEY_MODE,
        "order": order,
        "states": states,
    }

def apply_saved_rule_state(targets, saved_state):
    result = [parsed for _, parsed in _iter_rule_state_entries(targets)]
    if not isinstance(saved_state, dict):
        return result

    if "order" in saved_state and "states" in saved_state:
        order = saved_state.get("order", [])
        states = saved_state.get("states", {})
    else:
        order = []
        states = saved_state

    if saved_state.get("key_mode") == RULE_STATE_KEY_MODE:
        if isinstance(order, list):
            remaining = {token: entry for token, entry in _iter_rule_state_entries(result)}
            reordered = []
            for token in order:
                if token in remaining:
                    reordered.append(remaining.pop(token))
            reordered.extend(remaining.values())
            result = reordered

        if isinstance(states, dict):
            updated = []
            for token, entry in _iter_rule_state_entries(result):
                if token in states:
                    nm, pa, tp, _, nt, is_c, pattern = entry
                    entry = (nm, pa, tp, bool(states[token]), nt, is_c, pattern)
                updated.append(entry)
            result = updated
        return result

    if isinstance(order, list):
        remaining = list(result)
        reordered = []
        for name in order:
            for idx, entry in enumerate(remaining):
                if str(entry[0]) == str(name):
                    reordered.append(remaining.pop(idx))
                    break
        reordered.extend(remaining)
        result = reordered

    if isinstance(states, dict):
        updated = []
        for entry in result:
            nm, pa, tp, _, nt, is_c, pattern = entry
            if nm in states:
                entry = (nm, pa, tp, bool(states[nm]), nt, is_c, pattern)
            updated.append(entry)
        result = updated
    return result

def rule_display_target(pa, tp, pattern=""):
    if tp == "glob":
        return f"{pa} | {normalize_rule_pattern(tp, pattern, '')}"
    return pa

def get_rule_runtime_risk(entry):
    parsed = parse_rule_entry(entry)
    if not parsed:
        return ""

    nm, pa, tp, _, _, _, pattern = parsed
    raw_path = norm_path(pa)
    if not raw_path:
        return ""

    dump_rule_names = {"livekernelreports", "minidump", "memory.dmp"}
    if str(nm or "").strip().lower() in dump_rule_names:
        return f"{nm}：诊断转储文件，删除后会影响蓝屏或内核故障排查"

    drive, tail = os.path.splitdrive(raw_path)
    if drive and tail in ("\\", ""):
        return f"{nm}：目标指向磁盘根目录 {display_path(raw_path)}"

    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    program_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    user_root = os.path.join(os.path.splitdrive(raw_path)[0] + "\\", "Users") if drive else r"C:\Users"

    dangerous_roots = [
        system_root,
        program_files,
        program_files_x86,
        os.environ.get("USERPROFILE", ""),
        user_root
    ]

    norm_raw = os.path.normcase(os.path.abspath(raw_path))
    for candidate in dangerous_roots:
        if not candidate:
            continue
        norm_candidate = os.path.normcase(os.path.abspath(candidate))
        if norm_raw == norm_candidate:
            return f"{nm}：目标指向高风险目录 {display_path(raw_path)}"

    if tp == "glob":
        rule_pattern = normalize_rule_pattern(tp, pattern, "")
        lower_pattern = rule_pattern.lower()
        if any(ext in lower_pattern for ext in HIGH_RISK_GLOB_EXTENSIONS):
            return f"{nm}：匹配模式可能命中可执行或系统文件 ({rule_pattern})"

    return ""

def load_rule_keys(raw_items):
    keys = set()
    for item in raw_items or []:
        if isinstance(item, (list, tuple)) and len(item) >= 3:
            nm, pa, tp = item[0], item[1], item[2]
            pattern = item[3] if len(item) >= 4 else ""
            keys.add(make_rule_key(nm, pa, tp, pattern))
    return keys

def app_root_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return source_root_dir()

def get_runtime_config_dir():
    app_dir = app_root_dir()
    default_dir = os.path.join(app_dir, "configs")
    locator_path = os.path.join(app_dir, "cdisk_cleaner_bootstrap.json")
    try:
        if os.path.exists(locator_path):
            with open(locator_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            cfg_dir = str(payload.get("config_dir", "")).strip()
            if cfg_dir:
                return os.path.abspath(os.path.expandvars(cfg_dir))
    except Exception as e:
        log_background_error("读取运行时配置目录失败", e)
    return default_dir

def get_runtime_config_paths(config_dir=None):
    target_dir = os.path.abspath(os.path.expandvars(config_dir or get_runtime_config_dir()))
    return {
        "config_dir": target_dir,
        "global": os.path.join(target_dir, "cdisk_cleaner_global_settings.json"),
        "custom": os.path.join(target_dir, "cdisk_cleaner_custom_rules.json"),
        "config": os.path.join(target_dir, "cdisk_cleaner_config.json")
    }

def normalize_theme_mode(theme_mode):
    mode = str(theme_mode or "").strip().lower()
    return mode if mode in THEME_MODE_LABELS else "auto"

def resolve_theme_enum(theme_mode):
    mode = normalize_theme_mode(theme_mode)
    return {
        "auto": Theme.AUTO,
        "light": Theme.LIGHT,
        "dark": Theme.DARK
    }.get(mode, Theme.AUTO)

def normalize_language_mode(language_mode):
    mode = str(language_mode or "").strip().lower().replace("-", "_")
    return mode if mode in LANGUAGE_MODE_LABELS else "auto"

def detect_system_language():
    try:
        name = QLocale.system().name().lower().replace("-", "_")
    except Exception:
        name = ""
    return "en_us" if name.startswith("en") else "zh_cn"

def resolve_language_mode(language_mode):
    mode = normalize_language_mode(language_mode)
    return detect_system_language() if mode == "auto" else mode

def language_cache_path(lang, config_dir=None):
    cfg = os.path.abspath(os.path.expandvars(config_dir or get_runtime_config_dir()))
    return os.path.join(cfg, "i18n", f"{lang}.json")

def language_manifest_cache_path(config_dir=None):
    cfg = os.path.abspath(os.path.expandvars(config_dir or get_runtime_config_dir()))
    return os.path.join(cfg, "i18n", "manifest.json")

def bundled_language_file(name):
    return resource_path(os.path.join("i18n", name))

def _normalize_language_manifest(payload):
    if not isinstance(payload, dict):
        return {}
    raw_items = payload.get("languages", payload.get("packs", payload))
    if isinstance(raw_items, dict):
        iterator = raw_items.items()
    elif isinstance(raw_items, list):
        iterator = []
        pairs = []
        for item in raw_items:
            if isinstance(item, dict):
                code = item.get("code") or item.get("lang") or item.get("id")
                pairs.append((code, item))
        iterator = pairs
    else:
        iterator = []

    manifest = {}
    for code, item in iterator:
        lang = normalize_language_mode(code)
        if lang in ("auto", "zh_cn"):
            continue
        if isinstance(item, str):
            url = item
            label = LANGUAGE_MODE_LABELS.get(lang, lang)
        elif isinstance(item, dict):
            url = item.get("url") or item.get("download_url") or item.get("href") or ""
            label = item.get("label") or item.get("name") or LANGUAGE_MODE_LABELS.get(lang, lang)
        else:
            continue
        url = str(url or "").strip()
        if url:
            manifest[lang] = {"url": url, "label": str(label or lang)}
    return manifest

def load_language_manifest(config_dir=None, prefer_cloud=True, timeout=6):
    cache_path = language_manifest_cache_path(config_dir)
    if prefer_cloud:
        try:
            with _urlopen(LANGUAGE_MANIFEST_URL, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
            payload = json.loads(raw)
            manifest = _normalize_language_manifest(payload)
            if manifest:
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                write_text_file_atomic(cache_path, json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                append_session_log_line("[语言] 已下载语言包列表")
                return manifest
        except Exception as e:
            log_sampled_background_error("下载语言包列表失败", e, limit=2)

    try:
        bundled_path = bundled_language_file("manifest.json")
        if os.path.exists(bundled_path):
            with open(bundled_path, "r", encoding="utf-8") as f:
                manifest = _normalize_language_manifest(json.load(f))
            if manifest:
                append_session_log_line("[语言] 已加载内置语言包列表")
                return manifest
    except Exception as e:
        log_sampled_background_error("读取内置语言包列表失败", e, limit=2)

    try:
        if os.path.exists(cache_path):
            with open(cache_path, "r", encoding="utf-8") as f:
                manifest = _normalize_language_manifest(json.load(f))
            if manifest:
                append_session_log_line("[语言] 已加载缓存语言包列表")
                return manifest
    except Exception as e:
        log_sampled_background_error("读取语言包列表缓存失败", e, limit=2)
    return {}

def _normalize_language_pack(payload):
    if not isinstance(payload, dict):
        return {}
    data = payload.get("translations", payload)
    if not isinstance(data, dict):
        return {}
    return {
        str(k): str(v)
        for k, v in data.items()
        if str(k).strip() and str(v).strip()
    }

def load_language_pack(lang, config_dir=None, prefer_cloud=True, timeout=6, manifest=None):
    lang = normalize_language_mode(lang)
    if lang in ("auto", "zh_cn"):
        return {}
    cache_path = language_cache_path(lang, config_dir)
    manifest = manifest or {}
    url = ""
    if isinstance(manifest.get(lang), dict):
        url = manifest.get(lang, {}).get("url", "")
    elif isinstance(manifest.get(lang), str):
        url = manifest.get(lang, "")
    if not url:
        url = LANGUAGE_PACK_URLS.get(lang, "")

    if prefer_cloud and url:
        try:
            with _urlopen(url, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
            payload = json.loads(raw)
            pack = _normalize_language_pack(payload)
            if pack:
                # Older cloud packs may omit labels introduced by this build.
                # Keep bundled translations as defaults while allowing cloud
                # corrections to override keys that it does provide.
                bundled_path = bundled_language_file(f"{lang}.json")
                if os.path.isfile(bundled_path):
                    with open(bundled_path, "r", encoding="utf-8") as stream:
                        merged = _normalize_language_pack(json.load(stream))
                    merged.update(pack)
                    pack = merged
                    payload = dict(payload, translations=pack)
                os.makedirs(os.path.dirname(cache_path), exist_ok=True)
                write_text_file_atomic(cache_path, json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                append_session_log_line(f"[语言] 已下载语言包: {lang}")
                return pack
        except Exception as e:
            log_sampled_background_error(f"下载语言包失败:{lang}", e, limit=2)

    try:
        bundled_path = bundled_language_file(f"{lang}.json")
        if os.path.exists(bundled_path):
            with open(bundled_path, "r", encoding="utf-8") as f:
                pack = _normalize_language_pack(json.load(f))
            if pack:
                append_session_log_line(f"[语言] 已加载内置语言包: {lang}")
                return pack
    except Exception as e:
        log_sampled_background_error(f"读取内置语言包失败:{lang}", e, limit=2)

    try:
        if os.path.exists(cache_path):
            with open(cache_path, "r", encoding="utf-8") as f:
                pack = _normalize_language_pack(json.load(f))
            if pack:
                append_session_log_line(f"[语言] 已加载缓存语言包: {lang}")
                return pack
    except Exception as e:
        log_sampled_background_error(f"读取语言包缓存失败:{lang}", e, limit=2)
    return {}

def load_runtime_global_settings(config_dir=None):
    paths = get_runtime_config_paths(config_dir)
    return read_json_file(paths["global"], default={}, expected_type=dict, log_context="读取运行时全局设置失败")

def load_runtime_targets_and_settings():
    paths = get_runtime_config_paths()
    global_settings = {
        "auto_save": True,
        "preview_before_cleanup": False,
        "estimate_on_startup": False,
        "language_mode": "auto",
        "update_channel": "stable",
        "protect_builtin_rules": True,
        "deleted_builtin_rules": []
    }
    payload = read_json_file(paths["global"], default={}, expected_type=dict, log_context="读取运行时全局设置失败")
    if isinstance(payload, dict):
        global_settings.update(payload)

    targets = [parse_rule_entry(t) for t in default_clean_targets()]
    targets = [t for t in targets if t]
    deleted_builtin_rule_keys = load_rule_keys(global_settings.get("deleted_builtin_rules", []))
    if deleted_builtin_rule_keys:
        targets = [t for t in targets if make_rule_key(t[0], t[1], t[2], t[6]) not in deleted_builtin_rule_keys]

    customs = read_json_file(paths["custom"], default=[], expected_type=list, log_context="读取运行时自定义规则失败")
    for item in customs:
        parsed = parse_rule_entry(item, force_custom=True)
        if parsed:
            targets.append(parsed)

    saved_state = read_json_file(paths["config"], default=None, log_context="读取运行时勾选状态失败")
    if saved_state is not None:
        targets = apply_saved_rule_state(targets, saved_state)

    return paths["config_dir"], global_settings, targets

def _run_scheduled_clean(targets, permanent_delete, log):
    plan = cleaner_core.build_plan(targets, protected=is_protected_system_path)
    result = cleaner_core.execute_plan(plan, delete_path, permanent_delete, log=log,
                                       protected=is_protected_system_path, kind="定时常规清理")
    log(f"[常规清理] 完成：成功 {result['success']}，失败 {result['failed']}，跳过 {result['skipped']}")
    if result["failed"]:
        raise RuntimeError(f"定时清理有 {result['failed']} 个项目失败，请查看清理历史")


def _run_scheduled_empty_dirs(permanent_delete, log):
    """Scan and delete empty folders across all drives (空文件夹清理)."""
    log("[空文件夹清理] 开始扫描...")
    roots = get_available_drives()
    _, dirs = _walk_files_headless(roots, DEFAULT_EXCLUDES, workers=4, collect_dirs=True)
    dirs.sort(key=len, reverse=True)
    empty_set = set()
    for d in dirs:
        try:
            if is_directory_empty(d, known_empty_dirs=empty_set):
                empty_set.add(d)
        except Exception as e:
            log_sampled_background_error("定时任务空文件夹扫描", e)
    if not empty_set:
        log("[空文件夹清理] 未发现空文件夹")
        return
    log(f"[空文件夹清理] 发现 {len(empty_set)} 个空文件夹，开始清理")
    ok = fl = sk = 0
    for d in empty_set:
        result = delete_empty_directory_safely(d, permanent_delete, log)
        if result == "deleted":
            ok += 1
        elif result in {"missing", "not-empty"}:
            sk += 1
        else:
            fl += 1
    log(f"[空文件夹清理] 完成：成功 {ok}，失败 {fl}，跳过 {sk}")


def _run_scheduled_shortcuts(permanent_delete, log):
    """Scan and delete broken shortcuts across all drives (无效快捷方式清理)."""
    log("[无效快捷方式] 开始扫描...")
    roots = get_available_drives()
    files, _ = _walk_files_headless(roots, DEFAULT_EXCLUDES, workers=4, ext_filter=".lnk", collect_files=True)

    invalid = []
    for p in files:
        detail = get_invalid_shortcut_detail(p, log_context="定时任务解析快捷方式")
        if detail:
            invalid.append((p, detail))

    if not invalid:
        log("[无效快捷方式] 未发现无效快捷方式")
        return
    log(f"[无效快捷方式] 发现 {len(invalid)} 个无效快捷方式，开始清理")
    ok = fl = 0
    for p, detail in invalid:
        log(f"[无效快捷方式] {os.path.basename(p)} -> {detail}")
        if delete_path(p, permanent_delete, log):
            ok += 1
        else:
            fl += 1
    log(f"[无效快捷方式] 完成：成功 {ok}，失败 {fl}")

def _run_scheduled_registry_cleanup(log):
    log("[卸载注册表检查] 开始扫描（安全模式：仅报告，不自动删除）...")
    keys_to_check = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall")
    ]
    invalid_paths = []
    scan_errors = []
    error_count = 0

    for hkey, subkey_str in keys_to_check:
        try:
            with winreg.OpenKey(hkey, subkey_str) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        sub_name = winreg.EnumKey(key, i)
                        with winreg.OpenKey(key, sub_name) as sub_key:
                            try:
                                install_loc, _ = winreg.QueryValueEx(sub_key, "InstallLocation")
                            except OSError:
                                install_loc = ""
                            if install_loc and not os.path.exists(install_loc):
                                invalid_paths.append(
                                    f"{'HKLM' if hkey == winreg.HKEY_LOCAL_MACHINE else 'HKCU'}\\{subkey_str}\\{sub_name}"
                                )
                    except OSError as e:
                        error_count += 1
                        append_error_sample(scan_errors, f"{subkey_str} 第 {i + 1} 项读取失败 -> {format_exception_text(e)}")
        except OSError as e:
            error_count += 1
            append_error_sample(scan_errors, f"{subkey_str} 无法打开 -> {format_exception_text(e)}")

    if error_count:
        emit_error_summary(log, "卸载注册表扫描异常", scan_errors, error_count)

    if not invalid_paths:
        log("[卸载注册表检查] 未发现安装目录缺失的卸载注册表项")
        return

    log(f"[卸载注册表检查] 发现 {len(invalid_paths)} 个疑似项；为避免误删，定时任务不会自动删除")
    for reg_path in invalid_paths:
        log(f"[卸载注册表检查] 疑似安装目录缺失: {reg_path}")
    log(f"[卸载注册表检查] 完成：报告 {len(invalid_paths)} 项，删除 0 项")

def _verify_uninstall_result_messages(app_name, install_dir, reg_path):
    verify_ok, messages = evaluate_uninstall_result(app_name, install_dir, reg_path)
    _ = verify_ok
    return messages

def evaluate_uninstall_result(app_name, install_dir, reg_path):
    messages = []
    has_remaining = False
    path_text = norm_path(install_dir)
    if path_text and os.path.exists(path_text):
        messages.append(f"[卸载校验] {app_name} 安装目录仍存在: {path_text}")
        has_remaining = True
    if reg_path:
        hive_name, _, subkey = reg_path.partition("\\")
        hive_map = {
            "HKLM": winreg.HKEY_LOCAL_MACHINE,
            "HKCU": winreg.HKEY_CURRENT_USER,
            "HKCR": winreg.HKEY_CLASSES_ROOT
        }
        hkey = hive_map.get(hive_name)
        if hkey and subkey:
            try:
                with winreg.OpenKey(hkey, subkey):
                    messages.append(f"[卸载校验] {app_name} 卸载注册表项仍存在")
                    has_remaining = True
            except OSError:
                pass
    if not messages:
        messages.append(f"[卸载校验] {app_name} 主要卸载痕迹已移除")
    return (not has_remaining), messages

def _run_scheduled_standard_uninstall(config_dir, task_name, log):
    preset = get_scheduled_task_preset(task_name, config_dir)
    uninstall_cfg = preset.get("uninstall_std", {}) if isinstance(preset, dict) else {}
    items = uninstall_cfg.get("items", []) if isinstance(uninstall_cfg, dict) else []
    if not items:
        log("[应用标准卸载] 当前任务未配置待卸载应用，跳过")
        return

    prefer_silent = bool(uninstall_cfg.get("prefer_silent", False))
    timeout_sec = max(30, int(uninstall_cfg.get("timeout_sec", 1200) or 1200))

    installed, scan_errors, error_count = scan_installed_software_entries()
    if error_count:
        emit_error_summary(log, "应用扫描异常", scan_errors, error_count)

    installed_by_reg = {}
    for item in installed:
        reg_path = str(item.get("reg", "")).strip()
        if reg_path:
            installed_by_reg[reg_path.lower()] = item

    ok = fl = sk = 0
    for raw_item in items:
        if not isinstance(raw_item, dict):
            continue
        reg_path = str(raw_item.get("reg", "")).strip()
        app_name = str(raw_item.get("name", "")).strip() or reg_path or "未知应用"
        current = installed_by_reg.get(reg_path.lower()) if reg_path else None
        if not current:
            sk += 1
            log(f"[应用标准卸载] 跳过 {app_name}：当前未在卸载列表中找到")
            continue
        if current.get("risk_kind") in {"critical", "system"}:
            sk += 1
            log(f"[应用标准卸载] 跳过 {current['name']}：属于高风险/系统组件，不支持定时自动卸载")
            continue
        cmd = current.get("cmd", "")
        quiet_cmd = current.get("quiet_cmd", "")
        if not cmd and not quiet_cmd:
            sk += 1
            log(f"[应用标准卸载] 跳过 {current['name']}：未提供卸载命令")
            continue

        state, _ = run_uninstall_command(
            current["name"],
            cmd,
            quiet_command=quiet_cmd,
            prefer_silent=prefer_silent,
            timeout_sec=timeout_sec,
            log_fn=log,
            prefix="[应用标准卸载]"
        )
        if state == "ok":
            ok += 1
            for msg in evaluate_uninstall_result(current["name"], current.get("location", ""), current.get("reg", ""))[1]:
                log(msg)
        elif state == "skipped":
            sk += 1
        else:
            fl += 1

    log(f"[应用标准卸载] 完成：成功 {ok}，失败 {fl}，跳过 {sk}")


SCHEDULED_FEATURE_LABELS = {
    "clean": "常规清理",
    "empty_dirs": "空文件夹清理",
    "shortcuts": "无效快捷方式清理",
    "registry_cleanup": "卸载注册表检查（只报告）",
    "uninstall_std": "应用标准卸载",
}


def run_scheduled_job(permanent_delete=True, features=None, task_name=""):
    config_dir, _, _ = load_runtime_targets_and_settings()
    store = cleaner_core.configure(config_dir)
    try:
        with cleaner_core.JobLock(config_dir):
            policy = dict(cleaner_core.DEFAULT_AUTO_POLICY, **store.get("auto_policy", {}))
            allowed, reason = cleaner_core.check_auto_policy(policy, store.get("auto_last_run", 0))
            if not allowed:
                store.record("定时任务跳过", {"task": task_name, "reason": reason, "state": "skipped"})
                return 0
            # Reserve the cooldown before side effects, including failed runs.
            if policy.get("enabled"):
                store.set("auto_last_run", time.time())
            code = _run_scheduled_job_impl(permanent_delete, features, task_name)
            if policy.get("enabled") and policy.get("notify"):
                try:
                    cleaner_core.notify_maintenance("自动维护已完成" if code == 0 else "自动维护失败，请查看清理历史")
                except Exception as e:
                    store.record("维护通知失败", {"error": str(e)})
            return code
    except Exception as e:
        store.record("定时任务失败", {"task": task_name, "state": "failed", "error": str(e)})
        write_text_file_atomic(os.path.join(scheduled_log_dir(config_dir),
                               f"scheduled_failure_{time.strftime('%Y%m%d_%H%M%S')}.log"), str(e))
        return 1


def _run_scheduled_job_impl(permanent_delete=True, features=None, task_name=""):
    if features is None:
        features = {"clean"}
    started_at = time.time()
    config_dir, _, targets = load_runtime_targets_and_settings()
    log_lines = []

    def log(message):
        line = f"[{time.strftime('%H:%M:%S')}] {message}"
        log_lines.append(line)

    feat_names = ", ".join(SCHEDULED_FEATURE_LABELS.get(f, f) for f in sorted(features))
    log(f"[定时任务] 开始执行，功能: {feat_names}")

    if "clean" in features:
        _run_scheduled_clean(targets, permanent_delete, log)
    if "empty_dirs" in features:
        _run_scheduled_empty_dirs(permanent_delete, log)
    if "shortcuts" in features:
        _run_scheduled_shortcuts(permanent_delete, log)
    if "registry_cleanup" in features:
        _run_scheduled_registry_cleanup(log)
    if "uninstall_std" in features:
        _run_scheduled_standard_uninstall(config_dir, task_name, log)

    log(f"[定时任务] 全部结束，耗时 {time.time()-started_at:.1f} 秒")
    if cleaner_core.current_store():
        cleaner_core.current_store().record("定时任务", {"task": task_name, "features": sorted(features),
            "started": started_at, "finished": time.time(), "state": "finished", "logs": log_lines})

    log_path = os.path.join(
        scheduled_log_dir(config_dir),
        f"scheduled_clean_{time.strftime('%Y%m%d_%H%M%S')}.log"
    )
    try:
        write_text_file_atomic(log_path, "\n".join(log_lines).rstrip() + "\n", encoding="utf-8")
    except Exception as e:
        log_background_error("写入定时清理日志失败", e)
        return 1
    return 0

SYSTEM_SOFTWARE_NAME_KEYWORDS = (
    "microsoft windows", "windows update", "update for microsoft windows", "security update",
    "hotfix", "service pack", "windows driver package", "驱动程序", "驱动包",
    "chipset", "firmware", "bios", "uefi", "management engine", "serial io",
    "rapid storage", "bluetooth driver", "wireless lan driver", "audio driver",
    "display driver", "graphics driver"
)

SYSTEM_SOFTWARE_PUBLISHER_KEYWORDS = (
    "microsoft windows", "intel", "advanced micro devices", "amd", "nvidia",
    "realtek", "qualcomm", "mediatek"
)

SYSTEM_IMPACT_NAME_KEYWORDS = (
    "visual c++", "redistributable", ".net", "desktop runtime", "runtime",
    "webview2", "directx", "driver", "security", "defender", "antivirus",
    "firewall", "endpoint", "vpn"
)

SYSTEM_IMPACT_PUBLISHER_KEYWORDS = (
    "microsoft", "intel", "amd", "nvidia", "realtek", "eset", "kaspersky",
    "bitdefender", "symantec", "mcafee", "vmware", "virtualbox"
)

UNINSTALL_PROTECTION_BLOCK_KEYWORDS = (
    "bitlocker", "manage-bde", "fvevol", "fvenotify", "fveapi",
    "trusted platform module", "trustedplatformmodule", "tpm",
    "device encryption", "disk encryption"
)

UNINSTALL_PROTECTION_HIGH_KEYWORDS = (
    "rapid storage", "intel rst", "storage controller", "storage filter",
    "nvme", "encryption", "encrypt", "firmware", "secure boot",
    "security", "protector"
)

UNINSTALL_PROTECTION_DRIVER_PATH_HINTS = (
    r"\windows\system32\drivers",
    r"\windows\system32\driverstore",
    r"\windows\system32\drivers\etc",
    r"\efi\\",
)

UNINSTALL_PROTECTION_SERVICE_REG_HINT = r"\system\currentcontrolset\services\\"

def _contains_any_keyword(text, keywords):
    blob = str(text or "").lower()
    return any(keyword in blob for keyword in keywords if keyword)

def classify_uninstall_leftover(item_kind, name="", path="", detail="", source="explicit", service_kind=""):
    name_text = str(name or "").strip()
    path_text = str(path or "").strip()
    detail_text = str(detail or "").strip()
    source_text = str(source or "explicit").strip().lower() or "explicit"
    service_kind_text = str(service_kind or "").strip()

    norm_text = norm_path(path_text)
    lower_path = (norm_text or path_text).lower().replace("/", "\\")
    blob = " ".join([
        str(item_kind or ""),
        name_text,
        path_text,
        detail_text,
        service_kind_text
    ]).lower()

    has_block_keyword = _contains_any_keyword(blob, UNINSTALL_PROTECTION_BLOCK_KEYWORDS)
    has_high_keyword = _contains_any_keyword(blob, UNINSTALL_PROTECTION_HIGH_KEYWORDS)
    is_driver_service = "驱动" in service_kind_text or "driver" in blob
    is_system_driver_path = any(token in lower_path for token in UNINSTALL_PROTECTION_DRIVER_PATH_HINTS)
    is_service_reg = UNINSTALL_PROTECTION_SERVICE_REG_HINT in lower_path

    if has_block_keyword:
        return {
            "tier": "blocked",
            "default_checked": False,
            "reason": "命中 BitLocker、TPM 或磁盘加密相关关键字，已禁止强力删除"
        }

    if has_high_keyword and (is_driver_service or is_system_driver_path or is_service_reg):
        return {
            "tier": "blocked",
            "default_checked": False,
            "reason": "命中存储驱动、固件或系统驱动敏感区域，已禁止强力删除"
        }

    if source_text == "keyword":
        return {
            "tier": "high",
            "default_checked": False,
            "reason": "该项来自关键词推断，可能是共享目录或共享注册表项，默认未勾选"
        }

    if has_high_keyword:
        return {
            "tier": "high",
            "default_checked": False,
            "reason": "命中存储、加密、固件或安全相关关键字，请确认确实属于目标软件"
        }

    return {
        "tier": "normal",
        "default_checked": True,
        "reason": ""
    }

def classify_uninstall_entry(name, publisher, install_location, reg_path):
    name_text = str(name or "").strip()
    publisher_text = str(publisher or "").strip()
    path_text = norm_path(install_location)
    reg_text = str(reg_path or "").strip()

    name_lower = name_text.lower()
    publisher_lower = publisher_text.lower()
    path_lower = path_text.lower()
    reg_lower = reg_text.lower()
    risk_blob = " ".join([name_lower, publisher_lower, path_lower, reg_lower])

    system_root = os.environ.get("SystemRoot", r"C:\Windows").lower()
    system_path_prefixes = (
        system_root,
        os.path.join(system_root, "system32").lower(),
        os.path.join(system_root, "winsxs").lower(),
        os.path.join(system_root, "systemapps").lower(),
        os.path.join(system_root, "servicing").lower(),
        os.path.join(system_root, "installer").lower(),
        os.path.join(system_root, "driverstore").lower(),
    )

    if _contains_any_keyword(risk_blob, UNINSTALL_PROTECTION_BLOCK_KEYWORDS):
        return {
            "category": "系统",
            "is_risky": True,
            "risk_kind": "critical",
            "risk_reason": "疑似 BitLocker、TPM 或磁盘加密相关组件，强力卸载已拦截"
        }

    is_windows_path = bool(path_lower) and any(path_lower.startswith(prefix) for prefix in system_path_prefixes)
    is_kb_update = bool(re.search(r"(^|[\s_(])kb\d{4,}", name_lower)) or bool(re.search(r"\\kb\d{4,}$", reg_lower))
    is_windows_component = any(keyword in name_lower for keyword in SYSTEM_SOFTWARE_NAME_KEYWORDS)
    is_driver_vendor = any(keyword in publisher_lower for keyword in SYSTEM_SOFTWARE_PUBLISHER_KEYWORDS) and any(
        token in name_lower for token in ("driver", "chipset", "audio", "bluetooth", "wireless", "graphics", "display", "firmware")
    )

    if is_windows_path or is_kb_update or is_windows_component or is_driver_vendor:
        return {
            "category": "系统",
            "is_risky": True,
            "risk_kind": "system",
            "risk_reason": "系统组件、补丁或驱动，卸载后可能影响系统功能或硬件工作"
        }

    is_sensitive_runtime = any(keyword in name_lower for keyword in SYSTEM_IMPACT_NAME_KEYWORDS)
    is_sensitive_vendor = any(keyword in publisher_lower for keyword in SYSTEM_IMPACT_PUBLISHER_KEYWORDS) and any(
        token in name_lower for token in ("runtime", "redistributable", ".net", "webview2", "security", "antivirus", "vpn", "driver")
    )

    if is_sensitive_runtime or is_sensitive_vendor:
        return {
            "category": "用户",
            "is_risky": True,
            "risk_kind": "impact",
            "risk_reason": "运行库、驱动或安全类软件，卸载后可能影响系统或其他软件"
        }

    return {
        "category": "用户",
        "is_risky": False,
        "risk_kind": "",
        "risk_reason": ""
    }

SAMPLE_RULE_PACKS = [
    ("通用规则", "common_custom_rules.json"),
    ("国产软件", "rules_cn_apps.json"),
    ("开发工具", "rules_dev_tools.json"),
    ("游戏平台", "rules_game_platforms.json")
]
RULE_STORE_INDEX_URL = "https://gitee.com/kio0/c_cleaner_plus/raw/master/config_store.json"
RULE_PACK_DOWNLOAD_BASE = "https://gitee.com/kio0/c_cleaner_plus/raw/master/config"
RULE_PACK_MAX_BYTES = 4 * 1024 * 1024

def normalize_rule_pack_filename(filename):
    name = str(filename or "").strip()
    if not name or len(name) > 160:
        return ""
    if name != os.path.basename(name) or os.path.isabs(name) or os.path.splitdrive(name)[0]:
        return ""
    if "/" in name or "\\" in name or name in {".", ".."}:
        return ""
    if not name.lower().endswith(".json"):
        return ""
    if not re.fullmatch(r"[\w.-]+", name, flags=re.UNICODE):
        return ""
    return name

def safe_rule_pack_path(filename, base_dir=None):
    safe_name = normalize_rule_pack_filename(filename)
    if not safe_name:
        raise ValueError("规则包文件名不安全")
    base = os.path.abspath(get_rule_pack_cache_dir(base_dir))
    target = os.path.abspath(os.path.join(base, safe_name))
    if os.path.commonpath([base, target]) != base:
        raise ValueError("规则包路径越界")
    return target

def _normalize_rule_store_item(item):
    if not isinstance(item, dict):
        return None

    title = str(item.get("title", "")).strip()
    filename = normalize_rule_pack_filename(item.get("filename", ""))
    if not title or not filename:
        return None

    return {
        "title": title,
        "filename": filename,
        "source": str(item.get("source", "")).strip() or "远程规则源",
        "summary": str(item.get("summary", "")).strip(),
        "detail": str(item.get("detail", "")).strip() or "暂无详细介绍"
    }

def load_rule_store_items():
    try:
        with _urlopen(RULE_STORE_INDEX_URL, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        if isinstance(payload, dict):
            raw_items = payload.get("items", [])
        elif isinstance(payload, list):
            raw_items = payload
        else:
            raw_items = []

        items = []
        for raw in raw_items:
            normalized = _normalize_rule_store_item(raw)
            if normalized:
                items.append(normalized)

        if items:
            return items, ""
        return [], "远程规则清单为空或缺少有效条目"
    except Exception as e:
        return [], f"远程规则清单获取失败: {e}"

def get_rule_pack_cache_dir(base_dir=None):
    if base_dir:
        return base_dir
    return os.path.join(app_root_dir(), "config")

def list_rule_pack_cache_records(store_items, base_dir):
    item_map = {}
    for item in store_items or []:
        if not isinstance(item, dict):
            continue
        filename = normalize_rule_pack_filename(item.get("filename", ""))
        if filename and filename not in item_map:
            item_map[filename] = item

    records = []
    seen = set()

    for filename, item in item_map.items():
        path = safe_rule_pack_path(filename, base_dir)
        if os.path.isfile(path):
            seen.add(filename.lower())
            records.append({
                "title": item.get("title", filename),
                "filename": filename,
                "path": path,
                "size": safe_getsize(path)
            })

    try:
        for filename in os.listdir(base_dir):
            path = os.path.join(base_dir, filename)
            if not os.path.isfile(path):
                continue
            if not filename.lower().endswith(".json"):
                continue
            if filename.lower() in seen:
                continue
            records.append({
                "title": os.path.splitext(filename)[0],
                "filename": filename,
                "path": path,
                "size": safe_getsize(path)
            })
    except Exception:
        pass

    records.sort(key=lambda x: x["title"].lower())
    return records

def get_sample_rule_pack_path(filename, base_dir=None):
    filename = normalize_rule_pack_filename(filename)
    if not filename:
        raise ValueError("规则包文件名不安全")
    candidates = [
        safe_rule_pack_path(filename, base_dir),
        os.path.join(app_root_dir(), filename),
        resource_path(filename)
    ]
    seen = set()
    for path in candidates:
        norm = os.path.normcase(os.path.abspath(path))
        if norm in seen:
            continue
        seen.add(norm)
        if os.path.exists(path):
            return path
    return candidates[0]

def download_rule_pack(filename, base_dir=None):
    from urllib.parse import quote

    filename = normalize_rule_pack_filename(filename)
    if not filename:
        raise ValueError("规则包文件名不安全")
    local_path = safe_rule_pack_path(filename, base_dir)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    url = f"{RULE_PACK_DOWNLOAD_BASE}/{quote(filename)}"
    with _urlopen(url, timeout=10) as resp:
        content_length = resp.headers.get("Content-Length") if getattr(resp, "headers", None) else None
        if content_length and int(content_length) > RULE_PACK_MAX_BYTES:
            raise ValueError("规则包超过大小限制")
        data = resp.read(RULE_PACK_MAX_BYTES + 1)
    if len(data) > RULE_PACK_MAX_BYTES:
        raise ValueError("规则包超过大小限制")
    raw_text = data.decode("utf-8")
    payload = json.loads(raw_text)
    if not isinstance(payload, (list, dict)):
        raise ValueError("规则包 JSON 顶层格式无效")
    write_text_file_atomic(local_path, raw_text, encoding="utf-8")
    return local_path

def resolve_rule_pack(title_text, filename, parent=None, base_dir=None):
    try:
        path = download_rule_pack(filename, base_dir=base_dir)
        return path, ""
    except Exception as e:
        path = get_sample_rule_pack_path(filename, base_dir=base_dir)
        if not os.path.exists(path):
            raise RuntimeError(f"{title_text} 下载失败: {e}") from e
        if parent is not None:
            InfoBar.warning("下载失败", f"{title_text} 下载失败，已回退使用本地缓存", parent=parent)
        return path, str(e)

class AddRuleDialog(MessageBoxBase):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.customTitle = TitleLabel("添加自定义清理规则")
        setFont(self.customTitle, 16, QFont.Weight.Bold)
        self.viewLayout.addWidget(self.customTitle)
        self.viewLayout.addSpacing(10)
        
        self.nameInput = LineEdit(); self.nameInput.setPlaceholderText("规则名称 (例如: 微信图片缓存)")
        self.pathLayout = QHBoxLayout(); self.pathInput = LineEdit(); self.pathInput.setPlaceholderText("绝对路径 (支持 %TEMP% 等环境变量)")
        self.btnBrowse = ToolButton(FIF.FOLDER); self.btnBrowse.clicked.connect(self._browse)
        self.pathLayout.addWidget(self.pathInput, 1); self.pathLayout.addWidget(self.btnBrowse)
        
        self.typeCombo = ComboBox(); self.typeCombo.addItems(["目录内所有文件 (dir)", "指定单个文件 (file)", "指定类型文件 (glob)"])
        self.typeCombo.currentIndexChanged.connect(self._on_type_changed)
        self.patternLayout = QHBoxLayout()
        self.patternInput = LineEdit()
        self.patternInput.setPlaceholderText("匹配模式 (例如: *.log)")
        self.btnPatternHelp = ToolButton(FIF.INFO)
        self.btnPatternHelp.setToolTip("匹配模式说明")
        self.btnPatternHelp.clicked.connect(self._show_pattern_help)
        self.patternLayout.addWidget(self.patternInput, 1)
        self.patternLayout.addWidget(self.btnPatternHelp)
        self.descInput = LineEdit(); self.descInput.setPlaceholderText("说明备注 (例如: 仅限个人使用)")
        self.ageInput = SpinBox(); self.ageInput.setRange(0, 36500)
        self.sizeInput = SpinBox(); self.sizeInput.setRange(0, 100000000)
        self.keepInput = SpinBox(); self.keepInput.setRange(0, 1000000)

        
        self.viewLayout.addWidget(StrongBodyLabel("规则名称:")); self.viewLayout.addWidget(self.nameInput)
        self.viewLayout.addSpacing(6)
        self.viewLayout.addWidget(StrongBodyLabel("目标路径:")); self.viewLayout.addLayout(self.pathLayout)
        self.viewLayout.addSpacing(6)
        self.viewLayout.addWidget(StrongBodyLabel("目标类型:")); self.viewLayout.addWidget(self.typeCombo)
        self.viewLayout.addSpacing(6)
        self.viewLayout.addWidget(StrongBodyLabel("匹配模式:")); self.viewLayout.addLayout(self.patternLayout)
        self.viewLayout.addSpacing(6)
        self.viewLayout.addWidget(StrongBodyLabel("备注说明:")); self.viewLayout.addWidget(self.descInput)
        for label, control in (("最小修改年龄（天，0 不限）", self.ageInput),
                               ("最小文件大小（MB，0 不限）", self.sizeInput),
                               ("保留最新文件数量（0 不保留）", self.keepInput)):
            line = QHBoxLayout(); line.addWidget(StrongBodyLabel(label)); line.addWidget(control)
            self.viewLayout.addLayout(line)

        
        self.widget.setMinimumWidth(450); self.yesButton.setText("添加"); self.cancelButton.setText("取消")
        self._on_type_changed(self.typeCombo.currentIndex())
        
    def _browse(self):
        idx = self.typeCombo.currentIndex()
        if idx == 0 or idx == 2:
            folder = QFileDialog.getExistingDirectory(self, "选择清理目录")
            if folder: self.pathInput.setText(folder.replace("/", "\\"))
        else:
            file, _ = QFileDialog.getOpenFileName(self, "选择清理文件")
            if file: self.pathInput.setText(file.replace("/", "\\"))

    def _on_type_changed(self, idx):
        is_glob = idx == 2
        self.patternInput.setEnabled(is_glob)
        self.btnPatternHelp.setEnabled(is_glob)
        if is_glob and not self.patternInput.text().strip():
            self.patternInput.setText(RULE_GLOB_DEFAULT_PATTERN)
        elif not is_glob:
            self.patternInput.clear()

    def _show_pattern_help(self):
        MessageBox(
            "匹配模式说明",
            "匹配模式用于指定目录下哪些文件会被命中\n\n"
            "常见写法：\n"
            "*.log  匹配所有 .log 文件\n"
            "*.tmp  匹配所有 .tmp 文件\n"
            "cache_*  匹配以 cache_ 开头的文件\n"
            "thumbcache*.db  匹配缩略图缓存数据库\n\n"
            "说明：\n"
            "* 代表任意长度字符\n"
            "? 代表任意单个字符\n"
            "[abc] 代表括号中的任意一个字符",
            self
        ).exec()
            
    def get_conditions(self):
        return {"min_age_days": self.ageInput.value(), "min_size_bytes": self.sizeInput.value() * 1024**2,
                "keep_latest": self.keepInput.value()}

    def get_data(self):
        t_map = {0: "dir", 1: "file", 2: "glob"}
        tp = t_map[self.typeCombo.currentIndex()]
        pattern = normalize_rule_pattern(tp, self.patternInput.text().strip(), "")
        return (
            self.nameInput.text().strip(),
            self.pathInput.text().strip(),
            tp,
            True,
            self.descInput.text().strip() or "自定义附加规则",
            True,
            pattern
        )

class LegacyMigrationDialog(MessageBoxBase):
    def __init__(self, old_dir, new_dir, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setWindowTitle("发现旧版配置")
        self.customTitle = TitleLabel("发现旧版配置")
        setFont(self.customTitle, 16, QFont.Weight.Bold)
        self.viewLayout.addWidget(self.customTitle)
        self.viewLayout.addSpacing(10)

        desc = CaptionLabel(
            f"检测到旧版本配置仍保存在系统目录\n\n旧位置：{display_path(old_dir)}\n新位置：{display_path(new_dir)}\n\n请选择迁移方式："
        )
        desc.setWordWrap(True)
        self.viewLayout.addWidget(desc)

        self.mode_combo = ComboBox()
        self.mode_combo.addItems([
            "迁移后自动清理旧配置",
            "迁移后保留旧配置",
            "不迁移"
        ])
        self.viewLayout.addWidget(self.mode_combo)

        self.yesButton.setText("确定")
        self.cancelButton.setText("取消")
        self.widget.setMinimumWidth(520)

    def selected_mode(self):
        return self.mode_combo.currentIndex()

class RulePackManagerDialog(MessageBoxBase):
    def __init__(self, main_win, store_items, parent=None):
        super().__init__(main_win if main_win is not None else parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.main_win = main_win
        self.store_items = list(store_items or [])
        self.setWindowTitle("规则包管理")
        self.widget.setMinimumWidth(900)
        self.widget.setMinimumHeight(560)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_icon = IconWidget(FIF.DOCUMENT)
        title_icon.setFixedSize(22, 22)
        title_row.addWidget(title_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        title = TitleLabel("规则包管理")
        setFont(title, 18, QFont.Weight.Bold)
        title_row.addWidget(title, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch()

        btn_close = ToolButton(FIF.CLOSE, self)
        btn_close.setFixedSize(30, 30)
        btn_close.setToolTip("关闭")
        btn_close.clicked.connect(self.reject)
        title_row.addWidget(btn_close, 0, Qt.AlignmentFlag.AlignVCenter)

        self.viewLayout.addLayout(title_row)

        desc = CaptionLabel("管理已下载到本地缓存目录中的规则包文件")
        desc.setTextColor(QColor(128, 128, 128))
        desc.setWordWrap(True)
        self.viewLayout.addWidget(desc)
        self.viewLayout.addSpacing(6)

        body = QWidget(self)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(12)

        self.lbl_pack_dir = CaptionLabel("")
        self.lbl_pack_dir.setTextColor(QColor(128, 128, 128))
        self.lbl_pack_dir.setWordWrap(True)
        body_layout.addWidget(self.lbl_pack_dir)

        self.tbl_cache = TableWidget()
        self.tbl_cache.setColumnCount(4)
        self.tbl_cache.setHorizontalHeaderLabels(["名称", "文件名", "大小", "路径"])
        self.tbl_cache.verticalHeader().setVisible(False)
        self.tbl_cache.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_cache.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_cache.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_cache.setColumnWidth(0, 220)
        self.tbl_cache.setColumnWidth(1, 220)
        self.tbl_cache.setColumnWidth(2, 100)
        self.tbl_cache.setColumnHidden(3, True)
        self.tbl_cache.horizontalHeader().setStretchLastSection(True)
        self.tbl_cache.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tbl_cache.customContextMenuRequested.connect(lambda p: make_ctx(self, self.tbl_cache, p, 3))
        style_table(self.tbl_cache)
        body_layout.addWidget(self.tbl_cache, 1)

        btn_bar = QWidget(body)
        btn_row = QHBoxLayout(btn_bar)
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(8)
        btn_refresh = PrimaryPushButton(FIF.SYNC, "刷新缓存")
        btn_refresh.clicked.connect(self._refresh_cache_table)
        btn_row.addWidget(btn_refresh)
        btn_open_dir = PushButton(FIF.FOLDER, "打开目录")
        btn_open_dir.clicked.connect(self._open_rule_pack_dir)
        btn_row.addWidget(btn_open_dir)
        btn_del_selected = PushButton(FIF.DELETE, "删除选中")
        btn_del_selected.clicked.connect(self._delete_selected_cache)
        btn_row.addWidget(btn_del_selected)
        btn_clear_all = PushButton(FIF.CANCEL, "清空缓存")
        btn_clear_all.clicked.connect(self._clear_all_cache)
        btn_row.addWidget(btn_clear_all)
        btn_row.addStretch()
        body_layout.addWidget(btn_bar)
        self.viewLayout.addWidget(body)
        self.yesButton.hide()
        self.cancelButton.hide()
        footer = self.cancelButton.parentWidget()
        if footer is not None and footer is not self and footer is not self.widget:
            footer.hide()
            footer.setFixedHeight(0)

        self._refresh_cache_table(show_empty_tip=False)

    def _rule_pack_dir(self):
        return get_rule_pack_cache_dir(self.main_win.config_dir)

    def _refresh_cache_table(self, show_empty_tip=True):
        pack_dir = self._rule_pack_dir()
        self.lbl_pack_dir.setText(f"缓存目录：{display_path(pack_dir)}")
        self.lbl_pack_dir.setToolTip(display_path(pack_dir))

        records = list_rule_pack_cache_records(self.store_items, pack_dir)
        self.tbl_cache.setRowCount(len(records))
        for row, item in enumerate(records):
            self.tbl_cache.setItem(row, 0, QTableWidgetItem(item["title"]))
            self.tbl_cache.setItem(row, 1, QTableWidgetItem(item["filename"]))
            size_item = QTableWidgetItem(human_size(item["size"]))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.tbl_cache.setItem(row, 2, size_item)
            self.tbl_cache.setItem(row, 3, QTableWidgetItem(item["path"]))

        if show_empty_tip and not records:
            InfoBar.warning("提示", "当前没有已缓存的规则包", parent=self.main_win)

    def _open_rule_pack_dir(self):
        pack_dir = self._rule_pack_dir()
        os.makedirs(pack_dir, exist_ok=True)
        open_explorer(pack_dir)

    def _delete_selected_cache(self):
        row = self.tbl_cache.currentRow()
        path_item = self.tbl_cache.item(row, 3) if row >= 0 else None
        path = path_item.text() if path_item else ""
        if not path:
            InfoBar.warning("提示", "请先选择一个已下载的规则包", parent=self.main_win)
            return
        if not MessageBox("确认", f"确定删除该规则包缓存？\n{display_path(path)}", self.main_win).exec():
            return
        try:
            os.remove(path)
            self._refresh_cache_table(show_empty_tip=False)
            InfoBar.success("已删除", "规则包缓存已删除", parent=self.main_win)
        except Exception as e:
            InfoBar.error("删除失败", str(e), parent=self.main_win)

    def _clear_all_cache(self):
        records = list_rule_pack_cache_records(self.store_items, self._rule_pack_dir())
        if not records:
            InfoBar.warning("提示", "当前没有可清理的规则包缓存", parent=self.main_win)
            return
        if not MessageBox("确认", f"确定清空这 {len(records)} 个规则包缓存？", self.main_win).exec():
            return
        ok = 0
        fl = 0
        for item in records:
            try:
                os.remove(item["path"])
                ok += 1
            except Exception:
                fl += 1
        self._refresh_cache_table(show_empty_tip=False)
        if fl == 0:
            InfoBar.success("清理完成", f"已清理 {ok} 个规则包缓存", parent=self.main_win)
        else:
            InfoBar.warning("部分完成", f"已清理 {ok} 个，失败 {fl} 个", parent=self.main_win)

class RuleStorePage(DeferredPageMixin, ScrollArea):
    itemsLoaded = Signal(object, object)

    def __init__(self, main_win, parent=None):
        super().__init__(parent)
        self.main_win = main_win
        self.selected_item = None
        self.store_items = []
        self._init_deferred_stages("content")
        self._loading_items = False
        self._refresh_requested = False
        self._initial_load_requested = False
        self._load_after_content = False
        self._detail_initialized = False

        self.view = QWidget()
        self.setWidget(self.view)
        self.setWidgetResizable(True)
        self.setObjectName("ruleStorePage")
        self.enableTransparentBackground()

        self.root = QVBoxLayout(self.view)
        self.root.setContentsMargins(28, 12, 28, 20)
        self.root.setSpacing(12)
        title_row = make_title_row(FIF.DOCUMENT, "规则商店")
        self._title_row = title_row
        self.btn_refresh = PushButton(FIF.SYNC, "刷新列表")
        self.btn_refresh.clicked.connect(self._refresh_items)
        title_row.addWidget(self.btn_refresh)
        versions = PushButton("规则包版本与回退")
        versions.clicked.connect(lambda: open_tool(self.main_win, sys.modules[__name__], [5]))
        title_row.addWidget(versions)
        self.btn_manage = None
        self.root.addLayout(title_row)

        self.desc = CaptionLabel("从远程规则源选择规则包，一键下载并导入到当前自定义规则列表")
        self.desc.setTextColor(QColor(128, 128, 128))
        self.desc.setWordWrap(True)
        self.root.addWidget(self.desc)
        self.content_holder = QWidget(self.view)
        self.content_layout = QVBoxLayout(self.content_holder)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(0)
        self.root.addWidget(self.content_holder, 1)

        self.tbl = None
        self._content_row = None
        self._right_panel = None
        self.lbl_name = None
        self.lbl_meta = None
        self.lbl_detail = None
        self.btn_import = None
        self.loading_card = CardWidget(self.view)
        loading_layout = QVBoxLayout(self.loading_card)
        loading_layout.setContentsMargins(16, 16, 16, 16)
        loading_layout.setSpacing(6)
        self.loading = CaptionLabel("规则商店已打开，正在准备列表...")
        self.loading.setTextColor(QColor(128, 128, 128))
        self.loading.setWordWrap(True)
        self.loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loading_layout.addStretch(1)
        loading_layout.addWidget(self.loading)
        loading_layout.addStretch(1)
        self.loading_card.setMinimumHeight(140)
        self.content_layout.addWidget(self.loading_card)
        self.itemsLoaded.connect(self._apply_loaded_items)

    def _ensure_content(self, immediate=False, auto_load=True):
        if self._stage_ready("content"):
            self._ensure_manage_button()
            if auto_load and not self._initial_load_requested:
                self._initial_load_requested = True
                QTimer.singleShot(0, self._load_items)
            return
        if auto_load:
            self._load_after_content = True
        if not self._ensure_stage("content", immediate=immediate, delay=0, on_ready=self._finish_content_init):
            return
        if auto_load and not self._initial_load_requested:
            self._initial_load_requested = True
            QTimer.singleShot(0, self._load_items)

    def _finish_content_init(self):
        self.loading_card.hide()
        self._ensure_manage_button()

        content = QHBoxLayout()
        content.setSpacing(12)
        self._content_row = content
        self.content_layout.addLayout(content, 1)

        left = CardWidget(self.view)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(12, 12, 12, 12)
        left_layout.setSpacing(8)
        left_layout.addWidget(StrongBodyLabel("可用规则包"))

        self.tbl = TableWidget()
        self.tbl.setColumnCount(4)
        self.tbl.setHorizontalHeaderLabels(["名称", "来源", "说明", "文件名"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setColumnHidden(3, True)
        self.tbl.setColumnWidth(0, 180)
        self.tbl.setColumnWidth(1, 100)
        self.tbl.setColumnWidth(2, 280)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        style_table(self.tbl)
        self.tbl.itemSelectionChanged.connect(self._sync_detail)
        self.tbl.itemDoubleClicked.connect(lambda _: self._confirm_selection())
        left_layout.addWidget(self.tbl, 1)
        content.addWidget(left, 3)
        self._right_panel = CardWidget(self.view)
        right_layout = QVBoxLayout(self._right_panel)
        right_layout.setContentsMargins(16, 16, 16, 16)
        right_layout.setSpacing(10)
        right_layout.addWidget(StrongBodyLabel("规则详情"))
        placeholder = CaptionLabel("选择左侧规则包后再显示详情")
        placeholder.setWordWrap(True)
        placeholder.setTextColor(QColor(128, 128, 128))
        right_layout.addStretch()
        right_layout.addWidget(placeholder)
        right_layout.addStretch()
        content.addWidget(self._right_panel, 2)
        if self._load_after_content and not self._initial_load_requested:
            self._load_after_content = False
            self._initial_load_requested = True
            QTimer.singleShot(0, self._load_items)

    def showEvent(self, event):
        self._ensure_content(immediate=False, auto_load=True)
        super().showEvent(event)

    def prepare_lightweight(self):
        self._ensure_content(immediate=True, auto_load=False)

    def _ensure_manage_button(self):
        if self.btn_manage is not None:
            return
        self.btn_manage = PushButton(FIF.FOLDER, "规则包管理")
        self.btn_manage.clicked.connect(self._open_pack_manager)
        self._title_row.addWidget(self.btn_manage)

    def _ensure_detail_panel(self):
        if self._detail_initialized or self._right_panel is None:
            return
        old_panel = self._right_panel
        self._right_panel = CardWidget(self.view)
        right_layout = QVBoxLayout(self._right_panel)
        right_layout.setContentsMargins(16, 16, 16, 16)
        right_layout.setSpacing(10)
        right_layout.addWidget(StrongBodyLabel("规则详情"))

        self.lbl_name = TitleLabel("")
        setFont(self.lbl_name, 16, QFont.Weight.Bold)
        right_layout.addWidget(self.lbl_name)

        self.lbl_meta = CaptionLabel("")
        self.lbl_meta.setTextColor(QColor(128, 128, 128))
        self.lbl_meta.setWordWrap(True)
        right_layout.addWidget(self.lbl_meta)

        self.lbl_detail = CaptionLabel("")
        self.lbl_detail.setWordWrap(True)
        self.lbl_detail.setTextColor(QColor(128, 128, 128))
        right_layout.addWidget(self.lbl_detail)
        right_layout.addStretch()

        self.btn_import = PrimaryPushButton(FIF.DOCUMENT, "下载并导入")
        self.btn_import.clicked.connect(self._confirm_selection)
        right_layout.addWidget(self.btn_import)

        if self._content_row is not None:
            self._content_row.replaceWidget(old_panel, self._right_panel)
        old_panel.hide()
        old_panel.deleteLater()
        self._detail_initialized = True

    def _load_items(self, notify=False):
        self._ensure_content(immediate=True)
        if self._loading_items:
            self._refresh_requested = self._refresh_requested or notify
            return
        self._loading_items = True
        self._refresh_requested = False
        self.btn_refresh.setEnabled(False)
        self.btn_manage.setEnabled(False)
        if self.tbl is not None:
            self.tbl.setEnabled(False)
        self.desc.setText("正在刷新规则包列表...")
        threading.Thread(target=self._load_items_worker, args=(notify,), daemon=True).start()

    def _load_items_worker(self, notify):
        items = []
        err = None
        try:
            items, err = load_rule_store_items()
        except Exception as e:
            err = str(e)
        self.itemsLoaded.emit((items, notify), err)

    def _apply_loaded_items(self, payload, err):
        items, notify = payload if isinstance(payload, tuple) else ([], False)
        if not err:
            self.store_items = items
        self.desc.setText(
            "从远程规则源选择规则包，一键下载并导入到当前自定义规则列表"
            if not err else err
        )
        self.tbl.setRowCount(len(items))
        for row, item in enumerate(items):
            name_item = QTableWidgetItem(item["title"])
            name_item.setData(Qt.ItemDataRole.UserRole, item)
            self.tbl.setItem(row, 0, name_item)
            self.tbl.setItem(row, 1, QTableWidgetItem(item["source"]))
            self.tbl.setItem(row, 2, QTableWidgetItem(item["summary"]))
            self.tbl.setItem(row, 3, QTableWidgetItem(item["filename"]))
        if self.tbl.rowCount() > 0:
            self.tbl.selectRow(0)
        self._sync_detail()

        self._loading_items = False
        self.btn_refresh.setEnabled(True)
        self.btn_manage.setEnabled(True)
        self.tbl.setEnabled(True)

        if notify:
            if err:
                InfoBar.error("刷新失败", err, parent=self.main_win)
            else:
                InfoBar.success("刷新成功", f"已加载 {len(items)} 个规则包", parent=self.main_win)

        if self._refresh_requested:
            pending_notify = self._refresh_requested
            self._refresh_requested = False
            QTimer.singleShot(0, lambda n=pending_notify: self._load_items(notify=n))

    def _refresh_items(self):
        self._ensure_content(immediate=True)
        self._load_items(notify=True)

    def _open_pack_manager(self):
        self._ensure_content(immediate=True)
        dialog = RulePackManagerDialog(self.main_win, self.store_items, self)
        dialog.exec()

    def _sync_detail(self):
        self._ensure_content(immediate=True)
        self._ensure_detail_panel()
        row = self.tbl.currentRow()
        if row < 0:
            self.selected_item = None
            self.lbl_name.setText("未选择规则包")
            self.lbl_meta.setText("")
            self.lbl_detail.setText("请先从左侧选择一个规则包")
            self.btn_import.setEnabled(False)
            return
        item = self.tbl.item(row, 0)
        data = item.data(Qt.ItemDataRole.UserRole) if item else None
        self.selected_item = data if isinstance(data, dict) else None
        if not self.selected_item:
            return
        self.lbl_name.setText(self.selected_item["title"])
        self.lbl_meta.setText(f"来源：{self.selected_item['source']}\n文件：{self.selected_item['filename']}")
        self.lbl_detail.setText(self.selected_item["detail"])
        self.btn_import.setEnabled(True)

    def _confirm_selection(self):
        self._ensure_content(immediate=True)
        self._ensure_detail_panel()
        if not self.selected_item:
            InfoBar.warning("提示", "请先选择一个规则包", parent=self.main_win)
            return
        title_text = self.selected_item["title"]
        filename = self.selected_item["filename"]
        try:
            path, _ = resolve_rule_pack(title_text, filename, parent=self.main_win, base_dir=self.main_win.config_dir)
        except Exception as e:
            InfoBar.error("导入失败", str(e), parent=self.main_win)
            return
        try:
            with open(path, "r", encoding="utf-8-sig") as stream:
                payload = json.load(stream)
            rules = payload.get("rules", []) if isinstance(payload, dict) else payload
            apply_reviewed_rule_pack(self.main_win, rules, filename)
        except Exception as e:
            InfoBar.error("导入失败", str(e), parent=self.main_win)

class ScheduledUninstallDialog(MessageBoxBase):
    def __init__(self, selected_regs=None, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.selected_regs = {str(x or "").strip().lower() for x in (selected_regs or []) if str(x or "").strip()}
        self.setWindowTitle("选择定时卸载应用")
        self.widget.setMinimumWidth(900)
        self.widget.setMinimumHeight(560)

        title = TitleLabel("选择定时卸载应用")
        setFont(title, 16, QFont.Weight.Bold)
        self.viewLayout.addWidget(title)
        self.viewLayout.addSpacing(8)

        desc = CaptionLabel("定时任务只支持对普通用户软件执行标准卸载。系统组件和极高风险软件会被跳过。")
        desc.setWordWrap(True)
        desc.setTextColor(QColor(128, 128, 128))
        self.viewLayout.addWidget(desc)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.search_input = SearchLineEdit()
        self.search_input.setPlaceholderText("搜索软件名称或发布者...")
        self.search_input.textChanged.connect(self._filter_table)
        top.addWidget(self.search_input, 1)
        btn_refresh = PushButton(FIF.SYNC, "刷新列表")
        btn_refresh.clicked.connect(self._load_items)
        top.addWidget(btn_refresh)
        self.viewLayout.addLayout(top)

        self.tbl = TableWidget()
        self.tbl.setColumnCount(5)
        self.tbl.setHorizontalHeaderLabels([" ", "分类", "名称", "版本", "发布者"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setColumnWidth(0, 36)
        self.tbl.setColumnWidth(1, 70)
        self.tbl.setColumnWidth(2, 320)
        self.tbl.setColumnWidth(3, 110)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        style_table(self.tbl)
        self.viewLayout.addWidget(self.tbl, 1)

        self.log = CaptionLabel("")
        self.log.setWordWrap(True)
        self.log.setTextColor(QColor(128, 128, 128))
        self.viewLayout.addWidget(self.log)

        self.yesButton.setText("保存选择")
        self.cancelButton.setText("取消")
        self._items = []
        self._load_items()

    def _set_log(self, text):
        self.log.setText(text or "")

    def _filter_table(self, text):
        search_str = str(text or "").lower()
        for row in range(self.tbl.rowCount()):
            name_item = self.tbl.item(row, 2)
            pub_item = self.tbl.item(row, 4)
            name = name_item.text().lower() if name_item else ""
            publisher = pub_item.text().lower() if pub_item else ""
            match = not search_str or search_str in name or search_str in publisher
            self.tbl.setRowHidden(row, not match)

    def _load_items(self):
        try:
            items, scan_errors, error_count = scan_installed_software_entries()
        except Exception as e:
            self._items = []
            self.tbl.setRowCount(0)
            self._set_log(f"读取应用列表失败: {e}")
            return

        self._items = items
        self.tbl.setRowCount(len(items))
        blocked_count = 0
        for row, item in enumerate(items):
            reg_key = str(item.get("reg", "")).strip().lower()
            risk_kind = str(item.get("risk_kind", "")).strip()
            blocked = risk_kind in {"critical", "system"}
            if blocked:
                blocked_count += 1
            check_item = make_check_item(reg_key in self.selected_regs and not blocked)
            if blocked:
                check_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.tbl.setItem(row, 0, check_item)

            category_item = QTableWidgetItem(item.get("category", "用户"))
            if blocked:
                category_item.setForeground(QColor(196, 92, 32))
                category_item.setToolTip(item.get("risk_reason", "") or "系统组件/极高风险组件，定时任务会自动跳过")
            self.tbl.setItem(row, 1, category_item)

            name_item = QTableWidgetItem(item.get("name", ""))
            name_item.setData(Qt.ItemDataRole.UserRole, item)
            if blocked:
                name_item.setToolTip(item.get("risk_reason", "") or "系统组件/极高风险组件，定时任务会自动跳过")
            self.tbl.setItem(row, 2, name_item)
            self.tbl.setItem(row, 3, QTableWidgetItem(item.get("version", "")))
            self.tbl.setItem(row, 4, QTableWidgetItem(item.get("publisher", "")))

        summary = f"已加载 {len(items)} 个应用"
        if blocked_count:
            summary += f"，其中 {blocked_count} 个系统/极高风险项目不可选"
        if error_count:
            summary += f"，另有 {error_count} 条扫描异常"
        self._set_log(summary)
        self._filter_table(self.search_input.text())

    def selected_items(self):
        rows = []
        for row in range(self.tbl.rowCount()):
            if is_row_checked(self.tbl, row):
                item = self.tbl.item(row, 2)
                data = item.data(Qt.ItemDataRole.UserRole) if item else None
                if isinstance(data, dict):
                    rows.append({
                        "name": data.get("name", ""),
                        "publisher": data.get("publisher", ""),
                        "reg": data.get("reg", ""),
                        "location": data.get("location", ""),
                        "cmd": data.get("cmd", ""),
                        "quiet_cmd": data.get("quiet_cmd", "")
                    })
        return rows

class TableEmptyHint(CaptionLabel):
    def __init__(self, table, text):
        super().__init__(table.viewport())
        self.setText(text)
        self.table = table
        self.busy = False
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWordWrap(True)
        self.setTextColor(QColor(128, 128, 128))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        table.viewport().installEventFilter(self)
        model = table.model()
        model.rowsInserted.connect(self.sync)
        model.rowsRemoved.connect(self.sync)
        model.modelReset.connect(self.sync)
        self.setGeometry(table.viewport().rect())
        self.sync()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(watched.rect())
        return False

    def set_busy(self, busy):
        self.busy = bool(busy)
        self.sync()

    def sync(self, *args):
        self.setVisible(not self.busy and self.table.rowCount() == 0)


class ToolboxStack(QWidget):
    """Shows one page at a time. QStackedLayout always sizes to its tallest page, which pads short tools."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._current = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

    def addWidget(self, page):
        page.hide()
        self.layout().addWidget(page)

    def currentWidget(self):
        return self._current

    def setCurrentWidget(self, page):
        if self._current is not None and self._current is not page:
            self._current.hide()
        self._current = page
        page.show()


class ToolboxEntryCard(CardWidget):
    def __init__(self, icon, title, desc, on_click, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(lambda: on_click())

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        icon_widget = IconWidget(icon)
        icon_widget.setFixedSize(24, 24)
        layout.addWidget(icon_widget, 0, Qt.AlignmentFlag.AlignTop)

        text_col = QVBoxLayout()
        text_col.setSpacing(3)
        title_label = StrongBodyLabel(title)
        setFont(title_label, 14, QFont.Weight.Medium)
        text_col.addWidget(title_label)

        desc_label = CaptionLabel(desc)
        desc_label.setWordWrap(True)
        desc_label.setTextColor(QColor(128, 128, 128))
        text_col.addWidget(desc_label)
        text_col.addStretch(1)
        layout.addLayout(text_col, 1)

        btn = TransparentToolButton(FIF.CHEVRON_RIGHT_MED)
        btn.setFixedSize(32, 32)
        btn.setToolTip(title)
        btn.clicked.connect(lambda checked=False: on_click())
        layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignVCenter)

        from PySide6.QtWidgets import QGraphicsDropShadowEffect
        self.shadow = QGraphicsDropShadowEffect(self)
        self.shadow.setBlurRadius(10)
        self.shadow.setXOffset(0)
        self.shadow.setYOffset(2)
        from qfluentwidgets.common.style_sheet import isDarkTheme
        self.shadow.setColor(QColor(0, 0, 0, 25 if isDarkTheme() else 40))
        self.setGraphicsEffect(self.shadow)

        from PySide6.QtCore import QVariantAnimation
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(180)
        self.anim.valueChanged.connect(self._on_anim_value)
        self._offset = 0.0

    def _on_anim_value(self, val):
        self._offset = val
        from qfluentwidgets.common.style_sheet import isDarkTheme
        self.shadow.setYOffset(2 + int(val * 4))
        self.shadow.setBlurRadius(10 + int(val * 8))
        self.shadow.setColor(QColor(0, 0, 0, int((25 if isDarkTheme() else 40) + val * 15)))
        margin = 16 - int(val * 4)
        self.layout().setContentsMargins(16, margin, 16, 32 - margin)
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.anim.setStartValue(self._offset)
        self.anim.setEndValue(1.0)
        self.anim.start()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.anim.setStartValue(self._offset)
        self.anim.setEndValue(0.0)
        self.anim.start()

class ToolboxPage(ScrollArea):
    toolLog = Signal(str)
    toolDone = Signal(bool, str)
    analysisDone = Signal(bool, str, object)
    recommendDone = Signal(object, str)
    undoDone = Signal(bool, str)
    progressUpdate = Signal(int, str)
    cachePresetDone = Signal(object, str)
    cacheBatchDone = Signal(object, str)
    cacheBatchProgress = Signal(int, str)
    downloadScanDone = Signal(object, str)
    toolboxDeleteDone = Signal(str, bool, str)
    toolboxScopedLog = Signal(str, str)
    toolboxTaskStateChanged = Signal(bool, str, int)

    def __init__(self, main_win, stop_event, parent=None):
        super().__init__(parent)
        self.main_win = main_win
        self.stop_event = stop_event
        self._analysis_plan = None
        self._analysis_running = False
        self._task_lock = threading.Lock()
        self._active_toolbox_worker = None
        self._active_toolbox_task_name = ""
        self._toolbox_task_generation = 0
        self.setObjectName("toolboxPage")
        self.enableTransparentBackground()

        self.view = QWidget()
        self.view.setObjectName("toolboxView")
        self.setWidget(self.view)
        self.setWidgetResizable(True)

        root = QVBoxLayout(self.view)
        root.setContentsMargins(28, 12, 28, 20)
        root.setSpacing(12)
        title_row = make_title_row(FIF.DEVELOPER_TOOLS, "工具箱")
        self.lbl_title = title_row.itemAt(1).widget()
        self._current_tool_title = None
        self.embedded_tools = {}
        self.btn_back = ToolButton(FIF.LEFT_ARROW)
        self.btn_back.setFixedSize(36, 36)
        self.btn_back.clicked.connect(self._show_tool_home)
        self.btn_back.hide()
        title_row.insertWidget(0, self.btn_back)
        root.addLayout(title_row)

        self.lbl_home_desc = CaptionLabel("集中放置高频工具入口，并提供常用的磁盘空间优化工具。")
        self.lbl_home_desc.setWordWrap(True)
        self.lbl_home_desc.setTextColor(QColor(128, 128, 128))
        root.addWidget(self.lbl_home_desc)

        self.stack = ToolboxStack(self.view)
        self.stack.setObjectName("toolboxStack")
        root.addWidget(self.stack, 1)

        self.home_page = QWidget(self.view)
        self.home_page.setObjectName("toolboxHomePage")
        home_layout = QVBoxLayout(self.home_page)
        home_layout.setContentsMargins(0, 0, 0, 0)
        home_layout.setSpacing(12)

        entries = [
            (FIF.SPEED_HIGH, "一键体检", "检查空间占用，发现可清理项目。", self._show_checkup_tool),
            (FIF.LINK, "软链接节省空间", "迁移文件或目录，并在原位置创建链接，减少系统盘占用。", self._show_softlink_tool),
            (FIF.MOVE, "常用缓存迁移", "扫描常用缓存，选择目标根目录后可勾选多项批量迁移。", self._show_cache_preset_tool),
            (FIF.DOWNLOAD, "下载目录整理", "按安装包、压缩包、旧文件和大目录列出下载残留，支持定位与清理。", self._show_download_tool),
            (FIF.PIE_SINGLE, "空间占用与增长", "目录树、占用图和历史快照对比，找出持续增长的目录。", self._show_space_usage_tool),
            (FIF.CODE, "开发环境与 Docker / WSL", "查看项目依赖和构建缓存，管理 Docker 缓存和虚拟磁盘。", self._show_development_tool),
        ]

        entry_grid = QGridLayout()
        entry_grid.setSpacing(12)
        entry_grid.setColumnStretch(0, 1)
        entry_grid.setColumnStretch(1, 1)
        for index, entry in enumerate(entries):
            entry_grid.addWidget(ToolboxEntryCard(*entry, parent=self.view), index // 2, index % 2)
        home_layout.addLayout(entry_grid)
        home_layout.addStretch(1)
        self.stack.addWidget(self.home_page)

        self.softlink_page = QWidget(self.view)
        self.softlink_page.setObjectName("toolboxSoftlinkPage")
        soft_page_layout = QVBoxLayout(self.softlink_page)
        soft_page_layout.setContentsMargins(0, 0, 0, 0)
        soft_page_layout.setSpacing(12)

        intro_label = CaptionLabel("把原路径迁移到新的存储目录，并在原位置创建链接。目录会逐项迁移，取消或异常后可再次点击继续。")
        intro_label.setWordWrap(True)
        intro_label.setTextColor(QColor(128, 128, 128))
        soft_page_layout.addWidget(intro_label)

        # ── 第 1 步：选择源路径 ──
        source_card = CardWidget(self.softlink_page)
        source_layout = QVBoxLayout(source_card)
        source_layout.setContentsMargins(14, 14, 14, 14)
        source_layout.setSpacing(10)
        source_layout.addWidget(StrongBodyLabel("1. 选择源路径"))

        self.seg_link_source = SegmentedWidget(source_card)
        self.seg_link_source.addItem("manual", "手动选择")
        self.seg_link_source.addItem("recommend", "系统推荐")
        source_layout.addWidget(self.seg_link_source, 0, Qt.AlignmentFlag.AlignLeft)

        self.link_manual_panel = QWidget(source_card)
        src_row = QHBoxLayout(self.link_manual_panel)
        src_row.setContentsMargins(0, 0, 0, 0)
        src_row.setSpacing(8)
        self.edit_link_source = LineEdit()
        self.edit_link_source.setPlaceholderText("源路径：需要迁移的文件或文件夹")
        self.edit_link_source.textChanged.connect(self._update_link_preview)
        src_row.addWidget(self.edit_link_source, 1)
        btn_pick_dir = PushButton(FIF.FOLDER, "选择目录")
        btn_pick_dir.setFixedHeight(32)
        btn_pick_dir.clicked.connect(self._choose_link_source_dir)
        src_row.addWidget(btn_pick_dir)
        btn_pick_file = PushButton(FIF.DOCUMENT, "选择文件")
        btn_pick_file.setFixedHeight(32)
        btn_pick_file.clicked.connect(self._choose_link_source_file)
        src_row.addWidget(btn_pick_file)
        source_layout.addWidget(self.link_manual_panel)

        self.link_recommend_panel = QWidget(source_card)
        rec_layout = QVBoxLayout(self.link_recommend_panel)
        rec_layout.setContentsMargins(0, 0, 0, 0)
        rec_layout.setSpacing(10)

        rec_desc = CaptionLabel('直接按所选磁盘进行分析，系统会按体积和目录类型推荐适合迁移的候选项。双击推荐项或点击"使用所选项"会自动填入源路径。')
        rec_desc.setWordWrap(True)
        rec_desc.setTextColor(QColor(128, 128, 128))
        rec_layout.addWidget(rec_desc)

        rec_top = QHBoxLayout()
        rec_top.setSpacing(8)
        rec_top.addWidget(CaptionLabel("扫描范围"))
        self.recommend_drive_sel = DriveSelector(default_checked={"C:\\"}, parent=self)
        rec_top.addWidget(self.recommend_drive_sel, 1)
        self.btn_recommend = PushButton(FIF.SEARCH, "扫描推荐项")
        self.btn_recommend.setFixedHeight(32)
        self.btn_recommend.clicked.connect(self._start_recommend_scan)
        rec_top.addWidget(self.btn_recommend)
        rec_layout.addLayout(rec_top)

        self.lbl_recommend_hint = CaptionLabel("推荐结果：未开始扫描")
        self.lbl_recommend_hint.setWordWrap(True)
        self.lbl_recommend_hint.setTextColor(QColor(128, 128, 128))
        rec_layout.addWidget(self.lbl_recommend_hint)

        self.tbl_recommend = TableWidget()
        self.tbl_recommend.setColumnCount(4)
        self.tbl_recommend.setHorizontalHeaderLabels(["目录名", "大小", "路径", "推荐理由"])
        self.tbl_recommend.verticalHeader().setVisible(False)
        self.tbl_recommend.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_recommend.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_recommend.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        rec_header = self.tbl_recommend.horizontalHeader()
        rec_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        rec_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        rec_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        rec_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl_recommend.setColumnWidth(0, 160)
        self.tbl_recommend.setColumnWidth(1, 90)
        style_table(self.tbl_recommend)
        self.tbl_recommend.itemDoubleClicked.connect(lambda _: self._use_selected_recommendation())
        self.tbl_recommend.setMinimumHeight(180)
        rec_layout.addWidget(self.tbl_recommend)
        self.recommend_empty_hint = TableEmptyHint(self.tbl_recommend, "暂无推荐项，点击上方「扫描推荐项」开始分析")

        rec_bottom = QHBoxLayout()
        rec_bottom.setSpacing(8)
        self.btn_use_recommend = PushButton(FIF.ACCEPT, "使用所选项")
        self.btn_use_recommend.setFixedHeight(32)
        self.btn_use_recommend.clicked.connect(self._use_selected_recommendation)
        rec_bottom.addWidget(self.btn_use_recommend)
        rec_bottom.addStretch(1)
        rec_layout.addLayout(rec_bottom)
        source_layout.addWidget(self.link_recommend_panel)
        soft_page_layout.addWidget(source_card)
        self.seg_link_source.currentItemChanged.connect(self._on_link_source_mode_changed)
        self.seg_link_source.setCurrentItem("manual")

        # ── 第 2 步：选择目标目录 ──
        config_card = CardWidget(self.softlink_page)
        config_layout = QVBoxLayout(config_card)
        config_layout.setContentsMargins(14, 14, 14, 14)
        config_layout.setSpacing(10)
        config_layout.addWidget(StrongBodyLabel("2. 选择目标目录"))

        dst_row = QHBoxLayout()
        dst_row.setSpacing(8)
        self.edit_link_dest = LineEdit()
        self.edit_link_dest.setPlaceholderText("目标目录：迁移后的存放目录")
        self.edit_link_dest.textChanged.connect(self._update_link_preview)
        dst_row.addWidget(self.edit_link_dest, 1)
        btn_pick_dest = PushButton(FIF.FOLDER, "选择目标目录")
        btn_pick_dest.setFixedHeight(32)
        btn_pick_dest.clicked.connect(self._choose_link_dest_dir)
        dst_row.addWidget(btn_pick_dest)
        config_layout.addLayout(dst_row)

        option_row = QHBoxLayout()
        option_row.setSpacing(10)
        option_row.addWidget(CaptionLabel("链接模式"))
        self.cb_link_mode = ComboBox()
        self.cb_link_mode.addItems(["目录联接（推荐）", "符号链接"])
        self.cb_link_mode.setFixedWidth(240)
        self.cb_link_mode.currentIndexChanged.connect(self._update_link_preview)
        option_row.addWidget(self.cb_link_mode)
        option_row.addStretch(1)
        config_layout.addLayout(option_row)

        self.lbl_link_preview = CaptionLabel("目标预览：-")
        self.lbl_link_preview.setWordWrap(True)
        self.lbl_link_preview.setTextColor(QColor(128, 128, 128))
        config_layout.addWidget(self.lbl_link_preview)
        soft_page_layout.addWidget(config_card)

        # ── 第 3 步：分析并执行 ──
        analysis_card = CardWidget(self.softlink_page)
        analysis_layout = QVBoxLayout(analysis_card)
        analysis_layout.setContentsMargins(14, 14, 14, 14)
        analysis_layout.setSpacing(8)
        analysis_layout.addWidget(StrongBodyLabel("3. 分析并执行"))

        analysis_desc = CaptionLabel("先分析预计迁移大小、目标路径、剩余空间和权限需求，再决定是否执行。")
        analysis_desc.setWordWrap(True)
        analysis_desc.setTextColor(QColor(128, 128, 128))
        analysis_layout.addWidget(analysis_desc)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        grid.addWidget(CaptionLabel("源类型"), 0, 0)
        self.lbl_analysis_kind = BodyLabel("-")
        self.lbl_analysis_kind.setWordWrap(True)
        grid.addWidget(self.lbl_analysis_kind, 0, 1)

        grid.addWidget(CaptionLabel("预计迁移大小"), 1, 0)
        self.lbl_analysis_size = BodyLabel("-")
        self.lbl_analysis_size.setWordWrap(True)
        grid.addWidget(self.lbl_analysis_size, 1, 1)

        grid.addWidget(CaptionLabel("目标路径"), 2, 0)
        self.lbl_analysis_target = BodyLabel("-")
        self.lbl_analysis_target.setWordWrap(True)
        grid.addWidget(self.lbl_analysis_target, 2, 1)

        grid.addWidget(CaptionLabel("目标剩余空间"), 3, 0)
        self.lbl_analysis_free = BodyLabel("-")
        self.lbl_analysis_free.setWordWrap(True)
        grid.addWidget(self.lbl_analysis_free, 3, 1)

        grid.addWidget(CaptionLabel("权限需求"), 4, 0)
        self.lbl_analysis_permission = BodyLabel("-")
        self.lbl_analysis_permission.setWordWrap(True)
        grid.addWidget(self.lbl_analysis_permission, 4, 1)
        analysis_layout.addLayout(grid)

        self.lbl_analysis_status = CaptionLabel("分析状态：未开始")
        self.lbl_analysis_status.setWordWrap(True)
        self.lbl_analysis_status.setTextColor(QColor(128, 128, 128))
        analysis_layout.addWidget(self.lbl_analysis_status)

        self.lbl_analysis_warnings = CaptionLabel("风险提示：-")
        self.lbl_analysis_warnings.setWordWrap(True)
        self.lbl_analysis_warnings.setTextColor(QColor(196, 92, 32))
        analysis_layout.addWidget(self.lbl_analysis_warnings)

        run_row = QHBoxLayout()
        run_row.setSpacing(10)
        run_row.addStretch(1)
        self.btn_analyze_link = PushButton(FIF.SEARCH, "执行前分析")
        self.btn_analyze_link.setFixedHeight(34)
        self.btn_analyze_link.clicked.connect(self._start_link_analysis)
        run_row.addWidget(self.btn_analyze_link)
        self.btn_cancel_link = PushButton(FIF.CANCEL, "停止")
        self.btn_cancel_link.setFixedHeight(34)
        self.btn_cancel_link.hide()
        self.btn_cancel_link.clicked.connect(self._cancel_link_task)
        run_row.addWidget(self.btn_cancel_link)
        self.btn_run_link = PrimaryPushButton(FIF.SAVE, "开始/继续迁移并创建链接")
        self.btn_run_link.setFixedHeight(34)
        self.btn_run_link.clicked.connect(self._start_link_task)
        run_row.addWidget(self.btn_run_link)
        analysis_layout.addLayout(run_row)
        soft_page_layout.addWidget(analysis_card)

        # ── 迁移历史卡片 ──
        hist_card = CardWidget(self.softlink_page)
        hist_layout = QVBoxLayout(hist_card)
        hist_layout.setContentsMargins(14, 14, 14, 14)
        hist_layout.setSpacing(8)
        hist_header = QHBoxLayout()
        hist_header.addWidget(StrongBodyLabel("迁移历史"))
        hist_header.addStretch(1)
        self.btn_refresh_history = PushButton(FIF.SYNC, "刷新")
        self.btn_refresh_history.setFixedHeight(30)
        self.btn_refresh_history.clicked.connect(self._refresh_history)
        hist_header.addWidget(self.btn_refresh_history)
        self.btn_undo_link = PushButton(FIF.CANCEL, "撤销选中")
        self.btn_undo_link.setFixedHeight(30)
        self.btn_undo_link.clicked.connect(self._start_undo_link)
        hist_header.addWidget(self.btn_undo_link)
        hist_layout.addLayout(hist_header)

        self.tbl_history = TableWidget()
        self.tbl_history.setColumnCount(4)
        self.tbl_history.setHorizontalHeaderLabels(["时间", "源路径", "目标路径", "模式"])
        self.tbl_history.verticalHeader().setVisible(False)
        self.tbl_history.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_history.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_history.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._setup_history_columns()
        self.tbl_history.setMinimumHeight(120)
        self.tbl_history.setMaximumHeight(200)
        style_table(self.tbl_history)
        hist_layout.addWidget(self.tbl_history)

        self.lbl_history_empty = CaptionLabel("暂无迁移记录")
        self.lbl_history_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_history_empty.setTextColor(QColor(160, 160, 160))
        hist_layout.addWidget(self.lbl_history_empty)
        soft_page_layout.addWidget(hist_card)

        self.footer = PageFooterWidget(auto_hide_log=True)
        soft_page_layout.addWidget(self.footer)
        soft_page_layout.addStretch(1)
        self.stack.addWidget(self.softlink_page)

        self.cache_preset_page = QWidget(self.view)
        self.cache_preset_page.setObjectName("toolboxCachePresetPage")
        cache_layout = QVBoxLayout(self.cache_preset_page)
        cache_layout.setContentsMargins(0, 0, 0, 0)
        cache_layout.setSpacing(12)

        cache_desc = CaptionLabel(
            "扫描常见软件缓存后，可统一选择目标根目录并勾选多项一键迁移；"
            "目标子目录会复刻源盘目录结构。"
        )
        cache_desc.setWordWrap(True)
        cache_desc.setTextColor(QColor(128, 128, 128))
        cache_layout.addWidget(cache_desc)

        cache_card = CardWidget(self.cache_preset_page)
        cache_card_layout = QVBoxLayout(cache_card)
        cache_card_layout.setContentsMargins(14, 14, 14, 14)
        cache_card_layout.setSpacing(10)
        cache_top = QHBoxLayout()
        cache_top.setSpacing(8)
        cache_top.addWidget(StrongBodyLabel("缓存迁移候选"))
        cache_top.addStretch(1)
        cache_top.addWidget(CaptionLabel("分类"))
        self.cb_cache_category = ComboBox()
        self.cb_cache_category.addItems(["全部"] + cache_preset_categories())
        self.cb_cache_category.setFixedWidth(130)
        cache_top.addWidget(self.cb_cache_category)
        cache_top.addWidget(CaptionLabel("最小 MB"))
        self.sp_cache_min_mb = SpinBox()
        self.sp_cache_min_mb.setRange(0, 10240)
        self.sp_cache_min_mb.setValue(50)
        self.sp_cache_min_mb.setFixedWidth(150)
        cache_top.addWidget(self.sp_cache_min_mb)
        self.btn_scan_cache_presets = PushButton(FIF.SEARCH, "扫描预设")
        self.btn_scan_cache_presets.setFixedHeight(32)
        self.btn_scan_cache_presets.clicked.connect(self._start_cache_preset_scan)
        cache_top.addWidget(self.btn_scan_cache_presets)
        cache_card_layout.addLayout(cache_top)

        cache_dest_row = QHBoxLayout()
        cache_dest_row.setSpacing(8)
        cache_dest_row.addWidget(CaptionLabel("批量目标根目录"))
        self.edit_cache_batch_dest = LineEdit()
        self.edit_cache_batch_dest.setPlaceholderText(r"例如：D:\_linked")
        self.edit_cache_batch_dest.textChanged.connect(self._update_cache_target_previews)
        cache_dest_row.addWidget(self.edit_cache_batch_dest, 1)
        self.btn_pick_cache_batch_dest = PushButton(FIF.FOLDER, "选择")
        self.btn_pick_cache_batch_dest.clicked.connect(self._choose_cache_batch_dest)
        cache_dest_row.addWidget(self.btn_pick_cache_batch_dest)
        cache_card_layout.addLayout(cache_dest_row)

        self.lbl_cache_preset_hint = CaptionLabel("扫描结果：未开始")
        self.lbl_cache_preset_hint.setWordWrap(True)
        self.lbl_cache_preset_hint.setTextColor(QColor(128, 128, 128))
        cache_card_layout.addWidget(self.lbl_cache_preset_hint)

        self.tbl_cache_presets = TableWidget()
        self.tbl_cache_presets.setColumnCount(8)
        self.tbl_cache_presets.setHorizontalHeaderLabels(
            [" ", "分类", "名称", "大小", "状态", "源路径", "目标路径", "建议"]
        )
        self.tbl_cache_presets.verticalHeader().setVisible(False)
        self.tbl_cache_presets.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_cache_presets.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_cache_presets.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_cache_presets.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tbl_cache_presets.customContextMenuRequested.connect(
            lambda pos: make_ctx(self, self.tbl_cache_presets, pos, 5)
        )
        cache_header = self.tbl_cache_presets.horizontalHeader()
        cache_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.tbl_cache_presets.setColumnWidth(0, 44)
        cache_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        cache_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        cache_header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        cache_header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        cache_header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        cache_header.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        cache_header.setSectionResizeMode(7, QHeaderView.ResizeMode.Interactive)
        self.tbl_cache_presets.setColumnWidth(7, 180)
        self.tbl_cache_presets.setMinimumHeight(240)
        style_table(self.tbl_cache_presets)
        self.tbl_cache_presets.itemDoubleClicked.connect(lambda _: self._use_selected_cache_preset())
        cache_card_layout.addWidget(self.tbl_cache_presets, 1)
        self.cache_empty_hint = TableEmptyHint(self.tbl_cache_presets, "暂无扫描结果，点击上方「扫描预设」开始")

        cache_actions = QHBoxLayout()
        cache_actions.setSpacing(8)
        self.btn_select_cache_presets = PushButton(FIF.ACCEPT, "全选")
        self.btn_select_cache_presets.setFixedHeight(30)
        self.btn_select_cache_presets.clicked.connect(self._toggle_cache_preset_checks)
        cache_actions.addWidget(self.btn_select_cache_presets)
        self.btn_use_cache_preset = PushButton(FIF.LINK, "单项设置")
        self.btn_use_cache_preset.setFixedHeight(30)
        self.btn_use_cache_preset.clicked.connect(self._use_selected_cache_preset)
        cache_actions.addWidget(self.btn_use_cache_preset)
        self.btn_locate_cache_preset = PushButton(FIF.FOLDER, "定位")
        self.btn_locate_cache_preset.setFixedHeight(30)
        self.btn_locate_cache_preset.clicked.connect(self._open_selected_cache_preset)
        cache_actions.addWidget(self.btn_locate_cache_preset)
        cache_actions.addStretch(1)
        self.btn_cancel_cache_batch = PushButton(FIF.CANCEL, "停止")
        self.btn_cancel_cache_batch.setFixedHeight(30)
        self.btn_cancel_cache_batch.clicked.connect(self._cancel_cache_batch_migration)
        self.btn_cancel_cache_batch.hide()
        cache_actions.addWidget(self.btn_cancel_cache_batch)
        self.btn_migrate_cache_batch = PrimaryPushButton(FIF.LINK, "一键迁移")
        self.btn_migrate_cache_batch.setFixedHeight(30)
        self.btn_migrate_cache_batch.clicked.connect(self._start_cache_batch_migration)
        cache_actions.addWidget(self.btn_migrate_cache_batch)
        cache_card_layout.addLayout(cache_actions)
        cache_layout.addWidget(cache_card, 1)

        self.cache_preset_footer = PageFooterWidget(auto_hide_log=True)
        cache_layout.addWidget(self.cache_preset_footer)
        self.stack.addWidget(self.cache_preset_page)

        self.download_page = QWidget(self.view)
        self.download_page.setObjectName("toolboxDownloadPage")
        download_layout = QVBoxLayout(self.download_page)
        download_layout.setContentsMargins(0, 0, 0, 0)
        download_layout.setSpacing(12)
        download_layout.addWidget(self._make_hint_label("扫描下载目录中的安装包、压缩包、临时下载、旧文件和大目录，按磁盘清理价值排序。"))

        download_card = CardWidget(self.download_page)
        download_card_layout = QVBoxLayout(download_card)
        download_card_layout.setContentsMargins(14, 14, 14, 14)
        download_card_layout.setSpacing(10)
        download_top = QHBoxLayout()
        download_top.setSpacing(8)
        download_top.addWidget(StrongBodyLabel("下载目录"))
        self.edit_download_dir = LineEdit()
        self.edit_download_dir.setPlaceholderText("留空时自动使用系统下载目录")
        default_downloads = default_download_dirs()
        if default_downloads:
            self.edit_download_dir.setText(default_downloads[0])
        download_top.addWidget(self.edit_download_dir, 1)
        self.btn_pick_download_dir = PushButton(FIF.FOLDER, "选择")
        self.btn_pick_download_dir.setFixedHeight(32)
        self.btn_pick_download_dir.clicked.connect(self._choose_download_dir)
        download_top.addWidget(self.btn_pick_download_dir)
        download_card_layout.addLayout(download_top)

        download_filter = QHBoxLayout()
        download_filter.setSpacing(8)
        download_filter.addWidget(CaptionLabel("最小 MB"))
        self.sp_download_min_mb = SpinBox()
        self.sp_download_min_mb.setRange(0, 102400)
        self.sp_download_min_mb.setValue(20)
        self.sp_download_min_mb.setFixedWidth(150)
        download_filter.addWidget(self.sp_download_min_mb)
        download_filter.addWidget(CaptionLabel("最少天数"))
        self.sp_download_min_days = SpinBox()
        self.sp_download_min_days.setRange(0, 3650)
        self.sp_download_min_days.setValue(0)
        self.sp_download_min_days.setFixedWidth(150)
        download_filter.addWidget(self.sp_download_min_days)
        self.chk_download_dirs = CheckBox("包含文件夹")
        self.chk_download_dirs.setChecked(True)
        download_filter.addWidget(self.chk_download_dirs)
        download_filter.addStretch(1)
        self.btn_scan_downloads = PushButton(FIF.SEARCH, "扫描下载目录")
        self.btn_scan_downloads.setFixedHeight(32)
        self.btn_scan_downloads.clicked.connect(self._start_download_scan)
        download_filter.addWidget(self.btn_scan_downloads)
        self.btn_cancel_download_scan = PushButton(FIF.CANCEL, "停止")
        self.btn_cancel_download_scan.setFixedHeight(32)
        self.btn_cancel_download_scan.clicked.connect(lambda: self.stop_event.set())
        download_filter.addWidget(self.btn_cancel_download_scan)
        download_card_layout.addLayout(download_filter)

        self.lbl_download_hint = CaptionLabel("扫描结果：未开始")
        self.lbl_download_hint.setWordWrap(True)
        self.lbl_download_hint.setTextColor(QColor(128, 128, 128))
        download_card_layout.addWidget(self.lbl_download_hint)
        self.tbl_downloads = self._make_tool_result_table([" ", "分类", "名称", "大小", "修改时间", "路径", "建议"], path_col=5)
        download_card_layout.addWidget(self.tbl_downloads, 1)
        self.download_empty_hint = TableEmptyHint(self.tbl_downloads, "暂无扫描结果，点击上方「扫描下载目录」开始")
        download_actions = QHBoxLayout()
        download_actions.setSpacing(8)
        self.btn_select_downloads = PushButton(FIF.ACCEPT, "全选")
        self.btn_select_downloads.setFixedHeight(30)
        self.btn_select_downloads.clicked.connect(lambda: self._toggle_tool_table_checks(self.tbl_downloads, self.btn_select_downloads))
        download_actions.addWidget(self.btn_select_downloads)
        self.btn_open_download = PushButton(FIF.FOLDER, "定位")
        self.btn_open_download.setFixedHeight(30)
        self.btn_open_download.clicked.connect(lambda: self._open_selected_tool_item(self.tbl_downloads))
        download_actions.addWidget(self.btn_open_download)
        download_actions.addStretch(1)
        self.chk_download_permanent = CheckBox("永久删除")
        download_actions.addWidget(self.chk_download_permanent)
        self.btn_delete_downloads = PrimaryPushButton(FIF.DELETE, "清理已勾选")
        self.btn_delete_downloads.setFixedHeight(30)
        self.btn_delete_downloads.clicked.connect(self._start_download_delete)
        download_actions.addWidget(self.btn_delete_downloads)
        download_card_layout.addLayout(download_actions)
        download_layout.addWidget(download_card, 1)
        self.download_footer = PageFooterWidget(auto_hide_log=True)
        download_layout.addWidget(self.download_footer)
        self.stack.addWidget(self.download_page)

        self.toolLog.connect(self._append_tool_log)
        self.toolDone.connect(self._finish_link_task)
        self.analysisDone.connect(self._finish_link_analysis)
        self.recommendDone.connect(self._finish_recommend_scan)
        self.undoDone.connect(self._finish_undo_link)
        self.progressUpdate.connect(self._on_progress_update)
        self.cachePresetDone.connect(self._finish_cache_preset_scan)
        self.cacheBatchDone.connect(self._finish_cache_batch_migration)
        self.cacheBatchProgress.connect(self._on_cache_batch_progress)
        self.downloadScanDone.connect(self._finish_download_scan)
        self.toolboxDeleteDone.connect(self._finish_toolbox_delete)
        self.toolboxScopedLog.connect(self._append_scoped_tool_log)
        self.toolboxTaskStateChanged.connect(self._set_toolbox_task_state)
        self._reset_link_analysis()
        self._update_link_preview()
        self._refresh_history()
        self._apply_toolbox_style()
        qconfig.themeChanged.connect(self._apply_toolbox_style)
        qconfig.themeChangedFinished.connect(self._apply_toolbox_style)
        self._show_tool_home()

    def _set_toolbox_task_state(self, running, task_name="", generation=0):
        if int(generation or 0) != int(self._toolbox_task_generation):
            return
        self.btn_back.setEnabled(not bool(running))
        self._active_toolbox_task_name = str(task_name or "") if running else ""
        for hint in (self.recommend_empty_hint, self.cache_empty_hint, self.download_empty_hint):
            hint.set_busy(running)

    def _start_toolbox_worker(self, task_name, target, before_start=None, notify=True):
        with self._task_lock:
            existing = self._active_toolbox_worker
            if existing is not None and existing.is_alive():
                if notify:
                    InfoBar.warning(
                        "任务进行中",
                        f"工具箱正在执行“{self._active_toolbox_task_name or '当前任务'}”，请先停止或等待完成",
                        orient=Qt.Orientation.Horizontal,
                        isClosable=True,
                        position=InfoBarPosition.TOP,
                        duration=3000,
                        parent=self.main_win,
                    )
                return None

            self.stop_event.clear()
            try:
                if before_start is not None:
                    before_start()
            except Exception as e:
                log_background_error(f"准备工具箱任务 {task_name}", e)
                return None

            generation = int(getattr(self, "_toolbox_task_generation", 0)) + 1
            self._toolbox_task_generation = generation

            def _runner():
                try:
                    target()
                except Exception as e:
                    log_background_error(f"工具箱任务 {task_name}", e)
                finally:
                    current = threading.current_thread()
                    with self._task_lock:
                        if self._active_toolbox_worker is current:
                            self._active_toolbox_worker = None
                    self.toolboxTaskStateChanged.emit(False, task_name, generation)

            worker = threading.Thread(
                target=_runner,
                name=f"Toolbox-{task_name}",
                daemon=True,
            )
            self._active_toolbox_worker = worker
            self._active_toolbox_task_name = str(task_name or "")
            self.toolboxTaskStateChanged.emit(True, task_name, generation)
            worker.start()
            return worker

    def _invoke_when_toolbox_idle(self, callback, retries=80):
        shutdown_check = getattr(self.main_win, "_is_shutting_down", None)
        if callable(shutdown_check) and shutdown_check():
            return False
        with self._task_lock:
            worker = self._active_toolbox_worker
        if worker is not None and worker.is_alive():
            if retries > 0:
                QTimer.singleShot(
                    25,
                    lambda: self._invoke_when_toolbox_idle(callback, retries - 1),
                )
            return False
        callback()
        return True

    def wait_for_active_task(self, timeout=8.0):
        self.stop_event.set()
        with self._task_lock:
            worker = self._active_toolbox_worker
        if worker is None or worker is threading.current_thread():
            return True
        worker.join(timeout=max(0.0, float(timeout or 0)))
        return not worker.is_alive()

    def _apply_toolbox_style(self):
        self.viewport().setStyleSheet("background: transparent; border: none;")
        self.setStyleSheet("""
            QScrollArea#toolboxPage {
                background: transparent;
                border: none;
            }
            QWidget#toolboxView,
            QWidget#toolboxStack,
            QWidget#toolboxHomePage,
            QWidget#toolboxSoftlinkPage,
            QWidget#toolboxCachePresetPage,
            QWidget#toolboxDownloadPage {
                background: transparent;
                border: none;
            }
        """)
        for widget in (
            self.view,
            self.stack,
            self.home_page,
            self.softlink_page,
            self.cache_preset_page,
            self.download_page,
        ):
            widget.setAutoFillBackground(False)
            widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            widget.update()

    def _set_tool_title(self, title):
        self._current_tool_title = title
        home_title = _runtime_tr(self, "工具箱")
        self.lbl_title.setText(f"{home_title} › {_runtime_tr(self, title)}" if title else home_title)
        self.lbl_home_desc.setVisible(not title)

    def apply_language_layout(self):
        self._set_tool_title(self._current_tool_title)

    def _enter_tool(self, page, title):
        self._set_tool_title(title)
        self.btn_back.show()
        self.stack.setCurrentWidget(page)
        QTimer.singleShot(0, self, lambda: self.verticalScrollBar().setValue(0))

    def _show_checkup_tool(self):
        page = self.main_win.pg_checkup
        if page is None:
            page = CheckupPage(self.main_win, sys.modules[__name__], self.stack)
            self.main_win.pg_checkup = page
            self.stack.addWidget(page)
            self.main_win.apply_language_to_widget(page)
        self._enter_tool(page, "一键体检")
        return page

    def _show_softlink_tool(self):
        self._update_link_preview()
        self._enter_tool(self.softlink_page, "软链接节省空间")

    def _on_link_source_mode_changed(self, mode):
        self.link_manual_panel.setVisible(mode == "manual")
        self.link_recommend_panel.setVisible(mode == "recommend")

    def _show_cache_preset_tool(self):
        self._enter_tool(self.cache_preset_page, "常用缓存迁移")

    def _make_hint_label(self, text):
        label = CaptionLabel(text)
        label.setWordWrap(True)
        label.setTextColor(QColor(128, 128, 128))
        return label

    def _make_tool_result_table(self, headers, path_col):
        table = TableWidget()
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        table.customContextMenuRequested.connect(lambda pos, t=table, c=path_col: make_ctx(self, t, pos, c))
        header = table.horizontalHeader()
        for col in range(len(headers)):
            if col == 0:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
                table.setColumnWidth(col, 44)
            elif col == path_col:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        table.setMinimumHeight(260)
        style_table(table)
        table.itemDoubleClicked.connect(lambda _: self._open_selected_tool_item(table))
        return table

    def _show_download_tool(self):
        self._enter_tool(self.download_page, "下载目录整理")

    def _show_embedded_tool(self, section, title):
        page = self.embedded_tools.get(section)
        if page is None:
            page = MaintenancePage(self.main_win, sys.modules[__name__], self.stack, sections=[section], embedded=True)
            self.embedded_tools[section] = page
            self.stack.addWidget(page)
            self.main_win.apply_language_to_widget(page)
        self._enter_tool(page, title)
        return page

    def _show_space_usage_tool(self):
        return self._show_embedded_tool(3, "空间占用与增长")

    def _show_development_tool(self):
        return self._show_embedded_tool(7, "开发环境与 Docker / WSL")

    def _choose_download_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "选择下载目录", self.edit_download_dir.text().strip() or os.path.expandvars(r"%USERPROFILE%"))
        if folder:
            self.edit_download_dir.setText(folder)

    def _set_tool_row(self, table, row, data, values):
        check_item = make_check_item(False)
        check_item.setData(Qt.ItemDataRole.UserRole, data)
        table.setItem(row, 0, check_item)
        for col, value in enumerate(values, start=1):
            if isinstance(value, tuple):
                text, raw = value
                item = SizeTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, int(raw))
            else:
                item = QTableWidgetItem(str(value))
            table.setItem(row, col, item)

    def _tool_table_checked_paths(self, table):
        paths = []
        for row in range(table.rowCount()):
            if not is_row_checked(table, row):
                continue
            item = table.item(row, 0)
            data = item.data(Qt.ItemDataRole.UserRole) if item else None
            if isinstance(data, dict) and data.get("path"):
                paths.append(data["path"])
        return paths

    def _toggle_tool_table_checks(self, table, button):
        if table.rowCount() == 0:
            return
        checked_count = sum(1 for row in range(table.rowCount()) if is_row_checked(table, row))
        checked = checked_count < table.rowCount()
        for row in range(table.rowCount()):
            set_row_checked(table, row, checked)
        button.setText("取消全选" if checked else "全选")
        button.setIcon(FIF.CLOSE if checked else FIF.ACCEPT)

    def _open_selected_tool_item(self, table):
        row = table.currentRow()
        if row < 0:
            InfoBar.warning("提示", "请先选择一个项目", parent=self.main_win)
            return
        item = table.item(row, 0)
        data = item.data(Qt.ItemDataRole.UserRole) if item else None
        path = data.get("path", "") if isinstance(data, dict) else ""
        if path:
            open_explorer(path)

    def _append_download_log(self, text):
        self.download_footer.show_log_if_hidden()
        append_capped_log(self.download_footer.log, text, LOG_MAX_LINES)

    def _append_cache_log(self, text):
        self.cache_preset_footer.show_log_if_hidden()
        append_capped_log(self.cache_preset_footer.log, text, LOG_MAX_LINES)

    def _append_scoped_tool_log(self, kind, text):
        if kind == "download":
            self._append_download_log(text)
        elif kind == "cache":
            self._append_cache_log(text)

    def _on_cache_batch_progress(self, value, status):
        self.cache_preset_footer.pb.setValue(value)
        if status:
            self.cache_preset_footer.set_status(status, value)

    def _start_download_scan(self):
        root_text = self.edit_download_dir.text().strip()
        roots = [root_text] if root_text else default_download_dirs()
        min_size_bytes = int(self.sp_download_min_mb.value()) * 1024 * 1024
        min_age_days = int(self.sp_download_min_days.value())
        include_dirs = self.chk_download_dirs.isChecked()
        stop = self.stop_event

        def _worker():
            try:
                items, message = scan_download_candidates(
                    roots,
                    min_size_bytes=min_size_bytes,
                    min_age_days=min_age_days,
                    include_dirs=include_dirs,
                    log_fn=lambda text: self.toolboxScopedLog.emit("download", text),
                    stop_event=stop,
                )
                self.downloadScanDone.emit(items, message)
            except Exception as e:
                self.downloadScanDone.emit([], f"扫描失败：{format_exception_text(e)}")

        def _prepare():
            self.tbl_downloads.setRowCount(0)
            self.btn_select_downloads.setText("全选")
            self.btn_select_downloads.setIcon(FIF.ACCEPT)
            self.btn_scan_downloads.setEnabled(False)
            self.lbl_download_hint.setText("扫描结果：正在扫描下载目录...")
            self.download_footer.pb.setValue(15)
            self.download_footer.set_status("正在扫描下载目录...")

        self._start_toolbox_worker("下载目录扫描", _worker, before_start=_prepare)

    def _finish_download_scan(self, items, message):
        items = list(items or [])
        self.btn_scan_downloads.setEnabled(True)
        self.tbl_downloads.setRowCount(len(items))
        for row, data in enumerate(items):
            self._set_tool_row(
                self.tbl_downloads,
                row,
                data,
                [
                    data.get("category", ""),
                    data.get("name", ""),
                    (human_size(data.get("size", 0)), data.get("size", 0)),
                    data.get("mtime_text", "-"),
                    display_path(data.get("path", "")),
                    data.get("suggestion", ""),
                ],
            )
        if items:
            self.tbl_downloads.selectRow(0)
        self.lbl_download_hint.setText(f"扫描结果：{message}")
        self.download_footer.pb.setValue(100 if items else 0)
        self.download_footer.set_status(message, 100 if items else None)

    def _start_download_delete(self):
        paths = self._tool_table_checked_paths(self.tbl_downloads)
        if not paths:
            InfoBar.warning("提示", "请先勾选需要清理的下载项", parent=self.main_win)
            return
        permanent = self.chk_download_permanent.isChecked()
        action = "永久删除" if permanent else "移入回收站"
        if not MessageBox("确认清理", f"确定要{action} {len(paths)} 个下载项吗？", self.main_win).exec():
            return
        self._start_toolbox_delete("download", paths, permanent)

    def _start_toolbox_delete(self, kind, paths, permanent):
        stop = self.stop_event

        def _worker():
            ok, message = delete_toolbox_paths(
                paths,
                permanent,
                log_fn=lambda text: self.toolboxScopedLog.emit(kind, text),
                stop_event=stop,
            )
            self.toolboxDeleteDone.emit(kind, ok, message)

        def _prepare():
            self.btn_delete_downloads.setEnabled(False)
            self.download_footer.show_log_if_hidden()
            self.download_footer.set_status("正在清理已勾选项目...")

        self._start_toolbox_worker("下载清理", _worker, before_start=_prepare)

    def _finish_toolbox_delete(self, kind, ok, message):
        if kind == "download":
            self.btn_delete_downloads.setEnabled(True)
            self.download_footer.pb.setValue(100 if ok else 0)
            self.download_footer.set_status(message, 100 if ok else None)
            self._invoke_when_toolbox_idle(self._start_download_scan)

    def _show_tool_home(self):
        self._set_tool_title(None)
        self.btn_back.hide()
        self.stack.setCurrentWidget(self.home_page)
        QTimer.singleShot(0, self, lambda: self.verticalScrollBar().setValue(0))

    def _start_cache_preset_scan(self):
        category = self.cb_cache_category.currentText() or "全部"
        min_size_bytes = int(self.sp_cache_min_mb.value()) * 1024 * 1024
        stop = self.stop_event

        def _worker():
            try:
                items, message = list_cache_migration_presets(
                    category=category,
                    min_size_bytes=min_size_bytes,
                    include_missing=False,
                    stop_event=stop,
                )
                self.cachePresetDone.emit(items, message)
            except Exception as e:
                self.cachePresetDone.emit([], f"扫描失败：{format_exception_text(e)}")

        def _prepare():
            self.btn_scan_cache_presets.setEnabled(False)
            self.lbl_cache_preset_hint.setText("扫描结果：正在扫描常用缓存目录...")
            self.cache_preset_footer.pb.setValue(20)
            self.cache_preset_footer.set_status("正在扫描缓存预设...")

        self._start_toolbox_worker("缓存预设扫描", _worker, before_start=_prepare)

    def _finish_cache_preset_scan(self, items, message):
        items = list(items or [])
        self.btn_scan_cache_presets.setEnabled(True)
        self.tbl_cache_presets.setRowCount(len(items))
        destination = self.edit_cache_batch_dest.text().strip()
        for row, data in enumerate(items):
            row_data = dict(data)
            target = build_mirrored_cache_target_path(row_data.get("path", ""), destination)
            row_data["target_path"] = target
            check_item = make_check_item(False)
            check_item.setData(Qt.ItemDataRole.UserRole, row_data)
            if row_data.get("status") != "可迁移":
                check_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.tbl_cache_presets.setItem(row, 0, check_item)
            self.tbl_cache_presets.setItem(row, 1, QTableWidgetItem(row_data.get("category", "")))
            self.tbl_cache_presets.setItem(row, 2, QTableWidgetItem(row_data.get("name", "")))
            size_item = SizeTableWidgetItem(human_size(row_data.get("size", 0)))
            size_item.setData(Qt.ItemDataRole.UserRole, int(row_data.get("size", 0)))
            self.tbl_cache_presets.setItem(row, 3, size_item)
            self.tbl_cache_presets.setItem(row, 4, QTableWidgetItem(row_data.get("status", "")))
            self.tbl_cache_presets.setItem(row, 5, QTableWidgetItem(display_path(row_data.get("path", ""))))
            target_text = display_path(target) if target else ("请选择目标根目录" if not destination else "无法生成目标路径")
            target_item = QTableWidgetItem(target_text)
            target_item.setToolTip(display_path(target) if target else "")
            self.tbl_cache_presets.setItem(row, 6, target_item)
            reason_item = QTableWidgetItem(row_data.get("reason", ""))
            reason_item.setToolTip(row_data.get("reason", ""))
            self.tbl_cache_presets.setItem(row, 7, reason_item)
        if items:
            self.tbl_cache_presets.selectRow(0)
        self.btn_select_cache_presets.setText("全选")
        self.btn_select_cache_presets.setIcon(FIF.ACCEPT)
        self.lbl_cache_preset_hint.setText(f"扫描结果：{message}")
        self.cache_preset_footer.pb.setValue(100 if items else 0)
        self.cache_preset_footer.set_status(message, 100 if items else None)
        if items:
            InfoBar.success("扫描完成", message, parent=self.main_win)
        else:
            InfoBar.warning("扫描结果", message, parent=self.main_win)

    def _update_cache_target_previews(self, *_args):
        destination = self.edit_cache_batch_dest.text().strip()
        for row in range(self.tbl_cache_presets.rowCount()):
            check_item = self.tbl_cache_presets.item(row, 0)
            data = check_item.data(Qt.ItemDataRole.UserRole) if check_item else None
            if not isinstance(data, dict):
                continue
            row_data = dict(data)
            target = build_mirrored_cache_target_path(row_data.get("path", ""), destination)
            row_data["target_path"] = target
            check_item.setData(Qt.ItemDataRole.UserRole, row_data)
            target_item = self.tbl_cache_presets.item(row, 6)
            if target_item is None:
                target_item = QTableWidgetItem()
                self.tbl_cache_presets.setItem(row, 6, target_item)
            target_item.setText(
                display_path(target)
                if target
                else ("请选择目标根目录" if not destination else "无法生成目标路径")
            )
            target_item.setToolTip(display_path(target) if target else "")

    def _toggle_cache_preset_checks(self):
        eligible_rows = []
        for row in range(self.tbl_cache_presets.rowCount()):
            item = self.tbl_cache_presets.item(row, 0)
            if item is not None and item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                eligible_rows.append(row)
        if not eligible_rows:
            return
        checked_count = sum(1 for row in eligible_rows if is_row_checked(self.tbl_cache_presets, row))
        checked = checked_count < len(eligible_rows)
        for row in eligible_rows:
            set_row_checked(self.tbl_cache_presets, row, checked)
        self.btn_select_cache_presets.setText("取消全选" if checked else "全选")
        self.btn_select_cache_presets.setIcon(FIF.CLOSE if checked else FIF.ACCEPT)

    def _checked_cache_presets(self):
        selected = []
        for row in range(self.tbl_cache_presets.rowCount()):
            if not is_row_checked(self.tbl_cache_presets, row):
                continue
            item = self.tbl_cache_presets.item(row, 0)
            data = item.data(Qt.ItemDataRole.UserRole) if item else None
            if isinstance(data, dict) and data.get("status") == "可迁移":
                selected.append(dict(data))
        return selected

    def _choose_cache_batch_dest(self):
        current = self.edit_cache_batch_dest.text().strip()
        folder = QFileDialog.getExistingDirectory(
            self,
            "选择批量迁移目标根目录",
            current or "D:\\",
        )
        if folder:
            self.edit_cache_batch_dest.setText(folder)

    def _set_cache_batch_controls_enabled(self, enabled):
        for widget in (
            self.btn_scan_cache_presets,
            self.btn_select_cache_presets,
            self.btn_use_cache_preset,
            self.btn_locate_cache_preset,
            self.btn_migrate_cache_batch,
            self.edit_cache_batch_dest,
            self.btn_pick_cache_batch_dest,
        ):
            widget.setEnabled(bool(enabled))

    def _start_cache_batch_migration(self):
        items = self._checked_cache_presets()
        if not items:
            InfoBar.warning("提示", "请先勾选需要迁移的缓存项", parent=self.main_win)
            return

        destination_text = self.edit_cache_batch_dest.text().strip()
        destination = os.path.abspath(norm_path(destination_text)) if destination_text else ""
        if not destination or not os.path.isdir(destination):
            InfoBar.warning("提示", "请先选择存在的批量目标根目录", parent=self.main_win)
            return

        targets = [
            build_mirrored_cache_target_path(item.get("path", ""), destination)
            for item in items
        ]
        if any(not target for target in targets):
            InfoBar.error("无法迁移", "部分缓存项无法生成安全的目标路径", parent=self.main_win)
            return
        if any(
            _path_is_same_or_child(
                _normalize_safety_path(target),
                _normalize_safety_path(item.get("path", "")),
            )
            for item, target in zip(items, targets)
        ):
            InfoBar.error(
                "无法迁移",
                "目标根目录不能位于任何待迁移源路径内部",
                parent=self.main_win,
            )
            return

        total_size = sum(max(0, int(item.get("size", 0))) for item in items)
        sample_target = display_path(targets[0])
        confirmation = (
            f"将迁移 {len(items)} 个缓存项（约 {human_size(total_size)}），"
            "并在所选根目录下复刻源盘目录结构。\n\n"
            f"目标示例：{sample_target}\n\n"
            "每项会独立保存断点；取消或异常后可再次勾选继续。"
        )
        if not MessageBox("确认批量迁移", confirmation, self.main_win).exec():
            return

        stop = self.stop_event
        selected_items = tuple(dict(item) for item in items)

        def _worker():
            try:
                results, message = migrate_cache_presets_batch(
                    selected_items,
                    destination,
                    log_fn=lambda text: self.toolboxScopedLog.emit("cache", text),
                    stop_event=stop,
                    progress_fn=self.cacheBatchProgress.emit,
                )
                self.cacheBatchDone.emit(results, message)
            except Exception as e:
                self.cacheBatchDone.emit([], f"批量迁移失败：{format_exception_text(e)}")

        def _prepare():
            self._set_cache_batch_controls_enabled(False)
            self.btn_cancel_cache_batch.setEnabled(True)
            self.btn_cancel_cache_batch.show()
            self.cache_preset_footer.log.clear()
            self.cache_preset_footer.show_log_if_hidden()
            self.cache_preset_footer.pb.setValue(0)
            self.cache_preset_footer.set_status(f"正在迁移 0/{len(selected_items)}...")

        self._start_toolbox_worker("缓存批量迁移", _worker, before_start=_prepare)

    def _cancel_cache_batch_migration(self):
        self.stop_event.set()
        self.btn_cancel_cache_batch.setEnabled(False)
        self.cache_preset_footer.set_status("正在安全停止，已完成进度会保留...")

    def _finish_cache_batch_migration(self, results, message):
        results = list(results or [])
        by_source = {
            _normalize_safety_path(item.get("source", "")): item
            for item in results
            if isinstance(item, dict) and item.get("source")
        }
        for row in range(self.tbl_cache_presets.rowCount()):
            check_item = self.tbl_cache_presets.item(row, 0)
            data = check_item.data(Qt.ItemDataRole.UserRole) if check_item else None
            if not isinstance(data, dict):
                continue
            result = by_source.get(_normalize_safety_path(data.get("path", "")))
            if not result:
                continue

            row_data = dict(data)
            target = result.get("target") or row_data.get("target_path", "")
            row_data["target_path"] = target
            status = result.get("status")
            if status == "success":
                row_data["status"] = "已是链接"
                check_item.setCheckState(Qt.CheckState.Unchecked)
                check_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
                status_text = "已迁移"
            elif status == "cancelled":
                status_text = "已暂停（可继续）"
            else:
                status_text = "失败（可重试）"
            check_item.setData(Qt.ItemDataRole.UserRole, row_data)
            self.tbl_cache_presets.item(row, 4).setText(status_text)
            self.tbl_cache_presets.item(row, 6).setText(display_path(target))
            self.tbl_cache_presets.item(row, 6).setToolTip(display_path(target))

        self._set_cache_batch_controls_enabled(True)
        self.btn_cancel_cache_batch.hide()
        self.btn_cancel_cache_batch.setEnabled(True)
        has_checked_item = any(
            is_row_checked(self.tbl_cache_presets, row)
            for row in range(self.tbl_cache_presets.rowCount())
        )
        self.btn_select_cache_presets.setText("取消全选" if has_checked_item else "全选")
        self.btn_select_cache_presets.setIcon(FIF.CLOSE if has_checked_item else FIF.ACCEPT)
        paused = "已暂停" in str(message)
        if not paused:
            self.cache_preset_footer.pb.setValue(100)
        self.cache_preset_footer.set_status(message, None if paused else 100)
        self._refresh_history()

        success_count = sum(1 for item in results if item.get("status") == "success")
        failed_count = sum(1 for item in results if item.get("status") == "failed")
        if results and not paused and failed_count == 0:
            InfoBar.success("批量迁移完成", message, parent=self.main_win)
        elif success_count or failed_count or paused:
            InfoBar.warning("批量迁移结果", message, parent=self.main_win)
        else:
            InfoBar.error("批量迁移失败", message, parent=self.main_win)

    def _selected_cache_preset(self):
        row = self.tbl_cache_presets.currentRow()
        if row < 0:
            return None
        item = self.tbl_cache_presets.item(row, 0)
        data = item.data(Qt.ItemDataRole.UserRole) if item else None
        return data if isinstance(data, dict) else None

    def _use_selected_cache_preset(self):
        data = self._selected_cache_preset()
        if not data:
            InfoBar.warning("提示", "请先选择一个缓存候选项", parent=self.main_win)
            return
        path = data.get("path", "")
        if not path or not os.path.exists(path):
            InfoBar.warning("无法填入", "该缓存路径不存在", parent=self.main_win)
            return
        self.edit_link_source.setText(path)
        mirrored_target = build_mirrored_cache_target_path(
            path,
            self.edit_cache_batch_dest.text().strip(),
        )
        if mirrored_target:
            self.edit_link_dest.setText(os.path.dirname(mirrored_target))
        self.seg_link_source.setCurrentItem("manual")
        self._show_softlink_tool()
        self.footer.set_status(f"已填入缓存目录：{display_path(path)}")
        InfoBar.success("已填入", f"已载入缓存目录：{display_path(path)}", parent=self.main_win)

    def _open_selected_cache_preset(self):
        data = self._selected_cache_preset()
        if not data:
            InfoBar.warning("提示", "请先选择一个缓存候选项", parent=self.main_win)
            return
        path = data.get("path", "")
        if not path:
            InfoBar.warning("提示", "选中项没有路径", parent=self.main_win)
            return
        open_explorer(path)

    def _choose_link_source_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "选择需要迁移的目录")
        if folder:
            self.edit_link_source.setText(folder)

    def _choose_link_source_file(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "选择需要迁移的文件")
        if file_path:
            self.edit_link_source.setText(file_path)

    def _choose_link_dest_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "选择迁移后的存放目录")
        if folder:
            self.edit_link_dest.setText(folder)

    def _selected_link_mode(self):
        return "junction" if self.cb_link_mode.currentIndex() == 0 else "symlink"

    def _reset_link_analysis(self):
        self._analysis_plan = None
        self.lbl_analysis_kind.setText("-")
        self.lbl_analysis_size.setText("-")
        self.lbl_analysis_target.setText("-")
        self.lbl_analysis_free.setText("-")
        self.lbl_analysis_permission.setText("-")
        self.lbl_analysis_status.setText("分析状态：未开始")
        self.lbl_analysis_warnings.setText("风险提示：-")

    def _update_link_preview(self):
        target = build_space_saving_target_path(self.edit_link_source.text(), self.edit_link_dest.text())
        mode_text = "目录联接" if self._selected_link_mode() == "junction" else "符号链接"
        if target:
            self.lbl_link_preview.setText(f"目标预览：{display_path(target)}\n创建方式：{mode_text}")
        else:
            self.lbl_link_preview.setText(f"目标预览：-\n创建方式：{mode_text}")
        self._reset_link_analysis()

    def _append_tool_log(self, text):
        self.footer.show_log_if_hidden()
        append_capped_log(self.footer.log, text, LOG_MAX_LINES)

    def _on_progress_update(self, value, status):
        self.footer.pb.setValue(value)
        if status:
            self.footer.set_status(status, value)

    def _finish_link_task(self, ok, message):
        self._analysis_running = False
        self._analysis_plan = None
        self.btn_analyze_link.setEnabled(True)
        self.btn_run_link.setEnabled(True)
        self.btn_recommend.setEnabled(True)
        self.btn_cancel_link.hide()
        self.footer.pb.setValue(100 if ok else 0)
        self.footer.set_status(message, 100 if ok else None)
        if ok:
            self._refresh_history()
            InfoBar.success("处理完成", message, parent=self.main_win)
        else:
            InfoBar.error("处理失败", message, parent=self.main_win)

    def _start_link_analysis(self):
        source = self.edit_link_source.text().strip()
        dest = self.edit_link_dest.text().strip()
        mode = self._selected_link_mode()
        if not source or not dest:
            InfoBar.warning("提示", "请先填写源路径和目标目录", parent=self.main_win)
            return

        stop = self.stop_event
        progress = self.progressUpdate.emit

        def _worker():
            try:
                progress(25, "正在分析源路径...")
                ok, message, plan = analyze_space_saving_plan(source, dest, mode, stop_event=stop)
                progress(100 if ok else 0, "分析完成" if ok else message)
                self.analysisDone.emit(ok, message, plan)
            except Exception as e:
                self.analysisDone.emit(False, f"分析失败：{format_exception_text(e)}", {})

        def _prepare():
            self._analysis_running = True
            self._analysis_plan = None
            self.btn_analyze_link.setEnabled(False)
            self.btn_run_link.setEnabled(False)
            self.btn_recommend.setEnabled(False)
            self.btn_cancel_link.show()
            self.lbl_analysis_status.setText("分析状态：正在分析，请稍候...")
            self.lbl_analysis_warnings.setText("风险提示：正在收集...")
            self.footer.pb.setValue(15)
            self.footer.set_status("正在执行迁移前分析...")

        self._start_toolbox_worker("迁移分析", _worker, before_start=_prepare)

    def _finish_link_analysis(self, ok, message, plan):
        self._analysis_running = False
        self.btn_analyze_link.setEnabled(True)
        self.btn_run_link.setEnabled(True)
        self.btn_recommend.setEnabled(True)
        self.btn_cancel_link.hide()

        plan = plan or {}
        self._analysis_plan = plan if ok else None
        self.lbl_analysis_kind.setText(str(plan.get("source_kind") or "-"))
        self.lbl_analysis_size.setText(str(plan.get("source_size_text") or "-"))
        target_path = plan.get("target_path") or ""
        self.lbl_analysis_target.setText(display_path(target_path) if target_path else "-")
        self.lbl_analysis_free.setText(str(plan.get("target_free_text") or "-"))
        self.lbl_analysis_permission.setText(str(plan.get("permission_text") or "-"))

        warnings = [str(x).strip() for x in (plan.get("warnings") or []) if str(x).strip()]
        self.lbl_analysis_status.setText(f"分析状态：{message}")
        self.lbl_analysis_warnings.setText(
            "风险提示：" + ("；".join(warnings) if warnings else "未发现明显风险")
        )
        self.footer.pb.setValue(100 if ok else 0)
        self.footer.set_status(message, 100 if ok else None)
        if ok:
            InfoBar.success("分析完成", message, parent=self.main_win)
        else:
            InfoBar.warning("分析结果", message, parent=self.main_win)

    def _start_recommend_scan(self):
        roots = self.recommend_drive_sel.selected_drives()
        if not roots:
            InfoBar.warning("提示", "请先选择需要分析的磁盘", parent=self.main_win)
            return

        stop = self.stop_event

        def _worker():
            try:
                items, message = recommend_link_targets(
                    roots,
                    log_fn=self.toolLog.emit,
                    stop_event=stop,
                )
                self.recommendDone.emit(items, message)
            except Exception as e:
                self.recommendDone.emit([], f"推荐扫描失败：{format_exception_text(e)}")

        def _prepare():
            self.btn_run_link.setEnabled(False)
            self.btn_recommend.setText("停止扫描")
            self.btn_recommend.setIcon(FIF.CANCEL)
            self.btn_recommend.clicked.disconnect()
            self.btn_recommend.clicked.connect(self._cancel_recommend_scan)
            self.tbl_recommend.setRowCount(0)
            self.lbl_recommend_hint.setText("推荐结果：正在按所选磁盘分析，请稍候...")
            self.footer.set_status("正在分析推荐目录...")
            self.footer.pb.setValue(20)

        self._start_toolbox_worker("迁移推荐扫描", _worker, before_start=_prepare)

    def _cancel_recommend_scan(self):
        self.stop_event.set()
        self.lbl_recommend_hint.setText("推荐结果：正在取消...")
        self.footer.set_status("正在取消推荐扫描...")

    def _reset_recommend_button(self):
        self.btn_recommend.setText("扫描推荐项")
        self.btn_recommend.setIcon(FIF.SEARCH)
        self.btn_recommend.clicked.disconnect()
        self.btn_recommend.clicked.connect(self._start_recommend_scan)

    def _finish_recommend_scan(self, items, message):
        self._reset_recommend_button()
        self.btn_run_link.setEnabled(True)
        items = items or []
        self.tbl_recommend.setRowCount(len(items))
        for row, item in enumerate(items):
            name_item = QTableWidgetItem(item["name"])
            name_item.setData(Qt.ItemDataRole.UserRole, item)
            self.tbl_recommend.setItem(row, 0, name_item)
            self.tbl_recommend.setItem(row, 1, QTableWidgetItem(human_size(item["size"])))
            self.tbl_recommend.setItem(row, 2, QTableWidgetItem(display_path(item["path"])))
            self.tbl_recommend.setItem(row, 3, QTableWidgetItem(item["reason"]))
        self.lbl_recommend_hint.setText(f"推荐结果：{message}")
        is_cancelled = message.startswith("已取消")
        if items:
            self.tbl_recommend.selectRow(0)
            self.footer.pb.setValue(100)
            self.footer.set_status(message, 100)
            if is_cancelled:
                InfoBar.warning("推荐已取消", message, parent=self.main_win)
            else:
                InfoBar.success("推荐完成", message, parent=self.main_win)
        else:
            self.footer.pb.setValue(0)
            self.footer.set_status(message)
            InfoBar.warning("推荐结果", message, parent=self.main_win)

    def _use_selected_recommendation(self):
        row = self.tbl_recommend.currentRow()
        if row < 0:
            InfoBar.warning("提示", "请先选择一个推荐项", parent=self.main_win)
            return
        item = self.tbl_recommend.item(row, 0)
        data = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not isinstance(data, dict):
            return
        self.edit_link_source.setText(data.get("path", ""))
        self.seg_link_source.setCurrentItem("manual")
        self._update_link_preview()
        self.footer.set_status(f"已载入推荐项：{data.get('name', '')}")
        InfoBar.success("已填入", f"已载入推荐目录：{display_path(data.get('path', ''))}", parent=self.main_win)

    def _start_link_task(self):
        source = self.edit_link_source.text().strip()
        dest = self.edit_link_dest.text().strip()
        mode = self._selected_link_mode()
        if not source or not dest:
            InfoBar.warning("提示", "请先填写源路径和目标目录", parent=self.main_win)
            return

        analysis_plan = self._analysis_plan
        stop = self.stop_event
        progress = self.progressUpdate.emit

        def _worker():
            try:
                ok, message, target_path = create_space_saving_link(
                    source,
                    dest,
                    mode,
                    log_fn=self.toolLog.emit,
                    stop_event=stop,
                    progress_fn=progress,
                    analysis_plan=analysis_plan,
                )
                final_message = message if not target_path else f"{message}：{display_path(target_path)}"
                self.toolDone.emit(ok, final_message)
            except Exception as e:
                self.toolDone.emit(False, f"迁移失败：{format_exception_text(e)}")

        def _prepare():
            self.btn_analyze_link.setEnabled(False)
            self.btn_run_link.setEnabled(False)
            self.btn_recommend.setEnabled(False)
            self.btn_cancel_link.show()
            self.footer.log.clear()
            if self.footer._auto_hide_log:
                self.footer.log.hide()
            self.footer.pb.setValue(5)
            self.footer.set_status("正在准备...")

        self._start_toolbox_worker("文件迁移", _worker, before_start=_prepare)

    def _cancel_link_task(self):
        self.stop_event.set()
        self.btn_cancel_link.hide()
        self.footer.set_status("正在停止当前任务...")

    # ── P2-1: 迁移历史方法 ──

    def _setup_history_columns(self):
        header = self.tbl_history.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)

    def _refresh_history(self):
        history = load_link_history()
        has_data = bool(history)
        self.tbl_history.setVisible(has_data)
        self.lbl_history_empty.setVisible(not has_data)
        self.btn_undo_link.setEnabled(has_data)
        self.btn_refresh_history.setEnabled(True)
        if not has_data:
            self.tbl_history.setRowCount(0)
            return
        self.tbl_history.setRowCount(len(history))
        for row, item in enumerate(reversed(history)):
            r = len(history) - 1 - row
            time_item = QTableWidgetItem(item.get("time", ""))
            time_item.setData(Qt.ItemDataRole.UserRole, item)
            self.tbl_history.setItem(r, 0, time_item)
            self.tbl_history.setItem(r, 1, QTableWidgetItem(display_path(item.get("source", ""))))
            self.tbl_history.setItem(r, 2, QTableWidgetItem(display_path(item.get("target", ""))))
            mode_text = "目录联接" if item.get("mode") == "junction" else "符号链接"
            self.tbl_history.setItem(r, 3, QTableWidgetItem(mode_text))
        self.tbl_history.selectRow(self.tbl_history.rowCount() - 1)

    def _start_undo_link(self):
        row = self.tbl_history.currentRow()
        if row < 0:
            InfoBar.warning("提示", "请先选择一条历史记录", parent=self.main_win)
            return
        item_widget = self.tbl_history.item(row, 0)
        data = item_widget.data(Qt.ItemDataRole.UserRole) if item_widget else None
        if not isinstance(data, dict):
            InfoBar.warning("提示", "无法读取选中的记录", parent=self.main_win)
            return

        source = data.get("source", "")
        target = data.get("target", "")
        mode = data.get("mode", "junction")
        if not source or not target:
            InfoBar.warning("提示", "历史记录数据不完整", parent=self.main_win)
            return

        stop = self.stop_event

        def _worker():
            try:
                ok, message = undo_link_entry(
                    source,
                    target,
                    mode,
                    log_fn=self.toolLog.emit,
                    stop_event=stop,
                )
                self.undoDone.emit(ok, message)
            except Exception as e:
                self.undoDone.emit(False, f"撤销失败：{format_exception_text(e)}")

        def _remove_and_refresh():
            remove_link_history(source, target)

        def _prepare():
            self.btn_undo_link.setEnabled(False)
            self.btn_run_link.setEnabled(False)
            self.btn_recommend.setEnabled(False)
            self.footer.pb.setValue(30)
            self.footer.set_status(f"正在撤销: {display_path(source)}")
            self._pending_history_remove = _remove_and_refresh

        self._start_toolbox_worker("撤销迁移", _worker, before_start=_prepare)

    def _finish_undo_link(self, ok, message):
        self.btn_undo_link.setEnabled(True)
        self.btn_run_link.setEnabled(True)
        self.btn_recommend.setEnabled(True)
        self.footer.pb.setValue(100 if ok else 0)
        self.footer.set_status(message, 100 if ok else None)
        if ok:
            try:
                self._pending_history_remove()
            except Exception:
                pass
            self._refresh_history()
            InfoBar.success("撤销完成", message, parent=self.main_win)
        else:
            InfoBar.error("撤销失败", message, parent=self.main_win)

class SchedulePage(DeferredPageMixin, ScrollArea):
    tasksLoaded = Signal(object, object)

    def __init__(self, main_win, parent=None):
        super().__init__(parent)
        self.main_win = main_win
        self.uninstall_items = []
        self._init_deferred_stages("content", "heavy")
        self._task_loading = False
        self._refresh_requested = False
        self._load_heavy_after_content = False
        self.view = QWidget()
        self.setWidget(self.view)
        self.setWidgetResizable(True)
        self.setObjectName("schedulePage")
        self.enableTransparentBackground()

        self.root = QVBoxLayout(self.view)
        self.root.setContentsMargins(28, 12, 28, 20)
        self.root.setSpacing(10)
        self.root.addLayout(make_title_row(FIF.SYNC, "定时任务"))

        desc = CaptionLabel("创建 Windows 定时任务，按自定义天/周/小时/分钟间隔或登录时自动执行选定功能")
        desc.setWordWrap(True)
        desc.setTextColor(QColor(128, 128, 128))
        desc_row = QHBoxLayout()
        desc_row.addWidget(desc, 1)
        self.btn_auto_policy = make_settings_button(FIF.SETTING, auto_policy_button_text(), self._open_auto_policy)
        desc_row.addWidget(self.btn_auto_policy)
        self.root.addLayout(desc_row)
        self.content_holder = QWidget(self.view)
        self.content_layout = QVBoxLayout(self.content_holder)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(0)
        self.root.addWidget(self.content_holder, 1)

        self.name_input = None
        self.cb_schedule = None
        self.lbl_interval = None
        self.sp_schedule_interval = None
        self.lbl_interval_unit = None
        self.lbl_time = None
        self.time_input = None
        self.lbl_weekday = None
        self.cb_weekday = None
        self.chk_permanent = None
        self.chk_feat_clean = None
        self.chk_feat_empty_dirs = None
        self.chk_feat_shortcuts = None
        self.chk_feat_registry = None
        self.chk_feat_uninstall_std = None
        self.uninstall_cfg_widget = None
        self.uninstall_cfg_placeholder = None
        self.lbl_uninstall_summary = None
        self.btn_pick_uninstall = None
        self.chk_uninstall_silent = None
        self.sp_uninstall_timeout = None
        self.tbl = None
        self.log = None
        self.loading = CaptionLabel("正在准备定时任务内容...")
        self.loading.setTextColor(QColor(128, 128, 128))
        self.loading.setWordWrap(True)
        self.content_layout.addWidget(self.loading)
        self.tasksLoaded.connect(self._apply_task_list)

    def _ensure_content(self, immediate=False, skip_heavy=False):
        if self._stage_ready("content"):
            if not skip_heavy:
                self._ensure_heavy_content(immediate=immediate)
            return
        if not skip_heavy:
            self._load_heavy_after_content = True
        if not self._ensure_stage("content", immediate=immediate, delay=0, on_ready=self._finish_content_init):
            return
        if not skip_heavy:
            self._ensure_heavy_content(immediate=immediate)

    def _finish_content_init(self):

        form = CardWidget(self.view)
        form_layout = QVBoxLayout(form)
        form_layout.setContentsMargins(16, 16, 16, 16)
        form_layout.setSpacing(10)

        row1 = QHBoxLayout()
        row1.setSpacing(10)
        row1.addWidget(StrongBodyLabel("任务名称:"))
        self.name_input = LineEdit()
        self.name_input.setPlaceholderText("例如：每日自动清理")
        self.name_input.setText("每日自动清理")
        row1.addWidget(self.name_input, 1)
        row1.addWidget(StrongBodyLabel("触发方式:"))
        self.cb_schedule = ComboBox()
        self.cb_schedule.addItems(["每天", "每周", "每小时", "每分钟", "登录时"])
        self.cb_schedule.currentIndexChanged.connect(self._sync_trigger_widgets)
        row1.addWidget(self.cb_schedule)
        form_layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(10)
        self.lbl_interval = StrongBodyLabel("间隔:")
        row2.addWidget(self.lbl_interval)
        self.sp_schedule_interval = SpinBox()
        self.sp_schedule_interval.setRange(1, 999)
        self.sp_schedule_interval.setValue(1)
        self.sp_schedule_interval.setFixedWidth(150)
        row2.addWidget(self.sp_schedule_interval)
        self.lbl_interval_unit = CaptionLabel("天")
        self.lbl_interval_unit.setTextColor(QColor(128, 128, 128))
        row2.addWidget(self.lbl_interval_unit)
        self.lbl_time = StrongBodyLabel("执行时间:")
        self.lbl_time.setToolTip("每天/每周：在该时间执行；每小时/每分钟：从该时间开始按设定间隔循环执行")
        row2.addWidget(self.lbl_time)
        self.time_input = LineEdit()
        self.time_input.setPlaceholderText("HH:MM")
        self.time_input.setText("03:00")
        self.time_input.setFixedWidth(120)
        row2.addWidget(self.time_input)
        self.lbl_weekday = StrongBodyLabel("星期:")
        row2.addWidget(self.lbl_weekday)
        self.cb_weekday = ComboBox()
        self.cb_weekday.addItems(["周一", "周二", "周三", "周四", "周五", "周六", "周日"])
        self.cb_weekday.setFixedWidth(110)
        row2.addWidget(self.cb_weekday)
        self.chk_permanent = CheckBox("强力模式：永久删除")
        self.chk_permanent.setChecked(True)
        row2.addWidget(self.chk_permanent)
        row2.addStretch()
        form_layout.addLayout(row2)

        row_feat = QHBoxLayout()
        row_feat.setSpacing(10)
        row_feat.addWidget(StrongBodyLabel("执行功能:"))
        self.chk_feat_clean = CheckBox("常规清理")
        self.chk_feat_clean.setChecked(True)
        self.chk_feat_clean.setToolTip("执行当前已勾选的常规清理规则")
        row_feat.addWidget(self.chk_feat_clean)
        self.chk_feat_empty_dirs = CheckBox("空文件夹清理")
        self.chk_feat_empty_dirs.setToolTip("扫描所有磁盘并删除空文件夹")
        row_feat.addWidget(self.chk_feat_empty_dirs)
        self.chk_feat_shortcuts = CheckBox("无效快捷方式清理")
        self.chk_feat_shortcuts.setToolTip("扫描所有磁盘并删除指向缺失目标的快捷方式")
        row_feat.addWidget(self.chk_feat_shortcuts)
        self.chk_feat_registry = CheckBox("卸载注册表检查")
        self.chk_feat_registry.setToolTip("仅报告安装目录已丢失的疑似卸载项，不会自动删除注册表")
        row_feat.addWidget(self.chk_feat_registry)
        self.chk_feat_uninstall_std = CheckBox("应用标准卸载")
        self.chk_feat_uninstall_std.setToolTip("按任务预设的应用列表执行标准卸载，系统/高危组件会自动跳过")
        self.chk_feat_uninstall_std.toggled.connect(self._sync_uninstall_widgets)
        row_feat.addWidget(self.chk_feat_uninstall_std)
        row_feat.addStretch()
        form_layout.addLayout(row_feat)

        self.uninstall_cfg_placeholder = QWidget()
        self.uninstall_cfg_placeholder.setVisible(False)
        form_layout.addWidget(self.uninstall_cfg_placeholder)

        row3 = QHBoxLayout()
        row3.setSpacing(8)
        btn_create = PrimaryPushButton(FIF.ADD, "创建/覆盖任务")
        btn_create.clicked.connect(self._create_task)
        row3.addWidget(btn_create)
        btn_refresh = PushButton(FIF.SYNC, "刷新列表")
        btn_refresh.clicked.connect(self.refresh_tasks)
        row3.addWidget(btn_refresh)
        btn_run = PushButton(FIF.ACCEPT, "立即执行")
        btn_run.clicked.connect(self._run_selected_task)
        row3.addWidget(btn_run)
        btn_delete = PushButton(FIF.DELETE, "删除选中")
        btn_delete.clicked.connect(self._delete_selected_task)
        row3.addWidget(btn_delete)
        btn_open_logs = PushButton(FIF.FOLDER, "打开日志目录")
        btn_open_logs.clicked.connect(self._open_log_dir)
        row3.addWidget(btn_open_logs)
        row3.addStretch()
        form_layout.addLayout(row3)
        self.content_layout.addWidget(form)

        self._sync_trigger_widgets()
        self._sync_uninstall_widgets()
        if self._load_heavy_after_content:
            self._load_heavy_after_content = False
            self._ensure_heavy_content(immediate=False)

    def prepare_lightweight(self):
        self._ensure_content(immediate=True, skip_heavy=True)

    def _ensure_heavy_content(self, immediate=False):
        if self._stage_ready("heavy"):
            return
        if not self._ensure_stage("heavy", immediate=immediate, delay=30, on_ready=self._finish_heavy_content_init):
            return

    def _finish_heavy_content_init(self):
        self.loading.hide()

        self.tbl = TableWidget()
        self.tbl.setColumnCount(6)
        self.tbl.setHorizontalHeaderLabels(["任务名称", "触发方式", "下次运行", "上次运行", "状态", "结果"])
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setColumnWidth(0, 220)
        self.tbl.setColumnWidth(1, 180)
        self.tbl.setColumnWidth(2, 150)
        self.tbl.setColumnWidth(3, 150)
        self.tbl.setColumnWidth(4, 90)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        style_table(self.tbl)
        self.content_layout.addWidget(self.tbl, 1)

        self.log = TextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(120)
        self.log.setFont(QFont("Consolas", 9))
        self.log.setPlaceholderText("日志...")
        self.content_layout.addWidget(self.log)
        QTimer.singleShot(0, self.refresh_tasks)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_auto_policy_button()
        self._ensure_content(immediate=False)

    def _refresh_auto_policy_button(self):
        self.btn_auto_policy.setText(_runtime_tr(self, auto_policy_button_text()))

    def _open_auto_policy(self):
        open_tool(self.main_win, sys.modules[__name__], [4])
        self._refresh_auto_policy_button()

    def _append_log(self, text):
        if self.log is None:
            return
        line = f"[{time.strftime('%H:%M:%S')}] {text}"
        append_session_log_line(line)
        append_capped_log(self.log, line)

    def _sync_trigger_widgets(self):
        self._ensure_content()
        idx = self.cb_schedule.currentIndex()
        is_weekly = idx == 1
        is_hourly = idx == 2
        is_minute = idx == 3
        is_logon = idx == 4
        interval_ranges = {
            0: (1, 365, "天"),
            1: (1, 52, "周"),
            2: (1, 23, "小时"),
            3: (1, 1439, "分钟"),
        }
        min_v, max_v, unit = interval_ranges.get(idx, (1, 1, ""))
        self.sp_schedule_interval.setRange(min_v, max_v)
        if self.sp_schedule_interval.value() < min_v or self.sp_schedule_interval.value() > max_v:
            self.sp_schedule_interval.setValue(min_v)
        self.lbl_interval.setVisible(not is_logon)
        self.sp_schedule_interval.setVisible(not is_logon)
        self.lbl_interval_unit.setVisible(not is_logon)
        self.lbl_interval_unit.setText(unit)
        self.lbl_time.setText("起始时间:")
        self.lbl_time.setVisible(not is_logon)
        self.time_input.setVisible(not is_logon)
        self.lbl_weekday.setVisible(is_weekly)
        self.cb_weekday.setVisible(is_weekly)

    def _sync_uninstall_widgets(self):
        self._ensure_content()
        enabled = self.chk_feat_uninstall_std.isChecked()
        if enabled and self.uninstall_cfg_widget is None:
            self._ensure_uninstall_cfg_widget()
        if self.uninstall_cfg_widget is None:
            return
        self.uninstall_cfg_widget.setVisible(enabled)
        self.btn_pick_uninstall.setEnabled(enabled)
        self.chk_uninstall_silent.setEnabled(enabled)
        self.sp_uninstall_timeout.setEnabled(enabled)
        if not enabled:
            self.lbl_uninstall_summary.setText("未启用应用标准卸载")
        elif self.uninstall_items:
            self.lbl_uninstall_summary.setText(f"已选择 {len(self.uninstall_items)} 个应用")
        else:
            self.lbl_uninstall_summary.setText("尚未选择待卸载应用")

    def _ensure_uninstall_cfg_widget(self):
        if self.uninstall_cfg_widget is not None:
            return
        self.uninstall_cfg_widget = QWidget()
        row_uninstall = QHBoxLayout(self.uninstall_cfg_widget)
        row_uninstall.setContentsMargins(0, 0, 0, 0)
        row_uninstall.setSpacing(8)
        row_uninstall.addWidget(StrongBodyLabel("卸载预设:"))
        self.lbl_uninstall_summary = CaptionLabel("未配置应用卸载任务")
        self.lbl_uninstall_summary.setTextColor(QColor(128, 128, 128))
        row_uninstall.addWidget(self.lbl_uninstall_summary)
        self.btn_pick_uninstall = PushButton(FIF.APPLICATION, "选择应用")
        self.btn_pick_uninstall.clicked.connect(self._pick_uninstall_items)
        row_uninstall.addWidget(self.btn_pick_uninstall)
        row_uninstall.addSpacing(12)
        self.chk_uninstall_silent = CheckBox("优先静默卸载")
        row_uninstall.addWidget(self.chk_uninstall_silent)
        timeout_label = CaptionLabel("超时")
        timeout_label.setTextColor(QColor(128, 128, 128))
        row_uninstall.addWidget(timeout_label)
        self.sp_uninstall_timeout = SpinBox()
        self.sp_uninstall_timeout.setRange(1, 120)
        self.sp_uninstall_timeout.setValue(20)
        self.sp_uninstall_timeout.setFixedWidth(150)
        row_uninstall.addWidget(self.sp_uninstall_timeout)
        row_uninstall.addWidget(CaptionLabel("分钟"))
        row_uninstall.addStretch(1)

        parent_layout = self.uninstall_cfg_placeholder.parentWidget().layout() if self.uninstall_cfg_placeholder and self.uninstall_cfg_placeholder.parentWidget() else None
        if parent_layout is not None:
            idx = parent_layout.indexOf(self.uninstall_cfg_placeholder)
            if idx >= 0:
                parent_layout.insertWidget(idx, self.uninstall_cfg_widget)
            else:
                parent_layout.addWidget(self.uninstall_cfg_widget)
        self.uninstall_cfg_widget.setVisible(False)
        if self.uninstall_cfg_placeholder is not None:
            self.uninstall_cfg_placeholder.hide()

    def _pick_uninstall_items(self):
        self._ensure_content()
        selected_regs = [str(item.get("reg", "")).strip() for item in self.uninstall_items if isinstance(item, dict)]
        dialog = ScheduledUninstallDialog(selected_regs, self.main_win)
        if not dialog.exec():
            return
        self.uninstall_items = dialog.selected_items()
        self._sync_uninstall_widgets()
        self._append_log(f"已选择 {len(self.uninstall_items)} 个应用用于定时标准卸载")

    def _selected_task_name(self):
        self._ensure_heavy_content(immediate=True)
        row = self.tbl.currentRow()
        if row < 0:
            return ""
        item = self.tbl.item(row, 0)
        if not item:
            return ""
        full_name = item.data(Qt.ItemDataRole.UserRole)
        return str(full_name or item.text()).strip()

    def refresh_tasks(self):
        self._ensure_heavy_content(immediate=True)
        if self._task_loading:
            self._refresh_requested = True
            return
        self._task_loading = True
        self._refresh_requested = False
        self._append_log("正在刷新定时任务列表...")
        threading.Thread(target=self._refresh_tasks_worker, daemon=True).start()

    def _refresh_tasks_worker(self):
        items = []
        err = None
        try:
            items = list_scheduled_app_tasks()
        except Exception as e:
            err = str(e)
        self.tasksLoaded.emit(items, err)

    def _apply_task_list(self, items, err):
        if self.tbl is None:
            self._task_loading = False
            return
        if err:
            self._append_log(f"刷新定时任务失败: {err}")
            InfoBar.error("刷新失败", err, parent=self.main_win)
            self._task_loading = False
            return

        self.tbl.setRowCount(len(items))
        for row, item in enumerate(items):
            full_name = str(item.get("Name", "")).strip()
            display_name = full_name[len(APP_SCHEDULED_TASK_PREFIX):] if full_name.startswith(APP_SCHEDULED_TASK_PREFIX) else full_name
            name_item = QTableWidgetItem(display_name)
            name_item.setData(Qt.ItemDataRole.UserRole, full_name)
            trigger_text = format_scheduled_trigger_text(item.get("Triggers", []))
            state_text = str(item.get("State", "")).strip() or "未知"
            last_result = item.get("LastTaskResult", "0")
            result_text = self.main_win.tr_text(format_scheduled_task_result(last_result))
            last_run_text = str(item.get("LastRunTime", "")).strip()
            if scheduled_task_has_not_run(last_result):
                last_run_text = self.main_win.tr_text("从未运行")
            self.tbl.setItem(row, 0, name_item)
            self.tbl.setItem(row, 1, QTableWidgetItem(trigger_text))
            self.tbl.setItem(row, 2, QTableWidgetItem(str(item.get("NextRunTime", "")).strip()))
            self.tbl.setItem(row, 3, QTableWidgetItem(last_run_text))
            self.tbl.setItem(row, 4, QTableWidgetItem(state_text))
            self.tbl.setItem(row, 5, QTableWidgetItem(result_text))

        self._append_log(f"已加载 {len(items)} 个定时任务")
        self._task_loading = False
        if self._refresh_requested:
            self._refresh_requested = False
            QTimer.singleShot(0, self.refresh_tasks)

    def _create_task(self):
        self._ensure_content(immediate=True)
        raw_name = self.name_input.text().strip() or "自动常规清理"
        schedule_index = self.cb_schedule.currentIndex()
        schedule_type = {0: "daily", 1: "weekly", 2: "hourly", 3: "minute", 4: "logon"}.get(schedule_index, "daily")
        time_text = self.time_input.text().strip()
        weekday_label = self.cb_weekday.currentText().strip()
        schedule_interval = self.sp_schedule_interval.value()
        features = set()
        if self.chk_feat_clean.isChecked():
            features.add("clean")
        if self.chk_feat_empty_dirs.isChecked():
            features.add("empty_dirs")
        if self.chk_feat_shortcuts.isChecked():
            features.add("shortcuts")
        if self.chk_feat_registry.isChecked():
            features.add("registry_cleanup")
        if self.chk_feat_uninstall_std.isChecked():
            features.add("uninstall_std")
        if not features:
            InfoBar.warning("提示", "请至少选择一个执行功能", parent=self.main_win)
            return
        if "uninstall_std" in features and not self.uninstall_items:
            InfoBar.warning("提示", "已启用应用标准卸载，请先选择至少一个应用", parent=self.main_win)
            return
        ok, msg, full_name = create_scheduled_clean_task(
            raw_name,
            schedule_type,
            time_text=time_text,
            weekday_label=weekday_label,
            permanent_delete=self.chk_permanent.isChecked(),
            features=features,
            schedule_interval=schedule_interval,
        )
        if ok:
            preset = {
                "features": sorted(features),
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            if "uninstall_std" in features:
                preset["uninstall_std"] = {
                    "items": list(self.uninstall_items),
                    "prefer_silent": self.chk_uninstall_silent.isChecked(),
                    "timeout_sec": self.sp_uninstall_timeout.value() * 60
                }
            else:
                preset["uninstall_std"] = {"items": []}
            set_scheduled_task_preset(full_name, preset, self.main_win.config_dir)
            self._append_log(f"{full_name} 创建成功")
            InfoBar.success("创建成功", msg, parent=self.main_win)
            self.refresh_tasks()
        else:
            self._append_log(f"{full_name} 创建失败: {msg}")
            InfoBar.error("创建失败", msg, parent=self.main_win)

    def _delete_selected_task(self):
        self._ensure_heavy_content(immediate=True)
        task_name = self._selected_task_name()
        if not task_name:
            InfoBar.warning("提示", "请先选择一个定时任务", parent=self.main_win)
            return
        if not MessageBox("确认", f"确定删除该定时任务？\n{task_name}", self.main_win).exec():
            return
        ok, msg = delete_scheduled_app_task(task_name)
        if ok:
            delete_scheduled_task_preset(task_name, self.main_win.config_dir)
            self._append_log(f"{task_name} 已删除")
            InfoBar.success("删除成功", msg, parent=self.main_win)
            self.refresh_tasks()
        else:
            self._append_log(f"{task_name} 删除失败: {msg}")
            InfoBar.error("删除失败", msg, parent=self.main_win)

    def _run_selected_task(self):
        self._ensure_heavy_content(immediate=True)
        task_name = self._selected_task_name()
        if not task_name:
            InfoBar.warning("提示", "请先选择一个定时任务", parent=self.main_win)
            return
        ok, msg = run_scheduled_app_task(task_name)
        if ok:
            self._append_log(f"{task_name} 已触发执行")
            InfoBar.success("已执行", msg, parent=self.main_win)
            self.refresh_tasks()
        else:
            self._append_log(f"{task_name} 执行失败: {msg}")
            InfoBar.error("执行失败", msg, parent=self.main_win)

    def _open_log_dir(self):
        target = scheduled_log_dir(self.main_win.config_dir)
        os.makedirs(target, exist_ok=True)
        open_explorer(target)

# ══════════════════════════════════════════════════════════
#  页面：全局设置 (SettingPage)
# ══════════════════════════════════════════════════════════
class SettingPage(ScrollArea):
    def __init__(self, main_win, parent=None):
        super().__init__(parent)
        self.main_win = main_win
        self.view = QWidget(); self.view.setObjectName("settingPageView"); self.setWidget(self.view); self.setWidgetResizable(True); self.setObjectName("settingPage"); self.enableTransparentBackground()
        self.viewport().setObjectName("settingPageViewport")
        self._apply_setting_style()

        v = QVBoxLayout(self.view); v.setContentsMargins(28, 12, 28, 24); v.setSpacing(10)
        v.addLayout(make_title_row(FIF.SETTING, "系统设置"))
        self.top_hint = CaptionLabel("管理主题、保存策略、配置目录和更新通道")
        self.top_hint.setObjectName("settingTopHint")
        v.addWidget(self.top_hint)

        self.switch_save = SwitchButton()
        self.switch_save.setOnText("开启"); self.switch_save.setOffText("关闭")
        self.switch_save.setChecked(self.main_win.global_settings.get("auto_save", True))
        self.switch_save.checkedChanged.connect(self._on_auto_save_changed)

        self.switch_preview = SwitchButton()
        self.switch_preview.setOnText("开启"); self.switch_preview.setOffText("关闭")
        self.switch_preview.setChecked(self.main_win.global_settings.get("preview_before_cleanup", False))
        self.switch_preview.checkedChanged.connect(self._on_preview_changed)

        self.switch_estimate = SwitchButton()
        self.switch_estimate.setOnText("开启")
        self.switch_estimate.setOffText("关闭")
        self.switch_estimate.setChecked(self.main_win.global_settings.get("estimate_on_startup", False))
        self.switch_estimate.checkedChanged.connect(self._on_estimate_changed)

        self.switch_protect_builtin = SwitchButton()
        self.switch_protect_builtin.setOnText("开启"); self.switch_protect_builtin.setOffText("关闭")
        self.switch_protect_builtin.setChecked(self.main_win.global_settings.get("protect_builtin_rules", True))
        self.switch_protect_builtin.checkedChanged.connect(self._on_protect_builtin_changed)

        self.switch_auto_start = SwitchButton()
        self.switch_auto_start.setOnText("开启"); self.switch_auto_start.setOffText("关闭")
        self.switch_auto_start.setChecked(self.main_win.global_settings.get("auto_start", False))
        self.switch_auto_start.checkedChanged.connect(self._on_auto_start_changed)

        self.switch_tray = SwitchButton()
        self.switch_tray.setOnText("开启"); self.switch_tray.setOffText("关闭")
        self.switch_tray.setChecked(self.main_win.global_settings.get("tray_enabled", False))
        self.switch_tray.checkedChanged.connect(self._on_tray_enabled_changed)

        self.switch_tray_start_hidden = SwitchButton()
        self.switch_tray_start_hidden.setOnText("开启"); self.switch_tray_start_hidden.setOffText("关闭")
        self.switch_tray_start_hidden.setChecked(self.main_win.global_settings.get("tray_start_hidden", False))
        self.switch_tray_start_hidden.checkedChanged.connect(self._on_tray_start_hidden_changed)

        self.cb_theme_mode = ComboBox()
        self.cb_theme_mode.addItems([
            THEME_MODE_LABELS["auto"],
            THEME_MODE_LABELS["light"],
            THEME_MODE_LABELS["dark"]
        ])
        saved_theme_mode = normalize_theme_mode(self.main_win.global_settings.get("theme_mode", "auto"))
        self.cb_theme_mode.setCurrentIndex({"auto": 0, "light": 1, "dark": 2}.get(saved_theme_mode, 0))
        self.cb_theme_mode.currentIndexChanged.connect(self._on_theme_mode_changed)
        self.cb_theme_mode.setFixedWidth(116)

        self.cb_language_mode = ComboBox()
        self.cb_language_mode.addItems([
            LANGUAGE_MODE_LABELS["auto"],
            LANGUAGE_MODE_LABELS["zh_cn"],
            LANGUAGE_MODE_LABELS["en_us"]
        ])
        saved_language_mode = normalize_language_mode(self.main_win.global_settings.get("language_mode", "auto"))
        self.cb_language_mode.setCurrentIndex({"auto": 0, "zh_cn": 1, "en_us": 2}.get(saved_language_mode, 0))
        self.cb_language_mode.currentIndexChanged.connect(self._on_language_mode_changed)
        self.cb_language_mode.setFixedWidth(130)

        self.cb_sidebar_style = ComboBox()
        self.cb_sidebar_style.addItems([SIDEBAR_STYLE_LABELS["horizontal"], SIDEBAR_STYLE_LABELS["vertical"]])
        saved_sidebar_style = self.main_win.global_settings.get("sidebar_style", "vertical")
        self.cb_sidebar_style.setCurrentIndex(0 if saved_sidebar_style == "horizontal" else 1)
        self.cb_sidebar_style.currentIndexChanged.connect(self._on_sidebar_style_changed)
        self.cb_sidebar_style.setFixedWidth(116)

        btn_cache = PushButton(FIF.SYNC, "刷新")
        btn_cache.clicked.connect(self._refresh_cache)
        self._style_action_control(btn_cache, 86)

        btn_migrate = PushButton(FIF.SYNC, "检测")
        btn_migrate.clicked.connect(self._detect_legacy_config)
        self._style_action_control(btn_migrate, 86)

        btn_reset = PushButton(FIF.UPDATE, "恢复")
        btn_reset.clicked.connect(self._reset_defaults)
        self._style_action_control(btn_reset, 86)

        btn_cfg_browse = PushButton(FIF.FOLDER, "更改")
        btn_cfg_browse.clicked.connect(self._choose_config_dir)
        self._style_action_control(btn_cfg_browse, 82)
        btn_cfg_reset = PushButton(FIF.UPDATE, "默认")
        btn_cfg_reset.clicked.connect(self._reset_config_dir)
        self._style_action_control(btn_cfg_reset, 82)

        self.cb_update_channel = ComboBox()
        self.cb_update_channel.addItems(["稳定版", "测试版"])
        saved_channel = self.main_win.global_settings.get("update_channel", "stable")
        self.cb_update_channel.setCurrentIndex(1 if saved_channel == "beta" else 0)
        self.cb_update_channel.currentIndexChanged.connect(self._on_update_channel_changed)
        self.cb_update_channel.setFixedWidth(116)

        btn_check_update = PushButton(FIF.SYNC, "检查")
        btn_check_update.clicked.connect(self._check_update_now)
        self._style_action_control(btn_check_update, 86)

        btn_export_logs = PushButton(FIF.SAVE, "导出")
        btn_export_logs.clicked.connect(self._export_logs)
        self._style_action_control(btn_export_logs, 86)

        self.lbl_config_dir = CaptionLabel("")
        self.lbl_config_dir.setObjectName("settingDetailLabel")
        self.lbl_config_dir.setWordWrap(True)

        self.lbl_latest_version = CaptionLabel("最新版本：获取中...")
        self.lbl_latest_version.setObjectName("settingDetailLabel")
        self.lbl_latest_version.setWordWrap(True)

        v.addSpacing(4)
        v.addWidget(self._make_section_label("基础设置"))
        v.addWidget(self._make_group_card([
            self._make_setting_row(
                FIF.SAVE,
                "退出时自动保存配置",
                "自动保存常规清理中的勾选状态、自定义规则以及拖拽后的排序结果",
                self.switch_save
            ),
            self._make_setting_row(
                FIF.SEARCH,
                "清理前预览",
                "默认关闭，直接按所选规则清理；开启后先生成文件清单供逐项确认。文件预览按钮始终可用。",
                self.switch_preview
            ),
            self._make_setting_row(
                FIF.UNIT, "启动后自动估算",
                "启动后在后台估算已勾选的常规清理项目，可随时停止。", self.switch_estimate
            ),
            self._make_setting_row(
                FIF.SETTING,
                "内置默认规则保护",
                "开启后内置规则无法删除；关闭后可删除，且删除状态会保留到下次启动",
                self.switch_protect_builtin
            ),
            self._make_setting_row(
                FIF.APPLICATION,
                "开机自启",
                "开启后，启动 Windows 时会自动启动本软件，无需手动打开软件",
                self.switch_auto_start
            ),
            self._make_setting_row(
                FIF.MINIMIZE,
                "托盘运行",
                "开启后，最小化或关闭窗口时会隐藏到系统托盘，可从托盘恢复或直接退出",
                self.switch_tray
            ),
            self._make_setting_row(
                FIF.SEND,
                "启动后隐藏到托盘",
                "开启后，软件启动完成后会自动隐藏到系统托盘，可配合托盘运行使用",
                self.switch_tray_start_hidden
            ),
            self._make_setting_row(
                FIF.BRUSH,
                "主题样式",
                "可切换为跟随系统、浅色或深色，修改后立即生效",
                self.cb_theme_mode
            ),
            self._make_setting_row(
                FIF.DOCUMENT,
                "语言",
                "跟随系统时会检测英文环境，并自动从云端获取语言包",
                self.cb_language_mode
            ),
            self._make_setting_row(
                FIF.ALIGNMENT,
                "侧边栏样式",
                "横向：图标在左文字在右；纵向：图标在上文字在下，修改后立即生效",
                self.cb_sidebar_style
            ),
            self._make_setting_row(
                FIF.SYNC,
                "刷新系统扫描缓存",
                "清空硬盘类型检测缓存更换或新增硬盘后，建议执行一次",
                btn_cache
            )
        ]))

        v.addSpacing(6)
        v.addWidget(self._make_section_label("配置"))
        v.addWidget(self._make_group_card([
            self._make_setting_row(
                FIF.DOCUMENT,
                "迁移旧版配置文件",
                "检测 LOCALAPPDATA 中的旧版配置，并按你的选择迁移到当前配置目录",
                btn_migrate
            ),
            self._make_setting_row(
                FIF.DELETE,
                "恢复默认配置",
                "恢复常规清理的默认勾选与顺序，同时清除自定义规则",
                btn_reset
            ),
            self._make_setting_row(
                FIF.FOLDER,
                "配置保存目录",
                "当前软件的规则、状态与全局设置都会保存在这里",
                self._make_action_box(btn_cfg_browse, btn_cfg_reset),
                self.lbl_config_dir
            )
        ]))

        v.addSpacing(6)
        v.addWidget(self._make_section_label("诊断"))
        v.addWidget(self._make_group_card([
            self._make_setting_row(
                FIF.SAVE,
                "导出当前日志",
                "导出本次运行的会话日志、各页面日志快照和后台异常记录，便于排查问题",
                btn_export_logs
            )
        ]))

        v.addSpacing(6)
        v.addWidget(self._make_section_label("更新"))
        v.addWidget(self._make_group_card([
            self._make_setting_row(
                FIF.UPDATE,
                "更新通道",
                "稳定版只接收正式版本；测试版会接收 alpha、beta、rc 等预发布版本",
                self.cb_update_channel
            ),
            self._make_setting_row(
                FIF.INFO,
                "检查更新",
                "",
                btn_check_update,
                self.lbl_latest_version
            )
        ]))

        self._refresh_config_dir_text()
        self._sync_tray_switches()
        v.addStretch()
        qconfig.themeChanged.connect(self._apply_setting_style)
        qconfig.themeChangedFinished.connect(self._apply_setting_style)

    def _apply_setting_style(self):
        self.viewport().setStyleSheet("background: transparent; border: none;")
        self.view.setStyleSheet("background: transparent;")

        text_color = QColor(210, 210, 210, 210) if isDarkTheme() else QColor(128, 128, 128)
        section_color = QColor(190, 190, 190, 220) if isDarkTheme() else QColor(128, 128, 128)
        divider_color = "rgba(255, 255, 255, 0.08)" if isDarkTheme() else "rgba(0, 0, 0, 0.07)"

        for label in self.view.findChildren(CaptionLabel):
            name = label.objectName()
            if name == "settingSectionLabel":
                label.setTextColor(section_color)
            elif name in {"settingTopHint", "settingDescLabel", "settingDetailLabel"}:
                label.setTextColor(text_color)

        for divider in self.view.findChildren(QWidget, "settingDivider"):
            divider.setStyleSheet(f"background: {divider_color};")

    def _style_action_control(self, widget, width=None):
        widget.setFixedHeight(32)
        if width is not None:
            widget.setMinimumWidth(width)

    def _tr(self, text):
        return self.main_win.tr_text(text) if hasattr(self.main_win, "tr_text") else str(text or "")

    def _fit_action_controls(self):
        for button in self.view.findChildren(PushButton):
            try:
                text_width = button.fontMetrics().horizontalAdvance(button.text())
                button.setMinimumWidth(max(button.minimumWidth(), text_width + 58))
            except Exception:
                pass

    def apply_language_layout(self):
        self._refresh_config_dir_text()
        self.set_latest_version_text(self.lbl_latest_version.text())
        self._fit_action_controls()

    def _smooth_title_font(self, label):
        setFont(label, 13, QFont.Weight.Medium)
        font = label.font()
        font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
        label.setFont(font)

    def _make_section_label(self, text):
        lbl = CaptionLabel(text)
        setFont(lbl, 12, QFont.Weight.Medium)
        lbl.setObjectName("settingSectionLabel")
        return lbl

    def _make_group_card(self, rows):
        card = CardWidget(self.view)
        card.setObjectName("settingGroup")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(0)
        for idx, row in enumerate(rows):
            layout.addWidget(row)
            if idx != len(rows) - 1:
                layout.addWidget(self._make_divider())
        return card

    def _make_divider(self):
        divider = QWidget(self.view)
        divider.setObjectName("settingDivider")
        divider.setFixedHeight(1)
        return divider

    def _make_action_box(self, *widgets):
        box = QWidget(self.view)
        layout = QHBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        for widget in widgets:
            layout.addWidget(widget)
        return box

    def _make_setting_row(self, icon, title, desc, control_widget, detail_widget=None):
        row = QWidget(self.view)
        row.setObjectName("settingRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(8, 10, 8, 10)
        layout.setSpacing(10)

        tile = QWidget(row)
        tile.setObjectName("settingIconTile")
        tile.setFixedSize(32, 32)
        tile_layout = QHBoxLayout(tile)
        tile_layout.setContentsMargins(0, 0, 0, 0)
        tile_layout.setSpacing(0)
        icon_widget = IconWidget(icon)
        icon_widget.setFixedSize(18, 18)
        tile_layout.addWidget(icon_widget, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(tile, 0, Qt.AlignmentFlag.AlignTop)

        text_col = QVBoxLayout()
        text_col.setSpacing(1)
        title_lbl = StrongBodyLabel(title)
        self._smooth_title_font(title_lbl)
        text_col.addWidget(title_lbl)
        if desc:
            desc_lbl = CaptionLabel(str(desc))
            desc_lbl.setWordWrap(True)
            desc_lbl.setObjectName("settingDescLabel")
            text_col.addWidget(desc_lbl)
        if detail_widget is not None:
            text_col.addSpacing(2)
            text_col.addWidget(detail_widget)
        layout.addLayout(text_col, 1)
        layout.addSpacing(10)
        layout.addWidget(control_widget, 0, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        return row

    def _on_auto_save_changed(self, is_checked):
        self.main_win.global_settings["auto_save"] = is_checked
        self.main_win.save_global_settings()

    def _on_preview_changed(self, is_checked):
        self.main_win.global_settings["preview_before_cleanup"] = is_checked
        self.main_win.save_global_settings()

    def _on_estimate_changed(self, is_checked):
        self.main_win.global_settings["estimate_on_startup"] = is_checked
        self.main_win.save_global_settings()

    def _on_protect_builtin_changed(self, is_checked):
        self.main_win.global_settings["protect_builtin_rules"] = is_checked
        self.main_win.save_global_settings()

    def _on_auto_start_changed(self, is_checked):
        self.main_win.invalidate_auto_start_state_query()
        ok, msg = set_app_auto_start_enabled(is_checked)
        if ok:
            self.main_win.global_settings["auto_start"] = is_checked
            self.main_win.save_global_settings()
            InfoBar.success("已更新", msg, parent=self.main_win)
            return

        self.switch_auto_start.blockSignals(True)
        self.switch_auto_start.setChecked(not is_checked)
        self.switch_auto_start.blockSignals(False)
        InfoBar.error("更新失败", msg, parent=self.main_win)

    def _on_tray_enabled_changed(self, is_checked):
        ok, msg = self.main_win.set_tray_enabled(is_checked)
        self.switch_tray.blockSignals(True)
        self.switch_tray.setChecked(self.main_win.global_settings.get("tray_enabled", False))
        self.switch_tray.blockSignals(False)
        self._sync_tray_switches()
        if ok:
            InfoBar.success("已更新", msg, parent=self.main_win)
            return
        InfoBar.error("更新失败", msg, parent=self.main_win)

    def _on_tray_start_hidden_changed(self, is_checked):
        if not self.main_win.global_settings.get("tray_enabled", False):
            self.switch_tray_start_hidden.blockSignals(True)
            self.switch_tray_start_hidden.setChecked(False)
            self.switch_tray_start_hidden.blockSignals(False)
            InfoBar.warning("提示", "需要先开启托盘运行，才能启用启动后隐藏到托盘", parent=self.main_win)
            return
        self.main_win.global_settings["tray_start_hidden"] = bool(is_checked)
        self.main_win.save_global_settings()
        self._sync_tray_switches()
        InfoBar.success("已更新", "启动后隐藏到托盘已开启" if is_checked else "启动后隐藏到托盘已关闭", parent=self.main_win)

    def _sync_tray_switches(self):
        tray_enabled = bool(self.main_win.global_settings.get("tray_enabled", False))
        self.switch_tray_start_hidden.setEnabled(tray_enabled)
        if not tray_enabled:
            self.switch_tray_start_hidden.blockSignals(True)
            self.switch_tray_start_hidden.setChecked(False)
            self.switch_tray_start_hidden.blockSignals(False)

    def _on_sidebar_style_changed(self, _):
        style = "horizontal" if self.cb_sidebar_style.currentIndex() == 0 else "vertical"
        self.main_win.global_settings["sidebar_style"] = style
        self.main_win.save_global_settings()
        self.main_win.apply_sidebar_style(style)
        InfoBar.success("已更新", f"侧边栏已切换为{SIDEBAR_STYLE_LABELS.get(style, '当前')}样式", parent=self.main_win)

    def _on_theme_mode_changed(self, _):
        mode = {0: "auto", 1: "light", 2: "dark"}.get(self.cb_theme_mode.currentIndex(), "auto")
        self.main_win.global_settings["theme_mode"] = mode
        self.main_win.save_global_settings()
        self.main_win.apply_theme_mode()
        InfoBar.success("已更新", f"主题已切换为{THEME_MODE_LABELS.get(mode, '当前')}模式", parent=self.main_win)

    def _on_language_mode_changed(self, _):
        mode = {0: "auto", 1: "zh_cn", 2: "en_us"}.get(self.cb_language_mode.currentIndex(), "auto")
        self.main_win.set_language_mode(mode)
        InfoBar.success("已更新", f"语言已切换为{LANGUAGE_MODE_LABELS.get(mode, '当前')}", parent=self.main_win)

    def _refresh_config_dir_text(self):
        cur_dir = self.main_win.config_dir
        default_dir = self.main_win.default_config_dir
        text = f"{self._tr('当前:')} {display_path(cur_dir)}"
        if os.path.normcase(os.path.abspath(cur_dir)) != os.path.normcase(os.path.abspath(default_dir)):
            text += f"\n{self._tr('默认:')} {display_path(default_dir)}"
        self.lbl_config_dir.setText(text)
        self.lbl_config_dir.setToolTip(display_path(cur_dir))

    def _choose_config_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "选择配置保存目录", self.main_win.config_dir)
        if not folder:
            return
        ok, msg = self.main_win.set_config_dir(folder)
        if ok:
            self._refresh_config_dir_text()
            InfoBar.success("已更新", f"配置已切换到: {self.main_win.config_dir}", parent=self.main_win)
        else:
            InfoBar.error("修改失败", msg, parent=self.main_win)

    def _reset_config_dir(self):
        ok, msg = self.main_win.set_config_dir(self.main_win.default_config_dir)
        if ok:
            self._refresh_config_dir_text()
            InfoBar.success("已恢复", "配置保存目录已恢复为软件当前目录下的 configs 文件夹", parent=self.main_win)
        else:
            InfoBar.error("恢复失败", msg, parent=self.main_win)

    def _detect_legacy_config(self):
        self.main_win.prompt_legacy_config_migration(manual=True)

    def _on_update_channel_changed(self, _):
        self.main_win.global_settings["update_channel"] = "beta" if self.cb_update_channel.currentIndex() == 1 else "stable"
        if hasattr(self, "lbl_channel_chip"):
            self.lbl_channel_chip.setText("更新通道 测试版" if self.main_win.global_settings["update_channel"] == "beta" else "更新通道 稳定版")
        self.main_win.save_global_settings()
        self.set_latest_version_text("最新版本：获取中...")
        self.main_win.check_updates(manual=False)

    def _check_update_now(self):
        self.main_win.check_updates(manual=True)

    def set_latest_version_text(self, text):
        display = _runtime_tr(self.main_win, text)
        self.lbl_latest_version.setText(display)
        if hasattr(self, "lbl_latest_chip"):
            self.lbl_latest_chip.setText(display.replace("：", " ", 1).replace(":", " ", 1))

    def _refresh_cache(self):
        try:
            if os.path.exists(CACHE_FILE):
                os.remove(CACHE_FILE)
            threading.Thread(target=self.main_win._async_detect, daemon=True).start()
            InfoBar.success("刷新成功", "软件缓存已清除并重新开始硬盘测速检测！", parent=self.main_win)
        except Exception as e:
            InfoBar.error("刷新失败", f"无法清除缓存文件: {e}", parent=self.main_win)

    def _export_logs(self):
        filename = f"cdisk_cleaner_log_{time.strftime('%Y%m%d_%H%M%S')}.txt"
        default_dir = self.main_win.config_dir if os.path.isdir(self.main_win.config_dir) else app_root_dir()
        path, _ = QFileDialog.getSaveFileName(self, "导出日志", os.path.join(default_dir, filename), "文本文件 (*.txt)")
        if not path:
            return
        ok, msg = self.main_win.export_logs_to_path(path)
        if ok:
            InfoBar.success("导出成功", f"日志已导出到: {path}", parent=self.main_win)
        else:
            InfoBar.error("导出失败", msg, parent=self.main_win)

    def _reset_defaults(self):
        w = MessageBox("确认恢复", "确定要将常规清理的选项恢复至默认状态吗？\n警告：这将会清除您所有已添加的自定义规则和排序！", self.main_win)
        if w.exec():
            try:
                # 重置 targets 列表
                with self.main_win._targets_lock:
                    self.main_win.targets.clear()
                    defaults = [parse_rule_entry(t) for t in default_clean_targets()]
                    defaults = [t for t in defaults if t]
                    self.main_win.targets.extend(defaults)
                    self.main_win.builtin_rule_keys = {make_rule_key(t[0], t[1], t[2], t[6]) for t in defaults}

                if hasattr(self.main_win, "pg_clean"):
                    self.main_win.pg_clean.clear_estimates()
                    self.main_win.pg_clean.reset_layout(sync=False)
                
                # 删除本地保存的配置文件
                if os.path.exists(self.main_win.config_path):
                    os.remove(self.main_win.config_path)
                if os.path.exists(self.main_win.custom_rules_path):
                    os.remove(self.main_win.custom_rules_path)
                self.main_win.deleted_builtin_rule_keys = set()
                self.main_win.global_settings["deleted_builtin_rules"] = []
                self.main_win.save_global_settings()
                    
                InfoBar.success("恢复成功", "所有配置已完全恢复为默认初始状态！", parent=self.main_win)
            except Exception as e:
                InfoBar.error("恢复失败", f"恢复默认配置时发生异常: {e}", parent=self.main_win)


# ══════════════════════════════════════════════════════════
#  页面：常规清理
# ══════════════════════════════════════════════════════════

def start_page_worker(page, target, args=(), before_start=None,
                      busy_message="当前已有任务正在执行，请先点击停止或等待其完成"):
    """串行化同一页面的后台任务。

    各页面共享单个 ``page.stop`` 事件。若上一个任务尚未结束就再次启动，
    旧代码会先 ``stop.clear()`` 抹掉停止信号，导致两个线程共用同一事件、
    停止语义错乱。此处在启动前检查是否已有存活的工作线程：
    - 若有，提示用户并拒绝启动（返回 None）；
    - 若无，清除停止标志、记录线程引用后再启动。
    """
    existing = getattr(page, "_active_worker", None)
    if existing is not None and existing.is_alive():
        try:
            InfoBar.warning(
                "任务进行中", busy_message,
                orient=Qt.Orientation.Horizontal, isClosable=True,
                position=InfoBarPosition.TOP, duration=3000,
                parent=page.window(),
            )
        except Exception:
            pass
        return None
    page.stop.clear()
    if before_start is not None:
        before_start()
    route = page.objectName() if hasattr(page, "objectName") else ""
    def run():
        try:
            target(*tuple(args))
        except Exception as e:
            message = f"任务失败: {format_exception_text(e)}"
            log_background_error("页面任务", e)
            if route == "bigFilePage":
                page.sig.big_done.emit("warning", message)
            elif route == "uninstallPage":
                page.sig.uninst_done.emit(message)
            elif route == "moreCleanPage":
                page.sig.more_done.emit(message)
            elif route == "cleanPage":
                page.sig.clean_done.emit(message)
    worker = threading.Thread(target=run, daemon=True)
    page._active_worker = worker
    worker.start()
    return worker

class CleanPage(ScrollArea):
    estimates_ready = Signal(object)
    cleanup_ready = Signal(object)

    def __init__(self, sig, targets, stop, targets_lock, parent=None):
        super().__init__(parent); self.sig=sig; self.targets=targets; self.stop=stop; self._targets_lock=targets_lock
        self.estimated_sizes = {}
        self._errors = {}
        self._estimating = set()
        self._buckets = {}
        self._buckets_by_key = defaultdict(set)
        self._failed_plan = None
        self._refresh_groups = {}
        self._busy = False
        self._manual_widths = None
        self._layout_timer = QTimer(self)
        self._layout_timer.setSingleShot(True)
        self._layout_timer.setInterval(350)
        self._layout_timer.timeout.connect(self._save_layout)
        self.estimates_ready.connect(self._apply_estimates)
        self.cleanup_ready.connect(self._cleanup_finished)
        self.sig.clean_done.connect(self._task_finished)
        self._size_sort_order = Qt.SortOrder.DescendingOrder
        self.view=QWidget(); self.setWidget(self.view); self.setWidgetResizable(True); self.setObjectName("cleanPage"); self.enableTransparentBackground()
        v=QVBoxLayout(self.view); v.setContentsMargins(28,12,28,20); v.setSpacing(8)
        title_row = make_title_row(FIF.BROOM, "常规清理")
        tr = parent.tr_text if parent is not None and hasattr(parent, "tr_text") else (lambda text: text)
        badge = "管理员" if is_admin() else "非管理员"
        lbl_perm = CaptionLabel(f"{tr('当前权限：')}{tr(badge)}  |  {tr('长按或框选项目可拖动排序')}")
        setFont(lbl_perm, 11, QFont.Weight.Normal)
        lbl_perm.setTextColor(QColor(128, 128, 128))
        title_row.insertSpacing(2, 2)
        title_row.insertWidget(3, lbl_perm, 0, Qt.AlignmentFlag.AlignBottom)
        v.addLayout(title_row)



        search_row = QHBoxLayout()
        self.search_input = SearchLineEdit()
        self.search_input.setPlaceholderText("搜索规则名称、路径或说明...")
        self.search_input.setMinimumWidth(135)
        self.search_input.setMaximumWidth(320)
        self.search_input.textChanged.connect(self._filter_rules)
        search_row.addWidget(self.search_input, 2)
        self.cb_sort = ComboBox()
        self.cb_sort.addItems(["默认顺序", "按名称", "按路径", "按大小"])
        self.cb_sort.setFixedWidth(135 if getattr(parent, "language_code", "zh_cn") == "en_us" else 120)
        layout = self._saved_layout()
        mode = layout.get("sort", 0)
        if isinstance(mode, int) and 0 <= mode < self.cb_sort.count():
            self.cb_sort.setCurrentIndex(mode)
        if layout.get("ascending") is True:
            self._size_sort_order = Qt.SortOrder.AscendingOrder
        self.cb_sort.currentIndexChanged.connect(self._on_sort_mode_changed)
        search_row.addWidget(self.cb_sort)
        self.cb_filter = ComboBox()
        self.cb_filter.addItems(["全部项目", "有可清理内容", "仅已勾选", "自定义规则", "大于指定大小…"])
        self.cb_filter.setFixedWidth(148)
        self._threshold_mb = 100
        self._filter_mode = 0
        self.cb_filter.currentIndexChanged.connect(self._filter_changed)
        search_row.addWidget(self.cb_filter)
        search_row.addStretch(1)
        for icon, label, sections in ((FIF.FILTER, "排除与条件", [1, 2]), (FIF.HISTORY, "历史", [0])):
            search_row.addWidget(make_settings_button(
                icon, label, lambda ids=sections: open_tool(self.window(), sys.modules[__name__], ids)))
        v.addLayout(search_row)

        opt=QHBoxLayout(); opt.setSpacing(8)
        self.chk_perm=CheckBox("强力模式：永久删除"); self.chk_perm.setChecked(True); opt.addWidget(self.chk_perm)
        self.chk_rst=CheckBox("创建还原点"); opt.addWidget(self.chk_rst)
        opt.addStretch()
        
        b_add = PushButton(FIF.ADD, "新建"); b_add.setFixedHeight(30); b_add.clicked.connect(self.do_add_rule); opt.addWidget(b_add)
        b_del = PushButton(FIF.DELETE, "删除"); b_del.setFixedHeight(30); b_del.clicked.connect(self.do_del_rule); opt.addWidget(b_del)
        b_imp = PushButton(FIF.DOCUMENT, "导入"); b_imp.setFixedHeight(30); b_imp.clicked.connect(self.do_import_rules); opt.addWidget(b_imp)
        b_exp = PushButton(FIF.SAVE, "导出"); b_exp.setFixedHeight(30); b_exp.clicked.connect(self.do_export_rules); opt.addWidget(b_exp)
        v.addLayout(opt)

        self.tbl = CleanRulesTableView()
        self.tbl_model = CleanRulesTableModel(self.tbl)
        self.tbl.setModel(self.tbl_model)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setWordWrap(False)
        self.tbl.setMouseTracking(False)
        self.tbl.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tbl.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.tbl.verticalScrollBar().setSingleStep(36)
        header = self.tbl.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionsClickable(True)
        header.setSortIndicatorShown(False)
        header.sectionClicked.connect(self._on_header_section_clicked)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._header_menu)
        self.apply_language_layout()
        header.sectionResized.connect(self._width_changed)
        self.tbl.viewport().installEventFilter(self)
        setFont(self.tbl, 12, QFont.Weight.Normal)
        setFont(self.tbl.horizontalHeader(), 12, QFont.Weight.DemiBold)
        self.tbl.verticalHeader().setDefaultSectionSize(38)
        self.tbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._show_context_menu)
        self.tbl_model.dataChanged.connect(self._on_model_data_changed)
        self.tbl_model.rowsMoved.connect(self._rows_moved)
        v.addWidget(self.tbl, 1)

        br=QHBoxLayout(); br.setSpacing(8)
        b1=PushButton(FIF.UNIT,"估算"); b1.setFixedHeight(30); b1.clicked.connect(self.do_est); br.addWidget(b1)
        b_est_all=PushButton(FIF.SEARCH,"全部估算"); b_est_all.setFixedHeight(30); b_est_all.clicked.connect(self.do_est_all); br.addWidget(b_est_all)
        self.btn_sel_all = PushButton(FIF.ACCEPT, "全选"); self.btn_sel_all.setFixedHeight(30)
        self.btn_sel_all.clicked.connect(self.toggle_sel_all); br.addWidget(self.btn_sel_all)
        self.selection_label = CaptionLabel()
        self.selection_label.installEventFilter(self)
        self.selection_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.selection_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        br.addWidget(self.selection_label, 1)
        self.retry_button = TransparentToolButton(FIF.SYNC)
        self.retry_button.setToolTip("重试失败项")
        self.retry_button.clicked.connect(self.retry_failed)
        self.retry_button.hide()
        br.addWidget(self.retry_button)
        preview_button = PushButton(FIF.SEARCH, "文件预览"); preview_button.setFixedHeight(30); preview_button.clicked.connect(self.do_preview); br.addWidget(preview_button)
        bc=PrimaryPushButton(FIF.DELETE,"开始清理"); bc.setFixedHeight(30); bc.clicked.connect(self.do_clean); br.addWidget(bc)
        bs=PushButton(FIF.CANCEL,"停止"); bs.setFixedHeight(30); bs.clicked.connect(lambda:self.stop.set()); br.addWidget(bs); v.addLayout(br)

        self.footer = PageFooterWidget()
        v.addWidget(self.footer)
        self.reload_table()

    @property
    def pb(self): return self.footer.pb
    @property
    def sl(self): return self.footer.sl
    @property
    def log(self): return self.footer.log

    def _saved_layout(self):
        layout = getattr(self.window(), "global_settings", {}).get("clean_table_layout")
        return layout if isinstance(layout, dict) else {}

    def _layout_changed(self):
        if not getattr(self, "_applying_layout", False):
            self._layout_timer.start()

    def _width_changed(self):
        if not self._applying_layout:
            self._manual_widths = [self.tbl.columnWidth(i) for i in range(5)]
            self._layout_changed()

    def _save_layout(self):
        host = self.window()
        if not hasattr(host, "save_global_settings"):
            return
        host.global_settings["clean_table_layout"] = {
            "widths": self._manual_widths,
            "sort": self.cb_sort.currentIndex(),
            "ascending": self._size_sort_order == Qt.SortOrder.AscendingOrder,
        }
        host.save_global_settings()

    def _header_menu(self, pos):
        header = self.tbl.horizontalHeader()
        menu = RoundMenu(parent=header)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        reset = Action(FIF.SYNC, _runtime_tr(self, "恢复默认布局"))
        reset.triggered.connect(lambda: self.reset_layout())
        menu.addAction(reset)
        menu.exec(header.mapToGlobal(pos), ani=False, aniType=MenuAnimationType.NONE)

    def reset_layout(self, sync=True):
        if sync:
            self._sync()
        self._layout_timer.stop()
        self._manual_widths = None
        host = self.window()
        getattr(host, "global_settings", {}).pop("clean_table_layout", None)
        self.cb_sort.blockSignals(True)
        self.cb_sort.setCurrentIndex(0)
        self.cb_sort.blockSignals(False)
        self._size_sort_order = Qt.SortOrder.DescendingOrder
        self.apply_language_layout()
        self.reload_table()
        if hasattr(host, "save_global_settings"):
            host.save_global_settings()

    def apply_language_layout(self):
        is_english = getattr(self.window(), "language_code", "zh_cn") == "en_us"
        # Fluent paints cells with a 13px font, 16px padding on each side
        # and Qt's text margins. Reserve space before estimates arrive.
        metrics = QFontMetrics(getFont(13), self.tbl)
        text_width = max(metrics.horizontalAdvance(f"1024.00 {unit}") for unit in ("KB", "MB", "GB", "TB"))
        size_width = max(95, text_width + 40)
        widths = self._manual_widths or self._saved_layout().get("widths")
        if isinstance(widths, list) and len(widths) == 5 and all(type(w) is int and 16 <= w <= 4096 for w in widths):
            widths = list(widths)
            widths[4] = max(size_width, widths[4])
            self._manual_widths = widths
        else:
            name_width = 200 if is_english else 150
            available = max(330, self.tbl.viewport().width() - 44 - name_width - size_width - 10)
            path_width = round(available * .56)
            widths = [44, name_width, path_width, available - path_width, size_width]
        self._applying_layout = True
        try:
            for col, width in enumerate(widths):
                self.tbl.setColumnWidth(col, width)
        finally:
            self._applying_layout = False
        if hasattr(self, "selection_label"):
            self._show_selection()

    def clear_estimates(self):
        self.estimated_sizes.clear()
        self._errors.clear()
        self._buckets.clear()
        self._buckets_by_key.clear()

    def _prune_estimated_sizes(self):
        with self._targets_lock:
            valid_keys = {
                self._rule_cache_key(entry)
                for entry in self.targets
                if entry
            }
        stale = (self.estimated_sizes.keys() | self._errors.keys()) - valid_keys
        if stale:
            for key in stale:
                self.estimated_sizes.pop(key, None)
                self._errors.pop(key, None)
            kept = Counter()
            for keys, size in self._buckets.items():
                if keys - stale:
                    kept[keys - stale] += size
            self._buckets = kept
            self._index_buckets()

    def _index_buckets(self):
        self._buckets_by_key.clear()
        for keys in self._buckets:
            for key in keys:
                self._buckets_by_key[key].add(keys)

    def _estimate_status(self, key):
        if key in self._estimating:
            return "估算中…"
        if key in self._errors:
            return "部分统计" if self.estimated_sizes.get(key) else "读取失败"
        return ""

    def reload_table(self):
        self._prune_estimated_sizes()
        display_entries = self._get_display_entries()
        duplicate_counts = defaultdict(int)
        for _, entry in display_entries:
            key = make_rule_target_key(entry)
            if key:
                duplicate_counts[key] += 1
        rows = []
        for src_idx, entry in display_entries:
            nm, pa, tp, en, nt, is_c, pattern = parse_rule_entry(entry)
            cache_key = self._rule_cache_key(entry)
            duplicate_count = duplicate_counts.get(make_rule_target_key(entry), 1)
            rows.append(CleanRuleRow(
                src_idx=src_idx,
                name=nm,
                path=pa,
                type=tp,
                checked=en,
                note=nt,
                is_custom=is_c,
                pattern=normalize_rule_pattern(tp, pattern, nt),
                size=self.estimated_sizes.get(cache_key),
                estimate_status=self._estimate_status(cache_key),
                estimate_error=self._errors.get(cache_key, ""),
                duplicate_count=duplicate_count,
            ))
        self.tbl_model.set_rows(rows)
        self._display_mode = self.cb_sort.currentIndex()
        self._row_indices = defaultdict(list)
        for index, row in enumerate(rows):
            self._row_indices[row.key].append(index)
        self._apply_sort_state()
        self._filter_rules(self.search_input.text())

    def _rule_cache_key(self, entry):
        nm, pa, tp, _, _, _, pattern = parse_rule_entry(entry)
        return make_rule_key(nm, pa, tp, pattern)

    def _get_display_entries(self):
        with self._targets_lock:
            items = list(enumerate(self.targets))
        mode = self.cb_sort.currentIndex() if hasattr(self, "cb_sort") else 0
        if mode == 1:
            cache = {i: parse_rule_entry(t) for i, t in items}
            items.sort(key=lambda x: str(cache[x[0]][0]).lower())
        elif mode == 2:
            cache = {i: parse_rule_entry(t) for i, t in items}
            items.sort(key=lambda x: rule_display_target(cache[x[0]][1], cache[x[0]][2], cache[x[0]][6]).lower())
        elif mode == 3:
            cache = {i: self._rule_cache_key(t) for i, t in items}
            reverse = self._size_sort_order != Qt.SortOrder.AscendingOrder
            items.sort(key=lambda x: self.estimated_sizes.get(cache[x[0]], 0), reverse=reverse)
        return items

    def _on_sort_mode_changed(self, _):
        self._sync()
        if self.cb_sort.currentIndex() == 3:
            self._size_sort_order = Qt.SortOrder.DescendingOrder
        self.reload_table()
        self._layout_changed()

    def _on_header_section_clicked(self, section):
        if section != 4:
            return
        if self.cb_sort.currentIndex() == 3:
            self._size_sort_order = (
                Qt.SortOrder.AscendingOrder
                if self._size_sort_order == Qt.SortOrder.DescendingOrder
                else Qt.SortOrder.DescendingOrder
            )
        else:
            self._size_sort_order = Qt.SortOrder.DescendingOrder
        self._sync()
        self.cb_sort.blockSignals(True)
        self.cb_sort.setCurrentIndex(3)
        self.cb_sort.blockSignals(False)
        self.reload_table()
        self._layout_changed()

    def _apply_sort_state(self):
        is_default = self.cb_sort.currentIndex() == 0 and not self._busy
        self.tbl.setDragEnabled(is_default)
        self.tbl_model.set_drag_enabled(is_default)
        header = self.tbl.horizontalHeader()
        if self.cb_sort.currentIndex() == 3:
            header.setSortIndicator(4, self._size_sort_order)
            header.setSortIndicatorShown(True)
        else:
            header.setSortIndicatorShown(False)

    def _filter_changed(self, mode):
        if mode == 4:
            limit, accepted = QInputDialog.getInt(
                self, _runtime_tr(self, "按大小筛选"), _runtime_tr(self, "大于（MB）"),
                self._threshold_mb, 0, 2_147_483_647)
            if not accepted:
                self.cb_filter.blockSignals(True)
                self.cb_filter.setCurrentIndex(self._filter_mode)
                self.cb_filter.blockSignals(False)
                return
            self._threshold_mb = limit
            self.cb_filter.setItemText(4, f"> {limit} MB")
        self._filter_mode = mode
        self._filter_rules(self.search_input.text())
        if mode in (1, 4) and not self._busy:
            self._start_estimate(checked_only=False, missing_only=True)

    def _matches_filter(self, row, query):
        if self._filter_mode in (1, 4):
            limit = self._threshold_mb * 1024**2 if self._filter_mode == 4 else 0
            if (row.size or 0) <= limit:
                return False
        if self._filter_mode == 2 and not row.checked:
            return False
        if self._filter_mode == 3 and not row.is_custom:
            return False
        return not query or any(query in cell.lower() for cell in (
            self.tbl_model._display_name(row), self.tbl_model._display_path(row), str(row.note or "")))

    def _filter_rules(self, text):
        query = text.strip().lower()
        self._visible = set()
        self._checked = set()
        self._checked_keys = Counter()
        for index, row in enumerate(self.tbl_model._rows):
            visible = self._matches_filter(row, query)
            if visible:
                self._visible.add(index)
            if self.tbl.isRowHidden(index) == visible:
                self.tbl.setRowHidden(index, not visible)
            if row.checked:
                self._checked.add(index)
                self._checked_keys[row.key] += 1
        self._visible_checked = len(self._checked & self._visible)
        self._recount_bytes()
        self._show_selection()

    def _recount_bytes(self):
        self._selected_bytes = sum(size for keys, size in self._buckets.items()
                                   if any(key in self._checked_keys for key in keys))
        self._unknown = sum(count for key, count in self._checked_keys.items()
                            if key not in self.estimated_sizes or key in self._errors or key in self._estimating)

    def _show_selection(self):
        all_checked = bool(self._visible) and len(self._visible) == self._visible_checked
        label = _runtime_tr(self, "取消全选" if all_checked else "全选")
        if self.btn_sel_all.text() != label:
            self.btn_sel_all.setText(label)
            self.btn_sel_all.setIcon(FIF.CLOSE if all_checked else FIF.ACCEPT)
        count = len(self._checked)
        text = _runtime_tr(self, "已选 {count} 项").format(count=count)
        if self._unknown < count:
            text += " · " + _runtime_tr(self, "预计可清理 {size}").format(size=human_size(self._selected_bytes))
        if self._unknown:
            text += " · " + _runtime_tr(self, "{count} 项待确认").format(count=self._unknown)
        hidden = count - self._visible_checked
        if hidden:
            text += " · " + _runtime_tr(self, "含隐藏 {count} 项").format(count=hidden)
        self.selection_label.setToolTip(text)
        self._fit_selection()

    def _fit_selection(self):
        label = self.selection_label
        text = label.toolTip()
        if label.fontMetrics().horizontalAdvance(text) > label.width():
            text = _runtime_tr(self, "已选 {count} 项").format(count=len(self._checked))
            if len(self._checked) > self._unknown:
                text += " · ≈ " + human_size(self._selected_bytes)
        label.setText(label.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, label.width()))

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize and hasattr(self, "selection_label"):
            if watched is self.selection_label:
                self._fit_selection()
            elif watched is self.tbl.viewport() and not self._manual_widths:
                self.apply_language_layout()
        return super().eventFilter(watched, event)

    def toggle_sel_all(self):
        if self._visible:
            self.tbl_model.set_all_checked(len(self._visible) != self._visible_checked, self._visible)

    def _on_model_data_changed(self, top_left, bottom_right, roles):
        if roles and Qt.ItemDataRole.CheckStateRole not in roles:
            return
        # Touch only the changed range. Shared bytes count once, even for
        # coincident rules or a parent and its child selected together.
        for index in range(top_left.row(), bottom_right.row() + 1):
            row = self.tbl_model.row_at(index)
            if row.checked == (index in self._checked):
                continue
            with self._targets_lock:
                if row.src_idx < len(self.targets):
                    self.targets[row.src_idx] = row.as_rule(row.checked)
            key = row.key
            delta = 1 if row.checked else -1
            self._visible_checked += delta if index in self._visible else 0
            if key not in self.estimated_sizes or key in self._errors or key in self._estimating:
                self._unknown += delta
            if row.checked:
                self._checked.add(index)
            else:
                self._checked.remove(index)
            if not row.checked:
                self._checked_keys[key] -= 1
                if not self._checked_keys[key]:
                    del self._checked_keys[key]
            for keys in self._buckets_by_key.get(key, ()):
                if not any(owner in self._checked_keys for owner in keys):
                    self._selected_bytes += delta * self._buckets[keys]
            if row.checked:
                self._checked_keys[key] += 1
            if self._filter_mode == 2:
                visible = self._matches_filter(row, self.search_input.text().strip().lower())
                if visible != (index in self._visible):
                    self.tbl.setRowHidden(index, not visible)
                    if visible:
                        self._visible.add(index)
                        self._visible_checked += 1
                    else:
                        self._visible.discard(index)
        self._show_selection()

    def _rows_moved(self):
        self._sync()
        self._row_indices.clear()
        for index, row in enumerate(self.tbl_model._rows):
            row.src_idx = index
            self._row_indices[row.key].append(index)
        self._filter_rules(self.search_input.text())

    def _sync(self):
        mode = self._display_mode
        synced = self.tbl_model.sync_targets(mode)
        with self._targets_lock:
            if mode == 0 and synced:
                self.targets[:] = synced
            else:
                for src_idx, entry in synced:
                    if 0 <= src_idx < len(self.targets):
                        self.targets[src_idx] = entry

    def _try_rst(self, enabled):
        if not enabled:
            return
        if not is_admin():
            self.sig.clean_log.emit("[还原点] 需管理员权限，跳过"); return
        self.sig.clean_log.emit("[还原点] 正在创建系统还原点，请稍候...")
        try:
            r=subprocess.run(["powershell","-NoProfile","-ExecutionPolicy","Bypass",
                "Checkpoint-Computer","-Description","'CleanTool_Backup'","-RestorePointType","MODIFY_SETTINGS"],
                capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
            if r.returncode == 0:
                self.sig.clean_log.emit("[还原点] 创建成功！")
            else:
                self.sig.clean_log.emit(f"[还原点] 创建失败 (系统可能未开启保护或达到限制): {r.stderr.strip()[:100]}")
        except Exception as e:
            self.sig.clean_log.emit(f"[还原点] 创建异常: {e}")

    def save_custom_rules(self):
        self._sync()
        with self._targets_lock:
            customs = [t for t in self.targets if t[5]]
        path = self.window().custom_rules_path
        try:
            payload = [serialize_rule_entry(t) for t in customs]
            payload = [t for t in payload if t is not None]
            write_json_file_atomic(path, payload, ensure_ascii=False, indent=2)
        except Exception as e:
            log_background_error("保存自定义规则失败", e)

    def do_add_rule(self):
        w = AddRuleDialog(self.window())
        if w.exec():
            nm, pa, tp, en, nt, is_c, pattern = w.get_data()
            if not nm or not pa:
                InfoBar.error("错误", "名称和路径不能为空", parent=self.window()); return
            if tp == "glob" and not pattern:
                InfoBar.error("错误", "glob 规则必须填写匹配模式", parent=self.window()); return
            if not os.path.isabs(expand_env(pa)):
                InfoBar.error("错误", "规则路径必须为绝对路径或有效的环境变量路径", parent=self.window()); return
            new_rule = (nm, pa, tp, en, nt, is_c, pattern)
            try:
                if cleaner_core.current_store():
                    conditions = cleaner_core.current_store().get("conditions", {})
                    conditions[cleaner_core.rule_id(new_rule)] = w.get_conditions()
                    cleaner_core.current_store().set("conditions", conditions)
            except Exception as e:
                InfoBar.error("保存失败", str(e), parent=self.window()); return
            with self._targets_lock:
                self.targets.append(new_rule)
            self.reload_table()
            self.save_custom_rules()
            InfoBar.success("成功", f"规则 '{nm}' 已添加！", parent=self.window())

    def do_del_rule(self):
        # 优先使用"选中行"，若用户只勾选复选框也允许删除
        sel_rows = []
        try:
            sel_rows = [idx.row() for idx in self.tbl.selectionModel().selectedRows()]
        except Exception:
            sel_rows = []

        if not sel_rows:
            cur = self.tbl.currentIndex().row()
            if cur >= 0:
                sel_rows = [cur]

        checked_rows = [
            r for r in range(self.tbl_model.rowCount())
            if not self.tbl.isRowHidden(r) and (self.tbl_model.row_at(r) is not None and self.tbl_model.row_at(r).checked)
        ]
        candidate_rows = sel_rows if sel_rows else checked_rows
        candidate_rows = sorted(set(candidate_rows))

        if not candidate_rows:
            InfoBar.warning("提示", "请先选中一行，或勾选至少一条规则！", parent=self.window())
            return

        self._sync()
        builtin_keys = getattr(self.window(), "builtin_rule_keys", set())
        protect_builtin = self.window().global_settings.get("protect_builtin_rules", True)
        deleted_builtin_now = []

        deletable_keys = []
        protected_count = 0
        for row in candidate_rows:
            item = self.tbl_model.row_at(row)
            if not item:
                continue
            nm, pa, tp, is_c, pattern = item.name, item.path, item.type, item.is_custom, item.pattern
            rule_key = make_rule_key(nm, pa, tp, pattern)
            if protect_builtin and rule_key in builtin_keys:
                protected_count += 1
                continue
            if rule_key in builtin_keys:
                deleted_builtin_now.append(rule_key)
            deletable_keys.append((nm, pa, tp, is_c, pattern))

        # 去重，避免重复删除同一规则
        deletable_keys = list(dict.fromkeys(deletable_keys))

        if not deletable_keys:
            InfoBar.error("拒绝操作", "所选规则均为内置默认规则，无法删除！(系统设置可更改)", parent=self.window())
            return

        tip = f"永久删除 {len(deletable_keys)} 条自定义规则？"
        if protected_count > 0:
            tip += f"\n（将自动跳过 {protected_count} 条内置受保护规则）"
        if not MessageBox("确认", tip, self.window()).exec():
            return

        del_key_set = set(deletable_keys)

        # 先删数据源，避免行号变化导致错删
        with self._targets_lock:
            for i in range(len(self.targets) - 1, -1, -1):
                nm, pa, tp, _, _, is_c, pattern = parse_rule_entry(self.targets[i])
                if (nm, pa, tp, is_c, pattern) in del_key_set:
                    self.targets.pop(i)

        if deleted_builtin_now:
            deleted_keys = getattr(self.window(), "deleted_builtin_rule_keys", set())
            deleted_keys.update(deleted_builtin_now)
            self.window().deleted_builtin_rule_keys = deleted_keys
            self.window().global_settings["deleted_builtin_rules"] = [list(k) for k in sorted(deleted_keys)]
            self.window().save_global_settings()

        self.reload_table()
        self.save_custom_rules()
        if protected_count > 0:
            InfoBar.success(
                "已清除",
                f"已清除 {len(deletable_keys)} 条规则，已跳过 {protected_count} 条内置规则",
                parent=self.window()
            )
        else:
            InfoBar.success("已清除", f"已清除 {len(deletable_keys)} 条规则", parent=self.window())

    def do_export_rules(self):
        self._sync()
        with self._targets_lock:
            targets_snapshot = list(self.targets)
        customs = []
        for item in targets_snapshot:
            parsed = parse_rule_entry(item)
            if parsed and parsed[5]:
                customs.append(parsed)
        path, _ = QFileDialog.getSaveFileName(self, "导出规则集", "CleanRules.json", "JSON 文件 (*.json)")
        if path:
            payload = [serialize_rule_entry(t) for t in customs]
            payload = [t for t in payload if t is not None]
            export_payload = {
                "format": "c_cleaner_plus_rules",
                "version": 2,
                "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "rules": payload,
                "state": build_saved_rule_state(targets_snapshot),
                "conditions": cleaner_core.current_store().get("conditions", {}) if cleaner_core.current_store() else {},
            }
            write_json_file_atomic(path, export_payload, ensure_ascii=False, indent=2)
            InfoBar.success("导出成功", f"规则与状态已保存至: {path}", parent=self.window())

    def import_rules_from_path(self, path, source_name="规则集"):
        if not path or not os.path.exists(path):
            InfoBar.error("导入失败", f"未找到 {source_name}: {display_path(path)}", parent=self.window())
            return False
        try:
            with open(path, 'r', encoding='utf-8') as f:
                payload = json.load(f)
            saved_state = None
            imported_conditions = {}
            if isinstance(payload, dict):
                imported_conditions = payload.get("conditions", {})
                rules = payload.get("rules") or payload.get("custom_rules") or payload.get("items") or []
                saved_state = payload.get("state") or payload.get("rule_state")
            else:
                rules = payload
            if not isinstance(rules, list):
                rules = []
            added = 0
            skipped = 0
            with self._targets_lock:
                existing_keys = {make_rule_key(t[0], t[1], t[2], t[6] if len(t) >= 7 else "") for t in self.targets}
            to_add = []
            for r_data in rules:
                parsed = parse_rule_entry(r_data, force_custom=True)
                if not parsed:
                    continue
                nm, pa, tp, en, nt, is_custom, pattern = parsed
                rule_key = make_rule_key(nm, pa, tp, pattern)
                if rule_key in existing_keys:
                    skipped += 1
                    continue
                existing_keys.add(rule_key)
                to_add.append(parsed)
                added += 1
            if isinstance(imported_conditions, dict) and cleaner_core.current_store():
                conditions = cleaner_core.current_store().get("conditions", {})
                valid_ids = {cleaner_core.rule_id(rule) for rule in list(self.targets) + to_add}
                for key, value in imported_conditions.items():
                    if key in valid_ids and isinstance(value, dict):
                        conditions[key] = cleaner_core.validate_conditions(value)
                cleaner_core.current_store().set("conditions", conditions)
            if to_add:
                with self._targets_lock:
                    self.targets.extend(to_add)
            state_applied = False
            if saved_state:
                with self._targets_lock:
                    self.targets[:] = apply_saved_rule_state(self.targets, saved_state)
                state_applied = True
            if added > 0 or state_applied or bool(imported_conditions):
                self.reload_table()
                self.save_custom_rules()
                if hasattr(self.window(), "save_order_state"):
                    self.window().save_order_state()
                msg = f"{source_name} 已导入 {added} 条规则"
                if skipped > 0:
                    msg += f"，跳过 {skipped} 条重复规则"
                if state_applied:
                    msg += "，已恢复勾选与排序状态"
                InfoBar.success("导入成功", msg, parent=self.window())
                return True
            else:
                InfoBar.warning("提示", f"{source_name} 未导入任何规则或状态（可能全部重复）", parent=self.window())
                return False
        except Exception as e:
            InfoBar.error("导入失败", f"文件读取错误: {e}", parent=self.window())
            return False

    def _estimate_groups(self, requested):
        # Re-estimate cached overlaps together so a later checkbox change never
        # combines two incompatible snapshots of the same directory.
        rules = {row.key: row.as_rule() for row in self.tbl_model._rows
                 if row.key in requested or row.key in self.estimated_sizes or row.key in self._errors}
        return {root: group for root, group in estimation.group_rules(rules).items()
                if not requested.isdisjoint(group)}

    def _update_size_cells(self, keys):
        size_filter = self._filter_mode in (1, 4)
        query = self.search_input.text().strip().lower()
        for key in keys:
            for index in self._row_indices.get(key, ()):
                row = self.tbl_model.row_at(index)
                row.size = self.estimated_sizes.get(key)
                row.estimate_status = self._estimate_status(key)
                row.estimate_error = self._errors.get(key, "")
                cell = self.tbl_model.index(index, 4)
                self.tbl_model.dataChanged.emit(cell, cell, [Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole])
                if size_filter:
                    visible = self._matches_filter(row, query)
                    if visible != (index in self._visible):
                        self.tbl.setRowHidden(index, not visible)
                        if visible:
                            self._visible.add(index)
                        else:
                            self._visible.discard(index)
                        if row.checked:
                            self._visible_checked += 1 if visible else -1
        self._recount_bytes()
        self._show_selection()

    def _begin_estimates(self, groups):
        self._estimating = {key for group in groups.values() for key in group}
        for key in self._estimating:
            self.estimated_sizes.pop(key, None)
            self._errors.pop(key, None)
            for bucket in self._buckets_by_key.pop(key, ()):
                self._buckets.pop(bucket, None)
        self._update_size_cells(self._estimating)

    def _apply_estimates(self, results):
        changed = set()
        for result in results:
            keys = (result.sizes.keys() | result.errors.keys()) & self._row_indices.keys()
            for key in keys:
                if key in result.sizes:
                    self.estimated_sizes[key] = result.sizes[key]
                if key in result.errors:
                    self._errors[key] = result.errors[key]
            for bucket, size in result.buckets.items():
                bucket = bucket & keys
                if bucket:
                    self._buckets[bucket] = self._buckets.get(bucket, 0) + size
                    for key in bucket:
                        self._buckets_by_key[key].add(bucket)
            changed.update(keys)
        self._estimating.difference_update(changed)
        self._update_size_cells(changed)

    def _task_started(self):
        self._busy = True
        self._task_status = "完成"
        self._task_pack = dict(getattr(self.window(), "language_pack", None) or {})
        self.retry_button.setEnabled(False)
        self._apply_sort_state()

    def _task_text(self, text, **values):
        return self._task_pack.get(text, text).format(**values)

    def _task_finished(self, message):
        self._busy = False
        self.retry_button.setEnabled(True)
        remaining, self._estimating = self._estimating, set()
        if self.cb_sort.currentIndex() == 3:
            self._sync()
            self.reload_table()
        else:
            self._update_size_cells(remaining)
            self._apply_sort_state()

    def _task_running(self):
        active = getattr(self, "_active_worker", None)
        if self._busy or (active is not None and active.is_alive()):
            InfoBar.warning("任务进行中", "请等待当前清理或估算任务完成", parent=self.window())
            return True
        return False

    def do_import_rules(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入规则集",
            app_root_dir(),
            "JSON 文件 (*.json)"
        )
        if path:
            self.window().import_rules_from_path(path, "外部规则集")

    def do_est(self):
        self._start_estimate(checked_only=True)

    def do_est_all(self):
        self._start_estimate(checked_only=False)

    def _start_estimate(self, checked_only=True, single=None, automatic=False, missing_only=False):
        if automatic and (self._busy or self.stop.is_set() or self.estimated_sizes):
            return
        if self._task_running():
            return
        requested = ({single.key} if single else
                     {row.key for row in self.tbl_model._rows if row.checked or not checked_only})
        if missing_only:
            requested.difference_update(self.estimated_sizes, self._errors)
            if not requested:
                return
        groups = self._estimate_groups(requested)
        if not groups:
            if not automatic:
                InfoBar.warning("提示", "估算失败：未勾选任何项目" if checked_only else "估算失败：没有可估算的规则",
                                parent=self.window())
            return

        def prepare():
            self._task_started()
            self._begin_estimates(groups)

        start_page_worker(self, self._est_w, args=(groups, checked_only), before_start=prepare)

    def _estimate_batches(self, groups):
        total = sum(map(len, groups.values()))
        completed = 0
        errors = 0
        pending = []
        last_flush = time.monotonic()
        self.sig.clean_prog.emit(0, total)
        for result in estimation.scan_groups(groups, self.stop, scan_protection(), estimate_drive_limits(groups)):
            pending.append(result)
            completed += len(result.sizes.keys() | result.errors.keys())
            errors += len(result.errors)
            if time.monotonic() - last_flush >= .1:
                self.estimates_ready.emit(pending)
                self.sig.clean_prog.emit(completed, total)
                pending = []
                last_flush = time.monotonic()
        if pending:
            self.estimates_ready.emit(pending)
            self.sig.clean_prog.emit(completed, total)
        return errors

    def _est_w(self, groups, checked_only):
        start = time.monotonic()
        errors = self._estimate_batches(groups)
        label = self._task_text("估算完成" if checked_only else "全部估算完成")
        if self.stop.is_set():
            self._task_status = "已取消"
            label = self._task_text("估算已取消")
        elif errors:
            self._task_status = "部分完成"
        if errors:
            label += self._task_text("，{count} 项读取不完整", count=errors)
        self.sig.clean_done.emit(self._task_text("{label}，耗时 {elapsed:.1f} 秒", label=label,
                                                elapsed=time.monotonic() - start))

    def _selected_rules(self):
        self._sync()
        with self._targets_lock:
            rule_snapshot = list(self.targets)
        selected_rules = [parse_rule_entry(t) for t in rule_snapshot if t[3]]
        selected_rules = [t for t in selected_rules if t]
        selected_rules, _ = self._dedupe_rule_targets(selected_rules)
        return selected_rules

    def do_preview(self, *, single=None):
        if self._task_running():
            return
        selected_rules = [single.as_rule()] if single else self._selected_rules()
        if not selected_rules:
            InfoBar.warning("提示", "请先勾选需要预览的清理规则", parent=self.window())
            return
        PreviewDialog(selected_rules, sys.modules[__name__], self.window(), "文件预览", read_only=True).exec()

    def do_clean(self, *, single=None):
        if self._task_running():
            return
        selected_rules = [single.as_rule()] if single else self._selected_rules()
        hidden = len(self._checked) - self._visible_checked
        if not single and hidden:
            text = _runtime_tr(self, "已勾选的项目中有 {count} 项被筛选隐藏。是否一起清理？").format(count=hidden)
            if not MessageBox("确认清理范围", text, self.window()).exec():
                return

        risky_lines = []
        for entry in selected_rules:
            risk = get_rule_runtime_risk(entry)
            if risk:
                risky_lines.append(risk)

        if risky_lines:
            preview = risky_lines[:8]
            if len(risky_lines) > 8:
                preview.append(f"另有 {len(risky_lines) - 8} 项未展开")
            content = (
                "当前勾选项中检测到高风险清理规则：\n\n"
                + "\n".join(f"- {line}" for line in preview)
                + "\n\n这些规则可能影响系统、程序或用户目录是否继续清理？"
            )
            if not MessageBox("风险提示", content, self.window()).exec():
                self._apply_sort_state()
                return
        if not selected_rules:
            self._apply_sort_state()
            InfoBar.warning("提示", "请先勾选需要清理的规则", parent=self.window())
            return
        settings = getattr(self.window(), "global_settings", {})
        plan = None
        if settings.get("preview_before_cleanup", False):
            dialog = PreviewDialog(selected_rules, sys.modules[__name__], self.window())
            accepted = dialog.exec()
            plan = dialog.plan
            dialog.deleteLater()
            if not accepted:
                self._apply_sort_state()
                return
        if plan is not None and not any(item.get("selected") for item in plan["items"]):
            return
        if self.chk_perm.isChecked() and not self._confirm_permanent(single):
            return
        if single and not self.chk_perm.isChecked() and plan is None:
            text = _runtime_tr(self, "仅将「{name}」中的可清理文件移入回收站？").format(name=single.name)
            if not MessageBox("确认", text, self.window()).exec():
                return
        permanent_delete = self.chk_perm.isChecked()
        create_restore_point = self.chk_rst.isChecked()
        self._refresh_groups = self._estimate_groups({self._rule_cache_key(rule) for rule in selected_rules})
        if plan is None:
            start_page_worker(self, self._cln_w, args=(selected_rules, permanent_delete, create_restore_point),
                              before_start=self._task_started)
        else:
            start_page_worker(self, self._execute_reviewed_plan, args=(plan, permanent_delete, create_restore_point),
                              before_start=self._task_started)

    def _confirm_permanent(self, single=None):
        prompt = "将永久删除所选文件，删除后无法恢复。是否继续？"
        if single:
            prompt = _runtime_tr(self, "将永久删除「{name}」中的可清理文件，删除后无法恢复。是否继续？").format(name=single.name)
        dialog = MessageBox("确认永久删除", prompt, self.window())
        dialog.yesButton.setText(_runtime_tr(self, "永久删除"))
        dialog.yesButton.setDefault(False)
        dialog.cancelButton.setDefault(True)
        dialog.cancelButton.setFocus()
        return dialog.exec()

    def retry_failed(self):
        if not self._failed_plan or self._task_running():
            return
        plan = dict(self._failed_plan, items=[dict(item, selected=True) for item in self._failed_plan["items"]])
        permanent = plan["permanent"]
        title = _runtime_tr(self, "重试失败项") + " · " + _runtime_tr(self, "永久删除" if permanent else "移入回收站")
        dialog = PreviewDialog([], sys.modules[__name__], self.window(), title, plan=plan)
        try:
            if not dialog.exec() or not any(item.get("selected") for item in plan["items"]):
                return
        finally:
            dialog.deleteLater()
        if permanent and not self._confirm_permanent():
            return
        # Only refresh rules covering retried paths, even if the original
        # cleanup also included other, much larger directories.
        ancestors = set()
        for item in plan["items"]:
            if item.get("selected"):
                path = os.path.normcase(item["path"])
                while path and path not in ancestors:
                    ancestors.add(path)
                    path = os.path.dirname(path)
        self._refresh_groups = self._estimate_groups({
            row.key for row in self.tbl_model._rows if cleaner_core.canonical(row.path) in ancestors
        })
        start_page_worker(self, self._execute_reviewed_plan, args=(plan, permanent, self.chk_rst.isChecked()),
                          before_start=self._task_started)

    def _cleanup_finished(self, plan):
        self._failed_plan = plan if plan["items"] else None
        self.retry_button.setVisible(bool(self._failed_plan))
        self._begin_estimates(self._refresh_groups)

    def _cln_w(self, selected_rules, permanent_delete, create_restore_point):
        self._execute_cleanup(selected_rules, permanent_delete, create_restore_point, reviewed=False)

    def _execute_reviewed_plan(self, plan, permanent_delete, create_restore_point):
        self._execute_cleanup(plan, permanent_delete, create_restore_point, reviewed=True)

    def _execute_cleanup(self, payload, permanent_delete, create_restore_point, reviewed):
        pending_logs = []
        omitted_logs = 0
        last_flush = 0.0
        def flush_logs(force=False):
            nonlocal omitted_logs, last_flush
            if pending_logs and (force or time.monotonic() - last_flush >= .1):
                text = "\n".join(pending_logs)
                if omitted_logs:
                    text += "\n" + f"另有 {omitted_logs} 条记录，详见清理历史。"
                self.sig.clean_log.emit(text)
                pending_logs.clear()
                omitted_logs = 0
                last_flush = time.monotonic()
        def queue_log(message):
            nonlocal omitted_logs
            if len(pending_logs) < 50:
                pending_logs.append(str(message))
            else:
                omitted_logs += 1
            flush_logs()
        try:
            store = cleaner_core.current_store()
            with cleaner_core.JobLock(store.directory if store else app_root_dir()):
                self._try_rst(create_restore_point)
                self.sig.clean_prog.emit(0, len(payload["items"]) if reviewed else 0)
                execute = cleaner_core.execute_plan if reviewed else cleaner_core.clean_rules
                options = {} if reviewed else {"scan_protected": scan_protection()}
                result = execute(payload, cleaner_core.delete_reviewed_file, permanent_delete, self.stop,
                                 queue_log, scan_protection(deleting=True), self.sig.clean_prog.emit,
                                 recycle_batch=recycle_reviewed_batch, **options)
            flush_logs(True)
            retry = cleaner_core.failed_plan(result)
            if reviewed and "permanent" in payload:
                processed = {item["path"] for item in result["items"] if item["reason"] != "清理已停止"}
                retry["items"].extend(item for item in payload["items"] if item["path"] not in processed)
            self.cleanup_ready.emit(retry)
            incomplete = result.get("state") == "partial" or result["failed"]
            label = "已取消" if result["cancelled"] else "部分完成" if incomplete else "完成"
            self._task_status = label
            tr = self._task_text
            elapsed = result["finished"] - result["started"]
            delta = result["free_delta"]
            space = tr("可用空间增加 {size}" if delta >= 0 else "可用空间减少 {size}", size=human_size(abs(delta)))
            if not result["free_before"] or any(result["free_before"][drive] is None or result["free_after"][drive] is None
                                                for drive in result["free_before"]):
                space = tr("可用空间变化未知")
            message = tr("清理{label}：{action} {files} 个文件，失败 {failed}，跳过 {skipped}，{space}，耗时 {elapsed:.1f} 秒",
                         label=tr(label), action=tr("删除" if permanent_delete else "移入回收站"),
                         files=result["files_deleted"], failed=result["failed"], skipped=result["skipped"],
                         space=space, elapsed=elapsed)
            self.sig.clean_log.emit(tr("已处理逻辑体积 {size}", size=human_size(result["estimated_bytes"])))
            if retry["items"] and not self.stop.is_set():
                files = [item["path"] for item in retry["items"] if item["kind"] == "file"]
                apps = cleaner_core.locking_applications(files)
                if apps:
                    self.sig.clean_log.emit(tr("占用程序：{apps}", apps=", ".join(apps)))
                self.sig.clean_log.emit(tr("解决占用或权限问题后，可点击重试图标，或右键选择「重试失败项」。"))
            if self._refresh_groups and not self.stop.is_set():
                try:
                    if self._estimate_batches(self._refresh_groups):
                        self.sig.clean_log.emit(tr("部分项目未能刷新，请稍后重新估算。"))
                except Exception as exc:
                    self.sig.clean_log.emit(tr("刷新估算失败：{error}", error=format_exception_text(exc)))
            self.sig.clean_done.emit(message)
        except Exception as e:
            flush_logs(True)
            self._task_status = "失败"
            self.sig.clean_done.emit(self._task_text("清理失败：{error}", error=format_exception_text(e)))

    def _dedupe_rule_targets(self, rules):
        deduped = []
        seen = set()
        skipped = 0
        for entry in rules:
            key = make_rule_target_key(entry)
            if key and key in seen:
                skipped += 1
                continue
            if key:
                seen.add(key)
            deduped.append(entry)
        return deduped, skipped

    def _show_context_menu(self, pos):
        idx = self.tbl.indexAt(pos)
        if not idx.isValid():
            return
        row = self.tbl_model.row_at(idx.row())
        if not row:
            return
        raw = self.tbl_model._display_path(row)
        n = norm_path(raw)
        ex = bool(n) and os.path.exists(n)
        m = RoundMenu(parent=self)
        m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        for icon, text, callback in (
            (FIF.UNIT, "估算此项", lambda: self._start_estimate(single=row)),
            (FIF.SEARCH, "预览此项", lambda: self.do_preview(single=row)),
            (FIF.DELETE, "清理此项", lambda: self.do_clean(single=row)),
            (FIF.SYNC, "重试失败项", self.retry_failed),
        ):
            if text == "重试失败项" and not self._failed_plan:
                continue
            action = Action(icon, _runtime_tr(self, text))
            action.triggered.connect(callback)
            action.setEnabled(not self._busy)
            m.addAction(action)
        m.addSeparator()

        def _copy_path():
            QApplication.clipboard().setText(raw)
            InfoBar.success("复制成功", raw, orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP, duration=2000, parent=self.window())

        a1 = Action(FIF.COPY, "复制")
        a1.triggered.connect(_copy_path)
        a1.setEnabled(bool(raw))
        m.addAction(a1)
        m.addSeparator()
        a2 = Action(FIF.DOCUMENT, "打开")
        a2.triggered.connect(lambda: subprocess.Popen(["explorer", n]) if n else None)
        a2.setEnabled(ex and os.path.isfile(n))
        m.addAction(a2)
        a3 = Action(FIF.FOLDER, "定位")
        a3.triggered.connect(lambda: open_explorer(n))
        a3.setEnabled(ex)
        m.addAction(a3)
        add_exclusion_action(m, n, self)
        gp = self.tbl.viewport().mapToGlobal(pos)
        QTimer.singleShot(0, lambda: m.exec(gp, ani=False, aniType=MenuAnimationType.NONE))


def build_uninstall_leftover_keywords(app_name="", publisher="", install_dir=""):
    stop_words = {
        "the", "and", "for", "with", "setup", "update", "installer", "uninstall",
        "inc", "inc.", "ltd", "ltd.", "llc", "co", "co.", "corp", "corp.",
        "corporation", "company", "software", "technology", "technologies",
        "microsoft", "windows"
    }
    raw_values = [app_name, publisher, os.path.basename(norm_path(install_dir))]
    candidates = []

    def _add(text):
        value = str(text or "").strip().strip(".-_ ")
        if len(value) < 3:
            return
        lower = value.lower()
        if lower in stop_words:
            return
        if lower not in candidates:
            candidates.append(lower)

    for raw in raw_values:
        text = str(raw or "").strip()
        if not text:
            continue
        cleaned = re.sub(r"(?i)\b(inc\.?|ltd\.?|llc|corp\.?|corporation|company|software|technologies|technology)\b", " ", text)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        _add(cleaned)
        parts = [p for p in re.split(r"[^A-Za-z0-9\u4e00-\u9fff]+", cleaned) if p]
        for part in parts:
            _add(part)
        if len(parts) >= 2:
            _add(" ".join(parts[:2]))

    return candidates


class LeftoversDialog(MessageBoxBase):
    def __init__(self, parent, app_name, publisher, install_dir, uninst_reg):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.app_name = app_name
        self.publisher = publisher
        self.install_dir = install_dir
        self.uninst_reg = uninst_reg
        self.leftovers = {"files": [], "regs": [], "services": [], "tasks": []}
        self.risk_summary = {"normal": 0, "high": 0, "blocked": 0}
        
        self.customTitle = TitleLabel(f"发现 '{app_name}' 的残留痕迹")
        setFont(self.customTitle, 16, QFont.Weight.Bold)
        self.viewLayout.addWidget(self.customTitle)
        self.viewLayout.addSpacing(10) 

        self.tipLabel = CaptionLabel("高风险项默认未勾选，极高风险项已拦截并禁止强力删除")
        self.tipLabel.setWordWrap(True)
        self.tipLabel.setTextColor(QColor(128, 128, 128))
        self.viewLayout.addWidget(self.tipLabel)
        self.viewLayout.addSpacing(6)
        
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["残留项目", "路径"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setMinimumHeight(250)
        self.viewLayout.addWidget(self.tree)
        
        self.yesButton.setText("删除选中项")
        self.cancelButton.setText("取消")
        
        self.widget.setMinimumWidth(600)
        self._scan_leftovers()

    def _add_candidate(self, records, path, source="explicit"):
        text = str(path or "").strip()
        if not text:
            return
        existing = {str(item.get("path", "")).lower() for item in records if isinstance(item, dict)}
        if text.lower() in existing:
            return
        records.append({"path": text, "source": source})

    def _build_item_payload(self, category, raw_data, name, path, detail, source="explicit", service_kind=""):
        protection = classify_uninstall_leftover(
            category,
            name=name,
            path=path,
            detail=detail,
            source=source,
            service_kind=service_kind
        )
        self.risk_summary[protection["tier"]] = self.risk_summary.get(protection["tier"], 0) + 1
        return {
            "data": raw_data,
            "name": name,
            "path": path,
            "detail": detail,
            "source": source,
            "service_kind": service_kind,
            "protection": protection
        }

    def _make_child_item(self, parent_item, title, detail, payload):
        protection = payload["protection"]
        source_text = "关键词推断" if payload.get("source") == "keyword" else ""
        detail_parts = [detail]
        if source_text:
            detail_parts.append(source_text)
        if protection["reason"]:
            detail_parts.append(protection["reason"])
        display_title = title
        if protection["tier"] == "blocked":
            display_title = f"[已拦截] {title}"
        elif protection["tier"] == "high":
            display_title = f"[高风险] {title}"

        child = QTreeWidgetItem(parent_item, [display_title, " | ".join(part for part in detail_parts if part)])
        child.setToolTip(0, display_title)
        child.setToolTip(1, payload.get("path", "") or " | ".join(part for part in detail_parts if part))
        if protection["tier"] == "blocked":
            child.setFlags(child.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
        else:
            child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            child.setCheckState(0, Qt.CheckState.Checked if protection["default_checked"] else Qt.CheckState.Unchecked)
        return child
        
    def _scan_leftovers(self):
        paths_to_check = []
        if self.install_dir and os.path.exists(self.install_dir):
            self._add_candidate(paths_to_check, self.install_dir, source="explicit")
            
        app_data = os.environ.get("APPDATA", "")
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        prog_data = os.environ.get("PROGRAMDATA", "")
        
        keywords = build_uninstall_leftover_keywords(self.app_name, self.publisher, self.install_dir)
        for base in [app_data, local_app_data, prog_data]:
            if not base: continue
            for kw in keywords:
                guess = os.path.join(base, kw)
                if os.path.exists(guess):
                    self._add_candidate(paths_to_check, guess, source="keyword")

        startup_dirs = [
            os.path.join(app_data, r"Microsoft\Windows\Start Menu\Programs\Startup"),
            os.path.join(prog_data, r"Microsoft\Windows\Start Menu\Programs\Startup")
        ]
        for startup_dir in startup_dirs:
            if not startup_dir or not os.path.isdir(startup_dir):
                continue
            try:
                for name in os.listdir(startup_dir):
                    full_path = os.path.join(startup_dir, name)
                    lower_name = name.lower()
                    if any(kw in lower_name for kw in keywords):
                        self._add_candidate(paths_to_check, full_path, source="keyword")
            except Exception:
                pass
                    
        regs_to_check = []
        if self.uninst_reg:
            self._add_candidate(regs_to_check, self.uninst_reg, source="explicit")
        
        for base_key_str, hkey in [("HKCU\\Software", winreg.HKEY_CURRENT_USER), ("HKLM\\Software", winreg.HKEY_LOCAL_MACHINE)]:
            for kw in keywords:
                try:
                    with winreg.OpenKey(hkey, f"Software\\{kw}"):
                        self._add_candidate(regs_to_check, f"{base_key_str}\\{kw}", source="keyword")
                except OSError: pass

        services = scan_leftover_services(keywords, self.install_dir)
        tasks = scan_leftover_tasks(keywords, self.install_dir)
        self._populate_tree(paths_to_check, regs_to_check, services, tasks)

    def _populate_tree(self, files, regs, services, tasks):
        if files:
            f_root = QTreeWidgetItem(self.tree, ["文件与文件夹"])
            for f in files:
                path = str(f.get("path", "")) if isinstance(f, dict) else str(f)
                source = str(f.get("source", "explicit")) if isinstance(f, dict) else "explicit"
                item_type = "文件夹" if os.path.isdir(path) else "文件"
                payload = self._build_item_payload("file", path, item_type, path, path, source=source)
                child = self._make_child_item(f_root, item_type, path, payload)
                self.leftovers["files"].append((child, payload))
            f_root.setExpanded(True)
            
        if regs:
            r_root = QTreeWidgetItem(self.tree, ["注册表项"])
            for r in regs:
                path = str(r.get("path", "")) if isinstance(r, dict) else str(r)
                source = str(r.get("source", "explicit")) if isinstance(r, dict) else "explicit"
                payload = self._build_item_payload("reg", path, "注册表键", path, path, source=source)
                child = self._make_child_item(r_root, "注册表键", path, payload)
                self.leftovers["regs"].append((child, payload))
            r_root.setExpanded(True)

        if services:
            s_root = QTreeWidgetItem(self.tree, ["服务与驱动"])
            for service in services:
                detail = service["reg_path"]
                if service.get("image_path"):
                    detail = f'{service.get("kind", "服务")} | {service["image_path"]}'
                payload = self._build_item_payload(
                    "service",
                    service,
                    service.get("display", service.get("name", "服务")),
                    service.get("reg_path", ""),
                    detail,
                    service_kind=service.get("kind", "服务")
                )
                child = self._make_child_item(
                    s_root,
                    f'{service.get("kind", "服务")}：{service["display"]}',
                    detail,
                    payload
                )
                self.leftovers["services"].append((child, payload))
            s_root.setExpanded(True)

        if tasks:
            t_root = QTreeWidgetItem(self.tree, ["计划任务"])
            for task in tasks:
                detail = task.get("actions") or task["full_name"]
                payload = self._build_item_payload(
                    "task",
                    task,
                    task.get("name", "计划任务"),
                    task.get("full_name", ""),
                    detail
                )
                child = self._make_child_item(t_root, f'计划任务：{task["name"]}', detail, payload)
                self.leftovers["tasks"].append((child, payload))
            t_root.setExpanded(True)

    def get_selected_items(self):
        selected_high = 0

        def _collect(key):
            nonlocal selected_high
            results = []
            for item, payload in self.leftovers[key]:
                if item.checkState(0) != Qt.CheckState.Checked:
                    continue
                if payload["protection"]["tier"] == "high":
                    selected_high += 1
                results.append(payload["data"])
            return results

        return {
            "files": _collect("files"),
            "regs": _collect("regs"),
            "services": _collect("services"),
            "tasks": _collect("tasks"),
            "summary": {
                "normal": self.risk_summary.get("normal", 0),
                "high": self.risk_summary.get("high", 0),
                "blocked": self.risk_summary.get("blocked", 0),
                "selected_high": selected_high
            }
        }

class UninstallPage(DeferredPageMixin, ScrollArea):
    def __init__(self, sig, stop, parent=None):
        self.tbl = None
        self.tbl_model = None
        self.footer = None
        super().__init__(parent); self.sig=sig; self.stop=stop
        self._display_overflow_count = 0
        self._init_deferred_stages("heavy", "footer")
        self.view=QWidget(); self.setWidget(self.view); self.setWidgetResizable(True); self.setObjectName("uninstallPage"); self.enableTransparentBackground()
        v=QVBoxLayout(self.view); v.setContentsMargins(28,12,28,20); v.setSpacing(8)
        v.addLayout(make_title_row(FIF.APPLICATION, "应用强力卸载"))
        v.addWidget(CaptionLabel("标准卸载后自动扫描残留，或直接强力摧毁顽固软件的目录与注册表"))

        search_layout = QHBoxLayout()
        self.search_input = SearchLineEdit()
        self.search_input.setPlaceholderText("搜索软件名称或发布者...")
        self.search_input.setFixedWidth(300)
        self.search_input.textChanged.connect(self._filter_table)
        search_layout.addWidget(self.search_input)
        search_layout.addSpacing(10)
        self.chk_silent = CheckBox("优先静默卸载")
        self.chk_silent.setToolTip("优先尝试 MSI、Inno、NSIS、InstallShield、Squirrel、Burn/WiX 等常见静默卸载参数")
        search_layout.addWidget(self.chk_silent)
        search_layout.addSpacing(10)
        search_layout.addWidget(CaptionLabel("超时(分钟):"))
        self.sp_timeout = SpinBox()
        self.sp_timeout.setRange(1, 120)
        self.sp_timeout.setValue(20)
        self.sp_timeout.setFixedWidth(150)
        search_layout.addWidget(self.sp_timeout)
        search_layout.addStretch()
        v.addLayout(search_layout)

        self._heavy_holder = QWidget(self.view)
        self._heavy_layout = QVBoxLayout(self._heavy_holder)
        self._heavy_layout.setContentsMargins(0, 0, 0, 0)
        self._heavy_layout.setSpacing(8)
        v.addWidget(self._heavy_holder, 1)
        self.loading = CaptionLabel("正在准备卸载页面内容...")
        self.loading.setTextColor(QColor(128, 128, 128))
        self.loading.setWordWrap(True)
        self._heavy_layout.addWidget(self.loading)

    def _ensure_content(self, immediate=False, skip_footer=False):
        self._ensure_heavy_content(immediate=immediate, skip_footer=skip_footer)

    def prepare_lightweight(self):
        self._ensure_content(immediate=True, skip_footer=True)

    def _ensure_heavy_content(self, immediate=False, skip_footer=False):
        if self._stage_ready("heavy"):
            if not skip_footer:
                self._ensure_footer_content(immediate=immediate)
            return
        if not self._ensure_stage(
            "heavy",
            immediate=immediate,
            delay=25,
            on_ready=lambda: self._finish_heavy_content_init(skip_footer=skip_footer),
        ):
            return

    def _finish_heavy_content_init(self, skip_footer=False):
        self.loading.hide()

        self.tbl = TableView()
        self.tbl_model = UninstallTableModel(self.tbl)
        self.tbl.setModel(self.tbl_model)
        style_table(self.tbl)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setWordWrap(False)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.tbl.setColumnWidth(0, 44)
        self.tbl.setColumnWidth(1, 70)
        self.tbl.setColumnWidth(2, 245)
        self.tbl.setColumnWidth(3, 100)
        self.tbl.setColumnWidth(4, 180)
        self.tbl.setColumnHidden(6, True)
        self.tbl_model.dataChanged.connect(self._on_model_data_changed)
        self.tbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._show_context_menu)
        self.tbl.verticalScrollBar().valueChanged.connect(lambda _: self._update_visible_icon_rows())
        self.tbl.verticalScrollBar().rangeChanged.connect(lambda *_: self._update_visible_icon_rows())
        self.tbl.viewport().installEventFilter(self)
        self._heavy_layout.addWidget(self.tbl, 1)

        br=QHBoxLayout(); br.setSpacing(8)
        b1=PushButton(FIF.SYNC,"刷新列表"); b1.setFixedHeight(30); b1.clicked.connect(self.do_scan); br.addWidget(b1)
        br.addStretch()
        b2=PushButton(FIF.REMOVE,"标准卸载"); b2.setFixedHeight(30); b2.clicked.connect(self.do_std_uninstall); br.addWidget(b2)
        b3=PrimaryPushButton(FIF.DELETE,"强力卸载"); b3.setFixedHeight(30); b3.clicked.connect(self.do_force_uninstall); br.addWidget(b3)
        self._heavy_layout.addLayout(br)

        if not skip_footer:
            self._ensure_footer_content(immediate=False)

    def _ensure_footer_content(self, immediate=False):
        if self._stage_ready("footer"):
            return
        self._ensure_stage("footer", immediate=immediate, delay=20, on_ready=self._finish_footer_content_init)

    def _finish_footer_content_init(self):
        self.footer = PageFooterWidget()
        self._heavy_layout.addWidget(self.footer)

    def showEvent(self, event):
        super().showEvent(event)
        self._ensure_content(immediate=False)

    @property
    def pb(self):
        self._ensure_footer_content(immediate=True)
        return self.footer.pb
    @property
    def sl(self):
        self._ensure_footer_content(immediate=True)
        return self.footer.sl
    @property
    def log(self):
        self._ensure_footer_content(immediate=True)
        return self.footer.log

    def reset_result_view(self):
        self._ensure_heavy_content(immediate=True)
        self._display_overflow_count = 0
        self.tbl_model.clear()

    def _filter_table(self, text):
        if self.tbl_model is None or self.tbl is None:
            return
        search_str = text.lower()
        for r in range(self.tbl_model.rowCount()):
            row = self.tbl_model.row_at(r) or {}
            name = str(row.get("name", "")).lower()
            publisher = str(row.get("publisher", "")).lower()
            match = search_str in name or search_str in publisher
            self.tbl.setRowHidden(r, not match)

    def add_result_rows(self, rows):
        self._ensure_heavy_content(immediate=True)
        if not rows:
            return
        remaining = max(0, UNINSTALL_TABLE_MAX_ROWS - self.tbl_model.rowCount())
        accepted = rows[:remaining]
        overflow = len(rows) - len(accepted)
        if overflow > 0:
            self._display_overflow_count += overflow
        if accepted:
            self.tbl_model.add_rows(accepted)
        self._filter_table(self.search_input.text())
        QTimer.singleShot(0, self._update_visible_icon_rows)

    def _on_model_data_changed(self, top_left, bottom_right, roles):
        return

    def eventFilter(self, watched, event):
        if self.tbl is not None and watched is self.tbl.viewport() and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            QTimer.singleShot(0, self._update_visible_icon_rows)
        return super().eventFilter(watched, event)

    def _update_visible_icon_rows(self):
        if self.tbl is None or self.tbl_model is None:
            return
        if self.tbl_model.rowCount() <= 0:
            self.tbl_model.set_visible_row_range(0, -1)
            return
        first_index = self.tbl.indexAt(QPoint(8, 8))
        last_index = self.tbl.indexAt(QPoint(8, max(8, self.tbl.viewport().height() - 8)))
        first_row = first_index.row() if first_index.isValid() else 0
        last_row = last_index.row() if last_index.isValid() else self.tbl_model.rowCount() - 1
        self.tbl_model.set_visible_row_range(first_row, last_row)

    def _show_context_menu(self, pos):
        self._ensure_heavy_content(immediate=True)
        idx = self.tbl.indexAt(pos)
        if not idx.isValid():
            return
        row = self.tbl_model.row_at(idx.row())
        if not row:
            return
        raw = row.get("location", "")
        n = norm_path(raw)
        ex = bool(n) and os.path.exists(n)
        m = RoundMenu(parent=self)
        m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        def _copy_path():
            QApplication.clipboard().setText(raw)
            InfoBar.success("复制成功", raw, orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP, duration=2000, parent=self.window())

        a1 = Action(FIF.COPY, "复制")
        a1.triggered.connect(_copy_path)
        a1.setEnabled(bool(raw))
        m.addAction(a1)
        m.addSeparator()
        a2 = Action(FIF.DOCUMENT, "打开")
        a2.triggered.connect(lambda: subprocess.Popen(["explorer", n]) if n else None)
        a2.setEnabled(ex and os.path.isfile(n))
        m.addAction(a2)
        a3 = Action(FIF.FOLDER, "定位")
        a3.triggered.connect(lambda: open_explorer(n))
        a3.setEnabled(ex)
        m.addAction(a3)
        add_exclusion_action(m, n, self)
        gp = self.tbl.viewport().mapToGlobal(pos)
        QTimer.singleShot(0, lambda: m.exec(gp, ani=False, aniType=MenuAnimationType.NONE))

    def do_scan(self):
        self._ensure_heavy_content(immediate=True)
        def _prep():
            self.sig.uninst_clr.emit(); self.sig.uninst_log.emit("开始扫描系统软件列表...")
        start_page_worker(self, self._scan_w, before_start=_prep)

    def _scan_w(self):
        t0 = time.time()
        unique, scan_errors, error_count = scan_installed_software_entries(self.stop)
        if self.stop.is_set():
            self.sig.uninst_done.emit(f"扫描已取消，耗时 {time.time()-t0:.1f} 秒")
            return

        user_count = 0
        system_count = 0
        total_found = len(unique)
        batch = []
        for item in unique:
            if item["category"] == "系统":
                system_count += 1
            else:
                user_count += 1
            batch.append(item)
            if len(batch) >= UI_BATCH_CHUNK:
                self.sig.uninst_add_batch.emit(batch[:])
                batch.clear()

        if batch:
            self.sig.uninst_add_batch.emit(batch[:])
            batch.clear()

        if error_count:
            emit_error_summary(self.sig.uninst_log.emit, "扫描异常", scan_errors, error_count)
        unique.clear()
        self.sig.uninst_done.emit(f"成功扫描出 {total_found} 个软件（用户 {user_count}，系统 {system_count}），耗时 {time.time()-t0:.1f} 秒")

    def _get_checked_rows_data(self):
        self._ensure_heavy_content(immediate=True)
        rows = []
        for r in range(self.tbl_model.rowCount()):
            row = self.tbl_model.row_at(r)
            if not row or not row.get("checked") or self.tbl.isRowHidden(r):
                continue
            nm = row.get("name", "")
            pub = row.get("publisher", "")
            loc = row.get("location", "")
            cmd = row.get("cmd", "")
            quiet_cmd = row.get("quiet_cmd", "")
            reg = row.get("reg", "")
            meta = {
                "category": row.get("category", "用户"),
                "is_risky": bool(row.get("is_risky", False)),
                "risk_kind": row.get("risk_kind", ""),
                "risk_reason": row.get("risk_reason", "")
            }
            rows.append({
                "row": r,
                "name": nm,
                "publisher": pub,
                "location": loc,
                "cmd": cmd,
                "quiet_cmd": quiet_cmd,
                "reg": reg,
                "category": meta.get("category", "用户"),
                "is_risky": bool(meta.get("is_risky", False)),
                "risk_kind": meta.get("risk_kind", ""),
                "risk_reason": meta.get("risk_reason", "")
            })
        return rows

    def _confirm_risky_selection(self, data, action_text):
        risky_items = [item for item in data if item.get("is_risky")]
        if not risky_items:
            return True

        critical_items = [item for item in risky_items if item.get("risk_kind") == "critical"]
        system_items = [item for item in risky_items if item.get("risk_kind") == "system"]
        impact_items = [item for item in risky_items if item.get("risk_kind") not in {"system", "critical"}]
        lines = ["本次勾选项目中包含高风险卸载项"]

        if critical_items:
            lines.append("")
            lines.append(f"极高风险组件：{len(critical_items)} 项")
            lines.extend(f"- {item['name']}" for item in critical_items[:5])
            if len(critical_items) > 5:
                lines.append(f"- 另有 {len(critical_items) - 5} 项未展开")

        if system_items:
            lines.append("")
            lines.append(f"系统软件/组件：{len(system_items)} 项")
            lines.extend(f"- {item['name']}" for item in system_items[:5])
            if len(system_items) > 5:
                lines.append(f"- 另有 {len(system_items) - 5} 项未展开")

        if impact_items:
            lines.append("")
            lines.append(f"可能影响系统的软件：{len(impact_items)} 项")
            lines.extend(f"- {item['name']}" for item in impact_items[:5])
            if len(impact_items) > 5:
                lines.append(f"- 另有 {len(impact_items) - 5} 项未展开")

        lines.append("")
        lines.append(f"继续{action_text}可能导致驱动、运行库、浏览器内核、安全防护或其他依赖组件异常是否继续？")
        return MessageBox("风险提示", "\n".join(lines), self.window()).exec()

    def _confirm_leftover_protection_summary(self, app_name, picked):
        summary = picked.get("summary", {}) if isinstance(picked, dict) else {}
        selected_high = int(summary.get("selected_high", 0) or 0)
        blocked = int(summary.get("blocked", 0) or 0)
        if selected_high <= 0 and blocked <= 0:
            return True

        lines = [f"'{app_name}' 的残留项中包含受保护内容"]
        if selected_high > 0:
            lines.append("")
            lines.append(f"- 你手动勾选了 {selected_high} 个高风险残留项")
        if blocked > 0:
            lines.append("")
            lines.append(f"- 另有 {blocked} 个极高风险残留项已被拦截，不会进入强力删除")
        lines.append("")
        lines.append("继续仅会删除你当前勾选的项目。是否继续？")
        return MessageBox("分级保护确认", "\n".join(lines), self.window()).exec()

    def do_std_uninstall(self):
        data = self._get_checked_rows_data()
        if not data:
            self.sig.uninst_log.emit("请先勾选至少一个要卸载的软件！"); return
        if not self._confirm_risky_selection(data, "标准卸载"):
            self.sig.uninst_log.emit("已取消高风险标准卸载操作")
            return
        start_page_worker(
            self,
            self._std_uninstall_w,
            args=(data, self.chk_silent.isChecked(), self.sp_timeout.value() * 60),
        )

    @cleaner_core.tracked_operation("应用标准卸载")
    def _std_uninstall_w(self, data, prefer_silent=False, timeout_sec=1200):
        t0 = time.time()
        ok = fl = sk = 0
        tot = len(data)
        for i, item in enumerate(data, 1):
            r = item["row"]; nm = item["name"]; pub = item["publisher"]; loc = item["location"]; cmd = item["cmd"]; quiet_cmd = item.get("quiet_cmd", ""); reg = item["reg"]
            if self.stop.is_set():
                self.sig.uninst_done.emit(f"标准卸载已取消：成功 {ok}，失败 {fl}，跳过 {sk}，耗时 {time.time()-t0:.1f} 秒")
                return

            if not cmd and not quiet_cmd:
                self.sig.uninst_log.emit(f"[标准卸载] 跳过 {nm}：未提供卸载命令，请改用强力卸载")
                sk += 1
                self.sig.uninst_prog.emit(i, tot)
                continue

            state, _ = run_uninstall_command(
                nm,
                cmd,
                quiet_command=quiet_cmd,
                prefer_silent=prefer_silent,
                timeout_sec=timeout_sec,
                log_fn=self.sig.uninst_log.emit,
                prefix="[标准卸载]"
            )
            try:
                if state == "skipped":
                    sk += 1
                    self.sig.uninst_prog.emit(i, tot)
                    continue
                if state != "ok":
                    fl += 1
                    self.sig.uninst_prog.emit(i, tot)
                    continue

                ok += 1
                verify_ok, verify_msgs = evaluate_uninstall_result(nm, loc, reg)
                for msg in verify_msgs:
                    self.sig.uninst_log.emit(msg)
                if not verify_ok:
                    self.sig.uninst_log.emit(f"[标准卸载] {nm} 仍检测到残留，可继续深度扫描清理")

                # 串行等待用户处理"是否扫描残留"的弹窗，避免多选时上下文错位
                self._current_uninstalling = (r, nm, pub, loc, reg)
                self._leftover_prompt_result = None
                self._leftover_prompt_done = threading.Event()
                self._leftover_prompt_done.clear()
                invoked = QMetaObject.invokeMethod(self, "prompt_leftover_scan", Qt.ConnectionType.QueuedConnection)
                if not invoked:
                    self.sig.uninst_log.emit(f"[标准卸载] 无法调起残留扫描确认，已跳过: {nm}")
                    self._current_uninstalling = None
                    self._leftover_prompt_done.set()
                elif not self._leftover_prompt_done.wait(timeout=LEFTOVER_PROMPT_TIMEOUT_SEC):
                    self.sig.uninst_log.emit(f"[标准卸载] 等待残留扫描确认超时，已跳过: {nm}")
                    self._current_uninstalling = None
                    self._leftover_prompt_done.set()
                else:
                    picked = self._leftover_prompt_result
                    if picked:
                        summary = self._force_uninst_w(
                            picked.get("files", []),
                            picked.get("regs", []),
                            picked.get("services", []),
                            picked.get("tasks", []),
                            emit_done=False,
                        )
                        if summary:
                            self.sig.uninst_log.emit(summary)
            except Exception as e:
                fl += 1
                self.sig.uninst_log.emit(f"[标准卸载] 启动失败: {nm} -> {e}")

            self.sig.uninst_prog.emit(i, tot)

        self.sig.uninst_done.emit(f"标准卸载流程结束：成功 {ok}，失败 {fl}，跳过 {sk}，耗时 {time.time()-t0:.1f} 秒")

    def _verify_uninstall_result(self, app_name, install_dir, reg_path):
        return _verify_uninstall_result_messages(app_name, install_dir, reg_path)

    @Slot()
    def prompt_leftover_scan(self):
        if not hasattr(self, "_current_uninstalling") or not self._current_uninstalling:
            if hasattr(self, "_leftover_prompt_done"):
                self._leftover_prompt_done.set()
            return
        r, nm, pub, loc, reg = self._current_uninstalling
        if MessageBox("卸载程序已退出", f"标准卸载流程已结束是否立刻进行深度扫描，清理 '{nm}' 可能遗留的注册表和文件残留？", self.window()).exec():
            self._leftover_prompt_result = self._trigger_leftover_scan(r, nm, pub, loc, reg)
        self._current_uninstalling = None
        if hasattr(self, "_leftover_prompt_done"):
            self._leftover_prompt_done.set()

    def do_force_uninstall(self):
        data = self._get_checked_rows_data()
        if not data:
            self.sig.uninst_log.emit("请先勾选目标软件！"); return
        blocked_apps = [item for item in data if item.get("risk_kind") == "critical"]
        if blocked_apps:
            names = "\n".join(f"- {item['name']}" for item in blocked_apps[:8])
            if len(blocked_apps) > 8:
                names += f"\n- 另有 {len(blocked_apps) - 8} 项未展开"
            MessageBox(
                "已拦截",
                "以下项目疑似 BitLocker、TPM 或磁盘加密关键组件，已禁止强力卸载：\n\n"
                f"{names}\n\n如需处理，请优先使用标准卸载，并确认已备份恢复密钥。",
                self.window()
            ).exec()
            self.sig.uninst_log.emit(f"[分级保护] 已拦截 {len(blocked_apps)} 个极高风险强力卸载项")
            data = [item for item in data if item.get("risk_kind") != "critical"]
            if not data:
                return
        if not self._confirm_risky_selection(data, "强力卸载"):
            self.sig.uninst_log.emit("已取消高风险强力卸载操作")
            return

        start_page_worker(
            self,
            self._force_uninstall_flow_w,
            args=(data, self.chk_silent.isChecked(), self.sp_timeout.value() * 60),
        )

    @cleaner_core.tracked_operation("应用强力卸载")
    def _force_uninstall_flow_w(self, data, prefer_silent=False, timeout_sec=1200):
        t0 = time.time()
        all_files, all_regs = [], []
        all_services, all_tasks = [], []
        chosen_apps = 0
        uninstall_ok = uninstall_failed = uninstall_skipped = 0
        for item in data:
            if self.stop.is_set():
                self.sig.uninst_done.emit(f"强力卸载已取消：已处理 {chosen_apps} 个软件，耗时 {time.time()-t0:.1f} 秒")
                return
            nm = item["name"]; pub = item["publisher"]; loc = item["location"]; reg = item["reg"]
            cmd = item.get("cmd", ""); quiet_cmd = item.get("quiet_cmd", "")

            if cmd or quiet_cmd:
                self.sig.uninst_log.emit(f"[强力卸载] 先调用卸载器: {nm}")
                state, _ = run_uninstall_command(
                    nm,
                    cmd,
                    quiet_command=quiet_cmd,
                    prefer_silent=prefer_silent,
                    timeout_sec=timeout_sec,
                    log_fn=self.sig.uninst_log.emit,
                    prefix="[强力卸载]"
                )
                if state == "ok":
                    uninstall_ok += 1
                    for msg in evaluate_uninstall_result(nm, loc, reg)[1]:
                        self.sig.uninst_log.emit(msg)
                elif state == "skipped":
                    uninstall_skipped += 1
                else:
                    uninstall_failed += 1
                    self.sig.uninst_log.emit(f"[强力卸载] 卸载器未成功完成，将继续尝试扫描并清理残留: {nm}")
            else:
                uninstall_skipped += 1
                self.sig.uninst_log.emit(f"[强力卸载] {nm} 未提供卸载命令，将直接扫描残留")

            picked = self._request_leftover_pick(nm, pub, loc, reg)
            if picked is None:
                continue
            del_files = picked["files"]; del_regs = picked["regs"]
            del_services = picked["services"]; del_tasks = picked["tasks"]
            if not del_files and not del_regs and not del_services and not del_tasks:
                continue
            chosen_apps += 1
            all_files.extend(del_files)
            all_regs.extend(del_regs)
            all_services.extend(del_services)
            all_tasks.extend(del_tasks)

        if chosen_apps == 0:
            self.sig.uninst_done.emit(
                f"强力卸载流程结束：卸载器成功 {uninstall_ok}，失败 {uninstall_failed}，跳过 {uninstall_skipped}；未选择任何残留项，耗时 {time.time()-t0:.1f} 秒"
            )
            return

        # 去重并保持顺序，避免重复删除同一路径/注册表键
        all_files = list(dict.fromkeys(all_files))
        all_regs = list(dict.fromkeys(all_regs))
        all_services = list({service["name"].lower(): service for service in all_services}.values())
        all_tasks = list({task["full_name"].lower(): task for task in all_tasks}.values())
        self.sig.uninst_log.emit(
            f"[强力清除] 批量任务已确认：软件 {chosen_apps} 个，卸载器成功 {uninstall_ok}，失败 {uninstall_failed}，跳过 {uninstall_skipped}；文件/目录 {len(all_files)} 项，注册表 {len(all_regs)} 项，服务 {len(all_services)} 项，计划任务 {len(all_tasks)} 项"
        )
        self._force_uninst_w(all_files, all_regs, all_services, all_tasks)

    def _request_leftover_pick(self, nm, pub, loc, reg):
        return self._invoke_ui_request(
            "_prompt_leftover_pick",
            "_leftover_pick_payload",
            (nm, pub, loc, reg),
            "_leftover_pick_result",
            "_leftover_pick_done",
            LEFTOVER_PROMPT_TIMEOUT_SEC,
            f"[强力卸载] 等待残留选择超时，已跳过: {nm}",
        )

    def _invoke_ui_request(self, slot_name, payload_attr, payload, result_attr, done_attr, timeout_sec, timeout_message):
        setattr(self, payload_attr, payload)
        setattr(self, result_attr, None)
        done = threading.Event()
        setattr(self, done_attr, done)
        invoked = QMetaObject.invokeMethod(self, slot_name, Qt.ConnectionType.QueuedConnection)
        if not invoked:
            self.sig.uninst_log.emit(f"[UI] 无法调起请求: {slot_name}")
            return None
        if not done.wait(timeout=timeout_sec):
            self.sig.uninst_log.emit(timeout_message)
            return None
        return getattr(self, result_attr, None)

    @Slot()
    def _prompt_leftover_pick(self):
        try:
            nm, pub, loc, reg = self._leftover_pick_payload
            picked = self._pick_leftovers(nm, pub, loc, reg)
            if picked is not None and not self._confirm_leftover_protection_summary(nm, picked):
                self.sig.uninst_log.emit(f"[分级保护] 已取消 {nm} 的高风险残留强力清理")
                picked = None
            self._leftover_pick_result = picked
        finally:
            if hasattr(self, "_leftover_pick_done"):
                self._leftover_pick_done.set()

    def _pick_leftovers(self, nm, pub, loc, reg):
        dialog = LeftoversDialog(self.window(), nm, pub, loc, reg)
        if dialog.tree.topLevelItemCount() == 0:
            InfoBar.success("扫描完毕", f"未发现 '{nm}' 的明显残留", parent=self.window())
            return {"files": [], "regs": [], "services": [], "tasks": []}
        if not dialog.exec():
            return None
        return dialog.get_selected_items()

    def _trigger_leftover_scan(self, r, nm, pub, loc, reg):
        picked = self._pick_leftovers(nm, pub, loc, reg)
        if picked is None:
            return None
        if not self._confirm_leftover_protection_summary(nm, picked):
            self.sig.uninst_log.emit(f"[分级保护] 已取消 {nm} 的高风险残留强力清理")
            return None
        del_files = picked["files"]; del_regs = picked["regs"]
        del_services = picked["services"]; del_tasks = picked["tasks"]
        if not del_files and not del_regs and not del_services and not del_tasks:
            return None
        self.sig.uninst_log.emit(f"[强力清除] 开始清理 {nm} 的残留...")
        return picked

    @cleaner_core.tracked_operation("应用残留清理")
    def _force_uninst_w(self, files, regs, services=None, tasks=None, emit_done=True):
        t0 = time.time()
        lf = lambda s: self.sig.uninst_log.emit(s)
        services = services or []
        tasks = tasks or []

        stats = {
            "services": {"label": "服务", "ok": 0, "fail": 0, "total": len(services)},
            "tasks": {"label": "计划任务", "ok": 0, "fail": 0, "total": len(tasks)},
            "regs": {"label": "注册表", "ok": 0, "fail": 0, "total": len(regs)},
            "files": {"label": "文件/目录", "ok": 0, "fail": 0, "total": len(files)},
        }
        kill_targets = [f for f in files if os.path.isdir(f)]
        current_stage = "准备"

        def _build_summary(cancelled=False):
            parts = []
            for key in ("services", "tasks", "regs", "files"):
                item = stats[key]
                parts.append(f"{item['label']} 成功 {item['ok']}/{item['total']}，失败 {item['fail']}")
            prefix = "强力清理已取消" if cancelled else "强力清理完成"
            suffix = f"，中断于{current_stage}" if cancelled else ""
            return f"{prefix}：{'；'.join(parts)}{suffix}，耗时 {time.time()-t0:.1f} 秒"

        def _finish(cancelled=False):
            summary = _build_summary(cancelled=cancelled)
            if emit_done:
                self.sig.uninst_done.emit(summary)
            return summary

        def _check_stop():
            if self.stop.is_set():
                return _finish(cancelled=True)
            return ""

        stopped_summary = _check_stop()
        if stopped_summary:
            return stopped_summary

        current_stage = "进程解除锁定"
        for install_dir in kill_targets:
            stopped_summary = _check_stop()
            if stopped_summary:
                return stopped_summary
            kill_app_processes(install_dir, lf)
            time.sleep(0.5)

        current_stage = "服务删除"
        for service in services:
            stopped_summary = _check_stop()
            if stopped_summary:
                return stopped_summary
            if delete_service_entry(service.get("name", ""), service.get("reg_path", ""), lf):
                stats["services"]["ok"] += 1
            else:
                stats["services"]["fail"] += 1

        current_stage = "计划任务删除"
        for task in tasks:
            stopped_summary = _check_stop()
            if stopped_summary:
                return stopped_summary
            if delete_scheduled_task(task.get("full_name", ""), lf):
                stats["tasks"]["ok"] += 1
            else:
                stats["tasks"]["fail"] += 1

        current_stage = "注册表删除"
        for reg_path in regs:
            stopped_summary = _check_stop()
            if stopped_summary:
                return stopped_summary
            if force_delete_registry(reg_path, lf) in {"deleted", "missing"}:
                stats["regs"]["ok"] += 1
            else:
                stats["regs"]["fail"] += 1

        current_stage = "文件删除"
        for file_path in files:
            stopped_summary = _check_stop()
            if stopped_summary:
                return stopped_summary
            if delete_path(file_path, True, lf):
                stats["files"]["ok"] += 1
                self.sig.uninst_log.emit(f"[强删文件] 成功移除: {file_path}")
            else:
                stats["files"]["fail"] += 1
                self.sig.uninst_log.emit(f"[强删文件] 失败(可能仍有驱动级锁定): {file_path}")

        return _finish(cancelled=False)

class BigFilePage(DeferredPageMixin, ScrollArea):
    def __init__(self, sig, stop, parent=None):
        super().__init__(parent); self.sig=sig; self.stop=stop
        self._init_deferred_stages("content", "heavy", "footer")
        self.view=QWidget(); self.setWidget(self.view); self.setWidgetResizable(True); self.setObjectName("bigFilePage"); self.enableTransparentBackground()
        v=QVBoxLayout(self.view); v.setContentsMargins(28,12,28,20); v.setSpacing(8)
        self.root = v
        self._disk_threads = 4; self._disk_type = "检测中..."; self.lbl_disk = CaptionLabel("类型：检测中...  线程：4")
        self.lbl_disk.setTextColor(QColor(128, 128, 128))
        self.lbl_disk.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_disk.setContentsMargins(0, 0, 0, 0)

        title_row = make_title_row(FIF.ZOOM, "大文件扫描")
        title_row.insertWidget(2, self.lbl_disk, 0, Qt.AlignmentFlag.AlignBottom)
        v.addLayout(title_row)
        
        self.drive_sel = DriveSelector(default_checked={"C:\\"}, parent=self)
        dl = QHBoxLayout(); dl.setSpacing(10); dl.addWidget(StrongBodyLabel("选择范围:"))
        dl.addWidget(self.drive_sel)
        dl.addStretch(); v.addLayout(dl)

        self.sig.disk_ready.connect(self._on_disk_ready)

        pr=QHBoxLayout(); pr.setSpacing(10); pr.addWidget(CaptionLabel("最小文件MB:"))
        self.sp_mb=SpinBox(); self.sp_mb.setRange(50,10240); self.sp_mb.setValue(500); self.sp_mb.setFixedWidth(150); pr.addWidget(self.sp_mb)
        pr.addWidget(CaptionLabel("扫描上限:")); self.sp_mx=SpinBox(); self.sp_mx.setRange(50,2000); self.sp_mx.setValue(200); self.sp_mx.setFixedWidth(150); pr.addWidget(self.sp_mx)
        self.cb_sort = ComboBox()
        self.cb_sort.addItems(["默认顺序", "按文件名", "按大小", "按路径"])
        self.cb_sort.setFixedWidth(120)
        self.cb_sort.currentIndexChanged.connect(self._apply_sort)
        pr.addWidget(self.cb_sort)
        self.chk_skip_special=CheckBox("跳过系统/虚拟机大文件"); self.chk_skip_special.setChecked(True); self.chk_skip_special.setToolTip("跳过分页/休眠/内存转储以及常见虚拟机磁盘镜像")
        pr.addWidget(self.chk_skip_special)
        self.chk_perm=CheckBox("永久删除"); self.chk_perm.setChecked(True); pr.addWidget(self.chk_perm); pr.addStretch(); v.addLayout(pr)
        self.content_holder = QWidget(self.view)
        self.content_layout = QVBoxLayout(self.content_holder)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(8)
        v.addWidget(self.content_holder, 1)
        self.loading = CaptionLabel("正在准备大文件扫描内容...")
        self.loading.setTextColor(QColor(128, 128, 128))
        self.loading.setWordWrap(True)
        self.content_layout.addWidget(self.loading)

        self.tbl = None
        self.tbl_model = None
        self.btn_sel_all = None
        self.footer = None

    def _ensure_content(self, immediate=False, skip_heavy=False):
        if self._stage_ready("content"):
            if not skip_heavy:
                self._ensure_heavy_content(immediate=immediate)
            return
        if not self._ensure_stage(
            "content",
            immediate=immediate,
            delay=0,
            on_ready=lambda: self._finish_content_init(skip_heavy=skip_heavy),
        ):
            return
        if not skip_heavy:
            self._ensure_heavy_content(immediate=immediate)

    def _finish_content_init(self, skip_heavy=False):
        if not skip_heavy:
            self._ensure_heavy_content(immediate=False)

    def prepare_lightweight(self):
        self._ensure_content(immediate=True, skip_heavy=True)

    def _ensure_heavy_content(self, immediate=False):
        if self._stage_ready("heavy"):
            self._ensure_footer_content(immediate=immediate)
            return
        if not self._ensure_stage("heavy", immediate=immediate, delay=25, on_ready=self._finish_heavy_content_init):
            return

    def _finish_heavy_content_init(self):
        self.loading.hide()

        self.tbl = TableView()
        self.tbl_model = BigFileTableModel(self.tbl)
        self.tbl.setModel(self.tbl_model)
        style_table(self.tbl)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setWordWrap(False)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl.setColumnWidth(0, 44)
        self.tbl.setColumnWidth(1, 240)
        self.tbl.setColumnWidth(2, 120)
        self.tbl_model.dataChanged.connect(self._on_model_data_changed)
        self.tbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._show_context_menu)
        self.content_layout.addWidget(self.tbl, 1)

        br=QHBoxLayout(); br.setSpacing(8)
        b1=PrimaryPushButton(FIF.SEARCH,"扫描"); b1.setFixedHeight(30); b1.clicked.connect(self.do_scan); br.addWidget(b1)

        self.btn_sel_all = PushButton(FIF.ACCEPT, "全选"); self.btn_sel_all.setFixedHeight(30)
        self.btn_sel_all.clicked.connect(self.toggle_sel_all); br.addWidget(self.btn_sel_all)

        b3=PushButton(FIF.DELETE,"删除已勾选"); b3.setFixedHeight(30); b3.clicked.connect(self.do_del); br.addWidget(b3)
        b4=PushButton(FIF.CANCEL,"停止"); b4.setFixedHeight(30); b4.clicked.connect(self._stop_current); br.addWidget(b4)
        br.addStretch(); self.content_layout.addLayout(br)
        self._sync_select_all_button()
        self._ensure_footer_content(immediate=False)

    def _ensure_footer_content(self, immediate=False):
        if self._stage_ready("footer"):
            return
        self._ensure_stage("footer", immediate=immediate, delay=20, on_ready=self._finish_footer_content_init)

    def _finish_footer_content_init(self):
        self.footer = PageFooterWidget()
        self.content_layout.addWidget(self.footer)

    def showEvent(self, event):
        super().showEvent(event)
        self._ensure_content(immediate=False)
        host = self.window()
        if self._disk_type in {"检测中...", "Unknown"} and hasattr(host, "_request_disk_detect"):
            try:
                host._request_disk_detect(force=True)
            except Exception:
                pass

    @property
    def pb(self):
        self._ensure_footer_content(immediate=True)
        return self.footer.pb
    @property
    def sl(self):
        self._ensure_footer_content(immediate=True)
        return self.footer.sl
    @property
    def log(self):
        self._ensure_footer_content(immediate=True)
        return self.footer.log

    def toggle_sel_all(self):
        self._ensure_heavy_content(immediate=True)
        all_checked = self.tbl_model.all_checked()
        self.tbl_model.set_all_checked(not all_checked)
        self._sync_select_all_button()

    def _sync_select_all_button(self):
        if self.btn_sel_all is None or self.tbl_model is None:
            return
        if self.tbl_model.all_checked():
            self.btn_sel_all.setText("取消全选")
            self.btn_sel_all.setIcon(FIF.CLOSE)
        else:
            self.btn_sel_all.setText("全选")
            self.btn_sel_all.setIcon(FIF.ACCEPT)

    def _on_model_data_changed(self, top_left, bottom_right, roles):
        if not roles or Qt.ItemDataRole.CheckStateRole in roles:
            self._sync_select_all_button()

    def _on_disk_ready(self, dtype, threads): self._disk_type = dtype; self._disk_threads = threads; self.lbl_disk.setText(f"类型：{dtype}  线程：{threads}")

    def _stop_current(self):
        self.stop.set()

    def _apply_sort(self, _=None):
        self._ensure_heavy_content(immediate=True)
        mode = self.cb_sort.currentIndex() if hasattr(self, "cb_sort") else 0
        if mode == 0:
            return
        column = {1: 1, 2: 2, 3: 3}.get(mode, 2)
        order = Qt.SortOrder.AscendingOrder if mode in (1, 3) else Qt.SortOrder.DescendingOrder
        self.tbl_model.sort(column, order)

    def reset_result_view(self):
        self._ensure_heavy_content(immediate=True)
        self.tbl_model.clear()
        self._sync_select_all_button()

    def add_result_rows(self, rows):
        self._ensure_heavy_content(immediate=True)
        self.tbl_model.add_rows(rows)
        self._apply_sort()
        self._sync_select_all_button()

    def _show_context_menu(self, pos):
        self._ensure_heavy_content(immediate=True)
        idx = self.tbl.indexAt(pos)
        if not idx.isValid():
            return
        raw = self.tbl_model.path_at(idx.row())
        n = norm_path(raw)
        ex = bool(n) and os.path.exists(n)
        m = RoundMenu(parent=self)
        m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        def _copy_path():
            QApplication.clipboard().setText(raw)
            InfoBar.success("复制成功", raw, orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP, duration=2000, parent=self.window())

        a1 = Action(FIF.COPY, "复制")
        a1.triggered.connect(_copy_path)
        a1.setEnabled(bool(raw))
        m.addAction(a1)
        m.addSeparator()
        a2 = Action(FIF.DOCUMENT, "打开")
        a2.triggered.connect(lambda: subprocess.Popen(["explorer", n]) if n else None)
        a2.setEnabled(ex and os.path.isfile(n))
        m.addAction(a2)
        a3 = Action(FIF.FOLDER, "定位")
        a3.triggered.connect(lambda: open_explorer(n))
        a3.setEnabled(ex)
        m.addAction(a3)
        add_exclusion_action(m, n, self)
        gp = self.tbl.viewport().mapToGlobal(pos)
        QTimer.singleShot(0, lambda: m.exec(gp, ani=False, aniType=MenuAnimationType.NONE))

    def do_scan(self):
        self._ensure_heavy_content(immediate=True)
        min_mb = self.sp_mb.value()
        result_limit = self.sp_mx.value()
        roots = self.drive_sel.selected_drives()
        skip_optional = self.chk_skip_special.isChecked()
        if not roots:
            self.sig.big_done.emit("warning", "错误：未选择磁盘")
            return

        def _prep():
            self.btn_sel_all.setText("全选"); self.btn_sel_all.setIcon(FIF.ACCEPT)
        start_page_worker(
            self,
            self._scan_w,
            args=(min_mb, result_limit, roots, skip_optional),
            before_start=_prep,
        )

    def _scan_w(self, min_mb, result_limit, roots, skip_optional):
        t0 = time.time()
        w, dtype = get_scan_threads_for_drives_cached(roots)
        self.sig.disk_ready.emit(dtype, w)
        self.sig.big_log.emit(f"扫描 (≥{min_mb}MB) | 线程: {w}"); self.sig.big_clr.emit()
        self.sig.big_prog.emit(0, 0)
        self.sig.big_scan_count.emit(0)
        res = scan_big_files(
            roots,
            min_mb*1024*1024,
            DEFAULT_EXCLUDES,
            self.stop,
            workers=w,
            result_limit=result_limit,
            progress_cb=lambda scanned: self.sig.big_scan_count.emit(scanned),
            skip_optional=skip_optional
        )
        if self.stop.is_set():
            res.clear()
            self.sig.big_done.emit("warning", f"扫描已取消，耗时 {time.time()-t0:.1f} 秒")
            return
        shown = res[:result_limit]
        shown_count = len(shown)
        batch = []
        for sz, pa in shown:
            batch.append((str(sz), pa))
            if len(batch) >= UI_BATCH_CHUNK:
                self.sig.big_add_batch.emit(batch[:])
                batch.clear()
        if batch:
            self.sig.big_add_batch.emit(batch[:])
            batch.clear()
        shown.clear()
        res.clear()
        self.sig.big_done.emit("success", f"扫描完成，找到 {shown_count} 条，耗时 {time.time()-t0:.1f} 秒")

    def do_del(self):
        self._ensure_heavy_content(immediate=True)
        paths = self.tbl_model.checked_paths()
        if not paths: return
        pm=self.chk_perm.isChecked()
        if pm and not MessageBox("确认",f"将永久删除 {len(paths)} 个文件继续？",self.window()).exec(): return
        start_page_worker(self, self._del_w, args=(paths, pm))

    @cleaner_core.tracked_operation("大文件清理")
    def _del_w(self, paths, pm):
        t0 = time.time()
        ok=fl=0; tot=len(paths); lf=lambda s:self.sig.big_log.emit(s)
        for i,p in enumerate(paths,1):
            if self.stop.is_set():
                self.sig.big_done.emit("warning", f"删除已取消：成功 {ok}，失败 {fl}，耗时 {time.time()-t0:.1f} 秒")
                return
            if delete_path(p,pm,lf): ok+=1
            else: fl+=1
            self.sig.big_prog.emit(i,tot)
        self.sig.big_done.emit("success", f"删除完成：成功 {ok}，失败 {fl}，耗时 {time.time()-t0:.1f} 秒")

class MoreCleanPage(DeferredPageMixin, ScrollArea):
    def __init__(self, sig, stop, parent=None):
        super().__init__(parent); self.sig=sig; self.stop=stop
        self._display_overflow_count = 0
        self._init_deferred_stages("content", "heavy", "footer")
        self.view=QWidget(); self.setWidget(self.view); self.setWidgetResizable(True); self.setObjectName("moreCleanPage"); self.enableTransparentBackground()
        v=QVBoxLayout(self.view); v.setContentsMargins(28,12,28,20); v.setSpacing(8)
        self.root = v
        v.addLayout(make_title_row(FIF.MORE, "更多清理"))

        dl = QHBoxLayout(); dl.setSpacing(10)
        self.cb_mode = ComboBox()
        self.cb_mode.addItems(["重复文件查找", "空文件夹扫描", "无效快捷方式清理", "卸载注册表扫描", "右键菜单清理"])
        self.cb_mode.setFixedWidth(200); self.cb_mode.currentIndexChanged.connect(self._on_mode_change)
        dl.addWidget(StrongBodyLabel("扫描类型:")); dl.addWidget(self.cb_mode); dl.addSpacing(20)

        self.drive_sel = DriveSelector(parent=self)
        self.lbl_disk_req = StrongBodyLabel("选择范围:"); dl.addWidget(self.lbl_disk_req); dl.addWidget(self.drive_sel); dl.addStretch(); v.addLayout(dl)

        pr = QHBoxLayout(); pr.setSpacing(10)
        self.chk_perm=CheckBox("永久删除(文件不进回收站)"); self.chk_perm.setChecked(True); pr.addWidget(self.chk_perm)
        pr.addStretch()
        self.btn_retention = make_settings_button(FIF.COPY, duplicate_policy_button_text(), self._open_duplicate_policy)
        pr.addWidget(self.btn_retention)
        self.btn_restore_assoc = PushButton(FIF.SYNC, "恢复默认关联")
        self.btn_restore_assoc.setFixedHeight(30)
        self.btn_restore_assoc.setToolTip("恢复文件夹、磁盘和 .exe/.bat/.cmd/.lnk 等常见默认打开关联")
        self.btn_restore_assoc.clicked.connect(self.do_restore_default_associations)
        pr.addWidget(self.btn_restore_assoc)
        v.addLayout(pr)
        self._on_mode_change()
        self.content_holder = QWidget(self.view)
        self.content_layout = QVBoxLayout(self.content_holder)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(8)
        v.addWidget(self.content_holder, 1)
        self.loading_card = CardWidget(self.view)
        loading_layout = QVBoxLayout(self.loading_card)
        loading_layout.setContentsMargins(16, 16, 16, 16)
        loading_layout.setSpacing(6)
        self.loading = CaptionLabel("更多清理已打开，正在准备结果区...")
        self.loading.setTextColor(QColor(128, 128, 128))
        self.loading.setWordWrap(True)
        self.loading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        loading_layout.addStretch(1)
        loading_layout.addWidget(self.loading)
        loading_layout.addStretch(1)
        self.loading_card.setMinimumHeight(140)
        self.content_layout.addWidget(self.loading_card)

        self.tbl = None
        self.tbl_model = None
        self.btn_sel_all = None
        self.footer = None

    def _ensure_content(self, immediate=False, skip_heavy=False):
        if self._stage_ready("content"):
            if not skip_heavy:
                self._ensure_heavy_content(immediate=immediate)
            return
        if not self._ensure_stage(
            "content",
            immediate=immediate,
            delay=0,
            on_ready=lambda: self._finish_content_init(skip_heavy=skip_heavy),
        ):
            return
        if not skip_heavy:
            self._ensure_heavy_content(immediate=immediate)

    def _finish_content_init(self, skip_heavy=False):
        if not skip_heavy:
            self._ensure_heavy_content(immediate=False)

    def prepare_lightweight(self):
        self._ensure_content(immediate=True, skip_heavy=True)

    def _ensure_heavy_content(self, immediate=False):
        if self._stage_ready("heavy"):
            return
        if not self._ensure_stage("heavy", immediate=immediate, delay=25, on_ready=self._finish_heavy_content_init):
            return

    def _finish_heavy_content_init(self):
        self.loading_card.hide()

        self.tbl = TableView()
        self.tbl_model = MoreCleanTableModel(self.tbl)
        self.tbl.setModel(self.tbl_model)
        style_table(self.tbl)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.setWordWrap(False)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.tbl.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.tbl.setColumnWidth(0, 44)
        self.tbl.setColumnWidth(1, 100)
        self.tbl.setColumnWidth(2, 190)
        self.tbl.setColumnWidth(3, 170)
        self.tbl_model.dataChanged.connect(self._on_model_data_changed)
        self.tbl.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tbl.customContextMenuRequested.connect(self._show_context_menu)
        self.content_layout.addWidget(self.tbl, 1)

        br=QHBoxLayout(); br.setSpacing(8)
        b1=PrimaryPushButton(FIF.SEARCH,"开始扫描"); b1.setFixedHeight(30); b1.clicked.connect(self.do_scan); br.addWidget(b1)

        self.btn_sel_all = PushButton(FIF.ACCEPT, "全选"); self.btn_sel_all.setFixedHeight(30)
        self.btn_sel_all.clicked.connect(self.toggle_sel_all); br.addWidget(self.btn_sel_all)

        b2=PushButton(FIF.DELETE,"清理已勾选"); b2.setFixedHeight(30); b2.clicked.connect(self.do_del); br.addWidget(b2)
        b3=PushButton(FIF.CANCEL,"停止"); b3.setFixedHeight(30); b3.clicked.connect(self._stop_current); br.addWidget(b3); br.addStretch(); self.content_layout.addLayout(br)
        self._sync_select_all_button()
        self._ensure_footer_content(immediate=False)

    def _ensure_footer_content(self, immediate=False):
        if self._stage_ready("footer"):
            return
        self._ensure_stage("footer", immediate=immediate, delay=20, on_ready=self._finish_footer_content_init)

    def _finish_footer_content_init(self):
        self.footer = PageFooterWidget()
        self.content_layout.addWidget(self.footer)

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh_retention_button()
        self._ensure_content(immediate=False)

    def _refresh_retention_button(self):
        self.btn_retention.setText(_runtime_tr(self, duplicate_policy_button_text()))

    def _open_duplicate_policy(self):
        open_tool(self.window(), sys.modules[__name__], [6])
        self._refresh_retention_button()

    @property
    def pb(self):
        self._ensure_footer_content(immediate=True)
        return self.footer.pb
    @property
    def sl(self):
        self._ensure_footer_content(immediate=True)
        return self.footer.sl
    @property
    def log(self):
        self._ensure_footer_content(immediate=True)
        return self.footer.log

    def reset_result_view(self):
        self._ensure_heavy_content(immediate=True)
        self._display_overflow_count = 0
        self.tbl_model.clear()
        self._sync_select_all_button()

    def toggle_sel_all(self):
        self._ensure_heavy_content(immediate=True)
        all_checked = self.tbl_model.all_checked()
        self.tbl_model.set_all_checked(not all_checked)
        self._sync_select_all_button()

    def _sync_select_all_button(self):
        if self.btn_sel_all is None or self.tbl_model is None:
            return
        if self.tbl_model.all_checked():
            self.btn_sel_all.setText("取消全选")
            self.btn_sel_all.setIcon(FIF.CLOSE)
        else:
            self.btn_sel_all.setText("全选")
            self.btn_sel_all.setIcon(FIF.ACCEPT)

    def _on_model_data_changed(self, top_left, bottom_right, roles):
        if not roles or Qt.ItemDataRole.CheckStateRole in roles:
            self._sync_select_all_button()

    def add_result_rows(self, rows):
        self._ensure_heavy_content(immediate=True)
        if not rows:
            return
        remaining = max(0, MORE_TABLE_MAX_ROWS - self.tbl_model.rowCount())
        accepted = rows[:remaining]
        overflow = len(rows) - len(accepted)
        if overflow > 0:
            self._display_overflow_count += overflow
        if accepted:
            self.tbl_model.add_rows(accepted)
        self._sync_select_all_button()

    def _show_context_menu(self, pos):
        self._ensure_heavy_content(immediate=True)
        idx = self.tbl.indexAt(pos)
        if not idx.isValid():
            return
        row = self.tbl_model.row_at(idx.row())
        if not row:
            return
        raw = row.get("path", "")
        n = norm_path(raw)
        ex = bool(n) and os.path.exists(n)
        m = RoundMenu(parent=self)
        m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)

        def _copy_path():
            QApplication.clipboard().setText(raw)
            InfoBar.success("复制成功", raw, orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP, duration=2000, parent=self.window())

        a1 = Action(FIF.COPY, "复制")
        a1.triggered.connect(_copy_path)
        a1.setEnabled(bool(raw))
        m.addAction(a1)
        m.addSeparator()
        a2 = Action(FIF.DOCUMENT, "打开")
        a2.triggered.connect(lambda: subprocess.Popen(["explorer", n]) if n else None)
        a2.setEnabled(ex and os.path.isfile(n))
        m.addAction(a2)
        a3 = Action(FIF.FOLDER, "定位")
        a3.triggered.connect(lambda: open_explorer(n))
        a3.setEnabled(ex)
        m.addAction(a3)
        add_exclusion_action(m, n, self)
        gp = self.tbl.viewport().mapToGlobal(pos)
        QTimer.singleShot(0, lambda: m.exec(gp, ani=False, aniType=MenuAnimationType.NONE))

    def _on_mode_change(self):
        mode_idx = self.cb_mode.currentIndex()
        is_reg = mode_idx in (3, 4)
        self.drive_sel.setVisible(not is_reg); self.lbl_disk_req.setVisible(not is_reg)
        self.btn_restore_assoc.setVisible(mode_idx == 4)
        self.btn_retention.setVisible(mode_idx == 0)
        hide_c_drive = mode_idx == 0
        for d in self.drive_sel.drives:
            is_c = d.upper().startswith("C")
            if hide_c_drive and is_c:
                self.drive_sel.set_drive_visible(d, False)
            elif not is_reg:
                self.drive_sel.set_drive_visible(d, not (hide_c_drive and is_c))

    def _stop_current(self):
        self.stop.set()

    def _emit_more_rows(self, rows):
        if rows:
            self.sig.more_add_batch.emit(rows[:])

    def do_scan(self):
        self._ensure_heavy_content(immediate=True)
        idx = self.cb_mode.currentIndex(); roots = self.drive_sel.selected_drives()
        if idx not in (3, 4) and not roots: self.sig.more_done.emit("错误：未选择磁盘"); return

        big_page = getattr(self.window(), "pg_big", None)
        workers = big_page._disk_threads if big_page is not None else 4

        duplicate_policy = cleaner_core.current_store().get("duplicate_policy", {}) if cleaner_core.current_store() else {}
        scan_targets = {
            0: (self._scan_duplicates, (roots, workers, duplicate_policy)),
            1: (self._scan_empty_dirs, (roots, workers)),
            2: (self._scan_shortcuts, (roots, workers)),
            3: (self._scan_registry, ()),
            4: (self._scan_context_menu, ()),
        }
        target = scan_targets.get(idx)
        if target is None:
            return

        def _prep():
            self.sig.more_clr.emit(); self.sig.more_log.emit(f"开始 {self.cb_mode.currentText()}...")
            self._sync_select_all_button()

        start_page_worker(self, target[0], args=target[1], before_start=_prep)

    def _walk_files_threaded(self, roots, excl, workers, file_cb=None, dir_cb=None, ext_filter=None, collect_files=False, collect_dirs=False):
        return walk_files_threaded(
            roots,
            excl,
            workers,
            stop_event=self.stop,
            ext_filter=ext_filter,
            collect_files=collect_files,
            collect_dirs=collect_dirs,
            file_cb=file_cb,
            dir_cb=dir_cb,
            file_result_mode="size_path",
            log_context="更多清理",
        )

    def _scan_duplicates(self, roots, workers, duplicate_policy=None):
        duplicate_policy = duplicate_policy or {}
        t0 = time.time()
        first_path_by_size = {}
        size_groups = defaultdict(list)
        size_lock = threading.Lock()

        self.sig.more_log.emit("[重复文件] 第一阶段：识别可疑大小分组...")

        def _collect_candidates(file_size, path):
            if file_size <= 0:
                return
            with size_lock:
                existing_group = size_groups.get(file_size)
                if existing_group:
                    existing_group.append(path)
                    return

                first_path = first_path_by_size.get(file_size)
                if first_path is None:
                    first_path_by_size[file_size] = path
                    return

                size_groups[file_size] = [first_path, path]
                first_path_by_size.pop(file_size, None)

        self._walk_files_threaded(roots, DEFAULT_EXCLUDES, workers, file_cb=_collect_candidates)
        if self.stop.is_set():
            size_groups.clear()
            first_path_by_size.clear()
            self.sig.more_done.emit(f"扫描已取消，耗时 {time.time()-t0:.1f} 秒")
            return

        first_path_by_size.clear()
        if not size_groups:
            self.sig.more_done.emit(f"扫描完成，找到 0 个重复文件，耗时 {time.time()-t0:.1f} 秒")
            return

        suspects = [(sz, paths) for sz, paths in size_groups.items() if len(paths) > 1]
        size_groups.clear()
        self.sig.more_log.emit(f"[重复文件] 第二阶段：校验 {len(suspects)} 个可疑大小分组...")

        def _get_hash(path, head_bytes=None, tail_bytes=0, sample_offsets=None):
            import hashlib

            m = hashlib.sha256()
            try:
                with open(path, 'rb') as f:
                    if sample_offsets:
                        try:
                            file_size = os.path.getsize(path)
                        except Exception:
                            file_size = 0
                        seen_offsets = set()
                        for offset, size in sample_offsets:
                            if self.stop.is_set():
                                return None
                            if size <= 0 or file_size <= 0:
                                continue
                            real_offset = max(0, min(offset, max(0, file_size - size)))
                            if real_offset in seen_offsets:
                                continue
                            seen_offsets.add(real_offset)
                            f.seek(real_offset)
                            m.update(f.read(size))
                    elif head_bytes is not None:
                        if self.stop.is_set():
                            return None
                        head = f.read(head_bytes)
                        m.update(head)
                        if tail_bytes > 0:
                            try:
                                file_size = os.path.getsize(path)
                            except Exception:
                                file_size = len(head)
                            if file_size > len(head):
                                if self.stop.is_set():
                                    return None
                                f.seek(max(0, file_size - tail_bytes))
                                m.update(f.read(tail_bytes))
                    else:
                        for chunk in iter(lambda: f.read(1024 * 1024), b''):
                            if self.stop.is_set():
                                return None
                            m.update(chunk)
                return m.hexdigest()
            except Exception:
                return None

        def _get_quick_hash(path, file_size):
            if file_size <= 8 * 1024:
                return _get_hash(path)
            if file_size <= 512 * 1024:
                return _get_hash(path, head_bytes=64 * 1024)
            sample_size = 64 * 1024
            mid_offset = max(0, (file_size // 2) - (sample_size // 2))
            tail_offset = max(0, file_size - sample_size)
            return _get_hash(
                path,
                sample_offsets=[
                    (0, sample_size),
                    (mid_offset, sample_size),
                    (tail_offset, sample_size)
                ]
            )

        # 先按文件大小筛，再用分层采样做快速分桶，最后只对疑似组做全量哈希
        results = []
        tot = len(suspects)
        for i, (file_size, paths) in enumerate(suspects, 1):
            if self.stop.is_set(): break
            self.sig.more_prog.emit(i, tot)

            quick_dict = defaultdict(list)
            for p in paths:
                if self.stop.is_set():
                    break
                sig = _get_quick_hash(p, file_size)
                if sig:
                    quick_dict[sig].append(p)

            for quick_paths in quick_dict.values():
                if self.stop.is_set():
                    break
                if len(quick_paths) < 2:
                    continue
                full_dict = defaultdict(list)
                for p in quick_paths:
                    if self.stop.is_set():
                        break
                    fh = _get_hash(p)
                    if fh:
                        full_dict[fh].append(p)
                for full_digest, duplicates in full_dict.items():
                    if len(duplicates) > 1:
                        results.append((file_size, full_digest, duplicates))
                full_dict.clear()
            quick_dict.clear()

        if self.stop.is_set():
            suspects.clear()
            results.clear()
            self.sig.more_done.emit(f"扫描已取消，耗时 {time.time()-t0:.1f} 秒")
            return

        physical_results = []
        hardlink_aliases = 0
        reclaimable_bytes = 0
        unknown_allocation = 0
        for file_size, full_digest, duplicates in results:
            ordered, aliases = cleaner_core.choose_duplicate_reference(
                duplicates, duplicate_policy.get("strategy", "path"), duplicate_policy.get("preferred", ""))
            hardlink_aliases += aliases
            if len(ordered) > 1:
                physical_results.append((file_size, full_digest, ordered))
                for path in ordered[1:]:
                    allocated = cleaner_core.reclaimable_disk_bytes(path)
                    if allocated is None:
                        unknown_allocation += 1
                    else:
                        reclaimable_bytes += allocated
        results = physical_results
        results.sort(key=lambda item: (-item[0], os.path.normcase(item[2][0])))
        self.sig.more_log.emit(f"[重复文件] 已合并 {hardlink_aliases} 个硬链接别名，预计可回收磁盘体积 {human_size(reclaimable_bytes)}，另有 {unknown_allocation} 项无法统计占用")
        suspects.clear()

        cnt = 0
        hidden_cnt = 0
        pending_rows = []
        for grp_id, (file_size, full_digest, dup_list) in enumerate(results, 1):
            shown_list = dup_list[:DUPLICATE_GROUP_DISPLAY_LIMIT]
            hidden = max(0, len(dup_list) - len(shown_list))
            reference_path = dup_list[0]
            for idx, p in enumerate(shown_list):
                duplicate_check = {
                    "group": grp_id,
                    "reference": reference_path,
                    "size": int(file_size),
                    "digest": full_digest,
                }
                pending_rows.append(((idx > 0), "重复文件", f"组 {grp_id}", human_size(file_size), p, duplicate_check))
                cnt += 1
                if len(pending_rows) >= UI_BATCH_CHUNK:
                    self._emit_more_rows(pending_rows)
                    pending_rows.clear()
            if hidden > 0:
                hidden_cnt += hidden
                pending_rows.append((False, "重复文件", f"组 {grp_id}", f"{human_size(file_size)} | 另有 {hidden} 个未展开", ""))
                if len(pending_rows) >= UI_BATCH_CHUNK:
                    self._emit_more_rows(pending_rows)
                    pending_rows.clear()
            dup_list.clear()
        if pending_rows:
            self._emit_more_rows(pending_rows)
            pending_rows.clear()
        results.clear()
        if hidden_cnt > 0:
            self.sig.more_log.emit(f"[重复文件] 已折叠 {hidden_cnt} 个超大重复组结果，仅展示每组前 {DUPLICATE_GROUP_DISPLAY_LIMIT} 项")
            self.sig.more_done.emit(f"扫描完成，展示 {cnt} 个重复文件，另有 {hidden_cnt} 个未展开，耗时 {time.time()-t0:.1f} 秒")
            return
        self.sig.more_done.emit(f"扫描完成，找到 {cnt} 个重复文件，耗时 {time.time()-t0:.1f} 秒")

    def _scan_empty_dirs(self, roots, workers):
        t0 = time.time()
        _, dirs = self._walk_files_threaded(roots, DEFAULT_EXCLUDES, workers, collect_dirs=True)
        if self.stop.is_set():
            dirs.clear()
            self.sig.more_done.emit(f"扫描已取消，耗时 {time.time()-t0:.1f} 秒")
            return
        dirs.sort(key=len, reverse=True); empty_set = set(); tot = len(dirs)
        pending_rows = []
        for i, d in enumerate(dirs):
            if self.stop.is_set(): break
            if i % 500 == 0: self.sig.more_prog.emit(i, tot)
            try:
                if is_directory_empty(d, known_empty_dirs=empty_set):
                    empty_set.add(d)
                    pending_rows.append((False, "空文件夹", os.path.basename(d), "无内容", d))
                    if len(pending_rows) >= UI_BATCH_CHUNK:
                        self._emit_more_rows(pending_rows)
                        pending_rows.clear()
            except Exception as e:
                log_sampled_background_error("空文件夹扫描", e)
        if self.stop.is_set():
            dirs.clear()
            empty_set.clear()
            pending_rows.clear()
            self.sig.more_done.emit(f"扫描已取消，耗时 {time.time()-t0:.1f} 秒")
            return
        if pending_rows:
            self._emit_more_rows(pending_rows)
            pending_rows.clear()
        dirs.clear()
        empty_total = len(empty_set)
        empty_set.clear()
        self.sig.more_done.emit(f"扫描完成，找到 {empty_total} 个空文件夹，耗时 {time.time()-t0:.1f} 秒")

    def _scan_shortcuts(self, roots, workers):
        t0 = time.time()
        files, _ = self._walk_files_threaded(roots, DEFAULT_EXCLUDES, workers, ext_filter=".lnk", collect_files=True)
        if self.stop.is_set():
            files.clear()
            self.sig.more_done.emit(f"扫描已取消，耗时 {time.time()-t0:.1f} 秒")
            return
        tot = len(files); invalid_cnt = 0
        pending_rows = []
        for i, (_, p) in enumerate(files):
            if self.stop.is_set(): break
            if i % 100 == 0: self.sig.more_prog.emit(i, tot)
            detail = get_invalid_shortcut_detail(p, log_context="解析快捷方式")
            if detail:
                pending_rows.append((False, "无效快捷方式", os.path.basename(p), detail, p))
                invalid_cnt += 1
                if len(pending_rows) >= UI_BATCH_CHUNK:
                    self._emit_more_rows(pending_rows)
                    pending_rows.clear()
        if self.stop.is_set():
            files.clear()
            pending_rows.clear()
            self.sig.more_done.emit(f"扫描已取消，耗时 {time.time()-t0:.1f} 秒")
            return
        if pending_rows:
            self._emit_more_rows(pending_rows)
            pending_rows.clear()
        files.clear()
        self.sig.more_done.emit(f"扫描完成，找到 {invalid_cnt} 个无效快捷方式，耗时 {time.time()-t0:.1f} 秒")

    def _scan_registry(self):
        t0 = time.time()
        res = []; keys_to_check = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall")]
        scan_errors = []
        error_count = 0
        for hkey, subkey_str in keys_to_check:
            try:
                with winreg.OpenKey(hkey, subkey_str) as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        if self.stop.is_set(): break
                        try:
                            sub_name = winreg.EnumKey(key, i)
                            with winreg.OpenKey(key, sub_name) as sub_key:
                                try:
                                    install_loc, _ = winreg.QueryValueEx(sub_key, "InstallLocation")
                                    if install_loc and not os.path.exists(install_loc):
                                        try:
                                            disp_name = winreg.QueryValueEx(sub_key, "DisplayName")[0]
                                        except OSError:
                                            disp_name = sub_name
                                        res.append(("无效卸载项", disp_name, "原目录已丢失", f"{'HKLM' if hkey==winreg.HKEY_LOCAL_MACHINE else 'HKCU'}\\{subkey_str}\\{sub_name}"))
                                except OSError:
                                    pass
                        except OSError as e:
                            error_count += 1
                            append_error_sample(scan_errors, f"{subkey_str} 第 {i + 1} 项读取失败 -> {format_exception_text(e)}")
            except OSError as e:
                error_count += 1
                append_error_sample(scan_errors, f"{subkey_str} 无法打开 -> {format_exception_text(e)}")
        if self.stop.is_set():
            res.clear()
            self.sig.more_done.emit(f"扫描已取消，耗时 {time.time()-t0:.1f} 秒")
            return
        if error_count:
            emit_error_summary(self.sig.more_log.emit, "注册表扫描异常", scan_errors, error_count)
        pending_rows = []
        for tp, nm, det, path in res:
            pending_rows.append((False, tp, nm, det, path))
            if len(pending_rows) >= UI_BATCH_CHUNK:
                self._emit_more_rows(pending_rows)
                pending_rows.clear()
        if pending_rows:
            self._emit_more_rows(pending_rows)
            pending_rows.clear()
        result_count = len(res)
        res.clear()
        self.sig.more_done.emit(f"扫描完成，找到 {result_count} 个无效注册表卸载项，耗时 {time.time()-t0:.1f} 秒")

    def _scan_context_menu(self):
        t0 = time.time()
        res = []; targets = [r"*\shell", r"*\shellex\ContextMenuHandlers", r"Directory\shell", r"Directory\Background\shell", r"Folder\shell", r"Folder\shellex\ContextMenuHandlers"]
        scan_errors = []
        error_count = 0
        for t in targets:
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, t) as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        if self.stop.is_set(): break
                        try:
                            sub_name = winreg.EnumKey(key, i)
                            category, detail = classify_context_menu_entry(t, sub_name)
                            res.append((category, sub_name, detail, f"HKCR\\{t}\\{sub_name}"))
                        except Exception as e:
                            error_count += 1
                            append_error_sample(scan_errors, f"{t} 第 {i + 1} 项读取失败 -> {format_exception_text(e)}")
            except Exception as e:
                error_count += 1
                append_error_sample(scan_errors, f"{t} 无法打开 -> {format_exception_text(e)}")
        if self.stop.is_set():
            res.clear()
            self.sig.more_done.emit(f"扫描已取消，耗时 {time.time()-t0:.1f} 秒")
            return
        if error_count:
            emit_error_summary(self.sig.more_log.emit, "右键菜单扫描异常", scan_errors, error_count)
        system_count = sum(1 for tp, _, _, _ in res if tp == "系统")
        third_party_count = sum(1 for tp, _, _, _ in res if tp == "外部")
        unknown_count = sum(1 for tp, _, _, _ in res if tp == "未知")
        pending_rows = []
        for tp, nm, det, path in res:
            pending_rows.append((False, tp, nm, det, path))
            if len(pending_rows) >= UI_BATCH_CHUNK:
                self._emit_more_rows(pending_rows)
                pending_rows.clear()
        if pending_rows:
            self._emit_more_rows(pending_rows)
            pending_rows.clear()
        total_count = len(res)
        res.clear()
        self.sig.more_done.emit(
            f"扫描完成，列出 {total_count} 个右键菜单扩展（系统 {system_count}，第三方 {third_party_count}，未知 {unknown_count}），耗时 {time.time()-t0:.1f} 秒"
        )

    def do_restore_default_associations(self):
        content = (
            "这会恢复资源管理器常见默认关联：\n\n"
            "- 文件夹、目录、磁盘的默认打开动作\n"
            "- .exe / .bat / .cmd / .com / .lnk 的打开关联\n"
            "- 清除当前用户异常的 UserChoice 记录\n\n"
            "如果系统当前出现\"没有与之关联的应用\"或文件夹没有\"打开\"选项，这个修复项就是针对这些问题的。\n\n"
            "是否继续？"
        )
        if not MessageBox("恢复默认资源管理器关联", content, self.window()).exec():
            return
        self.sig.more_log.emit("[恢复关联] 正在恢复默认资源管理器关联...")
        start_page_worker(self, self._restore_default_associations_w)

    def _restore_default_associations_w(self):
        ok, msg = restore_default_explorer_associations(self.sig.more_log.emit)
        level = "success" if ok else "error"
        title = "恢复完成" if ok else "恢复失败"
        self.sig.update_status.emit(level, title, msg)

    def do_del(self):
        selected_entries = self.tbl_model.checked_entries()
        paths = [row.get("path", "") for row in selected_entries if row.get("path")]
        if not paths: return
        mode_idx = self.cb_mode.currentIndex()
        is_reg = mode_idx in (3, 4)
        duplicate_expectations = None

        # 为避免误删系统盘内容，重复文件模式禁止清理 C 盘文件
        if mode_idx == 0:
            blocked = []
            retained = []
            missing_checks = []
            allowed_entries = []
            for row in selected_entries:
                p = row.get("path", "")
                if not p:
                    continue
                drive = os.path.splitdrive(norm_path(p))[0].upper()
                if drive == "C:":
                    blocked.append(p)
                    continue
                check = row.get("duplicate_check")
                if not isinstance(check, dict):
                    missing_checks.append(p)
                    continue
                reference_text = norm_path(check.get("reference", ""))
                if not reference_text:
                    missing_checks.append(p)
                    continue
                reference = os.path.abspath(reference_text)
                if os.path.normcase(os.path.abspath(norm_path(p))) == os.path.normcase(reference):
                    retained.append(p)
                    continue
                allowed_entries.append(row)

            if blocked:
                self.sig.more_log.emit(f"[保护] 已阻止清理 {len(blocked)} 个位于 C 盘的重复文件")
                InfoBar.warning(
                    "已阻止",
                    f"重复文件模式禁止清理 C 盘文件，已跳过 {len(blocked)} 项",
                    orient=Qt.Orientation.Horizontal,
                    isClosable=True,
                    position=InfoBarPosition.TOP,
                    duration=3500,
                    parent=self.window()
                )

            if retained:
                self.sig.more_log.emit(f"[重复文件复核] 已保留 {len(retained)} 个分组基准副本")
            if missing_checks:
                self.sig.more_log.emit(f"[重复文件复核] 已跳过 {len(missing_checks)} 个缺少复核信息的项目")

            paths = [row.get("path", "") for row in allowed_entries]
            duplicate_expectations = {
                _normalize_safety_path(row.get("path", "")): dict(row["duplicate_check"])
                for row in allowed_entries
            }

            if not paths:
                return

        if mode_idx == 4:
            system_items = []
            for row in selected_entries:
                if row.get("type") == "系统":
                    system_items.append(row.get("name", ""))
            if system_items:
                preview = [f"- {name}" for name in system_items[:8] if name]
                if len(system_items) > 8:
                    preview.append(f"- 另有 {len(system_items) - 8} 项未展开")
                content = (
                    "当前勾选项中包含系统右键菜单项：\n\n"
                    + "\n".join(preview)
                    + "\n\n删除这些项目可能导致文件夹、目录、磁盘或资源管理器默认操作异常。是否仍要继续？"
                )
                if not MessageBox("风险确认", content, self.window()).exec():
                    return

        if not MessageBox("确认",f"确定清理这 {len(paths)} 个项目？不可恢复",self.window()).exec(): return
        if is_reg:
            start_page_worker(self, self._del_reg_w, args=(paths,))
        else:
            start_page_worker(
                self,
                self._del_files_w,
                args=(paths, self.chk_perm.isChecked(), mode_idx == 1, duplicate_expectations),
            )

    @cleaner_core.tracked_operation("更多文件清理")
    def _del_files_w(self, paths, pm, require_empty=False, duplicate_expectations=None):
        t0 = time.time()
        ok=fl=sk=0; tot=len(paths); lf=lambda s:self.sig.more_log.emit(s)
        duplicate_reference_cache = {} if duplicate_expectations is not None else None
        for i,p in enumerate(paths,1):
            if self.stop.is_set():
                self.sig.more_done.emit(f"清理已取消：成功 {ok}，失败 {fl}，跳过 {sk}，耗时 {time.time()-t0:.1f} 秒")
                return
            if duplicate_expectations is not None:
                expectation = duplicate_expectations.get(_normalize_safety_path(p))
                valid, reason = validate_duplicate_deletion_candidate(
                    p,
                    expectation,
                    stop_event=self.stop,
                    reference_cache=duplicate_reference_cache,
                )
                if not valid:
                    sk += 1
                    lf(f"[重复文件复核] 已跳过: {p} -> {reason}")
                    self.sig.more_prog.emit(i,tot)
                    continue
            if require_empty:
                result = delete_empty_directory_safely(p, pm, lf)
                if result == "deleted":
                    ok += 1
                elif result in {"missing", "not-empty"}:
                    sk += 1
                else:
                    fl += 1
            else:
                if delete_path(p,pm,lf): ok+=1
                else: fl+=1
            self.sig.more_prog.emit(i,tot)
        self.sig.more_done.emit(f"清理完成：成功 {ok}，失败 {fl}，跳过 {sk}，耗时 {time.time()-t0:.1f} 秒")

    @cleaner_core.tracked_operation("更多注册表清理")
    def _del_reg_w(self, paths):
        t0 = time.time()
        ok=fl=0; tot=len(paths)
        for i, p in enumerate(paths, 1):
            if self.stop.is_set():
                self.sig.more_done.emit(f"清理已取消：成功 {ok}，失败 {fl}，耗时 {time.time()-t0:.1f} 秒")
                return
            
            # 使用新的强制删除函数
            if force_delete_registry(p, self.sig.more_log.emit) in {"deleted", "missing"}:
                ok += 1
            else:
                fl += 1
                
            self.sig.more_prog.emit(i, tot)
        self.sig.more_done.emit(f"清理完成：成功 {ok}，失败 {fl}，耗时 {time.time()-t0:.1f} 秒")




# ══════════════════════════════════════════════════════════
#  主窗口
# ══════════════════════════════════════════════════════════
class MainWindow(MSFluentWindow):
    languagePackReady = Signal(object, str)
    autoStartStateReady = Signal(bool, int)
    PAGE_SWITCH_DURATION_MS = 180
    LAZY_PAGE_SWITCH_DURATION_MS = 130

    def __init__(self):
        super().__init__()

        self._settings_lock = threading.RLock()
        # 1. 加载配置目录与全局设置
        self.app_dir = app_root_dir()
        self.default_config_dir = os.path.join(self.app_dir, "configs")
        self.config_locator_path = os.path.join(self.app_dir, "cdisk_cleaner_bootstrap.json")
        self.skip_legacy_migration = False
        self.legacy_migration_acknowledged = False
        self.config_dir = self._load_config_dir()
        self._refresh_config_paths()
        self.legacy_config_dir = os.environ.get("LOCALAPPDATA", "")
        self.global_settings = {
            "auto_save": True,
            "preview_before_cleanup": False,
            "estimate_on_startup": False,
            "auto_start": False,
            "tray_enabled": False,
            "tray_start_hidden": False,
            "theme_mode": "auto",
            "language_mode": "auto",
            "sidebar_style": "vertical",
            "update_channel": "stable",
            "protect_builtin_rules": True,
            "deleted_builtin_rules": []
        }
        if os.path.exists(self.global_settings_path):
            try:
                with open(self.global_settings_path, "r", encoding="utf-8") as f:
                    self.global_settings.update(json.load(f))
            except Exception as e:
                log_background_error("加载全局设置失败", e)
        self.global_settings["theme_mode"] = normalize_theme_mode(self.global_settings.get("theme_mode", "auto"))
        self.global_settings["language_mode"] = normalize_language_mode(self.global_settings.get("language_mode", "auto"))
        self.language_code = resolve_language_mode(self.global_settings.get("language_mode", "auto"))
        if self.language_code == "en_us":
            self.language_manifest = load_language_manifest(self.config_dir, prefer_cloud=False)
            self.language_pack = load_language_pack(
                self.language_code,
                self.config_dir,
                prefer_cloud=False,
                manifest=self.language_manifest,
            )
        else:
            self.language_manifest = {}
            self.language_pack = {}

        self.targets = [parse_rule_entry(t) for t in default_clean_targets()]
        self.targets = [t for t in self.targets if t]
        # 记录内置默认规则身份，后续删除保护只针对这批规则
        self.builtin_rule_keys = {make_rule_key(t[0], t[1], t[2], t[6]) for t in self.targets}
        self.deleted_builtin_rule_keys = load_rule_keys(self.global_settings.get("deleted_builtin_rules", []))
        if self.deleted_builtin_rule_keys:
            self.targets = [t for t in self.targets if make_rule_key(t[0], t[1], t[2], t[6]) not in self.deleted_builtin_rule_keys]
        
        # 2. 附加自定义规则
        if os.path.exists(self.custom_rules_path):
            try:
                with open(self.custom_rules_path, "r", encoding="utf-8") as f: customs = json.load(f)
                # 兼容历史/外部规则文件：
                # 只要是从 custom_rules_path 读入，都视为"自定义规则"，强制 is_custom=True，
                # 这样仅内置 default_clean_targets() 会保持受保护状态
                for c in customs:
                    parsed = parse_rule_entry(c, force_custom=True)
                    if parsed:
                        self.targets.append(parsed)
            except Exception as e:
                log_background_error("加载自定义规则失败", e)

        # 3. 恢复排序与勾选状态
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f: saved_state = json.load(f)
                self.targets = apply_saved_rule_state(self.targets, saved_state)
            except Exception as e:
                log_background_error("加载排序与勾选状态失败", e)
                
        self.clean_stop = threading.Event(); self.uninstall_stop = threading.Event(); self.big_stop = threading.Event(); self.more_stop = threading.Event(); self.toolbox_stop = threading.Event(); self.sig = Sig()
        self._targets_lock = threading.Lock()
        self.pg_clean = CleanPage(self.sig, self.targets, self.clean_stop, self._targets_lock, self)
        self._active_tool_dialog = None
        self.pg_checkup = None
        self.pg_toolbox = None
        self.pg_rule_store = None
        self.pg_big = None
        self.pg_uninstall = None
        self.pg_schedule = None
        self.pg_more = None
        self.pg_setting = None
        self._lazy_route_keys = {
            "pg_toolbox": "toolboxPage",
            "pg_rule_store": "ruleStorePage",
            "pg_big": "bigFilePage",
            "pg_uninstall": "uninstallPage",
            "pg_schedule": "schedulePage",
            "pg_more": "moreCleanPage",
            "pg_setting": "settingPage",
        }
        self._lazy_page_factories = {
            "pg_toolbox": lambda: ToolboxPage(self, self.toolbox_stop, self),
            "pg_rule_store": lambda: RuleStorePage(self, self),
            "pg_big": lambda: BigFilePage(self.sig, self.big_stop, self),
            "pg_uninstall": lambda: UninstallPage(self.sig, self.uninstall_stop, self),
            "pg_schedule": lambda: SchedulePage(self, self),
            "pg_more": lambda: MoreCleanPage(self.sig, self.more_stop, self),
            "pg_setting": self._create_setting_page,
        }
        self._lazy_placeholders = {}
        self._lazy_switch_pending = set()
        self._lazy_target_route = ""
        self._lazy_switch_token = 0
        self._shutting_down = False
        self._detected_disk_info = None
        self._disk_detect_lock = threading.Lock()
        self._disk_detecting = False
        self._last_forced_disk_detect_ts = 0.0
        self._update_lock = threading.Lock()
        self._update_checking = False
        self._latest_version_text = "最新版本：获取中..."
        self._auto_start_query_generation = 0
        self._nav_connected = False
        self._tray_icon = None
        self._tray_menu = None
        self._tray_restore_action = None
        self._tray_exit_action = None
        self._tray_notice_shown = False
        self._tray_exit_requested = False
        self.languagePackReady.connect(self._apply_downloaded_language_pack)
        self.autoStartStateReady.connect(self._apply_auto_start_state)
        self._pending_big_rows = []
        self._pending_uninstall_rows = []
        self._pending_more_rows = []
        self._big_flush_timer = QTimer(self)
        self._big_flush_timer.setSingleShot(True)
        self._big_flush_timer.timeout.connect(self._flush_big_rows)
        self._uninstall_flush_timer = QTimer(self)
        self._uninstall_flush_timer.setSingleShot(True)
        self._uninstall_flush_timer.timeout.connect(self._flush_uninstall_rows)
        self._more_flush_timer = QTimer(self)
        self._more_flush_timer.setSingleShot(True)
        self._more_flush_timer.timeout.connect(self._flush_more_rows)
        app = QApplication.instance()
        if app is not None:
            try:
                app.aboutToQuit.connect(self._prepare_shutdown)
            except Exception:
                pass
        self.apply_theme_mode()

        self._init_nav(); self._init_win(); self._init_tray(); self._conn()
        self.apply_language()
        if self.global_settings.get("estimate_on_startup", False):
            QTimer.singleShot(500, self.pg_clean, lambda: self.pg_clean._start_estimate(automatic=True)
                              if not self._is_shutting_down() else None)
        QTimer.singleShot(2000, lambda: None if self._is_shutting_down() else self.check_updates(manual=False))
        if self.global_settings.get("tray_enabled", False) and self.global_settings.get("tray_start_hidden", False):
            QTimer.singleShot(250, lambda: None if self._is_shutting_down() else self._apply_initial_tray_state())
        if self.language_code == "en_us":
            QTimer.singleShot(600, lambda: None if self._is_shutting_down() else self._download_language_pack_async())
        self._pending_legacy_migration = self._should_offer_legacy_migration()
        if self._pending_legacy_migration:
            QTimer.singleShot(800, lambda: None if self._is_shutting_down() else self._prompt_legacy_config_migration())

    def _create_setting_page(self):
        page = SettingPage(self, self)
        page.set_latest_version_text(self._latest_version_text)
        QTimer.singleShot(0, self._refresh_auto_start_state_async)
        return page

    def _refresh_auto_start_state_async(self):
        if self._is_shutting_down():
            return
        self._auto_start_query_generation += 1
        generation = self._auto_start_query_generation

        def _worker():
            try:
                enabled = is_app_auto_start_enabled()
            except Exception as e:
                log_background_error("读取开机自启状态失败", e)
                return
            if not self._is_shutting_down():
                self.autoStartStateReady.emit(enabled, generation)

        threading.Thread(target=_worker, daemon=True).start()

    def invalidate_auto_start_state_query(self):
        self._auto_start_query_generation += 1

    def _apply_auto_start_state(self, enabled, generation):
        if generation != self._auto_start_query_generation:
            return
        self.global_settings["auto_start"] = bool(enabled)
        setting_page = getattr(self, "pg_setting", None)
        if setting_page is None:
            return
        switch = getattr(setting_page, "switch_auto_start", None)
        if switch is None:
            return
        switch.blockSignals(True)
        switch.setChecked(bool(enabled))
        switch.blockSignals(False)

    def apply_theme_mode(self):
        mode = normalize_theme_mode(self.global_settings.get("theme_mode", "auto"))
        self.global_settings["theme_mode"] = mode
        target_theme = resolve_theme_enum(mode)
        if qconfig.theme == target_theme:
            self.titleBar.raise_()
            return

        setTheme(target_theme)
        setting_page = getattr(self, "pg_setting", None)
        if setting_page is not None:
            try:
                setting_page._apply_setting_style()
                QTimer.singleShot(0, setting_page._apply_setting_style)
            except Exception:
                pass
        toolbox_page = getattr(self, "pg_toolbox", None)
        if toolbox_page is not None:
            try:
                toolbox_page._apply_toolbox_style()
                QTimer.singleShot(0, toolbox_page._apply_toolbox_style)
            except Exception:
                pass
        for widget in (self, getattr(self, "pg_setting", None), getattr(self, "pg_clean", None),
                       getattr(self, "pg_toolbox", None), getattr(self, "pg_rule_store", None), getattr(self, "pg_schedule", None),
                       getattr(self, "pg_big", None), getattr(self, "pg_uninstall", None),
                       getattr(self, "pg_more", None)):
            if widget is None:
                continue
            try:
                widget.update()
                if hasattr(widget, "viewport") and callable(getattr(widget, "viewport")):
                    viewport = widget.viewport()
                    if viewport is not None:
                        viewport.update()
            except Exception:
                pass
        self.titleBar.raise_()

    def tr_text(self, text):
        raw = str(text or "")
        return self.language_pack.get(raw, raw) if getattr(self, "language_pack", None) else raw

    def _translate_widget_text(self, widget):
        if widget is None or not getattr(self, "language_pack", None):
            return
        skip_value_classes = {"LineEdit", "SearchLineEdit", "TextEdit", "SpinBox"}
        cls_name = widget.__class__.__name__
        try:
            if cls_name not in skip_value_classes and hasattr(widget, "text") and hasattr(widget, "setText"):
                text = widget.text()
                translated = self.tr_text(text)
                if translated != text:
                    widget.setText(translated)
        except Exception:
            pass
        try:
            if hasattr(widget, "placeholderText") and hasattr(widget, "setPlaceholderText"):
                text = widget.placeholderText()
                translated = self.tr_text(text)
                if translated != text:
                    widget.setPlaceholderText(translated)
        except Exception:
            pass
        try:
            tip = widget.toolTip()
            translated = self.tr_text(tip)
            if translated != tip:
                widget.setToolTip(translated)
        except Exception:
            pass
        try:
            title = widget.windowTitle()
            translated = self.tr_text(title)
            if translated != title:
                widget.setWindowTitle(translated)
        except Exception:
            pass
        try:
            if hasattr(widget, "count") and hasattr(widget, "itemText") and hasattr(widget, "setItemText"):
                for i in range(widget.count()):
                    text = widget.itemText(i)
                    translated = self.tr_text(text)
                    if translated != text:
                        widget.setItemText(i, translated)
        except Exception:
            pass
        try:
            if hasattr(widget, "columnCount") and hasattr(widget, "horizontalHeaderItem"):
                for col in range(widget.columnCount()):
                    item = widget.horizontalHeaderItem(col)
                    if item is None:
                        continue
                    text = item.text()
                    translated = self.tr_text(text)
                    if translated != text:
                        item.setText(translated)
        except Exception:
            pass
        try:
            if hasattr(widget, "horizontalHeader") and hasattr(widget, "model"):
                model = widget.model()
                if model is not None and hasattr(model, "headerDataChanged"):
                    cols = model.columnCount()
                    if cols > 0:
                        model.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, cols - 1)
        except Exception:
            pass
        try:
            if hasattr(widget, "topLevelItemCount") and hasattr(widget, "headerItem"):
                header = widget.headerItem()
                if header is not None:
                    for col in range(header.columnCount()):
                        text = header.text(col)
                        translated = self.tr_text(text)
                        if translated != text:
                            header.setText(col, translated)
        except Exception:
            pass
        try:
            if cls_name == "SwitchButton" and hasattr(widget, "setOnText") and hasattr(widget, "setOffText"):
                if getattr(self, "language_code", "zh_cn") == "en_us":
                    widget.setOnText("On")
                    widget.setOffText("Off")
                else:
                    widget.setOnText("开启")
                    widget.setOffText("关闭")
        except Exception:
            pass
        try:
            for action in widget.actions():
                text = action.text()
                translated = self.tr_text(text)
                if translated != text:
                    action.setText(translated)
                tip = action.toolTip()
                translated_tip = self.tr_text(tip)
                if translated_tip != tip:
                    action.setToolTip(translated_tip)
        except Exception:
            pass

    def apply_language_to_widget(self, widget):
        if widget is None or not getattr(self, "language_pack", None):
            return
        self._translate_widget_text(widget)
        try:
            for child in widget.findChildren(QWidget):
                self._translate_widget_text(child)
        except Exception as e:
            log_sampled_background_error("应用语言包", e, limit=3)

    def apply_language(self):
        if not getattr(self, "language_pack", None):
            return
        self._sync_navigation_for_language()
        self.setWindowTitle(f"{self.tr_text('C盘强力清理工具')} v{CURRENT_VERSION}")
        self.apply_language_to_widget(self)
        for widget in (
            getattr(self, "pg_clean", None),
            getattr(self, "pg_toolbox", None),
            getattr(self, "pg_schedule", None),
            getattr(self, "pg_setting", None),
            getattr(self, "pg_rule_store", None),
            getattr(self, "pg_big", None),
            getattr(self, "pg_uninstall", None),
            getattr(self, "pg_more", None),
        ):
            if widget is not None and hasattr(widget, "apply_language_layout"):
                try:
                    widget.apply_language_layout()
                except Exception as e:
                    log_sampled_background_error("应用语言布局", e, limit=3)
        nav = getattr(self, "navigationInterface", None)
        if isinstance(nav, NavigationBar):
            nav.setFixedWidth(self._nav_bar_width())
            self._polish_vertical_nav_items()

    def _sync_navigation_for_language(self):
        nav = getattr(self, "navigationInterface", None)
        if nav is None:
            return
        saved_style = str(self.global_settings.get("sidebar_style", "vertical")).strip().lower()
        effective_style = self._effective_sidebar_style(saved_style)
        using_horizontal = isinstance(nav, NavigationInterface) and not isinstance(nav, NavigationBar)
        needs_horizontal = effective_style == "horizontal"
        if using_horizontal != needs_horizontal:
            self.apply_sidebar_style()

    def _download_language_pack_async(self):
        if self._is_shutting_down():
            return
        lang = getattr(self, "language_code", "zh_cn")
        if lang in ("auto", "zh_cn"):
            return
        config_dir = self.config_dir

        def _worker():
            manifest = load_language_manifest(config_dir, prefer_cloud=True)
            if self._is_shutting_down():
                return
            pack = load_language_pack(lang, config_dir, prefer_cloud=True, manifest=manifest)
            if self._is_shutting_down():
                return
            self.languagePackReady.emit(pack, lang)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_downloaded_language_pack(self, pack, lang):
        if self._is_shutting_down():
            return
        if normalize_language_mode(lang) != getattr(self, "language_code", "zh_cn"):
            return
        if not isinstance(pack, dict) or not pack:
            return
        self.language_pack = pack
        self.language_manifest = load_language_manifest(self.config_dir, prefer_cloud=False)
        self.apply_language()

    def set_language_mode(self, mode):
        mode = normalize_language_mode(mode)
        self.global_settings["language_mode"] = mode
        self.save_global_settings()
        self.language_code = resolve_language_mode(mode)
        if self.language_code == "zh_cn":
            self.language_pack = {}
            self.apply_sidebar_style()
            InfoBar.warning("提示", "切换回中文后，建议重启软件以恢复所有已翻译文本", parent=self)
            return
        self.language_manifest = load_language_manifest(self.config_dir, prefer_cloud=False)
        self.language_pack = load_language_pack(self.language_code, self.config_dir, prefer_cloud=False, manifest=self.language_manifest)
        self.apply_sidebar_style()
        self._download_language_pack_async()

    def apply_sidebar_style(self, style=None):
        if style is not None:
            style = str(style).strip().lower()
            if style in SIDEBAR_STYLE_LABELS:
                self.global_settings["sidebar_style"] = style

        current_page = self.stackedWidget.currentWidget()
        current_route = current_page.objectName() if isinstance(current_page, QWidget) else ""
        self._setup_navigation_widget(force_rebuild=True)
        self._register_nav_items()
        self.apply_language()
        if current_route:
            try:
                self.navigationInterface.setCurrentItem(current_route)
            except Exception:
                pass
        self.titleBar.raise_()
        self.update()

    def _load_config_dir(self):
        default_dir = self.default_config_dir
        try:
            if os.path.exists(self.config_locator_path):
                with open(self.config_locator_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.skip_legacy_migration = bool(data.get("skip_legacy_migration", False))
                self.legacy_migration_acknowledged = bool(data.get("legacy_migration_acknowledged", False))
                cfg_dir = data.get("config_dir", "")
                if cfg_dir:
                    return os.path.abspath(os.path.expandvars(cfg_dir))
        except Exception as e:
            log_background_error("加载配置目录失败", e)
        return default_dir

    def _save_config_locator(self):
        try:
            write_json_file_atomic(self.config_locator_path, {
                "config_dir": self.config_dir,
                "skip_legacy_migration": self.skip_legacy_migration,
                "legacy_migration_acknowledged": self.legacy_migration_acknowledged
            }, ensure_ascii=False, indent=2)
        except Exception as e:
            log_background_error("保存配置定位文件失败", e)

    def _legacy_config_paths(self):
        base = self.legacy_config_dir
        return {
            "global": os.path.join(base, "cdisk_cleaner_global_settings.json"),
            "custom": os.path.join(base, "cdisk_cleaner_custom_rules.json"),
            "config": os.path.join(base, "cdisk_cleaner_config.json")
        }

    def _has_any_current_config(self):
        return any(os.path.exists(p) for p in (self.global_settings_path, self.custom_rules_path, self.config_path))

    def _should_offer_legacy_migration(self):
        if not self.legacy_config_dir:
            return False
        if self.skip_legacy_migration:
            return False
        if self.legacy_migration_acknowledged:
            return False
        return any(os.path.exists(p) for p in self._legacy_config_paths().values())

    def _prompt_legacy_config_migration(self):
        if not getattr(self, "_pending_legacy_migration", False):
            return
        self._pending_legacy_migration = False
        self.prompt_legacy_config_migration(manual=False)

    def has_legacy_config_files(self):
        if not self.legacy_config_dir:
            return False
        return any(os.path.exists(p) for p in self._legacy_config_paths().values())

    def prompt_legacy_config_migration(self, manual=False):
        if not self.has_legacy_config_files():
            if manual:
                InfoBar.warning("提示", "未找到旧版配置文件", parent=self)
            return False

        dialog = LegacyMigrationDialog(self.legacy_config_dir, self.config_dir, self)
        if not dialog.exec():
            return False

        mode = dialog.selected_mode()
        if mode == 2:
            self.skip_legacy_migration = True
            self.legacy_migration_acknowledged = True
            self._save_config_locator()
            InfoBar.success("已跳过", "本次未迁移旧版配置", parent=self)
            return True

        cleanup_old = mode == 0
        ok, detail = self._migrate_legacy_config(cleanup_old=cleanup_old)
        if ok:
            self.skip_legacy_migration = False
            self.legacy_migration_acknowledged = True
            self._save_config_locator()
            if cleanup_old:
                success_text = detail or "旧版配置已迁移并清理旧文件，重启软件后生效"
                InfoBar.success("迁移完成", success_text, parent=self)
            else:
                success_text = detail or "旧版配置已迁移，旧文件已保留，重启软件后生效"
                InfoBar.success("迁移完成", success_text, parent=self)
            return True

        InfoBar.error("迁移失败", detail, parent=self)
        return False

    def _migrate_legacy_config(self, cleanup_old=False):
        import shutil

        try:
            os.makedirs(self.config_dir, exist_ok=True)
            legacy_paths = self._legacy_config_paths()
            current_paths = {
                "global": self.global_settings_path,
                "custom": self.custom_rules_path,
                "config": self.config_path
            }

            copied = False
            for key, src in legacy_paths.items():
                dst = current_paths[key]
                if os.path.exists(src):
                    shutil.copy2(src, dst)
                    copied = True

            if not copied:
                return False, "未找到可迁移的旧版配置文件"

            cleanup_failures = []
            if cleanup_old:
                for src in legacy_paths.values():
                    try:
                        if os.path.exists(src):
                            os.remove(src)
                    except Exception as e:
                        cleanup_failures.append(f"{display_path(src)} -> {format_exception_text(e)}")

            if cleanup_failures:
                append_session_log_line(f"[{time.strftime('%H:%M:%S')}] [迁移旧配置] 部分旧文件未删除")
                for item in cleanup_failures[:8]:
                    append_session_log_line(f"[{time.strftime('%H:%M:%S')}] [迁移旧配置] {item}")
                extra = len(cleanup_failures) - min(len(cleanup_failures), 8)
                if extra > 0:
                    append_session_log_line(f"[{time.strftime('%H:%M:%S')}] [迁移旧配置] 另有 {extra} 项未展开")

            self._save_config_locator()
            if cleanup_failures:
                return True, f"旧版配置已迁移，但有 {len(cleanup_failures)} 个旧文件未删除"
            return True, ""
        except Exception as e:
            return False, f"迁移配置文件失败: {e}"

    def _refresh_config_paths(self):
        self.global_settings_path = os.path.join(self.config_dir, "cdisk_cleaner_global_settings.json")
        self.custom_rules_path = os.path.join(self.config_dir, "cdisk_cleaner_custom_rules.json")
        self.config_path = os.path.join(self.config_dir, "cdisk_cleaner_config.json")
        cleaner_core.configure(self.config_dir)

    def save_order_state(self):
        try:
            self.pg_clean._sync()
            with self._targets_lock:
                payload = build_saved_rule_state(self.targets)
            write_json_file_atomic(self.config_path, payload, ensure_ascii=False, indent=2)
        except Exception as e:
            log_background_error("保存排序状态失败", e)

    def set_config_dir(self, new_dir):
        import shutil

        if not new_dir:
            return False, "配置目录不能为空"

        try:
            target_dir = os.path.abspath(os.path.expandvars(new_dir))
            os.makedirs(target_dir, exist_ok=True)
        except Exception as e:
            return False, f"无法创建配置目录: {e}"

        if any(getattr(getattr(self, name, None), "_active_worker", None) is not None
               and getattr(self, name)._active_worker.is_alive()
               for name in ("pg_clean", "pg_big", "pg_more", "pg_uninstall")):
            return False, "请等待清理任务完成后再更改配置目录"
        if self._has_active_storage_task():
            return False, "请等待体检任务完成后再更改配置目录"
        old_store = cleaner_core.current_store()
        old_global = self.global_settings_path
        old_custom = self.custom_rules_path
        old_config = self.config_path

        try:
            self.save_global_settings()
            if hasattr(self, "pg_clean"):
                self.pg_clean.save_custom_rules()
            if self.global_settings.get("auto_save", True) and hasattr(self, "pg_clean"):
                self.save_order_state()
        except Exception as e:
            log_background_error("切换配置目录前保存当前配置失败", e)

        new_global = os.path.join(target_dir, "cdisk_cleaner_global_settings.json")
        new_custom = os.path.join(target_dir, "cdisk_cleaner_custom_rules.json")
        new_config = os.path.join(target_dir, "cdisk_cleaner_config.json")

        for src, dst in ((old_global, new_global), (old_custom, new_custom), (old_config, new_config)):
            try:
                if os.path.exists(src) and os.path.abspath(src) != os.path.abspath(dst):
                    shutil.copy2(src, dst)
            except Exception as e:
                return False, f"迁移配置文件失败: {e}"

        try:
            if old_store:
                with cleaner_core.JobLock(old_store.directory):
                    old_store.backup_to(target_dir)
        except Exception as e:
            return False, f"迁移维护配置失败: {e}"
        self.config_dir = target_dir
        self._refresh_config_paths()
        self._save_config_locator()
        self.save_global_settings()
        if hasattr(self, "pg_clean"):
            self.pg_clean.save_custom_rules()
        if self.global_settings.get("auto_save", True) and hasattr(self, "pg_clean"):
            self.save_order_state()
        return True, ""

    def save_global_settings(self):
        try:
            with self._settings_lock:
                settings_copy = dict(self.global_settings)
            write_json_file_atomic(self.global_settings_path, settings_copy, ensure_ascii=False, indent=2)
        except Exception as e:
            log_background_error("保存全局设置失败", e)

    def import_rules_from_path(self, path, source_name="规则集"):
        if hasattr(self, "pg_clean") and self.pg_clean.import_rules_from_path(path, source_name):
            self.switchTo(self.pg_clean)

    def build_export_log_text(self):
        sections = [
            "C盘强力清理工具 日志导出",
            f"导出时间: {time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"软件版本: {CURRENT_VERSION}",
            f"Python版本: {sys.version.split()[0]}",
            f"运行路径: {display_path(sys.executable if getattr(sys, 'frozen', False) else __file__)}",
            f"配置目录: {display_path(self.config_dir)}",
            f"更新通道: {self.global_settings.get('update_channel', 'stable')}",
            ""
        ]

        session_text = get_session_log_text().strip()
        sections.append("===== 会话日志 =====")
        sections.append(session_text if session_text else "(无)")
        sections.append("")

        page_logs = [
            ("常规清理", getattr(self.pg_clean, "log", None)),
            ("大文件扫描", getattr(self.pg_big, "log", None)),
            ("应用强力卸载", getattr(self.pg_uninstall, "log", None)),
            ("定时任务", getattr(self.pg_schedule, "log", None)),
            ("更多清理", getattr(self.pg_more, "log", None)),
        ]
        for title, widget in page_logs:
            text = ""
            try:
                text = widget.toPlainText().strip() if widget is not None else ""
            except Exception as e:
                log_background_error(f"读取{title}日志控件失败", e)
                text = ""
            sections.append(f"===== {title} 页面日志 =====")
            sections.append(text if text else "(无)")
            sections.append("")

        return "\n".join(sections).rstrip() + "\n"

    def export_logs_to_path(self, path):
        if not path:
            return False, "导出路径不能为空"
        try:
            target = os.path.abspath(os.path.expandvars(path))
            write_text_file_atomic(target, self.build_export_log_text(), encoding="utf-8")
            append_session_log_line(f"[{time.strftime('%H:%M:%S')}] [日志导出] {target}")
            return True, ""
        except Exception as e:
            log_background_error("导出日志失败", e)
            return False, format_exception_text(e)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            if self.global_settings.get("tray_enabled", False) and self.isMinimized() and not self._tray_exit_requested:
                QTimer.singleShot(0, self._hide_to_tray)

    def closeEvent(self, event):
        if self.global_settings.get("tray_enabled", False) and not self._tray_exit_requested:
            event.ignore()
            self._hide_to_tray()
            return
        maintenance = getattr(self, "pg_checkup", None)
        if self._has_active_storage_task():
            if maintenance is not None:
                maintenance.stop.set()
            for page in self._active_tool_pages():
                page.stop.set()
            InfoBar.warning("任务进行中", "正在停止扫描或等待系统维护完成，请稍后退出", parent=self)
            event.ignore()
            return
        if self.pg_clean._layout_timer.isActive():
            self.pg_clean._layout_timer.stop()
            self.pg_clean._save_layout()
        self._prepare_shutdown()
        self._save_before_exit()
        super().closeEvent(event)
        QTimer.singleShot(0, QApplication.quit)

    def _save_before_exit(self):
        if not self.global_settings.get("auto_save", True):
            return
        try:
            self.pg_clean._sync()
            with self._targets_lock:
                targets_snapshot = list(self.targets)
            custom_payload = [
                item
                for item in (serialize_rule_entry(t) for t in targets_snapshot if parse_rule_entry(t) and parse_rule_entry(t)[5])
                if item is not None
            ]
            state_payload = build_saved_rule_state(targets_snapshot)
            custom_path = self.custom_rules_path
            config_path = self.config_path

            write_json_file_atomic(custom_path, custom_payload, ensure_ascii=False, indent=2, durable=True)
            write_json_file_atomic(config_path, state_payload, ensure_ascii=False, indent=2, durable=True)
        except Exception as e:
            log_background_error("关闭窗口时自动保存失败", e)

    def _active_tool_pages(self):
        dialog = getattr(self, "_active_tool_dialog", None)
        pages = [dialog.page] if dialog is not None else []
        pages.extend(getattr(getattr(self, "pg_toolbox", None), "embedded_tools", {}).values())
        return pages

    def _has_active_storage_task(self):
        return bool(getattr(getattr(self, "pg_checkup", None), "busy", False)
                    or any(page.busy for page in self._active_tool_pages()))

    def _is_shutting_down(self):
        return bool(getattr(self, "_shutting_down", False))

    def _prepare_shutdown(self):
        if getattr(self, "_shutting_down", False):
            return
        self._shutting_down = True
        self.clean_stop.set()
        self.uninstall_stop.set()
        self.big_stop.set()
        self.more_stop.set()
        self.toolbox_stop.set()
        maintenance = getattr(self, "pg_checkup", None)
        if maintenance is not None:
            maintenance.stop.set()
        toolbox = getattr(self, "pg_toolbox", None)
        if toolbox is not None and hasattr(toolbox, "wait_for_active_task"):
            try:
                if not toolbox.wait_for_active_task(timeout=8.0):
                    append_session_log_line(
                        f"[{time.strftime('%H:%M:%S')}] [安全退出] 工具箱任务未在等待时间内结束，"
                        "可识别半成品与断点记录将保留供下次继续"
                    )
            except Exception as e:
                log_background_error("等待工具箱任务安全停止失败", e)
        self._lazy_switch_token += 1
        self._lazy_switch_pending.clear()
        self._lazy_target_route = ""
        for timer_name in ("_big_flush_timer", "_uninstall_flush_timer", "_more_flush_timer"):
            timer = getattr(self, timer_name, None)
            try:
                if timer is not None:
                    timer.stop()
            except Exception:
                pass
        self._pending_big_rows.clear()
        self._pending_uninstall_rows.clear()
        self._pending_more_rows.clear()
        tray_icon = getattr(self, "_tray_icon", None)
        if tray_icon is not None:
            try:
                tray_icon.hide()
                tray_icon.setContextMenu(None)
                tray_icon.activated.disconnect()
            except Exception:
                pass
            try:
                tray_icon.deleteLater()
            except Exception:
                pass
            self._tray_icon = None
        self._tray_menu = None
        self._tray_restore_action = None
        self._tray_exit_action = None

    def _setup_navigation_widget(self, force_rebuild=False):
        saved_style = str(self.global_settings.get("sidebar_style", "vertical")).strip().lower()
        if saved_style not in SIDEBAR_STYLE_LABELS:
            saved_style = "vertical"
        style = self._effective_sidebar_style(saved_style)
        self._sidebar_style = saved_style
        self._effective_sidebar_style_value = style

        current_nav = getattr(self, "navigationInterface", None)
        need_horizontal = style == "horizontal"
        is_horizontal_nav = isinstance(current_nav, NavigationInterface) and not isinstance(current_nav, NavigationBar)
        is_vertical_nav = isinstance(current_nav, NavigationBar)

        if not force_rebuild:
            if need_horizontal and is_horizontal_nav:
                current_nav.setExpandWidth(200)
                current_nav.setCollapsible(True)
                return
            if not need_horizontal and is_vertical_nav:
                current_nav.setFixedWidth(self._nav_bar_width())
                return

        if current_nav is not None:
            try:
                self.hBoxLayout.removeWidget(current_nav)
            except Exception:
                pass
            current_nav.hide()
            current_nav.deleteLater()

        if need_horizontal:
            self.navigationInterface = NavigationInterface(self, showReturnButton=True, collapsible=True)
            self.navigationInterface.setExpandWidth(200)
            self.navigationInterface.setCollapsible(True)
            self.navigationInterface.displayModeChanged.connect(self.titleBar.raise_)
        else:
            self.navigationInterface = NavigationBar(self)
            self.navigationInterface.setFixedWidth(self._nav_bar_width())

        self.hBoxLayout.insertWidget(0, self.navigationInterface)
        self.titleBar.raise_()

    def _effective_sidebar_style(self, style=None):
        raw_style = str(style or self.global_settings.get("sidebar_style", "vertical")).strip().lower()
        if raw_style not in SIDEBAR_STYLE_LABELS:
            raw_style = "vertical"
        return raw_style

    def _nav_bar_width(self):
        return 76

    def _nav_bar_item_width(self):
        return max(64, self._nav_bar_width() - 12)

    def _nav_bar_display_text(self, text):
        if getattr(self, "language_code", "zh_cn") != "en_us":
            return text
        compact = {
            "Standard Cleanup": "Clean",
            "Rule Store": "Store",
            "Scheduled Tasks": "Tasks",
            "Toolbox": "Tools",
            "One-click Checkup": "Checkup",
            "Large File Scan": "Files",
            "Force Uninstall": "Uninstall",
            "More Cleanup": "More",
            "Settings": "Settings",
            "About": "About",
        }
        return compact.get(str(text or ""), text)

    def _polish_vertical_nav_item(self, widget, text=""):
        if not isinstance(getattr(self, "navigationInterface", None), NavigationBar) or widget is None:
            return
        try:
            widget.setFixedSize(self._nav_bar_item_width(), 58)
            if text and hasattr(widget, "setToolTip"):
                widget.setToolTip(text)
        except Exception:
            pass

    def _polish_vertical_nav_items(self):
        nav = getattr(self, "navigationInterface", None)
        if not isinstance(nav, NavigationBar):
            return
        try:
            for widget in nav.items.values():
                text = widget.text() if hasattr(widget, "text") else ""
                self._polish_vertical_nav_item(widget, text)
        except Exception:
            pass

    def _get_lazy_placeholder(self, attr_name):
        placeholder = self._lazy_placeholders.get(attr_name)
        if placeholder is not None:
            return placeholder
        route_key = self._lazy_route_keys[attr_name]
        placeholder = LazyPagePlaceholder(route_key, self)
        self._lazy_placeholders[attr_name] = placeholder
        return placeholder

    def _ensure_lazy_page(self, attr_name):
        page = getattr(self, attr_name, None)
        if page is not None:
            return page
        factory = self._lazy_page_factories.get(attr_name)
        if factory is None:
            raise ValueError(f"未知的延迟页面: {attr_name}")
        page = factory()
        setattr(self, attr_name, page)

        placeholder = self._lazy_placeholders.get(attr_name)
        current_widget = self.stackedWidget.currentWidget()
        placeholder_is_current = placeholder is not None and current_widget is placeholder

        if self.stackedWidget.indexOf(page) < 0:
            self.stackedWidget.addWidget(page)

        if placeholder_is_current:
            self.stackedWidget.setCurrentWidget(page)

        def _discard_placeholder(ph):
            if ph is None:
                return
            idx = self.stackedWidget.indexOf(ph)
            if idx >= 0:
                self.stackedWidget.removeWidget(ph)
            ph.hide()
            ph.deleteLater()

        if placeholder is not None and not placeholder_is_current:
            idx = self.stackedWidget.indexOf(placeholder)
            if idx >= 0:
                self.stackedWidget.removeWidget(placeholder)
            placeholder.hide()
            placeholder.deleteLater()
            self._lazy_placeholders.pop(attr_name, None)
        elif placeholder is not None and placeholder_is_current:
            self._lazy_placeholders.pop(attr_name, None)
            QTimer.singleShot(0, lambda ph=placeholder: _discard_placeholder(ph))

        if attr_name == "pg_big" and self._detected_disk_info and hasattr(page, "_on_disk_ready"):
            try:
                page._on_disk_ready(*self._detected_disk_info)
            except Exception:
                pass
        self.apply_language_to_widget(page)
        self._updateStackedBackground()
        return page

    def _register_nav_items(self):
        self._add_nav_page(self.pg_clean, FIF.BROOM, "常规清理")
        self._add_lazy_nav_page("pg_rule_store", FIF.DOCUMENT, "规则商店")
        self._add_lazy_nav_page("pg_schedule", FIF.SYNC, "定时任务")
        self._add_lazy_nav_page("pg_toolbox", FIF.DEVELOPER_TOOLS, "工具箱")
        self._add_lazy_nav_page("pg_big", FIF.ZOOM, "大文件扫描")
        self._add_lazy_nav_page("pg_uninstall", FIF.APPLICATION, "应用强力卸载")
        self._add_lazy_nav_page("pg_more", FIF.MORE, "更多清理")
        self._add_lazy_nav_page("pg_setting", FIF.SETTING, "设置", position=NavigationItemPosition.BOTTOM)
        self._add_nav_action("about", FIF.INFO, "关于", self._about, position=NavigationItemPosition.BOTTOM)

    def _add_nav_page(self, interface, icon, text, position=NavigationItemPosition.TOP, isTransparent=False):
        if not interface.objectName():
            raise ValueError("The object name of `interface` can't be empty string.")

        interface.setProperty("isStackedTransparent", isTransparent)
        if self.stackedWidget.indexOf(interface) < 0:
            self.stackedWidget.addWidget(interface)

        route_key = interface.objectName()
        nav_text = self.tr_text(text)
        def on_click(checked=False, page=interface):
            self._lazy_target_route = ""
            self._lazy_switch_token += 1
            self._switch_interface(page, self.PAGE_SWITCH_DURATION_MS)

        if isinstance(self.navigationInterface, NavigationBar):
            display_text = self._nav_bar_display_text(nav_text)
            item = self.navigationInterface.addItem(
                routeKey=route_key,
                icon=icon,
                text=display_text,
                onClick=on_click,
                position=position
            )
            self._polish_vertical_nav_item(item, nav_text)
        else:
            self.navigationInterface.addItem(
                routeKey=route_key,
                icon=icon,
                text=nav_text,
                onClick=on_click,
                position=position,
                tooltip=nav_text
            )

        if not self._nav_connected:
            self.stackedWidget.currentChanged.connect(self._onCurrentInterfaceChanged)
            self._nav_connected = True

        if self.stackedWidget.count() == 1:
            self.navigationInterface.setCurrentItem(route_key)
            qrouter.setDefaultRouteKey(self.stackedWidget, route_key)

        self._updateStackedBackground()

    def _add_lazy_nav_page(self, attr_name, icon, text, position=NavigationItemPosition.TOP, isTransparent=False):
        interface = getattr(self, attr_name, None) or self._get_lazy_placeholder(attr_name)
        if not interface.objectName():
            raise ValueError("The object name of `interface` can't be empty string.")

        interface.setProperty("isStackedTransparent", isTransparent)
        if self.stackedWidget.indexOf(interface) < 0:
            self.stackedWidget.addWidget(interface)

        route_key = interface.objectName()
        nav_text = self.tr_text(text)
        on_click = lambda checked=False, name=attr_name: self._switch_to_lazy_page(name)

        if isinstance(self.navigationInterface, NavigationBar):
            display_text = self._nav_bar_display_text(nav_text)
            item = self.navigationInterface.addItem(
                routeKey=route_key,
                icon=icon,
                text=display_text,
                onClick=on_click,
                position=position
            )
            self._polish_vertical_nav_item(item, nav_text)
        else:
            self.navigationInterface.addItem(
                routeKey=route_key,
                icon=icon,
                text=nav_text,
                onClick=on_click,
                position=position,
                tooltip=nav_text
            )

        if not self._nav_connected:
            self.stackedWidget.currentChanged.connect(self._onCurrentInterfaceChanged)
            self._nav_connected = True

        if self.stackedWidget.count() == 1:
            self.navigationInterface.setCurrentItem(route_key)
            qrouter.setDefaultRouteKey(self.stackedWidget, route_key)

        self._updateStackedBackground()

    def _switch_to_lazy_page(self, attr_name):
        if self._is_shutting_down():
            return
        self._lazy_switch_token += 1
        switch_token = self._lazy_switch_token
        page = getattr(self, attr_name, None)
        if page is not None:
            self._lazy_target_route = ""
            if switch_token != self._lazy_switch_token:
                return
            self._switch_interface(page, self.LAZY_PAGE_SWITCH_DURATION_MS)
            QTimer.singleShot(15, lambda p=page, token=switch_token: self._activate_lazy_page_content(p, token))
            return

        placeholder = self._get_lazy_placeholder(attr_name)
        self._lazy_target_route = placeholder.objectName()
        try:
            self.navigationInterface.setCurrentItem(placeholder.objectName())
        except Exception:
            pass
        if attr_name in self._lazy_switch_pending:
            return

        self._lazy_switch_pending.add(attr_name)

        def build_and_switch():
            try:
                if self._is_shutting_down():
                    return
                if switch_token != self._lazy_switch_token:
                    return
                page = self._ensure_lazy_page(attr_name)
                if switch_token != self._lazy_switch_token:
                    return
                self._switch_interface(page, self.LAZY_PAGE_SWITCH_DURATION_MS)
                QTimer.singleShot(15, lambda p=page, token=switch_token: self._activate_lazy_page_content(p, token))
            except Exception as e:
                log_background_error(f"切换延迟页面失败:{attr_name}", e)
                self._lazy_target_route = ""
            finally:
                self._lazy_switch_pending.discard(attr_name)

        QTimer.singleShot(0, build_and_switch)

    def _activate_lazy_page_content(self, page, switch_token, retry=0):
        if self._is_shutting_down():
            return
        if page is None or switch_token != self._lazy_switch_token:
            return
        if self.stackedWidget.currentWidget() is not page:
            if retry < 6:
                QTimer.singleShot(20, lambda p=page, token=switch_token, r=retry + 1: None if self._is_shutting_down() else self._activate_lazy_page_content(p, token, r))
            return
        ensure_fn = getattr(page, "_ensure_content", None)
        if not callable(ensure_fn):
            return
        try:
            ensure_fn(immediate=False)
        except TypeError:
            ensure_fn()

    def _onCurrentInterfaceChanged(self, index):
        widget = self.stackedWidget.widget(index)
        if widget is None:
            return

        route_key = widget.objectName()
        pending_route = getattr(self, "_lazy_target_route", "")
        if pending_route:
            if route_key != pending_route:
                self._updateStackedBackground()
                return
            self._lazy_target_route = ""

        self.navigationInterface.setCurrentItem(route_key)
        qrouter.push(self.stackedWidget, route_key)
        self._updateStackedBackground()

    def _switch_interface(self, interface, duration=None):
        if self._is_shutting_down():
            return
        if interface is None:
            return
        if hasattr(interface, "verticalScrollBar") and callable(getattr(interface, "verticalScrollBar")):
            try:
                scroll_bar = interface.verticalScrollBar()
                if scroll_bar is not None:
                    scroll_bar.setValue(0)
            except Exception:
                pass
        self.stackedWidget.view.setCurrentWidget(interface, duration=duration or self.PAGE_SWITCH_DURATION_MS)

    def switchTo(self, interface):
        self._switch_interface(interface, self.PAGE_SWITCH_DURATION_MS)

    def _add_nav_action(self, route_key, icon, text, on_click, position=NavigationItemPosition.BOTTOM):
        callback = (lambda checked=False: on_click())
        nav_text = self.tr_text(text)
        if isinstance(self.navigationInterface, NavigationBar):
            display_text = self._nav_bar_display_text(nav_text)
            item = self.navigationInterface.addItem(
                routeKey=route_key,
                icon=icon,
                text=display_text,
                onClick=callback,
                selectable=False,
                position=position
            )
            self._polish_vertical_nav_item(item, nav_text)
        else:
            self.navigationInterface.addItem(
                routeKey=route_key,
                icon=icon,
                text=nav_text,
                onClick=callback,
                selectable=False,
                position=position,
                tooltip=nav_text
            )

    def _init_nav(self):
        self._setup_navigation_widget()
        self._register_nav_items()

    def _init_win(self):
        self.resize(1200, 700); self.setMinimumSize(940, 560); self.setWindowTitle(f"{self.tr_text('C盘强力清理工具')} v{CURRENT_VERSION}")
        self.setMicaEffectEnabled(True)
        icon_path = resource_path(os.path.join("assets", "icon.ico"))
        if os.path.exists(icon_path): self.setWindowIcon(QIcon(icon_path))
        scr=QApplication.primaryScreen()
        if scr: g=scr.availableGeometry(); self.move((g.width()-self.width())//2,(g.height()-self.height())//2)

    def _init_tray(self):
        if not self.global_settings.get("tray_enabled", False):
            return
        if self._ensure_tray():
            self._update_tray_visibility()
            return

        self.global_settings["tray_enabled"] = False
        self.global_settings["tray_start_hidden"] = False
        try:
            threading.Thread(target=self.save_global_settings, daemon=True).start()
        except Exception as e:
            log_sampled_background_error("异步保存托盘设置失败", e)

    def _ensure_tray(self):
        if self._tray_icon is not None:
            return True
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False

        self._tray_icon = QSystemTrayIcon(self)
        tray_icon = self.windowIcon()
        if tray_icon.isNull():
            icon_path = resource_path(os.path.join("assets", "icon.ico"))
            if os.path.exists(icon_path):
                tray_icon = QIcon(icon_path)
        self._tray_icon.setIcon(tray_icon)
        self._tray_icon.setToolTip(f"{self.tr_text('C盘强力清理工具')} v{CURRENT_VERSION}")

        self._tray_menu = QMenu(self)
        self._tray_restore_action = QAction(self.tr_text("显示主窗口"), self)
        self._tray_restore_action.triggered.connect(self._restore_from_tray)
        self._tray_exit_action = QAction(self.tr_text("退出"), self)
        self._tray_exit_action.triggered.connect(self._exit_from_tray)
        self._tray_menu.addAction(self._tray_restore_action)
        self._tray_menu.addSeparator()
        self._tray_menu.addAction(self._tray_exit_action)
        self._tray_icon.setContextMenu(self._tray_menu)
        self._tray_icon.activated.connect(self._on_tray_activated)
        return True

    def _update_tray_visibility(self):
        if self._tray_icon is None:
            return
        if self.global_settings.get("tray_enabled", False):
            self._tray_icon.show()
        else:
            self._tray_icon.hide()

    def set_tray_enabled(self, enabled):
        enabled = bool(enabled)
        if enabled and not self._ensure_tray():
            return False, "当前系统不支持系统托盘，无法启用托盘运行"
        self.global_settings["tray_enabled"] = enabled
        if not enabled:
            self.global_settings["tray_start_hidden"] = False
        self.save_global_settings()
        self._update_tray_visibility()
        if not enabled and self.isHidden():
            self._restore_from_tray()
        return True, "托盘运行已开启" if enabled else "托盘运行已关闭"

    def _apply_initial_tray_state(self):
        if not self.global_settings.get("tray_enabled", False):
            return
        if not self.global_settings.get("tray_start_hidden", False):
            return
        if self._tray_exit_requested:
            return
        self._hide_to_tray()

    def _show_tray_notice(self):
        if self._tray_icon is None or self._tray_notice_shown:
            return
        self._tray_notice_shown = True
        try:
            self._tray_icon.showMessage(
                self.tr_text("C盘强力清理工具"),
                self.tr_text("软件已隐藏到系统托盘，可双击托盘图标恢复，或在托盘菜单中直接退出。"),
                QSystemTrayIcon.MessageIcon.Information,
                2500
            )
        except Exception as e:
            log_sampled_background_error("托盘提示", e, limit=2)

    def _hide_to_tray(self):
        if self._is_shutting_down():
            return
        if not self.global_settings.get("tray_enabled", False):
            return
        self._update_tray_visibility()
        self.hide()
        self._show_tray_notice()

    def _restore_from_tray(self):
        if self._is_shutting_down():
            return
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _exit_from_tray(self):
        maintenance = getattr(self, "pg_checkup", None)
        if self._has_active_storage_task():
            if maintenance is not None:
                maintenance.stop.set()
            for page in self._active_tool_pages():
                page.stop.set()
            self._restore_from_tray()
            InfoBar.warning("任务进行中", "正在停止扫描或等待系统维护完成，请稍后退出", parent=self)
            return
        self._tray_exit_requested = True
        self._prepare_shutdown()
        self._save_before_exit()
        self.hide()
        QTimer.singleShot(0, QApplication.quit)

    def _on_tray_activated(self, reason):
        if self._is_shutting_down():
            return
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.isHidden() or self.isMinimized():
                self._restore_from_tray()
            else:
                self._hide_to_tray()

    def _conn(self):
        self.sig.clean_log.connect(lambda t: self._page_log(self.pg_clean, t))
        self.sig.clean_prog.connect(lambda v, m: self._page_prog(self.pg_clean, v, m))
        self.sig.clean_done.connect(self._clean_done)

        self.sig.big_log.connect(lambda t: self._page_log(self.pg_big, t))
        self.sig.big_clr.connect(self._reset_big_results)
        self.sig.big_add_batch.connect(self._queue_big_add_batch)
        self.sig.big_prog.connect(self._big_prog); self.sig.big_done.connect(self._big_done); self.sig.big_scan_count.connect(self._big_scan_count)

        self.sig.uninst_log.connect(lambda t: self._page_log(self.pg_uninstall, t))
        self.sig.uninst_prog.connect(lambda v, m: self._page_prog(self.pg_uninstall, v, m))
        self.sig.uninst_done.connect(self._uninst_done)
        self.sig.uninst_clr.connect(self._reset_uninstall_results)
        self.sig.uninst_add_batch.connect(self._queue_uninstall_add_batch)

        self.sig.more_log.connect(lambda t: self._page_log(self.pg_more, t))
        self.sig.more_prog.connect(lambda v, m: self._page_prog(self.pg_more, v, m))
        self.sig.more_done.connect(self._more_done)
        self.sig.more_clr.connect(self._reset_more_results)
        self.sig.more_add_batch.connect(self._queue_more_add_batch)

        self.sig.update_found.connect(self._show_update_dialog)
        self.sig.update_status.connect(self._show_update_status)
        self.sig.update_latest.connect(self._set_latest_version_text)

    def _set_latest_version_text(self, text):
        self._latest_version_text = str(text)
        setting_page = getattr(self, "pg_setting", None)
        if setting_page is not None:
            setting_page.set_latest_version_text(self._latest_version_text)

    def _reset_big_results(self):
        self._pending_big_rows.clear()
        self._big_flush_timer.stop()
        self.pg_big.reset_result_view()

    def _reset_uninstall_results(self):
        self._pending_uninstall_rows.clear()
        self._uninstall_flush_timer.stop()
        self.pg_uninstall.reset_result_view()

    def _reset_more_results(self):
        self._pending_more_rows.clear()
        self._more_flush_timer.stop()
        self.pg_more.reset_result_view()

    def _request_disk_detect(self, force=False):
        if self._is_shutting_down():
            return
        try:
            with self._disk_detect_lock:
                if self._disk_detecting:
                    return
                now = time.time()
                if force and now - self._last_forced_disk_detect_ts < 8:
                    return
                self._disk_detecting = True
                if force:
                    self._last_forced_disk_detect_ts = now
            threading.Thread(target=self._async_detect, args=(force,), daemon=True).start()
        except Exception as e:
            log_sampled_background_error("请求磁盘检测失败", e)

    def _async_detect(self, force=False):
        try:
            if self._is_shutting_down():
                return
            if force:
                threads, dtype = get_scan_threads("C")
                try:
                    drives = _load_scan_cache()
                    drives["C"] = {"threads": threads, "dtype": dtype, "ts": time.time()}
                    _save_scan_cache(drives)
                except Exception as e:
                    log_sampled_background_error("更新磁盘检测缓存失败", e)
            else:
                threads, dtype = get_scan_threads_cached("C")
            if not self._is_shutting_down():
                self._detected_disk_info = (dtype, threads)
                self.sig.disk_ready.emit(dtype, threads)
        finally:
            with self._disk_detect_lock:
                self._disk_detecting = False

    def check_updates(self, manual=False):
        if self._is_shutting_down():
            return
        with self._update_lock:
            if self._update_checking:
                if manual:
                    InfoBar.warning("请稍候", "正在检查更新，请稍后再试", parent=self)
                return
            self._update_checking = True
        threading.Thread(target=self._check_update_worker, args=(manual,), daemon=True).start()

    def _get_latest_update(self):
        with _urlopen(UPDATE_JSON_URL, timeout=8) as r:
            raw_text = r.read().decode("utf-8")

        payload = _load_update_payload(raw_text)
        if not payload:
            raise ValueError("更新信息解析失败")

        def _extract_entries(obj):
            if isinstance(obj, list):
                return [x for x in obj if isinstance(x, dict)]
            if not isinstance(obj, dict):
                return []

            if isinstance(obj.get("versions"), list):
                return [x for x in obj["versions"] if isinstance(x, dict)]

            entries = []
            for k in ("stable", "beta", "latest"):
                if isinstance(obj.get(k), dict):
                    entries.append(obj[k])
            if entries:
                return entries

            if any(k in obj for k in ("version", "tag", "name")):
                return [obj]
            return []

        channel = self.global_settings.get("update_channel", "stable")
        candidates = []

        for item in _extract_entries(payload):
            ver = item.get("version") or item.get("tag") or item.get("name") or ""
            url = item.get("url") or item.get("download_url") or item.get("download") or ""
            changelog = item.get("changelog") or item.get("notes") or item.get("desc") or ""
            if not ver:
                continue
            if channel == "stable" and (_is_prerelease(ver) or bool(item.get("prerelease", False))):
                continue
            candidates.append((ver, url, changelog))

        if not candidates:
            return None

        return max(candidates, key=lambda x: _version_key(x[0]))

    def _check_update_worker(self, manual=False):
        try:
            if self._is_shutting_down():
                return
            latest = self._get_latest_update()
            if self._is_shutting_down():
                return
            if latest:
                self.sig.update_latest.emit(f"最新版本：v{latest[0]}")
            else:
                self.sig.update_latest.emit("最新版本：未获取到")

            if latest and _version_key(latest[0]) > _version_key(CURRENT_VERSION):
                self.sig.update_found.emit(latest[0], latest[1], latest[2])
            elif manual:
                self.sig.update_status.emit("success", "提示", "当前已是最新版本")
        except Exception as e:
            if not self._is_shutting_down():
                self.sig.update_latest.emit("最新版本：获取失败")
            if manual and not self._is_shutting_down():
                self.sig.update_status.emit("error", "检查失败", f"无法获取更新信息: {e}")
        finally:
            with self._update_lock:
                self._update_checking = False

    def _show_update_dialog(self, version, url, changelog):
        if MessageBox(f"发现新版本 v{version}", f"更新内容：\n{changelog}\n\n是否立即前往下载？", self.window()).exec() and url:
            import webbrowser

            webbrowser.open(url)

    def _show_update_status(self, level, title, content):
        bar_fn = {
            "success": InfoBar.success,
            "warning": InfoBar.warning,
            "error": InfoBar.error
        }.get(level, InfoBar.success)
        bar_fn(title, content, orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP, duration=3500, parent=self)

    def _ts(self): return time.strftime("%H:%M:%S")

    def _request_memory_trim(self, force=False):
        threading.Thread(target=trim_process_memory, args=(force,), daemon=True).start()

    def _page_log(self, page, t):
        line=f"[{self._ts()}] {t}"
        append_session_log_line(line)
        append_capped_log(page.log, line)
        if page is not self.pg_clean:
            page.footer.set_status(t[:80])

    def _page_prog(self, page, v, m):
        if m <= 0:
            page.pb.setRange(0, 0)
            page.footer.set_status(self.tr_text("已处理 {count} 项").format(count=v))
        else:
            page.pb.setRange(0, max(1, m))
            page.pb.setValue(v)
            pct = int(v * 100 / max(1, m))
            page.footer.set_status(f"{v} / {m}", pct)

    def _big_prog(self, v, m):
        if m <= 0:
            self.pg_big.pb.setRange(0, 0)
        else:
            self.pg_big.pb.setRange(0, max(1, m))
            self.pg_big.pb.setValue(v)
            pct = int(v * 100 / max(1, m))
            self.pg_big.footer.set_status(self.pg_big.sl.text().split("  ")[0], pct)

    def _big_scan_count(self, scanned):
        self.pg_big.sl.setText(f"已扫描 {max(0, int(scanned))} 个文件")

    def _big_done(self, level, msg):
        self._flush_big_rows()
        self.pg_big.pb.setRange(0, 100)
        self.pg_big.pb.setValue(0)
        self.pg_big.sl.setText("完成" if level == "success" else msg[:80])
        line = f"[{self._ts()}] [完成] {msg}"
        append_capped_log(self.pg_big.log, line)
        bar_fn = {
            "success": InfoBar.success,
            "warning": InfoBar.warning,
            "error": InfoBar.error
        }.get(level, InfoBar.success)
        bar_fn("完成" if level == "success" else "提示", msg, orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP, duration=4000, parent=self)
        self._request_memory_trim(force=True)

    def _finish_page(self, page, msg, title="完成"):
        page.pb.setRange(0, 100)
        page.pb.setValue(0)
        status = self.tr_text(title)
        page.sl.setText(status)
        append_capped_log(page.log, f"[{self._ts()}] [{status}] {msg}")
        notify = InfoBar.error if title == "失败" else InfoBar.success if title == "完成" else InfoBar.warning
        notify(status, msg, orient=Qt.Orientation.Horizontal, isClosable=True, position=InfoBarPosition.TOP, duration=4000, parent=self)
        self._request_memory_trim(force=True)

    def _clean_done(self, msg):
        title = "失败" if msg.startswith("任务失败:") else getattr(self.pg_clean, "_task_status", "完成")
        self._finish_page(self.pg_clean, msg, title)

    def _uninst_done(self, msg):
        self._flush_uninstall_rows()
        overflow = getattr(self.pg_uninstall, "_display_overflow_count", 0)
        if overflow > 0:
            msg = f"{msg}；界面仅显示前 {UNINSTALL_TABLE_MAX_ROWS} 项，另有 {overflow} 项未展开"
        self._finish_page(self.pg_uninstall, msg)

    def _more_done(self, msg):
        self._flush_more_rows()
        overflow = getattr(self.pg_more, "_display_overflow_count", 0)
        if overflow > 0:
            msg = f"{msg}；界面仅显示前 {MORE_TABLE_MAX_ROWS} 项，另有 {overflow} 项未展开"
        self._finish_page(self.pg_more, msg)

    def _queue_big_add_batch(self, rows):
        if not rows:
            return
        self._pending_big_rows.extend(rows)
        if not self._big_flush_timer.isActive():
            self._big_flush_timer.start(UI_BATCH_INTERVAL_MS)

    def _flush_big_rows(self):
        if not self._pending_big_rows:
            return
        chunk = self._pending_big_rows[:UI_BATCH_CHUNK]
        del self._pending_big_rows[:len(chunk)]
        rows = []
        for sz_str, pa in chunk:
            size_int = int(sz_str)
            rows.append({
                "checked": False,
                "name": os.path.basename(pa) if pa else "",
                "size": size_int,
                "size_text": human_size(size_int),
                "path": pa
            })
        self.pg_big.add_result_rows(rows)
        if self._pending_big_rows:
            self._big_flush_timer.start(0)

    def _queue_more_add_batch(self, rows):
        if not rows:
            return
        self._pending_more_rows.extend(rows)
        if not self._more_flush_timer.isActive():
            self._more_flush_timer.start(UI_BATCH_INTERVAL_MS)

    def _flush_more_rows(self):
        if not self._pending_more_rows:
            return
        chunk = self._pending_more_rows[:UI_BATCH_CHUNK]
        del self._pending_more_rows[:len(chunk)]
        rows = []
        for item in chunk:
            chk, tp, nm, det, pa = item[:5]
            row = {
                "checked": bool(chk),
                "type": tp,
                "name": nm,
                "detail": det,
                "path": pa
            }
            if len(item) > 5 and isinstance(item[5], dict):
                row["duplicate_check"] = dict(item[5])
            rows.append(row)
        self.pg_more.add_result_rows(rows)
        if self._pending_more_rows:
            self._more_flush_timer.start(0)

    def _queue_uninstall_add_batch(self, rows):
        if not rows:
            return
        self._pending_uninstall_rows.extend(rows)
        if not self._uninstall_flush_timer.isActive():
            self._uninstall_flush_timer.start(UI_BATCH_INTERVAL_MS)

    def _flush_uninstall_rows(self):
        if not self._pending_uninstall_rows:
            return
        chunk = self._pending_uninstall_rows[:UI_BATCH_CHUNK]
        del self._pending_uninstall_rows[:len(chunk)]
        rows = []
        for item in chunk:
            icon_path = item.get("icon_path", "")

            category = item.get("category", "用户")
            is_risky = bool(item.get("is_risky", False))
            risk_reason = item.get("risk_reason", "")

            rows.append({
                "checked": False,
                "category": category,
                "name": item.get("name", ""),
                "version": item.get("version", ""),
                "publisher": item.get("publisher", ""),
                "location": item.get("location", ""),
                "cmd": item.get("cmd", ""),
                "quiet_cmd": item.get("quiet_cmd", ""),
                "reg": item.get("reg", ""),
                "icon_path": icon_path,
                "is_risky": is_risky,
                "risk_kind": item.get("risk_kind", ""),
                "risk_reason": risk_reason,
            })
        self.pg_uninstall.add_result_rows(rows)
        if self._pending_uninstall_rows:
            self._uninstall_flush_timer.start(0)

    def _about(self):
        MessageBox(self.tr_text("关于"), f"{self.tr_text('C盘强力清理工具')} v{CURRENT_VERSION}\nQQ交流群：670804369\nUI：Fluent Widgets\nby Kio",self).exec()

def relaunch_as_admin():
    def _show_relaunch_error(message):
        try:
            ctypes.windll.user32.MessageBoxW(
                None,
                str(message),
                "C盘强力清理工具",
                0x00000010
            )
        except Exception:
            print(message, file=sys.stderr)

    try:
        if getattr(sys, "frozen", False):
            params = subprocess.list2cmdline(sys.argv[1:])
        else:
            params = subprocess.list2cmdline([source_entry_point(), *sys.argv[1:]])
        result = ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            sys.executable,
            params or None,
            None,
            1
        )
        if int(result) <= 32:
            _show_relaunch_error("未能获取管理员权限。你可能取消了 UAC 提示，或系统拒绝了提权请求。")
            return False
    except Exception as e:
        _show_relaunch_error(f"启动管理员模式失败：{format_exception_text(e)}")
        return False
    return True

def main():
    if sys.platform != "win32":
        sys.exit(1)

    if "--startup-check" in sys.argv:
        from .diagnostics import run_startup_check
        index = sys.argv.index("--startup-check")
        if index + 1 >= len(sys.argv):
            sys.exit(2)
        sys.exit(run_startup_check(sys.modules[__name__], sys.argv[index + 1]))

    if "--scheduled-clean" in sys.argv:
        permanent_delete = "--scheduled-recycle" not in sys.argv
        features = {arg[len("--feature-"):] for arg in sys.argv if arg.startswith("--feature-")}
        task_name = ""
        if "--scheduled-task-name" in sys.argv:
            try:
                idx = sys.argv.index("--scheduled-task-name")
                task_name = sys.argv[idx + 1]
            except Exception:
                task_name = ""
        if not features:
            features = {"clean"}
        sys.exit(run_scheduled_job(permanent_delete=permanent_delete, features=features, task_name=task_name))

    if not is_admin():
        if relaunch_as_admin():
            sys.exit(0)
        sys.exit(1)
    runtime_settings = load_runtime_global_settings()
    initial_theme_mode = normalize_theme_mode(runtime_settings.get("theme_mode", "auto"))
    app = QApplication(sys.argv); setFontFamilies(["微软雅黑"]); setTheme(resolve_theme_enum(initial_theme_mode)); setThemeColor(get_windows_accent_color())
    w = MainWindow(); w.show(); sys.exit(app.exec())

if __name__=="__main__": main()

