# Business Automation & Integration Portfolio

Business automation and system integration workflows built with Python, the DeepSeek API, Lark, Notion, Slack, and Linux services.

## Projects

### 01. AI Inquiry Pipeline Test Console (`01-email-lead-pipeline/`)

Turns incoming inquiry emails into structured records and alerts the team about valuable leads.

Gmail inbox -> `mail_watcher.py` (polls every 30 s) -> webhook (`pipeline.py`) -> SQLite duplicate check -> DeepSeek extracts structured JSON -> Lark Base record -> Lark group alert

- Skips old mail on startup, so only new emails are processed.
- The same event ID is never processed twice (idempotency).
- Sends a group alert when intent is "high" or the deal value is $5,000 or more.
- Failed deliveries are retried on the next polling round.

### 02. PDF Invoice Arithmetic Auditor (`02-pdf-invoice-auditor/`)

Checks whether an invoice's stated total matches its line items.

Web upload -> PDF text (pypdf) -> DeepSeek extracts line items -> Python recalculates the total -> JSON result -> Lark alert on mismatch

- The AI only reads the data. The arithmetic is done in plain Python, so the check is deterministic.

### 03. Support & Inquiry Triage Hub (`03-support-triage-hub/`)

Routes incoming B2B support tickets and sales inquiries, drafts multilingual replies, and prevents alert fatigue.

Webhook (`POST /webhook/ticket`) -> SQLite SHA-256 idempotency -> DeepSeek extracts JSON & drafts reply -> deterministic Python routing -> Notion database (properties + draft body) -> Slack Block Kit alert

- Spam is logged in SQLite and dropped without touching Notion or Slack.
- Escalates to Slack only on P1 issues or negative billing tickets (15-minute SLA); sales leads and standard tickets queue quietly in Notion.
- Auto-reply drafts are generated in the customer's original language.
- Notion storage (`notion_store.py`) and Slack alerting (`slack_notify.py`) are decoupled modules for drop-in swaps to Airtable, HubSpot, or Telegram.

## Live demos

Projects 01 and 02 are password protected (contact me through GitHub to request access). Project 03 is an open, rate-limited demo.

- AI Inquiry Pipeline Test Console: https://autoflow.de5.net/demo
- Invoice auditor: https://invoice.autoflow.de5.net
- Support triage hub (Web UI): https://autoflow.de5.net/triage/
- Support triage hub (Swagger API docs): https://autoflow.de5.net/triage/docs

## Tech stack

Python, Flask, FastAPI, gunicorn, uvicorn, SQLite, IMAP, REST APIs, webhooks, httpx, Notion API, Slack Incoming Webhooks, Caddy (HTTPS reverse proxy), systemd

## Security

- Secrets live in `.env` and are excluded from git. Copy `.env.example` to `.env` and fill in your own values.
- Production webhooks require a shared secret header (checked with constant-time comparison in Project 03).
- The apps listen on localhost only, behind Caddy with HTTPS.
- The invoice page is protected with HTTP basic authentication; Project 03's public demo endpoint is rate-limited per IP (15 requests / 10 minutes).

## Run locally

1. Create a virtual environment in the target project folder and install its `requirements.txt` (or `pip install flask requests python-dotenv pypdf gunicorn` for 01/02; `pip install fastapi uvicorn httpx python-dotenv pydantic` for 03).
2. Copy `.env.example` to `.env` in the project folder and fill it in.
3. Run: `python pipeline.py` (project 01), `python auditor.py invoice.pdf` (project 02), or `uvicorn app:app --host 127.0.0.1 --port 5002 --workers 1` (project 03).

## Learning notes

I built these while learning, starting from a tutorial. My own changes:

- Changed the alert threshold from $3,000 to $5,000.
- Fixed a retry bug so a failed email is retried instead of skipped.
- Added password protection and HTTPS to the public pages.
- Separated LLM extraction from deterministic Python routing rules and decoupled Notion/Slack adapters in Project 03.
