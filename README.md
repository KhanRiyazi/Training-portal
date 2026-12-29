# Rizwan Ali STEM + AI Training
1. pip install -r requirements.txt
2. python manage_users.py   (create each account; run again to reset or delete)
3. python -m uvicorn main:app --reload --no-use-colors --port 8001

Online: use HTTPS, set COOKIE_SECURE=1, run one worker. Sessions reset on restart.
users.json holds password hashes. Keep it private and back it up. It needs persistent storage on a host.
Chats are not saved by this server. Progress ticks stay in the learner's browser.
Sass source: static/style.scss. The compiled file is static/style.css.

## Sign up
Students can sign up freely unless SIGNUP_CODE_STUDENT is set. Other roles need a code in .env:
SIGNUP_CODE_TEACHER, SIGNUP_CODE_PRINCIPAL, SIGNUP_CODE_PROFESSOR, SIGNUP_CODE_CHAIRMAN, SIGNUP_CODE_VC, SIGNUP_CODE_PRESIDENT
A role with no code is closed. Restart the server after changing .env.
