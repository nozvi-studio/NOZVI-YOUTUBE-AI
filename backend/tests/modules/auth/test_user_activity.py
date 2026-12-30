"""Which account is signed in on which machine."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from backend.app.core.database import get_db
from backend.app.core.security import get_current_profile
from backend.app.main import app
from backend.app.models.profile import Profile
from backend.app.models.transvoice import TransvoiceEventLog
from backend.app.modules.auth import activity

MACHINE = uuid.uuid4()
URL = "/api/v1/auth/me/activity"


class FakeDb:
    def __init__(self, error=None):
        self.error, self.upserts, self.events = error, [], []
        self.committed = 0

    async def execute(self, stmt, *args):
        if self.error:
            raise self.error
        compiled = stmt.compile(dialect=postgresql.dialect())
        if "user_activity" in str(compiled):
            self.upserts.append((str(compiled), compiled.params))

    def add(self, row):
        self.events.append(row)

    async def flush(self):
        pass

    async def commit(self):
        self.committed += 1

    async def rollback(self):
        pass


@pytest.fixture
def call(monkeypatch):
    monkeypatch.setattr(activity, "local_machine_id", lambda *, create=False: MACHINE if create else None)
    monkeypatch.setattr(activity, "machine_name", lambda: "MAY-LAN")
    profile = Profile(id=uuid.uuid4(), email="lan@x.vn", role="member", is_active=True)

    def run(event, db):
        async def override():
            yield db

        app.dependency_overrides[get_current_profile] = lambda: profile
        app.dependency_overrides[get_db] = override
        try:
            return TestClient(app).post(URL, json={"event": event}), profile
        finally:
            app.dependency_overrides.clear()

    return run


@pytest.mark.parametrize(
    ("event", "signed_in", "logged"),
    [("login", True, ["auth_login"]), ("logout", False, ["auth_logout"]), ("active", True, [])],
)
def test_each_report_says_who_and_which_machine(call, event, signed_in, logged):
    db = FakeDb()
    response, profile = call(event, db)
    assert response.status_code == 204
    ((sql, params),) = db.upserts
    assert "ON CONFLICT (user_id, machine_id) DO UPDATE" in sql
    assert (params["user_id"], params["machine_id"], params["machine_name"], params["signed_in"]) == (
        profile.id, MACHINE, "MAY-LAN", signed_in,
    )
    events = [row for row in db.events if isinstance(row, TransvoiceEventLog)]
    assert [row.event_type for row in events] == logged
    for row in events:
        assert row.actor_id == profile.id
        assert row.metadata_json == {"machineId": str(MACHINE), "machineName": "MAY-LAN"}
        assert "MAY-LAN" in row.message
    assert db.committed == 1


def test_times_come_from_the_database(call):
    """A machine with a wrong clock would look open, or closed, all the time."""
    db = FakeDb()
    call("active", db)
    ((sql, _),) = db.upserts
    assert "last_seen_at = now()" in sql


@pytest.mark.parametrize(("event", "guarded"), [("active", True), ("login", False), ("logout", False)])
def test_a_late_report_does_not_undo_a_sign_out(call, event, guarded):
    db = FakeDb()
    call(event, db)
    ((sql, _),) = db.upserts
    assert (" WHERE public.user_activity.signed_in" in sql) == guarded


def test_a_failed_write_is_skipped(call):
    response, _ = call("login", FakeDb(error=RuntimeError("cloud is down")))
    assert response.status_code == 204


def test_an_unreadable_machine_id_is_skipped(call, monkeypatch):
    def broken(*, create=False):
        raise OSError("disk")

    monkeypatch.setattr(activity, "local_machine_id", broken)
    response, _ = call("active", FakeDb())
    assert response.status_code == 204


def test_an_unknown_report_is_refused(call):
    db = FakeDb()
    response, _ = call("anything", db)
    assert response.status_code == 422
    assert not db.upserts


def test_a_report_needs_a_session():
    assert TestClient(app).post(URL, json={"event": "login"}).status_code == 401
