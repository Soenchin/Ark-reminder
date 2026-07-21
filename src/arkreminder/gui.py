"""设置界面：tkinter 零依赖。"""

from __future__ import annotations

import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk
from typing import Callable

from .config import AppConfig, ReminderOffset, ReminderRule, TimeUnit, load_config, save_config
from .credentials import (
    CredentialError,
    delete_smtp_password,
    has_smtp_password,
    password_status_text,
    set_smtp_password,
)
from .mailer import MailError
from .notifications import send_test_desktop_notification
from .prts import PrtsClient, PrtsError
from .service import preview_sync_text, refresh_send_next_task, run_test_mail, sync_from_prts
from .tasks import (
    TaskError,
    disable_tasks,
    install_tasks,
    list_tasks,
    uninstall_tasks,
)

QQ_MAIL_SECURITY_URL = (
    "https://wx.mail.qq.com/account/index"
    "?sid=zUJ1cowONFku41N6AIR2QgAA"
    "#/?tab=safety&r=1784596262515"
)

REMINDER_TYPE_OPTIONS = ["关卡", "商店"]
UNIT_OPTIONS = ["天", "小时"]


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
        self.mail_enabled_var = tk.BooleanVar(value=self.config_data.mail_enabled)
        self.desktop_popups_var = tk.BooleanVar(
            value=self.config_data.desktop_popups_enabled
        )
        self.status_var = tk.StringVar(value="就绪")

        self._rule_rows: list[_RuleRow] = []
        self._activity_names: list[str] = ["全部活动"]

        self._build()
        self._load_rules()
        self._refresh_task_status()

    # ── 构建界面 ──────────────────────────────────────────────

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

        # ── 活动提醒规则 ──
        rules_box = ttk.LabelFrame(self, text="活动提醒规则", padding=8)
        rules_box.grid(row=2, column=0, columnspan=3, sticky="ew", pady=4)
        rules_box.columnconfigure(0, weight=1)

        top_bar = ttk.Frame(rules_box)
        top_bar.grid(row=0, column=0, sticky="ew")
        top_bar.columnconfigure(0, weight=1)
        ttk.Label(
            top_bar,
            text="为特定活动设置提醒规则，或选择「全部活动」对活动中所有条目生效。",
            foreground="#555",
        ).grid(row=0, column=0, sticky="w")
        ttk.Button(
            top_bar, text="获取活动信息", command=self.on_fetch_activities
        ).grid(row=0, column=1, sticky="e")

        self.rules_container = ttk.Frame(rules_box)
        self.rules_container.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        ttk.Button(
            rules_box, text="+ 添加提醒", command=self._add_rule_row
        ).grid(row=2, column=0, sticky="e", pady=(6, 0))

        # ── SMTP ──
        mail_box = ttk.LabelFrame(self, text="QQ 邮箱 SMTP", padding=8)
        mail_box.grid(row=3, column=0, columnspan=3, sticky="ew", pady=4)
        mail_box.columnconfigure(1, weight=1)

        ttk.Label(mail_box, text="QQ 邮箱账号：").grid(row=0, column=0, sticky="w")
        ttk.Entry(mail_box, textvariable=self.account_var).grid(
            row=0, column=1, columnspan=2, sticky="ew", pady=2
        )

        ttk.Label(mail_box, text="SMTP 授权码：").grid(row=1, column=0, sticky="w")
        self.password_entry = ttk.Entry(mail_box, textvariable=self.password_var, show="*")
        self.password_entry.grid(row=1, column=1, sticky="ew", pady=2)
        auth_btn_frame = ttk.Frame(mail_box)
        auth_btn_frame.grid(row=1, column=2, sticky="w", padx=6)
        ttk.Label(auth_btn_frame, textvariable=self.password_status_var).pack(side="left")
        ttk.Button(
            auth_btn_frame,
            text="生成授权码",
            command=lambda: webbrowser.open(QQ_MAIL_SECURITY_URL),
        ).pack(side="left", padx=6)

        ttk.Label(mail_box, text="接收邮箱：").grid(row=2, column=0, sticky="w")
        ttk.Entry(mail_box, textvariable=self.recipient_var).grid(
            row=2, column=1, columnspan=2, sticky="ew", pady=2
        )

        ttk.Label(
            mail_box,
            text="授权码只进 Windows 凭据管理器，不会写入 config.json。留空则保留已保存授权码。",
            foreground="#555",
        ).grid(row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))

        # ── 通知方式 ──
        notification_box = ttk.LabelFrame(self, text="通知方式", padding=8)
        notification_box.grid(row=4, column=0, columnspan=3, sticky="ew", pady=4)
        ttk.Checkbutton(
            notification_box,
            text="Windows 强提醒弹窗（居中置顶 + 提示音）",
            variable=self.desktop_popups_var,
        ).grid(row=0, column=0, sticky="w")
        ttk.Button(
            notification_box,
            text="测试强提醒弹窗",
            command=self.on_test_desktop_notification,
        ).grid(row=0, column=1, sticky="e", padx=(10, 0))
        ttk.Checkbutton(
            notification_box,
            text="QQ 邮件提醒（可与强提醒弹窗同时开启）",
            variable=self.mail_enabled_var,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Label(
            notification_box,
            text="锁屏时弹窗会等到解锁后显示；电脑休眠/关机时，邮件可作为兜底。",
            foreground="#555",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 0))

        # ── 计划任务 ──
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

        # ── 操作按钮 ──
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

        # ── 日志 ──
        log_box = ttk.LabelFrame(self, text="输出", padding=8)
        log_box.grid(row=7, column=0, columnspan=3, sticky="nsew", pady=4)
        self.rowconfigure(7, weight=1)
        self.columnconfigure(0, weight=1)
        self.log_text = tk.Text(log_box, height=12, wrap="word")
        self.log_text.pack(fill="both", expand=True)

        status = ttk.Label(self, textvariable=self.status_var, foreground="#333")
        status.grid(row=8, column=0, columnspan=3, sticky="w", pady=(6, 0))

    # ── 规则行管理 ────────────────────────────────────────────

    def _load_rules(self) -> None:
        for rule in self.config_data.reminder_rules:
            self._add_rule_row(rule)
        if not self._rule_rows:
            self._add_rule_row(
                ReminderRule(
                    activity_name="",
                    reminder_type="stage",
                    offset=ReminderOffset(1, "day"),
                )
            )

    def _add_rule_row(self, rule: ReminderRule | None = None) -> None:
        if rule is None:
            rule = ReminderRule(
                activity_name="",
                reminder_type="stage",
                offset=ReminderOffset(1, "day"),
            )
        row = _RuleRow(
            self.rules_container,
            rule,
            activity_names=self._activity_names,
            on_delete=lambda r: self._delete_rule_row(r),
        )
        row.pack(fill="x", pady=3)
        self._rule_rows.append(row)

    def _delete_rule_row(self, row: _RuleRow) -> None:
        if len(self._rule_rows) <= 1:
            messagebox.showinfo("提示", "至少保留一条提醒规则")
            return
        self._rule_rows.remove(row)
        row.destroy()

    # ── 获取活动信息 ──────────────────────────────────────────

    def on_fetch_activities(self) -> None:
        self._set_status("正在从 PRTS 获取活动信息…")

        fetched_names: list[str] = []

        def job() -> str:
            client = PrtsClient()
            sync = client.fetch_active_activities()
            nonlocal fetched_names
            fetched_names = sorted([a.page for a in sync.activities])
            lines = [f"获取到 {len(fetched_names)} 个活动:"]
            for n in fetched_names:
                lines.append(f"  · {n}")
            if sync.warnings:
                lines.append("")
                lines.append("警告:")
                lines.extend(f"  - {w}" for w in sync.warnings)
            return "\n".join(lines)

        def done(result: str | Exception) -> None:
            if isinstance(result, Exception):
                self._append_log(f"获取活动失败: {result}")
                self._set_status("获取失败")
                return
            self._append_log(result)
            self._activity_names = ["全部活动"] + fetched_names
            for row in self._rule_rows:
                row.refresh_activity_names(self._activity_names)
            self._set_status(f"已更新活动列表（{len(fetched_names)} 个）")

        self._run_bg(job, done)

    # ── 收集配置 ──────────────────────────────────────────────

    def _collect_config(self) -> AppConfig | None:
        try:
            rules = [r.get_rule() for r in self._rule_rows]
        except ValueError as exc:
            messagebox.showerror("提醒规则无效", str(exc))
            return None

        # 查重
        seen: set[tuple[str, str, int]] = set()
        for r in rules:
            key = r.dedup_key
            if key in seen:
                type_label = "关卡" if r.reminder_type == "stage" else "商店"
                name_label = r.activity_name or "全部活动"
                messagebox.showerror(
                    "提醒规则无效",
                    f"「{name_label}」的{type_label}提醒存在重复提前量",
                )
                return None
            seen.add(key)

        account = self.account_var.get().strip()
        recipient = self.recipient_var.get().strip() or account
        return AppConfig(
            smtp_account=account,
            recipient=recipient,
            reminder_rules=rules,
            smtp_host=self.config_data.smtp_host,
            smtp_port=self.config_data.smtp_port,
            mail_enabled=self.mail_enabled_var.get(),
            desktop_popups_enabled=self.desktop_popups_var.get(),
        )

    # ── 操作回调 ──────────────────────────────────────────────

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

    def on_test_desktop_notification(self) -> None:
        # Tk 窗口必须由 GUI 主线程创建，不能放入 _run_bg。
        try:
            send_test_desktop_notification()
        except DesktopNotificationError as exc:
            messagebox.showerror("测试强提醒失败", str(exc))
            self._set_status("强提醒测试失败")
            return
        self._append_log("测试强提醒弹窗已关闭")
        self._set_status("强提醒测试完成")

    def on_test_mail(self) -> None:
        cfg = self._collect_config()
        if cfg is None:
            return
        password = self.password_var.get().strip() or None
        if password is None and not has_smtp_password():
            messagebox.showerror("无法发信", "请先填写并保存 SMTP 授权码")
            return
        if not cfg.smtp_account:
            messagebox.showerror("无法发信", "请先填写 QQ 邮箱账号")
            return

        def job() -> str:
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

    # ── 后台线程 ──────────────────────────────────────────────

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


# ── 规则行组件 ────────────────────────────────────────────────


class _RuleRow(ttk.Frame):
    """单条提醒规则行：活动名 | 关卡/商店 | 提前量 | 删除。"""

    def __init__(
        self,
        master: tk.Misc,
        rule: ReminderRule,
        activity_names: list[str],
        on_delete: Callable[[_RuleRow], None],
    ) -> None:
        super().__init__(master)

        display_name = rule.activity_name or "全部活动"
        type_label = "关卡" if rule.reminder_type == "stage" else "商店"
        unit_label = "天" if rule.offset.unit == "day" else "小时"

        self.activity_var = tk.StringVar(value=display_name)
        self.type_var = tk.StringVar(value=type_label)
        self.value_var = tk.StringVar(value=str(rule.offset.value))
        self.unit_var = tk.StringVar(value=unit_label)

        self._combo = ttk.Combobox(
            self,
            textvariable=self.activity_var,
            values=activity_names,
            width=18,
        )
        self._combo.pack(side="left")

        ttk.Combobox(
            self,
            textvariable=self.type_var,
            values=REMINDER_TYPE_OPTIONS,
            width=6,
            state="readonly",
        ).pack(side="left", padx=4)

        ttk.Label(self, text="结束前").pack(side="left")
        ttk.Entry(self, textvariable=self.value_var, width=5).pack(side="left", padx=2)
        ttk.Combobox(
            self,
            textvariable=self.unit_var,
            values=UNIT_OPTIONS,
            width=6,
            state="readonly",
        ).pack(side="left")
        ttk.Label(self, text="提醒").pack(side="left", padx=2)

        ttk.Button(self, text="－", width=3, command=lambda: on_delete(self)).pack(
            side="right", padx=2
        )

    def refresh_activity_names(self, names: list[str]) -> None:
        """更新活动名下拉选项。保留当前选中值不变（如果仍在列表内）。"""
        current = self.activity_var.get()
        self._combo["values"] = names
        if current and current not in names:
            self.activity_var.set("全部活动")

    def get_rule(self) -> ReminderRule:
        raw = self.value_var.get().strip()
        if not raw.isdigit():
            raise ValueError("提醒数值必须是正整数")
        value = int(raw)
        if value <= 0:
            raise ValueError("提醒数值必须大于 0")

        unit: TimeUnit = "day" if self.unit_var.get() == "天" else "hour"
        reminder_type = "stage" if self.type_var.get() == "关卡" else "exchange"

        name = self.activity_var.get().strip()
        if name == "全部活动":
            name = ""

        return ReminderRule(
            activity_name=name,
            reminder_type=reminder_type,
            offset=ReminderOffset(value=value, unit=unit),
        )


# ── 入口 ──────────────────────────────────────────────────────


def run_gui() -> None:
    root = tk.Tk()
    root.title("明日方舟活动邮件提醒")
    root.minsize(500, 400)
    root.geometry("680x760")
    try:
        root.option_add("*Font", ("Microsoft YaHei UI", 10))
    except tk.TclError:
        pass

    # ── 可滚动画布 ──
    canvas = tk.Canvas(root, highlightthickness=0)
    scrollbar = ttk.Scrollbar(root, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=scrollbar.set)

    inner = ttk.Frame(canvas)

    def _on_inner_configure(_event: object) -> None:
        canvas.configure(scrollregion=canvas.bbox("all"))

    inner.bind("<Configure>", _on_inner_configure)
    canvas.create_window((0, 0), window=inner, anchor="nw", tags="inner")

    def _on_canvas_configure(event: tk.Event) -> None:
        canvas.itemconfig("inner", width=event.width)

    canvas.bind("<Configure>", _on_canvas_configure)

    # 鼠标滚轮
    def _on_mousewheel(event: tk.Event) -> None:
        canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _bind_wheel(_event: object) -> None:
        canvas.bind_all("<MouseWheel>", _on_mousewheel)

    def _unbind_wheel(_event: object) -> None:
        canvas.unbind_all("<MouseWheel>")

    canvas.bind("<Enter>", _bind_wheel)
    canvas.bind("<Leave>", _unbind_wheel)

    canvas.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")

    SettingsApp(inner)
    root.mainloop()
