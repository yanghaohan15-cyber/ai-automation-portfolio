import os
from typing import Any, Dict
import httpx


def _chunk(text: str, limit: int = 1800) -> str:
    return (text or "").strip()[:limit]


def create_notion_ticket(
    sender: str,
    subject: str,
    body: str,
    triage: Dict[str, Any],
    decision: Dict[str, Any],
) -> str:
    token = os.getenv("NOTION_TOKEN", "").strip()
    database_id = os.getenv("NOTION_DATABASE_ID", "").strip()

    properties: Dict[str, Any] = {
        "Subject": {"title": [{"text": {"content": _chunk(subject, 200)}}]},
        "Category": {"select": {"name": triage["category"]}},
        "Priority": {"select": {"name": decision["priority"]}},
        "Sentiment": {"select": {"name": triage["sentiment"]}},
        "Status": {"select": {"name": decision["status"]}},
        "SLA": {"rich_text": [{"text": {"content": decision["sla"]}}]},
    }
    if "@" in sender and "." in sender:
        properties["Sender"] = {"email": sender.strip()}

    children = [
        {
            "object": "block",
            "type": "heading_2",
            "heading_2": {"rich_text": [{"type": "text", "text": {"content": "AI Triage Summary"}}]},
        },
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {
                "rich_text": [
                    {
                        "type": "text",
                        "text": {
                            "content": _chunk(
                                f"Summary: {triage['summary']}\n"
                                f"Language: {triage['language']} | Route: {decision['route']} | SLA: {decision['sla']}"
                            )
                        },
                    }
                ]
            },
        },
        {
            "object": "block",
            "type": "heading_2",
            "heading_2": {"rich_text": [{"type": "text", "text": {"content": "Original Customer Message"}}]},
        },
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": _chunk(body)}}]},
        },
        {
            "object": "block",
            "type": "heading_2",
            "heading_2": {"rich_text": [{"type": "text", "text": {"content": "AI Auto-Reply Draft"}}]},
        },
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {
                "rich_text": [{"type": "text", "text": {"content": _chunk(triage["reply_draft"] or "N/A")}}]
            },
        },
    ]

    with httpx.Client(timeout=20.0) as client:
        resp = client.post(
            "https://api.notion.com/v1/pages",
            headers={
                "Authorization": f"Bearer {token}",
                "Notion-Version": "2022-06-28",
                "Content-Type": "application/json",
            },
            json={
                "parent": {"database_id": database_id},
                "properties": properties,
                "children": children,
            },
        )
        resp.raise_for_status()
        return resp.json().get("url", "")
