"""提醒文案测试。"""

from __future__ import annotations

from datetime import datetime, timedelta

from arkreminder.messages import build_email, format_delivery_message
from arkreminder.prts import CST
from arkreminder.state import Reminder


def _rem(kind: str, url: str | None = "https://prts.wiki/w/x") -> Reminder:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    return Reminder(
        id=f"活动X:{kind}:1d",
        activity_page="活动X",
        kind=kind,  # type: ignore[arg-type]
        offset_key="1d",
        offset_hours=24,
        deadline=now + timedelta(hours=30),
        send_at=now,
        activity_types=["支线故事"],
        activity_url=url,
    )


def test_stage_and_exchange_messages() -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    stage = format_delivery_message(_rem("stage"), now=now)
    exchange = format_delivery_message(_rem("exchange"), now=now)
    assert "关卡" in stage
    assert "任务" in stage or "首通" in stage
    assert "商店" in exchange
    assert "货币" in exchange
    assert "2026-07-22 18:00" in stage  # CST deadline text


def test_message_without_url_has_no_none() -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    text = format_delivery_message(_rem("stage", url=None), now=now)
    assert "None" not in text
    subject, body = build_email(_rem("exchange", url=None), now=now)
    assert "None" not in subject
    assert "None" not in body
    assert "兑换" in body
