"""根据活动与提醒规则生成待发送提醒。"""

from __future__ import annotations

from datetime import datetime, timedelta

from .config import AppConfig, ReminderOffset
from .models import Activity, SyncResult
from .prts import CST
from .state import AppState, DeadlineKind, Reminder, make_reminder_id


def generate_reminders_for_activity(
    activity: Activity,
    config: AppConfig,
    now: datetime | None = None,
) -> list[Reminder]:
    """为单个活动生成提醒（不含已过期发送点）。"""
    now = _ensure_tz(now or datetime.now(CST))
    out: list[Reminder] = []

    pairs: list[tuple[DeadlineKind, datetime | None, list[ReminderOffset]]] = [
        ("stage", activity.stage_end, config.stage_offsets),
        ("exchange", activity.exchange_end, config.exchange_offsets),
    ]

    for kind, deadline, offsets in pairs:
        if deadline is None:
            continue
        deadline = _ensure_tz(deadline)
        # 截止时间本身已过，不再生成
        if deadline <= now:
            continue
        for offset in offsets:
            send_at = deadline - timedelta(hours=offset.hours)
            # 发送点已过：不补历史轰炸；由“错过计划尽快运行”处理仍有效的 due 项
            if send_at <= now:
                continue
            rid = make_reminder_id(activity.page, kind, offset.key)
            out.append(
                Reminder(
                    id=rid,
                    activity_page=activity.page,
                    kind=kind,
                    offset_key=offset.key,
                    offset_hours=offset.hours,
                    deadline=deadline,
                    send_at=send_at,
                    status="pending",
                    activity_types=list(activity.types),
                    activity_url=activity.url,
                )
            )
    return out


def merge_reminders_into_state(
    state: AppState,
    sync: SyncResult,
    config: AppConfig,
    now: datetime | None = None,
) -> dict[str, int]:
    """把同步结果合并进状态。

    规则：
    - 已 sent / 在 sent 索引里的 ID 永不重建为 pending
    - 活动时间变更时，更新仍 pending 的 send_at / deadline
    - 活动消失且提醒仍 pending：保留到截止后清理，不强删
    """
    now = _ensure_tz(now or datetime.now(CST))
    state.last_sync = sync

    existing = {r.id: r for r in state.reminders}
    generated: list[Reminder] = []
    for activity in sync.activities:
        generated.extend(generate_reminders_for_activity(activity, config, now=now))

    created = 0
    updated = 0
    for rem in generated:
        if rem.id in state.sent:
            # 已发送过，跳过
            continue
        old = existing.get(rem.id)
        if old is None:
            existing[rem.id] = rem
            created += 1
            continue
        if old.status != "pending":
            continue
        # 截止时间被 PRTS 修正时，刷新发送计划
        if old.deadline != rem.deadline or old.send_at != rem.send_at:
            old.deadline = rem.deadline
            old.send_at = rem.send_at
            old.offset_hours = rem.offset_hours
            old.activity_types = list(rem.activity_types)
            old.activity_url = rem.activity_url
            updated += 1

    # 丢弃已过发送点且仍 pending 的陈旧项（避免堆积）
    pruned = 0
    kept: list[Reminder] = []
    for r in existing.values():
        if r.status == "pending" and r.send_at <= now and r.id not in state.sent:
            # 仍然 due 的要保留，供 send-next / 补发
            if r.deadline > now:
                kept.append(r)
            else:
                r.status = "skipped"
                r.skip_reason = "deadline_passed_before_send"
                kept.append(r)
                pruned += 1
        else:
            kept.append(r)

    kept.sort(key=lambda r: (r.send_at, r.id))
    state.reminders = kept
    cleaned = state.cleanup(keep_days=90, now=now)

    return {
        "activities": len(sync.activities),
        "created": created,
        "updated": updated,
        "pruned": pruned,
        "cleaned": cleaned,
        "pending": len(state.pending_reminders(now)),
    }


def build_email(reminder: Reminder, now: datetime | None = None) -> tuple[str, str]:
    """生成邮件主题与正文。"""
    now = _ensure_tz(now or datetime.now(CST))
    remain = reminder.deadline - now
    remain_text = _format_remain(remain)
    types = "、".join(reminder.activity_types) if reminder.activity_types else "活动"
    page = reminder.activity_page
    deadline_text = reminder.deadline.astimezone(CST).strftime("%Y-%m-%d %H:%M")

    if reminder.kind == "stage":
        subject = f"【明日方舟】「{page}」活动关卡将在 {_offset_zh(reminder)}后结束"
        body = (
            f"活动：{types}「{page}」\n"
            f"关卡结束：{deadline_text}\n"
            f"剩余：{remain_text}\n"
            f"\n"
            f"没有打完的关、活动任务和首通奖励，建议现在开始收尾。\n"
        )
    else:
        subject = f"【明日方舟】「{page}」兑换商店还剩 {_offset_zh(reminder)}关闭"
        body = (
            f"活动：{types}「{page}」\n"
            f"兑换截止：{deadline_text}\n"
            f"剩余：{remain_text}\n"
            f"\n"
            f"关卡可能已经结束，但活动货币还可以兑换。\n"
            f"请确认商店、任务奖励和活动道具已处理。\n"
        )

    if reminder.activity_url:
        body += f"\nPRTS：{reminder.activity_url}\n"

    body += (
        f"\n---\n"
        f"提醒 ID：{reminder.id}\n"
        f"计划发送：{reminder.send_at.astimezone(CST).strftime('%Y-%m-%d %H:%M')}\n"
        f"本邮件由 Arkreminder 自动发送。\n"
    )
    return subject, body


def _offset_zh(reminder: Reminder) -> str:
    if reminder.offset_hours % 24 == 0:
        days = reminder.offset_hours // 24
        return f"{days} 天"
    return f"{reminder.offset_hours} 小时"


def _format_remain(delta: timedelta) -> str:
    total = int(delta.total_seconds())
    if total < 0:
        return "已过期"
    hours, rem = divmod(total, 3600)
    minutes = rem // 60
    if hours >= 48:
        days, hours = divmod(hours, 24)
        return f"{days} 天 {hours} 小时 {minutes} 分"
    return f"{hours} 小时 {minutes} 分"


def _ensure_tz(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=CST)
    return value.astimezone(CST)
