"""Shared setup for the billing tests: accounts with apps that cost whole cents."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlmodel import select

from app.config import get_settings
from app.models import (
    CreditORM,
    DeploymentORM,
    NotificationORM,
    ProductORM,
    ProductTemplateVersionORM,
    UsageSubjectORM,
    UserORM,
)
from app.models.core import _utcnow
from app.services.usage import ledger
from app.services.usage.ledger import SampleRow
from tests.conftest import make_deployment_with_release
from tests.usage_fixtures import seeded_catalog, seeded_rates  # noqa: F401

JAN, FEB, MAR = datetime(2027, 1, 1), datetime(2027, 2, 1), datetime(2027, 3, 1)
HOUR = timedelta(hours=1)
# The rate of CPU in `TEST_RATES` is €0.01 per core-hour, so a core-hour is a cent.
CPU = "cpu_core_hours"
# What tells how far the containers' usage is recorded.
CONTAINERS = "network_receive_bytes"


@pytest.fixture
def billing_settings(monkeypatch):
    """The free allowance is €2, new accounts get €10, billing starts in January 2027."""
    for name, value in {
        "FREE_ALLOWANCE_CENTS": "200",
        "STARTING_CREDIT_CENTS": "1000",
        "BILLING_START": "2027-01-01",
        "BASE_URL": "https://freepod.example",
        "USAGE_TENANT_DB_NAMESPACE": "caelus-dev",
        "USAGE_BUCKET_NAMESPACE": "",
        "USAGE_VOLUME_NAMESPACE": "",
    }.items():
        monkeypatch.setenv(f"CAELUS_{name}", value)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def account(db_session) -> UserORM:
    return add_account(db_session, "alex@example.com")


def add_account(session, email: str, **kwargs) -> UserORM:
    user = UserORM(email=email, **kwargs)
    session.add(user)
    session.commit()
    return user


def add_app(
    session, user: UserORM, name: str, *, covered: bool = True, hostname: str | None = "", **kwargs
) -> DeploymentORM:
    """An app of a product of its own, which the allowance covers or not."""
    product = ProductORM(name=f"p-{uuid4().hex[:8]}", free_allowance=covered, created_at=_utcnow())
    session.add(product)
    session.flush()
    template = ProductTemplateVersionORM(
        product_id=product.id, chart_ref="oci://example/chart", chart_version="1.0.0"
    )
    session.add(template)
    session.flush()
    deployment = make_deployment_with_release(
        session,
        user_id=user.id,
        desired_template_id=template.id,
        name=f"rel-{uuid4().hex[:6]}",
        display_name=name,
        hostname=f"h{uuid4().hex[:6]}.example.test" if hostname == "" else hostname,
        namespace=f"ns-{uuid4().hex[:8]}",
        **{"status": "ready", **kwargs},
    )
    session.commit()
    deployment.applied_release_id = deployment.desired_release_id
    session.commit()
    return deployment


def use(
    session, app: DeploymentORM | None, when: datetime, value: str | int, metric: str = CPU
) -> None:
    """Record usage in the hour starting at `when`; without an app, the platform's own."""
    subject = UsageSubjectORM(
        kind="container",
        ref=uuid4().hex,
        namespace="ns",
        deployment_id=app.id if app is not None else None,
    )
    session.add(subject)
    session.flush()
    ledger.record_samples(
        session,
        [
            SampleRow(
                subject_id=subject.id,
                metric=metric,
                window_start=when,
                interval_seconds=3600,
                value=Decimal(value),
            )
        ],
        observed_at=when + HOUR,
    )
    session.commit()


def complete(session, until: datetime) -> None:
    """Record the last hour before `until` for the containers."""
    use(session, None, until - HOUR, 0, metric=CONTAINERS)


def give_credit(session, user: UserORM, cents: int) -> None:
    session.add(CreditORM(user_id=user.id, amount_cents=cents, reason="Test"))
    session.commit()


def emails(session, kind: str) -> list[NotificationORM]:
    return list(
        session.exec(
            select(NotificationORM)
            .where(NotificationORM.kind == kind)
            .order_by(NotificationORM.created_at)
        )
    )


def amounts(lines) -> list[tuple[str, int]]:
    return [(line.description, line.net_cents) for line in lines]
