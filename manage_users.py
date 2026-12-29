"""Create, reset or delete accounts.  Run:  python manage_users.py"""
import json, secrets
from getpass import getpass

import auth

ROLES = ["student", "teacher", "principal", "professor", "chairman", "vc", "president"]


def save_user(name, role, password):
    users = auth.load()
    salt = secrets.token_hex(16)
    users[name] = {"role": role, "salt": salt, "hash": auth.hash_password(password, salt)}
    auth.USERS.write_text(json.dumps(users, indent=1), encoding="utf-8")


if __name__ == "__main__":
    name = input("Username (not a real name for students): ").strip().lower()
    if input("Type d to delete, or press Enter to create/reset: ").strip() == "d":
        users = auth.load()
        users.pop(name, None)
        auth.USERS.write_text(json.dumps(users, indent=1), encoding="utf-8")
        raise SystemExit("Deleted.")
    role = input(f"Role {ROLES}: ").strip().lower()
    password = getpass("Password (12+ characters, hidden while typing): ")
    if len(name) < 3 or role not in ROLES or len(password) < 12 or password != getpass("Repeat password: "):
        raise SystemExit("Not saved: check username, role and matching 12+ character passwords.")
    save_user(name, role, password)
    print("Saved", name, "as", role)
