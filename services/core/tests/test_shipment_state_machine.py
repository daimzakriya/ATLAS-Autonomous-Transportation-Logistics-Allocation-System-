"""Unit tests: shipment lifecycle legality and incident priority rules."""
from datetime import UTC, datetime

import pytest

from roados.modules.roadside.service import prioritise
from roados.modules.shipments.state import ADMIN, CARRIER, SHIPPER, SYSTEM, TRANSITIONS, S, can_transition
from tests.conftest import book_shipment, make_world


def test_every_status_is_covered_and_terminal_states_are_final():
    assert set(TRANSITIONS) == set(S)
    assert TRANSITIONS[S.CANCELLED] == {}
    assert set(TRANSITIONS[S.COMPLETED]) == {S.DISPUTED}


@pytest.mark.parametrize("frm,to,actor,ok", [
    ("DRAFT", "REQUESTED", SHIPPER, True), ("DRAFT", "IN_TRANSIT", CARRIER, False), ("BOOKED", "DELIVERED", CARRIER, False),
    ("PICKED_UP", "CANCELLED", SHIPPER, False), ("IN_TRANSIT", "ARRIVED_AT_DESTINATION", CARRIER, True),
    ("POD_PENDING_REVIEW", "COMPLETED", SHIPPER, True), ("POD_PENDING_REVIEW", "COMPLETED", CARRIER, False),
    ("DISPUTED", "COMPLETED", ADMIN, True), ("DISPUTED", "COMPLETED", SHIPPER, False),
    ("IN_TRANSIT", "INCIDENT_REPORTED", SYSTEM, True), ("IN_TRANSIT", "INCIDENT_REPORTED", CARRIER, False),
])
def test_transitions(frm, to, actor, ok):
    assert can_transition(frm, to, actor) is ok


def test_illegal_transition_via_api_is_rejected(client):
    w = make_world(client)
    s = book_shipment(w)
    r = w["carrier"].post(f"/api/v1/shipments/{s['id']}/transition", {"to_status": "DELIVERED"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    assert r.json()["error"]["details"]["from"] == "AWAITING_ASSIGNMENT"
    assert w["shipper"].patch(f"/api/v1/shipments/{s['id']}", {"weight_kg": 1}).json()["error"]["code"] == "SHIPMENT_NOT_EDITABLE"


def test_priority_rules():
    day = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)  # 13:00 PKT
    kw = dict(injuries=False, road_blocked=False, cargo_at_risk=False, cargo_on_board=False, temperature_controlled=False,
              hazardous=False, deadline_hours=None, at=day, scores={"TIRE_PUNCTURE": 25, "ACCIDENT": 70})
    assert prioritise("TIRE_PUNCTURE", **kw)[1] == "LOW"
    assert prioritise("ACCIDENT", **{**kw, "injuries": True})[1] == "CRITICAL"
    score, sev, reasons = prioritise("TIRE_PUNCTURE", **{**kw, "cargo_on_board": True, "temperature_controlled": True,
                                                        "deadline_hours": 5})
    assert score == 40 and sev == "MEDIUM" and any("temperature" in r for r in reasons)
