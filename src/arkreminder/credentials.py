"""SMTP 授权码：只进 Windows Credential Manager，不进 JSON。"""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

# Windows 凭据管理器中的服务名 / 用户名键
SERVICE_NAME = "Arkreminder.QQSMTP"
USERNAME_KEY = "smtp_auth"


class CredentialError(RuntimeError):
    """凭据读写失败。"""


def set_smtp_password(password: str) -> None:
    password = (password or "").strip()
    if not password:
        raise CredentialError("授权码不能为空")
    try:
        keyring.set_password(SERVICE_NAME, USERNAME_KEY, password)
    except KeyringError as exc:
        raise CredentialError(f"写入凭据管理器失败: {exc}") from exc


def get_smtp_password() -> str | None:
    try:
        value = keyring.get_password(SERVICE_NAME, USERNAME_KEY)
    except KeyringError as exc:
        raise CredentialError(f"读取凭据管理器失败: {exc}") from exc
    if value is None:
        return None
    value = value.strip()
    return value or None


def delete_smtp_password() -> bool:
    """删除授权码。返回是否原本存在。"""
    existed = get_smtp_password() is not None
    try:
        keyring.delete_password(SERVICE_NAME, USERNAME_KEY)
    except PasswordDeleteError:
        return False
    except KeyringError as exc:
        raise CredentialError(f"删除凭据失败: {exc}") from exc
    return existed


def has_smtp_password() -> bool:
    return get_smtp_password() is not None


def password_status_text() -> str:
    return "已保存" if has_smtp_password() else "未保存"
