from decimal import Decimal

from sqlalchemy import func, select

from app.db.models import LedgerPosting, PartyBalance
from tests.conftest import day

CASH = 1


def _sums(db):
    debit, credit = db.execute(select(func.sum(LedgerPosting.debit), func.sum(LedgerPosting.credit))).one()
    return Decimal(debit or 0), Decimal(credit or 0)


def _bank(client):
    return client.post("/api/v1/ledgers", json={"ledgerName": "ADCB Current", "accountGroupId": 28}).json()["ledgerId"]


def _supplier(client, opening="0"):
    return client.post("/api/v1/suppliers", json={"ledgerName": "Fuel Supplier", "openingBalance": opening,
                                                  "crOrDr": "Cr"}).json()["ledgerId"]


def test_payment_against_opening_bill_settles_it(client, db):
    supplier = _supplier(client, "1000")
    bills = client.get(f"/api/v1/suppliers/{supplier}/open-bills").json()
    assert bills[0]["side"] == "Cr"
    r = client.post("/api/v1/payment-vouchers", json={
        "voucherTypeId": 4, "date": day(3, 1), "ledgerId": CASH, "narration": "settle",
        "lines": [{"ledgerId": supplier, "amount": "600", "allocations": [
            {"referenceType": "Against", "againstVoucherTypeId": bills[0]["voucherTypeId"],
             "againstVoucherNo": bills[0]["voucherNo"], "amount": "600"}]}]})
    assert r.status_code == 201, r.text
    v = r.json()
    assert v["voucherNo"] == "1" and Decimal(v["totalAmount"]) == 600
    assert len(v["details"]) == 1 and v["billAllocations"][0]["referenceType"] == "Against"
    left = client.get(f"/api/v1/suppliers/{supplier}/open-bills").json()
    assert Decimal(left[0]["balance"]) == -400
    # cannot over-settle
    r = client.post("/api/v1/payment-vouchers", json={
        "voucherTypeId": 4, "date": day(3, 2), "ledgerId": CASH,
        "lines": [{"ledgerId": supplier, "amount": "500", "allocations": [
            {"referenceType": "Against", "againstVoucherTypeId": 1, "againstVoucherNo": str(supplier), "amount": "500"}]}]})
    assert r.status_code == 422 and "exceeds" in r.json()["error"]["message"]
    # second voucher gets the next number
    r = client.post("/api/v1/payment-vouchers", json={
        "voucherTypeId": 4, "date": day(3, 2), "ledgerId": CASH, "lines": [{"ledgerId": 4, "amount": "50"}]})
    assert r.json()["voucherNo"] == "2"
    assert client.get("/api/v1/payment-vouchers").json()["total"] == 2


def test_payment_rejects_non_cash_account_and_wrong_type(client):
    r = client.post("/api/v1/payment-vouchers", json={
        "voucherTypeId": 4, "date": day(3, 1), "ledgerId": 4, "lines": [{"ledgerId": 8, "amount": "1"}]})
    assert r.status_code == 422 and "cash or bank" in r.json()["error"]["message"]
    r = client.post("/api/v1/payment-vouchers", json={
        "voucherTypeId": 5, "date": day(3, 1), "ledgerId": CASH, "lines": [{"ledgerId": 8, "amount": "1"}]})
    assert r.status_code == 422 and "Receipt Voucher" in r.json()["error"]["message"]


def test_draft_post_unpost_cycle(client, db):
    supplier = _supplier(client)
    body = {"voucherTypeId": 4, "date": day(4, 1), "ledgerId": CASH, "post": False,
            "lines": [{"ledgerId": supplier, "amount": "250"}]}
    v = client.post("/api/v1/payment-vouchers", json=body).json()
    assert v["isPosted"] is False and v["billAllocations"][0]["posted"] is False
    assert _sums(db) == (0, 0)
    v = client.post(f"/api/v1/payment-vouchers/{v['paymentMasterId']}/post").json()
    assert v["isPosted"] is True and v["billAllocations"][0]["posted"] is True
    assert _sums(db) == (250, 250)
    v = client.post(f"/api/v1/payment-vouchers/{v['paymentMasterId']}/unpost").json()
    assert v["isPosted"] is False and _sums(db) == (0, 0)
    assert v["billAllocations"][0]["referenceType"] == "OnAccount"


def test_edit_and_delete_reverse_postings(client, db):
    v = client.post("/api/v1/receipt-vouchers", json={
        "voucherTypeId": 5, "date": day(5, 1), "ledgerId": CASH, "lines": [{"ledgerId": 13, "amount": "100"}]}).json()
    vid = v["receiptMasterId"]
    r = client.put(f"/api/v1/receipt-vouchers/{vid}", json={
        "voucherTypeId": 5, "date": day(5, 2), "ledgerId": CASH, "lines": [{"ledgerId": 13, "amount": "175"}]})
    assert r.status_code == 200, r.text
    assert _sums(db) == (175, 175)
    assert client.delete(f"/api/v1/receipt-vouchers/{vid}").status_code == 204
    assert _sums(db) == (0, 0)


def test_journal_must_balance_and_settles_party_bills(client, db):
    customer = client.post("/api/v1/customers", json={"ledgerName": "Walk In", "openingBalance": "300"}).json()["ledgerId"]
    bad = client.post("/api/v1/journal-vouchers", json={"voucherTypeId": 6, "date": day(2, 1), "lines": [
        {"ledgerId": 8, "debit": "10"}, {"ledgerId": customer, "credit": "9"}]})
    assert bad.status_code == 422
    ok = client.post("/api/v1/journal-vouchers", json={"voucherTypeId": 6, "date": day(2, 1), "lines": [
        {"ledgerId": 8, "debit": "300"},
        {"ledgerId": customer, "credit": "300", "allocations": [
            {"referenceType": "Against", "againstVoucherTypeId": 1, "againstVoucherNo": str(customer), "amount": "300"}]}]})
    assert ok.status_code == 201, ok.text
    assert client.get(f"/api/v1/customers/{customer}/open-bills").json() == []
    # the opening bill can no longer be removed while the journal settles it
    r = client.put(f"/api/v1/customers/{customer}", json={"ledgerName": "Walk In", "openingBalance": "0"})
    assert r.status_code == 422


def test_contra_deposit(client, db):
    bank = _bank(client)
    r = client.post("/api/v1/contra-vouchers", json={"voucherTypeId": 3, "date": day(6, 1), "ledgerId": bank,
                                                     "type": "Deposit", "lines": [{"ledgerId": CASH, "amount": "500"}]})
    assert r.status_code == 201, r.text
    assert Decimal(client.get(f"/api/v1/ledgers/{bank}/balance").json()["balance"]) == 500
    assert client.get(f"/api/v1/ledgers/{CASH}/balance").json()["side"] == "Cr"


def test_pdc_receivable_clear_and_bounce(client, db):
    bank = _bank(client)
    cust = client.post("/api/v1/customers", json={"ledgerName": "Corp Client"}).json()["ledgerId"]
    p = client.post("/api/v1/pdc-receivables", json={"voucherTypeId": 8, "date": day(7, 1), "ledgerId": cust,
                                                     "bankId": bank, "amount": "800", "chequeNo": "000123",
                                                     "chequeDate": day(7, 30)})
    assert p.status_code == 201, p.text
    pid = p.json()["pdcReceivableMasterId"]
    assert client.get("/api/v1/ledgers/7/balance").json()["balance"] == "800.00000"
    c = client.post("/api/v1/pdc-clearances", json={"voucherTypeId": 9, "date": day(7, 30), "pdcType": "PDC Receivable",
                                                    "pdcMasterId": pid, "status": "Cleared"})
    assert c.status_code == 201, c.text
    assert Decimal(client.get(f"/api/v1/ledgers/{bank}/balance").json()["balance"]) == 800
    assert Decimal(client.get("/api/v1/ledgers/7/balance").json()["balance"]) == 0
    dup = client.post("/api/v1/pdc-clearances", json={"voucherTypeId": 9, "date": day(7, 30),
                                                      "pdcType": "PDC Receivable", "pdcMasterId": pid, "status": "Cleared"})
    assert dup.status_code == 409
    assert client.delete(f"/api/v1/pdc-receivables/{pid}").status_code == 409
    # switch the clearance to bounced: customer owes again as a new bill
    cid = c.json()["PDCClearanceMasterId"]
    r = client.put(f"/api/v1/pdc-clearances/{cid}", json={"voucherTypeId": 9, "date": day(7, 30),
                                                          "pdcType": "PDC Receivable", "pdcMasterId": pid, "status": "Bounced"})
    assert r.status_code == 200, r.text
    assert Decimal(client.get(f"/api/v1/ledgers/{bank}/balance").json()["balance"]) == 0
    bills = client.get(f"/api/v1/customers/{cust}/open-bills").json()
    assert sum(Decimal(b["balance"]) for b in bills) == 0  # OnAccount credit from the PDC, new debit from the bounce


def test_date_outside_financial_year_rejected(client):
    r = client.post("/api/v1/journal-vouchers", json={"voucherTypeId": 6, "date": "1999-01-01T00:00:00", "lines": [
        {"ledgerId": 8, "debit": "1"}, {"ledgerId": 9, "credit": "1"}]})
    assert r.status_code == 422 and "financial year" in r.json()["error"]["message"]


def test_suffix_prefix_formats_invoice_no(client):
    client.post("/api/v1/voucher-numbering", json={"voucherTypeId": 6, "fromDate": day(1, 1), "toDate": day(12, 31),
                                                   "prefix": "JV-", "suffix": "/26", "startIndex": 100,
                                                   "widthOfNumericalPart": 5, "prefillWithZero": True})
    r = client.post("/api/v1/journal-vouchers", json={"voucherTypeId": 6, "date": day(2, 1), "lines": [
        {"ledgerId": 8, "debit": "1"}, {"ledgerId": 9, "credit": "1"}]}).json()
    assert r["voucherNo"] == "100" and r["invoiceNo"] == "JV-00100/26"


def test_lookups_for_voucher_screens(client, db):
    from app.db.models import VtContractMaster, VtVehVehicleMaster  # noqa: F401
    r = client.get("/api/v1/lookups/next-voucher-number", params={"voucherTypeId": 4, "date": day(3, 1)}).json()
    assert r["automatic"] is True and r["nextVoucherNo"] == "1"
    client.post("/api/v1/payment-vouchers", json={"voucherTypeId": 4, "date": day(3, 1), "ledgerId": CASH,
                                                  "lines": [{"ledgerId": 4, "amount": "10"}]})
    assert client.get("/api/v1/lookups/next-voucher-number", params={"voucherTypeId": 4}).json()["nextVoucherNo"] == "2"
    reg = client.get("/api/v1/payment-vouchers", params={"lineLedgerId": 4}).json()
    assert reg["total"] == 1 and reg["items"][0]["detailAccountNames"] == ["Salary"]
    assert reg["items"][0]["lineCount"] == 1
    doc = client.get(f"/api/v1/payment-vouchers/{reg['items'][0]['paymentMasterId']}").json()
    assert doc["details"][0]["ledgerName"] == "Salary" and doc["voucherTypeName"] == "Payment Voucher"
    assert client.get("/api/v1/lookups/vehicles").json() == []
    assert client.get("/api/v1/lookups/contracts", params={"customerId": 1}).json() == []


def test_pdc_instrument_status(client):
    bank = _bank(client)
    sup = _supplier(client)
    p = client.post("/api/v1/pdc-payables", json={"voucherTypeId": 7, "date": day(7, 1), "ledgerId": sup, "bankId": bank,
                                                  "amount": "300", "chequeNo": "77", "chequeDate": day(7, 20)}).json()
    rows = client.get("/api/v1/pdc-instruments", params={"pdcType": "PDC Payable", "status": "Pending"}).json()
    assert len(rows) == 1 and rows[0]["bankName"] == "ADCB Current" and rows[0]["controlLedgerName"] == "PDC Payable"
    client.post("/api/v1/pdc-clearances", json={"voucherTypeId": 9, "date": day(7, 20), "pdcType": "PDC Payable",
                                                "pdcMasterId": p["pdcPayableMasterId"], "status": "Cleared"})
    assert client.get("/api/v1/pdc-instruments", params={"pdcType": "PDC Payable", "status": "Pending"}).json() == []
    done = client.get("/api/v1/pdc-instruments", params={"pdcType": "PDC Payable", "ids": str(p["pdcPayableMasterId"])}).json()
    assert done[0]["status"] == "Cleared"
