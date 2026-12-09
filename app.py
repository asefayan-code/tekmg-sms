import os
import re
import json
import hmac
import hashlib
import base64
import threading
import urllib.parse
import urllib.request
from html import escape as h
from xml.sax.saxutils import escape
from flask import Flask, request, Response

app = Flask(__name__)
FORWARD_TO = os.environ.get("FORWARD_TO", "")
TW_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
TW_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
TW_FROM = os.environ.get("TWILIO_FROM", "+19063393280")

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Quick Request - Tek Media Group</title>
<style>
body{font-family:Arial,sans-serif;background:#f4f5f7;margin:0;padding:16px}
.card{max-width:460px;margin:24px auto;background:#fff;padding:24px;border-radius:10px;box-shadow:0 2px 8px rgba(0,0,0,.12)}
h1{font-size:22px;margin:0 0 4px}p.sub{color:#555;margin:0 0 18px;font-size:14px}
label{display:block;font-weight:bold;font-size:14px;margin:14px 0 4px}
input,textarea{width:100%;box-sizing:border-box;padding:10px;font-size:16px;border:1px solid #bbb;border-radius:6px}
textarea{min-height:110px}
button{margin-top:20px;width:100%;padding:13px;font-size:17px;background:#0b5ed7;color:#fff;border:0;border-radius:6px}
.hp{position:absolute;left:-5000px}.msg{background:#e8f5e9;padding:14px;border-radius:6px}
</style></head><body><div class="card">
<h1>Quick Request</h1><p class="sub">Tek Media Group, Burbank CA. Tell us about your equipment and we will get back to you.</p>
BODY
</div></body></html>"""

FORM = """<form method="post" action="/quick">
<label>Your name</label><input name="name" maxlength="80">
<label>Phone number</label><input name="phone" type="tel" maxlength="30">
<label>Equipment type and model *</label><input name="equipment" required maxlength="120" placeholder="Projector, Epson 5050UB">
<label>Issue *</label><textarea name="issue" required maxlength="500"></textarea>
<div class="hp"><input name="website" tabindex="-1" autocomplete="off"></div>
<button type="submit">Send</button></form>"""


def send_sms(to, body):
    if not (TW_SID and TW_TOKEN and to):
        return False
    url = "https://api.twilio.com/2010-04-01/Accounts/" + TW_SID + "/Messages.json"
    data = urllib.parse.urlencode({"To": to, "From": TW_FROM, "Body": body}).encode()
    req = urllib.request.Request(url, data=data)
    auth = base64.b64encode((TW_SID + ":" + TW_TOKEN).encode()).decode()
    req.add_header("Authorization", "Basic " + auth)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return 200 <= r.status < 300
    except Exception as e:
        print("sms send failed:", e)
        return False


@app.route("/")
def health():
    return "ok"


@app.route("/quick", methods=["GET", "POST"])
def quick():
    if request.method == "GET":
        return PAGE.replace("BODY", FORM)
    f = request.form
    if f.get("website"):
        return PAGE.replace("BODY", '<div class="msg">Thank you.</div>')
    def g(k, n):
        return f.get(k, "").strip()[:n]
    text = ("Quick request\n" + "Name: " + g("name", 80) + "\nPhone: " + g("phone", 30) + "\nEquipment: " + g("equipment", 120) +
            "\nIssue: " + g("issue", 500))
    print(text)
    send_sms(FORWARD_TO, tag_lead(text, g("phone", 30)))
    return PAGE.replace("BODY", '<div class="msg">Thank you. We received your request and will contact you soon.</div>')


@app.route("/notify", methods=["POST"])
def notify():
    """Lets the tekmg site text the owner's cell (e.g. quick estimate requests with the issue)."""
    key = os.environ.get("NOTIFY_KEY", "")
    if not key or not hmac.compare_digest(key, request.headers.get("X-Notify-Key", "")):
        return Response("forbidden", status=403)
    text = ((request.get_json(silent=True) or {}).get("text") or "").strip()[:900]
    if not text:
        return Response("empty", status=400)
    m = re.search(r"^Contact:\s*(.+)$", text, re.M)
    text = tag_lead(text, m.group(1) if m else "")
    return Response("ok" if send_sms(FORWARD_TO, text) else "failed", status=200 if FORWARD_TO else 500)


# ---- two-way relay -------------------------------------------------------
# Customers text the business number; each text is forwarded to FORWARD_TO (the
# owner's cell) as "#N From +1...: message". The owner replies from that cell
# ("#N your message", or just the message to answer the latest customer) and the
# service sends it to that customer from the business number.
STATE_FILE = os.environ.get("RELAY_STATE_FILE", "/tmp/sms_relay_state.json")
MAX_CONTACTS = 50
_lock = threading.Lock()


def digits(num):
    return re.sub(r"\D", "", num or "")[-10:]


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            st = json.load(f)
        return {"next": int(st.get("next", 1)), "last": st.get("last"), "contacts": dict(st.get("contacts", {}))}
    except Exception:
        return {"next": 1, "last": None, "contacts": {}}


def save_state(st):
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(tmp, STATE_FILE)


def contact_id(st, number):
    """Same customer keeps the same #N; new customers get the next number."""
    for cid, num in st["contacts"].items():
        if num == number:
            return cid
    cid = str(st["next"])
    st["next"] = st["next"] % 99 + 1
    st["contacts"][cid] = number
    while len(st["contacts"]) > MAX_CONTACTS:
        st["contacts"].pop(next(iter(st["contacts"])))
    return cid


def valid_twilio_signature():
    """True only if Twilio signed this request. Needed before we act on a
    message that claims to come from the owner's cell."""
    if not TW_TOKEN:
        return False
    url = os.environ.get("PUBLIC_URL", "").rstrip("/") + "/sms/inbound" if os.environ.get("PUBLIC_URL") else \
        request.url.replace("http://", "https://", 1)
    data = url + "".join(k + request.form[k] for k in sorted(request.form))
    digest = hmac.new(TW_TOKEN.encode(), data.encode(), hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode()
    return hmac.compare_digest(expected, request.headers.get("X-Twilio-Signature", ""))


def twiml(msg=None, to=None):
    if not msg:
        body = ""
    else:
        body = "<Message" + (' to="' + escape(to) + '"' if to else "") + ">" + escape(msg) + "</Message>"
    return Response('<?xml version="1.0" encoding="UTF-8"?><Response>' + body + "</Response>", mimetype="text/xml")


def tag_lead(text, contact):
    """If the lead gave a phone number, give them a #N like a texting customer so
    the owner can reply from his cell and the reply goes to that number."""
    m = re.search(r"(?<![\w@.])(?:\+?1[\s.-]*)?\(?\d{3}\)?[\s.-]*\d{3}[\s.-]*\d{4}(?!\d)", contact or "")
    d = re.sub(r"\D", "", m.group(0)) if m else ""
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    if len(d) != 10:
        return text
    number = "+1" + d
    with _lock:
        st = load_state()
        cid = contact_id(st, number)
        st["last"] = cid
        save_state(st)
    return "#" + cid + " " + text + "\n(Reply with #" + cid + " or just reply to text " + number + ")"


@app.route("/sms/inbound", methods=["POST"])
def inbound():
    sender = request.form.get("From", "unknown")
    body = request.form.get("Body", "").strip()

    # Message from the owner's cell: relay it to a customer.
    if FORWARD_TO and digits(sender) == digits(FORWARD_TO):
        if not valid_twilio_signature():
            return Response("forbidden", status=403)
        m = re.match(r"^#(\d{1,2})\s+(.+)$", body, re.S)
        with _lock:
            st = load_state()
            if m:
                cid, text = m.group(1), m.group(2).strip()
            else:
                cid, text = st["last"], body
            number = st["contacts"].get(cid) if cid else None
        if not number:
            return twiml("No customer to reply to yet. Start your reply with the # number from the customer's text, for example: #3 Thanks!", FORWARD_TO)
        if not text:
            return twiml("Empty reply not sent.", FORWARD_TO)
        ok = send_sms(number, text)
        return twiml(("Sent to #" + cid + " " + number) if ok else ("FAILED to send to #" + cid + " " + number), FORWARD_TO)

    # Message from a customer: number them and forward to the owner's cell.
    if FORWARD_TO:
        with _lock:
            st = load_state()
            cid = contact_id(st, sender)
            st["last"] = cid
            save_state(st)
        return twiml("#" + cid + " From " + sender + ": " + body, FORWARD_TO)
    return twiml()
