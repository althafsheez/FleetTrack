"""Check-in, closing invoice, vehicle replacement, traffic fines and Salik."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import insert, select

from app.db.models import SalesMaster, SalikToll, VtContractMaster, VtVehVehicleMaster
from tests.conftest import YEAR
from tests.test_fleet import API, _contract, _customer, _vehicle

D = lambda m, d, h=10: f"{YEAR}-{m:02d}-{d:02d}T{h:02d}:00:00"  # noqa: E731


def _daily(client, **changes):
    vid = _vehicle(client, PlateNo=changes.pop("plate", "D-1"), ChasisNo=changes.pop("chassis", "CH-D"))["VehicleId"]
    cust = _customer(client)
    c = _contract(client, vid, cust, ContractType=1, IsAdvanceInvoice=False, initialRentalInvoice=None,
                  ContractStartDate=D(3, 1), ContractExpectedEndDate=D(3, 4), DatetimeOut=D(3, 1), KmOut=1000,
                  Rate="200.00", Discount="0", DriverCharges="0", CDW="20.00", MileageCap="300", ExcessKmCharge="0.50",
                  OtherCharges="25.00", **changes)
    return c, vid, cust


def test_check_in_and_closing_invoice(client, db):
    c, vid, cust = _daily(client)
    cid = c["ContractId"]
    early = client.post(f"{API}/contracts/{cid}/closing-invoice", json={"salesAccountId": 13})
    assert early.status_code == 422 and "Check the vehicle in" in early.json()["error"]["message"]
    assert client.post(f"{API}/contracts/{cid}/check-in", json={"DatetimeIn": D(3, 4), "KmIn": 900}).status_code == 422
    r = client.post(f"{API}/contracts/{cid}/check-in", json={"DatetimeIn": D(3, 4, 9), "KmIn": 1500, "FuelLevelIdIn": 1})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["rentalDays"] == 3 and s["kmDriven"] == 500 and Decimal(s["excessKm"]) == 200
    assert Decimal(s["excessKmCharge"]) == 100 and s["contractClosed"] is True
    db.expire_all()
    assert db.get(VtContractMaster, cid).Status == 9
    assert db.get(VtVehVehicleMaster, vid).LatestKmRdg == 1500
    assert client.post(f"{API}/contracts/{cid}/check-in", json={"DatetimeIn": D(3, 5), "KmIn": 1600}).status_code == 422

    body = {"salesAccountId": 13, "fuelCharge": "40"}
    p = client.post(f"{API}/contracts/{cid}/closing-invoice/preview", json=body).json()
    # rent 3 x 200, CDW 3 x 20, excess 200 km x 0.50, fuel 40, other 25
    assert Decimal(p["totalAmount"]) == Decimal("825") and len(p["lines"]) == 5
    r = client.post(f"{API}/contracts/{cid}/closing-invoice", json=body)
    assert r.status_code == 201, r.text
    assert Decimal(r.json()["grandTotal"]) == Decimal("825") and r.json()["isPosted"] is False
    assert client.post(f"{API}/contracts/{cid}/closing-invoice", json=body).status_code == 409


def test_vehicle_replacement(client, db):
    c, vid, _ = _daily(client)
    cid = c["ContractId"]
    other = _vehicle(client, PlateNo="R-2", ChasisNo="CH-R2")["VehicleId"]
    r = client.post(f"{API}/contracts/{cid}/replace-vehicle", json={
        "newVehicleId": other, "dateTime": D(3, 2), "returnedKm": 1100, "newKmOut": 5000, "reason": "AC fault"})
    assert r.status_code == 201, r.text
    db.expire_all()
    assert db.get(VtContractMaster, cid).VehicleId == other
    detail = client.get(f"{API}/contracts/{cid}").json()
    assert detail["vehicleAssignment"]["VehicleId"] == other
    assert client.delete(f"{API}/vehicles/{vid}").status_code == 409  # replacement history keeps it
    # the new vehicle cannot go on a second contract while out
    third = client.post(f"{API}/contracts/{cid}/replace-vehicle", json={
        "newVehicleId": other, "dateTime": D(3, 3), "returnedKm": 5000, "newKmOut": 5000})
    assert third.status_code == 422
    s = client.post(f"{API}/contracts/{cid}/check-in", json={"DatetimeIn": D(3, 4), "KmIn": 5300}).json()
    assert s["kmDriven"] == 400  # 100 on the first vehicle + 300 on the second


def test_traffic_fines_matched_and_invoiced(client, db):
    c, vid, cust = _daily(client)
    fine = {"TICKETNO": "TF-1001", "VEHICLEID": vid, "FINEDATETIME": D(3, 2, 15), "AMOUNT": "600.00", "AUTHORITY": "Dubai Police"}
    assert client.post(f"{API}/traffic-fines", json=fine).status_code == 201
    assert client.post(f"{API}/traffic-fines", json=fine).status_code == 409
    client.post(f"{API}/traffic-fines", json=fine | {"TICKETNO": "TF-1002", "FINEDATETIME": D(2, 1)})  # before checkout
    listed = client.get(f"{API}/traffic-fines", params={"invoiced": False}).json()
    by_ticket = {f["TICKETNO"]: f for f in listed["items"]}
    assert by_ticket["TF-1001"]["contractId"] == c["ContractId"] and by_ticket["TF-1002"]["contractId"] is None
    bad = client.post(f"{API}/traffic-fines/invoice", json={"ids": ["TF-1002"], "salesAccountId": 13})
    assert bad.status_code == 422
    r = client.post(f"{API}/traffic-fines/invoice", json={"ids": ["TF-1001"], "salesAccountId": 13,
                                                         "surchargePerItem": "50", "invoiceDate": D(3, 20)})
    assert r.status_code == 201, r.text
    inv = r.json()[0]
    assert inv["voucherTypeId"] == 33 and Decimal(inv["grandTotal"]) == Decimal("650") and inv["trafficFineNo"] == "TF-1001"
    assert client.get(f"{API}/traffic-fines/TF-1001").json()["invoiced"] is True
    assert client.delete(f"{API}/traffic-fines/TF-1001").status_code == 409
    # posting sends the fine to the fine ledger and the fee to the sales account
    client.post(f"{API}/sales-invoices/{inv['salesMasterId']}/post")
    assert Decimal(client.get(f"{API}/ledgers/1823/balance").json()["balance"]) == 600


def test_salik_tolls_invoiced(client, db):
    c, vid, _ = _daily(client, plate="S-77", chassis="CH-S")
    db.execute(insert(SalikToll.__table__).values(TRANSID=1, SALIKTRANSID="X1", DATEANDTIME=datetime(YEAR, 3, 2, 8),
                                                  PLATENO="S-77", AMOUNT=4, LOCATION="Al Barsha"))
    db.execute(insert(SalikToll.__table__).values(TRANSID=2, SALIKTRANSID="X2", DATEANDTIME=datetime(YEAR, 3, 3, 8),
                                                  PLATENO="S-77", AMOUNT=4, LOCATION="Al Safa"))
    db.commit()
    tolls = client.get(f"{API}/salik-tolls", params={"plateNo": "S-77"}).json()["items"]
    assert len(tolls) == 2 and all(t["contractId"] == c["ContractId"] for t in tolls)
    r = client.post(f"{API}/salik-tolls/invoice", json={"ids": ["1", "2"], "salesAccountId": 13, "surchargePerItem": "1",
                                                       "invoiceDate": D(3, 10)})
    assert r.status_code == 201, r.text
    assert Decimal(r.json()[0]["grandTotal"]) == Decimal("10") and r.json()[0]["voucherTypeId"] == 32
    assert client.get(f"{API}/salik-tolls", params={"invoiced": False}).json()["total"] == 0
    reg = client.get(f"{API}/rental-invoices/register", params={"invoiceType": "salik"}).json()
    assert reg["total"] == 1 and reg["items"][0]["invoiceType"] == "salik"
    assert db.scalar(select(SalesMaster.salesMasterId).where(SalesMaster.voucherTypeId == 32)) is not None
