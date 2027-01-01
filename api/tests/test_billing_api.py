"""Billing through the REST API and `caelus`: who may do what, and what they get."""

from __future__ import annotations

import pytest
import yaml
from sqlalchemy import event
from sqlmodel import select

from app.config import get_settings
from app.models import AuditLogORM, CreditORM, UserORM
from app.models.core import DeploymentPowerORM, _utcnow
from app.services import billing
from app.services.billing import BillKey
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
    give_credit,
    seeded_catalog,
    seeded_rates,
    use,
)
from tests.conftest import ADMIN_EMAIL, OTHER_AUTH_HEADER, auth_header

pytestmark = pytest.mark.usefixtures("seeded_rates", "billing_settings")

ALEX = auth_header("alex@example.com")


@pytest.fixture
def this_month(monkeypatch):
    """The real current month, with billing starting in it."""
    month, _ = billing.current_month()
    monkeypatch.setenv("CAELUS_BILLING_START", f"{month:%Y-%m-%d}")
    get_settings.cache_clear()
    return month


def test_reading_this_month(client, db_session, account, this_month):
    app = add_app(db_session, account, "Immich", hostname="photos.example.test")
    use(db_session, app, this_month, 61)
    url = f"/api/users/{account.id}/billing"

    own = client.get(url, headers=ALEX)
    assert own.status_code == 200, own.text
    body = own.json()
    assert body["lines"] == [
        {
            "description": "Immich",
            "hostname": "photos.example.test",
            "deployment_id": str(app.id),
            "net_cents": 61,
        },
        {
            "description": "Free allowance",
            "hostname": None,
            "deployment_id": None,
            "net_cents": -61,
        },
    ]
    assert (body["net_cents"], body["allowance_cents"], body["allowance_left_cents"]) == (0, 200, 139)
    assert client.get(url).json() == body  # an administrator


def test_listing_bills(client, db_session, account):
    url = f"/api/users/{account.id}/bills"
    assert client.get(url, headers=ALEX).json() == []

    use(db_session, add_app(db_session, account, "App"), JAN, 5)
    billing.make_bill(db_session, bill=BillKey(user_id=account.id, period_end=FEB))
    (bill,) = client.get(url, headers=ALEX).json()
    assert set(bill) == {"period_end", "lines", "net_cents"}
    assert bill["period_end"] == "2027-02-01T00:00:00"


@pytest.mark.parametrize("path", ["billing", "bills"])
def test_only_the_owner_and_administrators_read(client, account, path):
    assert client.get(f"/api/users/{account.id}/{path}", headers=OTHER_AUTH_HEADER).status_code == 403
    assert client.get(f"/api/users/9999/{path}").status_code == 404


def test_granting_credit(client, db_session, account):
    url = f"/api/users/{account.id}/credit"
    payload = {"amount_cents": 500, "reason": "Sorry"}

    assert client.post(url, json=payload, headers=ALEX).status_code == 403
    assert db_session.exec(select(CreditORM).where(CreditORM.user_id == account.id)).all() == []
    granted = client.post(url, json=payload)
    assert (granted.status_code, granted.json()) == (200, {"credit_left_cents": 500})
    admin = db_session.exec(select(UserORM.id).where(UserORM.email == ADMIN_EMAIL)).one()
    assert db_session.exec(select(AuditLogORM.actor_user_id)).one() == admin
    assert client.post("/api/users/9999/credit", json=payload).status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"amount_cents": 0, "reason": "x"},
        {"amount_cents": -500, "reason": "x"},
        {"amount_cents": 2**31, "reason": "x"},
        {"amount_cents": 500, "reason": "   "},
        {"amount_cents": 500, "reason": "x" * 201},
        {"amount_cents": 500},
        {"reason": "x"},
    ],
)
def test_invalid_grants(client, db_session, account, payload):
    assert client.post(f"/api/users/{account.id}/credit", json=payload).status_code == 422
    assert db_session.exec(select(CreditORM)).all() == []


def test_a_first_sign_in_starts_with_credit_once(client, db_session):
    for _ in range(2):
        me = client.get("/api/me", headers=auth_header("new@example.com")).json()
    credit = db_session.exec(select(CreditORM).where(CreditORM.user_id == me["id"])).all()
    assert [(c.amount_cents, c.reason) for c in credit] == [(1000, "Starting credit")]
    assert emails(db_session, "credit.granted") == []


def test_the_overview(client, db_session, account, this_month):
    give_credit(db_session, account, 100)
    gone = add_account(db_session, "gone@example.com", deleted_at=_utcnow())
    first = add_app(db_session, account, "First", covered=False)
    stopped = add_app(db_session, account, "Stopped")
    add_app(db_session, account, "Removed", deleted_at=_utcnow())
    power = DeploymentPowerORM(deployment_id=stopped.id, state="stopped", reason="manual")
    db_session.add(power)
    db_session.flush()
    stopped.desired_power_id = power.id
    db_session.commit()
    use(db_session, first, this_month, 30)

    assert client.get("/api/billing", headers=ALEX).status_code == 403
    overview = client.get("/api/billing").json()
    assert overview["last_month"] is None
    accounts = {a["email"]: a for a in overview["accounts"]}
    assert gone.email not in accounts
    assert accounts[account.email] == {
        "user_id": account.id,
        "email": account.email,
        "running": 1,
        "stopped": 1,
        "used_cents": 30,
        "credit_left_cents": 70,
    }
    assert accounts[ADMIN_EMAIL]["used_cents"] == 0


def test_the_overview_of_a_partly_billed_month(db_session, account):
    others = [add_account(db_session, f"u{i}@example.com") for i in range(2)]
    others[0].deleted_at = _utcnow()
    for user in (account, *others):
        use(db_session, add_app(db_session, user, "App"), JAN, 250)
    for user in (account, others[0]):
        billing.make_bill(db_session, bill=BillKey(user_id=user.id, period_end=FEB))

    complete(db_session, FEB - 2 * HOUR)

    month = billing.billing_overview(db_session, now=FEB + HOUR).last_month

    assert (month.period_end, month.bills, month.missing) == (FEB, 2, 1)
    assert [source.usage for source in month.behind] == ["CPU and memory usage"]
    assert (month.used_cents, month.allowance_cents, month.credit_cents) == (500, 400, 0)
    assert (month.not_charged_cents, month.not_charged_accounts) == (100, 2)

    complete(db_session, FEB)
    assert billing.billing_overview(db_session, now=FEB + HOUR).last_month.behind == []


def test_the_overview_takes_as_many_queries_for_more_accounts(test_database, db_session, account):
    def queries() -> int:
        seen = []
        listener = lambda *args: seen.append(args[2])  # noqa: E731
        event.listen(test_database.engine, "before_cursor_execute", listener)
        try:
            billing.billing_overview(db_session, now=FEB + HOUR)
        finally:
            event.remove(test_database.engine, "before_cursor_execute", listener)
        return len(seen)

    def populate(user):
        give_credit(db_session, user, 100)
        use(db_session, add_app(db_session, user, "App"), JAN, 10)
        use(db_session, add_app(db_session, user, "Other"), FEB, 10)
        db_session.expire_all()

    populate(account)
    few = queries()
    for i in range(5):
        populate(add_account(db_session, f"u{i}@example.com"))
    assert queries() == few


# ── caelus ────────────────────────────────────────────────────────────────


def _cli(cli_runner, *args: str, as_user: str = "alex@example.com"):
    runner, cli_app = cli_runner
    return runner.invoke(cli_app, ["--as-user", as_user, *args])


def test_the_commands_print_what_the_api_returns(cli_runner, client, db_session, account, this_month):
    use(db_session, add_app(db_session, account, "App"), this_month, 61)
    for command, path in (
        (["get-billing", str(account.id)], f"/api/users/{account.id}/billing"),
        (["list-bills", str(account.id)], f"/api/users/{account.id}/bills"),
        (["get-billing-overview"], "/api/billing"),
    ):
        result = _cli(cli_runner, *command, as_user=ADMIN_EMAIL)
        assert result.exit_code == 0, result.output
        assert yaml.safe_load(result.output) == client.get(path).json()
    assert _cli(cli_runner, "get-billing", str(account.id)).exit_code == 0
    assert _cli(cli_runner, "get-billing", "9999", as_user=ADMIN_EMAIL).exit_code == 1


def test_the_commands_refuse_others(cli_runner, db_session, account):
    other = add_account(db_session, "noor@example.com")
    grant = ["--amount-cents", "500", "--reason", "Please"]
    for command in (
        ["get-billing", str(other.id)],
        ["list-bills", str(other.id)],
        ["grant-credit", str(account.id), *grant],
        ["get-billing-overview"],
    ):
        result = _cli(cli_runner, *command)
        assert result.exit_code == 1
        assert "requires admin privileges" in result.output
    assert db_session.exec(select(CreditORM)).all() == []


def test_granting_credit_on_the_command_line(cli_runner, db_session, account):
    admin = add_account(db_session, "boss@example.com", is_admin=True)
    account_id, admin_id = account.id, admin.id

    def grant(cents: str):
        return _cli(
            cli_runner, "grant-credit", str(account_id), "--amount-cents", cents,
            "--reason", "Sorry for the outage", as_user="boss@example.com",
        )

    assert grant("0").exit_code == 1
    result = grant("500")
    assert result.exit_code == 0, result.output
    assert yaml.safe_load(result.output) == {"credit_left_cents": 500}
    log = db_session.exec(select(AuditLogORM)).one()
    assert (log.user_id, log.actor_user_id) == (account_id, admin_id)
    assert len(emails(db_session, "credit.granted")) == 1
