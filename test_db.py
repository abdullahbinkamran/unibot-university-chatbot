"""Run:  python test_db.py   -> should print the roles and table counts."""
from db import get_connection

conn = get_connection()
cur = conn.cursor()
print("Connected. Roles:", [r.role_name for r in cur.execute("SELECT role_name FROM ROLES")])
for t in ("STUDY_GROUPS", "PROGRAMS", "PROGRAM_SESSIONS", "ADMISSION_CRITERIA"):
    print(t, cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
conn.close()