"""提醒文案：邮件主题/正文与微信可转发文本。"""

from __future__ import annotations

from datetime import datetime, timedelta

from .prts import CST
from .state import Reminder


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


def format_delivery_message(reminder: Reminder, now: datetime | None = None) -> str:
    """生成可直接转发到微信的提醒文本。"""
    now = _ensure_tz(now or datetime.now(CST))
    remain_text = _format_remain(reminder.deadline - now)
    deadline_text = reminder.deadline.astimezone(CST).strftime("%Y-%m-%d %H:%M")
    kind_label = "关卡" if reminder.kind == "stage" else "商店"
    if reminder.kind == "stage":
        action_hint = "记得清理任务、首通奖励，并确认关卡进度。"
    else:
        action_hint = "记得清空活动货币，并处理商店兑换与任务奖励。"

    lines = [
        "⚠️ 明日方舟提醒",
        "",
        f"「{reminder.activity_page}」{kind_label}将在 {remain_text} 后结束。",
        f"截止：{deadline_text}",
        "",
        action_hint,
    ]
    if reminder.activity_url:
        lines.append(reminder.activity_url)
    return "\n".join(lines)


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
