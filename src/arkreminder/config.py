"""本地配置（不含 SMTP 授权码明文）。"""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from .paths import CONFIG_PATH, ensure_runtime_dirs

TimeUnit = Literal["hour", "day"]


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
class AppConfig:
    """用户可编辑配置。授权码不在这里。"""

    smtp_account: str = ""
    recipient: str = ""
    stage_offsets: list[ReminderOffset] = field(default_factory=list)
    exchange_offsets: list[ReminderOffset] = field(default_factory=list)
    smtp_host: str = "smtp.qq.com"
    smtp_port: int = 465

    def __post_init__(self) -> None:
        self.stage_offsets = _normalize_offsets(self.stage_offsets)
        self.exchange_offsets = _normalize_offsets(self.exchange_offsets)

    @classmethod
    def default(cls) -> AppConfig:
        return cls(
            stage_offsets=[
                ReminderOffset(3, "day"),
                ReminderOffset(1, "day"),
                ReminderOffset(6, "hour"),
            ],
            exchange_offsets=[
                ReminderOffset(3, "day"),
                ReminderOffset(1, "day"),
                ReminderOffset(6, "hour"),
                ReminderOffset(1, "hour"),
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
        if not self.stage_offsets and not self.exchange_offsets:
            errors.append("至少需要一条提醒规则")
        return errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "smtp_account": self.smtp_account,
            "recipient": self.recipient,
            "smtp_host": self.smtp_host,
            "smtp_port": self.smtp_port,
            "stage_offsets": [o.to_dict() for o in self.stage_offsets],
            "exchange_offsets": [o.to_dict() for o in self.exchange_offsets],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        base = cls.default()
        return cls(
            smtp_account=str(data.get("smtp_account") or ""),
            recipient=str(data.get("recipient") or ""),
            smtp_host=str(data.get("smtp_host") or base.smtp_host),
            smtp_port=int(data.get("smtp_port") or base.smtp_port),
            stage_offsets=[
                ReminderOffset.from_dict(x)
                for x in data.get("stage_offsets", [o.to_dict() for o in base.stage_offsets])
            ],
            exchange_offsets=[
                ReminderOffset.from_dict(x)
                for x in data.get(
                    "exchange_offsets",
                    [o.to_dict() for o in base.exchange_offsets],
                )
            ],
        )


def _normalize_offsets(items: list[ReminderOffset]) -> list[ReminderOffset]:
    seen: set[int] = set()
    out: list[ReminderOffset] = []
    for item in items:
        offset = item if isinstance(item, ReminderOffset) else ReminderOffset.from_dict(item)  # type: ignore[arg-type]
        hours = offset.hours
        if hours in seen:
            continue
        seen.add(hours)
        out.append(offset)
    # 大提前量在前，便于展示
    out.sort(key=lambda o: o.hours, reverse=True)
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
