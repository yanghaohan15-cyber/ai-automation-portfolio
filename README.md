# AI Automation Portfolio

Business automation and system integration workflows built with Python, the DeepSeek API, Feishu (Lark), and Linux services.

## Projects

### 01. Email Lead Pipeline (`01-email-lead-pipeline/`)

Turns incoming inquiry emails into structured records and alerts the team about valuable leads.

Gmail inbox -> `mail_watcher.py` (polls every 30 s) -> webhook (`pipeline.py`) -> SQLite duplicate check -> DeepSeek extracts structured JSON -> Feishu Bitable record -> Feishu group alert

- Skips old mail on startup, so only new emails are processed.
- The same event ID is never processed twice (idempotency).
- Sends a group alert when intent is "high" or the deal value is $5,000 or more.
- Failed deliveries are retried on the next polling round.

### 02. PDF Invoice Arithmetic Auditor (`02-pdf-invoice-auditor/`)

Checks whether an invoice's stated total matches its line items.

Web upload -> PDF text (pypdf) -> DeepSeek extracts line items -> Python recalculates the total -> JSON result -> Feishu alert on mismatch

- The AI only reads the data. The arithmetic is done in plain Python, so the check is deterministic.

## Live demos

Both demos are password protected. Contact me through GitHub to request access.

- Email pipeline demo page: https://autoflow.de5.net/demo
- Invoice auditor: https://invoice.autoflow.de5.net

## Tech stack

Python, Flask, gunicorn, SQLite, IMAP, REST APIs, webhooks, Caddy (HTTPS reverse proxy), systemd

## Security

- Secrets live in `.env` and are excluded from git. Copy `.env.example` to `.env` and fill in your own values.
- The webhook requires a shared secret header.
- The apps listen on localhost only, behind Caddy with HTTPS.
- The invoice page is protected with HTTP basic authentication.

## Run locally

1. Install: `pip install flask requests python-dotenv pypdf gunicorn`
2. Copy `.env.example` to `.env` in the project folder and fill it in.
3. Run: `python pipeline.py` (project 01) or `python auditor.py invoice.pdf` (project 02).

## Learning notes

I built these while learning, starting from a tutorial. My own changes:

- Changed the alert threshold from $3,000 to $5,000.
- Fixed a retry bug so a failed email is retried instead of skipped.
- Added password protection and HTTPS to the public pages.
