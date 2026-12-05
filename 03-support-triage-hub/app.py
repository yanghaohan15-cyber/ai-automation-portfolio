import hmac
import os
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from db import compute_fingerprint, get_by_fingerprint, init_db, list_recent, save_record
from llm_triage import analyze_ticket
from notion_store import create_notion_ticket
from router_rules import evaluate_route
from slack_notify import send_slack_alert

load_dotenv(Path(__file__).resolve().parent / ".env")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "").strip()
if not WEBHOOK_SECRET:
    raise RuntimeError("WEBHOOK_SECRET is missing in .env")
init_db()

app = FastAPI(
    title="Support & Inquiry Triage Hub",
    description="Business Automation & Integration Portfolio — Project 03 (Webhook -> DeepSeek -> Deterministic Routing -> Notion + Slack)",
    version="1.0.0",
    root_path="/triage",
)

# Public demo limits: 15 requests / 10 mins per IP, and 50 requests / 24 hours globally
_demo_hits: Dict[str, List[float]] = defaultdict(list)
_demo_global_hits: List[float] = []


class TicketPayload(BaseModel):
    sender: str = Field(..., min_length=3, max_length=200)
    subject: str = Field(..., min_length=2, max_length=250)
    body: str = Field(..., min_length=5, max_length=5000)


def _mask_sender(sender: str) -> str:
    s = (sender or "").strip()
    if "@" in s:
        local, domain = s.split("@", 1)
        prefix = local[:1] if local else "*"
        return f"{prefix}***@{domain}"
    return (s[:1] + "***") if s else "***"


def _check_demo_rate_limit(ip: str) -> None:
    now = time.time()
    _demo_global_hits[:] = [t for t in _demo_global_hits if now - t < 86400]
    if len(_demo_global_hits) >= 50:
        raise HTTPException(status_code=429, detail="Daily public demo quota reached. Try again tomorrow.")
    _demo_hits[ip] = [t for t in _demo_hits[ip] if now - t < 600]
    if len(_demo_hits[ip]) >= 15:
        raise HTTPException(status_code=429, detail="Demo rate limit reached. Try again in a few minutes.")
    _demo_global_hits.append(now)
    _demo_hits[ip].append(now)


def process_ticket(payload: TicketPayload, dry_run: bool = False) -> Dict[str, Any]:
    fp = compute_fingerprint(payload.sender, payload.subject, payload.body)
    if not dry_run:
        existing = get_by_fingerprint(fp)
        if existing:
            return {
                "duplicate": True,
                "message": "Idempotency check hit: identical ticket already processed.",
                "record": existing,
            }

    t0 = time.perf_counter()
    try:
        triage = analyze_ticket(payload.sender, payload.subject, payload.body)
    except Exception as e:
        print(f"[DeepSeek failed] {e}", flush=True)
        raise HTTPException(status_code=502, detail="AI triage service temporarily unavailable.")

    decision = evaluate_route(triage)

    notion_url = ""
    slack_sent = False
    if not dry_run:
        if decision["write_notion"]:
            try:
                notion_url = create_notion_ticket(
                    payload.sender, payload.subject, payload.body, triage, decision
                )
            except Exception as e:
                print(f"[Notion failed] {e}", flush=True)
                raise HTTPException(status_code=502, detail="Upstream CRM service temporarily unavailable.")

        if decision["send_slack"]:
            try:
                slack_sent = send_slack_alert(
                    payload.sender, payload.subject, triage, decision, notion_url
                )
            except Exception as e:
                print(f"[Slack failed] {e}", flush=True)
                slack_sent = False

    latency_ms = int((time.perf_counter() - t0) * 1000)
    record_data = {
        "fingerprint": fp,
        "sender": payload.sender.strip(),
        "subject": payload.subject.strip(),
        "body": payload.body.strip(),
        "category": triage["category"],
        "priority": decision["priority"],
        "sentiment": triage["sentiment"],
        "language": triage["language"],
        "summary": triage["summary"],
        "sla": decision["sla"],
        "status": decision["status"],
        "route": decision["route"],
        "notion_url": notion_url,
        "slack_sent": slack_sent,
        "reply_draft": triage["reply_draft"],
        "latency_ms": latency_ms,
    }

    if dry_run:
        return {
            "duplicate": False,
            "message": "Public demo dry-run completed (AI triage & routing ran live; Notion/Slack skipped).",
            "record": record_data,
        }

    record = save_record(record_data)
    return {
        "duplicate": False,
        "message": "Ticket processed and routed successfully.",
        "record": record,
    }


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "service": "03-support-triage-hub"}


@app.post("/webhook/ticket")
def webhook_ticket(
    payload: TicketPayload,
    x_webhook_secret: str = Header(default=""),
) -> Dict[str, Any]:
    if not hmac.compare_digest(x_webhook_secret, WEBHOOK_SECRET):
        raise HTTPException(status_code=401, detail="Invalid X-Webhook-Secret header")
    return process_ticket(payload, dry_run=False)


@app.post("/api/demo")
def demo_submit(payload: TicketPayload, request: Request) -> Dict[str, Any]:
    xff = request.headers.get("x-forwarded-for", "")
    ip = xff.split(",")[-1].strip() if xff else (request.client.host if request.client else "unknown")
    _check_demo_rate_limit(ip)
    return process_ticket(payload, dry_run=True)


@app.get("/api/recent")
def recent_tickets() -> Dict[str, Any]:
    items = list_recent(10)
    safe_items = [
        {**item, "sender": _mask_sender(str(item.get("sender", "")))}
        for item in items
    ]
    return {"items": safe_items}


DEMO_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Support & Inquiry Triage Hub | Business Automation & Integration</title>
<style>
  :root { --bg:#0f172a; --card:#1e293b; --line:#334155; --text:#f8fafc; --muted:#94a3b8; --accent:#38bdf8; --ok:#22c55e; --warn:#f59e0b; --err:#ef4444; }
  * { box-sizing:border-box; }
  body { margin:0; font-family:system-ui,-apple-system,sans-serif; background:var(--bg); color:var(--text); line-height:1.5; }
  .wrap { max-width:960px; margin:0 auto; padding:28px 18px 60px; }
  .badge { display:inline-block; font-size:12px; padding:3px 10px; border-radius:999px; background:#0c4a6e; color:#bae6fd; margin-bottom:8px; }
  h1 { margin:0 0 6px; font-size:26px; }
  .sub { color:var(--muted); margin:0 0 22px; font-size:14px; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:18px; }
  @media (max-width:780px){ .grid { grid-template-columns:1fr; } }
  .card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:18px; }
  .presets { display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-bottom:14px; }
  button.preset { background:#0f172a; color:var(--text); border:1px solid var(--line); border-radius:8px; padding:8px 10px; text-align:left; cursor:pointer; font-size:12px; }
  button.preset:hover { border-color:var(--accent); }
  label { display:block; font-size:12px; color:var(--muted); margin:10px 0 4px; }
  input, textarea { width:100%; background:#0f172a; color:var(--text); border:1px solid var(--line); border-radius:8px; padding:10px; font-size:14px; font-family:inherit; }
  textarea { min-height:110px; resize:vertical; }
  .actions { display:flex; gap:10px; margin-top:14px; align-items:center; }
  button.primary { background:var(--accent); color:#0f172a; border:none; border-radius:8px; padding:10px 18px; font-weight:700; cursor:pointer; }
  button.primary:disabled { opacity:.5; cursor:wait; }
  .pill { display:inline-block; padding:2px 8px; border-radius:6px; font-size:12px; font-weight:600; margin-right:6px; }
  .p1 { background:#7f1d1d; color:#fecaca; } .p2 { background:#78350f; color:#fde68a; } .p3 { background:#1e3a8a; color:#bfdbfe; } .spam { background:#334155; color:#cbd5e1; }
  .box { background:#0f172a; border:1px solid var(--line); border-radius:8px; padding:12px; font-size:13px; white-space:pre-wrap; margin-top:10px; }
  a { color:var(--accent); }
  table { width:100%; border-collapse:collapse; font-size:13px; margin-top:10px; }
  th, td { text-align:left; padding:8px 6px; border-bottom:1px solid var(--line); }
  th { color:var(--muted); font-weight:600; }
</style>
</head>
<body>
<div class="wrap">
  <div class="badge">Business Automation &amp; Integration — Project 03</div>
  <h1>Support &amp; Inquiry Triage Hub</h1>
  <p class="sub">Webhook Ingestion &rarr; SQLite Idempotency &rarr; DeepSeek Extraction &amp; Multilingual Draft &rarr; Deterministic Routing &rarr; Notion + Slack Alerting &nbsp;|&nbsp; <a href="docs" target="_blank">API Docs (Swagger)</a></p>

  <div class="grid">
    <div class="card">
      <strong>1. Load a Realistic Inbound Scenario</strong>
      <div class="presets" style="margin-top:10px;">
        <button class="preset" onclick="loadPreset('p1')"><b>P1 Urgent Billing</b><br><span style="color:#94a3b8">Notion + Slack Alert</span></button>
        <button class="preset" onclick="loadPreset('sales')"><b>Enterprise Sales</b><br><span style="color:#94a3b8">Notion Only (2h SLA)</span></button>
        <button class="preset" onclick="loadPreset('es')"><b>Spanish Support</b><br><span style="color:#94a3b8">Auto Spanish Draft</span></button>
        <button class="preset" onclick="loadPreset('spam')"><b>Cold SEO Spam</b><br><span style="color:#94a3b8">Blocked at SQLite</span></button>
      </div>
      <label>Sender Email</label>
      <input id="sender" placeholder="client@company.com" />
      <label>Subject</label>
      <input id="subject" placeholder="Ticket subject..." />
      <label>Message Body</label>
      <textarea id="body" placeholder="Paste customer inquiry or support ticket..."></textarea>
      <div class="actions">
        <button id="submitBtn" class="primary" onclick="submitTicket()">Run Triage Pipeline</button>
        <span id="statusText" style="font-size:12px;color:#94a3b8;"></span>
      </div>
    </div>

    <div class="card">
      <strong>2. Routing Decision &amp; Auto-Draft Output</strong>
      <div id="resultArea" class="box" style="color:#94a3b8;">Select a preset and click "Run Triage Pipeline" to execute live against Notion &amp; Slack.</div>
    </div>
  </div>

  <div class="card" style="margin-top:18px;">
    <strong>3. Recent Audit Log (SQLite Idempotency Store)</strong>
    <div style="overflow-x:auto;">
      <table>
        <thead><tr><th>ID</th><th>Category</th><th>Priority</th><th>Route</th><th>Slack</th><th>Notion</th><th>Latency</th></tr></thead>
        <tbody id="recentBody"><tr><td colspan="7" style="color:#94a3b8;">Loading...</td></tr></tbody>
      </table>
    </div>
  </div>
</div>

<script>
const PRESETS = {
  p1: {
    sender: "finance@northstar-saas.io",
    subject: "URGENT: Charged twice on Invoice #8841 and API access suspended",
    body: "Hi team, our corporate card was charged $2,400 twice this morning and our production webhooks just started returning 402 Payment Required. Our checkout flow is down. Please fix immediately!"
  },
  sales: {
    sender: "elena.ross@meridianlogistics.com",
    subject: "Annual Enterprise Plan for 45 seats + SSO inquiry",
    body: "Hello, we are migrating our operations team of 45 users next month. Could you share annual enterprise pricing, SOC2 documentation, and whether custom Slack/Notion integrations are included?"
  },
  es: {
    sender: "carlos.mendez@tienda-sur.es",
    subject: "Consulta sobre factura y cambio de plan",
    body: "Hola equipo, queremos bajar nuestro plan de Pro a Starter a partir del proximo ciclo de facturacion y descargar la factura de noviembre con nuestro NIF. Gracias!"
  },
  spam: {
    sender: "growth@backlink-boosters-99.xyz",
    subject: "Rank #1 on Google in 7 days - Guaranteed SEO Backlinks",
    body: "Dear Sir/Madam, we sell 500 high-DA guest posts and cheap SEO backlinks for only $49. Reply now for 50% discount!"
  }
};

function loadPreset(key) {
  const p = PRESETS[key];
  document.getElementById("sender").value = p.sender;
  document.getElementById("subject").value = p.subject;
  document.getElementById("body").value = p.body;
}

async function submitTicket() {
  const btn = document.getElementById("submitBtn");
  const status = document.getElementById("statusText");
  const out = document.getElementById("resultArea");
  const payload = {
    sender: document.getElementById("sender").value.trim(),
    subject: document.getElementById("subject").value.trim(),
    body: document.getElementById("body").value.trim()
  };
  if (!payload.sender || !payload.subject || !payload.body) {
    status.textContent = "Please fill all fields.";
    return;
  }
  btn.disabled = true;
  status.textContent = "Processing (DeepSeek + Notion/Slack)...";
  try {
    const res = await fetch("api/demo", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) {
      out.innerHTML = `<span style="color:#ef4444;">Error ${res.status}: ${data.detail || "Request failed"}</span>`;
    } else {
      const r = data.record;
      const dupBadge = data.duplicate ? `<span class="pill spam">DUPLICATE BLOCKED (0 API CALLS)</span>` : `<span class="pill ${r.priority.toLowerCase()}">${r.priority}</span>`;
      const notionHtml = r.notion_url ? `<a href="${r.notion_url}" target="_blank">Open Created Notion Page &rarr;</a>` : "Skipped (Spam Filtered)";
      out.innerHTML = `${dupBadge}<span class="pill spam">${r.category}</span><span class="pill spam">SLA: ${r.sla}</span>\n\n` +
        `<b>Route:</b> ${r.route}\n` +
        `<b>Language:</b> ${r.language} | <b>Sentiment:</b> ${r.sentiment}\n` +
        `<b>Notion:</b> ${notionHtml}\n` +
        `<b>Slack Alert:</b> ${r.slack_sent ? "Sent to #triage-alerts" : "Suppressed (No alert fatigue)"}\n` +
        `<b>Summary:</b> ${r.summary}\n\n` +
        `<b>Auto-Reply Draft (${r.language}):</b>\n${r.reply_draft || "(None - dropped as spam)"}`;
      loadRecent();
    }
  } catch (err) {
    out.textContent = "Network error: " + err;
  } finally {
    btn.disabled = false;
    status.textContent = "";
  }
}

async function loadRecent() {
  const res = await fetch("api/recent");
  const data = await res.json();
  const tbody = document.getElementById("recentBody");
  if (!data.items || !data.items.length) {
    tbody.innerHTML = `<tr><td colspan="7" style="color:#94a3b8;">No tickets processed yet.</td></tr>`;
    return;
  }
  tbody.innerHTML = data.items.map(r => `<tr>
    <td>#${r.id}</td>
    <td>${r.category}</td>
    <td>${r.priority}</td>
    <td>${r.route}</td>
    <td>${r.slack_sent ? "Yes" : "No"}</td>
    <td>${r.notion_url ? `<a href="${r.notion_url}" target="_blank">View</a>` : "-"}</td>
    <td>${r.latency_ms} ms</td>
  </tr>`).join("");
}

loadPreset("p1");
loadRecent();
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def demo_page() -> str:
    return DEMO_HTML
