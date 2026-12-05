"""
notify.py  (Milestone 4 - Step 5)
Sends alert messages by email, SMS, Slack and Microsoft Teams.

SAFE BY DEFAULT: NOTIFY_MODE=simulate (the default) sends NOTHING. Each message is only recorded.
To really send, put NOTIFY_MODE=live in backend/.env AND fill in the settings of the channels you want:
  Email : SMTP_HOST, SMTP_PORT (587), SMTP_USER, SMTP_PASSWORD, EMAIL_FROM, ALERT_EMAIL_TO, SMTP_TLS (true/false)
  SMS   : TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM, ALERT_SMS_TO
  Slack : SLACK_WEBHOOK_URL
  Teams : TEAMS_WEBHOOK_URL
A channel without its settings is only simulated, even in live mode, and the result says why.
send() returns (status, detail, recipient) with status = "sent", "simulated" or "failed". It never raises.
"""
import base64
import json
import os
import smtplib
import urllib.parse
import urllib.request
from email.message import EmailMessage

from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).resolve().parent / ".env")


def cfg(name, default=""):
    return os.getenv(name, default).strip()


class Notifier:
    def __init__(self):
        self.mode = cfg("NOTIFY_MODE", "simulate").lower()
        self.live = self.mode == "live"

    # ---- which channels have their settings
    def missing(self, channel):
        need = {"email": ["SMTP_HOST", "EMAIL_FROM", "ALERT_EMAIL_TO"],
                "sms": ["TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM", "ALERT_SMS_TO"],
                "slack": ["SLACK_WEBHOOK_URL"], "teams": ["TEAMS_WEBHOOK_URL"]}[channel]
        return [n for n in need if not cfg(n)]

    @property
    def teams_configured(self):
        return not self.missing("teams")

    def recipient(self, channel):
        return {"email": cfg("ALERT_EMAIL_TO"), "sms": cfg("ALERT_SMS_TO"),
                "slack": "Slack channel (webhook)", "teams": "Teams channel (webhook)"}[channel] or "(not configured)"

    # ---- senders
    def _email(self, subject, body):
        msg = EmailMessage()
        msg["Subject"], msg["From"], msg["To"] = subject, cfg("EMAIL_FROM"), cfg("ALERT_EMAIL_TO")
        msg.set_content(body)
        with smtplib.SMTP(cfg("SMTP_HOST"), int(cfg("SMTP_PORT", "587") or 587), timeout=10) as s:
            if cfg("SMTP_TLS", "true").lower() in ("1", "true", "yes"):
                s.starttls()
            if cfg("SMTP_USER"):
                s.login(cfg("SMTP_USER"), cfg("SMTP_PASSWORD"))
            s.send_message(msg)

    def _webhook(self, url, subject, body):
        data = json.dumps({"text": f"*{subject}*\n{body}"}).encode()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            if not 200 <= r.status < 300:
                raise RuntimeError(f"HTTP {r.status}")

    def _sms(self, subject, body):
        base = cfg("TWILIO_API_BASE", "https://api.twilio.com").rstrip("/")
        sid = cfg("TWILIO_ACCOUNT_SID")
        data = urllib.parse.urlencode({"To": cfg("ALERT_SMS_TO"), "From": cfg("TWILIO_FROM"),
                                       "Body": f"{subject}. {body}"[:300]}).encode()
        req = urllib.request.Request(f"{base}/2010-04-01/Accounts/{sid}/Messages.json", data=data)
        token = base64.b64encode(f"{sid}:{cfg('TWILIO_AUTH_TOKEN')}".encode()).decode()
        req.add_header("Authorization", f"Basic {token}")
        with urllib.request.urlopen(req, timeout=10) as r:
            if not 200 <= r.status < 300:
                raise RuntimeError(f"HTTP {r.status}")

    def send(self, channel, subject, body):
        who = self.recipient(channel)
        if not self.live:
            return "simulated", "NOTIFY_MODE is simulate (nothing was sent)", who
        miss = self.missing(channel)
        if miss:
            return "simulated", "not sent: missing " + ", ".join(miss), who
        try:
            if channel == "email":
                self._email(subject, body)
            elif channel == "sms":
                self._sms(subject, body)
            else:
                self._webhook(cfg("SLACK_WEBHOOK_URL" if channel == "slack" else "TEAMS_WEBHOOK_URL"), subject, body)
            return "sent", "delivered to the service", who
        except Exception as e:
            return "failed", f"{type(e).__name__}: {str(e)[:100]}", who