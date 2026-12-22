"""Tests for requiring a confirmed email before sign-in."""

import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import Settings, settings
from app.core.rate_limit import auth_rate_limiter
from app.models.user import User

PASSWORD = "secure_password_12345"
SINCE = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture(autouse=True)
def required(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_VERIFICATION_REQUIRED_SINCE", SINCE)
    auth_rate_limiter.reset()
    yield
    auth_rate_limiter.reset()


@pytest.fixture
def outbox(monkeypatch) -> list[tuple[str, str]]:
    sent: list[tuple[str, str]] = []

    async def fake_send(to: str, _subject: str, body: str) -> None:
        sent.append((to, re.search(r"token=([\w-]+)", body).group(1)))

    monkeypatch.setattr("app.api.auth.send_email_safely", fake_send)
    return sent


def creds(email: str) -> dict[str, str]:
    return {"email": email, "password": PASSWORD}


async def me(client) -> dict | None:
    return (await client.get("/api/auth/me")).json()


@pytest.mark.asyncio
async def test_sign_up_waits_for_confirmation(client, outbox):
    created = await client.post("/api/auth/register", json=creds("new@example.com"))
    assert created.status_code == 201
    assert created.json() == {
        "verification_required": True,
        "email": "new@example.com",
    }
    assert "set-cookie" not in created.headers

    blocked = await client.post("/api/auth/login", json=creds("new@example.com"))
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "email_unverified"
    assert "set-cookie" not in blocked.headers
    wrong = await client.post(
        "/api/auth/login", json={"email": "new@example.com", "password": "wrong"}
    )
    assert wrong.status_code == 401
    assert await me(client) is None

    confirmed = await client.post(
        "/api/auth/verify-email", json={"token": outbox[0][1]}
    )
    assert confirmed.json()["user"]["email"] == "new@example.com"
    assert (await me(client))["email"] == "new@example.com"
    client.cookies.clear()
    login = await client.post("/api/auth/login", json=creds("new@example.com"))
    assert login.status_code == 200


@pytest.mark.asyncio
async def test_confirming_never_switches_a_signed_in_account(client, outbox):
    await client.post("/api/auth/register", json=creds("first@example.com"))
    await client.post("/api/auth/verify-email", json={"token": outbox[0][1]})
    await client.post("/api/auth/register", json=creds("second@example.com"))
    second = await client.post("/api/auth/verify-email", json={"token": outbox[1][1]})
    assert second.json()["user"] is None
    assert (await me(client))["email"] == "first@example.com"


@pytest.mark.asyncio
async def test_new_link_while_signed_out(client, outbox):
    await client.post("/api/auth/register", json=creds("again@example.com"))
    replies = [
        await client.post("/api/auth/request-verification", json={"email": email})
        for email in ("again@example.com", "nobody@example.com")
    ]
    assert replies[0].json() == replies[1].json()
    assert [to for to, _ in outbox] == ["again@example.com"] * 2
    old = await client.post("/api/auth/verify-email", json={"token": outbox[0][1]})
    assert old.status_code == 400
    new = await client.post("/api/auth/verify-email", json={"token": outbox[1][1]})
    assert new.status_code == 200


@pytest.mark.asyncio
async def test_resending_is_limited_even_between_sign_in_attempts(client, outbox):
    await client.post("/api/auth/register", json=creds("spam@example.com"))
    codes = []
    for _ in range(8):
        await client.post("/api/auth/login", json=creds("spam@example.com"))
        sent = await client.post(
            "/api/auth/request-verification", json={"email": "spam@example.com"}
        )
        codes.append(sent.status_code)
    assert codes[-1] == 429
    assert len(outbox) <= 6


@pytest.mark.asyncio
async def test_password_reset_also_confirms(client, outbox):
    await client.post("/api/auth/register", json=creds("reset@example.com"))
    await client.post("/api/auth/forgot-password", json={"email": "reset@example.com"})
    await client.post(
        "/api/auth/reset-password", json={"token": outbox[1][1], "password": PASSWORD}
    )
    login = await client.post("/api/auth/login", json=creds("reset@example.com"))
    assert login.status_code == 200


@pytest.mark.asyncio
async def test_only_stale_new_accounts_are_deleted(client, outbox, db_session):
    now = datetime.now(UTC)

    def user(name: str, created: datetime, **extra) -> User:
        return User(
            email=f"{name}@example.com",
            password_hash="x",
            display_name=name,
            created_at=created,
            **extra,
        )

    week_ago = now - timedelta(days=8)
    db_session.add_all(
        [
            user("stale", week_ago),
            user("recent", now - timedelta(days=6)),
            user("confirmed", week_ago, email_verified_at=week_ago),
            user("google", week_ago, google_sub="g-1"),
            user("before-rule", SINCE - timedelta(days=1)),
        ]
    )
    await db_session.commit()

    again = await client.post("/api/auth/register", json=creds("stale@example.com"))
    assert again.status_code == 201
    db_session.expire_all()
    rows = await db_session.scalars(select(User).where(User.password_hash == "x"))
    assert {u.display_name for u in rows} == {
        "recent",
        "confirmed",
        "google",
        "before-rule",
    }


@pytest.mark.asyncio
async def test_off_by_default(client, outbox, monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_VERIFICATION_REQUIRED_SINCE", None)
    created = await client.post("/api/auth/register", json=creds("off@example.com"))
    assert created.json()["email_verified_at"] is None
    assert (await me(client))["email"] == "off@example.com"


@pytest.mark.parametrize(
    ("value", "required"),
    [("", False), ("2026-01-01", True), ("2999-01-01", False)],
)
def test_setting_is_a_date(value, required):
    config = Settings(EMAIL_VERIFICATION_REQUIRED_SINCE=value)
    assert config.email_verification_required is required
