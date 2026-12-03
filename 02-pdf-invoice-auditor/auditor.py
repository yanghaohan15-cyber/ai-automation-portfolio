import json
import os
import sys
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from pypdf import PdfReader
import requests

load_dotenv()

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
FEISHU_BOT_WEBHOOK = os.getenv("FEISHU_BOT_WEBHOOK", "")

app = Flask(__name__)

HTML_PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI PDF 发票算术核验</title>
<style>
body{font-family:system-ui,sans-serif;max-width:680px;margin:40px auto;padding:0 16px;color:#222}
.box{border:2px dashed #888;padding:24px;border-radius:8px;text-align:center;margin:20px 0}
button{background:#1677ff;color:#fff;border:none;padding:10px 24px;border-radius:6px;font-size:15px;cursor:pointer;margin-top:12px}
button:disabled{background:#aaa}
pre{background:#f5f5f5;padding:16px;border-radius:6px;overflow-x:auto;font-size:13px;line-height:1.5}
.pass{color:#16a34a;font-weight:bold} .mismatch{color:#dc2626;font-weight:bold}
</style>
</head>
<body>
<h2>PDF 报价单 / 发票 AI 算术核验</h2>
<p>上传 PDF 发票，系统自动提取明细并用代码复核总价；发现算术错误自动向飞书群告警。</p>
<div class="box">
  <input type="file" id="pdfFile" accept=".pdf"><br>
  <button id="btn" onclick="upload()">开始核验</button>
</div>
<div id="status"></div>
<pre id="out" style="display:none"></pre>
<script>
async function upload() {
  const f = document.getElementById('pdfFile').files[0];
  if (!f) return alert('请先选择一个 PDF 文件');
  const btn = document.getElementById('btn');
  const status = document.getElementById('status');
  const out = document.getElementById('out');
  btn.disabled = true; btn.innerText = 'AI 解析与核算中...';
  status.innerHTML = ''; out.style.display = 'none';
  const fd = new FormData(); fd.append('file', f);
  try {
    const r = await fetch('/audit', { method: 'POST', body: fd });
    const data = await r.json();
    status.innerHTML = data.audit_status === 'PASS'
      ? '<p class="pass">✅ 核验通过：票面总计与系统核算一致</p>'
      : '<p class="mismatch">🚨 核验异常（已推送飞书群告警）：存在算术差额</p>';
    out.textContent = JSON.stringify(data, null, 2);
    out.style.display = 'block';
  } catch (e) {
    status.innerHTML = '<p class="mismatch">请求失败: ' + e + '</p>';
  } finally {
    btn.disabled = false; btn.innerText = '开始核验';
  }
}
</script>
</body></html>"""


def extract_pdf_text(pdf_path: str) -> str:
    reader = PdfReader(pdf_path)
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n".join(pages).strip()


def extract_invoice_json(raw_text: str) -> dict:
    prompt = (
        "Extract invoice data from the text and return STRICT JSON only with keys: "
        "invoice_no (string), vendor (string), currency (string, e.g. USD), "
        "stated_total (float, the grand total printed on the invoice), "
        "items (array of objects with keys: name, qty (float), unit_price (float), line_total (float))."
    )
    resp = requests.post(
        "https://api.deepseek.com/chat/completions",
        headers={
            "Authorization": f"Bearer {DEEPSEEK_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": "deepseek-chat",
            "response_format": {"type": "json_object"},
            "temperature": 0,
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": raw_text[:6000]},
            ],
        },
        timeout=30,
    )
    resp.raise_for_status()
    return json.loads(resp.json()["choices"][0]["message"]["content"])


def audit_math(data: dict) -> dict:
    errors = []
    calc_total = 0.0
    for idx, item in enumerate(data.get("items", []), start=1):
        qty = float(item.get("qty", 0))
        price = float(item.get("unit_price", 0))
        line_stated = float(item.get("line_total", 0))
        line_calc = round(qty * price, 2)
        calc_total += line_calc
        if abs(line_calc - line_stated) > 0.01:
            errors.append(
                f"第{idx}行[{item.get('name')}]: {qty} x {price} = {line_calc}, 票面写 {line_stated}"
            )
    calc_total = round(calc_total, 2)
    stated_total = round(float(data.get("stated_total", 0)), 2)
    diff = round(stated_total - calc_total, 2)
    if abs(diff) > 0.01:
        errors.append(f"总价异常: 票面总计 {stated_total}, 实际累加 {calc_total}, 差额 {diff:+.2f}")
    return {
        "invoice_no": data.get("invoice_no", "UNKNOWN"),
        "vendor": data.get("vendor", "UNKNOWN"),
        "currency": data.get("currency", "USD"),
        "item_count": len(data.get("items", [])),
        "stated_total": stated_total,
        "calc_total": calc_total,
        "diff": diff,
        "audit_status": "PASS" if not errors else "MISMATCH",
        "errors": errors,
    }


def notify_feishu_mismatch(result: dict):
    if not FEISHU_BOT_WEBHOOK or result["audit_status"] == "PASS":
        return
    msg = (
        f"🚨 发票算术核验异常（拦截）\n"
        f"单号：{result['invoice_no']}\n"
        f"供应商：{result['vendor']}\n"
        f"票面总计：{result['currency']} {result['stated_total']:.2f}\n"
        f"系统核算：{result['currency']} {result['calc_total']:.2f}\n"
        f"差额：{result['diff']:+.2f}\n"
        f"异常明细：\n- " + "\n- ".join(result["errors"])
    )
    requests.post(
        FEISHU_BOT_WEBHOOK,
        json={"msg_type": "text", "content": {"text": msg}},
        timeout=10,
    )


def run_audit(pdf_path: str) -> dict:
    text = extract_pdf_text(pdf_path)
    extracted = extract_invoice_json(text)
    result = audit_math(extracted)
    if result["audit_status"] == "MISMATCH":
        notify_feishu_mismatch(result)
    return result


@app.route("/", methods=["GET"])
def index():
    return HTML_PAGE


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"service": "pdf-invoice-auditor", "status": "ok"})


@app.route("/audit", methods=["POST"])
def audit_endpoint():
    if "file" not in request.files:
        return jsonify({"error": "missing file"}), 400
    f = request.files["file"]
    tmp_path = f"/tmp/{os.path.basename(f.filename)}"
    f.save(tmp_path)
    try:
        return jsonify(run_audit(tmp_path))
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python auditor.py <pdf文件路径>")
        sys.exit(1)
    res = run_audit(sys.argv[1])
    print(json.dumps(res, ensure_ascii=False, indent=2))
