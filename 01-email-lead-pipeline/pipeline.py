import os
import hmac
import json
import time
import sqlite3
import requests
from flask import Flask, request, jsonify, Response
from dotenv import load_dotenv

load_dotenv()

APP_ID = os.getenv("FEISHU_APP_ID")
APP_SECRET = os.getenv("FEISHU_APP_SECRET")
APP_TOKEN = os.getenv("FEISHU_APP_TOKEN")
TABLE_ID = os.getenv("FEISHU_TABLE_ID")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")
FEISHU_BOT_WEBHOOK = os.getenv("FEISHU_BOT_WEBHOOK")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET")

missing = [k for k, v in {
    "FEISHU_APP_ID": APP_ID,
    "FEISHU_APP_SECRET": APP_SECRET,
    "FEISHU_APP_TOKEN": APP_TOKEN,
    "FEISHU_TABLE_ID": TABLE_ID,
    "DEEPSEEK_API_KEY": DEEPSEEK_API_KEY,
    "FEISHU_BOT_WEBHOOK": FEISHU_BOT_WEBHOOK,
    "WEBHOOK_SECRET": WEBHOOK_SECRET,
}.items() if not v]

if missing:
    raise RuntimeError(f"缺少环境变量，请检查 .env: {missing}")

app = Flask(__name__)
DB_PATH = "processed_events.db"
token_cache = {"token": None, "expires_at": 0}


def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_events (
                event_id TEXT PRIMARY KEY,
                record_id TEXT,
                created_at REAL
            )
            """
        )


def is_duplicate(event_id: str) -> bool:
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT 1 FROM processed_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
    return row is not None


def mark_processed(event_id: str, record_id: str):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO processed_events (event_id, record_id, created_at) VALUES (?, ?, ?)",
            (event_id, record_id, time.time()),
        )


def send_feishu_bot_alert(text: str):
    try:
        resp = requests.post(
            FEISHU_BOT_WEBHOOK,
            json={"msg_type": "text", "content": {"text": text}},
            timeout=10,
        )
        data = resp.json()
        if data.get("code") != 0:
            print(f"[机器人推送失败] {data}")
        else:
            print("[机器人推送成功] 已发送群通知")
    except Exception as e:
        print(f"[机器人网络异常] {e}")


def extract_lead_with_deepseek(raw_text: str) -> dict:
    url = "https://api.deepseek.com/chat/completions"
    headers = {
        "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
        "Content-Type": "application/json",
    }
    system_prompt = """你是外贸与商业线索结构化提取引擎。请从用户提供的杂乱邮件或聊天原文中提取信息，必须严格输出合法 JSON 对象，不要包含任何额外解释。
输出 JSON 格式示例：
{
  "customer_name": "客户姓名或称呼，未提及则填 未知客户",
  "contact_email": "纯小写邮箱地址，未提及则填 未提供",
  "deal_value_usd": 4500.0,
  "intent_level": "高",
  "ai_summary": "用一句简洁中文总结客户要买什么、数量及核心诉求"
}
提取规则：
1. deal_value_usd 必须是纯数字（美元金额），如原文写 4.5k USD 则转为 4500.0，如写人民币则按 7.2 粗略换算为美元，未提及预算填 0。
2. intent_level 只能是 "高"、"中"、"低" 三选一（有明确采购量/预算/急单选"高"，正常询价选"中"，纯闲聊或垃圾推销选"低"）。"""

    payload = {
        "model": "deepseek-flash",
        "thinking": {"type": "disabled"},
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": raw_text},
        ],
    }

    resp = requests.post(url, headers=headers, json=payload, timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(f"DeepSeek 接口报错 HTTP {resp.status_code}: {resp.text[:500]}")

    body = resp.json()
    content = body["choices"][0]["message"]["content"]
    parsed = json.loads(content)

    raw_amount = parsed.get("deal_value_usd", 0)
    try:
        amount = float(str(raw_amount).replace("$", "").replace(",", "").strip()) if raw_amount is not None else 0.0
    except ValueError:
        amount = 0.0

    intent = str(parsed.get("intent_level") or "中").strip()
    if intent not in ("高", "中", "低"):
        intent = "中"

    return {
        "customer_name": str(parsed.get("customer_name") or "未知客户").strip(),
        "contact_email": str(parsed.get("contact_email") or "未提供").strip().lower(),
        "deal_value_usd": round(amount, 2),
        "intent_level": intent,
        "ai_summary": str(parsed.get("ai_summary") or "").strip(),
    }


def get_feishu_token() -> str:
    now = time.time()
    if token_cache["token"] and now < token_cache["expires_at"]:
        return token_cache["token"]

    url = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
    resp = requests.post(
        url,
        json={"app_id": APP_ID, "app_secret": APP_SECRET},
        timeout=10,
    )
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"获取飞书 Token 失败: {data}")

    token = data["tenant_access_token"]
    expire = int(data.get("expire", 7200))
    token_cache["token"] = token
    token_cache["expires_at"] = now + expire - 300
    print("[鉴权] 已刷新飞书 tenant_access_token")
    return token


def write_to_feishu(fields: dict) -> dict:
    token = get_feishu_token()
    url = f"https://open.feishu.cn/open-apis/bitable/v1/apps/{APP_TOKEN}/tables/{TABLE_ID}/records"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
    }
    resp = requests.post(url, headers=headers, json={"fields": fields}, timeout=10)
    return resp.json()


@app.route("/health", methods=["GET"])
def health_check():
    return jsonify({"status": "ok", "service": "ai-lead-pipeline"}), 200


@app.route("/demo", methods=["GET"])
def demo_page():
    html = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>AI Inquiry Pipeline Test Console</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 560px; margin: 24px auto; padding: 0 16px; }
    label { display: block; margin-top: 12px; font-weight: 600; font-size: 14px; }
    input, textarea, button { width: 100%; box-sizing: border-box; margin-top: 6px; padding: 10px; font-size: 15px; }
    button { margin-top: 16px; background: #1677ff; color: #fff; border: none; border-radius: 6px; cursor: pointer; }
    pre { background: #111; color: #0f0; padding: 12px; border-radius: 6px; overflow-x: auto; font-size: 13px; }
  </style>
</head>
<body>
  <h2>AI Inquiry Pipeline Test Console</h2>
  <label>Webhook 密钥（X-Webhook-Secret）</label>
  <input id="secret" type="password" placeholder="输入 .env 里的 WEBHOOK_SECRET" />
  <label>事件编号（Event ID）</label>
  <input id="event_id" type="text" />
  <label>杂乱询盘原文</label>
  <textarea id="raw_text" rows="5">Hi, this is Alex from Toronto. We want 800 wireless chargers ASAP, budget around $6,400. Contact: alex@northsupply.ca</textarea>
  <button onclick="sendLead()">发送到 AI 集成管道</button>
  <pre id="out">等待发送...</pre>
  <script>
    document.getElementById("event_id").value = "mobile_" + Date.now();
    async function sendLead() {
      const out = document.getElementById("out");
      out.textContent = "处理中（DeepSeek 提取 + 飞书写表）...";
      try {
        const res = await fetch("/webhook", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Webhook-Secret": document.getElementById("secret").value.trim()
          },
          body: JSON.stringify({
            event_id: document.getElementById("event_id").value.trim(),
            raw_text: document.getElementById("raw_text").value.trim()
          })
        });
        const text = await res.text();
        out.textContent = "HTTP " + res.status + "\n" + text;
      } catch (e) {
        out.textContent = "请求失败: " + e;
      }
    }
  </script>
</body>
</html>"""
    return Response(html, mimetype="text/html; charset=utf-8")


@app.route("/webhook", methods=["POST"])
def handle_webhook():
    # 0. 安全门禁：先核对 X-Webhook-Secret，非法请求直接 401 拒绝
    provided_secret = request.headers.get("X-Webhook-Secret", "")
    if not hmac.compare_digest(provided_secret, WEBHOOK_SECRET):
        print("[安全拦截] X-Webhook-Secret 缺失或错误，已拒绝请求")
        return jsonify({"error": "Unauthorized: invalid X-Webhook-Secret"}), 401

    raw = request.get_json(silent=True)
    if not raw:
        return jsonify({"error": "无效的 JSON 数据"}), 400

    event_id = str(raw.get("event_id", "")).strip()
    raw_text = str(raw.get("raw_text", "")).strip()

    if not event_id or not raw_text:
        return jsonify({"error": "缺少必填字段 event_id 或 raw_text"}), 400

    # 1. 前置防重拦截
    if is_duplicate(event_id):
        print(f"[防重拦截] event_id={event_id} 已处理，跳过")
        return jsonify({"status": "duplicate_ignored", "event_id": event_id}), 200

    # 2. AI 结构化提取
    try:
        extracted = extract_lead_with_deepseek(raw_text)
        print(f"[AI 提取完成] {extracted}")
    except Exception as e:
        print(f"[AI 提取失败] {e}")
        send_feishu_bot_alert(f"⚠️ AI 提取异常告警\n事件编号：{event_id}\n错误详情：{e}")
        return jsonify({"status": "llm_error", "detail": str(e)}), 502

    extracted["event_id"] = event_id

    # 3. 写入飞书多维表格
    try:
        result = write_to_feishu(extracted)
    except Exception as e:
        print(f"[飞书网络异常] {e}")
        send_feishu_bot_alert(f"⚠️ 飞书网络异常告警\n事件编号：{event_id}\n错误详情：{e}")
        return jsonify({"status": "upstream_error", "detail": str(e)}), 502

    if result.get("code") != 0:
        print(f"[飞书写入失败] {result}")
        send_feishu_bot_alert(f"⚠️ 飞书写入失败告警\n事件编号：{event_id}\n返回详情：{result}")
        return jsonify({"status": "feishu_failed", "detail": result}), 502

    record_id = result["data"]["record"]["record_id"]
    mark_processed(event_id, record_id)
    print(f"[写入成功] event_id={event_id} -> record_id={record_id}")

    # 4. 条件路由：高意向或金额不低于 3000 美元时推送群通知
    notified = False
    if extracted["intent_level"] == "高" or extracted["deal_value_usd"] >= 5000:
        alert_msg = (
            f"🔥 发现高优商业线索（已自动落库）\n"
            f"客户名称：{extracted['customer_name']}\n"
            f"联系邮箱：{extracted['contact_email']}\n"
            f"预估金额：${extracted['deal_value_usd']:.2f}\n"
            f"意向等级：{extracted['intent_level']}\n"
            f"需求摘要：{extracted['ai_summary']}\n"
            f"事件编号：{event_id}"
        )
        send_feishu_bot_alert(alert_msg)
        notified = True
    else:
        print(f"[静默入库] event_id={event_id} 未达高优阈值，不发群通知")

    return jsonify({
        "status": "synced",
        "event_id": event_id,
        "record_id": record_id,
        "bot_notified": notified,
        "extracted": extracted,
    }), 200


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=5000, debug=False)