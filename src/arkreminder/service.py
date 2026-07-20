"""业务编排：同步、发下一封、状态摘要。"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from .config import AppConfig, load_config, save_config
from .mailer import MailError, MailPayload, send_mail, send_test_mail
from .prts import CST, PrtsClient, PrtsError, format_activities
from .reminders import build_email, merge_reminders_into_state
from .state import AppState, load_state, save_state
from .tasks import TaskError, reschedule_send_next

log = logging.getLogger(__name__)


def sync_from_prts(
    config: AppConfig | None = None,
    state: AppState | None = None,
    client: PrtsClient | None = None,
    *,
    persist: bool = True,
) -> tuple[AppState, dict[str, Any]]:
    config = config or load_config()
    state = state or load_state()
    client = client or PrtsClient()

    try:
        sync = client.fetch_active_activities()
    except PrtsError:
        # 离线时保留本地数据
        if state.last_sync is None:
            raise
        log.warning("PRTS 不可用，使用本地缓存活动数据")
        stats = {
            "mode": "cache",
            "activities": len(state.last_sync.activities),
            "pending": len(state.pending_reminders()),
            "warnings": ["PRTS 不可用，已使用本地缓存"],
        }
        return state, stats

    stats = merge_reminders_into_state(state, sync, config)
    stats["mode"] = "live"
    stats["warnings"] = list(sync.warnings)
    if persist:
        save_state(state)
        save_config(config)
        stats["send_next_task"] = _safe_reschedule(state)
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
    state = state or load_state()
    now = datetime.now(CST)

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
