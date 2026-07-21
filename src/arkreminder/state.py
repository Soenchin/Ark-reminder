"""本地状态：同步缓存、待发送提醒、已发送去重。"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from .models import SyncResult
from .paths import STATE_PATH, ensure_runtime_dirs
from .prts import CST

DeadlineKind = Literal["stage", "exchange"]
ReminderStatus = Literal["pending", "claimed", "sent", "skipped"]

CLAIM_TTL = timedelta(minutes=30)
# 强提醒窗口可能在锁屏期间等待很久；给它更长的领取有效期，避免解锁前重复弹窗。
POPUP_CLAIM_TTL = timedelta(hours=12)


@dataclass(slots=True)
class Reminder:
    """一条待发送 / 已发送提醒。"""

    id: str
    activity_page: str
    kind: DeadlineKind
    offset_key: str
    offset_hours: int
    deadline: datetime
    send_at: datetime
    status: ReminderStatus = "pending"
    activity_types: list[str] = field(default_factory=list)
    activity_url: str | None = None
    sent_at: datetime | None = None
    skip_reason: str | None = None
    claimed_at: datetime | None = None
    claim_token: str | None = None
    claim_channel: str | None = None
    last_delivery_error: str | None = None
    # 已成功投递的本地渠道，例如 {"mail": "...", "desktop": "..."}。
    delivered_channels: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "activity_page": self.activity_page,
            "kind": self.kind,
            "offset_key": self.offset_key,
            "offset_hours": self.offset_hours,
            "deadline": self.deadline.isoformat(),
            "send_at": self.send_at.isoformat(),
            "status": self.status,
            "activity_types": list(self.activity_types),
            "activity_url": self.activity_url,
            "sent_at": self.sent_at.isoformat() if self.sent_at else None,
            "skip_reason": self.skip_reason,
            "claimed_at": self.claimed_at.isoformat() if self.claimed_at else None,
            "claim_token": self.claim_token,
            "claim_channel": self.claim_channel,
            "last_delivery_error": self.last_delivery_error,
            "delivered_channels": dict(self.delivered_channels),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Reminder:
        def parse_dt(value: Any) -> datetime | None:
            if not value:
                return None
            return datetime.fromisoformat(str(value))

        deadline = parse_dt(data["deadline"])
        send_at = parse_dt(data["send_at"])
        assert deadline is not None and send_at is not None
        return cls(
            id=str(data["id"]),
            activity_page=str(data["activity_page"]),
            kind=str(data["kind"]),  # type: ignore[arg-type]
            offset_key=str(data["offset_key"]),
            offset_hours=int(data["offset_hours"]),
            deadline=deadline,
            send_at=send_at,
            status=str(data.get("status") or "pending"),  # type: ignore[arg-type]
            activity_types=list(data.get("activity_types") or []),
            activity_url=data.get("activity_url"),
            sent_at=parse_dt(data.get("sent_at")),
            skip_reason=data.get("skip_reason"),
            claimed_at=parse_dt(data.get("claimed_at")),
            claim_token=data.get("claim_token"),
            claim_channel=data.get("claim_channel"),
            last_delivery_error=data.get("last_delivery_error"),
            delivered_channels={
                str(channel): str(when)
                for channel, when in (data.get("delivered_channels") or {}).items()
            },
        )

    def clear_claim(self) -> None:
        self.claimed_at = None
        self.claim_token = None
        self.claim_channel = None

    def claim(self, channel: str, when: datetime | None = None) -> str:
        when = when or datetime.now(CST)
        token = secrets.token_urlsafe(24)
        self.status = "claimed"
        self.claimed_at = when
        self.claim_token = token
        self.claim_channel = channel
        self.last_delivery_error = None
        return token

    def is_claim_expired(self, now: datetime | None = None, ttl: timedelta = CLAIM_TTL) -> bool:
        if self.status != "claimed" or self.claimed_at is None:
            return False
        now = now or datetime.now(CST)
        claimed_at = self.claimed_at
        if claimed_at.tzinfo is None:
            claimed_at = claimed_at.replace(tzinfo=CST)
        effective_ttl = POPUP_CLAIM_TTL if self.claim_channel == "desktop-popup" else ttl
        return now - claimed_at.astimezone(CST) >= effective_ttl


@dataclass(slots=True)
class AppState:
    last_sync: SyncResult | None = None
    reminders: list[Reminder] = field(default_factory=list)
    # 额外的已发送索引：即使 reminder 被清理，也能挡重复
    sent: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "last_sync": self.last_sync.to_dict() if self.last_sync else None,
            "reminders": [r.to_dict() for r in self.reminders],
            "sent": dict(self.sent),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppState:
        last_sync = None
        if data.get("last_sync"):
            last_sync = SyncResult.from_dict(data["last_sync"])
        return cls(
            last_sync=last_sync,
            reminders=[Reminder.from_dict(r) for r in data.get("reminders") or []],
            sent={str(k): str(v) for k, v in (data.get("sent") or {}).items()},
        )

    def pending_reminders(self, now: datetime | None = None) -> list[Reminder]:
        now = now or datetime.now(CST)
        out = [
            r
            for r in self.reminders
            if r.status == "pending" and r.id not in self.sent
        ]
        out.sort(key=lambda r: (r.send_at, r.id))
        return out

    def claimed_reminders(self, now: datetime | None = None) -> list[Reminder]:
        del now  # 接口统一，当前不按时间过滤
        out = [r for r in self.reminders if r.status == "claimed" and r.id not in self.sent]
        out.sort(key=lambda r: (r.send_at, r.id))
        return out

    def next_pending(self, now: datetime | None = None) -> Reminder | None:
        pending = self.pending_reminders(now)
        return pending[0] if pending else None

    def due_pending(self, now: datetime | None = None) -> list[Reminder]:
        now = now or datetime.now(CST)
        return [r for r in self.pending_reminders(now) if r.send_at <= now]

    def get_reminder(self, reminder_id: str) -> Reminder | None:
        for r in self.reminders:
            if r.id == reminder_id:
                return r
        return None

    def expire_claims(self, now: datetime | None = None, ttl: timedelta = CLAIM_TTL) -> int:
        """把超时 claim 退回 pending。返回回收条数。"""
        now = now or datetime.now(CST)
        recovered = 0
        for r in self.reminders:
            if r.is_claim_expired(now=now, ttl=ttl):
                r.status = "pending"
                r.clear_claim()
                recovered += 1
        return recovered

    def release_claim(self, reminder_id: str, error: str | None = None) -> None:
        """放弃领取，让提醒回到 pending；可保留失败原因供排查。"""
        rem = self.get_reminder(reminder_id)
        if rem is not None:
            rem.status = "pending"
            rem.clear_claim()
            rem.last_delivery_error = error

    def mark_channel_delivered(
        self,
        reminder_id: str,
        channel: str,
        when: datetime | None = None,
    ) -> None:
        """记录一个渠道的成功投递；是否完成由服务层按当前启用渠道判定。"""
        when = when or datetime.now(CST)
        rem = self.get_reminder(reminder_id)
        if rem is None:
            return
        rem.delivered_channels[channel] = when.isoformat()
        rem.last_delivery_error = None

    def snooze(self, reminder_id: str, until: datetime) -> None:
        """将一条待发送提醒推迟到指定时间，保留其他渠道的投递记录。"""
        rem = self.get_reminder(reminder_id)
        if rem is not None:
            rem.send_at = until

    def mark_sent(self, reminder_id: str, when: datetime | None = None) -> None:
        """最终完成提醒，并保留兼容旧邮件调用的 sent 索引。"""
        when = when or datetime.now(CST)
        self.sent[reminder_id] = when.isoformat()
        rem = self.get_reminder(reminder_id)
        if rem is not None:
            rem.status = "sent"
            rem.sent_at = when
            rem.clear_claim()

    def mark_skipped(self, reminder_id: str, reason: str) -> None:
        for r in self.reminders:
            if r.id == reminder_id:
                r.status = "skipped"
                r.skip_reason = reason
                r.clear_claim()
                break

    def cleanup(self, keep_days: int = 90, now: datetime | None = None) -> int:
        """清理过旧的已发送/已跳过记录。返回删除条数。"""
        now = now or datetime.now(CST)
        cutoff = now - timedelta(days=keep_days)
        before = len(self.reminders)

        kept: list[Reminder] = []
        for r in self.reminders:
            if r.status in ("pending", "claimed"):
                kept.append(r)
                continue
            ref = r.sent_at or r.deadline
            if ref >= cutoff:
                kept.append(r)
        self.reminders = kept

        stale_sent = []
        for rid, ts in self.sent.items():
            try:
                when = datetime.fromisoformat(ts)
            except ValueError:
                stale_sent.append(rid)
                continue
            if when < cutoff:
                stale_sent.append(rid)
        for rid in stale_sent:
            self.sent.pop(rid, None)

        return before - len(kept) + len(stale_sent)


def load_state(path: Path | None = None) -> AppState:
    ensure_runtime_dirs()
    state_path = path or STATE_PATH
    if not state_path.exists():
        return AppState()
    data = json.loads(state_path.read_text(encoding="utf-8"))
    return AppState.from_dict(data)


def save_state(state: AppState, path: Path | None = None) -> Path:
    ensure_runtime_dirs()
    state_path = path or STATE_PATH
    state_path.write_text(
        json.dumps(state.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return state_path


def make_reminder_id(page: str, kind: DeadlineKind, offset_key: str) -> str:
    """稳定去重 ID：页面名:类型:提前量。"""
    return f"{page}:{kind}:{offset_key}"
