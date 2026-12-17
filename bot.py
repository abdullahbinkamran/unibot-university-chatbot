import re
from knowledge_base import KnowledgeBase
from intent import IntentClassifier
from extractors import extract_entities, PROGRAM_ALIASES
import eligibility as elig
from settings_store import load_settings, format_contact_block
from llm_enhancer import enhance_response
import repo

GREETING = (
    "Hello! I can answer questions about admissions, fees, deadlines, courses, and university policies, "
    "or check your admission eligibility."
)
THANKS_REPLY = "You're welcome! Let me know if you have any other questions about the university."

SYNONYMS = {
    "subjects": "courses",
    "subject": "course",
    "syllabus": "courses",
    "curriculum": "courses",
    "tuition": "fee",
    "charges": "fee",
    "cost": "fee",
    "price": "fee",
    "closing": "last",
    "fsc": "intermediate",
    "site": "website",
    "webpage": "website",
    "portal": "website",
    "helpline": "contact",
}

_PERSONAL_ELIG_RE = re.compile(
    r"\b(am i eligible|check my eligibility|do i qualify|can i apply|can i get admission|will i be selected|my marks|i got|i have \d)\b",
    re.I,
)

_PUBLIC_FOLDERS = {"general", "admission", "prospectus", "handbook", "course_outline", "fee_structure", "policy"}
_STUDENT_FOLDERS = {"education", "lecture_notes", "timetable", "course_outline", "handbook", "general"}
_INTENT_DOC_TYPES = {
    "fee": {"fee_structure", "prospectus", "admission"},
    "deadline": {"admission", "prospectus"},
    "courses": {"course_outline", "handbook", "prospectus"},
    "eligibility": {"admission", "prospectus", "policy"},
    "general": {"handbook", "policy", "general", "prospectus"},
    "contact": {"general", "prospectus", "admission", "handbook"},
    "timetable": {"general", "handbook"},
    "learning": {"course_outline", "handbook", "general"},
}

_INTENT_FOLDERS = {
    "timetable": {"timetable", "education"},
    "learning": {"lecture_notes", "education", "course_outline"},
}


class ChatState:
    """Per-session memory for multi-turn eligibility and timetable flows."""
    def __init__(self):
        self.slots, self.in_eligibility = {}, False
        self.tt_slots, self.in_timetable = {}, False
        self.in_study = False


def _dedupe_sources(sources: list[tuple[int, float]]) -> list[tuple[int, float]]:
    """Keep the highest-scoring entry for each chunk_id while preserving order."""
    best: dict[int, float] = {}
    for cid, score in sources:
        if cid not in best or score > best[cid]:
            best[cid] = score
    return list(best.items())


def expand_query(text: str, ents: dict) -> str:
    q = " ".join(SYNONYMS.get(w, w) for w in text.lower().split())
    return q + (" " + ents["program"] if ents.get("program") else "")


class Bot:
    def __init__(self, kb: KnowledgeBase, criteria: dict, sessions: dict, courses: dict | None = None, settings: dict | None = None):
        self.kb = kb
        self.criteria = criteria
        self.sessions = sessions
        self.courses = courses or {}
        self.settings = settings or load_settings()
        self.intent = IntentClassifier()

    def _not_found(self, reason_prefix: str = "I couldn't find verified information about that in the uploaded university documents.", user_role: str = "outsider") -> str:
        if user_role == "student":
            return "I couldn't find verified information about that. Please ask the admin to upload the document related to this."
        return f"{reason_prefix}\n\n{format_contact_block(self.settings)}"

    def reply(self, text: str, state: ChatState, mode: str = "learning", user_role: str = "outsider") -> dict:
        """Returns {answer, intent, sources:[(chunk_id, score)], eligibility: None | {program, is_eligible, reason}}"""
        out = {"answer": "", "intent": None, "sources": [], "eligibility": None}
        ents = extract_entities(text)
        label, conf = self.intent.predict(text)
        has_personal_slots = any(ents[k] is not None for k in ("group", "percentage", "test_score"))
        is_personal_elig = bool(_PERSONAL_ELIG_RE.search(text))

        if mode == "eligibility":
            label = "eligibility"
        elif mode == "timetable" or state.in_timetable:
            label = "timetable_flow"
        elif mode == "study" or state.in_study:
            label = "learning"
        elif state.in_eligibility and (has_personal_slots or ents.get("program") is not None):
            label = "eligibility"
        elif label == "eligibility" and (is_personal_elig or has_personal_slots):
            label = "eligibility"
        elif label == "eligibility":
            # User asked "what is the eligibility criteria for BSCS?" without giving personal scores
            label = "criteria_info"
        elif re.search(r"\b(timetable|time\s*table|available|availability|schedule)\b", text, re.I) or (
            re.search(r"\b(?:sir|mr\.?|ms\.?|miss|dr\.?|prof\.?)\s+[a-z]{3,}", text, re.I)
            and re.search(r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|\d{1,2}:\d{2}|first\s+lecture|free|available)\b", text, re.I)
        ):
            label = "timetable"
        elif conf < 0.30:
            label = "general"

        if user_role == "outsider" and (
            mode in ("timetable", "study") or label in ("timetable", "timetable_flow")
        ):
            state.in_timetable = False
            state.in_study = False
            out["intent"] = "restricted"
            out["answer"] = (
                "Timetable and study materials are only available to logged-in students. "
                "As a guest/outsider, you can ask about programs, admissions, fee structure, eligibility, and admin contact details."
            )
            return out

        out["intent"] = label

        if label == "greeting":
            out["answer"] = GREETING
        elif label == "thanks":
            out["answer"] = THANKS_REPLY
        elif label == "eligibility":
            self._eligibility(ents, state, out)
        elif label == "timetable_flow":
            self._timetable_flow(text, state, out)
        elif label == "criteria_info":
            self._criteria_info(text, ents, out)
        elif label == "contact":
            self._contact(text, ents, out)
        elif label == "timetable":
            self._timetable(text, ents, out, user_role=user_role)
        else:
            self._answer(text, label, ents, out, user_role=user_role)
        return out

    def _eligibility(self, ents, state, out):
        state.in_eligibility = True
        for k in ("program", "group", "percentage", "test_score"):
            if ents.get(k) is not None:
                state.slots[k] = ents[k]
        missing = elig.missing_slots(state.slots)
        if missing:
            out["answer"] = elig.QUESTIONS[missing[0]]
            return
        status, msg = elig.check(state.slots, self.criteria)
        if status is not None:
            out["eligibility"] = {"program": state.slots["program"], "is_eligible": status, "reason": msg}
            out["answer"] = msg
        else:
            out["answer"] = self._not_found(msg)
        state.slots, state.in_eligibility = {}, False

    def _timetable_flow(self, text: str, state: ChatState, out: dict):
        state.in_timetable = True
        val = (text or "").strip()

        if "teacher" not in state.tt_slots:
            if not val:
                out["answer"] = "Please enter the Teacher Name:"
                return
            state.tt_slots["teacher"] = val
            out["answer"] = "Please enter the Day (e.g., Monday, Tuesday, Wednesday, Thursday, Friday):"
            return

        if "day" not in state.tt_slots:
            if not val:
                out["answer"] = "Please enter the Day (e.g., Monday, Tuesday, Wednesday):"
                return
            state.tt_slots["day"] = val
            out["answer"] = "Please enter the Time Slot (e.g., 8:30, 10:00-11:30), or type 'all' to see all slots of that day:"
            return

        if "time_slot" not in state.tt_slots:
            if val.lower() in ("all", "skip", "none", "any", "-"):
                state.tt_slots["time_slot"] = ""
            else:
                state.tt_slots["time_slot"] = val

        teacher = state.tt_slots["teacher"]
        day = state.tt_slots["day"]
        time_slot = state.tt_slots["time_slot"]

        try:
            rows = repo.search_teacher_slots(teacher, day, time_slot)
        except Exception as exc:
            out["answer"] = f"Could not query the timetable database: {exc}"
            state.tt_slots, state.in_timetable = {}, False
            return

        if rows:
            lines = []
            for r in rows[:8]:
                t_name = r.get("teacher_name") or r.get("name") or r.get("full_name") or teacher
                d_val = r.get("day") or r.get("day_of_week") or r.get("weekday") or day
                start_t = r.get("start_time")
                end_t = r.get("end_time")
                start_end = f"{start_t}-{end_t}" if (start_t and end_t) else (str(start_t) if start_t else "")
                ts_val = (
                    r.get("time_slot")
                    or r.get("slot_time")
                    or r.get("time")
                    or r.get("slot")
                    or start_end
                    or time_slot
                    or "N/A"
                )
                venue = r.get("venue") or r.get("room") or r.get("location") or r.get("building") or "N/A"
                course = r.get("course") or r.get("subject") or r.get("course_name") or ""
                section = r.get("section") or r.get("class_section") or ""
                extra = f" | {course}" if course else ""
                if section:
                    extra += f" | Section: {section}"
                lines.append(f"- {t_name} | {d_val} | {ts_val} | Venue: {venue}{extra}")
            out["answer"] = "Timetable slot(s) found:\n" + "\n".join(lines)
        else:
            out["answer"] = (
                f"No scheduled class found for '{teacher}' on '{day}' at '{time_slot}'. "
                "The teacher may be free or not scheduled during that slot."
            )

        state.tt_slots, state.in_timetable = {}, False

    def _criteria_info(self, text, ents, out):
        prog = ents.get("program")
        if prog and prog in self.criteria:
            c = self.criteria[prog]
            groups = ", ".join(sorted(c["groups"])) if c["groups"] else "Any relevant group"
            test_part = f" Minimum entry test score: {c['min_test']:g}." if c["min_test"] is not None else ""
            out["answer"] = (
                f"Admission criteria for {prog}: Minimum {c['min_percent']:g}% marks required. "
                f"Accepted study groups: {groups}.{test_part}\n"
                "To check if you personally qualify, switch to 'Check my eligibility' mode or share your group and percentage."
            )
            return
        self._answer(text, "eligibility", ents, out)

    def _contact(self, text, ents, out):
        hits = self.kb.search(expand_query(text, ents), k=2, preferred_doc_types=_INTENT_DOC_TYPES["contact"])
        extra = ""
        if hits:
            snippet = self.kb.best_sentences(text, hits[0][0], n=2)
            if snippet:
                out["sources"] = [(hits[0][0].chunk_id, round(hits[0][1], 3))]
                extra = f"{snippet}\n[Source: {hits[0][0].doc_title}]\n\n"
        out["answer"] = extra + format_contact_block(self.settings)

    def _matches_requested_program(self, text: str, ents: dict, chunk) -> bool:
        """Prevent returning another program's fee/details when the user asked for a specific program."""
        hay = f"{chunk.doc_title} {chunk.section} {chunk.body}".lower()
        prog = ents.get("program")
        if prog:
            aliases = PROGRAM_ALIASES.get(prog, [prog.lower()])
            return any(re.search(r"(?<![a-z])" + re.escape(a) + r"(?![a-z])", hay) for a in aliases)
        unknown_phrase = ents.get("unknown_program_phrase")
        if unknown_phrase:
            words = [w for w in unknown_phrase.lower().split() if len(w) >= 4 and w not in {"bs", "ms", "mphil", "phd", "diploma", "program"}]
            if words and not all(w in hay for w in words):
                return False
        return True

    def _timetable(self, text: str, ents: dict, out: dict, user_role: str = "outsider"):
        """Answer professor availability & class location queries from timetable chunks."""
        tt_chunks = [
            c for c in self.kb.chunks
            if c.folder == "timetable"
            or "timetable" in c.doc_title.lower()
            or "time table" in c.doc_title.lower()
            or "time table" in c.section.lower()
        ]
        if not tt_chunks:
            self._answer(text, "timetable", ents, out, user_role=user_role)
            return

        # Extract time (e.g. 8:30) or "first lecture" -> 8:30
        t_match = re.search(r"\b(\d{1,2}:\d{2})\b", text)
        req_time = t_match.group(1) if t_match else ("8:30" if re.search(r"\bfirst\s+lecture\b", text, re.I) else None)

        # Extract professor name tokens (after Sir/Mr/Ms/Dr/Prof, or capitalized words excluding days/common words)
        skip = {
            "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
            "sir", "mr", "ms", "miss", "dr", "prof", "professor", "teacher", "lecture",
            "first", "second", "class", "classes", "timetable", "schedule", "available",
            "availability", "free", "show", "me", "the", "and", "at", "on", "is", "are", "am", "pm",
        }
        prof_m = re.search(r"\b(?:sir|mr\.?|ms\.?|miss|dr\.?|prof\.?)\s+([a-z]+(?:\s+[a-z]+)?)", text, re.I)
        if prof_m:
            prof_tokens = [w.lower() for w in prof_m.group(1).split() if w.lower() not in skip and len(w) >= 3]
        else:
            prof_tokens = [w.lower() for w in re.findall(r"[A-Za-z]{3,}", text) if w.lower() not in skip]

        if not prof_tokens and not req_time:
            out["answer"] = (
                "Please ask with a professor name, day, or time — for example:\n"
                "- 'Sir Mustafa at 8:30am on Monday'\n"
                "- 'When is Dr. Saeed available?'"
            )
            return

        slot_re = re.compile(r"(\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2})")
        matches_at_time = []
        other_matches = []

        for c in tt_chunks:
            parts = slot_re.split(c.body)
            # parts = [pre, time1, body1, time2, body2, ...]
            for i in range(1, len(parts), 2):
                slot_time = parts[i].strip()
                slot_body = parts[i + 1].strip() if i + 1 < len(parts) else ""
                if prof_tokens and not any(tok in slot_body.lower() for tok in prof_tokens):
                    continue
                sec = c.section or c.doc_title
                entry = f"- {slot_time}: {slot_body[:220]} [{sec}]"
                if req_time and req_time in slot_time:
                    matches_at_time.append((c.chunk_id, entry))
                else:
                    other_matches.append((c.chunk_id, entry))

        if req_time and matches_at_time:
            out["sources"] = _dedupe_sources([(cid, 1.0) for cid, _ in matches_at_time])[:3]
            out["answer"] = "Class found at that time:\n" + "\n".join(e for _, e in matches_at_time[:4])
            return
        if req_time and other_matches:
            out["sources"] = _dedupe_sources([(cid, 0.9) for cid, _ in other_matches])[:3]
            out["answer"] = (
                f"No class found at {req_time} (the teacher appears free at {req_time}).\n"
                "Other scheduled classes:\n" + "\n".join(e for _, e in other_matches[:5])
            )
            return
        if other_matches:
            out["sources"] = _dedupe_sources([(cid, 1.0) for cid, _ in other_matches])[:3]
            out["answer"] = "Scheduled classes found:\n" + "\n".join(e for _, e in other_matches[:6])
            return

        out["answer"] = self._not_found("I couldn't find that professor or time slot in the uploaded timetable.", user_role=user_role)

    def _answer(self, text, label, ents, out, user_role: str = "outsider"):
        prog = ents.get("program")
        s = self.sessions.get(prog) if prog else None

        # Exact facts from SQL Server when available
        if label == "fee" and s and s["fee"] is not None:
            out["answer"] = f"The fee for {prog} ({s['academic_year']}) is Rs. {float(s['fee']):,.0f}."
            return
        if label == "deadline" and s and s["deadline"] is not None:
            d = s["deadline"]
            d = d.strftime("%d %B %Y") if hasattr(d, "strftime") else str(d)
            out["answer"] = f"The application deadline for {prog} ({s['academic_year']}) is {d}."
            return
        if label == "courses" and prog and prog in self.courses:
            sem = ents.get("semester")
            clist = self.courses[prog]
            if sem is not None:
                clist = [c for c in clist if c["semester_no"] == sem]
            if clist:
                lines = [f"- Sem {c['semester_no']}: {c['code']} - {c['title']} ({c['credit_hours']} cr)" for c in clist[:10]]
                header = f"Courses for {prog}" + (f" (Semester {sem})" if sem else "") + ":"
                out["answer"] = header + "\n" + "\n".join(lines)
                return

        allowed_folders = _STUDENT_FOLDERS if user_role == "student" else (_PUBLIC_FOLDERS if user_role == "outsider" else None)

        # Direct, focused response when asking what programs/degrees are offered
        if ents.get("program") is None and re.search(
            r"\b(programs?|degrees?)\b.*\b(offered|available|list|have)\b|\bwhat\s+(programs?|degrees?)\b",
            text,
            re.I,
        ):
            parts = []
            if self.criteria:
                lines = []
                for prog_name, c in self.criteria.items():
                    t = f", Min Test: {c['min_test_score']}" if c.get("min_test_score") is not None else ""
                    dur = f" ({c['duration_years']} yrs)" if c.get("duration_years") else ""
                    lines.append(f"- {prog_name}{dur} — Min %: {c['min_percent']}%{t}")
                parts.append("Programs & Admission Criteria:\n" + "\n".join(lines))
            for ch in self.kb.chunks:
                if allowed_folders is not None and ch.folder not in allowed_folders:
                    continue
                for line in ch.body.splitlines():
                    if line.strip().lower().startswith("programs:"):
                        parts.append(line.strip())
                        break
            if parts:
                out["answer"] = "\n\n".join(parts)
                return

        query = expand_query(text, ents)
        boost = {"fee": " fee", "deadline": " last date deadline", "courses": " course semester credit"}.get(label, "")
        preferred = _INTENT_DOC_TYPES.get(label)
        if user_role != "outsider" and label == "timetable" and any(c.folder == "timetable" for c in self.kb.chunks):
            allowed_folders = {"timetable"}
        preferred_folders = _INTENT_FOLDERS.get(label) or ({"education", "lecture_notes", "timetable"} if user_role == "student" else None)
        hits = self.kb.search(
            query + boost,
            k=5,
            preferred_doc_types=preferred,
            allowed_folders=allowed_folders,
            preferred_folders=preferred_folders,
        )

        if not hits:
            out["answer"] = self._not_found(user_role=user_role)
            return

        # Filter hits that respect any explicitly requested program & produce relevant sentences
        chosen_parts: list[str] = []
        used_sources: list[tuple[int, float]] = []
        seen_texts: set[str] = set()

        for chunk, score in hits:
            if not self._matches_requested_program(text, ents, chunk):
                continue
            snippet = chunk.body.strip()
            if not snippet:
                continue
            norm = snippet.lower()
            if norm in seen_texts:
                continue
            seen_texts.add(norm)
            chosen_parts.append(snippet)
            used_sources.append((chunk.chunk_id, round(score, 3)))

        if not chosen_parts:
            out["answer"] = self._not_found(user_role=user_role)
            return

        out["sources"] = _dedupe_sources(used_sources)
        out["answer"] = "\n\n".join(chosen_parts)
