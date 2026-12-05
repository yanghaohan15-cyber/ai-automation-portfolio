from typing import Any, Dict


def evaluate_route(triage: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic business routing rules (independent of LLM phrasing)."""
    category = triage["category"]
    priority = triage["priority"]
    sentiment = triage["sentiment"]

    if category == "spam":
        return {
            "route": "drop_spam",
            "priority": "P3",
            "status": "Ignored",
            "sla": "N/A",
            "write_notion": False,
            "send_slack": False,
        }

    # Escalate P1 OR any negative billing issue immediately
    if priority == "P1" or (category == "billing" and sentiment == "negative"):
        return {
            "route": "escalate_p1_slack",
            "priority": "P1",
            "status": "Escalated",
            "sla": "15 mins",
            "write_notion": True,
            "send_slack": True,
        }

    if category == "sales":
        return {
            "route": "notion_sales_queue",
            "priority": priority,
            "status": "New",
            "sla": "2 hours",
            "write_notion": True,
            "send_slack": False,
        }

    sla = "4 hours" if priority == "P2" else "24 hours"
    return {
        "route": "notion_standard_queue",
        "priority": priority,
        "status": "New",
        "sla": sla,
        "write_notion": True,
        "send_slack": False,
    }
