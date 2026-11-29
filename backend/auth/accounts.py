import hashlib
import hmac
import secrets

from backend.core.http import ApiError
from backend.core.values import label, login_name, new_id, password, utc_now


def password_digest(secret, salt):
    return hashlib.scrypt(secret.encode("utf-8"), salt=salt, n=2**15, r=8, p=3,
                          maxmem=64 * 1024**2, dklen=32)


def hash_password(secret):
    salt = secrets.token_bytes(16)
    return f"scrypt${salt.hex()}${password_digest(secret, salt).hex()}"


def verify_password(secret, encoded):
    # Use the same derivation cost for missing accounts.
    if encoded is None:
        encoded = "scrypt$" + "0" * 32 + "$" + "0" * 64
    algorithm, salt, digest = encoded.split("$")
    if algorithm != "scrypt":
        raise ValueError("Unsupported password hash")
    return hmac.compare_digest(password_digest(secret, bytes.fromhex(salt)), bytes.fromhex(digest))


def serialize_user(row):
    return {
        "id": row["id"],
        "role": row["role"],
        "login": row["login"],
        "display_name": row["display_name"],
        "active": bool(row["active"]),
        "must_change_password": bool(row["must_change_password"]),
        "created_at": row["created_at"],
    }


def create_account(db, *, role, login, display_name, secret, temporary):
    if db.execute("SELECT 1 FROM accounts WHERE login = ?", (login,)).fetchone():
        raise ApiError(409, "DUPLICATE_LOGIN", "该登录名已存在")
    account_id = new_id()
    created_at = utc_now()
    db.execute("""
        INSERT INTO accounts
            (id, role, login, display_name, password_hash, must_change_password, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (account_id, role, login, display_name, hash_password(secret), temporary, created_at))
    return {
        "id": account_id, "role": role, "login": login, "display_name": display_name,
        "active": True, "must_change_password": temporary, "created_at": created_at,
    }


def create_temporary_account(db, body, role):
    secret = secrets.token_urlsafe(18)
    user = create_account(
        db, role=role, login=login_name(body["login"]),
        display_name=label(body["display_name"], "display_name"), secret=secret, temporary=True,
    )
    return user, secret


def initialize_admin(database, login, name, secret):
    login = login_name(login)
    name = label(name, "display_name")
    secret = password(secret, "password")
    with database.transaction(write=True) as db:
        if db.execute("SELECT 1 FROM accounts WHERE role = 'admin'").fetchone():
            raise ApiError(409, "CONFLICT", "管理员已初始化")
        return create_account(
            db, role="admin", login=login, display_name=name, secret=secret, temporary=False,
        )


def student_count(db, teacher_id):
    return db.execute(
        "SELECT COUNT(*) FROM class_students WHERE created_by = ?", (teacher_id,),
    ).fetchone()[0]


def quota_exceeded(quota, limit, used):
    return ApiError(409, "QUOTA_EXCEEDED", "已达到额度上限",
                    {"quota": quota, "limit": limit, "used": used})


def quota_below_usage(quota, limit, used):
    return ApiError(409, "QUOTA_BELOW_USAGE", "额度不得小于现有用量",
                    {"quota": quota, "limit": limit, "used": used})
