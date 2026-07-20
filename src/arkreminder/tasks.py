"""Windows 计划任务：固定 3 个，不制造垃圾任务。"""

from __future__ import annotations

import logging
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .paths import PROJECT_ROOT
from .prts import CST

log = logging.getLogger(__name__)

TASK_SYNC_NOON = "ArknightsReminder.SyncNoon"
TASK_SYNC_EVENING = "ArknightsReminder.SyncEvening"
TASK_SEND_NEXT = "ArknightsReminder.SendNext"

ALL_TASK_NAMES = (TASK_SYNC_NOON, TASK_SYNC_EVENING, TASK_SEND_NEXT)


class TaskError(RuntimeError):
    """计划任务操作失败。"""


@dataclass(slots=True)
class TaskInfo:
    name: str
    exists: bool
    status: str | None = None
    next_run: str | None = None
    last_run: str | None = None
    last_result: str | None = None
    task_to_run: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "exists": self.exists,
            "status": self.status,
            "next_run": self.next_run,
            "last_run": self.last_run,
            "last_result": self.last_result,
            "task_to_run": self.task_to_run,
        }


def python_executable() -> str:
    return str(Path(sys.executable).resolve())


def project_root() -> Path:
    return PROJECT_ROOT


def build_command(subcommand: str) -> str:
    py = python_executable()
    return f'"{py}" -m arkreminder {subcommand}'


def install_tasks() -> dict[str, str]:
    """安装/覆盖 3 个固定任务。"""
    results: dict[str, str] = {}
    results[TASK_SYNC_NOON] = _register_daily(
        name=TASK_SYNC_NOON,
        subcommand="sync",
        hour=12,
        minute=30,
        description="Arkreminder 每日 12:30 从 PRTS 同步活动",
    )
    results[TASK_SYNC_EVENING] = _register_daily(
        name=TASK_SYNC_EVENING,
        subcommand="sync",
        hour=20,
        minute=30,
        description="Arkreminder 每日 20:30 从 PRTS 同步活动",
    )
    # SendNext 先装占位并禁用；真正时间由 reschedule_send_next 写入
    results[TASK_SEND_NEXT] = _register_send_next_placeholder()
    return results


def uninstall_tasks() -> dict[str, str]:
    return {name: _unregister(name) for name in ALL_TASK_NAMES}


def enable_tasks() -> dict[str, str]:
    return {name: _set_enabled(name, True) for name in ALL_TASK_NAMES}


def disable_tasks() -> dict[str, str]:
    return {name: _set_enabled(name, False) for name in ALL_TASK_NAMES}


def list_tasks() -> list[TaskInfo]:
    return [query_task(name) for name in ALL_TASK_NAMES]


def query_task(name: str) -> TaskInfo:
    proc = _run(
        ["schtasks", "/Query", "/TN", name, "/V", "/FO", "LIST"],
        check=False,
    )
    if proc.returncode != 0:
        return TaskInfo(name=name, exists=False)

    data = _parse_schtasks_list(proc.stdout)
    return TaskInfo(
        name=name,
        exists=True,
        status=_pick(data, "Status", "状态", "模式"),
        next_run=_pick(data, "Next Run Time", "下次运行时间"),
        last_run=_pick(data, "Last Run Time", "上次运行时间"),
        last_result=_pick(data, "Last Result", "上次结果"),
        task_to_run=_pick(data, "Task To Run", "要运行的任务"),
    )


def reschedule_send_next(when: datetime | None) -> str:
    """把 SendNext 指到下一封提醒时间；无待发送则禁用。"""
    if when is None:
        if query_task(TASK_SEND_NEXT).exists:
            return _set_enabled(TASK_SEND_NEXT, False)
        return "missing"

    when = when.astimezone(CST)
    return _register_once(
        name=TASK_SEND_NEXT,
        when=when,
        description="Arkreminder 发送下一封到期提醒邮件",
        enabled=True,
    )


def _register_daily(
    *,
    name: str,
    subcommand: str,
    hour: int,
    minute: int,
    description: str,
) -> str:
    script = f"""
$ErrorActionPreference = 'Stop'
$taskName = {_ps_quote(name)}
$action = New-ScheduledTaskAction -Execute {_ps_quote(python_executable())} -Argument {_ps_quote(f'-m arkreminder {subcommand}')} -WorkingDirectory {_ps_quote(str(project_root()))}
$trigger = New-ScheduledTaskTrigger -Daily -At (Get-Date -Hour {int(hour)} -Minute {int(minute)} -Second 0)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description {_ps_quote(description)} -Force | Out-Null
Write-Output 'ok'
"""
    proc = _run_powershell(script)
    if proc.returncode != 0:
        raise TaskError(f"安装 {name} 失败: {proc.stderr or proc.stdout}")
    return "installed"


def _register_send_next_placeholder() -> str:
    placeholder = datetime.now(CST) + timedelta(days=1)
    placeholder = placeholder.replace(hour=3, minute=59, second=0, microsecond=0)
    _register_once(
        name=TASK_SEND_NEXT,
        when=placeholder,
        description="Arkreminder 发送下一封到期提醒邮件",
        enabled=False,
    )
    return "installed-disabled"


def _register_once(
    *,
    name: str,
    when: datetime,
    description: str,
    enabled: bool,
) -> str:
    when = when.astimezone(CST)
    at_text = when.strftime("%Y-%m-%d %H:%M:%S")
    enabled_ps = "$true" if enabled else "$false"
    script = f"""
$ErrorActionPreference = 'Stop'
$taskName = {_ps_quote(name)}
$action = New-ScheduledTaskAction -Execute {_ps_quote(python_executable())} -Argument {_ps_quote('-m arkreminder send-next')} -WorkingDirectory {_ps_quote(str(project_root()))}
$trigger = New-ScheduledTaskTrigger -Once -At ([datetime]{_ps_quote(at_text)})
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description {_ps_quote(description)} -Force | Out-Null
if (-not {enabled_ps}) {{
  Disable-ScheduledTask -TaskName $taskName | Out-Null
}} else {{
  Enable-ScheduledTask -TaskName $taskName | Out-Null
}}
Write-Output 'ok'
"""
    proc = _run_powershell(script)
    if proc.returncode != 0:
        raise TaskError(f"设置 {name} 失败: {proc.stderr or proc.stdout}")
    return f"scheduled:{at_text}" if enabled else "disabled"


def _unregister(name: str) -> str:
    if not query_task(name).exists:
        return "missing"
    proc = _run(["schtasks", "/Delete", "/TN", name, "/F"], check=False)
    if proc.returncode != 0:
        raise TaskError(f"删除 {name} 失败: {proc.stderr or proc.stdout}")
    return "deleted"


def _set_enabled(name: str, enabled: bool) -> str:
    if not query_task(name).exists:
        return "missing"
    flag = "/ENABLE" if enabled else "/DISABLE"
    proc = _run(["schtasks", "/Change", "/TN", name, flag], check=False)
    if proc.returncode != 0:
        raise TaskError(f"修改 {name} 失败: {proc.stderr or proc.stdout}")
    return "enabled" if enabled else "disabled"


def _run(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    log.debug("run: %s", args)
    # 中文 Windows 下 schtasks 默认输出多为 GBK；PowerShell 多为 UTF-8/系统代码页
    raw = subprocess.run(args, capture_output=True)
    stdout = _decode_windows(raw.stdout)
    stderr = _decode_windows(raw.stderr)
    proc = subprocess.CompletedProcess(
        args=args,
        returncode=raw.returncode,
        stdout=stdout,
        stderr=stderr,
    )
    if check and proc.returncode != 0:
        raise TaskError(proc.stderr or proc.stdout or f"exit {proc.returncode}")
    return proc


def _decode_windows(data: bytes) -> str:
    if not data:
        return ""
    for enc in ("utf-8", "gbk", "cp936", "mbcs"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _run_powershell(script: str) -> subprocess.CompletedProcess[str]:
    return _run(
        [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ],
        check=False,
    )


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _parse_schtasks_list(text: str) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key = key.strip()
        val = val.strip()
        if key:
            data[key] = val
    return data


def _pick(data: dict[str, str], *keys: str) -> str | None:
    for key in keys:
        if key in data and data[key] != "":
            return data[key]
    # 宽松匹配：键名包含目标片段
    for key, val in data.items():
        for target in keys:
            if target and target in key and val != "":
                return val
    return None
