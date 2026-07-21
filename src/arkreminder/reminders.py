"""根据活动与提醒规则生成待发送提醒。"""

from __future__ import annotations

from datetime import datetime, timedelta

from .config import AppConfig
from .models import Activity, SyncResult
from .prts import CST
from .state import AppState, Reminder, make_reminder_id


def generate_reminders_for_activity(
    activity: Activity,
    config: AppConfig,
    now: datetime | None = None,
) -> list[Reminder]:
    """为单个活动生成提醒（不含已过期发送点）。

    遍历 config.reminder_rules，匹配 activity_name（空字符串=全部活动）。
    """
    now = _ensure_tz(now or datetime.now(CST))
    out: list[Reminder] = []

    for rule in config.reminder_rules:
        # 活动名匹配：空字符串 = 全部活动通配
        if rule.activity_name and rule.activity_name != activity.page:
            continue

        kind = rule.reminder_type
        deadline = activity.stage_end if kind == "stage" else activity.exchange_end
        if deadline is None:
            continue
        deadline = _ensure_tz(deadline)
        if deadline <= now:
            continue

        offset = rule.offset
        send_at = deadline - timedelta(hours=offset.hours)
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
    - claimed 期间不改写发送计划，避免破坏 token 认领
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


def _ensure_tz(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=CST)
    return value.astimezone(CST)
