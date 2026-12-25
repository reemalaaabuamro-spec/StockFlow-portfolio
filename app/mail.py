"""Sending email. SMTP in the real application; a list in memory for the tests (MAIL_BACKEND=memory).

Nothing here stores a message: a confirmation or invitation code travels in the email and nowhere else.
"""

import logging
import os
import smtplib
import ssl
import time
from dataclasses import dataclass
from email.message import EmailMessage

log = logging.getLogger("stockflow.mail")


@dataclass
class Message:
    to: str
    subject: str
    body: str


sent: list[Message] = []  # what the memory backend "sent"


def configured() -> bool:
    """Without a mail server, or without the web page's address to put in the links, nothing is sent
    and nobody is confirmed automatically: the endpoints that need email answer 503."""
    if not os.environ.get("FRONTEND_ORIGIN"):
        return False
    return os.environ.get("MAIL_BACKEND") == "memory" or bool(os.environ.get("SMTP_HOST"))


def confirmation_skipped() -> bool:
    """Only the public demo sets this: it has no mail server, and keeps nothing (scripts/demo_server.py). Anyone can then
    use an address that is not theirs, so a real installation never sets it; with a mail server it does nothing."""
    return os.environ.get("DEMO_SKIP_CONFIRMATION") == "true" and not configured()


def web_address() -> str:
    return os.environ["FRONTEND_ORIGIN"].rstrip("/")


def send(message: Message) -> None:
    if os.environ.get("MAIL_BACKEND") == "memory":
        sent.append(message)
        return
    mail = EmailMessage()
    mail["From"] = os.environ.get("MAIL_FROM", "StockFlow <no-reply@stockflow.local>")
    mail["To"] = message.to
    mail["Subject"] = message.subject
    mail.set_content(message.body)
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "25")), timeout=10) as server:
        if os.environ.get("SMTP_STARTTLS") == "true":
            # Without a context Python accepts any certificate, and the password below would go to whoever answers.
            server.starttls(context=ssl.create_default_context())
        if os.environ.get("SMTP_USER"):
            server.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
        server.send_message(mail)


RETRY_AFTER = (2, 10)  # seconds. Short: the task holds a thread, and the page has a "Resend" button for longer outages


def _may_pass(error: Exception) -> bool:
    """No connection, or an answer that means "later" (4xx). A refused password or address stays refused."""
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return all(400 <= code < 500 for code, _ in error.recipients.values())
    if isinstance(error, smtplib.SMTPResponseException) and not isinstance(error, smtplib.SMTPConnectError):
        return 400 <= error.smtp_code < 500
    return isinstance(error, OSError) and not isinstance(error, ssl.SSLCertVerificationError)


def send_safely(message: Message) -> None:
    """For a background task: the answer has gone already, so a failure is tried again and then only logged. The log
    gets the kind of error, never the message, which holds a code."""
    for wait in (*RETRY_AFTER, None):
        try:
            return send(message)
        except Exception as error:  # noqa: BLE001 - any failure must stay inside the task
            if wait is None or not _may_pass(error):
                log.error("an email could not be sent (%s)", type(error).__name__)
                return
        time.sleep(wait)
