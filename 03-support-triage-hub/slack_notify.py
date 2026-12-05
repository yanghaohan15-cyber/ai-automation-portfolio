import os
from typing import Any, Dict
import httpx


def send_slack_alert(
    sender: str,
    subject: str,
    triage: Dict[str, Any],
    decision: Dict[str, Any],
    notion_url: str,
) -> bool:
    webhook_url = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return False

    header_text = f"[{decision['priority']}] {subject}"[:145]
    notion_link = f"<{notion_url}|Open Ticket & Draft in Notion>" if notion_url else "N/A"

    payload = {
        "text": f"[{decision['priority']} Escalation] {subject} ({sender})",
        "blocks": [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": header_text},
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Category:*\n{triage['category']}"},
                    {"type": "mrkdwn", "text": f"*SLA Target:*\n{decision['sla']}"},
                    {"type": "mrkdwn", "text": f"*Sentiment:*\n{triage['sentiment']}"},
                    {"type": "mrkdwn", "text": f"*Sender:*\n{sender}"},
                ],
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Summary:* {triage['summary']}\n*Record:* {notion_link}",
                },
            },
        ],
    }

    with httpx.Client(timeout=15.0) as client:
        resp = client.post(webhook_url, json=payload)
        resp.raise_for_status()
    return True
