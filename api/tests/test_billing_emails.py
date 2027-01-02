"""When the emails about what keeps running are sent, and what they say (app-funding)."""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlmodel import select

from app import billing_worker
from app.models import CreditORM, NotificationORM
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
    give_credit,
    seeded_catalog,
    seeded_rates,
    use,
)
from tests.test_app_funding import NOW, _broken_deploy, _enforce, _finish, _power

pytestmark = pytest.mark.usefixtures("seeded_rates", "billing_settings")

SUPPORT = "[support@freepod.eu](mailto:support@freepod.eu)"


def _kinds(session) -> list[str]:
    return sorted(session.exec(select(NotificationORM.kind)).all())


def _app(session, user, name, **kwargs):
    return add_app(session, user, name, hostname=f"{name.lower()}.example.test", **kwargs)


def _address(name: str) -> str:
    return f"{name} ({name.lower()}\\.example\\.test)"


def _twice(session, user, now=NOW) -> None:
    """Check now and an hour later: nothing may be sent again."""
    _enforce(session, user, now=now)
    before = _kinds(session)
    _enforce(session, user, now=now + HOUR)
    assert _kinds(session) == before


# ── The allowance ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("used", "percent"), [(159, None), (160, 80), (163, 81), (199, 99), (200, None)]
)
def test_the_allowance_is_nearly_used(db_session, account, used, percent):
    use(db_session, _app(db_session, account, "Wiki"), JAN, used)
    _twice(db_session, account)
    sent = emails(db_session, "allowance.warning")
    assert len(sent) == (percent is not None)
    if percent:
        assert sent[0].subject == f"You've used {percent}% of this month's free allowance"


def test_the_allowance_warning(db_session, account):
    use(db_session, _app(db_session, account, "Wiki"), JAN, 163)
    add_app(db_session, account, "My *blog*", hostname=None)
    _power(db_session, add_app(db_session, account, "Stopped"), "stopped")
    _enforce(db_session, account)
    [email] = emails(db_session, "allowance.warning")
    assert email.body == (
        "Your apps have used **€1.63** of this month's **€2.00** free allowance:\n\n"
        f"- My \\*blog\\*\n- {_address('Wiki')}\n\n"
        "If it runs out, they stop until you get a new allowance on **February 1**. "
        "Your data is safe.\n\n"
        f"Do you need more this month? Let us know at {SUPPORT}."
    )
    assert (email.dedupe_key, email.action_label, email.action_url) == (
        "2027-01", "View your usage", "https://freepod.example/settings/usage",
    )


def test_no_allowance_warning_with_credit_or_without_running_apps(db_session, account):
    wiki = _app(db_session, account, "Wiki")
    use(db_session, wiki, JAN, 170)
    give_credit(db_session, account, 100)
    _enforce(db_session, account)
    assert _kinds(db_session) == []
    db_session.delete(db_session.exec(select(CreditORM)).one())
    db_session.commit()
    _power(db_session, wiki, "stopped")
    _enforce(db_session, account)
    assert _kinds(db_session) == []


def test_the_allowance_is_used_up(db_session, account):
    wiki, blog, quiet = (_app(db_session, account, n) for n in ("Wiki", "Blog", "Quiet"))
    use(db_session, wiki, JAN, 200)
    _power(db_session, quiet, "stopped")
    _twice(db_session, account)
    [email] = emails(db_session, "allowance.used_up")
    assert (email.subject, email.heading) == (
        "Your apps have stopped until February 1", "This month's free allowance is used up",
    )
    assert email.body == (
        "Your apps have used all of this month's **€2.00** free allowance, so they have stopped "
        f"for now:\n\n- {_address('Blog')}\n- {_address('Wiki')}\n\n"
        "They start again by themselves on **February 1**, when you get a new allowance. "
        "Your data is safe.\n\n"
        f"Can't wait until then? Let us know at {SUPPORT}."
    )
    assert blog


def test_no_email_when_the_owner_had_stopped_everything(db_session, account):
    wiki = _app(db_session, account, "Wiki")
    use(db_session, wiki, JAN, 200)
    _power(db_session, wiki, "stopped")
    _enforce(db_session, account)
    assert _kinds(db_session) == []


def test_an_allowance_for_some_products(db_session, account):
    other = add_account(db_session, "noor@example.com")
    _app(db_session, other, "Photos", covered=False)
    wiki = _app(db_session, account, "Wiki")
    use(db_session, wiki, JAN, 200)
    _enforce(db_session, account)
    [email] = emails(db_session, "allowance.used_up")
    assert email.body.startswith("The apps you build yourself have used all of")


# ── The credit ────────────────────────────────────────────────────────────


def _credit(session, user, granted: int, left: int, covered: int = 0) -> None:
    """An account with `left` of its credit, used by an app that no longer exists."""
    give_credit(session, user, granted)
    gone = add_app(session, user, "Gone", covered=False, deleted_at=NOW)
    use(session, gone, JAN, granted - left)
    if covered:
        use(session, add_app(session, user, "Gone too", deleted_at=NOW), JAN, covered)


@pytest.mark.parametrize(
    ("covered_used", "uncovered", "covered", "text"),
    [
        (0, ["Photos"], [], "When it runs out, Photos stops. Your data stays safe."),
        (0, ["Cloud", "Photos"], ["Wiki"],
         "When it runs out, Cloud and Photos stop. Your data stays safe.\n"
         "Wiki keeps running for as long as your free allowance of €2.00 a month covers it."),
        (0, ["Chat", "Cloud", "Photos"], ["Blog", "Wiki"],
         "When it runs out, Chat, Cloud and Photos stop. Your data stays safe.\n"
         "Blog and Wiki keep running for as long as your free allowance of €2.00 a month covers them."),
        (200, ["Photos"], ["Blog", "Wiki"],
         "When it runs out, Photos stops. Your data stays safe.\n"
         "Blog and Wiki stop too, until you get a new allowance on **February 1**."),
        (200, [], ["Wiki"],
         "When it runs out, your apps stop until you get a new allowance on **February 1**. "
         "Your data stays safe."),
    ],
)
def test_the_credit_warning(db_session, account, covered_used, uncovered, covered, text):
    _credit(db_session, account, 1000, 195, covered_used)
    for name in uncovered:
        _app(db_session, account, name, covered=False)
    for name in covered:
        _app(db_session, account, name)
    _twice(db_session, account)
    [email] = emails(db_session, "credit.warning")
    assert email.subject == "Your credit is almost used up"
    assert email.body == (
        f"You have **€1.95** left of your **€10.00** credit.\n\n{text}\n\n"
        f"Would you like to keep everything running? Let us know at {SUPPORT}."
    )
    assert email.action_url == "https://freepod.example/settings/billing"


def test_when_there_is_no_credit_warning(db_session, account):
    _credit(db_session, account, 1000, 201)
    photos = _app(db_session, account, "Photos", covered=False)
    _enforce(db_session, account)
    assert _kinds(db_session) == []

    use(db_session, photos, JAN, 101)
    photos.deleted_at = NOW
    _app(db_session, account, "Wiki")
    db_session.commit()
    _enforce(db_session, account)
    assert _kinds(db_session) == []


def test_an_app_that_was_never_installed_gets_no_warning(db_session, account):
    _credit(db_session, account, 1000, 195)
    never = _app(db_session, account, "Never", covered=False)
    never.status, never.applied_release_id = "error", None
    db_session.commit()
    _enforce(db_session, account)
    assert _kinds(db_session) == []


def test_the_credit_warning_once_per_grant(db_session, account):
    _credit(db_session, account, 1000, 0)
    photos = _app(db_session, account, "Photos", covered=False)
    give_credit(db_session, account, 200)
    _enforce(db_session, account)
    assert _kinds(db_session) == []
    use(db_session, photos, JAN, 160)
    _twice(db_session, account)
    give_credit(db_session, account, 500)
    _enforce(db_session, account)
    assert len(emails(db_session, "credit.warning")) == 1
    use(db_session, photos, JAN, 440)
    _twice(db_session, account)
    assert len(emails(db_session, "credit.warning")) == 2


KEPT = (
    "Your data is safe, and we keep it until **March 21, 2027**. After that, {their} eligible for "
    "deletion. We'll remind you well before then.\n\n"
    f"Would you like to keep using {{them}}? Let us know at {SUPPORT}."
)
ONE = {"their": "this app and its data become", "them": "it"}
MORE = {"their": "these apps and their data become", "them": "them"}
SOME = "Your credit is used up and some of your apps have stopped"
ALL = "Your credit is used up and your apps have stopped"


@pytest.mark.parametrize(
    ("used", "uncovered", "off", "covered", "subject", "body"),
    [
        (0, ["Photos"], [], [], ALL,
         f"Your credit has run out, so this app has stopped for now:\n\n- {_address('Photos')}\n\n"
         + KEPT.format(**ONE)),
        (0, ["Photos", "Vault"], ["Vault"], ["Wiki"], SOME,
         "Your credit has run out, so these apps have stopped for now:\n\n"
         f"- {_address('Photos')}\n- {_address('Vault')}, which you had already stopped\n\n"
         + KEPT.format(**MORE)
         + "\n\nWiki keeps running on your free allowance. If that runs out too, it stops until "
         "the 1st of the next month."),
        (200, ["Photos"], [], ["Blog", "Wiki"], ALL,
         f"Your credit has run out, so this app has stopped for now:\n\n- {_address('Photos')}\n\n"
         + KEPT.format(**ONE)
         + "\n\nBlog and Wiki have stopped too, until you get a new allowance on **February 1**."),
        (0, ["Photos", "Vault"], ["Photos", "Vault"], [], "Your credit is used up",
         "Your credit has run out. You had already stopped these apps, and they can't be started "
         f"without credit:\n\n- {_address('Photos')}\n- {_address('Vault')}\n\n"
         + KEPT.format(**MORE)),
        (200, ["Photos"], ["Photos"], ["Wiki"], ALL,
         "Your credit has run out. You had already stopped this app, and it can't be started "
         f"without credit:\n\n- {_address('Photos')}\n\n" + KEPT.format(**ONE)
         + "\n\nWiki has stopped, until you get a new allowance on **February 1**."),
    ],
)
def test_the_credit_is_used_up(db_session, account, used, uncovered, off, covered, subject, body):
    _credit(db_session, account, 1000, 0, used)
    apps = [_app(db_session, account, name, covered=False) for name in uncovered]
    for app in apps:
        if app.display_name in off:
            _power(db_session, app, "stopped")
    for name in covered:
        _app(db_session, account, name)
    _twice(db_session, account)
    [email] = emails(db_session, "credit.used_up")
    assert (email.subject, email.heading) == (subject, "Your credit is used up")
    assert email.body == body
    assert emails(db_session, "allowance.used_up") == []


def test_a_failed_app_is_in_the_same_email(db_session, account):
    photos, cloud = (_app(db_session, account, n, covered=False) for n in ("Photos", "Cloud"))
    _broken_deploy(db_session, cloud)
    _enforce(db_session, account)
    [email] = emails(db_session, "credit.used_up")
    assert f"- {_address('Cloud')}\n- {_address('Photos')}\n" in email.body


# ── Starting again ────────────────────────────────────────────────────────


def test_apps_start_again(db_session, account):
    apps = [_app(db_session, account, name) for name in ("Wiki", "Blog", "Quiet")]
    use(db_session, apps[0], JAN, 200)
    _power(db_session, apps[2], "stopped")
    _enforce(db_session, account)
    _finish(db_session, *apps)
    _twice(db_session, account, now=FEB + HOUR / 3)
    [email] = emails(db_session, "spending.apps_restarted")
    assert email.subject == "Your apps are running again"
    assert email.body == (
        f"These apps have started again:\n\n- {_address('Blog')}\n- {_address('Wiki')}\n\n"
        "Your free allowance for February is **€2.00**."
    )
    assert (email.action_label, email.action_url) == ("Open your dashboard", "https://freepod.example/")


def test_one_app_that_needs_credit_starts_again(db_session, account):
    photos = _app(db_session, account, "Photos", covered=False)
    _enforce(db_session, account)
    _finish(db_session, photos)
    give_credit(db_session, account, 500)
    _enforce(db_session, account)
    [email] = emails(db_session, "spending.apps_restarted")
    assert (email.subject, email.body) == (
        "Your app is running again", f"This app has started again:\n\n- {_address('Photos')}",
    )


# ── Reminders ─────────────────────────────────────────────────────────────


def test_the_three_reminders(db_session, account):
    apps = [_app(db_session, account, name, covered=False) for name in ("Photos", "Cloud")]
    held = datetime(2027, 1, 2, 14, 20)
    _enforce(db_session, account, now=held)
    _finish(db_session, *apps, at=held)
    sent = {}
    for hours in range(0, 64 * 24, 6):
        now = held + hours * HOUR
        before = len(emails(db_session, "data.deletion_warning"))
        _enforce(db_session, account, now=now)
        if len(emails(db_session, "data.deletion_warning")) > before:
            sent[now.date().isoformat()] = emails(db_session, "data.deletion_warning")[-1]
    assert [(day, e.dedupe_key) for day, e in sent.items()] == [
        ("2027-02-01", "2027-03-03:30"), ("2027-02-24", "2027-03-03:7"), ("2027-03-02", "2027-03-03:1"),
    ]
    email = sent["2027-02-01"]
    assert (email.subject, email.heading) == (
        "We keep your stopped apps until March 3", "Your apps can still be kept",
    )
    assert email.body == (
        "These apps are stopped, because your credit is used up:\n\n"
        f"- {_address('Cloud')}: kept until **March 3, 2027**\n"
        f"- {_address('Photos')}: kept until **March 3, 2027**\n\n"
        f"Your data is still safe, and you can keep it. Let us know at {SUPPORT} before then, and "
        "we'll look for a solution together.\n\n"
        "After that, the apps and their data become eligible for deletion. Once deleted, we can't "
        "bring them back."
    )


def test_one_reminder_after_the_worker_was_down(db_session, account):
    photos = _app(db_session, account, "Photos", covered=False)
    late = _app(db_session, account, "Late", covered=False)
    past = _app(db_session, account, "Past", covered=False)
    _power(db_session, photos, "stopped", "payment", at=datetime(2027, 1, 2))
    _power(db_session, late, "stopped", "payment", at=datetime(2027, 2, 20))
    _power(db_session, past, "stopped", "payment", at=datetime(2026, 12, 2))
    _enforce(db_session, account, now=datetime(2027, 2, 25, 12))
    [email] = emails(db_session, "data.deletion_warning")
    assert (email.dedupe_key, email.subject) == (
        "2027-03-03:7", "We keep your stopped apps until March 3",
    )
    assert email.body.index("Photos") < email.body.index("Late")
    assert "Past" not in email.body


def test_no_reminder_once_it_may_run(db_session, account):
    photos = _app(db_session, account, "Photos", covered=False)
    _power(db_session, photos, "stopped", "payment", at=datetime(2027, 1, 2))
    photos.status = "provisioning"
    give_credit(db_session, account, 500)
    _enforce(db_session, account, now=datetime(2027, 2, 25))
    assert emails(db_session, "data.deletion_warning") == []


# ── Deleted ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("others", [False, True])
def test_a_deleted_app(db_session, account, monkeypatch, others):
    from app.services import deployments

    photos = _app(db_session, account, "Photos", covered=False)
    if others:
        _app(db_session, account, "Wiki")
    _power(db_session, photos, "stopped", "payment", at=datetime(2027, 1, 2, 23))
    monkeypatch.setattr(billing, "_utcnow", lambda: datetime(2027, 3, 10))
    deployments.delete_deployment(
        db_session, user_id=account.id, deployment_id=photos.id, actor_user_id=None
    )
    [email] = emails(db_session, "data.deleted")
    assert email.subject == "Photos has been removed"
    assert email.body == (
        f"Your credit ran out, and {_address('Photos')} had been stopped since "
        "**January 2, 2027**. We kept it until **March 3, 2027**, and have now removed it and its "
        "data.\n\nWe can't bring it back, but your account"
        + (" and your other apps are" if others else " is")
        + " still here."
    )


# ── Administrators ────────────────────────────────────────────────────────


@pytest.fixture
def admin(db_session):
    return add_account(db_session, "admin@example.com", is_admin=True)


DID_YOU = (
    "Did you expect this? If not, check the free allowance and the prices. To start an account's "
    "apps again, grant it credit."
)


def test_apps_of_two_accounts(db_session, account, admin):
    noor = add_account(db_session, "noor@example.com")
    quiet = add_account(db_session, "quiet@example.com")
    for name in ("Wiki", "Blog"):
        use(db_session, _app(db_session, account, name), JAN, 100)
    _app(db_session, noor, "Photos", covered=False)
    _power(db_session, _app(db_session, quiet, "Off", covered=False), "stopped")
    billing_worker.run_pass(now=NOW)
    billing_worker.run_pass(now=NOW + HOUR)
    [email] = emails(db_session, "admin.apps_stopped")
    assert email.recipient_user_id == admin.id
    assert email.subject == "Apps of 2 accounts have stopped"
    assert email.body == (
        "The hourly check has stopped these apps, because nothing pays for them anymore:\n\n"
        "- **alex\\@example\\.com:** 2 apps, free allowance used up\n"
        "- **noor\\@example\\.com:** 1 app, credit used up\n\n" + DID_YOU
    )
    assert email.action_url == "https://freepod.example/admin/billing"


def test_an_app_that_failed(db_session, account, admin):
    photos = _app(db_session, account, "Photos", covered=False)
    billing_worker.run_pass(now=NOW)
    _finish(db_session, photos, at=NOW + HOUR / 60, error="no")
    for hours in (1, 2, 25, 26):
        billing_worker.run_pass(now=NOW + hours * HOUR)
        if hours == 25:
            _finish(db_session, photos, at=NOW + hours * HOUR + HOUR / 60, error="no")
    stopped, failed = emails(db_session, "admin.apps_stopped")
    assert stopped.subject == "1 app of alex@example.com has stopped"
    assert failed.subject == "Photos of alex@example.com didn't stop"
    assert failed.body == (
        "These apps failed to stop or start. They are tried again once a day:\n\n"
        "- Photos of **alex\\@example\\.com** (photos\\.example\\.test): didn't stop"
    )


def test_apps_that_failed_beside_one_that_stopped(db_session, account, admin):
    noor = add_account(db_session, "noor@example.com")
    wiki, blog = (_app(db_session, noor, name) for name in ("Wiki", "Blog"))
    use(db_session, wiki, JAN, 200)
    _enforce(db_session, noor)
    _finish(db_session, wiki, blog)
    _enforce(db_session, noor, now=FEB)
    _finish(db_session, wiki, blog, at=FEB + HOUR / 60, error="no room")
    billing_worker.run_pass(now=FEB + HOUR)
    [only_failed] = emails(db_session, "admin.apps_stopped")
    assert only_failed.subject == "2 apps didn't stop or start"
    assert only_failed.body.count("didn't start") == 2

    _app(db_session, account, "Photos", covered=False)
    billing_worker.run_pass(now=FEB + HOUR)
    both = emails(db_session, "admin.apps_stopped")[-1]
    assert both.subject == "1 app of alex@example.com has stopped"
    assert both.body.index("nothing pays") < both.body.index("failed to stop") < both.body.index(DID_YOU)


# ── The emails that were there ────────────────────────────────────────────


@pytest.mark.parametrize("later", [False, True])
def test_the_monthly_email_names_what_is_kept(db_session, account, monkeypatch, later):
    monkeypatch.setattr(billing, "_utcnow", lambda: datetime(2027, 2, 1, 1))
    wiki = _app(db_session, account, "Wiki")
    photos = _app(db_session, account, "Photos", covered=False)
    use(db_session, wiki, JAN, 200)
    _power(db_session, wiki, "stopped", "payment", at=datetime(2027, 1, 20))
    _power(db_session, photos, "stopped", "payment", at=datetime(2027, 1, 2))
    past = _app(db_session, account, "Past", covered=False)
    _power(db_session, past, "stopped", "payment", at=datetime(2026, 11, 2))
    if later:
        cloud = _app(db_session, account, "Cloud", covered=False)
        _power(db_session, cloud, "stopped", "payment", at=datetime(2027, 1, 9))
    billing.make_bill(db_session, bill=billing.BillKey(user_id=account.id, period_end=FEB))
    [email] = emails(db_session, "bill.nothing_due")
    sentence = (
        "Cloud and Photos are still stopped, because your credit is used up. We keep them until "
        "at least March 3, 2027."
        if later
        else "Photos is still stopped, because your credit is used up. We keep it until March 3, 2027."
    )
    assert f"€0.00** |\n\n{sentence}\n\nFreepod is free for now." in email.body


@pytest.mark.parametrize(("count", "line"), [(0, None), (1, "1 app"), (3, "3 apps")])
def test_the_summary_counts_apps_past_their_date(db_session, account, admin, count, line):
    use(db_session, _app(db_session, account, "Wiki"), JAN, 50)
    for i in range(count):
        app = _app(db_session, account, f"App{i}", covered=False)
        _power(db_session, app, "stopped", "payment", at=datetime(2026, 11, 2))
    complete(db_session, FEB)
    billing.make_bill(db_session, bill=billing.BillKey(user_id=account.id, period_end=FEB))
    billing.report_month(db_session, now=FEB + HOUR)
    [email] = emails(db_session, "admin.billing_summary")
    assert ("Kept past" in email.body) == bool(count)
    if count:
        assert email.body.endswith(f"- **Kept past their date:** {line}")

