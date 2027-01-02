"""Visitor analytics. No IP addresses are stored. A visitor is a random cookie ID, saved only as a hash."""
import hashlib, os, re, secrets, time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, BackgroundTasks, Cookie, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import Column, DateTime, Float, Integer, String, Table, delete, distinct, func, select

from db import engine, meta

visits = Table("visits", meta, Column("id", Integer, primary_key=True), Column("time", DateTime, index=True),
               Column("visitor", String(64), index=True), Column("page", String(20)), Column("is_visit", Integer),
               Column("browser", String(20)), Column("os", String(20)), Column("device", String(10)))
shares = Table("visitor_shares", meta, Column("id", Integer, primary_key=True), Column("time", DateTime),
               Column("name", String(60)), Column("contact", String(100)), Column("latitude", Float), Column("longitude", Float))
meta.create_all(engine)  # creates only the missing tables

router = APIRouter()        # public
admin_router = APIRouter()  # main.py adds the administrator check
IST = timedelta(hours=5, minutes=30)
hits = defaultdict(deque)


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def limit(key, per_minute):
    q = hits[key]
    while q and time.time() - q[0] > 60:
        q.popleft()
    if len(q) >= per_minute:
        raise HTTPException(429, "Too many requests.")
    q.append(time.time())


def describe(ua: str):
    first = lambda rules: next((name for pattern, name in rules if re.search(pattern, ua)), "Other")
    browser = first([(r"Edg", "Edge"), (r"OPR|Opera", "Opera"), (r"SamsungBrowser", "Samsung"),
                     (r"Firefox|FxiOS", "Firefox"), (r"Chrome|CriOS", "Chrome"), (r"Safari", "Safari")])
    system = first([(r"Windows", "Windows"), (r"Android", "Android"), (r"iPhone|iPad", "iOS"),
                    (r"Mac OS", "macOS"), (r"CrOS", "ChromeOS"), (r"Linux", "Linux")])
    if re.search(r"iPad|Tablet", ua) or ("Android" in ua and "Mobile" not in ua):
        device = "Tablet"
    else:
        device = "Mobile" if re.search(r"Mobi|iPhone", ua) else "Desktop"
    return browser, system, device


class Visit(BaseModel):
    page: Literal["home", "library", "evidence", "voices", "pathway", "chatbot"]


class Share(BaseModel):
    name: str = Field("", max_length=60)
    contact: str = Field("", max_length=100)
    latitude: float | None = Field(None, ge=-90, le=90)
    longitude: float | None = Field(None, ge=-180, le=180)
    consent: Literal[True]


def to_sheet(row: dict):  # a copy for your Google Sheet; the database stays the main record
    try:
        httpx.post(os.getenv("SHEET_URL"), json={**row, "type": "visit", "secret": os.getenv("SHEET_SECRET")},
                   follow_redirects=True, timeout=20)
    except httpx.HTTPError:
        pass


@router.post("/api/visit", status_code=204)
def record(v: Visit, request: Request, response: Response, background: BackgroundTasks, vid: str = Cookie("")):
    ua = request.headers.get("user-agent", "")
    if re.search(r"bot|crawl|spider|preview", ua, re.I):
        return
    limit("all", 600)
    if not re.fullmatch(r"[A-Za-z0-9_-]{22}", vid):
        vid = secrets.token_urlsafe(16)
        response.set_cookie("vid", vid, max_age=365 * 86400, httponly=True, samesite="lax",
                            secure=os.getenv("COOKIE_SECURE", "0") == "1")
    limit(vid, 30)
    browser, system, device = describe(ua)
    with engine.begin() as c:
        c.execute(visits.insert().values(time=utc_now(), visitor=hashlib.sha256(vid.encode()).hexdigest(),
                  page=v.page, is_visit=int(v.page == "home"), browser=browser, os=system, device=device))
    if os.getenv("SHEET_VISITS") == "1" and os.getenv("SHEET_URL") and os.getenv("SHEET_SECRET"):
        background.add_task(to_sheet, {"time": (utc_now() + IST).strftime("%Y-%m-%d %H:%M:%S"),
                            "visitor": hashlib.sha256(vid.encode()).hexdigest()[:12], "page": v.page,
                            "browser": browser, "os": system, "device": device})


@router.post("/api/share")
def share(s: Share):
    limit("share", 20)
    if not (s.contact.strip() or s.latitude is not None):
        raise HTTPException(400, "Add a contact or your location first.")
    rounded = lambda x: None if x is None else round(x, 2)  # about 1 km, not your exact spot
    with engine.begin() as c:
        c.execute(shares.insert().values(time=utc_now(), name=s.name.strip(), contact=s.contact.strip(),
                  latitude=rounded(s.latitude), longitude=rounded(s.longitude)))
    return {"ok": True}


@router.get("/analytics")
def dashboard():  # the page is empty until the administrator API answers
    return FileResponse(Path(__file__).parent / "static" / "analytics.html")


@admin_router.get("/api/analytics")
def analytics():
    today = (utc_now() + IST).replace(hour=0, minute=0, second=0, microsecond=0) - IST
    people = func.count(distinct(visits.c.visitor))
    only = visits.c.is_visit == 1
    when = lambda t: (t + IST).strftime("%d %b %Y, %H:%M")
    with engine.connect() as c:
        def group(column, *where):
            q = select(column, func.count()).where(*where).group_by(column).order_by(func.count().desc())
            return [[name, n] for name, n in c.execute(q)]
        return {
            "total": c.scalar(select(func.count()).select_from(visits).where(only)),
            "unique": c.scalar(select(people)),
            "today_visits": c.scalar(select(func.count()).select_from(visits).where(only, visits.c.time >= today)),
            "today_unique": c.scalar(select(people).where(visits.c.time >= today)),
            "pages": group(visits.c.page), "browsers": group(visits.c.browser, only),
            "systems": group(visits.c.os, only), "devices": group(visits.c.device, only),
            "recent": [[when(r.time), r.page, r.browser, r.os, r.device]
                       for r in c.execute(select(visits).order_by(visits.c.id.desc()).limit(30))],
            "shares": [[r.id, when(r.time), r.name, r.contact,
                        "" if r.latitude is None else f"{r.latitude}, {r.longitude}"]
                       for r in c.execute(select(shares).order_by(shares.c.id.desc()).limit(50))]}


@admin_router.delete("/api/analytics/share/{item}")
def remove_share(item: int):
    with engine.begin() as c:
        c.execute(delete(shares).where(shares.c.id == item))
    return {"ok": True}
