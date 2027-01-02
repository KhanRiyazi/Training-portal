"""Storage. Set DATABASE_URL (free hosted Postgres) so accounts survive restarts; otherwise a local SQLite file."""
import json, os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import Column, Float, Integer, MetaData, String, Table, UniqueConstraint, create_engine, func, select

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")
url = os.getenv("DATABASE_URL", "").strip() or f"sqlite:///{BASE / 'portal.db'}"
for prefix in ("postgres://", "postgresql://"):
    if url.startswith(prefix):
        url = "postgresql+psycopg://" + url[len(prefix):]
if url.startswith("mysql://"):
    url = "mysql+pymysql://" + url[len("mysql://"):]
engine = create_engine(url, pool_pre_ping=True)
meta = MetaData()
users = Table("users", meta, Column("username", String(40), primary_key=True), Column("role", String(20)),
              Column("salt", String(64)), Column("hash", String(128)))
sessions = Table("sessions", meta, Column("token", String(64), primary_key=True),
                 Column("username", String(40)), Column("until", Float))
saved = Table("saved", meta, Column("id", Integer, primary_key=True), Column("username", String(40)),
              Column("title", String(200)), Column("url", String(500)), UniqueConstraint("username", "url"))
testimonials = Table("testimonials", meta, Column("id", Integer, primary_key=True), Column("username", String(40)),
                     Column("name", String(60)), Column("role", String(60)), Column("text", String(600)),
                     Column("approved", Integer, default=0))
meta.create_all(engine)

# one-time import of accounts made with the old users.json file
old = BASE / "users.json"
if old.exists():
    with engine.begin() as c:
        if not c.scalar(select(func.count()).select_from(users)):
            for name, u in json.loads(old.read_text(encoding="utf-8")).items():
                c.execute(users.insert().values(username=name[:40], role=u["role"], salt=u["salt"], hash=u["hash"]))
