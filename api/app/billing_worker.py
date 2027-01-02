"""The billing worker: once an hour until signalled, makes the bills that are due, stops
the apps that nothing pays for and starts those that may run again.

It keeps no state and has no retry logic: every pass finds what is still missing in the
database. No keyring verification at startup, as in the usage worker: it decrypts nothing.
"""

from __future__ import annotations

import logging
import os
import signal
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.db import session_scope
from app.services import admin_notices, billing

logger = logging.getLogger(__name__)

# By then the usage worker has recorded the previous hour.
PASS_AT_MINUTE = 20


@dataclass
class PassResult:
    """What one pass did."""

    bills_made: int = 0
    bills_failed: int = 0
    stopped: int = 0
    started: int = 0
    accounts_failed: int = 0


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def next_pass(now: datetime) -> datetime:
    """The first moment after `now` that a pass is due."""
    due = now.replace(minute=PASS_AT_MINUTE, second=0, microsecond=0)
    return due if due > now else due + timedelta(hours=1)


def run_pass(*, now: datetime) -> PassResult:
    """Make every bill that is due and tell administrators about the month, then stop and
    start each account's apps and tell administrators what stopped.

    Each bill and each account has a session of its own, and one that fails doesn't stop
    the others.
    """
    result = PassResult()
    with session_scope() as session:
        due = billing.bills_to_make(session, now=now)
    for bill in due:
        try:
            with session_scope() as session:
                result.bills_made += billing.make_bill(session, bill=bill)
        except Exception:
            logger.exception(
                "Bill failed; retrying next pass user_id=%s period_end=%s",
                bill.user_id,
                bill.period_end,
            )
            result.bills_failed += 1
    with session_scope() as session:
        billing.report_month(session, now=now)
        user_ids = billing.accounts_with_apps(session)
    reports = []
    for user_id in user_ids:
        try:
            with session_scope() as session:
                done = billing.enforce(session, user_id=user_id, now=now)
        except Exception:
            logger.exception("Checking an account failed; retrying next pass user_id=%s", user_id)
            result.accounts_failed += 1
        else:
            result.stopped += done.stopped
            result.started += done.started
            reports.append(done.report)
    with session_scope() as session:
        admin_notices.apps_stopped(session, reports)
        session.commit()
    logger.info(
        "Billing pass complete: made=%s failed=%s stopped=%s started=%s accounts_failed=%s",
        result.bills_made,
        result.bills_failed,
        result.stopped,
        result.started,
        result.accounts_failed,
    )
    return result


def run_billing_worker(*, emit: Any = None, max_passes: int | None = None) -> None:
    """Run a pass now, and then one every hour, until signalled.

    ``max_passes`` bounds the loop for tests and `--once`.
    """
    shutdown = False

    def _handle_signal(signum: int, frame: object) -> None:
        nonlocal shutdown
        shutdown = True
        logger.info("Caught signal %s, finishing pass then exiting (pid=%s)", signum, os.getpid())

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    logger.info("Billing worker started: a pass now and at %s past every hour", PASS_AT_MINUTE)
    passes = 0
    while not shutdown:
        try:
            result = run_pass(now=_utcnow())
        except Exception:
            logger.exception("Billing pass failed; retrying next pass")
        else:
            if emit is not None:
                emit(asdict(result))
        passes += 1
        if max_passes is not None and passes >= max_passes:
            break
        due = next_pass(_utcnow())
        while not shutdown and _utcnow() < due:
            time.sleep(1.0)

    logger.info("Billing worker stopped after %s pass(es)", passes)
