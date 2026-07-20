"""PRTS 解析单元测试（不访问网络）。"""

from __future__ import annotations

from arkreminder.prts import PrtsClient


def test_parse_activity_basic() -> None:
    client = PrtsClient()
    row = {
        "fulltext": "红丝绒2026",
        "fullurl": "//prts.wiki/w/%E7%BA%A2%E4%B8%9D%E7%BB%922026",
        "printouts": {
            "活动开始时间": [{"timestamp": "1784491200", "raw": "1/2026/7/20/4/0/0/0"}],
            "活动结束时间": [{"timestamp": "1785355140", "raw": "1/2026/7/29/19/59/0/0"}],
            "兑换结束时间": [{"timestamp": "1785700740", "raw": "1/2026/8/2/19/59/0/0"}],
            "活动类型": ["支线故事"],
        },
    }
    activity = client._parse_activity("红丝绒2026", row)
    assert activity is not None
    assert activity.page == "红丝绒2026"
    assert activity.url and activity.url.startswith("https://")
    assert activity.types == ["支线故事"]
    assert activity.stage_end is not None
    assert activity.exchange_end is not None
    assert activity.stage_end.year == 2026
    assert activity.stage_end.month == 7
    # PRTS raw 是 7/29 19:59，timestamp 转东八区后为次日 03:59
    assert activity.stage_end.hour == 3
    assert activity.stage_end.minute == 59


def test_parse_skips_without_deadlines() -> None:
    client = PrtsClient()
    row = {
        "fulltext": "无时间活动",
        "fullurl": "//prts.wiki/w/x",
        "printouts": {
            "活动结束时间": [],
            "兑换结束时间": [],
            "活动类型": ["测试"],
        },
    }
    assert client._parse_activity("无时间活动", row) is None
