# Colab: !pip install pymysql gspread
from getpass import getpass
import gspread, pymysql
from google.colab import auth
from google.auth import default

auth.authenticate_user()
rows = gspread.authorize(default()[0]).open_by_url(input("Sheet URL: ")).worksheet("chats").get_all_records(numericise_ignore=["all"])
db = pymysql.connect(host=input("MySQL host: "), user=input("User: "), password=getpass("Password: "),
                     database=input("Database: "), charset="utf8mb4")
cols = ["id", "time", "user_code", "role", "language", "question", "answer"]
with db.cursor() as cur:
    cur.execute("""CREATE TABLE IF NOT EXISTS chats (id VARCHAR(40) PRIMARY KEY, time DATETIME, user_code VARCHAR(16),
        role VARCHAR(20), language VARCHAR(12), question MEDIUMTEXT, answer MEDIUMTEXT) CHARACTER SET utf8mb4""")
    if rows:  # INSERT IGNORE: running this again adds only new rows
        cur.executemany(f"INSERT IGNORE INTO chats ({','.join(cols)}) VALUES ({','.join(['%s'] * len(cols))})",
                        [[r[c] for c in cols] for r in rows])
    cur.execute("SELECT role, COUNT(*) FROM chats GROUP BY role")
    print("Read", len(rows), "rows. Chats by role:", cur.fetchall())
db.commit()
db.close()
