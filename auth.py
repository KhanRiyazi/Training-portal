"""Individual accounts: salted password hashes, server-side sessions, login lockout."""
import hashlib, hmac, json, os, re, secrets, threading, time
from collections import defaultdict
from pathlib import Path

from fastapi import Cookie, HTTPException
from pydantic import BaseModel, Field

USERS = Path(__file__).with_name("users.json")
HOURS = 4
sessions, failures = {}, defaultdict(list)
ROLES = ["student", "teacher", "principal", "professor", "chairman", "vc", "president"]
signups, write_lock = defaultdict(list), threading.Lock()


class Signup(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=12, max_length=200)
    role: str
    code: str = Field("", max_length=100)


def signup(body, request, response):
    name, now = body.username.strip().lower(), time.time()
    ip = request.client.host if request.client else "?"
    signups[ip] = [t for t in signups[ip] if now - t < 3600]
    if len(signups[ip]) >= 40:  # a whole class may share one address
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
    with write_lock:
        users = load()
        if name in users:
            raise HTTPException(409, "This username is taken.")
        salt = secrets.token_hex(16)
        users[name] = {"role": body.role, "salt": salt, "hash": hash_password(body.password, salt)}
        temp = USERS.with_suffix(".tmp")
        temp.write_text(json.dumps(users, indent=1), encoding="utf-8")
        temp.replace(USERS)
    return login(Login(username=name, password=body.password), request, response)


class Login(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=1, max_length=200)


def load():
    try:
        return json.loads(USERS.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def hash_password(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000).hex()


def login(body, request, response):
    name, now = body.username.strip().lower(), time.time()
    keys = [f"user:{name}", f"ip:{request.client.host if request.client else '?'}"]
    for key, limit in zip(keys, (5, 30)):
        failures[key] = [t for t in failures[key] if now - t < 900]
        if len(failures[key]) >= limit:
            raise HTTPException(429, "Too many wrong attempts. Try again in 15 minutes.")
    user = load().get(name)
    good = hash_password(body.password, user["salt"] if user else "00" * 16)  # same work for unknown names
    if not user or not hmac.compare_digest(good, user["hash"]):
        for key in keys:
            failures[key].append(now)
        raise HTTPException(401, "Wrong username or password.")
    failures.pop(keys[0], None)
    token = secrets.token_urlsafe(32)
    sessions[token] = {"username": name, "role": user["role"], "until": now + HOURS * 3600}
    response.set_cookie("session", token, max_age=HOURS * 3600, httponly=True, samesite="strict",
                        secure=os.getenv("COOKIE_SECURE", "0") == "1")
    return {"username": name, "role": user["role"]}


def current_user(session: str = Cookie("")):
    data = sessions.get(session)
    account = load().get(data["username"]) if data else None
    if not account or data["until"] < time.time():  # deleted users lose access at once
        sessions.pop(session, None)
        raise HTTPException(401, "Please sign in.")
    return {"username": data["username"], "role": account["role"]}


def logout(response, session):
    sessions.pop(session, None)
    response.delete_cookie("session")
    return {"ok": True}
