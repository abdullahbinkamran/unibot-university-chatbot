"""Run once:  python create_admin.py     -> creates the first admin user."""
import getpass
import repo
from auth import hash_password

email = input("Admin email: ").strip().lower()
name = input("Full name: ").strip()
pw = getpass.getpass("Password (min 8 chars): ")
if len(pw) < 8:
    raise SystemExit("Password too short")
if repo.get_user_by_email(email):
    raise SystemExit("That email already exists")
print("Created admin with user_id", repo.create_user(email, hash_password(pw), name, "admin"))
