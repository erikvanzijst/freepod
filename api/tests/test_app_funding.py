"""Which apps may run, and stopping and starting them by it (app-funding)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlmodel import Session, select

from app import billing_worker
from app.config import CaelusSettings
from app.models import (
    AuditLogORM,
    BuildORM,
    CreditORM,
    DeploymentCreate,
    DeploymentORM,
    DeploymentReleaseORM,
    DeploymentStorageORM,
    DeploymentUpdate,
    NotificationORM,
    ProductTemplateVersionORM,
)
from app.models.core import DeploymentPowerORM, DeploymentReconcileJobORM, VarWrite
from app.services import billing, power
from app.services import deployments as deployment_service
from app.services import vars as vars_service
from app.services.billing import AppCost, may_run, preview
from app.services.errors import ConflictException, DeploymentInProgressException, HostnameException
from app.services.jobs import JobService
from app.services.reconcile import DeploymentReconciler
from tests.billing_fixtures import (  # noqa: F401  (fixtures)
    FEB,
    HOUR,
    JAN,
    account,
    add_account,
    add_app,
    billing_settings,
    emails,
    give_credit,
    seeded_catalog,
    seeded_rates,
    use,
)
from tests.conftest import ADMIN_EMAIL, auth_header, create_user
from tests.provisioner_utils import FakeProvisioner

pytestmark = pytest.mark.usefixtures("seeded_rates", "billing_settings")

DAY = timedelta(days=1)
NOW = datetime(2027, 1, 20, 12, 20)


def _enforce(session, user, now=NOW):
    done = billing.enforce(session, user_id=user.id, now=now)
    session.expire_all()
    return done


def _rows(session, app) -> list[DeploymentPowerORM]:
    session.expire_all()
    return list(
        session.exec(
            select(DeploymentPowerORM)
            .where(DeploymentPowerORM.deployment_id == app.id)
            .order_by(DeploymentPowerORM.id)
        )
    )


def _history(session, app) -> list[tuple[str, str]]:
    return [(row.state, row.reason) for row in _rows(session, app)]


def _open_jobs(session, app) -> list[DeploymentReconcileJobORM]:
    session.expire_all()
    return list(
        session.exec(
            select(DeploymentReconcileJobORM).where(
                DeploymentReconcileJobORM.deployment_id == app.id,
                DeploymentReconcileJobORM.status == "queued",
            )
        )
    )


def _finish(session, *apps, at=NOW, error=None) -> None:
    """What the reconciler leaves behind, `at` that moment."""
    for app in apps:
        for job in _open_jobs(session, app):
            job.status = "done"
        app = session.get(DeploymentORM, app.id)
        row = app.desired_power
        if row is not None and app.desired_power_id != app.applied_power_id:
            row = session.get(DeploymentPowerORM, row.id)
            row.started_at = row.ended_at = at
            row.error = error
            if error:
                app.desired_power_id = app.applied_power_id
            else:
                app.applied_power_id = row.id
        app.status = "error" if error else "ready"
        if not error:
            app.applied_release_id = app.desired_release_id
        session.commit()
    session.expire_all()


def _power(session, app, state, reason="manual", *, at=NOW - 5 * DAY) -> None:
    row = DeploymentPowerORM(deployment_id=app.id, state=state, reason=reason, created_at=at)
    session.add(row)
    session.flush()
    session.get(DeploymentORM, app.id).desired_power_id = row.id
    session.commit()
    _finish(session, app, at=at)


def _broken_deploy(session, app) -> DeploymentReleaseORM:
    """A second release that failed, while the first still runs."""
    session.get(ProductTemplateVersionORM, app.desired_template_id).values_schema_json = {
        "type": "object",
        "x-caelus-vars-additional": True,
        "properties": {"broken": {"type": "boolean"}, "image": {"type": "string"}},
    }
    release = DeploymentReleaseORM(
        id=uuid4(), number=2, deployment_id=app.id, template_id=app.desired_template_id,
        values_json={"broken": True}, started_at=JAN, ended_at=JAN, error="It crashed",
    )
    session.add(release)
    session.flush()
    app = session.get(DeploymentORM, app.id)
    app.desired_release_id = release.id
    app.user_values_json = {"broken": True}
    app.status, app.last_error = "error", "It crashed"
    session.commit()
    return release


def _releases(session, app) -> list[DeploymentReleaseORM]:
    session.expire_all()
    return list(
        session.exec(
            select(DeploymentReleaseORM)
            .where(DeploymentReleaseORM.deployment_id == app.id)
            .order_by(DeploymentReleaseORM.number)
        )
    )


@pytest.fixture
def wiki(db_session, account) -> DeploymentORM:
    """An app that the allowance covers, and that used all of it in January."""
    app = add_app(db_session, account, "Wiki")
    use(db_session, app, JAN, 200)
    return app


@pytest.fixture
def photos(db_session, account) -> DeploymentORM:
    """An app that needs credit, which the account doesn't have."""
    return add_app(db_session, account, "Photos", covered=False)


# ── What may run ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("january", "february", "balance", "paying", "runs"),
    [
        # Credit left
        ([], [(200, True), (99, False)], 100, False, "all"),
        ([], [(200, True), (100, False)], 100, False, "none"),
        # Only the allowance left
        ([], [(150, True), (80, False)], 0, False, "covered"),
        ([], [(199, True)], 0, False, "covered"),
        # Nothing left
        ([], [(200, True)], 0, False, "none"),
        ([], [(200, True), (500, False)], 0, True, "all"),
        # January isn't billed yet, and used the credit
        ([(100, False)], [], 100, False, "covered"),
        ([(99, False)], [], 100, False, "all"),
        # The 1st of a month
        ([(200, True)], [], 0, False, "covered"),
    ],
)
def test_what_is_left_decides(january, february, balance, paying, runs):
    def costs(apps):
        return [AppCost("App", None, uuid4(), covered, cents) for cents, covered in apps]

    result = preview(
        {JAN: costs(january), FEB: costs(february)},
        this_month=FEB, balance=balance, paying=paying, allowance_cents=200,
    )
    assert result.runs == runs


@pytest.mark.parametrize(
    ("runs", "covered", "uncovered"),
    [("all", True, True), ("covered", True, False), ("none", False, False)],
)
def test_which_apps_may_run(runs, covered, uncovered):
    assert (may_run(runs, covered=True), may_run(runs, covered=False)) == (covered, uncovered)


def test_the_maximum_number_of_apps_setting(monkeypatch, account):
    monkeypatch.delenv("CAELUS_FREE_MAX_APPS", raising=False)
    assert CaelusSettings(_env_file=None).free_max_apps == 3
    with pytest.raises(ValidationError):
        CaelusSettings(free_max_apps=0, _env_file=None)
    assert billing.max_apps(account) == 3
    account.mollie_customer_id = "cst_1"
    assert billing.max_apps(account) is None


# ── Holding and releasing ─────────────────────────────────────────────────


def test_without_credit_only_covered_apps_run(db_session, account, photos):
    wiki = add_app(db_session, account, "Wiki")
    use(db_session, wiki, JAN, 150)
    done = _enforce(db_session, account)
    assert (done.stopped, done.started) == (1, 0)
    assert _history(db_session, wiki) == []
    [row] = _rows(db_session, photos)
    assert (row.state, row.reason, row.actor_user_id, row.created_at) == ("stopped", "payment", None, NOW)
    assert len(_open_jobs(db_session, photos)) == 1
    assert len(_releases(db_session, photos)) == 1


def test_credit_keeps_everything_running(db_session, account, wiki, photos):
    give_credit(db_session, account, 1)
    assert _enforce(db_session, account).stopped == 0


def test_a_new_month_starts_what_the_allowance_covers(db_session, account, wiki, photos):
    assert _enforce(db_session, account).stopped == 2
    _finish(db_session, wiki, photos)
    done = _enforce(db_session, account, now=FEB + 20 * HOUR / 60)
    assert (done.stopped, done.started) == (0, 1)
    assert _history(db_session, wiki) == [("stopped", "payment"), ("running", "manual")]
    assert _history(db_session, photos) == [("stopped", "payment")]


def test_a_second_pass_changes_nothing(db_session, account, wiki, photos):
    _enforce(db_session, account)
    before = len(db_session.exec(select(NotificationORM)).all())
    for finished in (False, True):
        if finished:
            _finish(db_session, wiki, photos)
        done = _enforce(db_session, account, now=NOW + HOUR)
        assert (done.stopped, done.started, done.report.stopped, done.report.failed) == (0, 0, 0, [])
    assert len(_rows(db_session, wiki)) == len(_rows(db_session, photos)) == 1
    assert len(db_session.exec(select(NotificationORM)).all()) == before


def test_what_its_owner_stopped_stays_stopped(db_session, account, photos):
    _power(db_session, photos, "stopped")
    done = _enforce(db_session, account)
    assert (done.stopped, done.report.stopped) == (0, 0)
    _finish(db_session, photos)
    with pytest.raises(ConflictException) as refused:
        power.start_deployment(
            db_session, user_id=account.id, deployment_id=photos.id, actor_user_id=account.id
        )
    assert refused.value.code == "not_startable"

    give_credit(db_session, account, 500)
    assert _enforce(db_session, account).started == 0
    _finish(db_session, photos)
    assert _history(db_session, photos) == [
        ("stopped", "manual"), ("stopped", "payment"), ("stopped", "manual"),
    ]
    power.start_deployment(
        db_session, user_id=account.id, deployment_id=photos.id, actor_user_id=account.id
    )
    assert emails(db_session, "spending.apps_restarted") == []


@pytest.mark.parametrize("busy", ["provisioning", "deleting", "job", "maintenance", "failed delete", "never installed"])
def test_what_is_left_alone(db_session, account, photos, busy):
    if busy == "job":
        JobService(db_session).enqueue_job(deployment_id=photos.id, reason="update")
    elif busy == "maintenance":
        _power(db_session, photos, "stopped", "maintenance")
    elif busy == "failed delete":
        photos.status, photos.deleted_at = "error", NOW
    elif busy == "never installed":
        photos.status, photos.applied_release_id = "error", None
    else:
        photos.status = busy
    db_session.commit()
    before = _history(db_session, photos)
    assert _enforce(db_session, account).stopped == 0
    assert _history(db_session, photos) == before


def test_ending_maintenance_restores_a_hold(db_session, account, photos):
    _enforce(db_session, account)
    _finish(db_session, photos)
    power.begin_maintenance(db_session, deployment_id=photos.id)
    _finish(db_session, photos)
    give_credit(db_session, account, 500)
    assert _enforce(db_session, account).started == 0
    read = power.end_maintenance(db_session, deployment_id=photos.id)
    assert (read.power.desired, read.power.reason) == ("stopped", "payment")
    assert read.power.kept_until == (datetime.now(UTC) + 60 * DAY).date()
    _finish(db_session, photos)
    assert _enforce(db_session, account).started == 1


# ── Failed apps ───────────────────────────────────────────────────────────


@pytest.fixture
def reconcile(db_session, monkeypatch):
    monkeypatch.setattr(
        "app.services.reconcile.get_settings",
        lambda: CaelusSettings(domain="example.test", parking_host="parking", _env_file=None),
    )

    def run(app, fail=False) -> FakeProvisioner:
        provisioner = FakeProvisioner()
        if fail:
            provisioner.raise_on_upgrade = RuntimeError("no room")
        DeploymentReconciler(session=db_session, provisioner=provisioner).reconcile(app.id)
        for job in _open_jobs(db_session, app):
            job.status = "done"
        db_session.commit()
        db_session.expire_all()
        return provisioner

    return run


def _build(session, app) -> BuildORM:
    build = BuildORM(
        deployment_id=app.id, artifact_id="a", status="succeeded", job_id=uuid4().hex,
        image=f"{app.user_id}@sha256:{'a' * 64}", finished_at=JAN - 100 * DAY,
    )
    session.add(build)
    session.commit()
    return build


def test_a_failed_app_is_held_with_a_new_release(db_session, account, photos, reconcile, monkeypatch):
    failed = _broken_deploy(db_session, photos)
    build = _build(db_session, photos)
    failed.build_id = build.id
    failed.values_json = {"image": build.image}
    photos.user_values_json = {"image": build.image}
    vars_service.write_vars(
        db_session, deployment=photos, actor=account, entries={"LEVEL": VarWrite(value="debug")}
    )
    db_session.commit()

    def gone(*args, **kwargs):
        raise HostnameException("not_resolving")

    monkeypatch.setattr(deployment_service, "require_valid_hostname_for_deployment", gone)
    _enforce(db_session, account)
    first, failed, repeated = _releases(db_session, photos)
    assert (failed.error, failed.ended_at) == ("It crashed", JAN)
    assert repeated.number == 3
    assert (repeated.template_id, repeated.values_json, repeated.build_id) == (
        failed.template_id, {"image": build.image}, build.id,
    )
    assert list(vars_service.read_snapshot(db_session, repeated.id)) == ["LEVEL"]
    assert (photos.status, photos.desired_release_id, photos.last_error) == ("provisioning", repeated.id, None)
    assert len(_open_jobs(db_session, photos)) == 1

    provisioner = reconcile(photos)
    [helm] = [kwargs for name, kwargs in provisioner.calls if name == "helm_upgrade_install"]
    assert helm["render"] == "stopped"
    assert (photos.status, photos.power.applied, photos.applied_release_id) == ("ready", "stopped", repeated.id)
    assert _releases(db_session, photos)[1].error == "It crashed"


@pytest.mark.parametrize("error", ["stop", "start", "limit"])
def test_a_failed_change_without_a_release_needs_none(db_session, account, photos, error):
    if error == "start":
        _power(db_session, photos, "stopped")
    photos.status = "error"
    db_session.commit()
    _enforce(db_session, account)
    assert len(_releases(db_session, photos)) == 1
    assert _history(db_session, photos)[-1] == ("stopped", "payment")


def test_a_stop_that_keeps_failing(db_session, account, photos):
    admin = add_account(db_session, "admin@example.com", is_admin=True)
    assert admin
    assert _enforce(db_session, account).report.stopped == 1
    _finish(db_session, photos, at=NOW + HOUR / 60, error="no")

    seen = []
    for hours in range(1, 73):
        now = NOW + hours * HOUR
        done = _enforce(db_session, account, now=now)
        seen += [(hours, "stopped", done.stopped)] if done.stopped else []
        seen += [(hours, "failed", len(done.report.failed))] if done.report.failed else []
        assert done.report.stopped == 0
        if done.stopped:
            _finish(db_session, photos, at=now + HOUR / 60, error="no")
    assert seen == [(1, "failed", 1), (25, "stopped", 1), (50, "stopped", 1)]
    assert len(emails(db_session, "credit.used_up")) == 1


def test_a_failed_stop_is_tried_again_once_ready_without_an_email(db_session, account, photos):
    _enforce(db_session, account)
    _finish(db_session, photos, error="no")
    photos.status = "ready"
    db_session.commit()
    assert _enforce(db_session, account, now=NOW + HOUR).stopped == 1
    assert len(emails(db_session, "credit.used_up")) == 1


def test_a_stop_that_failed_in_an_earlier_month_is_announced_again(db_session, account, photos):
    _enforce(db_session, account)
    _finish(db_session, photos, error="no")
    photos.status = "ready"
    db_session.commit()
    done = _enforce(db_session, account, now=NOW + 50 * DAY)
    assert done.report.stopped == 1
    assert len(emails(db_session, "credit.used_up")) == 2


def test_a_start_that_keeps_failing(db_session, account, wiki):
    _enforce(db_session, account)
    _finish(db_session, wiki)
    first = FEB + HOUR / 3
    tries = []
    for hours in range(0, 72):
        now = first + hours * HOUR
        done = _enforce(db_session, account, now=now)
        if done.started:
            tries.append(hours)
            _finish(db_session, wiki, at=now + HOUR / 12, error="no room")
        assert len(done.report.failed) == (hours == 1)
        if done.report.failed:
            assert done.report.failed[0].did == "start"
    assert tries == [0, 25, 50]
    assert len(emails(db_session, "spending.apps_restarted")) == 1
    # It is still held as before.
    assert (wiki.power.desired, str(wiki.power.starts_again_at)) == ("stopped", "2027-02-01")


def test_a_repaired_app_starts_at_the_next_pass(db_session, account, wiki):
    _enforce(db_session, account)
    _finish(db_session, wiki)
    _enforce(db_session, account, now=FEB)
    _finish(db_session, wiki, at=FEB, error="it crashes")
    wiki.status = "ready"
    db_session.commit()
    assert _enforce(db_session, account, now=FEB + HOUR).started == 1


def test_failed_to_start_and_then_out_of_credit(db_session, account, photos):
    _enforce(db_session, account, now=datetime(2027, 1, 2, 12))
    _finish(db_session, photos, at=datetime(2027, 1, 2, 12))
    assert str(photos.power.kept_until) == "2027-03-03"
    give_credit(db_session, account, 500)
    granted = NOW
    _enforce(db_session, account, now=granted)
    _finish(db_session, photos, at=granted, error="no room")
    assert str(photos.power.kept_until) == "2027-03-03"

    db_session.add(CreditORM(user_id=account.id, amount_cents=-500, reason="Used"))
    db_session.commit()
    march = datetime(2027, 3, 10, 12)
    done = _enforce(db_session, account, now=march)
    assert done.report.stopped == 1
    _finish(db_session, photos, at=march)
    assert str(photos.power.kept_until) == "2027-05-09"
    assert len(emails(db_session, "credit.used_up")) == 2
    assert _enforce(db_session, account, now=march + HOUR).stopped == 0


def test_a_failed_start_is_repeated_with_the_reconciler(db_session, account, photos, reconcile):
    _broken_deploy(db_session, photos)
    _enforce(db_session, account)
    reconcile(photos)
    give_credit(db_session, account, 500)
    _enforce(db_session, account)
    assert len(_releases(db_session, photos)) == 3
    reconcile(photos, fail=True)
    assert (photos.status, photos.power.desired, photos.power.reason) == ("error", "stopped", "payment")


# ── Accounts ──────────────────────────────────────────────────────────────


def test_a_deleted_accounts_apps_are_held_without_an_email(db_session, account, photos):
    account.deleted_at = NOW
    db_session.commit()
    assert billing.accounts_with_apps(db_session) == [account.id]
    assert _enforce(db_session, account).stopped == 1
    assert db_session.exec(select(NotificationORM)).all() == []


def test_a_pass_handles_each_account_on_its_own(db_session, account, photos, monkeypatch):
    add_account(db_session, "admin@example.com", is_admin=True)
    noor = add_account(db_session, "noor@example.com")
    wiki = add_app(db_session, noor, "Wiki", covered=False)
    failing, real = account.id, billing.enforce

    def sometimes(session, *, user_id, now):
        if user_id == failing:
            raise RuntimeError("no")
        return real(session, user_id=user_id, now=now)

    monkeypatch.setattr(billing, "enforce", sometimes)
    result = billing_worker.run_pass(now=NOW)
    assert (result.stopped, result.started, result.accounts_failed) == (1, 0, 1)
    assert _history(db_session, wiki) == [("stopped", "payment")]
    assert _history(db_session, photos) == []
    [email] = emails(db_session, "admin.apps_stopped")
    assert email.subject == "1 app of noor@example.com has stopped"

    monkeypatch.setattr(billing, "enforce", real)
    result = billing_worker.run_pass(now=NOW + HOUR)
    assert (result.stopped, result.accounts_failed) == (1, 0)


def test_a_request_in_between_leaves_nothing_half_done(db_session, account, wiki, photos, monkeypatch):
    hold = power.hold

    def hold_then_lose(session, app, *, now):
        if app.id == max(wiki.id, photos.id, key=lambda i: i == photos.id):
            JobService(session).enqueue_job(deployment_id=app.id, reason="update")
        return hold(session, app, now=now)

    monkeypatch.setattr(power, "hold", hold_then_lose)
    with pytest.raises(DeploymentInProgressException):
        billing.enforce(db_session, user_id=account.id, now=NOW)
    db_session.rollback()
    assert _rows(db_session, wiki) == _rows(db_session, photos) == []
    assert db_session.exec(select(NotificationORM)).all() == []


# ── Granting credit ───────────────────────────────────────────────────────


def _grant(session, user, cents):
    return billing.grant_credit(session, user_id=user.id, cents=cents, reason="Here", actor_user_id=None)


def test_granting_credit_starts_apps_and_names_them(db_session, account, photos):
    blog = add_app(db_session, account, "My *blog*", covered=False, hostname=None)
    quiet = add_app(db_session, account, "Quiet", covered=False)
    _power(db_session, quiet, "stopped")
    _enforce(db_session, account)
    _finish(db_session, blog, photos, quiet)
    assert _grant(db_session, account, 500).credit_left_cents == 500
    assert [_history(db_session, app)[-1] for app in (blog, photos, quiet)] == [
        ("running", "manual"), ("running", "manual"), ("stopped", "manual"),
    ]
    [email] = emails(db_session, "credit.granted")
    assert "These apps are starting again:\n\n- My \\*blog\\*\n- Photos (" in email.body
    assert "Quiet" not in email.body
    _finish(db_session, blog, photos, quiet)
    _enforce(db_session, account, now=NOW + HOUR)
    assert emails(db_session, "spending.apps_restarted") == []


def test_a_grant_that_is_used_up_at_once_starts_nothing(db_session, account, photos):
    _enforce(db_session, account)
    _finish(db_session, photos)
    use(db_session, photos, datetime.now(UTC).replace(tzinfo=None, minute=0, second=0, microsecond=0), 300)
    assert _grant(db_session, account, 300).credit_left_cents == 0
    assert _history(db_session, photos) == [("stopped", "payment")]
    assert "starting again" not in emails(db_session, "credit.granted")[0].body


def test_a_grant_that_is_rolled_back_starts_nothing(db_session, account, photos, monkeypatch):
    _enforce(db_session, account)
    _finish(db_session, photos)

    def fail(*args, **kwargs):
        raise RuntimeError("no")

    monkeypatch.setattr(billing.notifications, "queue", fail)
    with pytest.raises(RuntimeError):
        _grant(db_session, account, 500)
    db_session.rollback()
    assert _history(db_session, photos) == [("stopped", "payment")]
    assert _open_jobs(db_session, photos) == []


# ── Adding apps ───────────────────────────────────────────────────────────


@pytest.fixture
def owner(client, db_session):
    from app.models import UserORM

    user = db_session.get(UserORM, create_user(client, "owner@example.com")["id"])
    for credit in db_session.exec(select(CreditORM)).all():
        db_session.delete(credit)
    db_session.commit()
    return user


@pytest.fixture
def product(client, db_session):
    from app.models import ProductORM

    product_id = client.post("/api/products", json={"name": "app", "description": "app"}).json()["id"]
    template_id = client.post(
        f"/api/products/{product_id}/templates",
        json={
            "chart_ref": "oci://example/chart", "chart_version": "1.0.0",
            "values_schema_json": {"type": "object", "additionalProperties": False, "properties": {}},
        },
    ).json()["id"]
    client.put(f"/api/products/{product_id}", json={"template_id": template_id})
    return db_session.get(ProductORM, product_id)


def _post(client, owner, product, headers=None):
    return client.post(
        f"/api/users/{owner.id}/deployments",
        json={"desired_template_id": product.template_id, "user_values_json": {}},
        headers=headers or auth_header("owner@example.com"),
    )


@pytest.mark.parametrize("by", ["owner@example.com", ADMIN_EMAIL])
def test_the_most_apps_an_account_can_have(client, db_session, owner, product, by):
    for _ in range(3):
        assert _post(client, owner, product).status_code == 201
    refused = _post(client, owner, product, auth_header(by))
    assert (refused.status_code, refused.json()) == (409, {
        "code": "too_many_apps",
        "detail": "An account can have 3 apps. Remove one to add another, or contact "
        "support@freepod.eu if you need more.",
    })
    app = db_session.exec(select(DeploymentORM)).first()
    app.status, app.deleted_at = "deleting", NOW
    db_session.commit()
    assert _post(client, owner, product).status_code == 201


def test_an_app_that_nothing_pays_for_is_refused(client, db_session, owner, product):
    now = datetime.now(UTC).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    product.free_allowance = False
    db_session.commit()
    refused = _post(client, owner, product)
    assert (refused.status_code, refused.json()) == (409, {
        "code": "nothing_pays",
        "detail": "You have no credit left, so this app can't be added. Contact "
        "support@freepod.eu if you'd like to use it.",
    })
    product.free_allowance = True
    db_session.commit()
    assert _post(client, owner, product).status_code == 201

    use(db_session, db_session.exec(select(DeploymentORM)).one(), now, 200)
    refused = _post(client, owner, product).json()
    month = (now.replace(day=1) + 32 * DAY).strftime("%B")
    assert refused == {
        "code": "nothing_pays",
        "detail": f"This month's free allowance is used up. You can add this app from {month} 1.",
    }
    give_credit(db_session, owner, 1)
    assert _post(client, owner, product).status_code == 201


def test_two_requests_for_the_last_place(client, test_database, db_session, owner, product):
    for _ in range(2):
        assert _post(client, owner, product).status_code == 201
    payload = {"user_id": owner.id, "desired_template_id": product.template_id, "user_values_json": {}}
    db_session.rollback()

    def add(_):
        with Session(test_database.engine) as session:
            try:
                deployment_service.create_deployment(session, payload=DeploymentCreate(**payload))
            except ConflictException as refused:
                return refused.code
            return "created"

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(add, range(2))) == ["created", "too_many_apps"]


def test_a_studio_gets_the_same_refusal(client, db_session, owner, product):
    for _ in range(3):
        assert _post(client, owner, product).status_code == 201
    studio = db_session.exec(select(DeploymentORM)).first()
    headers = {
        **auth_header("owner@example.com"),
        "X-Freepod-Credential": "bearer",
        "X-Freepod-Scope": "deployments:write git:write",
        "X-Freepod-Delegate": f"deployment:{studio.id}",
    }
    refused = _post(client, owner, product, headers)
    assert (refused.status_code, refused.json()["code"]) == (409, "too_many_apps")


# ── Deleting apps ─────────────────────────────────────────────────────────


def _held(session, app, days_ago: int) -> datetime:
    at = datetime.now(UTC).replace(tzinfo=None) - days_ago * DAY
    _power(session, app, "stopped", "payment", at=at)
    return at


@pytest.mark.parametrize("by", ["owner", "admin", "caelus"])
@pytest.mark.parametrize(("days_ago", "past"), [(60, False), (61, True)])
def test_deleting_an_app(db_session, account, photos, by, days_ago, past):
    admin = add_account(db_session, "admin@example.com", is_admin=True)
    _held(db_session, photos, days_ago)
    actor = {"owner": account.id, "admin": admin.id, "caelus": None}[by]
    deployment_service.delete_deployment(
        db_session, user_id=account.id, deployment_id=photos.id, actor_user_id=actor
    )
    entries = [
        (e.user_id, e.actor_user_id, e.action, e.detail) for e in db_session.exec(select(AuditLogORM))
    ]
    assert entries == (
        [] if by == "owner" else [(account.id, actor, "app.deleted", {"deployment_id": str(photos.id)})]
    )
    assert len(emails(db_session, "data.deleted")) == (past and by != "owner")


def test_an_administrator_deletes_through_the_api(client, db_session, owner):
    app = add_app(db_session, owner, "Photos", covered=False)
    _held(db_session, app, 61)
    url = f"/api/users/{owner.id}/deployments/{app.id}"
    assert client.delete(url, headers=auth_header(ADMIN_EMAIL)).status_code == 204
    [entry] = db_session.exec(select(AuditLogORM).where(AuditLogORM.action == "app.deleted")).all()
    assert entry.actor_user_id not in (None, owner.id)


# ── The API ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("credit", [0, 100, 20])
def test_the_read_agrees_with_the_check(db_session, account, credit):
    now = datetime.now(UTC).replace(tzinfo=None)
    wiki = add_app(db_session, account, "Wiki")
    photos = add_app(db_session, account, "Photos", covered=False)
    use(db_session, wiki, now.replace(minute=0, second=0, microsecond=0), 160)
    if credit:
        give_credit(db_session, account, 100)
    if credit == 20:
        use(db_session, photos, now.replace(minute=0, second=0, microsecond=0), 80)
    read = billing.read_billing(db_session, user_id=account.id, now=now)
    nearly = {0: "allowance", 100: None, 20: "credit"}[credit]
    assert (read.runs, read.nearly_used) == ("all" if credit else "covered", nearly)
    assert (read.apps, read.max_apps) == (2, 3)
    done = _enforce(db_session, account, now=now)
    assert done.stopped == (not credit)
    kinds = {n.kind for n in db_session.exec(select(NotificationORM))}
    assert ("allowance.warning" in kinds, "credit.warning" in kinds) == (nearly == "allowance", nearly == "credit")


def test_apps_past_their_date(db_session, account, photos, wiki):
    other = add_account(db_session, "noor@example.com", deleted_at=NOW)
    older = add_app(db_session, other, "Older", covered=False, hostname=None)
    held = datetime(2027, 1, 2, 14, 20)
    _power(db_session, photos, "stopped", "payment", at=held)
    _power(db_session, wiki, "stopped", "payment", at=held)
    _power(db_session, older, "stopped", "payment", at=held - DAY)
    for kind, size in (("disk", 100), ("database", 11)):
        db_session.add(DeploymentStorageORM(
            deployment_id=photos.id, kind=kind, used_bytes=size, measured_at=JAN))
    for key, sent in (
        ("2027-03-03:7", datetime(2027, 2, 24)), ("2027-03-03:1", datetime(2027, 3, 2)),
        ("2027-02-20:1", datetime(2027, 3, 9)), ("2027-03-03:30", None),
    ):
        db_session.add(NotificationORM(
            kind="data.deletion_warning", recipient_user_id=account.id, subject="s", body="b",
            reason="r", dedupe_key=key, sent_at=sent))
    db_session.commit()

    def names(now):
        return [a.name for a in billing.billing_overview(db_session, now=now).past_date]

    assert names(datetime(2027, 3, 3, 23, 59)) == ["Older"]
    past = billing.billing_overview(db_session, now=datetime(2027, 3, 4)).past_date
    assert [(a.name, a.reminded_at, a.stored_bytes, str(a.kept_until)) for a in past] == [
        ("Older", None, 0, "2027-03-02"),
        ("Photos", datetime(2027, 3, 2), 111, "2027-03-03"),
    ]
    assert past[1].stopped_at == held and past[1].email == account.email
    give_credit(db_session, account, 1)
    assert names(datetime(2027, 3, 4)) == ["Older"]


def test_update_of_a_held_app_keeps_it_stopped(db_session, account, photos):
    _enforce(db_session, account)
    _finish(db_session, photos)
    photos.desired_template.product.own_identity = True
    db_session.commit()
    read = deployment_service.update_deployment(
        db_session, DeploymentUpdate(id=photos.id, user_id=account.id, name="Pictures")
    )
    assert (read.power.desired, read.power.reason) == ("stopped", "payment")
