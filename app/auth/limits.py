"""Limits on how often something may be tried (ADR 0021). Counted in the database, so every API process shares them.

A window starts with the first try and ends after a fixed time, whatever happens in it. The table holds hashes, not
the addresses people typed.
"""

import hashlib
import os
import random
from datetime import timedelta
from math import ceil

from fastapi import HTTPException, Request
from sqlalchemy import case, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.auth.models import AttemptCount

LOGIN_WINDOW = timedelta(minutes=15)
LOGINS_PER_ADDRESS_AND_CLIENT = 10
# From any number of clients. High, because reaching it also keeps the owner out.
LOGINS_PER_ADDRESS = 100
LOGINS_PER_CLIENT = 100
MAIL_WINDOW = timedelta(hours=1)
MAILS_PER_CLIENT = 20  # registering, a new confirmation email, a forgotten password: each
INVITATION_WINDOW = timedelta(days=1)
INVITATIONS_PER_COMPANY = 50
COMPANIES_PER_PERSON = 5  # new ones, a day
CODES_PER_CLIENT = 20  # an hour, the assistant's access code
QUESTIONS_PER_PERSON = 30  # to the assistant, a day, from one client: visitors of the demo share its accounts
QUESTIONS_PER_COMPANY = 100


def client_of(request: Request) -> str:
    """The address the connection comes from. Behind a reverse proxy uvicorn must be told to trust it
    (--forwarded-allow-ips), else every visitor counts as one."""
    return request.client.host if request.client else "unknown"


def _key(*parts) -> str:
    return hashlib.sha256("\x00".join(map(str, parts)).encode()).hexdigest()


def _login_keys(email: str, client: str) -> tuple[str, str, str]:
    return _key("login-client", client), _key("login-pair", email, client), _key("login-address", email)


def _count(db: Session, limits: list[tuple[str, int]], window: timedelta) -> None:
    """Counts this try, and refuses it (429) over a limit. In one statement per limit, so tries at the same moment
    cannot all see the old number. Stops at the first refusal: a client that is already refused does not use up the
    limit of the address, which would keep its owner out."""
    if random.random() < 0.01:  # now and then, throw away what has ended; rows in use are left alone
        ended = select(AttemptCount.key).where(AttemptCount.resets_at <= func.now()).with_for_update(skip_locked=True)
        db.execute(delete(AttemptCount).where(AttemptCount.key.in_(ended)), execution_options={"synchronize_session": False})
        db.commit()
    wait = None
    for key, maximum in limits:
        ended = AttemptCount.resets_at <= func.now()
        statement = insert(AttemptCount).values(key=key, count=1, resets_at=func.now() + window)
        count, left = db.execute(
            statement.on_conflict_do_update(
                index_elements=["key"],
                set_={
                    "count": case((ended, 1), else_=AttemptCount.count + 1),
                    "resets_at": case((ended, statement.excluded.resets_at), else_=AttemptCount.resets_at),
                },
            ).returning(AttemptCount.count, func.extract("epoch", AttemptCount.resets_at - func.now()))
        ).one()
        if count > maximum:
            wait = max(ceil(left), 1)
            break
    db.commit()  # before the slow password check, and also when refused
    if wait is not None:
        minutes = ceil(wait / 60)
        raise HTTPException(
            429, f"Too many attempts. Try again in {minutes} minute{'' if minutes == 1 else 's'}.",
            headers={"Retry-After": str(wait)},
        )


def count_login(db: Session, email: str, request: Request) -> None:
    client, pair, address = _login_keys(email, client_of(request))
    _count(db, [(client, LOGINS_PER_CLIENT), (pair, LOGINS_PER_ADDRESS_AND_CLIENT), (address, LOGINS_PER_ADDRESS)],
           LOGIN_WINDOW)


def forget_logins(db: Session, email: str, request: Request) -> None:
    """After the right password. The client only gets this one try back: otherwise signing in to an account of one's
    own would clear the count of tries on others. The caller commits."""
    client, pair, address = _login_keys(email, client_of(request))
    db.execute(update(AttemptCount).where(AttemptCount.key == client, AttemptCount.count > 0).values(count=AttemptCount.count - 1))
    for key in (pair, address):  # the order in which _count locks them
        db.execute(delete(AttemptCount).where(AttemptCount.key == key))


def count_mail(db: Session, what: str, request: Request) -> None:
    _count(db, [(_key(what, client_of(request)), MAILS_PER_CLIENT)], MAIL_WINDOW)


def count_invitation(db: Session, organization_id: int) -> None:
    _count(db, [(_key("invitation", organization_id), INVITATIONS_PER_COMPANY)], INVITATION_WINDOW)


def count_company(db: Session, user_id: int) -> None:
    _count(db, [(_key("company", user_id), COMPANIES_PER_PERSON)], INVITATION_WINDOW)


def count_code(db: Session, request: Request) -> None:
    """Guesses of the assistant's access code, and right ones too."""
    _count(db, [(_key("assistant-code", client_of(request)), CODES_PER_CLIENT)], MAIL_WINDOW)


def count_question(db: Session, request: Request, user_id: int, organization_id: int) -> None:
    """Every question costs money or a part of the free allowance, and in the public demo anyone can make accounts and
    companies: so also a limit for the whole installation."""
    everyone = int(os.environ.get("ASSISTANT_QUESTIONS_PER_DAY", "100"))
    _count(db, [(_key("question-user", user_id, client_of(request)), QUESTIONS_PER_PERSON),
                (_key("question-company", organization_id), QUESTIONS_PER_COMPANY),
                (_key("question"), everyone)], INVITATION_WINDOW)
