from datetime import datetime, timedelta

import pytest

from app.core.config import get_settings
from tests.conftest import YEAR, day
from tests.test_fleet import _vehicle

API = "/api/v1"


@pytest.fixture
def uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "upload_dir", str(tmp_path))
    return tmp_path


def test_service_with_tyres_and_battery(client):
    vid = _vehicle(client)["VehicleId"]
    brand = client.post(f"{API}/tyre-brands", json={"TyreBrandName": "Michelin"}).json()["TyreBrandId"]
    supplier = client.post(f"{API}/tyre-suppliers", json={"TyreSupplierName": "Tyre Hub"}).json()["TyreSupplierId"]
    bb = client.post(f"{API}/battery-brands", json={"BatteryBrandName": "Varta"}).json()["BatteryBrandId"]
    g = client.post(f"{API}/garages", json={"GarageName": "Main"}).json()["GarageId"]
    bs = client.post(f"{API}/battery-suppliers", json={"BatterySupplierName": "Power Co"}).json()["BatterySupplierId"]
    r = client.post(f"{API}/vehicle-services", json={
        "VehicleId": vid, "ServiceDate": day(5, 1), "ServiceKm": 9000, "GarageId": g,
        "tyres": [{"TyreQty": 4, "TyreBrandId": brand, "TyreSupplierId": supplier, "TyreUnitPrice": "300"}],
        "batteries": [{"BatteryBrandId": bb, "BatterySupplierId": bs, "BatteryUnitPrice": "450", "BatteryInvoiceNo": "B-7"}],
        "wheelAlignments": [{"TyreQty": 4, "UnitPrice": "25", "SupplierId": supplier}]})
    assert r.status_code == 201, r.text
    out = r.json()
    assert len(out["tyres"]) == 1 and len(out["batteries"]) == 1 and float(out["partsTotal"]) == 1750
    sid = out["VehicleServiceId"]
    r = client.put(f"{API}/vehicle-services/{sid}", json={"VehicleId": vid, "ServiceDate": day(5, 1), "ServiceKm": 9000,
                                                                 "GarageId": g, "tyres": []})
    assert r.status_code == 200 and r.json()["tyres"] == [] and r.json()["batteries"] == []
    client.post(f"{API}/vehicle-services", json={"VehicleId": vid, "ServiceDate": day(5, 2), "ServiceKm": 9100, "GarageId": g, "tyres": [
        {"TyreQty": 1, "TyreBrandId": brand, "TyreSupplierId": supplier, "TyreUnitPrice": "1"}]})
    assert client.delete(f"{API}/tyre-brands/{brand}").status_code == 409  # used on a service
    bad = client.post(f"{API}/vehicle-services", json={"VehicleId": vid, "ServiceDate": day(5, 1), "ServiceKm": 1, "GarageId": g, "tyres": [
        {"TyreQty": 1, "TyreBrandId": 999, "TyreSupplierId": supplier, "TyreUnitPrice": "1"}]})
    assert bad.status_code == 404


def test_insurance_masters_and_expiry_list(client):
    assert client.post(f"{API}/insurance-companies", json={"InsuranceCompanyName": "Orient"}).status_code == 201
    assert client.post(f"{API}/insurance-policies", json={"InsurancePolicyNo": "POL-9"}).status_code == 201
    soon = (datetime.now() + timedelta(days=10)).replace(microsecond=0).isoformat()
    vid = _vehicle(client, InsuranceExpDate=soon)["VehicleId"]
    rows = client.get(f"{API}/vehicle-documents/expiring", params={"days": 30}).json()
    assert any(r["VehicleId"] == vid and r["document"] == "insurance" and r["daysLeft"] == 10 for r in rows)


def test_vehicle_documents(client, uploads):
    vid = _vehicle(client)["VehicleId"]
    r = client.post(f"{API}/vehicles/{vid}/documents", files={"file": ("../mulkiya card.pdf", b"%PDF-1.4 test", "application/pdf")},
                    data={"description": "Registration card"})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["fileName"] == "mulkiya card.pdf"
    assert list((uploads / "vehicles" / str(vid)).iterdir())  # stored inside the upload folder only
    assert client.get(f"{API}/vehicles/{vid}/documents").json()[0]["description"] == "Registration card"
    got = client.get(f"{API}/vehicles/{vid}/documents/{doc['id']}")
    assert got.status_code == 200 and got.content == b"%PDF-1.4 test"
    assert client.post(f"{API}/vehicles/{vid}/documents", files={"file": ("x.exe", b"MZ", "application/octet-stream")}).status_code == 422
    assert client.delete(f"{API}/vehicles/{vid}/documents/{doc['id']}").status_code == 204
    assert client.get(f"{API}/vehicles/{vid}/documents").json() == []
    assert not list((uploads / "vehicles" / str(vid)).iterdir())
    assert client.get(f"{API}/vehicles/99999/documents").status_code == 404


class FakeSMTP:
    sent = []

    def __init__(self, host, port, timeout=None):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        pass

    def send_message(self, msg):
        FakeSMTP.sent.append(msg)


def test_email_print(client, monkeypatch):
    v = client.post(f"{API}/payment-vouchers", json={"voucherTypeId": 4, "date": day(2, 1), "ledgerId": 1,
                                                     "lines": [{"ledgerId": 4, "amount": "250"}]}).json()
    vid = v["paymentMasterId"]
    body = {"to": ["accounts@example.com"]}
    r = client.post(f"{API}/prints/payment-vouchers/{vid}/email", json=body)
    assert r.status_code == 503  # mail not configured
    s = get_settings()
    monkeypatch.setattr(s, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(s, "smtp_from", "erp@example.com")
    monkeypatch.setattr("app.core.mail.smtplib.SMTP", FakeSMTP)
    r = client.post(f"{API}/prints/payment-vouchers/{vid}/email", json=body)
    assert r.status_code == 200, r.text
    msg = FakeSMTP.sent[-1]
    assert msg["To"] == "accounts@example.com"
    assert [a.get_filename() for a in msg.iter_attachments()][0].endswith(".pdf")
    assert client.post(f"{API}/prints/payment-vouchers/{vid}/email", json={"to": ["not-an-email"]}).status_code == 422
