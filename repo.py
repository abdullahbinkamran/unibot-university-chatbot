"""All SQL lives here. Every function opens its own short connection (pyodbc pools them)."""
import logging
from db import get_connection
def _run(sql, params=(), fetch="none"):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        result = None
        if fetch == "all":
            cols = [c[0] for c in cur.description]
            result = [dict(zip(cols, r)) for r in cur.fetchall()]
        elif fetch == "one":
            row = cur.fetchone()
            result = dict(zip([c[0] for c in cur.description], row)) if row else None
        elif fetch == "scalar":
            row = cur.fetchone()
            result = row[0] if row else None
        elif fetch == "count":
            result = cur.rowcount
        conn.commit()
        return result
    except Exception:
        logging.exception("SQL error in _run | sql=%s | params=%r", sql, params)
        raise
    finally:
        conn.close()


def _many(sql, rows):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.executemany(sql, rows)
        conn.commit()
    finally:
        conn.close()


# ---------- users ----------
def get_user_by_email(email):
    return _run(
        """SELECT u.user_id, u.email, u.password_hash, u.full_name, u.is_active, r.role_name
           FROM USERS u JOIN ROLES r ON r.role_id = u.role_id WHERE u.email = ?""",
        (email,),
        "one",
    )


def get_user_by_login(identifier):
    """Find user by email OR by student ARID roll_no."""
    ident = identifier.strip()
    user = get_user_by_email(ident.lower())
    if user:
        return user
    return _run(
        """SELECT u.user_id, u.email, u.password_hash, u.full_name, u.is_active, r.role_name
           FROM USERS u
           JOIN ROLES r ON r.role_id = u.role_id
           JOIN STUDENT_PROFILES sp ON sp.user_id = u.user_id
           WHERE UPPER(sp.roll_no) = UPPER(?)""",
        (ident,),
        "one",
    )


def get_user(user_id):
    return _run(
        """SELECT u.user_id, u.email, u.full_name, u.is_active, r.role_name
           FROM USERS u JOIN ROLES r ON r.role_id = u.role_id WHERE u.user_id = ?""",
        (user_id,),
        "one",
    )


def create_user(email, password_hash, full_name, role_name):
    """Creates the user (and an APPLICANT_PROFILES row for outsiders) in one transaction."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO USERS (role_id, email, password_hash, full_name)
               OUTPUT INSERTED.user_id
               VALUES ((SELECT role_id FROM ROLES WHERE role_name = ?), ?, ?, ?)""",
            (role_name, email, password_hash, full_name),
        )
        user_id = cur.fetchone()[0]
        if role_name == "outsider":
            cur.execute("INSERT INTO APPLICANT_PROFILES (user_id) VALUES (?)", (user_id,))
        conn.commit()
        return user_id
    finally:
        conn.close()


def get_applicant_id(user_id):
    return _run("SELECT applicant_id FROM APPLICANT_PROFILES WHERE user_id = ?", (user_id,), "scalar")


def ensure_student_section_column():
    _run("IF COL_LENGTH('STUDENT_PROFILES', 'section') IS NULL ALTER TABLE STUDENT_PROFILES ADD section NVARCHAR(50) NULL")


def create_student(full_name, arid_no, section, password_hash, program_id=None, semester=1):
    """Create a student user + STUDENT_PROFILES row in one transaction."""
    ensure_student_section_column()
    email = f"{arid_no.lower()}@student.local"
    conn = get_connection()
    try:
        cur = conn.cursor()
        if program_id is None:
            cur.execute("SELECT TOP 1 program_id FROM PROGRAMS ORDER BY program_id")
            row = cur.fetchone()
            if not row:
                raise ValueError("No programs exist in PROGRAMS table yet. Add at least one program first.")
            program_id = row[0]
        cur.execute(
            """INSERT INTO USERS (role_id, email, password_hash, full_name)
               OUTPUT INSERTED.user_id
               VALUES ((SELECT role_id FROM ROLES WHERE role_name = 'student'), ?, ?, ?)""",
            (email, password_hash, full_name),
        )
        user_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO STUDENT_PROFILES (user_id, program_id, roll_no, semester, section)
               VALUES (?, ?, ?, ?, ?)""",
            (user_id, program_id, arid_no.upper(), semester, section),
        )
        conn.commit()
        return {"user_id": user_id, "email": email, "arid_no": arid_no.upper(), "section": section}
    finally:
        conn.close()


def list_students():
    ensure_student_section_column()
    return _run(
        """SELECT u.user_id, u.full_name, sp.roll_no AS arid_no, sp.section, sp.semester, u.email, u.is_active
           FROM STUDENT_PROFILES sp
           JOIN USERS u ON u.user_id = sp.user_id
           ORDER BY u.created_at DESC""",
        fetch="all",
    )


def update_student(user_id, is_active=None, password_hash=None):
    sets, params = [], []
    if is_active is not None:
        sets.append("is_active = ?")
        params.append(1 if is_active else 0)
    if password_hash is not None:
        sets.append("password_hash = ?")
        params.append(password_hash)
    if not sets:
        return 0
    params.append(user_id)
    return _run(f"UPDATE USERS SET {', '.join(sets)} WHERE user_id = ?", tuple(params), "count")


# ---------- reference data used by the bot ----------
def load_group_names():
    return [r["group_name"] for r in _run("SELECT group_name FROM STUDY_GROUPS", fetch="all")]


def load_program_names():
    return [r["name"] for r in _run("SELECT name FROM PROGRAMS", fetch="all")]


_LATEST = "c.academic_year = (SELECT MAX(academic_year) FROM {t} WHERE program_id = c.program_id)"


def load_criteria():
    """{program_name: {program_id, groups:set (empty = any), min_percent, min_test}} for the latest year."""
    rows = _run(
        """SELECT p.program_id, p.name, c.criteria_id, rg.group_name AS required_group,
                  c.min_percent, c.min_test_score
           FROM ADMISSION_CRITERIA c
           JOIN PROGRAMS p ON p.program_id = c.program_id
           LEFT JOIN STUDY_GROUPS rg ON rg.group_id = c.required_group_id
           WHERE """
        + _LATEST.format(t="ADMISSION_CRITERIA"),
        fetch="all",
    )
    has_pag = _run("SELECT OBJECT_ID('PROGRAM_ACCEPTED_GROUPS', 'U')", fetch="scalar")
    linked = (
        _run(
            """SELECT a.criteria_id, g.group_name FROM PROGRAM_ACCEPTED_GROUPS a
               JOIN STUDY_GROUPS g ON g.group_id = a.group_id""",
            fetch="all",
        )
        if has_pag is not None
        else []
    )
    out = {}
    for r in rows:
        groups = {l["group_name"] for l in linked if l["criteria_id"] == r["criteria_id"]}
        if r["required_group"]:
            groups.add(r["required_group"])
        out[r["name"]] = {
            "program_id": r["program_id"],
            "groups": groups,
            "min_percent": float(r["min_percent"]),
            "min_test": float(r["min_test_score"]) if r["min_test_score"] is not None else None,
        }
    return out


def load_program_sessions():
    """{program_name: {academic_year, fee, deadline, seats}} for the latest year."""
    rows = _run(
        """SELECT p.name, c.academic_year, c.fee, c.deadline, c.seats
           FROM PROGRAM_SESSIONS c JOIN PROGRAMS p ON p.program_id = c.program_id
           WHERE """
        + _LATEST.format(t="PROGRAM_SESSIONS"),
        fetch="all",
    )
    return {r["name"]: r for r in rows}


def load_program_courses():
    """{program_name: [{semester_no, code, title, credit_hours}]}"""
    rows = _run(
        """SELECT p.name AS program_name, pc.semester_no, c.code, c.title, c.credit_hours
           FROM PROGRAM_COURSES pc
           JOIN PROGRAMS p ON p.program_id = pc.program_id
           JOIN COURSES c ON c.course_id = pc.course_id
           ORDER BY p.name, pc.semester_no, c.code""",
        fetch="all",
    )
    out = {}
    for r in rows:
        out.setdefault(r["program_name"], []).append(r)
    return out


# ---------- documents ----------
def next_version(title):
    return _run("SELECT ISNULL(MAX(version), 0) + 1 FROM DOCUMENTS WHERE title = ?", (title,), "scalar")


def create_document(uploaded_by, title, file_path, doc_type, version):
    return _run(
        """INSERT INTO DOCUMENTS (uploaded_by, title, file_path, doc_type, version)
           OUTPUT INSERTED.document_id VALUES (?, ?, ?, ?, ?)""",
        (uploaded_by, title, file_path, doc_type, version),
        "scalar",
    )


def get_document(document_id):
    return _run(
        """SELECT document_id, title, file_path, doc_type, version, status, is_active, uploaded_at
           FROM DOCUMENTS WHERE document_id = ?""",
        (document_id,),
        "one",
    )


def set_document_status(document_id, status):
    _run("UPDATE DOCUMENTS SET status = ? WHERE document_id = ?", (status, document_id))


def add_chunks(document_id, texts):
    _many(
        "INSERT INTO DOCUMENT_CHUNKS (document_id, chunk_index, chunk_text) VALUES (?, ?, ?)",
        [(document_id, i, t) for i, t in enumerate(texts)],
    )


def replace_chunks(document_id, texts):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM MESSAGE_SOURCES WHERE chunk_id IN (SELECT chunk_id FROM DOCUMENT_CHUNKS WHERE document_id = ?)", (document_id,))
        cur.execute("DELETE FROM DOCUMENT_CHUNKS WHERE document_id = ?", (document_id,))
        cur.executemany(
            "INSERT INTO DOCUMENT_CHUNKS (document_id, chunk_index, chunk_text) VALUES (?, ?, ?)",
            [(document_id, i, t) for i, t in enumerate(texts)],
        )
        conn.commit()
    finally:
        conn.close()


def deactivate_other_versions(title, keep_document_id):
    _run("UPDATE DOCUMENTS SET is_active = 0 WHERE title = ? AND document_id <> ?", (title, keep_document_id))


def deactivate_document(document_id):
    return _run("UPDATE DOCUMENTS SET is_active = 0 WHERE document_id = ?", (document_id,), "count")


def list_documents():
    return _run(
        """SELECT d.document_id, d.title, d.file_path, d.doc_type, d.version, d.status, d.is_active, d.uploaded_at,
                  (SELECT COUNT(*) FROM DOCUMENT_CHUNKS c WHERE c.document_id = d.document_id) AS chunk_count
           FROM DOCUMENTS d ORDER BY d.uploaded_at DESC""",
        fetch="all",
    )


def tracked_file_paths():
    rows = _run("SELECT file_path FROM DOCUMENTS", fetch="all")
    return {r["file_path"] for r in rows}


def load_active_chunks():
    return _run(
        """SELECT v.chunk_id, v.title, v.doc_type, d.file_path, v.chunk_index, v.chunk_text
           FROM vw_ActiveChunks v
           JOIN DOCUMENTS d ON d.document_id = v.document_id
           ORDER BY v.chunk_id""",
        fetch="all",
    )


# ---------- chat ----------
def create_session(user_id, guest_token, mode):
    return _run(
        """INSERT INTO CHAT_SESSIONS (user_id, guest_token, mode) OUTPUT INSERTED.session_id
           VALUES (?, ?, ?)""",
        (user_id, guest_token, mode),
        "scalar",
    )


def get_session(session_id):
    return _run(
        """SELECT session_id, user_id, CAST(guest_token AS NVARCHAR(36)) AS guest_token, mode
           FROM CHAT_SESSIONS WHERE session_id = ?""",
        (session_id,),
        "one",
    )


def list_user_sessions(user_id):
    return _run(
        """SELECT s.session_id, s.mode, s.started_at,
                  (SELECT TOP 1 m.content FROM CHAT_MESSAGES m WHERE m.session_id = s.session_id AND m.sender = 'user' ORDER BY m.created_at ASC) AS preview,
                  (SELECT COUNT(*) FROM CHAT_MESSAGES m WHERE m.session_id = s.session_id) AS message_count
           FROM CHAT_SESSIONS s
           WHERE s.user_id = ?
             AND EXISTS (SELECT 1 FROM CHAT_MESSAGES m WHERE m.session_id = s.session_id)
           ORDER BY s.started_at DESC""",
        (user_id,),
        "all",
    )


def delete_session(session_id, user_id):
    row = _run("SELECT session_id FROM CHAT_SESSIONS WHERE session_id = ? AND user_id = ?", (session_id, user_id), fetch="one")
    if not row:
        return 0
    _run("DELETE FROM CHAT_MESSAGES WHERE session_id = ?", (session_id,))
    return _run("DELETE FROM CHAT_SESSIONS WHERE session_id = ? AND user_id = ?", (session_id, user_id), "count")


def get_session_messages(session_id):
    return _run(
        """SELECT message_id, sender, content, created_at
           FROM CHAT_MESSAGES WHERE session_id = ? ORDER BY created_at ASC, message_id ASC""",
        (session_id,),
        "all",
    )


def add_message(session_id, sender, content):
    return _run(
        """INSERT INTO CHAT_MESSAGES (session_id, sender, content) OUTPUT INSERTED.message_id
           VALUES (?, ?, ?)""",
        (session_id, sender, content),
        "scalar",
    )


def add_sources(message_id, sources):
    if not sources:
        return
    best = {}
    for cid, score in sources:
        if cid not in best or score > best[cid]:
            best[cid] = score
    rows = [(message_id, cid, score, message_id, cid) for cid, score in best.items()]
    _many(
        """INSERT INTO MESSAGE_SOURCES (message_id, chunk_id, relevance_score)
           SELECT ?, ?, ?
           WHERE NOT EXISTS (
               SELECT 1 FROM MESSAGE_SOURCES WHERE message_id = ? AND chunk_id = ?
           )""",
        rows,
    )


def get_message_session(message_id):
    return _run(
        """SELECT m.message_id, m.sender, s.session_id
           FROM CHAT_MESSAGES m JOIN CHAT_SESSIONS s ON s.session_id = m.session_id
           WHERE m.message_id = ?""",
        (message_id,),
        "one",
    )


def add_feedback(message_id, rating, comment):
    _run("INSERT INTO FEEDBACK (message_id, rating, comment) VALUES (?, ?, ?)", (message_id, rating, comment))


def save_eligibility(applicant_id, program_id, is_eligible, reason):
    _run(
        """INSERT INTO ELIGIBILITY_CHECKS (applicant_id, program_id, is_eligible, reason)
           VALUES (?, ?, ?, ?)""",
        (applicant_id, program_id, 1 if is_eligible else 0, reason[:500]),
    )


# ---------- admin ----------
def list_criteria():
    return _run(
        """SELECT c.criteria_id, p.program_id, p.name AS program, p.duration_years, p.level,
                  c.academic_year, c.min_percent, c.min_test_score, c.updated_at
           FROM ADMISSION_CRITERIA c JOIN PROGRAMS p ON p.program_id = c.program_id
           ORDER BY p.name, c.academic_year DESC""",
        fetch="all",
    )


def create_program_with_criteria(name, duration_years, min_percent, min_test_score, updated_by, level="Bachelors", academic_year=2026):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT TOP 1 department_id FROM DEPARTMENTS ORDER BY department_id")
        dept = cur.fetchone()
        if not dept:
            cur.execute("INSERT INTO DEPARTMENTS (name) OUTPUT INSERTED.department_id VALUES ('General')")
            dept_id = cur.fetchone()[0]
        else:
            dept_id = dept[0]
        cur.execute(
            "INSERT INTO PROGRAMS (department_id, name, level, duration_years) OUTPUT INSERTED.program_id VALUES (?, ?, ?, ?)",
            (dept_id, name, level, duration_years),
        )
        program_id = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO ADMISSION_CRITERIA (program_id, min_percent, min_test_score, academic_year, updated_by, updated_at)
               OUTPUT INSERTED.criteria_id
               VALUES (?, ?, ?, ?, ?, SYSDATETIME())""",
            (program_id, min_percent, min_test_score, academic_year, updated_by),
        )
        criteria_id = cur.fetchone()[0]
        conn.commit()
        return {"criteria_id": criteria_id, "program_id": program_id, "name": name}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def update_criteria(criteria_id, min_percent, min_test_score, updated_by, duration_years=None, name=None, academic_year=None):
    sets = ["min_percent = ?", "min_test_score = ?", "updated_by = ?", "updated_at = SYSDATETIME()"]
    params = [min_percent, min_test_score, updated_by]
    if academic_year is not None:
        sets.append("academic_year = ?")
        params.append(academic_year)
    params.append(criteria_id)
    n = _run(f"UPDATE ADMISSION_CRITERIA SET {', '.join(sets)} WHERE criteria_id = ?", tuple(params), "count")
    if n and (duration_years is not None or name is not None):
        psets, pparams = [], []
        if duration_years is not None:
            psets.append("duration_years = ?")
            pparams.append(duration_years)
        if name is not None:
            psets.append("name = ?")
            pparams.append(name)
        pparams.append(criteria_id)
        _run(
            f"""UPDATE PROGRAMS SET {', '.join(psets)}
               WHERE program_id = (SELECT program_id FROM ADMISSION_CRITERIA WHERE criteria_id = ?)""",
            tuple(pparams),
        )
    return n


def delete_criteria(criteria_id):
    row = _run("SELECT program_id FROM ADMISSION_CRITERIA WHERE criteria_id = ?", (criteria_id,), fetch="one")
    if not row:
        return 0
    n = _run("DELETE FROM ADMISSION_CRITERIA WHERE criteria_id = ?", (criteria_id,), "count")
    try:
        _run(
            "DELETE FROM PROGRAMS WHERE program_id = ? AND NOT EXISTS (SELECT 1 FROM ADMISSION_CRITERIA WHERE program_id = ?)",
            (row["program_id"], row["program_id"]),
        )
    except Exception:
        pass
    return n


def feedback_summary():
    total = _run("SELECT COUNT(*) AS total, AVG(CAST(rating AS FLOAT)) AS average FROM FEEDBACK", fetch="one")
    by = _run("SELECT rating, COUNT(*) AS n FROM FEEDBACK GROUP BY rating ORDER BY rating", fetch="all")
    return {"total": total["total"], "average": total["average"], "by_rating": by}


# ---------- timetable ----------
def search_teacher_slots(teacher_name: str, day: str, time_slot: str) -> list[dict]:
    """Search teachers and teacher_slots in University_Bot by teacher name, day, and time slot."""
    t_cols = [
        r["COLUMN_NAME"]
        for r in _run(
            "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'teachers'",
            fetch="all",
        )
    ]
    ts_cols = [
        r["COLUMN_NAME"]
        for r in _run(
            "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_NAME = 'teacher_slots'",
            fetch="all",
        )
    ]
    if not t_cols or not ts_cols:
        return []

    def pick(cols, candidates):
        lower_map = {c.lower(): c for c in cols}
        for cand in candidates:
            if cand.lower() in lower_map:
                return lower_map[cand.lower()]
        return None

    t_id = pick(t_cols, ["teacher_id", "id"])
    ts_tid = pick(ts_cols, ["teacher_id", "t_id"])
    t_name = pick(t_cols, ["teacher_name", "name", "full_name"])
    ts_day = pick(ts_cols, ["day", "day_of_week", "weekday"])
    ts_time = pick(ts_cols, ["time_slot", "slot_time", "time", "slot", "start_time"])

    if not (t_id and ts_tid and t_name and ts_day and ts_time):
        return []

    sql = (
        f"SELECT t.*, ts.* FROM teacher_slots ts "
        f"JOIN teachers t ON t.[{t_id}] = ts.[{ts_tid}] "
        f"WHERE LOWER(CAST(t.[{t_name}] AS NVARCHAR(MAX))) LIKE ? "
        f"AND LOWER(CAST(ts.[{ts_day}] AS NVARCHAR(MAX))) LIKE ?"
    )
    params = [
        f"%{teacher_name.strip().lower()}%",
        f"%{day.strip().lower()}%",
    ]
    if time_slot and time_slot.strip():
        sql += f" AND LOWER(CAST(ts.[{ts_time}] AS NVARCHAR(MAX))) LIKE ?"
        params.append(f"%{time_slot.strip().lower()}%")
    return _run(sql, tuple(params), fetch="all")
