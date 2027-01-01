"""Send an opted-in chat to Google Sheets through an Apps Script web app."""
import hashlib, hmac, logging, os, time, uuid

import httpx


def enabled(role: str) -> bool:
    if not (os.getenv("SHEET_URL") and os.getenv("SHEET_SECRET")):
        return False
    # children's chats are saved only after you have permission and switch this on
    return role != "student" or os.getenv("SAVE_STUDENT_CHATS") == "1"


def send(user: dict, language: str, question: str, answer: str) -> None:
    secret = os.getenv("SHEET_SECRET", "")
    row = {"secret": secret, "id": uuid.uuid4().hex, "time": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()),
           # a code instead of the username, so the sheet does not show who asked
           "user_code": hmac.new(secret.encode(), user["username"].encode(), hashlib.sha256).hexdigest()[:12],
           "role": user["role"], "language": language, "question": question, "answer": answer}
    try:
        r = httpx.post(os.getenv("SHEET_URL"), json=row, follow_redirects=True, timeout=30)
        if r.text.strip() != "ok":
            logging.warning("Sheet did not accept the chat: %s", r.status_code)
    except httpx.HTTPError as e:
        logging.warning("Sheet could not be reached: %s", type(e).__name__)
