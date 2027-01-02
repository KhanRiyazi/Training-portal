# Rizwan Ali STEM + AI Training
1. pip install -r requirements.txt
2. python manage_users.py   (create each account; run again to reset or delete)
3. python -m uvicorn main:app --reload --no-use-colors --port 8001

# To check .venv = python -c "import sys; print('VENV ACTIVE:', sys.prefix != sys.base_prefix); print('Python:', sys.executable)"

Online: use HTTPS, set COOKIE_SECURE=1, run one worker. Sessions reset on restart.
users.json holds password hashes. Keep it private and back it up. It needs persistent storage on a host.
Chats are not saved by this server. Progress ticks stay in the learner's browser.
Sass source: static/style.scss. The compiled file is static/style.css.

## Sign up
Students can sign up freely unless SIGNUP_CODE_STUDENT is set. Other roles need a code in .env:
SIGNUP_CODE_TEACHER, SIGNUP_CODE_PRINCIPAL, SIGNUP_CODE_PROFESSOR, SIGNUP_CODE_CHAIRMAN, SIGNUP_CODE_VC, SIGNUP_CODE_PRESIDENT
A role with no code is closed. Restart the server after changing .env.

## 2027 update
- Accounts, sessions and saved links are in a database. Set DATABASE_URL to a free hosted Postgres so they survive restarts.
- An old users.json is imported once, when the database is empty.
- Edit resources.py to change the sources shown to each role.

## Save chats to Google Sheets, then MySQL
1. New Google Sheet > Extensions > Apps Script. Paste apps_script/Code.gs. Run `setup`.
2. Project Settings > Script properties: SHEET_SECRET = a long random value.
3. Deploy > New deployment > Web app. Execute as: Me. Who has access: Anyone. Copy the /exec address.
4. On Render > Environment add SHEET_URL (the /exec address) and SHEET_SECRET (same value).
5. Only users who tick the box are saved. Student chats also need SAVE_STUDENT_CHATS=1, after school and parent permission.
6. In Colab run colab_sheet_to_mysql.py with a hosted MySQL database.
Keep the sheet private and delete rows you no longer need.
