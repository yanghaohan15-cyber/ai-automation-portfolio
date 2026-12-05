# Project 03: Support & Inquiry Triage Hub

Part of the **Business Automation & Integration** portfolio.

## Live Demo
- Web UI: https://autoflow.de5.net/triage/
- Interactive API Docs (Swagger): https://autoflow.de5.net/triage/docs

## Problem Solved
B2B and SaaS teams lose revenue and suffer alert fatigue when enterprise leads, urgent billing failures, and cold spam hit the same inbox. This service automates webhook ingestion, deduplication, intent classification, multilingual reply drafting, and deterministic escalation.

## Architecture
`POST /webhook/ticket` -> `SQLite SHA-256 Idempotency` -> `DeepSeek JSON Extraction & Draft` -> `Deterministic Python Routing` -> `Notion Database (Properties + Body Draft)` + `Slack Block Kit Alert (P1 / Negative Billing Only)`

## Routing Matrix
| Condition | Action | Notion | Slack Alert | SLA |
| :--- | :--- | :---: | :---: | :--- |
| `category == spam` | Drop at SQLite audit log | No | No | N/A |
| `priority == P1` or (`billing` + `negative`) | Escalate immediately | Yes | Yes | 15 mins |
| `category == sales` | Queue for sales team | Yes | No | 2 hours |
| Other `P2` / `P3` | Standard support queue | Yes | No | 4h / 24h |

## Decoupled Stack
- **API & Runtime:** Python 3, FastAPI, Uvicorn (`systemd` single-worker), SQLite, `httpx`
- **External Integrations:** DeepSeek API, Notion REST API (`notion_store.py`), Slack Incoming Webhooks (`slack_notify.py`)
- Storage and notification modules are decoupled for drop-in replacement with Airtable, HubSpot, or Telegram.

## Quick Setup
1. `python3 -m venv venv && ./venv/bin/pip install -r requirements.txt`
2. `cp .env.example .env` and fill in `DEEPSEEK_API_KEY`, `NOTION_TOKEN`, `NOTION_DATABASE_ID`, `SLACK_WEBHOOK_URL`, and `WEBHOOK_SECRET`.
3. `./venv/bin/uvicorn app:app --host 127.0.0.1 --port 5002 --workers 1`

## Security & Known Limitations
- Public demo endpoint (`/api/demo`) runs in dry-run mode (AI triage and routing run live, without writing to Notion or Slack) and is capped at 15 requests / 10 mins per IP and 50 requests / day globally.
- Full Notion + Slack integration is restricted to `/webhook/ticket` with a required `X-Webhook-Secret` header.
- Known limitation: incoming text is passed directly to the LLM without adversarial prompt-injection filtering.
