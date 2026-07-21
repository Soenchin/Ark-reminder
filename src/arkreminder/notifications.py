"""Windows 强提醒弹窗：不依赖右下角 Toast 或常驻服务。"""

from __future__ import annotations

import tkinter as tk
import webbrowser
from datetime import datetime
from tkinter import ttk

from .messages import format_delivery_message
from .state import Reminder


class DesktopNotificationError(RuntimeError):
    """本地强提醒窗口无法创建。"""


class ReminderPopup:
    """置顶、居中的一次性提醒窗；返回用户的操作。"""

    def __init__(self, title: str, body: str, url: str | None = None) -> None:
        self.title = title
        self.body = body
        self.url = url
        self.result = "acknowledged"
        self.root: tk.Tk | None = None

    def show(self) -> str:
        try:
            root = tk.Tk()
            self.root = root
            root.title(self.title)
            root.attributes("-topmost", True)
            root.resizable(False, False)
            root.protocol("WM_DELETE_WINDOW", self._acknowledge)

            frame = ttk.Frame(root, padding=22)
            frame.pack(fill="both", expand=True)
            ttk.Label(frame, text="⚠️  明日方舟提醒", font=("Microsoft YaHei UI", 18, "bold")).pack(
                anchor="w"
            )
            ttk.Label(frame, text=self.body, justify="left", wraplength=520).pack(
                anchor="w", pady=(14, 18)
            )

            buttons = ttk.Frame(frame)
            buttons.pack(fill="x")
            if self.url:
                ttk.Button(buttons, text="打开 PRTS", command=self._open_url).pack(
                    side="left", padx=(0, 8)
                )
            ttk.Button(buttons, text="10 分钟后再提醒", command=self._snooze).pack(
                side="left", padx=(0, 8)
            )
            ttk.Button(buttons, text="知道了", command=self._acknowledge).pack(side="right")

            root.update_idletasks()
            width, height = root.winfo_width(), root.winfo_height()
            x = (root.winfo_screenwidth() - width) // 2
            y = (root.winfo_screenheight() - height) // 3
            root.geometry(f"+{x}+{y}")
            root.lift()
            root.focus_force()
            root.bell()
            root.mainloop()
            return self.result
        except tk.TclError as exc:
            raise DesktopNotificationError(f"无法显示 Windows 提醒窗口: {exc}") from exc
        finally:
            if self.root is not None:
                try:
                    self.root.destroy()
                except tk.TclError:
                    pass

    def _open_url(self) -> None:
        if self.url:
            webbrowser.open(self.url)
        self.root.lift() if self.root else None

    def _snooze(self) -> None:
        self.result = "snoozed"
        self._close()

    def _acknowledge(self) -> None:
        self.result = "acknowledged"
        self._close()

    def _close(self) -> None:
        if self.root is not None:
            self.root.quit()


def send_desktop_notification(reminder: Reminder, *, now: datetime | None = None) -> str:
    """显示强提醒窗口，返回 acknowledged 或 snoozed。"""
    kind_label = "关卡" if reminder.kind == "stage" else "商店"
    return ReminderPopup(
        title=f"Arkreminder：{reminder.activity_page} {kind_label}提醒",
        body=format_delivery_message(reminder, now=now),
        url=reminder.activity_url,
    ).show()


def send_test_desktop_notification() -> None:
    """从 GUI/CLI 弹出测试窗口。"""
    ReminderPopup(
        title="Arkreminder 测试提醒",
        body="如果你看到这个置顶弹窗并听到提示音，强提醒已可用。\n\n"
        "锁屏时窗口会留在当前已登录会话中；解锁后即可看到。",
    ).show()
