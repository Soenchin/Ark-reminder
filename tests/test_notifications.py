"""Windows 强提醒弹窗与多渠道投递状态测试。"""

from __future__ import annotations

from datetime import datetime, timedelta

from arkreminder.config import AppConfig
from arkreminder.prts import CST
from arkreminder.service import (
    _all_local_channels_delivered,
    _enabled_local_channels,
    _safe_reschedule,
    send_due_reminders,
)
from arkreminder.state import AppState, Reminder


def _reminder(now: datetime) -> Reminder:
    return Reminder(
        id="活动:stage:1d",
        activity_page="活动",
        kind="stage",
        offset_key="1d",
        offset_hours=24,
        deadline=now + timedelta(days=1),
        send_at=now,
    )


def test_new_config_defaults_to_popup_only() -> None:
    config = AppConfig.default()
    assert config.desktop_popups_enabled is True
    assert config.mail_enabled is False
    assert _enabled_local_channels(config) == {"popup"}


def test_old_config_with_smtp_keeps_mail_enabled() -> None:
    config = AppConfig.from_dict({"smtp_account": "demo@qq.com"})
    assert config.mail_enabled is True
    assert config.desktop_popups_enabled is True


def test_delivery_is_tracked_per_channel() -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    rem = _reminder(now)
    state = AppState(reminders=[rem])
    channels = {"popup", "mail"}

    state.mark_channel_delivered(rem.id, "popup", when=now)
    assert rem.status == "pending"
    assert not _all_local_channels_delivered(rem, channels)

    state.mark_channel_delivered(rem.id, "mail", when=now)
    assert _all_local_channels_delivered(rem, channels)
    state.mark_sent(rem.id, when=now)
    assert rem.status == "sent"
    assert rem.id in state.sent


def test_delivery_fields_round_trip() -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    rem = _reminder(now)
    rem.delivered_channels = {"popup": now.isoformat()}
    restored = Reminder.from_dict(rem.to_dict())
    assert restored.delivered_channels == rem.delivered_channels


def test_retry_does_not_repeat_acknowledged_popup(monkeypatch) -> None:
    now = datetime.now(CST)
    rem = _reminder(now)
    config = AppConfig(mail_enabled=True, desktop_popups_enabled=True)
    state = AppState(reminders=[rem])
    calls: list[str] = []

    def popup(_reminder: Reminder, *, now: datetime | None = None) -> str:
        calls.append("popup")
        return "acknowledged"

    def mail(*_args, **_kwargs) -> None:
        calls.append("mail")
        from arkreminder.mailer import MailError

        raise MailError("network")

    monkeypatch.setattr("arkreminder.service.send_desktop_notification", popup)
    monkeypatch.setattr("arkreminder.service.send_mail", mail)

    first = send_due_reminders(config=config, state=state, persist=False)
    assert first["sent"] == []
    assert calls == ["mail", "popup"]
    assert "popup" in rem.delivered_channels
    assert rem.status == "pending"

    second = send_due_reminders(config=config, state=state, persist=False)
    assert second["sent"] == []
    assert calls == ["mail", "popup", "mail"]


def test_snoozed_popup_stays_pending(monkeypatch) -> None:
    now = datetime.now(CST)
    rem = _reminder(now)
    state = AppState(reminders=[rem])
    config = AppConfig(mail_enabled=False, desktop_popups_enabled=True)

    monkeypatch.setattr(
        "arkreminder.service.send_desktop_notification", lambda *_args, **_kwargs: "snoozed"
    )
    result = send_due_reminders(config=config, state=state, persist=False)

    assert result["snoozed"] == [rem.id]
    assert rem.status == "pending"
    assert rem.send_at >= now + timedelta(minutes=9)
    assert "popup" not in rem.delivered_channels


def test_popup_claim_keeps_recovery_schedule(monkeypatch) -> None:
    now = datetime.now(CST)
    rem = _reminder(now)
    rem.claim("desktop-popup", when=now)
    state = AppState(reminders=[rem])
    scheduled: list[datetime | None] = []

    monkeypatch.setattr(
        "arkreminder.service.reschedule_send_next",
        lambda when: scheduled.append(when) or "scheduled",
    )
    assert _safe_reschedule(state) == "scheduled"
    assert len(scheduled) == 1
    assert scheduled[0] is not None
    assert scheduled[0] >= now + timedelta(hours=11, minutes=59)
