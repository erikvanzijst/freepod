"""The unsubscribe link in an email (notification-outbox: Recipients can
unsubscribe from a kind). No request here carries an identity."""

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.models import NotificationOptoutORM, NotificationORM, UserORM
from app.services import notifications

KIND = "access.invitation_accepted"
WHEN = "when someone accepts your invitation to an app"


@pytest.fixture
def user(db_session) -> UserORM:
    user = UserORM(email="ana@example.com")
    db_session.add(user)
    db_session.commit()
    return user


def _queue(session, kind=KIND, **recipient) -> str:
    notifications.queue(session, kind=kind, subject="Secret subject", body="b", reason="r", **recipient)
    session.commit()
    newest = select(NotificationORM.id).order_by(NotificationORM.created_at.desc())
    return str(session.exec(newest).first())


def _optouts(session) -> list[tuple[int, str]]:
    session.expire_all()
    return [(o.user_id, o.kind) for o in session.exec(select(NotificationOptoutORM))]


def test_opening_the_link_changes_nothing(client, db_session, user):
    link = _queue(db_session, user_id=user.id)
    response = client.get(f"/api/unsubscribe/{link}")
    assert response.status_code == 200
    assert response.json() == {"description": WHEN, "unsubscribed": False}
    assert _optouts(db_session) == []


def test_unsubscribe_and_undo(client, db_session, user):
    link = _queue(db_session, user_id=user.id)
    for _ in range(2):
        response = client.put(f"/api/unsubscribe/{link}", json={"unsubscribed": True})
        assert response.json() == {"description": WHEN, "unsubscribed": True}
    assert _optouts(db_session) == [(user.id, KIND)]
    # The choice is the recipient's, so a link from another email of the kind shows it too.
    other = _queue(db_session, user_id=user.id)
    assert client.get(f"/api/unsubscribe/{other}").json()["unsubscribed"] is True

    for _ in range(2):
        response = client.put(f"/api/unsubscribe/{other}", json={"unsubscribed": False})
        assert response.json() == {"description": WHEN, "unsubscribed": False}
    assert _optouts(db_session) == []


def test_undo_leaves_other_kinds_and_users_alone(client, db_session, user):
    ben = UserORM(email="ben@example.com")
    db_session.add(ben)
    db_session.commit()
    ana, ben = user.id, ben.id
    for kind, user_id in [(KIND, ana), (KIND, ben), ("admin.account_created", ana)]:
        link = _queue(db_session, kind, user_id=user_id)
        client.put(f"/api/unsubscribe/{link}", json={"unsubscribed": True})
    link = _queue(db_session, user_id=ana)
    client.put(f"/api/unsubscribe/{link}", json={"unsubscribed": False})
    assert sorted(_optouts(db_session)) == [(ana, "admin.account_created"), (ben, KIND)]


@pytest.mark.parametrize("method", ["GET", "PUT"])
@pytest.mark.parametrize("case", ["unknown id", "bare address", "mandatory kind"])
def test_other_ids_are_not_found(client, db_session, user, method, case):
    link = {
        "unknown id": lambda: str(uuid4()),
        "bare address": lambda: _queue(db_session, email="ben@example.com"),
        "mandatory kind": lambda: _queue(db_session, "database.quota", user_id=user.id),
    }[case]()
    body = {"json": {"unsubscribed": True}} if method == "PUT" else {}
    assert client.request(method, f"/api/unsubscribe/{link}", **body).status_code == 404
    assert _optouts(db_session) == []


def test_an_unsubscribable_kind_needs_a_description(db_session):
    with pytest.raises(IntegrityError, match="ck_notification_kind_described"):
        db_session.execute(text("INSERT INTO notification_kind (kind, unsubscribable) VALUES ('x.y', true)"))
    db_session.rollback()
