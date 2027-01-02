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


def test_visitor_analytics(monkeypatch):
    monkeypatch.setenv("SIGNUP_CODE_TEACHER", "t")
    monkeypatch.setenv("ADMIN_USERNAMES", "boss2")
    phone = {"user-agent": "Mozilla/5.0 (Linux; Android 14) Chrome/130 Mobile Safari/537.36"}
    a, b = TestClient(main.app, headers=phone), TestClient(main.app, headers=phone)
    for client in (a, a, b):
        assert client.post("/api/visit", json={"page": "home"}).status_code == 204
    a.post("/api/visit", json={"page": "pathway"})
    assert a.get("/api/analytics").status_code == 401
    account = {"password": "long password 123", "role": "teacher", "code": "t"}
    a.post("/api/signup", json={**account, "username": "plain2"})
    assert a.get("/api/analytics").status_code == 403
    a.post("/api/signup", json={**account, "username": "boss2"})
    d = a.get("/api/analytics").json()
    assert (d["total"], d["unique"], d["today_unique"]) == (3, 2, 2)
    assert d["devices"] == [["Mobile", 3]] and d["browsers"] == [["Chrome", 3]]
    assert a.post("/api/share", json={"contact": "a@b.co", "consent": False}).status_code == 422
    assert a.post("/api/share", json={"latitude": 26.84671, "longitude": 80.94621, "consent": True}).status_code == 200
    assert a.get("/api/analytics").json()["shares"][0][4] == "26.85, 80.95"


def test_visit_copy_to_sheet(monkeypatch):
    import analytics

    sent = []
    monkeypatch.setenv("SHEET_VISITS", "1")
    monkeypatch.setenv("SHEET_URL", "https://example.invalid")
    monkeypatch.setenv("SHEET_SECRET", "s")
    monkeypatch.setattr(analytics.httpx, "post", lambda url, **kw: sent.append(kw["json"]))
    assert TestClient(main.app).post("/api/visit", json={"page": "home"}).status_code == 204
    assert sent[0]["type"] == "visit" and len(sent[0]["visitor"]) == 12
