"""提醒 claim / ACK / TTL 测试。"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from arkreminder.messages import format_delivery_message
from arkreminder.prts import CST
from arkreminder.service import ClaimError, acknowledge_claim, sync_and_claim_due_reminders
from arkreminder.state import (
    CLAIM_TTL,
    AppState,
    Reminder,
    load_state,
    make_reminder_id,
    save_state,
)


def _due_reminder(now: datetime, page: str = "测试活动") -> Reminder:
    return Reminder(
        id=make_reminder_id(page, "stage", "1d"),
        activity_page=page,
        kind="stage",
        offset_key="1d",
        offset_hours=24,
        deadline=now + timedelta(hours=12),
        send_at=now - timedelta(minutes=5),
        status="pending",
        activity_url="https://prts.wiki/w/test",
    )


def test_claim_due_and_no_double_claim(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    state_path = tmp_path / "state.json"
    rem = _due_reminder(now)
    state = AppState(reminders=[rem])
    save_state(state, path=state_path)

    monkeypatch.setattr("arkreminder.service.STATE_PATH", state_path, raising=False)
    monkeypatch.setattr("arkreminder.state.STATE_PATH", state_path)
    monkeypatch.setattr("arkreminder.paths.STATE_PATH", state_path)
    monkeypatch.setattr(
        "arkreminder.service.load_state",
        lambda path=None: load_state(path or state_path),
    )
    monkeypatch.setattr(
        "arkreminder.service.save_state",
        lambda s, path=None: save_state(s, path or state_path),
    )
    monkeypatch.setattr(
        "arkreminder.service.load_config",
        lambda: type("C", (), {"reminder_rules": [], "smtp_account": None})(),
    )
    monkeypatch.setattr("arkreminder.service.save_config", lambda c: None)
    monkeypatch.setattr("arkreminder.service._safe_reschedule", lambda s: "skipped")

    class FakeClient:
        def fetch_active_activities(self):
            from arkreminder.models import SyncResult

            return SyncResult(fetched_at=now, activities=[], query_date="2026-07-21")

    # 第一次 claim
    result1 = sync_and_claim_due_reminders(channel="workbuddy", now=now, client=FakeClient())
    assert len(result1["due_reminders"]) == 1
    item = result1["due_reminders"][0]
    assert item["id"] == rem.id
    assert item["claim_token"]
    assert "明日方舟提醒" in item["message"]

    reloaded = load_state(state_path)
    claimed = reloaded.get_reminder(rem.id)
    assert claimed is not None
    assert claimed.status == "claimed"
    assert claimed.claim_token == item["claim_token"]

    # 第二次不应再 claim 同一条
    result2 = sync_and_claim_due_reminders(channel="workbuddy", now=now, client=FakeClient())
    assert result2["due_reminders"] == []


def test_ack_success_and_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    state_path = tmp_path / "state.json"
    rem = _due_reminder(now)
    token = rem.claim(channel="workbuddy", when=now)
    save_state(AppState(reminders=[rem]), path=state_path)

    monkeypatch.setattr(
        "arkreminder.service.load_state",
        lambda path=None: load_state(path or state_path),
    )
    monkeypatch.setattr(
        "arkreminder.service.save_state",
        lambda s, path=None: save_state(s, path or state_path),
    )
    monkeypatch.setattr("arkreminder.service._safe_reschedule", lambda s: "skipped")

    ok = acknowledge_claim(rem.id, token, success=True, now=now)
    assert ok["status"] == "sent"
    st = load_state(state_path)
    assert rem.id in st.sent
    assert st.get_reminder(rem.id).status == "sent"

    # 失败路径：重新 claim 后再失败
    rem2 = _due_reminder(now, page="失败活动")
    token2 = rem2.claim(channel="workbuddy", when=now)
    save_state(AppState(reminders=[rem2]), path=state_path)
    bad = acknowledge_claim(rem2.id, token2, success=False, detail="bot down", now=now)
    assert bad["status"] == "pending"
    st2 = load_state(state_path)
    r2 = st2.get_reminder(rem2.id)
    assert r2.status == "pending"
    assert r2.claim_token is None
    assert r2.last_delivery_error == "bot down"


def test_wrong_token_and_ttl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    state_path = tmp_path / "state.json"
    rem = _due_reminder(now)
    token = rem.claim(channel="workbuddy", when=now - CLAIM_TTL - timedelta(minutes=1))
    # 手动写成超时 claimed
    rem.claimed_at = now - CLAIM_TTL - timedelta(minutes=1)
    save_state(AppState(reminders=[rem]), path=state_path)

    monkeypatch.setattr(
        "arkreminder.service.load_state",
        lambda path=None: load_state(path or state_path),
    )
    monkeypatch.setattr(
        "arkreminder.service.save_state",
        lambda s, path=None: save_state(s, path or state_path),
    )
    monkeypatch.setattr("arkreminder.service._safe_reschedule", lambda s: "skipped")

    with pytest.raises(ClaimError):
        acknowledge_claim(rem.id, "wrong-token", success=True, now=now)

    # expire 后应可重新 claim
    st = load_state(state_path)
    recovered = st.expire_claims(now=now)
    assert recovered == 1
    assert st.get_reminder(rem.id).status == "pending"
    assert st.get_reminder(rem.id).claim_token is None
    # 错 token 路径不写盘时状态保持；这里验证 expire 语义本身
    assert token  # 原 token 存在但已过期


def test_old_json_without_claim_fields(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text(
        """
{
  "last_sync": null,
  "reminders": [
    {
      "id": "旧活动:stage:1d",
      "activity_page": "旧活动",
      "kind": "stage",
      "offset_key": "1d",
      "offset_hours": 24,
      "deadline": "2026-07-22T12:00:00+08:00",
      "send_at": "2026-07-21T12:00:00+08:00",
      "status": "pending",
      "activity_types": [],
      "activity_url": null,
      "sent_at": null,
      "skip_reason": null
    }
  ],
  "sent": {}
}
""".strip(),
        encoding="utf-8",
    )
    st = load_state(path)
    rem = st.get_reminder("旧活动:stage:1d")
    assert rem is not None
    assert rem.status == "pending"
    assert rem.claim_token is None
    assert rem.claimed_at is None


def test_format_delivery_message_no_none() -> None:
    now = datetime(2026, 7, 21, 12, 0, tzinfo=CST)
    rem = Reminder(
        id="a:stage:1d",
        activity_page="活动A",
        kind="stage",
        offset_key="1d",
        offset_hours=24,
        deadline=now + timedelta(hours=20),
        send_at=now,
        activity_url=None,
    )
    text = format_delivery_message(rem, now=now)
    assert "None" not in text
    assert "关卡" in text
    assert "活动A" in text
