"""`mail`: the install's one mail server (KEYCLOAK_SMTP_*, shared with Keycloak). Off without host or sender;
STARTTLS, SMTPS and authentication as configured."""

import pytest
from keyconnect_api import mail
from keyconnect_api import settings as settings_mod


def _s(**env):
    return settings_mod.load({k: v for k, v in env.items()})


@pytest.mark.parametrize(
    "env",
    [{}, {"KEYCLOAK_SMTP_HOST": "smtp.example.com"}, {"KEYCLOAK_SMTP_FROM": "kc@example.com"}],
)
def test_mail_off_without_host_or_sender(env):
    assert not mail.configured(_s(**env))


async def test_send_without_configuration_returns_false():
    assert await mail.send(_s(), "lea@example.com", "Hi", "Body") is False


class FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout):
        self.calls = [("connect", host, port)]
        FakeSMTP.last = self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        self.calls.append(("starttls",))

    def login(self, user, password):
        self.calls.append(("login", user, password))

    def send_message(self, msg):
        self.calls.append(("send", msg["To"], msg["From"], msg["Subject"], msg.get_content().strip()))


async def test_send_with_starttls_and_auth(monkeypatch):
    monkeypatch.setattr(mail.smtplib, "SMTP", FakeSMTP)
    s = _s(
        KEYCLOAK_SMTP_HOST="smtp.example.com",
        KEYCLOAK_SMTP_FROM="kc@example.com",
        KEYCLOAK_SMTP_AUTH="true",
        KEYCLOAK_SMTP_USER="u",
        KEYCLOAK_SMTP_PASSWORD="p",
    )
    assert await mail.send(s, "lea@example.com", "Ana invited you", "Open the link") is True
    assert FakeSMTP.last.calls == [
        ("connect", "smtp.example.com", 587),
        ("starttls",),
        ("login", "u", "p"),
        ("send", "lea@example.com", "kc@example.com", "Ana invited you", "Open the link"),
    ]


async def test_send_plain_without_starttls(monkeypatch):
    monkeypatch.setattr(mail.smtplib, "SMTP", FakeSMTP)
    s = _s(
        KEYCLOAK_SMTP_HOST="mailpit",
        KEYCLOAK_SMTP_PORT="1025",
        KEYCLOAK_SMTP_FROM="kc@example.com",
        KEYCLOAK_SMTP_STARTTLS="false",
    )
    assert await mail.send(s, "lea@example.com", "S", "B") is True
    assert [c[0] for c in FakeSMTP.last.calls] == ["connect", "send"]


async def test_send_failure_returns_false(monkeypatch):
    class Broken(FakeSMTP):
        def send_message(self, msg):
            raise OSError("refused")

    monkeypatch.setattr(mail.smtplib, "SMTP", Broken)
    s = _s(KEYCLOAK_SMTP_HOST="smtp.example.com", KEYCLOAK_SMTP_FROM="kc@example.com")
    assert await mail.send(s, "lea@example.com", "S", "B") is False
