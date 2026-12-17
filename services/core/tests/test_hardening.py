"""Regression tests for the pre-launch review fixes (docs/review/TECHNICAL_REVIEW.md)."""
import json
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import event, text
from starlette.requests import Request

from roados.config import get_settings
from roados.db import get_engine, session_scope
from tests.conftest import add_member, api_key, assign, book_shipment, make_vehicle, make_world, now, register


# ---------------------------------------------------------------------------------- H1: client IP from trusted hops
def _req(xff: str | None, peer: str = "10.0.0.5") -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff is not None else []
    return Request({"type": "http", "method": "GET", "path": "/", "headers": headers, "client": (peer, 1234)})


@pytest.mark.parametrize(("hops", "xff", "expected"), [
    (1, None, "10.0.0.5"),                              # no proxy header: the TCP peer
    (1, "203.0.113.9", "203.0.113.9"),                  # gateway appended the real client
    (1, "1.2.3.4, 203.0.113.9", "203.0.113.9"),         # forged entry before it is ignored
    (2, "1.2.3.4, 198.51.100.7, 10.1.1.1", "198.51.100.7"),  # ALB + gateway: second from the right
    (0, "1.2.3.4", "10.0.0.5"),                         # trust no proxy
])
def test_client_ip_ignores_forged_forwarded_for(monkeypatch, hops, xff, expected):
    from roados.platform.observability import client_ip

    monkeypatch.setattr(get_settings(), "trusted_proxy_hops", hops)
    assert client_ip(_req(xff)) == expected


# ---------------------------------------------------------------------------------- M4: no dev secrets outside local
def test_refuses_dev_secrets_in_staging(monkeypatch):
    from roados import config

    monkeypatch.setenv("ROADOS_ENV", "staging")
    monkeypatch.delenv("JWT_SECRET", raising=False)
    config.get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="JWT_SECRET"):
            config.get_settings()
        monkeypatch.setenv("JWT_SECRET", "x" * 48)
        monkeypatch.setenv("S3_SECRET_KEY", "y" * 40)
        config.get_settings.cache_clear()
        assert config.get_settings().roados_env == "staging"
    finally:
        monkeypatch.undo()
        config.get_settings.cache_clear()


# ---------------------------------------------------------------------------------- H2: cached API keys
def test_revoked_api_key_stops_working_immediately_despite_cache(client):
    w = make_world(client)
    key = api_key(w["carrier"])
    body = {"points": [{"vehicle_id": w["vehicle"]["id"], "lat": 24.86, "lon": 67.0, "recorded_at": now().isoformat(),
                        "source": "DEVICE_REPORTED"}]}
    assert client.post("/api/v1/tracking/locations", json=body, headers={"X-API-Key": key}).status_code == 202
    keys = w["carrier"].get("/api/v1/api-keys").json()
    assert keys[0]["last_used_at"] is not None
    assert w["carrier"].delete(f"/api/v1/api-keys/{keys[0]['id']}").status_code == 204
    r = client.post("/api/v1/tracking/locations", json=body, headers={"X-API-Key": key})
    assert r.status_code == 401 and r.json()["error"]["code"] == "API_KEY_INVALID"


def test_api_key_hot_path_does_not_commit_every_request(client):
    w = make_world(client)
    key = api_key(w["carrier"])
    body = {"points": [{"vehicle_id": w["vehicle"]["id"], "lat": 24.86, "lon": 67.0, "recorded_at": now().isoformat(),
                        "source": "DEVICE_REPORTED"}]}
    client.post("/api/v1/tracking/locations", json=body, headers={"X-API-Key": key})  # warm: verify + last_used_at
    stmts: list[str] = []
    listener = lambda *a: stmts.append(a[2])  # noqa: E731
    event.listen(get_engine(), "before_cursor_execute", listener)
    try:
        for _ in range(3):
            assert client.post("/api/v1/tracking/locations", json=body, headers={"X-API-Key": key}).status_code == 202
    finally:
        event.remove(get_engine(), "before_cursor_execute", listener)
    assert not [s for s in stmts if "api_keys" in s], "API key should come from the cache, not the database"


# ---------------------------------------------------------------------------------- M5: owner protection
def test_admin_cannot_demote_or_remove_an_owner(client):
    owner = register(client, "CARRIER")
    co_owner = add_member(client, owner, ["ORG_OWNER"])
    admin = add_member(client, owner, ["ORG_ADMIN"])
    members = {m["email"]: m["id"] for m in owner.get("/api/v1/organizations/me/members").json()}
    target = members[co_owner.email]
    r = admin.patch(f"/api/v1/organizations/me/members/{target}", {"roles": ["DISPATCHER"]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "OWNER_PROTECTED"
    r = admin.delete(f"/api/v1/organizations/me/members/{target}")
    assert r.status_code == 403 and r.json()["error"]["code"] == "OWNER_PROTECTED"
    # an owner can, as long as one owner remains
    assert owner.patch(f"/api/v1/organizations/me/members/{target}", {"roles": ["DISPATCHER"]}).status_code == 204


# ---------------------------------------------------------------------------------- H5: retention purge
def test_retention_purges_only_expired_delivery_bookkeeping():
    from roados.platform.retention import purge_expired

    old, fresh, needed = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with session_scope() as db:
        for eid, age_days in ((old, 30), (fresh, 1), (needed, 30)):
            db.execute(text("""INSERT INTO outbox_events (id, event_type, event_version, producer, aggregate_type,
                               aggregate_id, correlation_id, payload, occurred_at, published_at, publish_attempts)
                               VALUES (:i, 'TripStarted', 1, 'roados.dispatch', 'trip', 'x', 'c', '{}'::jsonb,
                                       now() - make_interval(days => :d), now() - make_interval(days => :d), 1)"""),
                       {"i": eid, "d": age_days})
        # a dead-lettered event must keep its outbox row so an operator can replay it
        db.execute(text("""INSERT INTO consumer_failures (id, consumer, event_id, event_type, attempts, status)
                           VALUES (gen_random_uuid(), 'billing', :i, 'TripStarted', 5, 'DEAD')"""), {"i": needed})
        db.execute(text("""INSERT INTO processed_events (consumer, event_id, processed_at) VALUES
                           ('billing', :a, now() - interval '40 days'), ('billing', :b, now())"""),
                   {"a": old, "b": fresh})
    deleted = purge_expired()
    assert deleted["outbox_events"] == 1 and deleted["processed_events"] == 1
    with session_scope() as db:
        left = set(db.execute(text("SELECT id FROM outbox_events")).scalars())
        assert left == {fresh, needed}
        assert db.execute(text("SELECT count(*) FROM processed_events")).scalar_one() == 1


# ---------------------------------------------------------------------------------- H4: worker leader election
def test_only_one_worker_leads_and_leadership_fails_over():
    from roados.worker import Leader

    a, b = Leader(), Leader()
    try:
        assert a.check() is True
        b._checked = 0
        assert b.check() is False
        a._conn.invalidate()  # simulate the leader's pod dying: its connection (and the lock) goes away
        a._conn = None
        b._checked = 0
        assert b.check() is True
    finally:
        for x in (a, b):
            if x._conn is not None:
                x._conn.close()


def test_singleton_jobs_skip_on_followers():
    import threading

    from roados.worker import Job, Scheduler

    ran: list[str] = []

    class Follower:
        def check(self) -> bool:
            return False

    stop = threading.Event()
    jobs = [Job("singleton", 0, lambda: ran.append("singleton")),
            Job("shared", 0, lambda: (ran.append("shared"), stop.set()), singleton=False)]
    Scheduler(jobs, stop, Follower()).run()
    assert ran == ["shared"]


# ---------------------------------------------------------------------------------- H3: raw GPS consumer failures
class _Msg:
    def __init__(self, value: bytes, partition: int, offset: int):
        self._v, self._p, self._o = value, partition, offset

    def value(self) -> bytes:
        return self._v

    def key(self) -> bytes:
        return b"k"

    def topic(self) -> str:
        return "roados.tracking.raw"

    def partition(self) -> int:
        return self._p

    def offset(self) -> int:
        return self._o


class _FakeProducer:
    def __init__(self) -> None:
        self.sent: list[bytes] = []

    def produce(self, topic, key=None, value=None, headers=None):  # noqa: ANN001
        self.sent.append(value)

    def flush(self, *_a):  # noqa: ANN001
        return 0


def test_poison_gps_point_is_dead_lettered_and_the_rest_stored(client, monkeypatch):
    from roados.platform import kafka

    w = make_world(client)
    fake = _FakeProducer()
    monkeypatch.setattr(kafka, "producer", lambda: fake)
    good = [json.dumps({"vehicle_id": w["vehicle"]["id"], "lat": 24.86 + i / 1000, "lon": 67.0,
                        "recorded_at": (now() - timedelta(seconds=30 - i)).isoformat(), "source": "DEVICE_REPORTED",
                        "org_id": w["carrier"].org_id}).encode() for i in range(3)]
    poison = b'{"vehicle_id": "not-a-uuid"}'
    msgs = [_Msg(good[0], 0, 10), _Msg(poison, 1, 4), _Msg(good[1], 0, 11), _Msg(good[2], 2, 7)]
    assert kafka.handle_raw_batch(msgs) is True
    assert fake.sent == [poison]
    with session_scope() as db:
        assert db.execute(text("SELECT count(*) FROM vehicle_locations WHERE vehicle_id = :v"),
                          {"v": w["vehicle"]["id"]}).scalar_one() == 3


def test_infrastructure_failure_keeps_the_batch_for_retry(monkeypatch):
    from sqlalchemy.exc import OperationalError

    from roados.modules.tracking import service
    from roados.platform import kafka

    def down(_pts):  # noqa: ANN001
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    monkeypatch.setattr(service, "process_points", down)
    pt = json.dumps({"vehicle_id": str(uuid.uuid4()), "lat": 1, "lon": 2, "recorded_at": now().isoformat(),
                     "source": "SIMULATED"}).encode()
    assert kafka.handle_raw_batch([_Msg(pt, 0, 1)]) is False


def test_rewind_seeks_every_partition_in_the_batch():
    from roados.platform import kafka

    class C:
        def __init__(self) -> None:
            self.seeks: dict[int, int] = {}

        def seek(self, tp) -> None:  # noqa: ANN001
            self.seeks[tp.partition] = tp.offset

    c = C()
    kafka.rewind(c, [_Msg(b"", 0, 10), _Msg(b"", 1, 4), _Msg(b"", 0, 11), _Msg(b"", 2, 7), _Msg(b"", 1, 3)])
    assert c.seeks == {0: 10, 1: 3, 2: 7}


# ---------------------------------------------------------------------------------- M1: constant-query fleet map
def test_fleet_positions_query_count_does_not_grow_with_fleet(client):
    w = make_world(client)
    s = book_shipment(w)
    assert assign(w, s["id"]).status_code == 201

    def count() -> int:
        n = 0

        def inc(*_a) -> None:  # noqa: ANN002
            nonlocal n
            n += 1

        event.listen(get_engine(), "before_cursor_execute", inc)
        try:
            r = w["carrier"].get("/api/v1/tracking/vehicles")
            assert r.status_code == 200
        finally:
            event.remove(get_engine(), "before_cursor_execute", inc)
        return n

    small = count()
    for i in range(5):
        make_vehicle(w["carrier"], code=f"TRK-9{i:02d}")
    rows = w["carrier"].get("/api/v1/tracking/vehicles").json()
    assert len(rows) == 6 and sum(1 for r in rows if r["trip"]) == 1
    assert count() == small


# ---------------------------------------------------------------------------------- rate-limit buckets
def _path_req(path: str, headers: dict[str, str]) -> Request:
    return Request({"type": "http", "method": "GET", "path": path, "client": ("10.0.0.5", 1),
                    "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]})


def test_strict_limit_only_for_credential_endpoints_and_per_user_otherwise():
    from roados.platform.observability import _rate_key

    s = get_settings()
    bucket, limit = _rate_key(_path_req("/api/v1/auth/login", {}), "203.0.113.9")
    assert bucket == "auth:203.0.113.9" and limit == s.auth_rate_limit_per_minute
    # /auth/me is loaded on every page: it must not share the login allowance
    a, la = _rate_key(_path_req("/api/v1/auth/me", {"Authorization": "Bearer aaa"}), "203.0.113.9")
    b, _ = _rate_key(_path_req("/api/v1/shipments", {"Authorization": "Bearer bbb"}), "203.0.113.9")
    assert a.startswith("tok:") and la == s.rate_limit_per_minute and a != b  # two users behind one NAT: two buckets
    k, lk = _rate_key(_path_req("/api/v1/tracking/locations", {"X-API-Key": "rdk_x"}), "203.0.113.9")
    assert k.startswith("key:") and lk == s.rate_limit_per_minute * 20
    assert _rate_key(_path_req("/api/v1/reference/cities", {}), "203.0.113.9")[0] == "ip:203.0.113.9"


# ---------------------------------------------------------------------------------- D1: one running trip per driver/truck
def _accept_and_start(w, trip_id: str):
    d = w["driver_actor"]
    assert d.post(f"/api/v1/trips/{trip_id}/accept").status_code == 200
    return d.post(f"/api/v1/trips/{trip_id}/start")


def test_driver_cannot_start_a_second_trip_while_one_is_running(client):
    w = make_world(client)
    t1 = assign(w, book_shipment(w)["id"], start_h=0, hours=3).json()
    t2 = assign(w, book_shipment(w)["id"], start_h=6, hours=3).json()  # later, non-overlapping booking is fine
    assert _accept_and_start(w, t1["id"]).status_code == 200
    r = _accept_and_start(w, t2["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "DRIVER_ON_ANOTHER_TRIP"
    assert r.json()["error"]["details"]["reference"] == t1["reference"]
    # a breakdown report from the driver belongs to the trip actually being driven, not the accepted next one
    inc = w["driver_actor"].post("/api/v1/incidents", {"category": "ENGINE_FAILURE", "client_id": str(uuid.uuid4()),
                                                        "location": {"lat": 25.0, "lon": 67.5}})
    assert inc.status_code == 201, inc.text
    assert inc.json()["trip_id"] == t1["id"]


def test_overdue_running_trip_keeps_truck_and_driver_unavailable(client):
    w = make_world(client)
    t1 = assign(w, book_shipment(w)["id"], start_h=-10, hours=5).json()  # planned to end 5 h ago
    assert _accept_and_start(w, t1["id"]).status_code == 200
    s2 = book_shipment(w)
    m = w["carrier"].get(f"/api/v1/dispatch/shipments/{s2['id']}/matches").json()
    assert not m["candidates"]
    assert any("overdue" in r for x in m["ineligible"] for r in x["reasons"])
    r = assign(w, s2["id"], start_h=1)
    assert r.status_code == 422 and r.json()["error"]["code"] == "ASSIGNMENT_NOT_ELIGIBLE"


def test_database_rejects_two_running_trips_for_one_vehicle(client):
    from sqlalchemy.exc import IntegrityError

    w = make_world(client)
    t1 = assign(w, book_shipment(w)["id"], start_h=0, hours=3).json()
    t2 = assign(w, book_shipment(w)["id"], start_h=6, hours=3).json()
    with pytest.raises(IntegrityError), session_scope() as db:
        db.execute(text("UPDATE trips SET status = 'IN_PROGRESS' WHERE id IN (:a, :b)"), {"a": t1["id"], "b": t2["id"]})
