"""计划任务输出解析测试（不改系统任务）。"""

from __future__ import annotations

from arkreminder.tasks import _parse_schtasks_list, build_command, python_executable


def test_parse_schtasks_list_english() -> None:
    text = """
Folder: \\
HostName: PC
TaskName: \\ArknightsReminder.SyncNoon
Next Run Time: 2026/7/21 12:30:00
Status: Ready
Logon Mode: Interactive only
Last Run Time: 2026/7/20 12:30:00
Last Result: 0
Task To Run: C:\\Python\\python.exe -m arkreminder sync
"""
    data = _parse_schtasks_list(text)
    assert data["Status"] == "Ready"
    assert data["Next Run Time"] == "2026/7/21 12:30:00"
    assert "arkreminder sync" in data["Task To Run"]


def test_build_command_uses_python_m() -> None:
    cmd = build_command("sync")
    assert python_executable() in cmd
    assert "-m arkreminder sync" in cmd
