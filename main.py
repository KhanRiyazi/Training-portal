"""IT to Agentic AI tutor: FastAPI backend, OpenRouter model, small tool-using agent."""
import ast, json, operator, os, time
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal

import httpx
from dotenv import load_dotenv
from fastapi import BackgroundTasks, Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

import analytics
import auth
import sheetlog
from db import engine, saved, testimonials
from resources import RESOURCES

BASE = Path(__file__).parent
load_dotenv(BASE / ".env")
app = FastAPI(title="IT to Agentic AI Tutor", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.middleware("http")
async def secure_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update({"X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
                             "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
    return response

COURSE = {
    "1. IT basics": "hardware, operating systems, files, networks, the internet, safety",
    "2. Programming": "Python, Git, problem solving",
    "3. Web and APIs": "HTML, CSS, JavaScript, HTTP, FastAPI",
    "4. Data": "SQL, spreadsheets, statistics, pandas",
    "5. Machine learning": "training, testing, metrics, scikit-learn",
    "6. Generative AI": "LLMs, tokens, prompting, embeddings, RAG",
    "7. Agentic AI": "tool calling, agent loop, memory, MCP, guardrails, evaluation",
}
# role: label, how to teach, three starter tasks
ROLES = {
  "student": ("School student", "The learner is a child at school. Use very easy words, fun examples and short lessons. Keep everything age-appropriate and never ask for personal details.",
              ["Explain how the internet works", "Help me build my first Python game", "How do I use AI safely for homework?"]),
  "teacher": ("Teacher", "Focus on lesson plans, classroom activities, assessment, and checking AI answers.",
              ["Plan a 40-minute lesson on AI", "Make a rubric for a student AI project", "How do I handle AI use in assignments?"]),
  "principal": ("Principal", "Focus on school policy, teacher training, child safety, privacy and budget. Code is not needed unless asked.",
              ["Draft a school AI use policy", "Plan AI training for my teachers", "What should I check before buying an AI tool?"]),
  "professor": ("University professor", "Go deeper: methods, evaluation, research ethics and limits. Never invent citations.",
              ["Design a course module on agentic AI", "How do I evaluate a RAG system?", "Set an AI-aware assessment"]),
  "chairman": ("Chairman", "Focus on governance, strategy, risk and oversight questions. Be brief and skip code.",
              ["What should our board ask about AI?", "List our main AI risks", "Give me a one-year AI roadmap"]),
  "vc": ("Vice Chancellor", "Focus on university strategy, academic integrity, research, staff skills and governance. Skip code.",
              ["Draft a university AI strategy outline", "Plan AI literacy for all staff", "Set guardrails for AI in research"]),
  "president": ("President", "The learner leads an institution. Give short briefings with decisions, trade-offs, risks and next steps. Skip code.",
              ["Brief me on agentic AI in 5 minutes", "What decisions must I make this year?", "How do we measure AI success?"]),
}

SYSTEM = """You are khanriyazi, a patient IT and AI trainer. Use simple English and do not skip basics.
For a technical lesson use: Concept, Code (if useful), Expected output, Exercise, 3 quiz questions, Mini project.
For a leadership learner use: Key idea, Real example, Risks, Decision exercise, 3 quiz questions.
Do not show quiz answers until the learner replies; then check the answers.
Use the calculator tool for arithmetic. Use the course_map tool for questions about the learning path.
Say when you are unsure. Your knowledge can be out of date.
For articles, books and theses: guide, question and give feedback; do not write whole work for submission.
Never invent references, quotes or data. Do not help disguise copied text."""

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.Mod: operator.mod, ast.USub: operator.neg}


def calculator(expression: str) -> str:
    def walk(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return n.value
        if isinstance(n, ast.BinOp):
            return OPS[type(n.op)](walk(n.left), walk(n.right))
        if isinstance(n, ast.UnaryOp):
            return OPS[type(n.op)](walk(n.operand))
        raise ValueError("unsupported")
    return str(walk(ast.parse(expression[:100], mode="eval").body))


def tool(name, description, props):
    return {"type": "function", "function": {"name": name, "description": description,
            "parameters": {"type": "object", "properties": props, "required": list(props)}}}


TOOLS = [tool("calculator", "Do arithmetic with + - * / %", {"expression": {"type": "string"}}),
         tool("course_map", "Get the course levels and topics", {})]


def run_tool(name: str, args: str) -> str:
    try:
        data = json.loads(args or "{}")
        if name == "calculator":
            return calculator(data["expression"])
        if name == "course_map":
            return json.dumps(COURSE)
        return "Unknown tool"
    except Exception as e:  # send the problem back so the model can recover
        return f"Tool error: {type(e).__name__}"


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class Chat(BaseModel):
    role: Literal[tuple(ROLES)] = "student"
    stage: Literal["", "Foundational (ages 3-8)", "Preparatory (ages 8-11)", "Middle (ages 11-14)", "Secondary (ages 14-18)"] = ""
    language: Literal["English", "Hindi", "Urdu"] = "English"
    messages: list[Message] = Field(min_length=1, max_length=12)
    save: bool = False  # the learner must tick the box


hits = defaultdict(deque)
asked = defaultdict(int)  # answered questions per role, reset on restart
try:
    PER_MINUTE = int(os.getenv("PER_MINUTE", "40"))
except ValueError:  # a typing mistake in .env must not break the chat
    PER_MINUTE = 40
ERRORS = {401: "The API key was rejected. Create a new key and put it in .env.",
          402: "OpenRouter needs credits for this model.",
          429: "OpenRouter limit reached. Wait and try again."}


@app.get("/")
def home():
    return FileResponse(BASE / "static" / "index.html")


def load_updates():
    try:
        return json.loads((BASE / "updates.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"checked": "unknown", "items": []}


@app.get("/healthz")
def health():
    return {"ok": True}


@app.get("/api/updates")
def updates():
    return load_updates()


@app.post("/api/login")
def login(body: auth.Login, request: Request, response: Response):
    return auth.login(body, request, response)


@app.post("/api/signup")
def signup(body: auth.Signup, request: Request, response: Response):
    return auth.signup(body, request, response)


@app.post("/api/logout")
def logout(response: Response, session: str = Cookie("")):
    return auth.logout(response, session)


@app.get("/api/me")
def me(user: dict = Depends(auth.current_user)):
    return user


@app.get("/api/stats")
def stats(user: dict = Depends(auth.current_user)):
    if user["role"] != "president":
        raise HTTPException(403, "Only the President account can see this.")
    return {"total": sum(asked.values()), "roles": dict(asked), "updates": len(load_updates()["items"])}


class Link(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    url: str = Field(max_length=500, pattern=r"^https://\S+$")


class Password(BaseModel):
    old: str = Field(max_length=200)
    new: str = Field(min_length=12, max_length=200)


class Confirm(BaseModel):
    password: str = Field(max_length=200)


@app.get("/api/resources")
def resources(user: dict = Depends(auth.current_user)):
    return RESOURCES[user["role"]]


@app.get("/api/saved")
def my_library(user: dict = Depends(auth.current_user)):
    with engine.connect() as c:
        rows = c.execute(select(saved.c.id, saved.c.title, saved.c.url)
                         .where(saved.c.username == user["username"]).order_by(saved.c.id.desc()).limit(100))
        return [dict(r._mapping) for r in rows]


@app.post("/api/saved")
def save_link(link: Link, user: dict = Depends(auth.current_user)):
    if len(my_library(user)) >= 100:
        raise HTTPException(400, "Your library is full. Remove a link first.")
    try:
        with engine.begin() as c:
            c.execute(saved.insert().values(username=user["username"], title=link.title, url=link.url))
    except IntegrityError:
        pass  # already saved
    return {"ok": True}


@app.delete("/api/saved/{item}")
def remove_link(item: int, user: dict = Depends(auth.current_user)):
    with engine.begin() as c:
        c.execute(delete(saved).where(saved.c.id == item, saved.c.username == user["username"]))
    return {"ok": True}


@app.post("/api/password")
def password(body: Password, response: Response, user: dict = Depends(auth.current_user)):
    auth.change_password(user["username"], body.old, body.new, response)
    return {"ok": True}


@app.post("/api/delete-account")
def delete_account(body: Confirm, response: Response, user: dict = Depends(auth.current_user)):
    auth.check_password(user["username"], body.password)
    auth.delete_account(user["username"])
    response.delete_cookie("session")
    return {"ok": True}


@app.get("/api/config")
def config(user: dict = Depends(auth.current_user)):
    return {"save_enabled": sheetlog.enabled(user["role"])}


class Testimonial(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    role: str = Field(min_length=2, max_length=60)
    text: str = Field(min_length=20, max_length=600)
    consent: Literal[True]


def is_admin(user: dict) -> bool:  # ADMIN_USERNAMES=yourusername
    return user["username"] in [n.strip().lower() for n in os.getenv("ADMIN_USERNAMES", "").split(",") if n.strip()]


def admin(user: dict = Depends(auth.current_user)):
    if not is_admin(user):
        raise HTTPException(403, "Only the site owner can do this.")


def read_testimonials(approved: int):
    with engine.connect() as c:
        rows = c.execute(select(testimonials.c.id, testimonials.c.name, testimonials.c.role, testimonials.c.text)
                         .where(testimonials.c.approved == approved).order_by(testimonials.c.id.desc()).limit(30))
        return [dict(r._mapping) for r in rows]


@app.get("/api/testimonials")
def public_testimonials():
    return read_testimonials(1)


@app.post("/api/testimonials")
def add_testimonial(t: Testimonial, user: dict = Depends(auth.current_user)):
    if user["role"] == "student":
        raise HTTPException(403, "Students: please give your feedback to your teacher.")
    with engine.begin() as c:
        c.execute(delete(testimonials).where(testimonials.c.username == user["username"]))  # one per person
        c.execute(testimonials.insert().values(username=user["username"], name=t.name, role=t.role, text=t.text, approved=0))
    return {"ok": True}


@app.get("/api/review", dependencies=[Depends(admin)])
def pending():
    return read_testimonials(0)


@app.post("/api/review/{item}", dependencies=[Depends(admin)])
def approve(item: int):
    with engine.begin() as c:
        c.execute(testimonials.update().where(testimonials.c.id == item).values(approved=1))
    return {"ok": True}


@app.delete("/api/review/{item}", dependencies=[Depends(admin)])
def reject(item: int):
    with engine.begin() as c:
        c.execute(delete(testimonials).where(testimonials.c.id == item))
    return {"ok": True}


@app.get("/api/course")
def course():
    return COURSE


@app.get("/api/roles")
def roles():
    return {k: {"label": v[0], "tasks": v[2]} for k, v in ROLES.items()}


@app.post("/api/chat")
async def chat(body: Chat, background: BackgroundTasks, user: dict = Depends(auth.current_user)):
    body.role = user["role"]  # the server decides the role, never the browser
    recent = hits[user["username"]]
    while recent and time.time() - recent[0] > 60:
        recent.popleft()
    if len(recent) >= PER_MINUTE:  # a class often shares one address
        raise HTTPException(429, "Please wait a minute before asking again.")
    recent.append(time.time())
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise HTTPException(500, "OPENROUTER_API_KEY is missing in .env")
    messages = [{"role": "system", "content": SYSTEM + "\nAudience: " + ROLES[body.role][1]
                 + (f"\nSchool stage in focus: {body.stage}. Match activities to this stage." if body.stage else "")
                 + "\nUse competency-based, activity-based learning and give formative feedback."
                 + f"\nReply in {body.language}. Keep code in English."
                 + "\nFor policy news use only these dated official updates, give the source link, "
                 + "and say when something is not listed: " + json.dumps(load_updates(), ensure_ascii=False)}] + [m.model_dump() for m in body.messages]
    steps = []
    async with httpx.AsyncClient(timeout=90) as client:
        use_tools = True
        for step in range(4):  # the agent loop: think, use a tool, read the result, answer
            try:
                r = await client.post("https://openrouter.ai/api/v1/chat/completions",
                                      headers={"Authorization": f"Bearer {key}",
                                               "HTTP-Referer": os.getenv("SITE_URL", "http://127.0.0.1:8000"),
                                               "X-Title": os.getenv("SITE_NAME", "Academy AI Trainer")},
                                      json={"model": os.getenv("MODEL", "openrouter/free"), "messages": messages,
                                            # last step: no tools, so the model has to answer
                                            **({"tools": TOOLS} if use_tools and step < 3 else {})})
                if r.status_code in (400, 404) and use_tools:  # some free models reject tools: ask again without
                    use_tools = False
                    continue
                r.raise_for_status()
                reply = r.json()["choices"][0]["message"]
            except httpx.HTTPStatusError as e:
                code = e.response.status_code
                raise HTTPException(502, ERRORS.get(code, f"OpenRouter error {code}. Try again."))
            except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
                raise HTTPException(502, "The AI service did not answer. Try again.")
            if not isinstance(reply, dict):
                raise HTTPException(502, "Unexpected reply. Try again.")
            calls = reply.get("tool_calls")
            if not calls or step == 3:
                if not reply.get("content"):
                    raise HTTPException(502, "Empty answer. Try again.")
                asked[body.role] += 1
                if body.save and sheetlog.enabled(user["role"]):
                    background.add_task(sheetlog.send, user, body.language, body.messages[-1].content, reply["content"])
                return {"answer": reply["content"], "steps": steps}
            messages.append({"role": "assistant", "content": reply.get("content") or "", "tool_calls": calls})
            for call in calls:
                try:
                    call_id, name = call["id"], call["function"]["name"]
                    args = call["function"].get("arguments")
                except (KeyError, TypeError, AttributeError):
                    raise HTTPException(502, "The model sent a broken tool request. Try again.")
                steps.append(f"{name} {args or ''}")
                messages.append({"role": "tool", "tool_call_id": call_id, "content": run_tool(name, args)})
    raise HTTPException(502, "The agent took too many steps. Ask in a simpler way.")


# visitor analytics: public tracking routes, and a dashboard only for ADMIN_USERNAMES
app.include_router(analytics.router)
app.include_router(analytics.admin_router, dependencies=[Depends(admin)])
