"""The billing worker: when it runs, and that one failing bill stops nothing else."""

from __future__ import annotations

import os
import signal
from datetime import datetime

import pytest
from sqlmodel import select

from app import billing_worker
from app.models import BillORM
from app.services import billing
from tests.billing_fixtures import (  # noqa: F401  (fixtures)
    FEB,
    HOUR,
    JAN,
    account,
    add_account,
    add_app,
    billing_settings,
    complete,
    emails,
    seeded_catalog,
    seeded_rates,
    use,
)

pytestmark = pytest.mark.usefixtures("seeded_rates", "billing_settings")


@pytest.mark.parametrize(
    ("now", "due"),
    [
        (datetime(2027, 2, 1, 0, 5), datetime(2027, 2, 1, 0, 20)),
        (datetime(2027, 2, 1, 0, 20), datetime(2027, 2, 1, 1, 20)),
        (datetime(2027, 1, 31, 23, 40, 9), datetime(2027, 2, 1, 0, 20)),
    ],
)
def test_the_next_pass_is_at_20_past(now, due):
    assert billing_worker.next_pass(now) == due


def test_a_failing_bill_does_not_stop_the_others(db_session, account, monkeypatch):
    other = add_account(db_session, "noor@example.com")
    failing, fine = account.id, other.id
    for user in (account, other):
        use(db_session, add_app(db_session, user, "App"), JAN, 10)
    complete(db_session, FEB)
    make_bill = billing.make_bill

    def sometimes(session, *, bill):
        if bill.user_id == failing:
            raise RuntimeError("no")
        return make_bill(session, bill=bill)

    monkeypatch.setattr(billing, "make_bill", sometimes)
    result = billing_worker.run_pass(now=FEB + HOUR)
    assert (result.bills_made, result.bills_failed) == (1, 1)
    assert db_session.exec(select(BillORM.user_id)).all() == [fine]

    monkeypatch.setattr(billing, "make_bill", make_bill)
    result = billing_worker.run_pass(now=FEB + 2 * HOUR)
    assert (result.bills_made, result.bills_failed) == (1, 0)
    assert set(db_session.exec(select(BillORM.user_id)).all()) == {failing, fine}
    assert len(emails(db_session, "bill.nothing_due")) == 2


class _Clock:
    """Time that only passes while the worker sleeps."""

    def __init__(self, monkeypatch, now: datetime):
        self.now = now
        monkeypatch.setattr(billing_worker, "_utcnow", lambda: self.now)
        monkeypatch.setattr(billing_worker.time, "sleep", self._sleep)

    def _sleep(self, _seconds: float) -> None:
        self.now += HOUR / 60


def test_a_pass_at_the_start_and_then_at_20_past(db_session, monkeypatch):
    _Clock(monkeypatch, datetime(2027, 2, 1, 0, 3))
    passes: list[datetime] = []
    result = billing_worker.PassResult()
    monkeypatch.setattr(billing_worker, "run_pass", lambda now: passes.append(now) or result)

    billing_worker.run_billing_worker(max_passes=3)

    assert [(p.hour, p.minute) for p in passes] == [(0, 3), (0, 20), (1, 20)]


def test_a_failing_pass_does_not_stop_the_worker(db_session, monkeypatch):
    _Clock(monkeypatch, FEB)
    passes = []

    def fail(now):
        passes.append(now)
        raise RuntimeError("no database")

    monkeypatch.setattr(billing_worker, "run_pass", fail)
    billing_worker.run_billing_worker(max_passes=2)
    assert len(passes) == 2


def test_sigterm_ends_it_after_the_pass(db_session, monkeypatch):
    handlers = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT)}
    finished = []

    def run_pass(now):
        os.kill(os.getpid(), signal.SIGTERM)
        finished.append(now)
        return billing_worker.PassResult()

    monkeypatch.setattr(billing_worker, "run_pass", run_pass)
    try:
        billing_worker.run_billing_worker()
    finally:
        for number, handler in handlers.items():
            signal.signal(number, handler)
    assert len(finished) == 1


def test_the_command_runs_one_pass(cli_runner, billing_settings):
    runner, cli_app = cli_runner
    result = runner.invoke(cli_app, ["billing-worker", "--once"])
    assert result.exit_code == 0, result.output
    assert "bills_made: 0\nbills_failed: 0" in result.output
