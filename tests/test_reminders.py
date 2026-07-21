"""提醒生成与状态合并测试。"""

from __future__ import annotations

from datetime import datetime, timedelta

from arkreminder.config import AppConfig, ReminderOffset, ReminderRule
from arkreminder.models import Activity, SyncResult
from arkreminder.prts import CST
from arkreminder.reminders import generate_reminders_for_activity, merge_reminders_into_state
from arkreminder.state import AppState, make_reminder_id


def test_generate_skips_past_send_points() -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    activity = Activity(
        page="红丝绒2026",
        stage_end=now + timedelta(hours=10),
        exchange_end=now + timedelta(days=5),
        types=["支线故事"],
    )
    config = AppConfig(
        reminder_rules=[
            ReminderRule(activity_name="", reminder_type="stage", offset=ReminderOffset(1, "day")),
            ReminderRule(activity_name="", reminder_type="stage", offset=ReminderOffset(6, "hour")),
            ReminderRule(activity_name="", reminder_type="exchange", offset=ReminderOffset(1, "day")),
        ],
    )
    rems = generate_reminders_for_activity(activity, config, now=now)
    # stage: 1天前提醒已过；6小时前 = 4小时后，应保留
    # exchange: 1天前 = 4天后，应保留
    ids = {r.id for r in rems}
    assert make_reminder_id("红丝绒2026", "stage", "6h") in ids
    assert make_reminder_id("红丝绒2026", "stage", "1d") not in ids
    assert make_reminder_id("红丝绒2026", "exchange", "1d") in ids


def test_merge_does_not_recreate_sent() -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    activity = Activity(
        page="测试活动",
        stage_end=now + timedelta(days=3),
        types=["支线故事"],
    )
    config = AppConfig(
        reminder_rules=[
            ReminderRule(activity_name="", reminder_type="stage", offset=ReminderOffset(1, "day")),
        ],
    )
    rid = make_reminder_id("测试活动", "stage", "1d")

    state = AppState(sent={rid: now.isoformat()})
    sync = SyncResult(fetched_at=now, activities=[activity], query_date="2026-07-21")
    stats = merge_reminders_into_state(state, sync, config, now=now)

    assert stats["created"] == 0
    assert all(r.id != rid or r.status != "pending" for r in state.reminders)
    assert state.pending_reminders(now) == []


def test_merge_updates_deadline_change() -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    config = AppConfig(
        reminder_rules=[
            ReminderRule(activity_name="", reminder_type="stage", offset=ReminderOffset(1, "day")),
        ],
    )
    a1 = Activity(page="活动A", stage_end=now + timedelta(days=3))
    sync1 = SyncResult(fetched_at=now, activities=[a1], query_date="2026-07-21")
    state = AppState()
    merge_reminders_into_state(state, sync1, config, now=now)
    assert len(state.pending_reminders(now)) == 1
    old_send = state.pending_reminders(now)[0].send_at

    a2 = Activity(page="活动A", stage_end=now + timedelta(days=4))
    sync2 = SyncResult(fetched_at=now, activities=[a2], query_date="2026-07-21")
    stats = merge_reminders_into_state(state, sync2, config, now=now)
    assert stats["updated"] == 1
    new_send = state.pending_reminders(now)[0].send_at
    assert new_send != old_send
