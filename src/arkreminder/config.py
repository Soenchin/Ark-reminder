"""本地配置（不含 SMTP 授权码明文）。"""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from .paths import CONFIG_PATH, ensure_runtime_dirs

TimeUnit = Literal["hour", "day"]
ReminderType = Literal["stage", "exchange"]


@dataclass(slots=True)
class ReminderOffset:
    """相对截止时间的提前量。"""

    value: int
    unit: TimeUnit = "day"

    def __post_init__(self) -> None:
        if self.unit not in ("hour", "day"):
            raise ValueError(f"不支持的时间单位: {self.unit}")
        if not isinstance(self.value, int) or self.value <= 0:
            raise ValueError("提醒提前量必须是正整数")

    @property
    def hours(self) -> int:
        return self.value if self.unit == "hour" else self.value * 24

    @property
    def key(self) -> str:
        """用于去重 ID 的短键，如 24h / 3d。"""
        return f"{self.value}{'h' if self.unit == 'hour' else 'd'}"

    def to_dict(self) -> dict[str, Any]:
        return {"value": self.value, "unit": self.unit}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReminderOffset:
        return cls(value=int(data["value"]), unit=str(data.get("unit") or "day"))  # type: ignore[arg-type]

    def label_zh(self) -> str:
        return f"{self.value}{'小时' if self.unit == 'hour' else '天'}"


@dataclass(slots=True)
class ReminderRule:
    """单条提醒规则：绑定活动 + 截止类型 + 提前量。
    
    activity_name 为空字符串代表"全部活动"。
    """

    activity_name: str
    reminder_type: ReminderType = "stage"
    offset: ReminderOffset = field(default_factory=lambda: ReminderOffset(1, "day"))

    def __post_init__(self) -> None:
        if self.reminder_type not in ("stage", "exchange"):
            raise ValueError(f"不支持的类型: {self.reminder_type}")
        if isinstance(self.offset, dict):
            self.offset = ReminderOffset.from_dict(self.offset)  # type: ignore[arg-type]

    @property
    def dedup_key(self) -> tuple[str, str, int]:
        """去重键：(活动名, 类型, 小时数)。"""
        return (self.activity_name, self.reminder_type, self.offset.hours)

    def to_dict(self) -> dict[str, Any]:
        return {
            "activity_name": self.activity_name,
            "reminder_type": self.reminder_type,
            "offset": self.offset.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReminderRule:
        return cls(
            activity_name=str(data.get("activity_name") or ""),
            reminder_type=str(data.get("reminder_type") or "stage"),  # type: ignore[arg-type]
            offset=ReminderOffset.from_dict(data.get("offset") or {"value": 1, "unit": "day"}),
        )


@dataclass(slots=True)
class AppConfig:
    """用户可编辑配置。授权码不在这里。"""

    smtp_account: str = ""
    recipient: str = ""
    reminder_rules: list[ReminderRule] = field(default_factory=list)
    smtp_host: str = "smtp.qq.com"
    smtp_port: int = 465
    # 新安装默认走本地强提醒；旧配置会根据已有邮箱自动保留邮件通道。
    mail_enabled: bool = False
    desktop_popups_enabled: bool = True

    def __post_init__(self) -> None:
        self.reminder_rules = _normalize_rules(self.reminder_rules)

    @classmethod
    def default(cls) -> AppConfig:
        return cls(
            reminder_rules=[
                ReminderRule(activity_name="", reminder_type="stage", offset=ReminderOffset(3, "day")),
                ReminderRule(activity_name="", reminder_type="stage", offset=ReminderOffset(1, "day")),
                ReminderRule(activity_name="", reminder_type="stage", offset=ReminderOffset(6, "hour")),
                ReminderRule(activity_name="", reminder_type="exchange", offset=ReminderOffset(3, "day")),
                ReminderRule(activity_name="", reminder_type="exchange", offset=ReminderOffset(1, "day")),
                ReminderRule(activity_name="", reminder_type="exchange", offset=ReminderOffset(6, "hour")),
                ReminderRule(activity_name="", reminder_type="exchange", offset=ReminderOffset(1, "hour")),
            ],
        )

    def effective_recipient(self) -> str:
        return (self.recipient or self.smtp_account).strip()

    def validate_for_mail(self) -> list[str]:
        errors: list[str] = []
        if not self.smtp_account.strip():
            errors.append("未配置 QQ 邮箱账号")
        if "@" not in self.smtp_account:
            errors.append("QQ 邮箱账号格式看起来不对")
        if not self.effective_recipient():
            errors.append("未配置接收邮箱")
        if not self.reminder_rules:
            errors.append("至少需要一条提醒规则")
        return errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "smtp_account": self.smtp_account,
            "recipient": self.recipient,
            "smtp_host": self.smtp_host,
            "smtp_port": self.smtp_port,
            "mail_enabled": self.mail_enabled,
            "desktop_popups_enabled": self.desktop_popups_enabled,
            "reminder_rules": [r.to_dict() for r in self.reminder_rules],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        base = cls.default()

        # 优先读取新格式 reminder_rules；若无则从旧格式 stage_offsets / exchange_offsets 迁移
        rules_data = data.get("reminder_rules")
        if rules_data is not None:
            rules = [ReminderRule.from_dict(r) for r in rules_data]
        else:
            rules = []
            for o in data.get("stage_offsets") or []:
                rules.append(
                    ReminderRule(
                        activity_name="",
                        reminder_type="stage",
                        offset=ReminderOffset.from_dict(o),
                    )
                )
            for o in data.get("exchange_offsets") or []:
                rules.append(
                    ReminderRule(
                        activity_name="",
                        reminder_type="exchange",
                        offset=ReminderOffset.from_dict(o),
                    )
                )

        return cls(
            smtp_account=str(data.get("smtp_account") or ""),
            recipient=str(data.get("recipient") or ""),
            smtp_host=str(data.get("smtp_host") or base.smtp_host),
            smtp_port=int(data.get("smtp_port") or base.smtp_port),
            mail_enabled=bool(data.get("mail_enabled", bool(data.get("smtp_account")))),
            # 兼容上一个 Toast 版本的配置开关。
            desktop_popups_enabled=bool(
                data.get("desktop_popups_enabled", data.get("desktop_notifications_enabled", True))
            ),
            reminder_rules=rules,
        )


def _normalize_rules(rules: list[ReminderRule]) -> list[ReminderRule]:
    """去重 + 排序。"""
    seen: set[tuple[str, str, int]] = set()
    out: list[ReminderRule] = []
    for rule in rules:
        key = rule.dedup_key
        if key in seen:
            continue
        seen.add(key)
        out.append(rule)
    # 大提前量在前，方便展示
    out.sort(key=lambda r: (r.activity_name, r.reminder_type, -r.offset.hours))
    return out


def load_config(path: Path | None = None) -> AppConfig:
    ensure_runtime_dirs()
    cfg_path = path or CONFIG_PATH
    if not cfg_path.exists():
        cfg = AppConfig.default()
        save_config(cfg, cfg_path)
        return cfg
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    return AppConfig.from_dict(data)


def save_config(config: AppConfig, path: Path | None = None) -> Path:
    ensure_runtime_dirs()
    cfg_path = path or CONFIG_PATH
    payload = config.to_dict()
    cfg_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return cfg_path


def config_snapshot(config: AppConfig) -> dict[str, Any]:
    """调试用，不含敏感信息。"""
    data = deepcopy(config.to_dict())
    data["has_smtp_account"] = bool(config.smtp_account)
    data["effective_recipient"] = config.effective_recipient()
    return data
