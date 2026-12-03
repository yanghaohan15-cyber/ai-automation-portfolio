import email
from email.header import decode_header
from email.utils import parseaddr
import hashlib
import html
import imaplib
import os
import re
import time
from dotenv import load_dotenv
import requests

load_dotenv()

IMAP_HOST = os.getenv("IMAP_HOST", "imap.gmail.com")
IMAP_PORT = int(os.getenv("IMAP_PORT", "993"))
IMAP_USER = os.getenv("IMAP_USER", "")
IMAP_PASS = os.getenv("IMAP_PASS", "")
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "30"))

PIPELINE_URL = "http://127.0.0.1:5000/webhook"
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")


def decode_mime_words(raw_val: str) -> str:
    if not raw_val:
        return ""
    parts = decode_header(raw_val)
    out = []
    for content, charset in parts:
        if isinstance(content, bytes):
            enc = charset or "utf-8"
            try:
                out.append(content.decode(enc, errors="replace"))
            except LookupError:
                out.append(content.decode("utf-8", errors="replace"))
        else:
            out.append(content)
    return "".join(out).strip()


def extract_plain_body(msg: email.message.Message) -> str:
    plain_parts, html_parts = [], []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if "attachment" in str(part.get("Content-Disposition", "")):
                continue
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                text = payload.decode(charset, errors="replace")
            except LookupError:
                text = payload.decode("utf-8", errors="replace")
            if ctype == "text/plain":
                plain_parts.append(text)
            elif ctype == "text/html":
                html_parts.append(text)
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            try:
                text = payload.decode(charset, errors="replace")
            except LookupError:
                text = payload.decode("utf-8", errors="replace")
            if msg.get_content_type() == "text/html":
                html_parts.append(text)
            else:
                plain_parts.append(text)
    if plain_parts:
        return "\n".join(plain_parts).strip()
    if html_parts:
        no_tags = re.sub(r"<[^>]+>", " ", "\n".join(html_parts))
        return re.sub(r"\s+", " ", html.unescape(no_tags)).strip()
    return ""


def get_max_uid() -> int:
    mail = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    try:
        mail.login(IMAP_USER, IMAP_PASS)
        mail.select("INBOX")
        status, data = mail.uid("search", None, "ALL")
        if status == "OK" and data and data[0]:
            uids = [int(u) for u in data[0].split()]
            return max(uids) if uids else 0
        return 0
    finally:
        try:
            mail.logout()
        except Exception:
            pass


def process_new_emails(last_uid: int) -> int:
    mail = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    try:
        mail.login(IMAP_USER, IMAP_PASS)
        mail.select("INBOX")
        status, data = mail.uid("search", None, f"UID {last_uid + 1}:*")
        if status != "OK" or not data or not data[0]:
            return last_uid

        new_uids = sorted(int(u) for u in data[0].split() if int(u) > last_uid)
        if not new_uids:
            return last_uid

        print(f"[巡检] 发现 {len(new_uids)} 封新邮件", flush=True)
        for uid in new_uids:
            res, msg_data = mail.uid("fetch", str(uid), "(BODY.PEEK[])")
            if res != "OK" or not msg_data or not msg_data[0]:
                continue
            raw_bytes = msg_data[0][1]
            msg = email.message_from_bytes(raw_bytes)
            subject = decode_mime_words(msg.get("Subject", "(无主题)"))
            sender_name, sender_addr = parseaddr(msg.get("From", ""))
            sender_name = decode_mime_words(sender_name)
            msg_id = (msg.get("Message-ID") or "").strip()
            if not msg_id:
                digest = hashlib.sha256(raw_bytes[:512]).hexdigest()[:16]
                msg_id = f"mail_{digest}"

            body = extract_plain_body(msg)
            raw_text = (
                f"Source: Email Inquiry\n"
                f"From: {sender_name} <{sender_addr}>\n"
                f"Subject: {subject}\n"
                f"Body:\n{body[:3000]}"
            )
            resp = requests.post(
                PIPELINE_URL,
                headers={
                    "Content-Type": "application/json",
                    "X-Webhook-Secret": WEBHOOK_SECRET,
                },
                json={"event_id": msg_id, "raw_text": raw_text},
                timeout=30,
            )
            if resp.status_code == 200:
                mail.uid("store", str(uid), "+FLAGS", "\\Seen")
                print(f"[投递成功] uid={uid} subject={subject!r} -> {resp.json()}", flush=True)
                last_uid = uid
            else:
                print(f"[投递异常] uid={uid} status={resp.status_code} body={resp.text}", flush=True)
                break
        return last_uid
    finally:
        try:
            mail.logout()
        except Exception:
            pass


if __name__ == "__main__":
    last_uid = get_max_uid()
    print(f"[启动] 仅监听新邮件模式已就绪: {IMAP_USER} (基线 UID={last_uid}，已跳过历史邮件)", flush=True)
    while True:
        try:
            last_uid = process_new_emails(last_uid)
        except Exception as exc:
            print(f"[巡检错误] {exc}", flush=True)
        time.sleep(POLL_INTERVAL)
