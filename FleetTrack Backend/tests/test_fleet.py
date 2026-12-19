"""Vehicles, tariffs, contracts and rental invoices, end to end."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select

from app.db.models import LedgerPosting, SalesMaster, VtContractMaster
from app.modules.fleet import rental_billing
from tests.conftest import YEAR

API = "/api/v1"
VEHICLE = dict(ModelId=1, EngineCapacityId=1, Year=2024, PlateCodeId=1, PlateNo="12345",
               RegistrationStartDate=f"{YEAR}-01-01T00:00:00", RegistrationExpiryDate=f"{YEAR + 1}-01-01T00:00:00",
               InsurancePolicyId=1, InsurancePolicyRecNo=0, InsuranceCompanyId=1, InsuranceTypeId=1,
               InsuranceExpDate=f"{YEAR + 1}-01-01T00:00:00", TCNoId=1, TypeId=1, FuelCapacity=50,
               FuelCapacityUnitId=1, ChasisNo="CH-1", EngineNo="EN-1", TransmissionId=1, FuelTypeId=1, ColourId=1,
               SalikTag="S-1", InitialKmRdg=100, TariffGroupId=1, StatusId=1, CreatedBy=1, VHType=34)


def _vehicle(client, **changes):
    r = client.post(f"{API}/vehicles", json=VEHICLE | changes)
    assert r.status_code == 201, r.text
    return r.json()


def _customer(client):
    return client.post(f"{API}/customers", json={"ledgerName": "Lease Client", "isCorporate": True}).json()["ledgerId"]


def _contract(client, vehicle_id, customer_id, **changes):
    body = {
        "ContractRefNo": 5001, "ContractType": 3, "ContractStartDate": f"{YEAR}-02-10T09:00:00",
        "ContractExpectedEndDate": f"{YEAR}-08-10T09:00:00", "ContractLocId": 1, "CustomerId": customer_id,
        "UserName": "TEST DRIVER", "VehicleId": vehicle_id, "DateOfBirth": "1990-01-01T00:00:00", "Nationality": "are",
        "VisaType": 1, "VisaExpiryDate": f"{YEAR + 1}-01-01T00:00:00", "DrivingLicenseType": 1,
        "DrivingLicenseNo": "DL-1", "DLPlaceOfIssue": "DUBAI", "DLIssueDate": "2020-01-01T00:00:00",
        "DLExpiryDate": f"{YEAR + 2}-01-01T00:00:00", "Rate": "3000.00", "DiscountType": 1, "Discount": "10.00",
        "DriverCharges": "100.00", "CDW": "50.00", "BillingType": 2, "CreatedBy": 1, "KmOut": 100,
        "initialRentalInvoice": {"salesAccountId": 13, "exchangeRateId": 1, "creditPeriod": 30},
    }
    body.update(changes)
    r = client.post(f"{API}/contracts", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_lookups_return_reference_rows(client):
    assert client.get(f"{API}/lookups/makes").json()[0]["MakeName"] == "Toyota"
    assert client.get(f"{API}/lookups/models", params={"make_id": 1}).json()[0]["ModelName"] == "Corolla"
    assert client.get(f"{API}/lookups/models", params={"make_id": 99}).json() == []
    assert client.get(f"{API}/lookups/models").status_code == 422
    assert [r["contractTypeName"] for r in client.get(f"{API}/lookups/contract-types").json()] == \
        ["Daily", "Weekly", "Monthly", "Lease"]
    assert all("Password" not in r for r in client.get(f"{API}/lookups/application-users").json())
    assert {"id", "name"} <= set(client.get(f"{API}/lookups/sales-accounts").json()[0])


def test_vehicle_crud_and_rules(client):
    v = _vehicle(client)
    assert v["VHType"] == "34" and v["LatestKmRdg"] == 100 and v["CreatedBy"] == 1
    page = client.get(f"{API}/vehicles/page", params={"plate_no": "123"}).json()
    assert page["total"] == 1
    r = client.patch(f"{API}/vehicles/{v['VehicleId']}", json={"Remarks": "serviced", "LastUpdatedBy": 1})
    assert r.status_code == 200 and r.json()["Remarks"] == "serviced"
    assert client.patch(f"{API}/vehicles/{v['VehicleId']}", json={"PlateNo": None}).status_code == 422
    assert client.patch(f"{API}/vehicles/{v['VehicleId']}", json={"ColourId": 999}).status_code == 422
    assert client.post(f"{API}/vehicles", json=VEHICLE | {"Unknown": 1}).status_code == 422
    assert client.delete(f"{API}/vehicles/{v['VehicleId']}").status_code == 204
    assert client.get(f"{API}/vehicles/{v['VehicleId']}").status_code == 404


def test_tariff_groups(client):
    r = client.post(f"{API}/vehicle-tariff-groups", json={"TariffGroupName": "  SUV  "})
    assert r.status_code == 201, r.text
    gid = r.json()["TariffGroupId"]
    assert r.json()["TariffGroupName"] == "SUV" and Decimal(r.json()["DailyRate"]) == 0
    assert client.post(f"{API}/vehicle-tariff-groups", json={"TariffGroupName": "suv"}).status_code == 409
    r = client.patch(f"{API}/vehicle-tariff-groups/{gid}", json={"DailyRate": "180.50", "TariffGroupName": "SUV Large"})
    assert r.status_code == 200 and Decimal(r.json()["DailyRate"]) == Decimal("180.50")
    assert client.patch(f"{API}/vehicle-tariff-groups/{gid}/rates", json={"DailyRate": "1.001"}).status_code == 422
    assert client.get(f"{API}/vehicle-tariff-groups/search", params={"q": "Large"}).json()[0]["TariffGroupId"] == gid
    _vehicle(client, TariffGroupId=gid)
    assert client.delete(f"{API}/vehicle-tariff-groups/{gid}").status_code == 409


def test_schedule_rules():
    base = {"Status": 8, "PaymentType": 3, "BillingType": 2, "IsAdvanceInvoice": True,
            "ContractStartDate": datetime(2026, 9, 10), "NextInvStDate": datetime(2026, 9, 10), "LastInvoiceDate": None}
    assert rental_billing.schedule(base, initial=True) == (
        datetime(2026, 9, 10), datetime(2026, 10, 9), datetime(2026, 9, 10), datetime(2026, 10, 10))
    arrears = base | {"BillingType": 1, "IsAdvanceInvoice": False, "ContractStartDate": datetime(2026, 9, 18),
                      "LastInvoiceDate": datetime(2026, 9, 18), "NextInvStDate": datetime(2026, 10, 1)}
    assert rental_billing.schedule(arrears) == (
        datetime(2026, 9, 18), datetime(2026, 9, 30), datetime(2026, 10, 1), datetime(2026, 11, 1))
    weekly = base | {"PaymentType": 2, "IsAdvanceInvoice": False, "ContractStartDate": datetime(2026, 9, 1),
                     "LastInvoiceDate": datetime(2026, 9, 1), "NextInvStDate": datetime(2026, 9, 8)}
    assert rental_billing.schedule(weekly) == (
        datetime(2026, 9, 1), datetime(2026, 9, 7), datetime(2026, 9, 8), datetime(2026, 9, 15))
    assert rental_billing._quantity(arrears, datetime(2026, 9, 18), datetime(2026, 9, 30)) == Decimal("0.4333")


def test_contract_with_advance_rental_invoice_lifecycle(client, db):
    vid = _vehicle(client)["VehicleId"]
    cust = _customer(client)
    c = _contract(client, vid, cust)
    cid = c["ContractId"]
    assert c["Status"] == 8 and c["initialRentalInvoiceNo"]
    # The initial invoice: rent 3000 less 10 %, driver 100, CDW 50 = 2850, as a draft.
    inv = db.scalar(select(SalesMaster).where(SalesMaster.contractId == cid))
    assert inv.voucherTypeId == 31 and inv.isPosted is False and Decimal(inv.grandTotal) == Decimal("2850")
    assert db.scalar(select(func.count()).select_from(LedgerPosting)) == 0  # drafts post nothing
    contract = db.get(VtContractMaster, cid)
    assert contract.NextInvStDate == datetime(YEAR, 3, 10)

    # Contract register, detail, edit and print
    view = client.get(f"{API}/contracts/view/page", params={"customerName": "Lease"}).json()
    assert view["total"] == 1 and view["items"][0]["agreementNo"] == "5001"
    detail = client.get(f"{API}/contracts/{cid}").json()
    assert detail["driver"]["UserName"] == "TEST DRIVER" and detail["vehicleAssignment"]["VehicleId"] == vid
    assert client.patch(f"{API}/contracts/{cid}", json={"Rate": "1.00", "UpdatedBy": 1}).status_code == 409
    assert client.patch(f"{API}/contracts/{cid}", json={"Remarks": "VIP", "UpdatedBy": 1}).status_code == 200
    assignment = detail["vehicleAssignment"]["Id"]
    pdf = client.get(f"{API}/contracts/{cid}/print.pdf", params={"assignmentId": assignment})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    # Next month is due on 10 March
    as_of = f"{YEAR}-03-10T00:00:00"
    due = client.get(f"{API}/rental-invoices/due", params={"asOfDate": as_of}).json()
    assert [d["contractId"] for d in due] == [cid]
    assert client.get(f"{API}/rental-invoices/due", params={"asOfDate": f"{YEAR}-03-09T00:00:00"}).json() == []
    settings = {"salesAccountId": 13, "exchangeRateId": 1, "creditPeriod": 30, "asOfDate": as_of}
    preview = client.post(f"{API}/contracts/{cid}/rental-invoices/preview", json=settings).json()
    assert preview["periodStart"].startswith(f"{YEAR}-03-10") and preview["periodEnd"].startswith(f"{YEAR}-04-09")
    assert [l["itemTypeName"] for l in preview["lines"]] == ["Rental Rate", "Rental Driver Charges", "Rental CDW"]
    assert Decimal(preview["grandTotal"]) == Decimal("2850")
    r = client.post(f"{API}/contracts/{cid}/rental-invoices", json=settings)
    assert r.status_code == 201, r.text
    second = r.json()
    assert second["contractId"] == cid and len(second["details"]) == 3
    assert client.post(f"{API}/contracts/{cid}/rental-invoices", json=settings).status_code == 422  # not due again
    db.expire_all()
    assert db.get(VtContractMaster, cid).NextInvStDate == datetime(YEAR, 4, 10)
    reg = client.get(f"{API}/rental-invoices/register", params={"invoiceType": "rental"}).json()
    assert reg["total"] == 2 and reg["items"][0]["invoiceType"] == "rental"

    # Only the latest draft can be deleted; deleting restores the schedule
    first_id = inv.salesMasterId
    assert client.delete(f"{API}/contracts/{cid}/rental-invoices/{first_id}").status_code == 409
    assert client.delete(f"{API}/contracts/{cid}/rental-invoices/{second['salesMasterId']}").status_code == 204
    db.expire_all()
    assert db.get(VtContractMaster, cid).NextInvStDate == datetime(YEAR, 3, 10)

    # Posting the invoice puts it on the customer's account
    client.post(f"{API}/sales-invoices/{first_id}/post")
    assert Decimal(client.get(f"{API}/customers/{cust}/balance").json()["balance"]) == Decimal("2850")


def test_vehicle_on_a_contract_cannot_be_deleted(client):
    vid = _vehicle(client)["VehicleId"]
    _contract(client, vid, _customer(client), ContractType=1, IsAdvanceInvoice=False, initialRentalInvoice=None,
              ContractExpectedEndDate=f"{YEAR}-02-12T09:00:00")
    assert client.delete(f"{API}/vehicles/{vid}").status_code == 409


def test_customer_with_contract_cannot_be_deleted(client):
    vid = _vehicle(client)["VehicleId"]
    cust = _customer(client)
    _contract(client, vid, cust, ContractType=1, IsAdvanceInvoice=False, initialRentalInvoice=None)
    r = client.delete(f"{API}/customers/{cust}")
    assert r.status_code == 409, r.text
    assert client.get(f"{API}/customers/{cust}").status_code == 200
