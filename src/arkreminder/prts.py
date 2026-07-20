"""PRTS Wiki 数据源客户端。

通过 Semantic MediaWiki ask API 读取：
- 活动结束时间
- 兑换结束时间
- 活动开始时间（可选）
- 活动类型（可选，供未来过滤）
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from .models import Activity, SyncResult

log = logging.getLogger(__name__)

PRTS_API = "https://prts.wiki/api.php"
DEFAULT_UA = "Arkreminder/0.1 (local Windows tool; personal use)"
CST = timezone(timedelta(hours=8), name="Asia/Shanghai")

PROP_STAGE_END = "活动结束时间"
PROP_EXCHANGE_END = "兑换结束时间"
PROP_START = "活动开始时间"
PROP_TYPE = "活动类型"


class PrtsError(RuntimeError):
    """PRTS 请求或解析失败。"""


class PrtsClient:
    def __init__(
        self,
        api_url: str = PRTS_API,
        user_agent: str = DEFAULT_UA,
        timeout: float = 30.0,
    ) -> None:
        self.api_url = api_url
        self.user_agent = user_agent
        self.timeout = timeout

    def fetch_active_activities(
        self,
        on_or_after: date | datetime | None = None,
    ) -> SyncResult:
        """拉取仍有关卡结束或兑换结束未过期的活动。

        参数 on_or_after:
            默认使用当前东八区日期。查询条件为 ``属性::>YYYY-MM-DD``，
            实测该格式比 unix 时间戳更稳定。
        """
        now = datetime.now(CST)
        if on_or_after is None:
            query_day = now.date()
        elif isinstance(on_or_after, datetime):
            query_day = on_or_after.astimezone(CST).date()
        else:
            query_day = on_or_after

        day_text = query_day.isoformat()
        warnings: list[str] = []
        merged: dict[str, Activity] = {}

        # 关卡未结束，或兑换未结束，都可能需要提醒。
        queries = [
            (
                "stage_end",
                (
                    f"[[{PROP_STAGE_END}::>{day_text}]]"
                    f"|?{PROP_STAGE_END}|?{PROP_EXCHANGE_END}|?{PROP_START}|?{PROP_TYPE}"
                    f"|limit=50|sort={PROP_STAGE_END}|order=asc"
                ),
            ),
            (
                "exchange_end",
                (
                    f"[[{PROP_EXCHANGE_END}::>{day_text}]]"
                    f"|?{PROP_STAGE_END}|?{PROP_EXCHANGE_END}|?{PROP_START}|?{PROP_TYPE}"
                    f"|limit=50|sort={PROP_EXCHANGE_END}|order=asc"
                ),
            ),
        ]

        for label, query in queries:
            try:
                payload = self.ask(query)
            except PrtsError as exc:
                warnings.append(f"{label} 查询失败: {exc}")
                log.warning("PRTS %s query failed: %s", label, exc)
                continue

            results = (payload.get("query") or {}).get("results") or {}
            if not isinstance(results, dict):
                warnings.append(f"{label} 返回 results 类型异常: {type(results).__name__}")
                continue

            for title, row in results.items():
                activity = self._parse_activity(title, row)
                if activity is None:
                    warnings.append(f"跳过无法解析的条目: {title}")
                    continue
                # 后写覆盖前写；两路查询字段相同，合并即可。
                merged[activity.page] = activity

        activities = sorted(
            merged.values(),
            key=lambda a: self._sort_key(a),
        )

        return SyncResult(
            fetched_at=now,
            activities=activities,
            source="prts",
            query_date=day_text,
            warnings=warnings,
        )

    def ask(self, query: str) -> dict[str, Any]:
        """执行 SMW ask 查询，返回原始 JSON。"""
        params = {
            "action": "ask",
            "query": query,
            "format": "json",
        }
        url = f"{self.api_url}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": self.user_agent,
                "Accept": "application/json",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
            raise PrtsError(f"HTTP {exc.code}: {body[:300]}") from exc
        except urllib.error.URLError as exc:
            raise PrtsError(f"网络错误: {exc.reason}") from exc
        except TimeoutError as exc:
            raise PrtsError("请求超时") from exc

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise PrtsError(f"JSON 解析失败: {exc}") from exc

        if "error" in data:
            raise PrtsError(f"API error: {data['error']}")
        return data

    def _parse_activity(self, title: str, row: dict[str, Any]) -> Activity | None:
        printouts = row.get("printouts") or {}
        page = str(row.get("fulltext") or title)
        url = self._normalize_url(row.get("fullurl"))

        stage_end = self._first_datetime(printouts.get(PROP_STAGE_END))
        exchange_end = self._first_datetime(printouts.get(PROP_EXCHANGE_END))
        start = self._first_datetime(printouts.get(PROP_START))
        types = self._first_strings(printouts.get(PROP_TYPE))

        # 两个截止时间都没有就没法提醒。
        if stage_end is None and exchange_end is None:
            return None

        return Activity(
            page=page,
            url=url,
            start=start,
            stage_end=stage_end,
            exchange_end=exchange_end,
            types=types,
        )

    @staticmethod
    def _normalize_url(value: Any) -> str | None:
        if not value:
            return None
        text = str(value)
        if text.startswith("//"):
            return "https:" + text
        return text

    @staticmethod
    def _first_datetime(values: Any) -> datetime | None:
        if not values:
            return None
        if not isinstance(values, list):
            values = [values]
        item = values[0]
        if isinstance(item, dict) and "timestamp" in item:
            ts = int(item["timestamp"])
            # PRTS 时间戳按东八区业务时间理解。
            return datetime.fromtimestamp(ts, tz=CST)
        if isinstance(item, (int, float)):
            return datetime.fromtimestamp(int(item), tz=CST)
        if isinstance(item, str) and item.isdigit():
            return datetime.fromtimestamp(int(item), tz=CST)
        return None

    @staticmethod
    def _first_strings(values: Any) -> list[str]:
        if not values:
            return []
        if not isinstance(values, list):
            values = [values]
        out: list[str] = []
        for item in values:
            if isinstance(item, dict):
                text = item.get("fulltext") or item.get("raw") or item.get("*")
                if text:
                    out.append(str(text))
            elif item is not None:
                out.append(str(item))
        return out

    @staticmethod
    def _sort_key(activity: Activity) -> tuple[int, str]:
        candidates = [
            int(dt.timestamp())
            for dt in (activity.stage_end, activity.exchange_end)
            if dt is not None
        ]
        soonest = min(candidates) if candidates else 2**63 - 1
        return soonest, activity.page


def format_activities(activities: Iterable[Activity]) -> str:
    """把活动列表格式化成人类可读文本。"""
    lines: list[str] = []
    for a in activities:
        types = "、".join(a.types) if a.types else "未分类"
        lines.append(f"· {a.page} [{types}]")
        lines.append(f"  开始: { _fmt(a.start) }")
        lines.append(f"  关卡结束: { _fmt(a.stage_end) }")
        lines.append(f"  兑换结束: { _fmt(a.exchange_end) }")
        if a.url:
            lines.append(f"  链接: {a.url}")
    return "\n".join(lines) if lines else "（无活动）"


def _fmt(value: datetime | None) -> str:
    if value is None:
        return "—"
    return value.astimezone(CST).strftime("%Y-%m-%d %H:%M %z")
