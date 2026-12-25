"""Sending email. SMTP in the real application; a list in memory for the tests (MAIL_BACKEND=memory).

Nothing here stores a message: a confirmation or invitation code travels in the email and nowhere else.
"""

import logging
import os
import smtplib
import ssl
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


def send_safely(message: Message) -> None:
    """For a background task: the answer has gone already, so a failure can only be logged. The log gets
    the kind of error, never the message, which holds a code."""
    try:
        send(message)
    except Exception as error:  # noqa: BLE001 - any failure must stay inside the task
        log.error("an email could not be sent (%s)", type(error).__name__)
