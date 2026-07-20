"""领域模型。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any


@dataclass(slots=True)
class Activity:
    """PRTS 上的一条活动记录。"""

    page: str
    url: str | None = None
    start: datetime | None = None
    stage_end: datetime | None = None
    exchange_end: datetime | None = None
    types: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        """稳定唯一标识：使用 PRTS 页面名。"""
        return self.page

    def to_dict(self) -> dict[str, Any]:
        return {
            "page": self.page,
            "url": self.url,
            "start": self.start.isoformat() if self.start else None,
            "stage_end": self.stage_end.isoformat() if self.stage_end else None,
            "exchange_end": self.exchange_end.isoformat()
            if self.exchange_end
            else None,
            "types": list(self.types),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Activity:
        def parse_dt(value: Any) -> datetime | None:
            if not value:
                return None
            if isinstance(value, datetime):
                return value
            return datetime.fromisoformat(str(value))

        return cls(
            page=str(data["page"]),
            url=data.get("url"),
            start=parse_dt(data.get("start")),
            stage_end=parse_dt(data.get("stage_end")),
            exchange_end=parse_dt(data.get("exchange_end")),
            types=list(data.get("types") or []),
        )


@dataclass(slots=True)
class SyncResult:
    """一次 PRTS 同步的结果。"""

    fetched_at: datetime
    activities: list[Activity] = field(default_factory=list)
    source: str = "prts"
    query_date: str | None = None
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "fetched_at": self.fetched_at.isoformat(),
            "source": self.source,
            "query_date": self.query_date,
            "warnings": list(self.warnings),
            "activities": [a.to_dict() for a in self.activities],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SyncResult:
        return cls(
            fetched_at=datetime.fromisoformat(str(data["fetched_at"])),
            source=str(data.get("source") or "prts"),
            query_date=data.get("query_date"),
            warnings=list(data.get("warnings") or []),
            activities=[Activity.from_dict(a) for a in data.get("activities") or []],
        )
