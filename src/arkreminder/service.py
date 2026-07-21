"""业务编排：同步、发下一封、状态摘要、MCP 认领。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from .config import AppConfig, load_config, save_config
from .credentials import password_status_text
from .locking import state_lock
from .mailer import MailError, MailPayload, send_mail, send_test_mail
from .messages import build_email, format_delivery_message
from .notifications import DesktopNotificationError, send_desktop_notification
from .prts import CST, PrtsClient, PrtsError, format_activities
from .reminders import merge_reminders_into_state
from .state import (
    POPUP_CLAIM_TTL,
    AppState,
    CLAIM_TTL,
    Reminder,
    load_state,
    save_state,
)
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
        return _send_due_with_popup_outside_lock(
            config,
            only_next=only_next,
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


def _send_due_with_popup_outside_lock(
    config: AppConfig,
    *,
    only_next: bool,
    now: datetime,
) -> dict[str, Any]:
    """短锁领取强提醒，窗口等待用户期间不阻塞 state.json。"""
    with state_lock():
        state = load_state()
        state.expire_claims(now=now)
        result = _send_due_locked(
            config,
            state,
            only_next=only_next,
            dry_run=False,
            persist=False,
            now=now,
            defer_popup=True,
        )
        popup_claim = result.pop("_popup_claim", None)
        save_state(state)
        result["send_next_task"] = _safe_reschedule(state)

    if popup_claim is None:
        return result

    reminder_data, token = popup_claim
    reminder = Reminder.from_dict(reminder_data)
    try:
        action = send_desktop_notification(reminder, now=now)
    except DesktopNotificationError as exc:
        action = "failed"
        popup_error = str(exc)
    else:
        popup_error = None

    with state_lock():
        state = load_state()
        current = state.get_reminder(reminder.id)
        # 若另一进程已处理或超时回收，不覆盖更晚的状态。
        if (
            current is not None
            and current.status == "claimed"
            and current.claim_channel == "desktop-popup"
            and current.claim_token == token
        ):
            if action == "acknowledged":
                state.mark_channel_delivered(current.id, "popup")
                if _all_local_channels_delivered(current, _enabled_local_channels(config)):
                    state.mark_sent(current.id)
                    result["sent"].append(current.id)
                else:
                    # 邮件等其他渠道仍未完成：释放强提醒 claim，留待后续补发。
                    state.release_claim(current.id)
                result["delivered"]["popup"].append(current.id)
            elif action == "snoozed":
                state.release_claim(current.id)
                state.snooze(current.id, datetime.now(CST) + timedelta(minutes=10))
                result["snoozed"].append(current.id)
            else:
                state.release_claim(current.id, error=popup_error)
                result["errors"].append(f"{current.id} [强提醒弹窗]: {popup_error}")
            save_state(state)
        result["remaining_pending"] = len(state.pending_reminders())
        result["next"] = _next_info(state, datetime.now(CST))
        result["send_next_task"] = _safe_reschedule(state)
    return result


def _send_due_locked(
    config: AppConfig,
    state: AppState,
    *,
    only_next: bool,
    dry_run: bool,
    persist: bool,
    now: datetime,
    defer_popup: bool = False,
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
    delivered: dict[str, list[str]] = {"mail": [], "popup": []}
    snoozed_ids: list[str] = []
    popup_claim: tuple[dict[str, Any], str] | None = None
    enabled_channels = _enabled_local_channels(config)
    if not enabled_channels:
        errors.append("未启用任何本地通知渠道（邮件或 Windows 强提醒弹窗）")

    for rem in targets:
        if errors:
            break
        if dry_run:
            sent_ids.append(rem.id)
            continue

        channel_failed = False
        # 邮件先独立投递：用户停在强提醒窗前，也不会耽误邮箱兜底。
        if "mail" in enabled_channels and "mail" not in rem.delivered_channels:
            try:
                subject, body = build_email(rem, now=now)
                send_mail(config, MailPayload(subject=subject, body=body))
                state.mark_channel_delivered(rem.id, "mail", when=now)
                delivered["mail"].append(rem.id)
            except MailError as exc:
                errors.append(f"{rem.id} [邮件]: {exc}")
                log.error("mail send failed for %s: %s", rem.id, exc)
                channel_failed = True

        if "popup" in enabled_channels and "popup" not in rem.delivered_channels:
            if defer_popup:
                # 弹窗会等用户解锁/点击，不能一直占着 state.lock。
                token = rem.claim("desktop-popup", when=now)
                popup_claim = (rem.to_dict(), token)
            else:
                try:
                    action = send_desktop_notification(rem, now=now)
                    if action == "snoozed":
                        state.snooze(rem.id, now + timedelta(minutes=10))
                        snoozed_ids.append(rem.id)
                    else:
                        state.mark_channel_delivered(rem.id, "popup", when=now)
                        delivered["popup"].append(rem.id)
                except DesktopNotificationError as exc:
                    errors.append(f"{rem.id} [强提醒弹窗]: {exc}")
                    log.error("desktop popup failed for %s: %s", rem.id, exc)
                    channel_failed = True

        if rem.status != "claimed" and not channel_failed and _all_local_channels_delivered(rem, enabled_channels):
            state.mark_sent(rem.id, when=now)
            sent_ids.append(rem.id)
        elif channel_failed or rem.id in snoozed_ids or popup_claim is not None:
            # 失败、稍后提醒或已把窗口领取到进程外时，暂停继续处理后续提醒。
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
        "delivered": delivered,
        "enabled_channels": sorted(enabled_channels),
        "snoozed": snoozed_ids,
        "send_next_task": task_status,
        **({"_popup_claim": popup_claim} if defer_popup else {}),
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
        "mail_enabled": getattr(config, "mail_enabled", bool(config.smtp_account)),
        "desktop_popups_enabled": getattr(
            config,
            "desktop_popups_enabled",
            getattr(config, "desktop_notifications_enabled", True),
        ),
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
    # 若强提醒窗口进程崩溃，仍在 claim TTL 后唤醒一次，回收并重发该提醒。
    popup_recovery_times = [
        r.claimed_at + POPUP_CLAIM_TTL
        for r in state.reminders
        if r.status == "claimed"
        and r.claim_channel == "desktop-popup"
        and r.claimed_at is not None
    ]
    if popup_recovery_times:
        recovery_at = min(popup_recovery_times)
        when = min(when, recovery_at) if when is not None else recovery_at

    # 避免失败的到期任务被重新注册到过去的时间，造成紧密循环。
    now = datetime.now(CST)
    if when is not None and when <= now:
        when = now.replace(second=0, microsecond=0) + timedelta(minutes=10)
    try:
        return reschedule_send_next(when)
    except TaskError as exc:
        # 任务尚未安装时不视为致命错误
        log.warning("reschedule SendNext failed: %s", exc)
        return f"error:{exc}"


def _enabled_local_channels(config: AppConfig) -> set[str]:
    channels: set[str] = set()
    if config.mail_enabled:
        channels.add("mail")
    if config.desktop_popups_enabled:
        channels.add("popup")
    return channels


def _all_local_channels_delivered(reminder: Reminder, channels: set[str]) -> bool:
    return channels.issubset(reminder.delivered_channels)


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
