"""QQ 邮箱 SMTP 发信。"""

from __future__ import annotations

import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

from .config import AppConfig
from .credentials import CredentialError, get_smtp_password

log = logging.getLogger(__name__)


class MailError(RuntimeError):
    """发信失败。"""


@dataclass(slots=True)
class MailPayload:
    subject: str
    body: str
    to_addr: str | None = None


def send_mail(config: AppConfig, payload: MailPayload, password: str | None = None) -> None:
    """通过 QQ SMTP SSL 发一封纯文本邮件。

    注意：日志与异常信息不得包含授权码。
    """
    errors = config.validate_for_mail()
    if errors:
        raise MailError("；".join(errors))

    auth = password if password is not None else get_smtp_password()
    if not auth:
        raise MailError("未找到 SMTP 授权码（请先 set-password）")

    sender = config.smtp_account.strip()
    recipient = (payload.to_addr or config.effective_recipient()).strip()
    if not recipient:
        raise MailError("接收邮箱为空")

    msg = EmailMessage()
    msg["Subject"] = payload.subject
    msg["From"] = sender
    msg["To"] = recipient
    msg.set_content(payload.body)

    context = ssl.create_default_context()
    log.info("Sending mail via %s:%s to %s", config.smtp_host, config.smtp_port, recipient)
    try:
        with smtplib.SMTP_SSL(
            config.smtp_host,
            config.smtp_port,
            context=context,
            timeout=30,
        ) as smtp:
            smtp.login(sender, auth)
            smtp.send_message(msg)
    except CredentialError as exc:
        raise MailError(str(exc)) from exc
    except smtplib.SMTPAuthenticationError as exc:
        # 不回显服务器可能带回的敏感细节过长内容
        raise MailError("SMTP 认证失败：请检查邮箱账号与授权码") from exc
    except smtplib.SMTPException as exc:
        raise MailError(f"SMTP 错误: {exc.__class__.__name__}") from exc
    except OSError as exc:
        raise MailError(f"网络/连接错误: {exc.__class__.__name__}") from exc

    log.info("Mail sent: %s", payload.subject)


def send_test_mail(config: AppConfig, password: str | None = None) -> None:
    payload = MailPayload(
        subject="【明日方舟】Arkreminder 测试邮件",
        body=(
            "这是一封来自 Arkreminder 的测试邮件。\n"
            "\n"
            "如果你能看到这封信，说明 QQ SMTP 配置可用。\n"
            f"发件账号：{config.smtp_account}\n"
            f"收件邮箱：{config.effective_recipient()}\n"
            "\n"
            "授权码不会出现在邮件或本地 JSON 配置里。\n"
        ),
    )
    send_mail(config, payload, password=password)
