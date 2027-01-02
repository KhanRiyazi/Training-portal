"""Run:  pip install pytest  then  pytest -q   (uses a temporary database and a fake AI)."""
import os, tempfile

os.environ.update(DATABASE_URL="sqlite:///" + tempfile.mktemp(".db"), OPENROUTER_API_KEY="test", SHEET_URL="")
import httpx
from fastapi.testclient import TestClient

import main


def test_signup_chat_and_protection(monkeypatch):
    replies = [404, 200]  # first model rejects tools, the retry works

    async def fake(self, url, **kw):
        code = replies.pop(0)
        return httpx.Response(code, json={"choices": [{"message": {"content": "ok"}}]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake)
    monkeypatch.delenv("SIGNUP_CODE_STUDENT", raising=False)
    monkeypatch.delenv("SIGNUP_CODE_PRESIDENT", raising=False)
    c = TestClient(main.app)
    ask = {"messages": [{"role": "user", "content": "hi"}]}
    account = {"username": "learner1", "password": "long password 123", "role": "student"}
    assert c.get("/healthz").status_code == 200
    assert c.post("/api/chat", json=ask).status_code == 401
    assert c.post("/api/signup", json={**account, "username": "boss1", "role": "president"}).status_code == 403
    assert c.post("/api/signup", json=account).status_code == 200
    assert c.post("/api/chat", json=ask).json()["answer"] == "ok"
    assert c.get("/api/stats").status_code == 403
    assert c.post("/api/logout").status_code == 200
    assert c.get("/api/me").status_code == 401


def test_testimonials_need_review(monkeypatch):
    monkeypatch.setenv("SIGNUP_CODE_TEACHER", "t")
    monkeypatch.setenv("ADMIN_USERNAMES", "owner1")
    c = TestClient(main.app)
    base = {"password": "long password 123", "role": "teacher", "code": "t"}
    c.post("/api/signup", json={**base, "username": "teach1"})
    item = {"name": "A Teacher", "role": "Teacher", "text": "The lesson planner saved me time.", "consent": True}
    assert c.post("/api/testimonials", json=item).status_code == 200
    assert c.get("/api/testimonials").json() == []
    assert c.get("/api/review").status_code == 403
    c.post("/api/signup", json={**base, "username": "owner1"})
    first = c.get("/api/review").json()[0]["id"]
    assert c.post(f"/api/review/{first}").status_code == 200
    assert len(c.get("/api/testimonials").json()) == 1
