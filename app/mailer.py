"""Tiny SMTP mailer (standard library only).

Without SMTP_HOST the app is in log-only mode: the message is logged and kept in OUTBOX (last 200)
so development and tests work with no mail server. send_email never raises; it returns a status.
"""
import logging
import smtplib
import ssl
from collections import deque
from email.message import EmailMessage
from app.core import config

log = logging.getLogger("careconnect.mail")
OUTBOX: deque = deque(maxlen=200)


def send_email(to: str, subject: str, text: str, html: str | None = None) -> tuple[str, str | None]:
    """Returns (status, error): SENT, LOGGED (no SMTP configured) or FAILED."""
    subject = " ".join(subject.split())  # no header injection via newlines
    if not config.SMTP_HOST:
        log.info("EMAIL (log-only) to=%s subject=%s", to, subject)
        OUTBOX.append({"to": to, "subject": subject, "text": text, "html": html})
        return "LOGGED", None
    try:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = config.SMTP_FROM, to, subject
        msg.set_content(text)
        if html:
            msg.add_alternative(html, subtype="html")
        ctx = ssl.create_default_context()
        if config.SMTP_SECURITY == "ssl":
            server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=10, context=ctx)
        else:
            server = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=10)
        with server:
            if config.SMTP_SECURITY == "starttls":
                server.starttls(context=ctx)
            if config.SMTP_USER:
                server.login(config.SMTP_USER, config.SMTP_PASSWORD)
            server.send_message(msg)
        return "SENT", None
    except Exception as e:  # network, auth, bad address ...
        log.warning("EMAIL failed to=%s: %s", to, e)
        return "FAILED", str(e)[:200]
