"""Eligibility rules. Criteria come from the DB (ADMISSION_CRITERIA + PROGRAM_ACCEPTED_GROUPS):
    {program_name: {"program_id", "groups": set (empty = any group), "min_percent", "min_test"}}"""
REQUIRED = ["program", "group", "percentage"]
QUESTIONS = {"program": "Which program are you applying for (e.g. BSCS, BBA)?",
             "group": "Which group did you study in Intermediate (e.g. Pre-Engineering, ICS, Pre-Medical, Commerce)?",
             "percentage": "What is your Intermediate percentage?"}

def missing_slots(slots: dict) -> list[str]:
    return [s for s in REQUIRED if slots.get(s) is None]

def check(slots: dict, criteria: dict):
    """Returns (status, message). status: True / False, or None when there are no criteria to judge by."""
    c = criteria.get(slots["program"])
    if c is None:
        return None, f"I don't have admission criteria for {slots['program']} yet."
    reasons = []
    if c["groups"] and slots["group"] not in c["groups"]:
        reasons.append(f"{slots['group']} is not an accepted group (accepted: {', '.join(sorted(c['groups']))})")
    if slots["percentage"] < c["min_percent"]:
        reasons.append(f"minimum percentage is {c['min_percent']:g}%, you have {slots['percentage']:g}%")
    note = ""
    if c["min_test"] is not None:
        t = slots.get("test_score")
        if t is None:
            note = f" Note: this program also needs an entry test score of at least {c['min_test']:g}."
        elif t < c["min_test"]:
            reasons.append(f"minimum entry test score is {c['min_test']:g}, you have {t:g}")
    if reasons:
        return False, "Not eligible: " + "; ".join(reasons) + "."
    return True, f"You meet the basic criteria for {slots['program']}." + note
