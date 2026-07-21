"""可选 stdio MCP Server。

普通用户不需要安装 MCP 依赖；高级用户：

    py -3 -m pip install --user -e ".[mcp]"
    py -3 -m arkreminder.mcp_server
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any


def _require_mcp():
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:  # pragma: no cover - 环境依赖
        print(
            "MCP 依赖未安装。请先执行:\n"
            '  py -3 -m pip install --user -e ".[mcp]"',
            file=sys.stderr,
        )
        raise SystemExit(2) from exc
    return FastMCP


def create_server():
    """创建并注册工具的 FastMCP 实例。"""
    FastMCP = _require_mcp()
    from .prts import PrtsError
    from .service import ClaimError, acknowledge_claim, get_status_payload, sync_and_claim_due_reminders

    mcp = FastMCP(
        "arkreminder",
        instructions=(
            "Arkreminder MCP：从 PRTS 同步明日方舟活动并管理提醒认领。"
            "调用 arkreminder_get_due_reminders 后必须对每条提醒做投递，"
            "再调用 arkreminder_acknowledge_delivery 报告成功或失败。"
        ),
    )

    @mcp.tool(
        name="arkreminder_get_due_reminders",
        description=(
            "同步 PRTS、应用 Arkreminder GUI 中的提醒规则，并认领当前到期提醒。"
            "返回的每条提醒必须先发送消息，再调用 arkreminder_acknowledge_delivery "
            "上报 success=true/false；否则 claim 超时后会重新进入待发送。"
        ),
    )
    def get_due_reminders(channel: str = "workbuddy") -> dict[str, Any]:
        try:
            return sync_and_claim_due_reminders(channel=channel)
        except PrtsError as exc:
            return {"error": "prts_unavailable", "message": str(exc), "due_reminders": []}
        except ClaimError as exc:
            return {"error": "claim_failed", "message": str(exc), "due_reminders": []}

    @mcp.tool(
        name="arkreminder_acknowledge_delivery",
        description=(
            "确认外部渠道（如 WorkBuddy 微信 Bot）的投递结果。"
            "success=true 标记为已发送；success=false 退回 pending 以便重试。"
        ),
    )
    def acknowledge_delivery(
        reminder_id: str,
        claim_token: str,
        success: bool,
        detail: str | None = None,
    ) -> dict[str, Any]:
        try:
            return acknowledge_claim(
                reminder_id,
                claim_token,
                success=success,
                detail=detail,
            )
        except ClaimError as exc:
            return {
                "error": "acknowledge_failed",
                "message": str(exc),
                "id": reminder_id,
            }

    @mcp.tool(
        name="arkreminder_status",
        description=(
            "查看当前活动、待发送/已认领提醒数量、下次提醒时间与最近同步时间。"
            "不修改状态，也不返回 SMTP 授权码。"
        ),
    )
    def status() -> dict[str, Any]:
        return get_status_payload()

    return mcp


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    server = create_server()
    # FastMCP 默认 stdio 传输
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
