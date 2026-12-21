import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import uuid4

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from database import get_conn

router = APIRouter(prefix="/api/v1", tags=["Accounts"])
bearer = HTTPBearer(auto_error=False)
Role = Literal["user", "admin"]
FIELDS = "id, username, role, preferred_location, created_at"
SECRET = os.environ["JWT_SECRET_KEY"]
TTL = max(60, int(os.getenv("JWT_EXPIRE_MINUTES", "60")) * 60)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    hashed = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return salt + "$" + hashed.hex()


def session(conn, user):
    key, refresh = str(uuid4()), secrets.token_urlsafe(48)
    conn.execute("""INSERT INTO sessions VALUES (%s,%s,%s,now()+interval '7 days')""",
                 (key, user["id"], digest(refresh)))
    now = datetime.now(timezone.utc)
    access = jwt.encode({"sub": str(user["id"]), "sid": key, "iat": now,
                         "exp": now + timedelta(seconds=TTL)}, SECRET, algorithm="HS256")
    return {"user": user, "role": user["role"], "access_token": access,
            "refresh_token": refresh, "expires_in": TTL, "token_type": "bearer"}


def current(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    try:
        if not credentials:
            raise ValueError()
        data = jwt.decode(credentials.credentials, SECRET, algorithms=["HS256"],
                          options={"require": ["exp", "sub", "sid"]})
        uid = int(data["sub"])
    except (jwt.PyJWTError, ValueError, TypeError):
        raise HTTPException(401, "Please sign in again.")
    with get_conn() as conn:
        user = conn.execute(f"""SELECT {FIELDS} FROM users WHERE id=%s AND deleted_at IS NULL
            AND EXISTS (SELECT 1 FROM sessions WHERE id=%s AND user_id=users.id
                        AND expires_at>now())""", (uid, data["sid"])).fetchone()
    if not user:
        raise HTTPException(401, "Session expired.")
    request.state.uid = uid
    return user


def admin(user=Depends(current)):
    if user["role"] != "admin":
        raise HTTPException(403, "Administrator access required.")
    return user


class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=6, max_length=128)


class Registration(Credentials):
    model_config = ConfigDict(extra="forbid")
    role: Role = "user"


class Login(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=128)


class Refresh(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=256)


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str | None = Field(default=None, min_length=3, max_length=100)
    preferred_location: str | None = Field(default=None, max_length=255)
    password: str | None = Field(default=None, min_length=6, max_length=128)


class RoleChange(BaseModel):
    role: Role


def create_user(conn, body):
    if len(body.username.strip()) < 3:
        raise HTTPException(400, "Username too short.")
    return conn.execute(f"""INSERT INTO users(username,password_hash,role)
        VALUES(%s,%s,%s) RETURNING {FIELDS}""",
        (body.username.strip(), password_hash(body.password), body.role)).fetchone()


@router.post("/auth/register", status_code=201)
def register(body: Registration, request: Request, credentials=Depends(bearer)):
    if body.role == "admin":
        admin(current(request, credentials))
    with get_conn() as conn:
        user = create_user(conn, body)
        return {"user": user} if body.role == "admin" else session(conn, user)


@router.post("/auth/login")
def login(body: Login):
    with get_conn() as conn:
        user = conn.execute(f"SELECT {FIELDS},password_hash FROM users WHERE username=%s AND deleted_at IS NULL",
                            (body.username.strip(),)).fetchone()
        stored = user.pop("password_hash") if user else "dummy$invalid"
        valid = hmac.compare_digest(password_hash(body.password, stored.split("$")[0]), stored)
        if not user or not valid:
            raise HTTPException(401, "Incorrect username or password.")
        return session(conn, user)


def consume(conn, body):
    row = conn.execute("""DELETE FROM sessions WHERE refresh_digest=%s AND expires_at>now()
                          RETURNING user_id""", (digest(body.refresh_token),)).fetchone()
    if not row:
        raise HTTPException(401, "Invalid refresh token.")
    return row["user_id"]


@router.post("/auth/refresh")
def refresh(body: Refresh):
    with get_conn() as conn:
        uid = consume(conn, body)
        user = conn.execute(f"SELECT {FIELDS} FROM users WHERE id=%s AND deleted_at IS NULL", (uid,)).fetchone()
        if not user:
            raise HTTPException(401, "Session expired.")
        return session(conn, user)


@router.post("/auth/logout", status_code=204)
def logout(body: Refresh):
    with get_conn() as conn:
        consume(conn, body)


@router.get("/auth/me")
def me(user=Depends(current)):
    return {"user": user}


@router.get("/users")
def users(page: int = Query(1, ge=1), limit: int = Query(20, ge=1, le=100),
          role: Role | None = None, user=Depends(admin)):
    with get_conn() as conn:
        rows = conn.execute(f"""SELECT {FIELDS} FROM users WHERE deleted_at IS NULL
            AND (%s::text IS NULL OR role=%s) ORDER BY id LIMIT %s OFFSET %s""",
            (role, role, limit, (page-1)*limit)).fetchall()
        return {"page": page, "items": rows}


@router.post("/users", status_code=201)
def add_user(body: Registration, user=Depends(admin)):
    with get_conn() as conn:
        return create_user(conn, body)


def owned(conn, uid, user):
    if user["id"] != uid and user["role"] != "admin":
        raise HTTPException(403, "Private profile.")
    found = conn.execute(f"SELECT {FIELDS} FROM users WHERE id=%s AND deleted_at IS NULL", (uid,)).fetchone()
    if not found:
        raise HTTPException(404, "Account not found.")
    return found


@router.get("/users/{uid}")
def profile(uid: int, user=Depends(current)):
    with get_conn() as conn:
        return owned(conn, uid, user)


@router.put("/users/{uid}")
def edit(uid: int, body: Profile, user=Depends(current)):
    with get_conn() as conn:
        owned(conn, uid, user)
        values = body.model_dump(exclude_none=True)
        if not values:
            raise HTTPException(400, "No changes supplied.")
        if "username" in values:
            values["username"] = values["username"].strip()
            if len(values["username"]) < 3:
                raise HTTPException(400, "Username too short.")
        if "password" in values:
            values["password_hash"] = password_hash(values.pop("password"))
            conn.execute("DELETE FROM sessions WHERE user_id=%s", (uid,))
        assignments = ", ".join(f"{key}=%s" for key in values)
        return conn.execute(f"UPDATE users SET {assignments} WHERE id=%s RETURNING {FIELDS}",
                            (*values.values(), uid)).fetchone()


def protect_last(conn, uid, user):
    conn.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
    target = owned(conn, uid, user)
    if target["role"] == "admin" and not conn.execute(
        "SELECT 1 FROM users WHERE role='admin' AND deleted_at IS NULL AND id<>%s", (uid,)
    ).fetchone():
        raise HTTPException(409, "Keep at least one active administrator.")


@router.delete("/users/{uid}", status_code=204)
def remove(uid: int, user=Depends(current)):
    with get_conn() as conn:
        protect_last(conn, uid, user)
        conn.execute("UPDATE users SET deleted_at=now() WHERE id=%s", (uid,))
        conn.execute("DELETE FROM sessions WHERE user_id=%s", (uid,))


@router.put("/users/{uid}/role")
def change_role(uid: int, body: RoleChange, user=Depends(admin)):
    with get_conn() as conn:
        if body.role == "user":
            protect_last(conn, uid, user)
        else:
            owned(conn, uid, user)
        conn.execute("DELETE FROM sessions WHERE user_id=%s", (uid,))
        return conn.execute(f"UPDATE users SET role=%s WHERE id=%s RETURNING {FIELDS}",
                            (body.role, uid)).fetchone()


if __name__ == "__main__":
    from getpass import getpass
    from database import pool
    pool.open()
    with get_conn() as conn:
        conn.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
        if conn.execute("SELECT 1 FROM users WHERE role='admin' AND deleted_at IS NULL").fetchone():
            raise SystemExit("An administrator already exists.")
        create_user(conn, Registration(username=input("Username: "), password=getpass("Password: "), role="admin"))
