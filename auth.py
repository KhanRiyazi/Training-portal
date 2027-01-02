"""Individual accounts: salted password hashes, server-side sessions, login lockout."""
import hashlib, hmac, os, re, secrets, time
from collections import defaultdict

from fastapi import Cookie, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from db import engine, saved, sessions, testimonials, users

HOURS = 4
failures = defaultdict(list)
ROLES = ["student", "teacher", "principal", "professor", "chairman", "vc", "president"]
signups = defaultdict(list)


class Signup(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=12, max_length=200)
    role: str
    code: str = Field("", max_length=100)


def signup(body, request, response):
    name, now = body.username.strip().lower(), time.time()
    ip = request.client.host if request.client else "?"
    signups[ip] = [t for t in signups[ip] if now - t < 3600]
    if len(signups[ip]) >= 200:  # a whole class may share one address
        raise HTTPException(429, "Too many sign-up attempts. Try again later.")
    signups[ip].append(now)
    if not re.fullmatch(r"[a-z0-9_.-]{3,40}", name):
        raise HTTPException(400, "Username: use 3 to 40 letters, numbers, dot, dash or underscore.")
    if body.role not in ROLES:
        raise HTTPException(400, "Choose a role.")
    code = os.getenv("SIGNUP_CODE_" + body.role.upper(), "")
    if body.role != "student" and not code:
        raise HTTPException(403, "Sign-up for this role is closed. Ask your trainer.")
    if code and not hmac.compare_digest(body.code.encode(), code.encode()):
        raise HTTPException(403, "Wrong access code for this role.")
    create_user(name, body.role, body.password)
    return login(Login(username=name, password=body.password), request, response)


class Login(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=1, max_length=200)


def find(name):
    with engine.connect() as c:
        row = c.execute(select(users).where(users.c.username == name)).first()
    return dict(row._mapping) if row else None


def create_user(name, role, password):
    salt = secrets.token_hex(16)
    try:
        with engine.begin() as c:
            c.execute(users.insert().values(username=name, role=role, salt=salt, hash=hash_password(password, salt)))
    except IntegrityError:
        raise HTTPException(409, "This username is taken.")


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000).hex()


def login(body, request, response):
    name, now = body.username.strip().lower(), time.time()
    keys = [f"user:{name}", f"ip:{request.client.host if request.client else '?'}"]
    for key, limit in zip(keys, (5, 300)):
        failures[key] = [t for t in failures[key] if now - t < 900]
        if len(failures[key]) >= limit:
            raise HTTPException(429, "Too many wrong attempts. Try again in 15 minutes.")
    user = find(name)
    good = hash_password(body.password, user["salt"] if user else "00" * 16)  # same work for unknown names
    if not user or not hmac.compare_digest(good, user["hash"]):
        for key in keys:
            failures[key].append(now)
        raise HTTPException(401, "Wrong username or password.")
    failures.pop(keys[0], None)
    token = secrets.token_urlsafe(32)
    with engine.begin() as c:
        c.execute(delete(sessions).where(sessions.c.until < now))
        c.execute(sessions.insert().values(token=digest(token), username=name, until=now + HOURS * 3600))
    response.set_cookie("session", token, max_age=HOURS * 3600, httponly=True, samesite="strict",
                        secure=os.getenv("COOKIE_SECURE", "0") == "1")
    return {"username": name, "role": user["role"]}


def digest(token):  # only a hash of the session token is stored
    return hashlib.sha256(token.encode()).hexdigest()


def current_user(session: str = Cookie("")):
    with engine.connect() as c:
        row = c.execute(select(users.c.username, users.c.role).join(sessions, sessions.c.username == users.c.username)
                        .where(sessions.c.token == digest(session), sessions.c.until > time.time())).first()
    if not row:
        raise HTTPException(401, "Please sign in.")
    return {"username": row.username, "role": row.role}


def logout(response, session):
    with engine.begin() as c:
        c.execute(delete(sessions).where(sessions.c.token == digest(session)))
    response.delete_cookie("session")
    return {"ok": True}


def check_password(name, password):
    key = "user:" + name
    failures[key] = [t for t in failures[key] if time.time() - t < 900]
    if len(failures[key]) >= 5:
        raise HTTPException(429, "Too many wrong attempts. Try again in 15 minutes.")
    u = find(name)
    if not u or not hmac.compare_digest(hash_password(password, u["salt"]), u["hash"]):
        failures[key].append(time.time())
        raise HTTPException(403, "The current password is wrong.")


def change_password(name, old, new, response):
    check_password(name, old)
    salt = secrets.token_hex(16)
    with engine.begin() as c:
        c.execute(users.update().where(users.c.username == name).values(salt=salt, hash=hash_password(new, salt)))
        c.execute(delete(sessions).where(sessions.c.username == name))  # sign out every device
    response.delete_cookie("session")


def delete_account(name):
    with engine.begin() as c:
        for table in (sessions, saved, testimonials, users):
            c.execute(delete(table).where(table.c.username == name))
