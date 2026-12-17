import os, datetime
import bcrypt, jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
import repo
from db import load_env

load_env()
SECRET = os.environ.get("JWT_SECRET", "dev-only-change-me")
ALGO, HOURS = "HS256", 8
bearer = HTTPBearer(auto_error=False)

def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode()[:72], bcrypt.gensalt()).decode()

def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode()[:72], hashed.encode())
    except ValueError:
        return False

def make_token(user_id: int, role: str) -> str:
    exp = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=HOURS)
    return jwt.encode({"sub": str(user_id), "role": role, "exp": exp}, SECRET, algorithm=ALGO)

def optional_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)):
    """The logged-in user, or None for guests. A bad/expired token is an error, not a silent guest."""
    if creds is None:
        return None
    try:
        data = jwt.decode(creds.credentials, SECRET, algorithms=[ALGO])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token")
    user = repo.get_user(int(data["sub"]))
    if not user or not user["is_active"]:
        raise HTTPException(401, "User not found or disabled")
    return user

def require_user(user=Depends(optional_user)):
    if user is None:
        raise HTTPException(401, "Login required")
    return user

def require_admin(user=Depends(require_user)):
    if user["role_name"] != "admin":
        raise HTTPException(403, "Admins only")
    return user
