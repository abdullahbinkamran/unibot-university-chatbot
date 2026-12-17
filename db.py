
import os
import pyodbc
def load_env(path=".env"):
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

def get_connection():
    load_env()
    parts = [
        f"DRIVER={{{os.environ.get('DB_DRIVER', 'ODBC Driver 17 for SQL Server')}}}",
        f"SERVER={os.environ['DB_SERVER']}",
        f"DATABASE={os.environ.get('DB_NAME', 'University_Bot')}",
        "TrustServerCertificate=yes",   # fine for local development
    ]
    if os.environ.get("DB_TRUSTED", "no").lower() in ("yes", "true", "1"):
        parts.append("Trusted_Connection=yes")
    else:
        parts += [f"UID={os.environ['DB_USER']}", f"PWD={os.environ['DB_PASSWORD']}"]
    return pyodbc.connect(";".join(parts))
