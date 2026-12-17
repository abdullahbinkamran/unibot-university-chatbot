import os
import re
import uuid
from contextlib import asynccontextmanager
from typing import Literal, Optional
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import repo
from auth import hash_password, make_token, optional_user, require_admin, require_user, verify_password
from bot import Bot, ChatState
from db import load_env
from extractors import register_groups, register_programs
from knowledge_base import KnowledgeBase, make_chunks, read_file
from pdf_simplifier import SIMPLIFIED_DIR, save_simplified_copy
from settings_store import load_settings, save_settings

load_env()
UPLOAD_DIR = "uploads"
MAX_UPLOAD = 20 * 1024 * 1024
DOC_TYPES = {"general", "admission", "prospectus", "handbook", "course_outline", "fee_structure", "policy"}


class Runtime:
    kb: KnowledgeBase
    bot: Bot
    states: dict = {}  # session_id -ChatState (multi-turn eligibility memory)


rt = Runtime()


def reload_data():
    
    register_programs(repo.load_program_names())
    register_groups(repo.load_group_names())
    rt.kb.set_chunks(repo.load_active_chunks())
    rt.bot.criteria = repo.load_criteria()
    rt.bot.sessions = repo.load_program_sessions()
    rt.bot.courses = repo.load_program_courses()
    rt.bot.settings = load_settings()


@asynccontextmanager
async def lifespan(app):
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    os.makedirs(SIMPLIFIED_DIR, exist_ok=True)
    rt.kb = KnowledgeBase()
    rt.bot = Bot(rt.kb, {}, {}, {}, load_settings())
    reload_data()
    yield


app = FastAPI(title="University Admission Bot", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---------------- schemas ----------------
class RegisterIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=255)
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=1, max_length=150)


class LoginIn(BaseModel):
    email: str
    password: str


class SessionIn(BaseModel):
    mode: Literal["learning", "eligibility", "timetable", "study"] = "learning"


class MessageIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class FeedbackIn(BaseModel):
    message_id: int
    rating: int = Field(ge=1, le=5)
    comment: Optional[str] = Field(default=None, max_length=500)


class CriteriaIn(BaseModel):
    min_percent: float = Field(ge=0, le=100)
    min_test_score: Optional[float] = Field(default=None, ge=0, le=100)
    duration_years: Optional[float] = Field(default=None, gt=0, le=10)
    name: Optional[str] = Field(default=None, min_length=2, max_length=150)
    academic_year: Optional[int] = Field(default=None, ge=2000, le=2100)


class ProgramCriteriaIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    duration_years: float = Field(default=4.0, gt=0, le=10)
    min_percent: float = Field(ge=0, le=100)
    min_test_score: Optional[float] = Field(default=None, ge=0, le=100)
    academic_year: int = Field(default=2026, ge=2000, le=2100)
    level: str = Field(default="Bachelors", min_length=1, max_length=30)


class StudentIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    arid_no: str = Field(pattern=r"^\d{4}-ARID-\d{4}$", max_length=30)
    section: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=6, max_length=72)
    semester: int = Field(default=1, ge=1, le=16)


class StudentUpdateIn(BaseModel):
    is_active: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=6, max_length=72)


class SettingsIn(BaseModel):
    university_name: str = Field(min_length=2, max_length=150)
    admin_email: str = Field(min_length=3, max_length=255)
    admin_phone: str = Field(min_length=3, max_length=60)
    website_url: str = Field(min_length=4, max_length=255)
    office_location: str = Field(min_length=2, max_length=200)
    office_hours: str = Field(min_length=2, max_length=120)


# ---------------- helpers ----------------
def _safe_filename(title: str, ext: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", title).strip("_")[:60] or "doc"
    return f"{slug}_{uuid.uuid4().hex[:8]}{ext}"


def _process_and_index(admin_user_id: int, title: str, path: str, doc_type: str) -> dict:
    version = repo.next_version(title)
    doc_id = repo.create_document(admin_user_id, title, path, doc_type, version)
    try:
        repo.set_document_status(doc_id, "processing")
        simplified_text = read_file(path)
        chunks = make_chunks(simplified_text)
        if not chunks:
            raise ValueError("No readable text found (scanned PDF? OCR is not supported)")
        save_simplified_copy(doc_id, title, simplified_text)
        repo.add_chunks(doc_id, chunks)
        repo.deactivate_other_versions(title, doc_id)
        repo.set_document_status(doc_id, "ready")
        return {"document_id": doc_id, "title": title, "chunks": len(chunks), "status": "ready"}
    except Exception as e:
        repo.set_document_status(doc_id, "failed")
        raise HTTPException(422, f"Processing failed: {e}")


# ---------------- auth ----------------
@app.post("/auth/register", status_code=201)
def register(body: RegisterIn):
    raise HTTPException(403, "Public registration is disabled. Please continue as guest or ask admin for a student account.")


@app.post("/auth/login")
def login(body: LoginIn):
    user = repo.get_user_by_login(body.email)
    if not user or not user["is_active"] or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(401, "Wrong email/ARID-No or password")
    return {
        "access_token": make_token(user["user_id"], user["role_name"]),
        "token_type": "bearer",
        "role": user["role_name"],
        "full_name": user["full_name"],
    }


@app.get("/me")
def me(user=Depends(require_user)):
    return {k: user[k] for k in ("user_id", "email", "full_name", "role_name")}


@app.get("/contact")
def public_contact():
    return load_settings()


# ---------------- chat ----------------
def owned_session(session_id: int, user, guest_token: Optional[str]):
    s = repo.get_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    if s["user_id"] is not None:
        if user is None or user["user_id"] != s["user_id"]:
            raise HTTPException(403, "Not your session")
    elif not guest_token or guest_token.lower() != str(s["guest_token"]).lower():
        raise HTTPException(403, "Not your session")
    return s


@app.get("/chat/sessions")
def my_sessions(user=Depends(require_user)):
    return repo.list_user_sessions(user["user_id"])


@app.get("/chat/sessions/{session_id}/messages")
def session_messages(session_id: int, user=Depends(require_user)):
    owned_session(session_id, user, None)
    return repo.get_session_messages(session_id)


@app.delete("/chat/sessions/{session_id}")
def delete_session(session_id: int, user=Depends(require_user)):
    if not repo.delete_session(session_id, user["user_id"]):
        raise HTTPException(404, "Session not found")
    return {"ok": True}


@app.post("/chat/sessions", status_code=201)
def new_session(body: SessionIn, user=Depends(optional_user)):
    guest_token = None if user else str(uuid.uuid4())
    db_mode = "learning" if body.mode in ("timetable", "study") else body.mode
    sid = repo.create_session(user["user_id"] if user else None, guest_token, db_mode)
    if body.mode == "timetable":
        state = rt.states.setdefault(sid, ChatState())
        state.in_timetable = True
    elif body.mode == "study":
        state = rt.states.setdefault(sid, ChatState())
        state.in_study = True
    return {"session_id": sid, "mode": body.mode, "guest_token": guest_token}


@app.post("/chat/sessions/{session_id}/messages")
def send_message(
    session_id: int,
    body: MessageIn,
    user=Depends(optional_user),
    x_guest_token: Optional[str] = Header(default=None),
):
    s = owned_session(session_id, user, x_guest_token)
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Empty message")
    repo.add_message(session_id, "user", text)
    state = rt.states.setdefault(session_id, ChatState())
    user_role = user["role_name"] if user else "outsider"
    out = rt.bot.reply(text, state, s["mode"], user_role=user_role)
    bot_msg_id = repo.add_message(session_id, "bot", out["answer"])
    try:
        repo.add_sources(bot_msg_id, out["sources"])
    except Exception:
        import logging
        logging.exception("Failed to save message sources for message_id=%s", bot_msg_id)
    saved = False
    result = out["eligibility"]
    if result and user:
        applicant_id = repo.get_applicant_id(user["user_id"])
        if applicant_id:
            repo.save_eligibility(
                applicant_id,
                rt.bot.criteria[result["program"]]["program_id"],
                result["is_eligible"],
                result["reason"],
            )
            saved = True
    return {
        "message_id": bot_msg_id,
        "answer": out["answer"],
        "intent": out["intent"],
        "sources": [{"chunk_id": c, "score": sc} for c, sc in out["sources"]],
        "eligibility": result,
        "eligibility_saved": saved,
    }


@app.post("/feedback", status_code=201)
def feedback(body: FeedbackIn, user=Depends(optional_user), x_guest_token: Optional[str] = Header(default=None)):
    m = repo.get_message_session(body.message_id)
    if not m or m["sender"] != "bot":
        raise HTTPException(404, "Bot message not found")
    owned_session(m["session_id"], user, x_guest_token)
    repo.add_feedback(body.message_id, body.rating, body.comment)
    return {"ok": True}


# ---------------- admin ----------------
@app.post("/admin/documents", status_code=201)
async def upload_document(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    doc_type: str = Form("general"),
    folder: Optional[str] = Form(None),
    admin=Depends(require_admin),
):
    if doc_type not in DOC_TYPES:
        raise HTTPException(422, f"doc_type must be one of {sorted(DOC_TYPES)}")
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in (".pdf", ".txt", ".docx"):
        raise HTTPException(422, "Only .pdf, .docx, and .txt files are supported")
    data = await file.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File too large (max 20 MB)")
    title = (title or os.path.splitext(file.filename)[0]).strip()[:250]
    safe_folder = re.sub(r"[^a-z0-9_-]+", "_", (folder or doc_type).strip().lower()).strip("_") or "general"
    if safe_folder == "simplified":
        safe_folder = "general"
    target_dir = os.path.join(UPLOAD_DIR, safe_folder)
    os.makedirs(target_dir, exist_ok=True)
    path = os.path.join(target_dir, _safe_filename(title, ext))
    with open(path, "wb") as f:
        f.write(data)

    res = _process_and_index(admin["user_id"], title, path, doc_type)
    reload_data()
    return res


@app.post("/admin/documents/sync")
def sync_folder(doc_type: str = "general", admin=Depends(require_admin)):
    """Scan uploads/ and its subfolders (excluding simplified/) for new .pdf/.docx/.txt files."""
    if doc_type not in DOC_TYPES:
        raise HTTPException(422, f"doc_type must be one of {sorted(DOC_TYPES)}")
    tracked = {os.path.normpath(p).lower() for p in repo.tracked_file_paths()}
    added, failed = [], []
    for root, dirs, files in os.walk(UPLOAD_DIR):
        dirs[:] = [d for d in dirs if d.lower() != "simplified"]
        for name in sorted(files):
            full = os.path.join(root, name)
            ext = os.path.splitext(name)[1].lower()
            if ext not in (".pdf", ".txt", ".docx"):
                continue
            if os.path.normpath(full).lower() in tracked:
                continue
            title = os.path.splitext(name)[0][:250]
            try:
                added.append(_process_and_index(admin["user_id"], title, full, doc_type))
            except HTTPException as e:
                failed.append({"file": full, "error": e.detail})
    if added:
        reload_data()
    return {"added": added, "failed": failed}


@app.post("/admin/documents/{document_id}/reindex")
def reindex_document(document_id: int, admin=Depends(require_admin)):
    doc = repo.get_document(document_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    if not os.path.exists(doc["file_path"]):
        raise HTTPException(404, f"Source file missing on disk: {doc['file_path']}")
    try:
        repo.set_document_status(document_id, "processing")
        simplified_text = read_file(doc["file_path"])
        chunks = make_chunks(simplified_text)
        if not chunks:
            raise ValueError("No readable text found")
        save_simplified_copy(document_id, doc["title"], simplified_text)
        repo.replace_chunks(document_id, chunks)
        repo.set_document_status(document_id, "ready")
        reload_data()
        return {"document_id": document_id, "chunks": len(chunks), "status": "ready"}
    except Exception as e:
        repo.set_document_status(document_id, "failed")
        raise HTTPException(422, f"Re-index failed: {e}")


@app.get("/admin/documents/{document_id}/simplified")
def preview_simplified(document_id: int, admin=Depends(require_admin)):
    doc = repo.get_document(document_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    if not os.path.exists(doc["file_path"]):
        raise HTTPException(404, "Source file missing on disk")
    text = read_file(doc["file_path"])
    return {"document_id": document_id, "title": doc["title"], "simplified_text": text[:15000], "truncated": len(text) > 15000}


@app.get("/admin/documents")
def documents(admin=Depends(require_admin)):
    return repo.list_documents()


@app.delete("/admin/documents/{document_id}")
def deactivate_document(document_id: int, admin=Depends(require_admin)):
    if not repo.deactivate_document(document_id):
        raise HTTPException(404, "Document not found")
    reload_data()
    return {"ok": True}


@app.get("/admin/criteria")
def criteria(admin=Depends(require_admin)):
    return repo.list_criteria()


@app.post("/admin/criteria", status_code=201)
def create_criteria(body: ProgramCriteriaIn, admin=Depends(require_admin)):
    try:
        out = repo.create_program_with_criteria(
            body.name.strip(),
            body.duration_years,
            body.min_percent,
            body.min_test_score,
            admin["user_id"],
            level=body.level.strip(),
            academic_year=body.academic_year,
        )
    except Exception as e:
        raise HTTPException(409, f"Could not create program/criteria: {e}")
    reload_data()
    return out


@app.put("/admin/criteria/{criteria_id}")
def update_criteria(criteria_id: int, body: CriteriaIn, admin=Depends(require_admin)):
    if not repo.update_criteria(
        criteria_id,
        body.min_percent,
        body.min_test_score,
        admin["user_id"],
        duration_years=body.duration_years,
        name=body.name.strip() if body.name else None,
        academic_year=body.academic_year,
    ):
        raise HTTPException(404, "Criteria not found")
    reload_data()
    return {"ok": True}


@app.delete("/admin/criteria/{criteria_id}")
def delete_criteria(criteria_id: int, admin=Depends(require_admin)):
    if not repo.delete_criteria(criteria_id):
        raise HTTPException(404, "Criteria not found")
    reload_data()
    return {"ok": True}


@app.get("/admin/settings")
def get_settings(admin=Depends(require_admin)):
    return load_settings()


@app.put("/admin/settings")
def update_settings(body: SettingsIn, admin=Depends(require_admin)):
    updated = save_settings(body.model_dump())
    rt.bot.settings = updated
    return updated


@app.get("/admin/students")
def list_students(admin=Depends(require_admin)):
    return repo.list_students()


@app.post("/admin/students", status_code=201)
def create_student(body: StudentIn, admin=Depends(require_admin)):
    try:
        return repo.create_student(
            body.full_name.strip(),
            body.arid_no.strip().upper(),
            body.section.strip(),
            hash_password(body.password),
            semester=body.semester,
        )
    except Exception as e:
        raise HTTPException(409, f"Could not create student (ARID-No may already exist): {e}")


@app.put("/admin/students/{user_id}")
def update_student(user_id: int, body: StudentUpdateIn, admin=Depends(require_admin)):
    pw_hash = hash_password(body.password) if body.password else None
    if not repo.update_student(user_id, is_active=body.is_active, password_hash=pw_hash):
        raise HTTPException(404, "Student not found")
    return {"ok": True}


@app.get("/admin/feedback")
def feedback_summary(admin=Depends(require_admin)):
    return repo.feedback_summary()


@app.get("/health")
def health():
    return {"status": "ok", "chunks": len(rt.kb.chunks), "programs": len(rt.bot.criteria)}


# ---------------- frontend (static page served by this same server) ----------------
os.makedirs("static", exist_ok=True)


@app.get("/", include_in_schema=False)
def home():
    return RedirectResponse("/ui/")


app.mount("/ui", StaticFiles(directory="static", html=True), name="ui")
