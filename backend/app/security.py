import asyncio
import contextlib
import hashlib
import hmac
import secrets
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException, Request

from .config import settings
from .db import one, pool

hasher = PasswordHasher()
CLIENT_COOKIE = "support_client"
STAFF_COOKIE = "support_staff"


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def csrf(token: str) -> str:
    return hmac.new(settings.csrf_secret.encode(), token.encode(), hashlib.sha256).hexdigest()


def error(status, code, message):
    raise HTTPException(status, {"code": code, "message": message})


def require_csrf(request: Request, token: str):
    if not hmac.compare_digest(csrf(token), request.headers.get("X-CSRF-Token", "")):
        error(403, "csrf", "Обновите страницу и повторите действие.")


async def staff(request: Request, mutate=False):
    token = request.cookies.get(STAFF_COOKIE, "")
    async with pool.connection() as conn:
        actor = await one(
            conn,
            """SELECT u.id,u.email,u.display_name,u.role,s.id AS session_id
            FROM staff_sessions s JOIN staff_users u ON u.id=s.user_id
            WHERE s.token_hash=%s AND s.expires_at>now() AND NOT s.revoked AND u.enabled""",
            (digest(token),),
        )
    if not actor:
        error(401, "unauthorized", "Войдите в кабинет менеджера.")
    if mutate:
        require_csrf(request, token)
    return actor


async def client(request: Request, mutate=False):
    if request.url.path.startswith("/api/widget/"):
        from .widget import widget_actor

        return await widget_actor(request, mutate)
    token = request.cookies.get(CLIENT_COOKIE, "")
    async with pool.connection() as conn:
        actor = await one(
            conn,
            "SELECT * FROM client_sessions WHERE token_hash=%s AND expires_at>now() AND auth_kind='cookie'",
            (digest(token),),
        )
    if not actor:
        error(401, "unauthorized", "Сессия чата завершилась. Обновите страницу.")
    if mutate:
        require_csrf(request, token)
    return actor


async def login(request, email, password):
    email = email.strip().lower()
    bucket = digest(email + ":" + (request.client.host if request.client else "local"))
    async with pool.connection() as conn:
        limit = await one(
            conn,
            """INSERT INTO login_limits(bucket,attempts) VALUES(%s,1)
            ON CONFLICT(bucket) DO UPDATE SET attempts=CASE WHEN login_limits.started_at<now()-interval '5 minutes' THEN 1 ELSE login_limits.attempts+1 END,
            started_at=CASE WHEN login_limits.started_at<now()-interval '5 minutes' THEN now() ELSE login_limits.started_at END RETURNING attempts""",
            (bucket,),
        )
        user = await one(conn, "SELECT * FROM staff_users WHERE email=%s AND enabled", (email,))
    if limit["attempts"] > 10:
        error(429, "rate_limit", "Слишком много попыток. Попробуйте через несколько минут.")
    valid = False
    if user:
        with contextlib.suppress(VerificationError, InvalidHashError):
            valid = await asyncio.to_thread(hasher.verify, user["password_hash"], password)
    if not valid:
        error(401, "invalid_login", "Не удалось войти. Проверьте почту и пароль.")
    token = secrets.token_urlsafe(32)
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE staff_sessions SET revoked=true WHERE token_hash=%s",
            (digest(request.cookies.get(STAFF_COOKIE, "")),),
        )
        await conn.execute(
            "INSERT INTO staff_sessions(id,token_hash,user_id,expires_at) VALUES(%s,%s,%s,now()+interval '12 hours')",
            (uuid4(), digest(token), user["id"]),
        )
        await conn.execute("DELETE FROM login_limits WHERE bucket=%s", (bucket,))
    return token, {k: user[k] for k in ("id", "email", "display_name", "role")}
