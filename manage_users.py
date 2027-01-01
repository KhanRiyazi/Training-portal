"""Create, reset or delete accounts (uses DATABASE_URL from .env if set).  Run: python manage_users.py"""
from getpass import getpass

import auth

name = input("Username: ").strip().lower()
if input("Type d to delete, or press Enter to create/reset: ").strip() == "d":
    auth.delete_account(name)
    raise SystemExit("Deleted.")
role = input(f"Role {auth.ROLES}: ").strip().lower()
password = getpass("Password (12+ characters, hidden): ")
if len(name) < 3 or role not in auth.ROLES or len(password) < 12 or password != getpass("Repeat password: "):
    raise SystemExit("Not saved: check username, role and matching passwords.")
auth.delete_account(name)  # a reset also clears that user's saved links
auth.create_user(name, role, password)
print("Saved", name, "as", role)
