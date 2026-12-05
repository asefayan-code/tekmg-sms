import os
import base64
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
<label>Your phone number *</label><input name="phone" type="tel" required maxlength="30">
<label>Equipment type *</label><input name="equipment" required maxlength="80" placeholder="Projector, receiver, camera lens...">
<label>Model *</label><input name="model" required maxlength="80">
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
    text = ("Quick request\n" + "Name: " + g("name", 80) + "\nPhone: " + g("phone", 30) +
            "\nEquipment: " + g("equipment", 80) + "\nModel: " + g("model", 80) +
            "\nIssue: " + g("issue", 500))
    print(text)
    send_sms(FORWARD_TO, text)
    return PAGE.replace("BODY", '<div class="msg">Thank you. We received your request and will contact you soon.</div>')


@app.route("/sms/inbound", methods=["POST"])
def inbound():
    sender = request.form.get("From", "unknown")
    body = request.form.get("Body", "")
    msg = escape("From " + sender + ": " + body)
    if FORWARD_TO:
        xml = '<?xml version="1.0" encoding="UTF-8"?><Response><Message to="' + FORWARD_TO + '">' + msg + "</Message></Response>"
    else:
        xml = '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
    return Response(xml, mimetype="text/xml")
