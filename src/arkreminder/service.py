"""业务编排：同步、发下一封、状态摘要、MCP 认领。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .config import AppConfig, load_config, save_config
from .credentials import password_status_text
from .locking import state_lock
from .mailer import MailError, MailPayload, send_mail, send_test_mail
from .messages import build_email, format_delivery_message
from .prts import CST, PrtsClient, PrtsError, format_activities
from .reminders import merge_reminders_into_state
from .state import AppState, CLAIM_TTL, Reminder, load_state, save_state
from .tasks import TaskError, reschedule_send_next

log = logging.getLogger(__name__)


class ClaimError(RuntimeError):
    """认领 / 确认投递失败。"""


@dataclass(slots=True)
class ClaimedReminder:
    reminder: Reminder
    claim_token: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        rem = self.reminder
        return {
            "id": rem.id,
            "claim_token": self.claim_token,
            "message": self.message,
            "activity_name": rem.activity_page,
            "kind": rem.kind,
            "deadline": rem.deadline.isoformat(),
            "send_at": rem.send_at.isoformat(),
            "activity_url": rem.activity_url,
        }


def sync_from_prts(
    config: AppConfig | None = None,
    state: AppState | None = None,
    client: PrtsClient | None = None,
    *,
    persist: bool = True,
) -> tuple[AppState, dict[str, Any]]:
    config = config or load_config()
    client = client or PrtsClient()

    # 网络请求放在锁外，避免 GUI / MCP 互相卡死
    try:
        sync = client.fetch_active_activities()
        offline = False
    except PrtsError:
        offline = True
        sync = None

    if persist:
        with state_lock():
            current = load_state()
            if offline:
                if current.last_sync is None:
                    raise PrtsError("PRTS 不可用，且本地无缓存")
                log.warning("PRTS 不可用，使用本地缓存活动数据")
                stats = {
                    "mode": "cache",
                    "activities": len(current.last_sync.activities),
                    "pending": len(current.pending_reminders()),
                    "warnings": ["PRTS 不可用，已使用本地缓存"],
                }
                return current, stats

            assert sync is not None
            stats = merge_reminders_into_state(current, sync, config)
            stats["mode"] = "live"
            stats["warnings"] = list(sync.warnings)
            save_state(current)
            save_config(config)
            stats["send_next_task"] = _safe_reschedule(current)
            return current, stats

    # 测试 / dry 路径：允许调用方注入 state，不落盘
    state = state or load_state()
    if offline:
        if state.last_sync is None:
            raise PrtsError("PRTS 不可用，且本地无缓存")
        stats = {
            "mode": "cache",
            "activities": len(state.last_sync.activities),
            "pending": len(state.pending_reminders()),
            "warnings": ["PRTS 不可用，已使用本地缓存"],
        }
        return state, stats

    assert sync is not None
    stats = merge_reminders_into_state(state, sync, config)
    stats["mode"] = "live"
    stats["warnings"] = list(sync.warnings)
    return state, stats


def send_due_reminders(
    config: AppConfig | None = None,
    state: AppState | None = None,
    *,
    only_next: bool = True,
    dry_run: bool = False,
    persist: bool = True,
) -> dict[str, Any]:
    """发送已到期提醒。

    only_next=True：只发最早一封（配合单个 SendNext 计划任务）。
    """
    config = config or load_config()
    now = datetime.now(CST)

    if persist and not dry_run:
        with state_lock():
            current = load_state()
            current.expire_claims(now=now)
            return _send_due_locked(
                config,
                current,
                only_next=only_next,
                dry_run=False,
                persist=True,
                now=now,
            )

    state = state or load_state()
    state.expire_claims(now=now)
    return _send_due_locked(
        config,
        state,
        only_next=only_next,
        dry_run=dry_run,
        persist=False,
        now=now,
    )


def _send_due_locked(
    config: AppConfig,
    state: AppState,
    *,
    only_next: bool,
    dry_run: bool,
    persist: bool,
    now: datetime,
) -> dict[str, Any]:
    due = state.due_pending(now)
    if not due:
        return {
            "sent": [],
            "remaining_pending": len(state.pending_reminders(now)),
            "next": _next_info(state, now),
            "dry_run": dry_run,
        }

    targets = due[:1] if only_next else due
    sent_ids: list[str] = []
    errors: list[str] = []

    for rem in targets:
        subject, body = build_email(rem, now=now)
        if dry_run:
            sent_ids.append(rem.id)
            continue
        try:
            send_mail(config, MailPayload(subject=subject, body=body))
            state.mark_sent(rem.id, when=now)
            sent_ids.append(rem.id)
        except MailError as exc:
            errors.append(f"{rem.id}: {exc}")
            log.error("send failed for %s: %s", rem.id, exc)
            break

    task_status = None
    if persist and not dry_run:
        save_state(state)
        task_status = _safe_reschedule(state)

    return {
        "sent": sent_ids,
        "errors": errors,
        "remaining_pending": len(state.pending_reminders(now)),
        "next": _next_info(state, now),
        "dry_run": dry_run,
        "send_next_task": task_status,
    }


def sync_and_claim_due_reminders(
    *,
    channel: str = "workbuddy",
    now: datetime | None = None,
    client: PrtsClient | None = None,
    config: AppConfig | None = None,
) -> dict[str, Any]:
    """同步 PRTS 并认领当前到期提醒，供 WorkBuddy 等外部渠道投递。"""
    if not channel or not channel.strip():
        raise ClaimError("channel 不能为空")
    channel = channel.strip()
    config = config or load_config()
    client = client or PrtsClient()
    now = now or datetime.now(CST)

    try:
        sync = client.fetch_active_activities()
        offline = False
    except PrtsError:
        offline = True
        sync = None

    with state_lock():
        state = load_state()
        recovered = state.expire_claims(now=now, ttl=CLAIM_TTL)

        if offline:
            if state.last_sync is None:
                raise PrtsError("PRTS 不可用，且本地无缓存")
            stats = {
                "mode": "cache",
                "activities": len(state.last_sync.activities),
                "created": 0,
                "updated": 0,
                "pending": len(state.pending_reminders(now)),
                "warnings": ["PRTS 不可用，已使用本地缓存"],
                "recovered_claims": recovered,
            }
        else:
            assert sync is not None
            stats = merge_reminders_into_state(state, sync, config, now=now)
            stats["mode"] = "live"
            stats["warnings"] = list(sync.warnings)
            stats["recovered_claims"] = recovered
            save_config(config)

        claimed: list[ClaimedReminder] = []
        for rem in list(state.due_pending(now)):
            token = rem.claim(channel=channel, when=now)
            claimed.append(
                ClaimedReminder(
                    reminder=rem,
                    claim_token=token,
                    message=format_delivery_message(rem, now=now),
                )
            )

        save_state(state)
        stats["send_next_task"] = _safe_reschedule(state)

        synced_at = (
            state.last_sync.fetched_at.isoformat()
            if state.last_sync is not None
            else now.isoformat()
        )
        return {
            "synced_at": synced_at,
            "sync_stats": stats,
            "due_reminders": [item.to_dict() for item in claimed],
        }


def acknowledge_claim(
    reminder_id: str,
    claim_token: str,
    *,
    success: bool,
    detail: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """确认外部渠道投递结果。"""
    if not reminder_id:
        raise ClaimError("reminder_id 不能为空")
    if not claim_token:
        raise ClaimError("claim_token 不能为空")
    now = now or datetime.now(CST)

    with state_lock():
        state = load_state()
        state.expire_claims(now=now, ttl=CLAIM_TTL)
        rem = state.get_reminder(reminder_id)
        if rem is None:
            raise ClaimError(f"提醒不存在: {reminder_id}")
        if rem.status != "claimed":
            raise ClaimError(f"提醒当前不是 claimed 状态: {rem.status}")
        if rem.claim_token != claim_token:
            raise ClaimError("claim_token 不匹配")

        if success:
            state.mark_sent(reminder_id, when=now)
            status = "sent"
        else:
            rem.status = "pending"
            rem.clear_claim()
            rem.last_delivery_error = (detail or "").strip() or "delivery_failed"
            status = "pending"

        save_state(state)
        task_status = _safe_reschedule(state)
        return {
            "id": reminder_id,
            "status": status,
            "send_next_task": task_status,
            "detail": detail,
        }


def get_status_payload(
    config: AppConfig | None = None,
    state: AppState | None = None,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """CLI / MCP 共用的状态快照。不包含授权码明文。"""
    config = config or load_config()
    state = state or load_state()
    now = now or datetime.now(CST)
    # 只读视图：回收过期 claim 的语义结果，不写盘
    view = AppState.from_dict(state.to_dict())
    view.expire_claims(now=now, ttl=CLAIM_TTL)

    pending = view.pending_reminders(now)
    claimed = view.claimed_reminders(now)
    payload: dict[str, Any] = {
        "smtp_account": config.smtp_account,
        "recipient": config.effective_recipient(),
        "password": password_status_text(),
        "reminder_rules": [r.to_dict() for r in config.reminder_rules],
        "pending_count": len(pending),
        "claimed_count": len(claimed),
        "next": None,
        "last_sync_at": view.last_sync.fetched_at.isoformat() if view.last_sync else None,
        "activities": [a.to_dict() for a in view.last_sync.activities]
        if view.last_sync
        else [],
        "pending": [r.to_dict() for r in pending[:20]],
        "claimed": [r.to_dict() for r in claimed[:20]],
    }
    nxt = view.next_pending(now)
    if nxt:
        payload["next"] = {
            "id": nxt.id,
            "send_at": nxt.send_at.isoformat(),
            "activity_page": nxt.activity_page,
            "kind": nxt.kind,
        }
    return payload


def preview_sync_text(state: AppState, stats: dict[str, Any]) -> str:
    lines = [
        f"模式: {stats.get('mode')}",
        f"活动数: {stats.get('activities')}",
        f"新建提醒: {stats.get('created', 0)}",
        f"更新提醒: {stats.get('updated', 0)}",
        f"待发送: {stats.get('pending', len(state.pending_reminders()))}",
    ]
    warnings = stats.get("warnings") or []
    if warnings:
        lines.append("警告:")
        lines.extend(f"  - {w}" for w in warnings)

    if state.last_sync:
        lines.append("")
        lines.append("活动列表:")
        lines.append(format_activities(state.last_sync.activities))

    pending = state.pending_reminders()
    if pending:
        lines.append("")
        lines.append("待发送提醒（最多 10 条）:")
        for r in pending[:10]:
            lines.append(
                f"  - {r.send_at.astimezone(CST).strftime('%Y-%m-%d %H:%M')} | "
                f"{r.kind} | {r.activity_page} | {r.id}"
            )
        if len(pending) > 10:
            lines.append(f"  ... 另有 {len(pending) - 10} 条")
    return "\n".join(lines)


def run_test_mail(config: AppConfig | None = None) -> None:
    config = config or load_config()
    send_test_mail(config)


def refresh_send_next_task(state: AppState | None = None) -> str:
    """按当前待发送列表刷新 SendNext 计划任务。"""
    state = state or load_state()
    return _safe_reschedule(state)


def _safe_reschedule(state: AppState) -> str:
    nxt = state.next_pending()
    when = nxt.send_at if nxt else None
    try:
        return reschedule_send_next(when)
    except TaskError as exc:
        # 任务尚未安装时不视为致命错误
        log.warning("reschedule SendNext failed: %s", exc)
        return f"error:{exc}"


def _next_info(state: AppState, now: datetime) -> dict[str, Any] | None:
    nxt = state.next_pending(now)
    if not nxt:
        return None
    return {
        "id": nxt.id,
        "send_at": nxt.send_at.isoformat(),
        "activity_page": nxt.activity_page,
        "kind": nxt.kind,
    }
