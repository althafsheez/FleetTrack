from decimal import Decimal

from tests.conftest import YEAR, day
from tests.test_fleet import _vehicle

API = "/api/v1"


def _ledger(client, name, group):
    r = client.post(f"{API}/ledgers", json={"ledgerName": name, "accountGroupId": group})
    assert r.status_code == 201, r.text
    return r.json()["ledgerId"]


def _bal(client, ledger_id):
    b = client.get(f"{API}/ledgers/{ledger_id}/balance").json()
    return Decimal(b["balance"]) * (1 if b["side"] == "Dr" else -1)


def test_vehicle_finance_creates_emi_pdcs(client):
    bank = _ledger(client, "ENBD", 28)
    lender = _ledger(client, "Auto Finance Co", 3)
    r = client.post(f"{API}/vehicle-finance", json={"docDate": day(1, 15), "ledgerId": lender, "bankId": bank,
                                                     "purchasedAmount": "100000", "loanAmount": "10000",
                                                     "noOfInstallments": 3, "firstEmiDate": day(2, 15), "chequeNoFrom": "000101"})
    assert r.status_code == 201, r.text
    emis = r.json()["installments"]
    assert [round(Decimal(str(e["EMIamount"])), 2) for e in emis] == [Decimal("3333.33"), Decimal("3333.33"), Decimal("3333.34")]
    assert [e["chequeNo"] for e in emis] == ["000101", "000102", "000103"]
    fin = client.post(f"{API}/vehicle-finance/{r.json()['financeHeaderId']}/finalize")
    assert fin.status_code == 200, fin.text
    assert fin.json()["isPosted"] and all(e["PDCId"] for e in fin.json()["installments"])
    assert client.delete(f"{API}/vehicle-finance/{r.json()['financeHeaderId']}").status_code == 409


def test_depreciation_and_disposal(client):
    asset_l, dep_l = _ledger(client, "Vehicles", 4), _ledger(client, "Depreciation", 13)
    acc_l, gain_l, loss_l = _ledger(client, "Acc Depreciation", 4), _ledger(client, "Gain on sale", 11), _ledger(client, "Loss on sale", 13)
    cat = client.post(f"{API}/fixed-asset-categories", json={"faCategoryName": "Cars", "assetLedgerId": asset_l,
                                                              "deprLedgerId": dep_l, "accDeprLedgerId": acc_l,
                                                              "gainOnDisposalLedgerId": gain_l, "lossOnDisposalLedgerId": loss_l,
                                                              "faDeprPeriod": 10})
    assert cat.status_code == 201, cat.text
    asset = client.post(f"{API}/fixed-assets", json={"fixedAssetCode": "FA-1", "fixedAssetCategory": cat.json()["faCategoryId"]})
    assert asset.status_code == 201, asset.text
    aid = asset.json()["fixedAssetId"]
    # buy it (journal: asset Dr / cash Cr) so the disposal has a cost to remove
    client.post(f"{API}/journal-vouchers", json={"voucherTypeId": 6, "date": day(1, 1), "lines": [
        {"ledgerId": asset_l, "debit": "12000"}, {"ledgerId": 1, "credit": "12000"}]})
    s = client.put(f"{API}/fixed-assets/{aid}/schedule", json={"cost": "12000", "residualValue": "2000", "periodFrom": day(1, 1)})
    assert s.status_code == 200, s.text
    run = client.post(f"{API}/depreciation-runs", params={"month": day(1, 1)})
    assert run.status_code == 201, run.text
    assert Decimal(str(run.json()["totalAmount"])) == 1000
    assert client.post(f"{API}/depreciation-runs", params={"month": day(1, 1)}).status_code == 409
    client.post(f"{API}/depreciation-runs", params={"month": day(2, 1)})
    assert _bal(client, dep_l) == 2000 and _bal(client, acc_l) == -2000
    assert client.put(f"{API}/fixed-assets/{aid}/schedule", json={"cost": "1", "periodFrom": day(1, 1)}).status_code == 409
    d = client.post(f"{API}/fixed-assets/{aid}/dispose", json={"date": day(3, 1), "disposalType": 1, "sellingPrice": "11000",
                                                               "receivedLedgerId": 1})
    assert d.status_code == 200, d.text
    assert Decimal(str(d.json()["profitOrLoss"])) == 1000
    assert _bal(client, asset_l) == 0 and _bal(client, acc_l) == 0 and _bal(client, gain_l) == -1000


def test_depreciation_run_can_be_reversed(client):
    asset_l, dep_l, acc_l = _ledger(client, "Vehicles", 4), _ledger(client, "Depreciation", 13), _ledger(client, "Acc Dep", 4)
    cat = client.post(f"{API}/fixed-asset-categories", json={"faCategoryName": "Cars", "assetLedgerId": asset_l,
                                                              "deprLedgerId": dep_l, "accDeprLedgerId": acc_l}).json()
    aid = client.post(f"{API}/fixed-assets", json={"fixedAssetCode": "FA-2", "fixedAssetCategory": cat["faCategoryId"]}).json()["fixedAssetId"]
    client.put(f"{API}/fixed-assets/{aid}/schedule", json={"cost": "1200", "periodFrom": day(1, 1), "months": 12})
    client.post(f"{API}/depreciation-runs", params={"month": day(1, 1)})
    assert client.post(f"{API}/depreciation-runs", params={"month": day(2, 1)}).status_code == 201
    assert client.delete(f"{API}/depreciation-runs", params={"month": day(1, 1)}).status_code == 409  # not the latest
    assert client.delete(f"{API}/depreciation-runs", params={"month": day(2, 1)}).json()["deleted"] == 1
    assert client.delete(f"{API}/depreciation-runs", params={"month": day(1, 1)}).json()["deleted"] == 1
    assert _bal(client, dep_l) == 0
    assert Decimal(str(client.get(f"{API}/fixed-assets/{aid}/schedule").json()["bookValue"])) == 1200


def test_prepayment_amortisation(client):
    prepaid, rent = _ledger(client, "Prepaid rent", 6), _ledger(client, "Office rent", 13)
    r = client.post(f"{API}/prepayments", json={"prepaymentLedgerId": prepaid, "expenseLedgerId": rent,
                                                "periodFrom": day(1, 1), "periodTo": day(3, 31), "amount": "1000"})
    assert r.status_code == 201, r.text
    assert r.json()["months"] == 3
    for month in (1, 2, 3):
        client.post(f"{API}/prepayment-runs", params={"month": day(month, 1)})
    assert client.post(f"{API}/prepayment-runs", params={"month": day(3, 1)}).json()["entries"] == []  # already posted
    assert _bal(client, rent) == 1000
    assert Decimal(str(client.get(f"{API}/prepayments").json()["items"][0]["remaining"])) == 0


def test_budget_variance(client):
    rent = _ledger(client, "Office rent", 13)
    client.post(f"{API}/payment-vouchers", json={"voucherTypeId": 4, "date": day(2, 1), "ledgerId": 1,
                                                 "lines": [{"ledgerId": rent, "amount": "400"}]})
    b = client.post(f"{API}/budgets", json={"budgetName": "FY", "fromDate": day(1, 1), "toDate": day(12, 31)})
    assert b.status_code == 201, b.text
    bid = b.json()["budgetMasterId"]
    assert client.put(f"{API}/budgets/{bid}/lines", json=[{"ledgerId": rent, "debit": "1000"}]).status_code == 204
    row = client.get(f"{API}/budgets/{bid}/variance").json()["rows"][0]
    assert Decimal(str(row["actual"])) == 400 and Decimal(str(row["variance"])) == 600


def test_vehicle_service_and_due_list(client):
    vid = _vehicle(client)["VehicleId"]
    garage = client.post(f"{API}/garages", json={"GarageName": "Al Quoz Motors"}).json()["GarageId"]
    oil = client.post(f"{API}/service-types", json={"ServiceName": "Oil change"}).json()["ServiceId"]
    r = client.post(f"{API}/vehicle-services", json={"VehicleId": vid, "ServiceDate": day(3, 1), "ServiceKm": 5000,
                                                     "GarageId": garage, "NextDueService": 5000, "serviceIds": [oil]})
    assert r.status_code == 201, r.text
    assert r.json()["services"][0]["serviceName"] == "Oil change"
    assert any(v["VehicleId"] == vid for v in client.get(f"{API}/vehicle-services/due").json())
    assert client.get(f"{API}/vehicle-services", params={"vehicleId": vid}).json()["total"] == 1
