"""状态 payload 共享测试。"""

from __future__ import annotations

from datetime import datetime, timedelta

from arkreminder.config import AppConfig, ReminderOffset, ReminderRule
from arkreminder.models import Activity, SyncResult
from arkreminder.prts import CST
from arkreminder.service import get_status_payload
from arkreminder.state import AppState, Reminder, make_reminder_id


def test_status_payload_counts_and_no_secret() -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    rem_pending = Reminder(
        id=make_reminder_id("活动A", "stage", "1d"),
        activity_page="活动A",
        kind="stage",
        offset_key="1d",
        offset_hours=24,
        deadline=now + timedelta(days=2),
        send_at=now + timedelta(hours=1),
        status="pending",
    )
    rem_claimed = Reminder(
        id=make_reminder_id("活动B", "exchange", "6h"),
        activity_page="活动B",
        kind="exchange",
        offset_key="6h",
        offset_hours=6,
        deadline=now + timedelta(hours=10),
        send_at=now - timedelta(hours=1),
        status="claimed",
        claim_token="tok",
        claim_channel="workbuddy",
        claimed_at=now,
    )
    state = AppState(
        last_sync=SyncResult(
            fetched_at=now,
            activities=[Activity(page="活动A", stage_end=now + timedelta(days=2))],
            query_date="2026-07-21",
        ),
        reminders=[rem_pending, rem_claimed],
    )
    config = AppConfig(
        smtp_account="demo@qq.com",
        recipient="demo@qq.com",
        reminder_rules=[
            ReminderRule(activity_name="", reminder_type="stage", offset=ReminderOffset(1, "day")),
        ],
    )
    payload = get_status_payload(config=config, state=state, now=now)
    assert payload["pending_count"] == 1
    assert payload["claimed_count"] == 1
    assert payload["smtp_account"] == "demo@qq.com"
    assert "password" in payload
    # password 字段只应是状态文案，不是授权码明文
    assert payload["password"] in {"已保存", "未保存"}
    dumped = str(payload)
    assert "smtp_password" not in dumped
    assert "authorization" not in dumped.lower()
