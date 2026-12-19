"""Sales, purchase and inventory flows."""
from decimal import Decimal

from sqlalchemy import func, select

from app.db.models import LedgerPosting
from tests.conftest import day

SALES_ACC, PURCHASE_ACC, CASH = 10, 11, 1


def _balanced(db):
    debit, credit = db.execute(select(func.sum(LedgerPosting.debit), func.sum(LedgerPosting.credit))).one()
    return Decimal(debit or 0) == Decimal(credit or 0)


def _bal(client, ledger_id):
    b = client.get(f"/api/v1/ledgers/{ledger_id}/balance").json()
    return Decimal(b["balance"]) * (1 if b["side"] == "Dr" else -1)


def _vat(client):
    return client.post("/api/v1/taxes", json={"taxName": "VAT 5%", "rate": "5"}).json()


def test_sales_invoice_posts_income_salik_tax_and_bill(client, db):
    vat = _vat(client)
    cust = client.post("/api/v1/customers", json={"ledgerName": "Rental Customer"}).json()["ledgerId"]
    r = client.post("/api/v1/sales-invoices", json={
        "voucherTypeId": 19, "date": day(3, 10), "ledgerId": cust, "salesAccount": 13, "creditPeriod": 15,
        "billDiscount": "10", "contractId": 55,
        "lines": [
            {"itemTypeId": 1, "description": "Rent March", "qty": "10", "rate": "100", "taxId": vat["taxId"]},
            {"itemTypeId": 6, "description": "Salik", "qty": "4", "rate": "5"},
        ]})
    assert r.status_code == 201, r.text
    inv = r.json()
    assert Decimal(inv["totalAmount"]) == 1020 and Decimal(inv["taxAmount"]) == 50
    assert Decimal(inv["grandTotal"]) == 1060
    assert _bal(client, cust) == 1060
    assert _bal(client, 13) == -1000          # rental income
    assert _bal(client, 1822) == -20          # Salik pass-through ledger
    assert _bal(client, vat["ledgerId"]) == -50
    assert _bal(client, 8) == 10              # discount allowed
    assert _balanced(db)
    bill = client.get(f"/api/v1/customers/{cust}/open-bills").json()[0]
    assert Decimal(bill["balance"]) == 1060 and bill["invoiceNo"] == inv["invoiceNo"]

    # partial return against the invoice line
    line = inv["details"][0]
    r = client.post("/api/v1/sales-returns", json={
        "voucherTypeId": 20, "date": day(3, 12), "salesMasterId": inv["salesMasterId"], "ledgerId": cust,
        "salesAccount": 13, "lines": [{"itemTypeId": 1, "qty": "2", "rate": "100", "taxId": vat["taxId"],
                                       "salesDetailsId": line["salesDetailsId"]}]})
    assert r.status_code == 201, r.text
    assert Decimal(client.get(f"/api/v1/customers/{cust}/open-bills").json()[0]["balance"]) == 850
    too_many = client.post("/api/v1/sales-returns", json={
        "voucherTypeId": 20, "date": day(3, 12), "salesMasterId": inv["salesMasterId"], "ledgerId": cust,
        "salesAccount": 13, "lines": [{"itemTypeId": 1, "qty": "9", "rate": "100", "salesDetailsId": line["salesDetailsId"]}]})
    assert too_many.status_code == 422
    assert client.delete(f"/api/v1/sales-invoices/{inv['salesMasterId']}").status_code == 409

    # receipt settles the remainder
    r = client.post("/api/v1/receipt-vouchers", json={
        "voucherTypeId": 5, "date": day(3, 20), "ledgerId": CASH,
        "lines": [{"ledgerId": cust, "amount": "850", "allocations": [
            {"referenceType": "Against", "againstVoucherTypeId": 19, "againstVoucherNo": inv["voucherNo"], "amount": "850"}]}]})
    assert r.status_code == 201, r.text
    assert client.get(f"/api/v1/customers/{cust}/open-bills").json() == []
    assert _balanced(db)


def test_cash_sale_has_no_bill(client):
    r = client.post("/api/v1/sales-invoices", json={
        "voucherTypeId": 19, "date": day(3, 1), "ledgerId": CASH, "salesAccount": SALES_ACC,
        "lines": [{"itemTypeId": 1, "qty": "1", "rate": "75"}]})
    assert r.status_code == 201 and r.json()["billAllocations"] == []
    assert _bal(client, CASH) == 75
    bad = client.post("/api/v1/sales-invoices", json={
        "voucherTypeId": 19, "date": day(3, 1), "ledgerId": 4, "salesAccount": SALES_ACC,
        "lines": [{"itemTypeId": 1, "qty": "1", "rate": "75"}]})
    assert bad.status_code == 422


def _product(client, **kw):
    body = {"productCode": "TYR-01", "productName": "Tyre 205/55 R16", "unitId": 1, "purchaseRate": "200",
            "salesRate": "260", "units": [], **kw}
    r = client.post("/api/v1/products", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_purchase_invoice_receives_stock_and_owes_supplier(client, db):
    vat = _vat(client)
    unit_set = client.post("/api/v1/units", json={"unitName": "Set of 4"}).json()["unitId"]
    tyre = _product(client, units=[{"unitId": unit_set, "conversionRate": "0.25"}],
                    openingStock=[{"qty": "2", "rate": "190", "godownId": 1}])
    assert Decimal(tyre["stockOnHand"]) == 2
    supplier = client.post("/api/v1/suppliers", json={"ledgerName": "Tyre Traders"}).json()["ledgerId"]
    r = client.post("/api/v1/purchase-invoices", json={
        "voucherTypeId": 13, "date": day(4, 1), "ledgerId": supplier, "purchaseAccount": PURCHASE_ACC,
        "vendorInvoiceNo": "TT-778", "lines": [
            {"productId": tyre["productId"], "qty": "2", "rate": "800", "unitId": unit_set, "taxId": vat["taxId"], "godownId": 1},
            {"description": "Fitting charges", "qty": "1", "rate": "100"}]})
    assert r.status_code == 201, r.text
    p = r.json()
    assert Decimal(p["grandTotal"]) == Decimal("1780")   # 1600 + 80 VAT + 100
    assert _bal(client, supplier) == -1780
    assert _bal(client, PURCHASE_ACC) == 1700
    assert _bal(client, vat["ledgerId"]) == 80
    stock = client.get(f"/api/v1/products/{tyre['productId']}").json()["stockOnHand"]
    assert Decimal(stock) == 10                          # 2 opening + 2 sets × 4
    assert _balanced(db)
    assert client.delete(f"/api/v1/products/{tyre['productId']}").status_code == 409


def test_purchase_draft_posts_stock_into_chosen_godown(client):
    godown = client.post("/api/v1/godowns", json={"godownName": "Workshop"}).json()["godownId"]
    tyre = _product(client)
    supplier = client.post("/api/v1/suppliers", json={"ledgerName": "Parts Co"}).json()["ledgerId"]
    p = client.post("/api/v1/purchase-invoices", json={
        "voucherTypeId": 13, "date": day(4, 2), "ledgerId": supplier, "purchaseAccount": PURCHASE_ACC, "post": False,
        "lines": [{"productId": tyre["productId"], "qty": "3", "rate": "200", "godownId": godown}]}).json()
    assert Decimal(client.get(f"/api/v1/products/{tyre['productId']}").json()["stockOnHand"]) == 0
    client.post(f"/api/v1/purchase-invoices/{p['purchaseMasterId']}/post")
    by_godown = client.get(f"/api/v1/products/{tyre['productId']}/stock").json()
    assert by_godown == [{"godownId": godown, "godownName": "Workshop", "batchId": 0, "batchNo": None, "qty": "3.00000"}] \
        or (by_godown[0]["godownId"] == godown and Decimal(by_godown[0]["qty"]) == 3)


def test_negative_stock_block_and_physical_stock(client):
    tyre = _product(client, openingStock=[{"qty": "5", "rate": "200"}])
    client.put("/api/v1/settings/NegativeStockStatus", json={"status": "Block"})
    cust = client.post("/api/v1/customers", json={"ledgerName": "Fleet Co"}).json()["ledgerId"]
    r = client.post("/api/v1/delivery-notes", json={"voucherTypeId": 17, "date": day(5, 1), "ledgerId": cust,
                                                    "lines": [{"productId": tyre["productId"], "qty": "6", "rate": "260"}]})
    assert r.status_code == 422 and "Insufficient stock" in r.json()["error"]["message"]
    r = client.post("/api/v1/delivery-notes", json={"voucherTypeId": 17, "date": day(5, 1), "ledgerId": cust,
                                                    "lines": [{"productId": tyre["productId"], "qty": "4", "rate": "260"}]})
    assert r.status_code == 201, r.text
    r = client.post("/api/v1/physical-stocks", json={"voucherTypeId": 25, "date": day(5, 2),
                                                     "lines": [{"productId": tyre["productId"], "qty": "3", "rate": "200"}]})
    assert r.status_code == 201, r.text
    assert Decimal(client.get(f"/api/v1/products/{tyre['productId']}").json()["stockOnHand"]) == 3


def test_quotation_and_purchase_order_have_no_postings(client, db):
    cust = client.post("/api/v1/customers", json={"ledgerName": "Prospect"}).json()["ledgerId"]
    r = client.post("/api/v1/sales-quotations", json={"voucherTypeId": 15, "date": day(6, 1), "ledgerId": cust,
                                                      "lines": [{"itemDescription": "Monthly SUV", "qty": "1", "rate": "3500"}]})
    assert r.status_code == 201 and Decimal(r.json()["totalAmount"]) == 3500
    sup = client.post("/api/v1/suppliers", json={"ledgerName": "Dealer"}).json()["ledgerId"]
    r = client.post("/api/v1/purchase-orders", json={"voucherTypeId": 10, "date": day(6, 1), "ledgerId": sup,
                                                     "lines": [{"itemDescription": "Sedan", "qty": "2", "rate": "60000"}]})
    assert r.status_code == 201
    assert db.scalar(select(func.count()).select_from(LedgerPosting)) == 0
