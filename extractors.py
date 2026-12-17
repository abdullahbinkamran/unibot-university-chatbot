"""Regex-based entity extraction (percentages, fees, years, dates, groups, programs, semesters)."""
import re

PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:%|percent|percentage|marks)", re.I)
TEST_SCORE = re.compile(r"(?:entry\s*test|test|ecat|net|sat|nat)[^\d]{0,25}(\d{1,3}(?:\.\d+)?)", re.I)
FEE = re.compile(r"(?:rs\.?|pkr)\s*([\d,]{3,})|([\d,]{4,})\s*(?:rs|pkr|rupees)", re.I)
YEAR = re.compile(r"\b(20\d{2})\b")
SEMESTER = re.compile(r"\bsemester\s*(\d{1,2})\b|\b(\d{1,2})(?:st|nd|rd|th)?\s*semester\b", re.I)
DEGREE_MENTION = re.compile(
    r"\b(?:bs|b\.s\.|bsc|ms|m\.s\.|mphil|m\.phil|phd|ph\.d|bba|mba|mbbs|diploma\s+in)\s+([a-z][a-z &]{2,35}?)(?=\s+(?:fee|fees|deadline|eligibility|criteria|courses|subjects|program|admission|in|for|at|with|$)|\?|$)",
    re.I,
)
DATE = re.compile(
    r"\b(\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s*\d{0,4})"
    r"|\b((?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s*\d{0,4})",
    re.I,
)

GROUP_ALIASES = {
    "Pre-Engineering": ["pre-engineering", "pre engineering", "preengineering", "fsc pre eng", "fsc pre-engineering"],
    "Pre-Medical": ["pre-medical", "pre medical", "premedical", "fsc pre med", "fsc pre-medical"],
    "ICS (Computer Science)": ["ics", "computer science group", "i.c.s"],
    "FA (Arts)": ["fa", "f.a", "arts"],
    "I.Com (Commerce)": ["icom", "i.com", "commerce"],
    "DAE": ["dae", "diploma of associate engineering"],
    "A-Level Science": ["a-level science", "a level science"],
    "A-Level Commerce": ["a-level commerce", "a level commerce"],
}
PROGRAM_ALIASES = {
    "BS Computer Science": ["bscs", "bs cs", "bs computer science", "computer science"],
    "BS Software Engineering": ["bsse", "bs se", "software engineering"],
    "BBA": ["bba", "business administration"],
    "BS Electrical Engineering": ["bsee", "electrical engineering"],
    "MBBS": ["mbbs", "medicine"],
}


def _find_alias(text, table):
    t = " " + text.lower() + " "
    best = None
    for canon, aliases in table.items():
        for a in aliases:
            m = re.search(r"(?<![a-z])" + re.escape(a) + r"(?![a-z])", t)
            if m and (best is None or len(a) > best[1]):
                best = (canon, len(a))
    return best[0] if best else None


def extract_entities(text: str) -> dict:
    pcts = [float(x) for x in PERCENT.findall(text)]
    test = TEST_SCORE.search(text)
    fees = [m[0] or m[1] for m in FEE.findall(text)]
    d = DATE.search(text)
    sem = SEMESTER.search(text)
    deg = DEGREE_MENTION.search(text)
    prog = _find_alias(text, PROGRAM_ALIASES)
    return {
        "percentage": pcts[0] if pcts else None,
        "test_score": float(test.group(1)) if test else None,
        "fees": [int(f.replace(",", "")) for f in fees],
        "year": int(YEAR.search(text).group(1)) if YEAR.search(text) else None,
        "semester": int(sem.group(1) or sem.group(2)) if sem else None,
        "date": (d.group(1) or d.group(2)).strip() if d else None,
        "group": _find_alias(text, GROUP_ALIASES),
        "program": prog,
        "unknown_program_phrase": deg.group(0).strip() if (deg and not prog) else None,
    }


def register_programs(names):
    """Add aliases for programs loaded from the DB: full name, name without 'BS', and initials (BSCS)."""
    for name in names:
        low = name.lower()
        aliases = {low, "".join(w[0] for w in low.split() if w.isalpha())}
        if low.startswith("bs "):
            aliases.add(low[3:])
        aliases |= set(PROGRAM_ALIASES.get(name, []))
        aliases = {a for a in aliases if len(a) >= 3}
        PROGRAM_ALIASES[name] = sorted(aliases)


def register_groups(names):
    """Make sure every STUDY_GROUPS name from the DB has at least its lowercase name / base word as alias."""
    for name in names:
        base = name.split("(")[0].strip().lower()
        extra = {name.lower(), base}
        GROUP_ALIASES[name] = sorted(set(GROUP_ALIASES.get(name, [])) | extra)
