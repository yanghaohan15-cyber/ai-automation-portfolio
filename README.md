# AI Automation Portfolio

Practical business automation and system integration workflows built with Python, DeepSeek API, Feishu (Lark), and Linux services.

## Projects

### 01. Email Lead Pipeline (`01-email-lead-pipeline/`)
- **Workflow**: Gmail IMAP polling (`mail_watcher.py`) -> Webhook ingestion & SQLite idempotency deduplication -> DeepSeek structured extraction -> Feishu Bitable insertion & conditional high-intent group alerts (`pipeline.py`).
- **Live Endpoint**: `https://autoflow.de5.net/demo`

### 02. PDF Invoice Arithmetic Auditor (`02-pdf-invoice-auditor/`)
- **Workflow**: Web upload interface -> PDF text & line-item extraction via DeepSeek -> Deterministic Python arithmetic verification -> Immediate JSON result + Feishu alert on total/line-item mismatch (`auditor.py`).
- **Live Endpoint**: `https://invoice.autoflow.de5.net`

## Security & Configuration
- All runtime secrets (API keys, app credentials, webhooks, IMAP credentials) are stored in `.env` (excluded via `.gitignore`).
- Copy each project's `.env.example` to `.env` and fill in your own values before running.
