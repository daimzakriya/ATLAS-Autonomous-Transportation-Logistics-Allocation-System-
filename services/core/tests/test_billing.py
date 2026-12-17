"""Billing: invoices from completed shipments, payments (recorded/simulated), idempotency (Scenario C), refunds,
disputes put invoices on hold, ledger stays balanced."""
from tests.conftest import assign, book_shipment, make_world


def _complete(w, price=230000, charge=True):
    s = book_shipment(w, price=price)
    t = assign(w, s["id"]).json()
    d = w["driver_actor"]
    d.post(f"/api/v1/trips/{t['id']}/accept")
    d.post(f"/api/v1/trips/{t['id']}/start")
    for st in ["ARRIVED_AT_PICKUP", "LOADING", "PICKED_UP", "IN_TRANSIT", "ARRIVED_AT_DESTINATION", "UNLOADING", "DELIVERED"]:
        d.post(f"/api/v1/trips/{t['id']}/progress", {"status": st})
    if charge:
        c = w["carrier"].post(f"/api/v1/shipments/{s['id']}/charges",
                              {"charge_type": "DETENTION", "description": "6h waiting at destination", "amount": 6000}).json()
        assert w["shipper"].post(f"/api/v1/shipments/{s['id']}/charges/{c['id']}/decision", {"approve": True}).json()["status"] == "APPROVED"
    d.post(f"/api/v1/trips/{t['id']}/pod", data={"received_by_name": "Store manager"})
    return s


def test_invoice_payment_refund_and_ledger(client):
    w = make_world(client)
    w["carrier"].put("/api/v1/organizations/me/settings", {"settings": {"invoice_tax_rate": "16"}})
    s = _complete(w)
    assert w["shipper"].post(f"/api/v1/shipments/{s['id']}/pod/review", {"accept": True}).json()["status"] == "COMPLETED"
    inv = w["carrier"].get("/api/v1/invoices").json()[0]
    detail = w["shipper"].get(f"/api/v1/invoices/{inv['id']}").json()
    assert detail["subtotal"] == "236000.00" and detail["tax_amount"] == "37760.00" and detail["total"] == "273760.00"
    assert [i["amount"] for i in detail["items"]] == ["230000.00", "6000.00"]
    # shipper pays part through the SIMULATED gateway, with an idempotency key (retry-safe)
    body = {"invoice_id": inv["id"], "amount": 100000, "method": "SIMULATED_GATEWAY"}
    p1 = w["shipper"].post("/api/v1/payments", body, headers={"Idempotency-Key": "pay-1"})
    p2 = w["shipper"].post("/api/v1/payments", body, headers={"Idempotency-Key": "pay-1"})
    assert p1.status_code == 201 and p2.headers.get("Idempotency-Replayed") == "true"
    assert p1.json()["payment_id"] == p2.json()["payment_id"] and p1.json()["is_simulated"] is True
    # same key with a different body is rejected
    assert w["shipper"].post("/api/v1/payments", {**body, "amount": 5}, headers={"Idempotency-Key": "pay-1"}).status_code == 422
    # payer cannot claim a bank transfer; issuer records it; overpayment rejected
    assert w["shipper"].post("/api/v1/payments", {**body, "method": "BANK_TRANSFER"}).status_code == 403
    assert w["carrier"].post("/api/v1/payments", {**body, "amount": 999999, "method": "BANK_TRANSFER"}).json()["error"]["code"] == "OVERPAYMENT"
    r = w["carrier"].post("/api/v1/payments", {**body, "amount": 173760, "method": "BANK_TRANSFER", "reference": "HBL-778"})
    assert r.json()["invoice"]["status"] == "PAID"
    ref = w["carrier"].post(f"/api/v1/invoices/{inv['id']}/refunds", {"amount": 6000, "reason": "Detention waived"})
    assert ref.status_code == 201
    paid = w["carrier"].get(f"/api/v1/invoices/{inv['id']}").json()
    assert paid["status"] == "PAID" and paid["amount_refunded"] == "6000.00" and paid["balance_due"] == "0.00"
    assert w["carrier"].post(f"/api/v1/invoices/{inv['id']}/refunds", {"amount": 999999, "reason": "x x"}).status_code == 422
    led = w["carrier"].get("/api/v1/finance/ledger").json()
    assert led["balanced"]
    bal = {a["code"]: a["balance"] for a in led["accounts"]}
    assert bal["AR"] == "0.00" and bal["FREIGHT_REVENUE"] == "236000.00" and bal["TAX_PAYABLE"] == "37760.00"
    assert bal["REFUNDS"] == "-6000.00" and bal["CASH"] == "267760.00"
    assert w["shipper"].get("/api/v1/finance/ledger").json()["balanced"]
    summ = w["carrier"].get("/api/v1/finance/summary").json()
    assert summ["receivables_outstanding"] == "0.00" and summ["collected"] == "273760.00" and "simulated" in summ["note"]


def test_dispute_puts_invoice_on_hold(client):
    from tests.conftest import make_platform_admin

    admin = make_platform_admin(client)
    w = make_world(client)
    s = _complete(w, charge=False)
    w["shipper"].post(f"/api/v1/shipments/{s['id']}/pod/review", {"accept": True})
    inv = w["carrier"].get("/api/v1/invoices").json()[0]
    d = w["shipper"].post(f"/api/v1/shipments/{s['id']}/disputes", {"category": "DAMAGE", "description": "Five bales water damaged"})
    assert d.status_code == 201
    assert w["carrier"].get(f"/api/v1/invoices/{inv['id']}").json()["status"] == "ON_HOLD"
    assert w["shipper"].post("/api/v1/payments", {"invoice_id": inv["id"], "amount": 10, "method": "SIMULATED_GATEWAY"}).json()["error"]["code"] == "INVOICE_ON_HOLD"
    # only a platform admin resolves disputes
    assert w["carrier"].post(f"/api/v1/admin/disputes/{d.json()['id']}/resolve", {"outcome": "REJECTED", "resolution": "No evidence"}).status_code == 403
    r = admin.post(f"/api/v1/admin/disputes/{d.json()['id']}/resolve", {"outcome": "REJECTED", "resolution": "Damage pre-existing per photos"})
    assert r.json()["status"] == "REJECTED"
    assert w["carrier"].get(f"/api/v1/invoices/{inv['id']}").json()["status"] == "ISSUED"
    assert w["shipper"].get(f"/api/v1/shipments/{s['id']}").json()["status"] == "COMPLETED"
