import json
import os
from typing import Any, Dict
import httpx

VALID_CATEGORIES = {"sales", "billing", "bug", "general", "spam"}
VALID_PRIORITIES = {"P1", "P2", "P3"}
VALID_SENTIMENTS = {"positive", "neutral", "negative"}

SYSTEM_PROMPT = """You are a B2B support & sales inquiry triage engine.
Analyze the incoming ticket and return ONLY a valid JSON object with these exact keys:
- "category": one of ["sales", "billing", "bug", "general", "spam"]
- "priority": one of ["P1", "P2", "P3"] (P1 = outage/payment failure/security/urgent deadline; P2 = enterprise sales lead or functional issue; P3 = routine question or spam)
- "sentiment": one of ["positive", "neutral", "negative"]
- "language": detected language name in English (e.g. "English", "Spanish", "Chinese", "German")
- "summary": one concise English sentence summarizing the request (max 140 chars)
- "reply_draft": a concise, polite, ready-to-send reply written in the customer's original language (empty string "" if category is "spam").
"""


def analyze_ticket(sender: str, subject: str, body: str) -> Dict[str, Any]:
    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip().rstrip("/")

    user_prompt = f"Sender: {sender}\nSubject: {subject}\nMessage:\n{body}"

    with httpx.Client(timeout=30.0) as client:
        resp = client.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": "deepseek-chat",
                "response_format": {"type": "json_object"},
                "temperature": 0.1,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
            },
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"].strip()

    if content.startswith("```"):
        content = content.strip("`").lstrip("json").strip()

    parsed = json.loads(content)

    category = str(parsed.get("category", "general")).lower().strip()
    if category not in VALID_CATEGORIES:
        category = "general"

    priority = str(parsed.get("priority", "P3")).upper().strip()
    if priority not in VALID_PRIORITIES:
        priority = "P3"

    sentiment = str(parsed.get("sentiment", "neutral")).lower().strip()
    if sentiment not in VALID_SENTIMENTS:
        sentiment = "neutral"

    return {
        "category": category,
        "priority": priority,
        "sentiment": sentiment,
        "language": str(parsed.get("language", "English")).strip() or "English",
        "summary": str(parsed.get("summary", subject)).strip()[:200],
        "reply_draft": "" if category == "spam" else str(parsed.get("reply_draft", "")).strip(),
    }
