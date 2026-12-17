"""University contact and website fallback settings.

Used whenever the chatbot cannot find an answer in the uploaded documents or
database, or when a user asks how to contact the admin / admissions office.
Reads defaults from environment variables and persists admin edits to bot_settings.json.
"""
import json
import os

SETTINGS_PATH = "bot_settings.json"

DEFAULT_SETTINGS = {
    "university_name": os.environ.get("UNIVERSITY_NAME", "University Admissions Office"),
    "admin_email": os.environ.get("ADMIN_EMAIL", "admissions@university.edu.pk"),
    "admin_phone": os.environ.get("ADMIN_PHONE", "+92-300-0000000"),
    "website_url": os.environ.get("UNIVERSITY_WEBSITE", "https://www.university.edu.pk"),
    "office_location": os.environ.get("OFFICE_LOCATION", "Admissions Office, Main Campus"),
    "office_hours": os.environ.get("OFFICE_HOURS", "Monday - Friday, 9:00 AM - 4:00 PM"),
}


def load_settings() -> dict:
    data = dict(DEFAULT_SETTINGS)
    if os.path.exists(SETTINGS_PATH):
        try:
            with open(SETTINGS_PATH, encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                for k in DEFAULT_SETTINGS:
                    if saved.get(k):
                        data[k] = str(saved[k]).strip()
        except (OSError, ValueError):
            pass
    return data


def save_settings(updates: dict) -> dict:
    current = load_settings()
    for k in DEFAULT_SETTINGS:
        if k in updates and updates[k] is not None:
            val = str(updates[k]).strip()
            if val:
                current[k] = val
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(current, f, indent=2)
    return current


def format_contact_block(settings: dict | None = None) -> str:
    s = settings or load_settings()
    return (
        f"Please contact {s['university_name']} for further assistance:\n"
        f"- Admin Email: {s['admin_email']}\n"
        f"- Phone: {s['admin_phone']}\n"
        f"- Website: {s['website_url']}\n"
        f"- Office: {s['office_location']} ({s['office_hours']})"
    )
