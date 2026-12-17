"""Local Ollama (Qwen) response enhancer for retrieved knowledge-base text."""
from __future__ import annotations
import json
import logging
import os
import re
import urllib.error
import urllib.request

_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)

SYSTEM_PROMPT = (
    "You are a helpful university assistant and tutor. "
    "A student asked a question, and relevant excerpts from the university's lecture notes, "
    "books, or documents were retrieved.\n\n"
    "Your job:\n"
    "1. Answer the student's question clearly, thoroughly, and in a relatable, easy-to-understand way.\n"
    "2. Include clear definitions, explanations, and key points from the provided text so the student "
    "truly understands the topic (do not reply with just 1-2 lines when more explanation is helpful).\n"
    "3. Stay faithful to the provided excerpts. Do not invent university fees, dates, or policies.\n"
    "4. Keep the formatting clean (short paragraphs or bullet points where helpful)."
)


def _clean_output(text: str) -> str:
    """Filter out thinking tags and extra whitespace from Qwen output."""
    text = _THINK_RE.sub("", text or "")
    return text.strip()


def enhance_response(question: str, context: str, timeout: int = 60) -> str | None:
    """Send retrieved text + student question to local Ollama (Qwen) for enhancement.

    Returns the filtered enhanced response, or None if Ollama is disabled/unreachable.
    """
    if os.getenv("OLLAMA_ENABLED", "true").strip().lower() in ("0", "false", "no", "off"):
        return None

    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "qwen3:8b").strip()
    api_key = os.getenv("OLLAMA_API_KEY", "").strip()

    payload = {
        "model": model,
        "stream": False,
        "think": False,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Student Question:\n{question}\n\n"
                    f"Retrieved Document Text:\n{context}\n\n"
                    "Please provide a clear, well-explained, student-friendly answer:"
                ),
            },
        ],
    }

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(
        f"{base_url}/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = (data.get("message") or {}).get("content", "")
        cleaned = _clean_output(content)
        return cleaned or None
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
        logging.warning("Ollama enhance_response failed (%s): %s", model, exc)
        return None
