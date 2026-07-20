"""设置界面：tkinter 零依赖。"""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable

from .config import AppConfig, ReminderOffset, TimeUnit, load_config, save_config
from .credentials import (
    CredentialError,
    delete_smtp_password,
    has_smtp_password,
    password_status_text,
    set_smtp_password,
)
from .mailer import MailError
from .prts import PrtsError
from .service import preview_sync_text, refresh_send_next_task, run_test_mail, sync_from_prts
from .tasks import (
    TaskError,
    disable_tasks,
    install_tasks,
    list_tasks,
    uninstall_tasks,
)


class SettingsApp(ttk.Frame):
    def __init__(self, master: tk.Tk) -> None:
        super().__init__(master, padding=12)
        self.master = master
        self.pack(fill="both", expand=True)

        self.config_data = load_config()
        self.password_var = tk.StringVar(value="")
        self.account_var = tk.StringVar(value=self.config_data.smtp_account)
        self.recipient_var = tk.StringVar(
            value=self.config_data.recipient or self.config_data.smtp_account
        )
        self.password_status_var = tk.StringVar(value=password_status_text())
        self.status_var = tk.StringVar(value="就绪")

        self.stage_rows: list[_OffsetRow] = []
        self.exchange_rows: list[_OffsetRow] = []

        self._build()
        self._load_offsets()
        self._refresh_task_status()

    def _build(self) -> None:
        title = ttk.Label(
            self,
            text="明日方舟活动邮件提醒",
            font=("Microsoft YaHei UI", 14, "bold"),
        )
        title.grid(row=0, column=0, columnspan=3, sticky="w")

        ttk.Label(
            self,
            text="数据来源：PRTS；每日 12:30、20:30 自动同步（需安装计划任务）",
            foreground="#555",
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))

        # 关卡提醒
        stage_box = ttk.LabelFrame(self, text="活动关卡结束前提醒", padding=8)
        stage_box.grid(row=2, column=0, columnspan=3, sticky="ew", pady=4)
        self.stage_container = ttk.Frame(stage_box)
        self.stage_container.pack(fill="x")
        ttk.Button(
            stage_box, text="+ 添加提醒", command=lambda: self._add_row("stage")
        ).pack(anchor="e", pady=(6, 0))

        # 兑换提醒
        exchange_box = ttk.LabelFrame(self, text="商店兑换结束前提醒", padding=8)
        exchange_box.grid(row=3, column=0, columnspan=3, sticky="ew", pady=4)
        self.exchange_container = ttk.Frame(exchange_box)
        self.exchange_container.pack(fill="x")
        ttk.Button(
            exchange_box,
            text="+ 添加提醒",
            command=lambda: self._add_row("exchange"),
        ).pack(anchor="e", pady=(6, 0))

        # SMTP
        mail_box = ttk.LabelFrame(self, text="QQ 邮箱 SMTP", padding=8)
        mail_box.grid(row=4, column=0, columnspan=3, sticky="ew", pady=4)
        mail_box.columnconfigure(1, weight=1)

        ttk.Label(mail_box, text="QQ 邮箱账号：").grid(row=0, column=0, sticky="w")
        ttk.Entry(mail_box, textvariable=self.account_var).grid(
            row=0, column=1, columnspan=2, sticky="ew", pady=2
        )

        ttk.Label(mail_box, text="SMTP 授权码：").grid(row=1, column=0, sticky="w")
        self.password_entry = ttk.Entry(mail_box, textvariable=self.password_var, show="*")
        self.password_entry.grid(row=1, column=1, sticky="ew", pady=2)
        ttk.Label(mail_box, textvariable=self.password_status_var).grid(
            row=1, column=2, sticky="w", padx=6
        )

        ttk.Label(mail_box, text="接收邮箱：").grid(row=2, column=0, sticky="w")
        ttk.Entry(mail_box, textvariable=self.recipient_var).grid(
            row=2, column=1, columnspan=2, sticky="ew", pady=2
        )

        ttk.Label(
            mail_box,
            text="授权码只进 Windows 凭据管理器，不会写入 config.json。留空则保留已保存授权码。",
            foreground="#555",
        ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))

        # 计划任务
        task_box = ttk.LabelFrame(self, text="计划任务", padding=8)
        task_box.grid(row=5, column=0, columnspan=3, sticky="ew", pady=4)
        self.task_text = tk.Text(task_box, height=4, width=70, wrap="word")
        self.task_text.pack(fill="x")
        self.task_text.configure(state="disabled")
        task_btns = ttk.Frame(task_box)
        task_btns.pack(fill="x", pady=(6, 0))
        ttk.Button(task_btns, text="安装/更新计划任务", command=self.on_install_tasks).pack(
            side="left", padx=2
        )
        ttk.Button(task_btns, text="停止全部任务", command=self.on_stop_all_tasks).pack(
            side="left", padx=2
        )
        ttk.Button(task_btns, text="卸载计划任务", command=self.on_uninstall_tasks).pack(
            side="left", padx=2
        )
        ttk.Button(task_btns, text="刷新状态", command=self._refresh_task_status).pack(
            side="left", padx=2
        )

        # 操作按钮
        btn_row = ttk.Frame(self)
        btn_row.grid(row=6, column=0, columnspan=3, sticky="ew", pady=8)
        ttk.Button(btn_row, text="发送测试邮件", command=self.on_test_mail).pack(
            side="left", padx=2
        )
        ttk.Button(btn_row, text="立即同步测试", command=self.on_sync).pack(
            side="left", padx=2
        )
        ttk.Button(btn_row, text="保存设置", command=self.on_save).pack(side="left", padx=2)
        ttk.Button(btn_row, text="清除授权码", command=self.on_clear_password).pack(
            side="left", padx=2
        )

        # 日志
        log_box = ttk.LabelFrame(self, text="输出", padding=8)
        log_box.grid(row=7, column=0, columnspan=3, sticky="nsew", pady=4)
        self.rowconfigure(7, weight=1)
        self.columnconfigure(0, weight=1)
        self.log_text = tk.Text(log_box, height=12, wrap="word")
        self.log_text.pack(fill="both", expand=True)

        status = ttk.Label(self, textvariable=self.status_var, foreground="#333")
        status.grid(row=8, column=0, columnspan=3, sticky="w", pady=(6, 0))

    def _load_offsets(self) -> None:
        for offset in self.config_data.stage_offsets:
            self._add_row("stage", offset)
        for offset in self.config_data.exchange_offsets:
            self._add_row("exchange", offset)
        if not self.stage_rows:
            self._add_row("stage", ReminderOffset(1, "day"))
        if not self.exchange_rows:
            self._add_row("exchange", ReminderOffset(1, "day"))

    def _add_row(self, kind: str, offset: ReminderOffset | None = None) -> None:
        parent = self.stage_container if kind == "stage" else self.exchange_container
        rows = self.stage_rows if kind == "stage" else self.exchange_rows
        row = _OffsetRow(
            parent,
            offset or ReminderOffset(1, "day"),
            on_delete=lambda r, k=kind: self._delete_row(k, r),
        )
        row.pack(fill="x", pady=2)
        rows.append(row)

    def _delete_row(self, kind: str, row: _OffsetRow) -> None:
        rows = self.stage_rows if kind == "stage" else self.exchange_rows
        if len(rows) <= 1:
            messagebox.showinfo("提示", "至少保留一条提醒规则")
            return
        rows.remove(row)
        row.destroy()

    def _collect_config(self) -> AppConfig | None:
        try:
            stage = [r.get_offset() for r in self.stage_rows]
            exchange = [r.get_offset() for r in self.exchange_rows]
        except ValueError as exc:
            messagebox.showerror("提醒规则无效", str(exc))
            return None

        # 查重（按小时）
        def check_dup(items: list[ReminderOffset], label: str) -> bool:
            seen: set[int] = set()
            for item in items:
                if item.hours in seen:
                    messagebox.showerror("提醒规则无效", f"{label}存在重复提前量")
                    return False
                seen.add(item.hours)
            return True

        if not check_dup(stage, "关卡提醒") or not check_dup(exchange, "兑换提醒"):
            return None

        account = self.account_var.get().strip()
        recipient = self.recipient_var.get().strip() or account
        return AppConfig(
            smtp_account=account,
            recipient=recipient,
            stage_offsets=stage,
            exchange_offsets=exchange,
            smtp_host=self.config_data.smtp_host,
            smtp_port=self.config_data.smtp_port,
        )

    def on_save(self) -> None:
        cfg = self._collect_config()
        if cfg is None:
            return
        save_config(cfg)
        self.config_data = cfg

        password = self.password_var.get().strip()
        if password:
            try:
                set_smtp_password(password)
            except CredentialError as exc:
                messagebox.showerror("授权码保存失败", str(exc))
                return
            self.password_var.set("")
            self.password_status_var.set(password_status_text())

        # 规则变更后重算提醒与 SendNext
        self._set_status("正在按新规则同步…")
        self._run_bg(self._save_sync_job, self._on_sync_done)

    def _save_sync_job(self) -> str:
        state, stats = sync_from_prts(config=self.config_data)
        return preview_sync_text(state, stats)

    def on_test_mail(self) -> None:
        cfg = self._collect_config()
        if cfg is None:
            return
        # 允许先临时写内存配置发测试；授权码若输入框有则临时用
        password = self.password_var.get().strip() or None
        if password is None and not has_smtp_password():
            messagebox.showerror("无法发信", "请先填写并保存 SMTP 授权码")
            return
        if not cfg.smtp_account:
            messagebox.showerror("无法发信", "请先填写 QQ 邮箱账号")
            return

        def job() -> str:
            # 若输入框有新授权码，先写入
            if password:
                set_smtp_password(password)
            save_config(cfg)
            run_test_mail(cfg)
            return "测试邮件已发送，请查收。"

        self._set_status("正在发送测试邮件…")
        self._run_bg(job, self._on_simple_done)

    def on_sync(self) -> None:
        cfg = self._collect_config()
        if cfg is None:
            return
        save_config(cfg)
        self.config_data = cfg
        self._set_status("正在同步 PRTS…")

        def job() -> str:
            state, stats = sync_from_prts(config=cfg)
            return preview_sync_text(state, stats)

        self._run_bg(job, self._on_sync_done)

    def on_clear_password(self) -> None:
        if not messagebox.askyesno("确认", "确定清除已保存的 SMTP 授权码？"):
            return
        try:
            delete_smtp_password()
        except CredentialError as exc:
            messagebox.showerror("失败", str(exc))
            return
        self.password_var.set("")
        self.password_status_var.set(password_status_text())
        self._append_log("已清除授权码")
        self._set_status("授权码已清除")

    def on_install_tasks(self) -> None:
        def job() -> str:
            results = install_tasks()
            refresh_send_next_task()
            lines = ["计划任务安装结果:"]
            for k, v in results.items():
                lines.append(f"  - {k}: {v}")
            return "\n".join(lines)

        self._set_status("正在安装计划任务…")
        self._run_bg(job, self._on_task_done)

    def on_stop_all_tasks(self) -> None:
        if not messagebox.askyesno(
            "停止全部任务",
            "将禁用全部 3 个计划任务（SyncNoon / SyncEvening / SendNext）。\n"
            "之后不会再自动同步或发信。\n\n确定？",
        ):
            return

        def job() -> str:
            results = disable_tasks()
            lines = ["已停止（禁用）全部任务:"]
            for k, v in results.items():
                lines.append(f"  - {k}: {v}")
            lines.append("需要恢复时点「安装/更新计划任务」，或命令行 enable-tasks。")
            return "\n".join(lines)

        self._set_status("正在停止全部任务…")
        self._run_bg(job, self._on_task_done)

    def on_uninstall_tasks(self) -> None:
        if not messagebox.askyesno(
            "卸载计划任务",
            "将删除全部 3 个计划任务。\n本地配置与授权码不会删除。\n\n确定？",
        ):
            return

        def job() -> str:
            results = uninstall_tasks()
            lines = ["计划任务卸载结果:"]
            for k, v in results.items():
                lines.append(f"  - {k}: {v}")
            return "\n".join(lines)

        self._set_status("正在卸载计划任务…")
        self._run_bg(job, self._on_task_done)

    def _refresh_task_status(self) -> None:
        try:
            tasks = list_tasks()
        except Exception as exc:  # noqa: BLE001
            text = f"读取计划任务失败: {exc}"
            tasks = []
        else:
            if not tasks:
                text = "尚未安装计划任务"
            else:
                lines = []
                for t in tasks:
                    if not t.exists:
                        lines.append(f"{t.name}: 不存在")
                    else:
                        lines.append(
                            f"{t.name}: {t.status or '?'} | 下次: {t.next_run or '-'}"
                        )
                text = "\n".join(lines)

        self.task_text.configure(state="normal")
        self.task_text.delete("1.0", "end")
        self.task_text.insert("1.0", text)
        self.task_text.configure(state="disabled")
        self.password_status_var.set(password_status_text())

    def _run_bg(self, job: Callable[[], str], done: Callable[[str | Exception], None]) -> None:
        def worker() -> None:
            try:
                result = job()
            except Exception as exc:  # noqa: BLE001
                self.master.after(0, lambda: done(exc))
            else:
                self.master.after(0, lambda: done(result))

        threading.Thread(target=worker, daemon=True).start()

    def _on_simple_done(self, result: str | Exception) -> None:
        if isinstance(result, Exception):
            self._append_log(f"失败: {result}")
            self._set_status("失败")
            messagebox.showerror("失败", str(result))
            return
        self._append_log(result)
        self._set_status("完成")
        self.password_status_var.set(password_status_text())
        messagebox.showinfo("完成", result)

    def _on_sync_done(self, result: str | Exception) -> None:
        if isinstance(result, Exception):
            self._append_log(f"同步失败: {result}")
            self._set_status("同步失败")
            if isinstance(result, (PrtsError, MailError, TaskError, CredentialError)):
                messagebox.showerror("同步失败", str(result))
            else:
                messagebox.showerror("同步失败", str(result))
            return
        self._append_log(result)
        self._set_status("同步完成")
        self._refresh_task_status()
        messagebox.showinfo("同步完成", "已更新活动与提醒，详见输出区。")

    def _on_task_done(self, result: str | Exception) -> None:
        if isinstance(result, Exception):
            self._append_log(f"任务操作失败: {result}")
            self._set_status("任务操作失败")
            messagebox.showerror("任务操作失败", str(result))
            return
        self._append_log(result)
        self._set_status("任务操作完成")
        self._refresh_task_status()
        messagebox.showinfo("完成", result)

    def _append_log(self, text: str) -> None:
        self.log_text.insert("end", text.rstrip() + "\n\n")
        self.log_text.see("end")

    def _set_status(self, text: str) -> None:
        self.status_var.set(text)


class _OffsetRow(ttk.Frame):
    def __init__(
        self,
        master: tk.Misc,
        offset: ReminderOffset,
        on_delete: Callable[[_OffsetRow], None],
    ) -> None:
        super().__init__(master)
        self.value_var = tk.StringVar(value=str(offset.value))
        self.unit_var = tk.StringVar(value="天" if offset.unit == "day" else "小时")
        ttk.Entry(self, textvariable=self.value_var, width=6).pack(side="left")
        ttk.Combobox(
            self,
            textvariable=self.unit_var,
            values=["天", "小时"],
            width=6,
            state="readonly",
        ).pack(side="left", padx=4)
        ttk.Label(self, text="前提醒").pack(side="left")
        ttk.Button(self, text="－", width=3, command=lambda: on_delete(self)).pack(
            side="right"
        )

    def get_offset(self) -> ReminderOffset:
        raw = self.value_var.get().strip()
        if not raw.isdigit():
            raise ValueError("提醒数值必须是正整数")
        value = int(raw)
        if value <= 0:
            raise ValueError("提醒数值必须大于 0")
        unit: TimeUnit = "day" if self.unit_var.get() == "天" else "hour"
        return ReminderOffset(value=value, unit=unit)


def run_gui() -> None:
    root = tk.Tk()
    root.title("明日方舟活动邮件提醒")
    root.minsize(640, 720)
    try:
        root.option_add("*Font", ("Microsoft YaHei UI", 10))
    except tk.TclError:
        pass
    SettingsApp(root)
    root.mainloop()
