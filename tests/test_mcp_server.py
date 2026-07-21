"""MCP server 工具注册与 handler 测试。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from arkreminder.models import SyncResult
from arkreminder.prts import CST
from arkreminder.state import AppState, Reminder, load_state, make_reminder_id, save_state


def test_create_server_registers_tools() -> None:
    pytest.importorskip("mcp")
    from arkreminder.mcp_server import create_server

    server = create_server()
    # FastMCP 内部工具表
    tools = getattr(server, "_tool_manager", None)
    assert tools is not None
    names = set(tools._tools.keys())  # noqa: SLF001 - 测试内部注册表
    assert "arkreminder_get_due_reminders" in names
    assert "arkreminder_acknowledge_delivery" in names
    assert "arkreminder_status" in names


def test_tool_handlers_drive_service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("mcp")
    from arkreminder.mcp_server import create_server

    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    state_path = tmp_path / "state.json"
    rem = Reminder(
        id=make_reminder_id("MCP活动", "stage", "1d"),
        activity_page="MCP活动",
        kind="stage",
        offset_key="1d",
        offset_hours=24,
        deadline=now + timedelta(hours=8),
        send_at=now - timedelta(minutes=1),
        status="pending",
    )
    save_state(AppState(reminders=[rem]), path=state_path)

    monkeypatch.setattr(
        "arkreminder.service.load_state",
        lambda path=None: load_state(path or state_path),
    )
    monkeypatch.setattr(
        "arkreminder.service.save_state",
        lambda s, path=None: save_state(s, path or state_path),
    )
    monkeypatch.setattr("arkreminder.service.save_config", lambda c: None)
    monkeypatch.setattr("arkreminder.service._safe_reschedule", lambda s: "skipped")
    monkeypatch.setattr(
        "arkreminder.service.load_config",
        lambda: type("C", (), {"reminder_rules": [], "smtp_account": None, "effective_recipient": lambda self=None: None})(),
    )

    class FakeClient:
        def fetch_active_activities(self):
            return SyncResult(fetched_at=now, activities=[], query_date="2026-07-21")

    monkeypatch.setattr("arkreminder.service.PrtsClient", FakeClient)

    server = create_server()
    tools = server._tool_manager._tools  # noqa: SLF001
    get_due = tools["arkreminder_get_due_reminders"].fn
    ack = tools["arkreminder_acknowledge_delivery"].fn
    status = tools["arkreminder_status"].fn

    # 固定 now：直接调用 service 路径会用真实 now；这里用 monkeypatch datetime 太重，
    # 因此改用已过期 send_at + 真实当前时间再造一个 due。
    rem2 = Reminder(
        id=make_reminder_id("MCP活动2", "stage", "1d"),
        activity_page="MCP活动2",
        kind="stage",
        offset_key="1d",
        offset_hours=24,
        deadline=datetime.now(CST) + timedelta(hours=8),
        send_at=datetime.now(CST) - timedelta(minutes=1),
        status="pending",
    )
    save_state(AppState(reminders=[rem2]), path=state_path)

    result = get_due(channel="workbuddy")
    assert "due_reminders" in result
    assert len(result["due_reminders"]) == 1
    item = result["due_reminders"][0]
    token = item["claim_token"]

    st = status()
    assert st["claimed_count"] >= 1

    done = ack(reminder_id=item["id"], claim_token=token, success=True, detail="ok")
    assert done.get("status") == "sent"
