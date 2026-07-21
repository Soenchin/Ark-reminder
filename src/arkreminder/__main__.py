"""命令行入口。"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import sys
from pathlib import Path

from . import __version__
from .config import load_config, save_config
from .credentials import (
    CredentialError,
    delete_smtp_password,
    has_smtp_password,
    password_status_text,
    set_smtp_password,
)
from .mailer import MailError
from .notifications import DesktopNotificationError, send_test_desktop_notification
from .prts import PrtsError, format_activities
from .service import (
    get_status_payload,
    preview_sync_text,
    refresh_send_next_task,
    run_test_mail,
    send_due_reminders,
    sync_from_prts,
)
from .tasks import (
    TaskError,
    disable_tasks,
    enable_tasks,
    install_tasks,
    list_tasks,
    uninstall_tasks,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arkreminder",
        description="明日方舟活动邮件提醒器",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="输出调试日志",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    probe = sub.add_parser("probe-prts", help="探测 PRTS 当前活动数据（不写状态）")
    probe.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 输出")
    probe.add_argument("--out", type=Path, default=None, help="写入完整结果到文件")

    sync = sub.add_parser("sync", help="从 PRTS 同步并生成/更新提醒")
    sync.add_argument("--json", dest="as_json", action="store_true")

    send = sub.add_parser("send-next", help="发送已到期的下一封提醒邮件")
    send.add_argument(
        "--all-due",
        action="store_true",
        help="发送所有已到期提醒（默认只发最早一封）",
    )
    send.add_argument(
        "--dry-run",
        action="store_true",
        help="只预览，不真正发信、不改状态",
    )
    send.add_argument("--json", dest="as_json", action="store_true")

    status = sub.add_parser("status", help="查看本地配置与待发送提醒")
    status.add_argument("--json", dest="as_json", action="store_true")

    set_account = sub.add_parser("set-account", help="设置 QQ 邮箱账号 / 接收邮箱")
    set_account.add_argument("--smtp-account", required=True, help="QQ 邮箱，如 name@qq.com")
    set_account.add_argument(
        "--recipient",
        default=None,
        help="接收邮箱；省略则默认等于发件邮箱",
    )

    set_password = sub.add_parser(
        "set-password",
        help="把 SMTP 授权码写入 Windows 凭据管理器（不进 JSON）",
    )
    set_password.add_argument(
        "--password",
        default=None,
        help="授权码；省略则交互输入（不回显）",
    )

    sub.add_parser("delete-password", help="删除已保存的 SMTP 授权码")
    sub.add_parser("test-mail", help="发送一封测试邮件")
    sub.add_parser("test-desktop-notification", help="显示一条 Windows 强提醒测试弹窗")
    sub.add_parser("gui", help="打开设置界面")

    install = sub.add_parser("install-tasks", help="安装/更新 3 个固定计划任务")
    install.add_argument("--json", dest="as_json", action="store_true")

    uninstall = sub.add_parser("uninstall-tasks", help="删除 3 个计划任务")
    uninstall.add_argument("--json", dest="as_json", action="store_true")

    stop = sub.add_parser("stop-tasks", help="禁用（停止）全部计划任务")
    stop.add_argument("--json", dest="as_json", action="store_true")

    enable = sub.add_parser("enable-tasks", help="启用全部计划任务")
    enable.add_argument("--json", dest="as_json", action="store_true")

    tasks = sub.add_parser("tasks", help="查看 3 个计划任务状态")
    tasks.add_argument("--json", dest="as_json", action="store_true")

    return parser


def cmd_probe_prts(args: argparse.Namespace) -> int:
    from .prts import PrtsClient

    client = PrtsClient()
    try:
        result = client.fetch_active_activities()
    except PrtsError as exc:
        print(f"PRTS 查询失败: {exc}", file=sys.stderr)
        return 2

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"已写入: {args.out}")

    if args.as_json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"同步时间: {result.fetched_at.isoformat()}")
        print(f"查询日期: {result.query_date}")
        print(f"活动数: {len(result.activities)}")
        if result.warnings:
            print("警告:")
            for w in result.warnings:
                print(f"  - {w}")
        print()
        print(format_activities(result.activities))
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    try:
        state, stats = sync_from_prts()
    except PrtsError as exc:
        print(f"同步失败: {exc}", file=sys.stderr)
        return 2

    if args.as_json:
        print(
            json.dumps(
                {
                    "stats": stats,
                    "pending": [r.to_dict() for r in state.pending_reminders()],
                    "last_sync": state.last_sync.to_dict() if state.last_sync else None,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(preview_sync_text(state, stats))
        if stats.get("send_next_task"):
            print(f"SendNext 任务: {stats['send_next_task']}")
    return 0


def cmd_send_next(args: argparse.Namespace) -> int:
    try:
        result = send_due_reminders(
            only_next=not args.all_due,
            dry_run=args.dry_run,
        )
    except MailError as exc:
        print(f"发信失败: {exc}", file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if result["dry_run"]:
            print("[dry-run] 不会真正发信")
        if result["sent"]:
            print("已处理:")
            for rid in result["sent"]:
                print(f"  - {rid}")
        else:
            print("当前没有到期提醒")
        if result.get("errors"):
            print("错误:")
            for err in result["errors"]:
                print(f"  - {err}")
        nxt = result.get("next")
        if nxt:
            print(
                f"下一封: {nxt['send_at']} | {nxt['activity_page']} | {nxt['id']}"
            )
        if result.get("send_next_task"):
            print(f"SendNext 任务: {result['send_next_task']}")
        print(f"剩余待发送: {result['remaining_pending']}")
    return 1 if result.get("errors") else 0


def cmd_status(args: argparse.Namespace) -> int:
    payload = get_status_payload()

    if args.as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"发件邮箱: {payload['smtp_account'] or '（未设置）'}")
    print(f"接收邮箱: {payload['recipient'] or '（未设置）'}")
    print(f"授权码: {payload['password']}")
    rules = payload.get("reminder_rules") or []
    if rules:
        print("提醒规则:")
        for r in rules:
            name = r.get("activity_name") or "全部活动"
            kind = "关卡" if r.get("reminder_type") == "stage" else "商店"
            offset = r.get("offset") or {}
            unit = "小时" if offset.get("unit") == "hour" else "天"
            print(f"  · {name} [{kind}] 结束前 {offset.get('value')}{unit} 提醒")
    else:
        print("提醒规则: （无）")
    print(f"最近同步: {payload['last_sync_at'] or '（尚未同步）'}")
    print(f"待发送: {payload['pending_count']}")
    print(f"已认领: {payload['claimed_count']}")
    if payload["next"]:
        n = payload["next"]
        print(f"下一封: {n['send_at']} | {n['activity_page']} | {n['id']}")
    pending = payload.get("pending") or []
    if pending:
        print("待发送列表（最多 10 条）:")
        for r in pending[:10]:
            print(
                f"  - {r['send_at']} | {r['kind']} | {r['activity_page']} | {r['id']}"
            )
    claimed = payload.get("claimed") or []
    if claimed:
        print("已认领列表（最多 10 条）:")
        for r in claimed[:10]:
            print(
                f"  - {r['send_at']} | {r['kind']} | {r['activity_page']} | {r['id']}"
            )
    return 0


def cmd_set_account(args: argparse.Namespace) -> int:
    config = load_config()
    config.smtp_account = args.smtp_account.strip()
    if args.recipient is None:
        config.recipient = config.smtp_account
    else:
        config.recipient = args.recipient.strip()
    path = save_config(config)
    print(f"已保存账号配置: {path}")
    print(f"发件: {config.smtp_account}")
    print(f"收件: {config.effective_recipient()}")
    print(f"授权码: {password_status_text()}")
    return 0


def cmd_set_password(args: argparse.Namespace) -> int:
    password = args.password
    if password is None:
        password = getpass.getpass("SMTP 授权码（输入不回显）: ")
        confirm = getpass.getpass("再输入一次确认: ")
        if password != confirm:
            print("两次输入不一致", file=sys.stderr)
            return 2
    try:
        set_smtp_password(password)
    except CredentialError as exc:
        print(f"保存失败: {exc}", file=sys.stderr)
        return 2
    print(f"授权码状态: {password_status_text()}")
    print("已写入 Windows 凭据管理器（Arkreminder.QQSMTP），不会写入 config.json。")
    return 0


def cmd_delete_password(_: argparse.Namespace) -> int:
    try:
        existed = delete_smtp_password()
    except CredentialError as exc:
        print(f"删除失败: {exc}", file=sys.stderr)
        return 2
    print("已删除授权码" if existed else "本来就没有保存授权码")
    return 0


def cmd_test_mail(_: argparse.Namespace) -> int:
    if not has_smtp_password():
        print("尚未保存授权码，请先: python -m arkreminder set-password", file=sys.stderr)
        return 2
    try:
        run_test_mail()
    except MailError as exc:
        print(f"测试邮件失败: {exc}", file=sys.stderr)
        return 2
    print("测试邮件已发送，请查收。")
    return 0


def cmd_test_desktop_notification(_: argparse.Namespace) -> int:
    try:
        send_test_desktop_notification()
    except DesktopNotificationError as exc:
        print(f"测试桌面通知失败: {exc}", file=sys.stderr)
        return 2
    print("测试强提醒弹窗已关闭。")
    return 0


def cmd_gui(_: argparse.Namespace) -> int:
    from .gui import run_gui

    run_gui()
    return 0


def _print_task_map(results: dict[str, str], as_json: bool) -> None:
    if as_json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return
    for name, status in results.items():
        print(f"{name}: {status}")


def cmd_install_tasks(args: argparse.Namespace) -> int:
    try:
        results = install_tasks()
        # 安装后立刻按当前待发送列表校准 SendNext
        results["SendNext.reschedule"] = refresh_send_next_task()
    except TaskError as exc:
        print(f"安装失败: {exc}", file=sys.stderr)
        return 2
    _print_task_map(results, args.as_json)
    return 0


def cmd_uninstall_tasks(args: argparse.Namespace) -> int:
    try:
        results = uninstall_tasks()
    except TaskError as exc:
        print(f"卸载失败: {exc}", file=sys.stderr)
        return 2
    _print_task_map(results, args.as_json)
    return 0


def cmd_stop_tasks(args: argparse.Namespace) -> int:
    try:
        results = disable_tasks()
    except TaskError as exc:
        print(f"停止失败: {exc}", file=sys.stderr)
        return 2
    _print_task_map(results, args.as_json)
    return 0


def cmd_enable_tasks(args: argparse.Namespace) -> int:
    try:
        results = enable_tasks()
        results["SendNext.reschedule"] = refresh_send_next_task()
    except TaskError as exc:
        print(f"启用失败: {exc}", file=sys.stderr)
        return 2
    _print_task_map(results, args.as_json)
    return 0


def cmd_tasks(args: argparse.Namespace) -> int:
    infos = list_tasks()
    if args.as_json:
        print(json.dumps([i.to_dict() for i in infos], ensure_ascii=False, indent=2))
        return 0
    for info in infos:
        if not info.exists:
            print(f"{info.name}: 不存在")
            continue
        print(
            f"{info.name}: {info.status or '?'} | 下次: {info.next_run or '-'} | "
            f"上次: {info.last_run or '-'} | 结果: {info.last_result or '-'}"
        )
        if info.task_to_run:
            print(f"  命令: {info.task_to_run}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

    handlers = {
        "probe-prts": cmd_probe_prts,
        "sync": cmd_sync,
        "send-next": cmd_send_next,
        "status": cmd_status,
        "set-account": cmd_set_account,
        "set-password": cmd_set_password,
        "delete-password": cmd_delete_password,
        "test-mail": cmd_test_mail,
        "test-desktop-notification": cmd_test_desktop_notification,
        "gui": cmd_gui,
        "install-tasks": cmd_install_tasks,
        "uninstall-tasks": cmd_uninstall_tasks,
        "stop-tasks": cmd_stop_tasks,
        "enable-tasks": cmd_enable_tasks,
        "tasks": cmd_tasks,
    }
    handler = handlers.get(args.command)
    if handler is None:
        parser.error(f"未知命令: {args.command}")
        return 2
    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
