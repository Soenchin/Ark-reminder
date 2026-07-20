"""凭据读写测试（使用独立服务名，避免污染正式项）。"""

from __future__ import annotations

import keyring

from arkreminder import credentials


def test_password_roundtrip(monkeypatch) -> None:
    service = "Arkreminder.TestQQSMTP"
    user = "smtp_auth_test"

    monkeypatch.setattr(credentials, "SERVICE_NAME", service)
    monkeypatch.setattr(credentials, "USERNAME_KEY", user)

    # 清理残留
    try:
        keyring.delete_password(service, user)
    except Exception:
        pass

    assert credentials.has_smtp_password() is False
    credentials.set_smtp_password("unit-test-secret")
    assert credentials.has_smtp_password() is True
    assert credentials.get_smtp_password() == "unit-test-secret"
    assert credentials.password_status_text() == "已保存"
    assert credentials.delete_smtp_password() is True
    assert credentials.has_smtp_password() is False
