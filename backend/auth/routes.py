from hashlib import sha256
import secrets
from time import time

from backend.core.http import ApiError, Response
from backend.core.values import fields, login_name, password

from .accounts import hash_password, serialize_user, verify_password


SESSION_SECONDS = 12 * 60 * 60


def token_digest(token):
    return sha256(token.encode("ascii")).hexdigest()


def authenticate(db, token):
    if token is None:
        return None
    return db.execute("""
        SELECT a.* FROM sessions AS s
        JOIN accounts AS a ON a.id = s.account_id
        WHERE s.token_hash = ? AND s.expires_at > ? AND a.active = 1
    """, (token_digest(token), int(time()))).fetchone()


def new_session(request, user):
    token = secrets.token_urlsafe(32)
    now = int(time())
    request.db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
    request.db.execute(
        "INSERT INTO sessions (token_hash, account_id, expires_at) VALUES (?, ?, ?)",
        (token_digest(token), user["id"], now + SESSION_SECONDS),
    )
    cookie = request.session_header(token, max_age=SESSION_SECONDS)
    return Response({"user": serialize_user(user)}, headers=[cookie])


def invalid_credentials():
    return ApiError(401, "INVALID_CREDENTIALS", "账号或密码无效")


def login(request):
    fields(request.body, required=("login", "password"))
    name = login_name(request.body["login"])
    try:
        secret = password(request.body["password"], "password")
    except ApiError as error:
        raise invalid_credentials() from error
    user = request.db.execute("SELECT * FROM accounts WHERE login = ?", (name,)).fetchone()
    valid = verify_password(secret, user["password_hash"] if user else None)
    if not valid or user is None or not user["active"]:
        raise invalid_credentials()

    token = request.session_token
    if token:
        request.db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_digest(token),))
    return new_session(request, user)


def me(request):
    return {"user": serialize_user(request.user)}


def change_password(request):
    fields(request.body, required=("current_password", "new_password"))
    current = password(request.body["current_password"], "current_password")
    new = password(request.body["new_password"], "new_password")
    if not verify_password(current, request.user["password_hash"]):
        raise invalid_credentials()
    if new == current:
        raise ApiError(400, "VALIDATION_ERROR", "新密码须与当前密码不同",
                       {"field": "new_password"})
    user = dict(request.user)
    request.db.execute(
        "UPDATE accounts SET password_hash = ?, must_change_password = 0 WHERE id = ?",
        (hash_password(new), user["id"]),
    )
    request.db.execute("DELETE FROM sessions WHERE account_id = ?", (user["id"],))
    user["must_change_password"] = False
    return new_session(request, user)


def logout(request):
    fields(request.body)
    token = request.session_token
    if token:
        request.db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_digest(token),))
    return Response(status=204, headers=[request.session_header(max_age=0)])


def register(router):
    router.add("POST", "/auth/login", login, public=True)
    router.add("GET", "/auth/me", me, allow_temporary=True)
    router.add("POST", "/auth/change-password", change_password, allow_temporary=True)
    router.add("POST", "/auth/logout", logout, public=True)
