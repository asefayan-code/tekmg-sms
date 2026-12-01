import os
from xml.sax.saxutils import escape
from flask import Flask, request, Response

app = Flask(__name__)
FORWARD_TO = os.environ.get("FORWARD_TO", "")


@app.route("/")
def health():
    return "ok"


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
