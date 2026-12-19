"""Reports: figures must reconcile, and every report exports to PDF and Excel."""
from decimal import Decimal

import pytest

from tests.conftest import YEAR, day

API = "/api/v1"
CASH, SALES, PURCHASES, SALARY = 1, 10, 11, 4


@pytest.fixture()
def books(client):
    vat = client.post(f"{API}/taxes", json={"taxName": "VAT 5%", "rate": "5"}).json()
    cust = client.post(f"{API}/customers", json={"ledgerName": "Report Customer", "openingBalance": "1000",
                                                 "creditPeriod": 30}).json()["ledgerId"]
    sup = client.post(f"{API}/suppliers", json={"ledgerName": "Report Supplier", "openingBalance": "400",
                                                "crOrDr": "Cr"}).json()["ledgerId"]
    tyre = client.post(f"{API}/products", json={"productCode": "P1", "productName": "Tyre", "unitId": 1}).json()
    client.post(f"{API}/sales-invoices", json={"voucherTypeId": 19, "date": day(2, 1), "ledgerId": cust, "salesAccount": SALES,
                                               "creditPeriod": 15, "lines": [{"itemTypeId": 1, "qty": "1", "rate": "500",
                                                                              "taxId": vat["taxId"]}]})
    client.post(f"{API}/purchase-invoices", json={"voucherTypeId": 13, "date": day(2, 2), "ledgerId": sup,
                                                  "purchaseAccount": PURCHASES,
                                                  "lines": [{"productId": tyre["productId"], "qty": "3", "rate": "100"}]})
    client.post(f"{API}/payment-vouchers", json={"voucherTypeId": 4, "date": day(2, 3), "ledgerId": CASH,
                                                 "lines": [{"ledgerId": SALARY, "amount": "120"}]})
    return {"cust": cust, "sup": sup, "vat": vat, "tyre": tyre}


def test_trial_balance_reconciles(client, books):
    tb = client.get(f"{API}/reports/trial-balance").json()
    t = {k: Decimal(v) for k, v in tb["totals"].items()}
    assert t["debit"] == t["credit"]                          # every voucher balances
    assert t["openingDr"] - t["openingCr"] == Decimal("600")  # one-sided openings: 1000 Dr - 400 Cr
    assert t["closingDr"] - t["closingCr"] == Decimal("600")
    names = {r["ledgerName"] for r in tb["rows"]}
    assert {"Report Customer", "Report Supplier", "Sales Account", "VAT 5%", "Cash", "Salary"} <= names
    grouped = client.get(f"{API}/reports/trial-balance", params={"groupwise": True}).json()
    assert Decimal(grouped["totals"]["debit"]) == t["debit"]


def test_profit_and_loss_and_balance_sheet(client, books):
    pl = client.get(f"{API}/reports/profit-and-loss").json()
    # sales 500 - purchases 300 + closing stock 300 = gross profit 500; less salary 120
    assert Decimal(pl["summary"]["Gross profit"]) == Decimal("500")
    assert Decimal(pl["totals"]["amount"]) == Decimal("380")
    bs = client.get(f"{API}/reports/balance-sheet").json()
    assert Decimal(bs["summary"]["Total assets"]) == Decimal(bs["summary"]["Total liabilities"])
    rows = {r["ledgerName"]: Decimal(r["amount"]) for r in bs["rows"]}
    assert rows["Closing stock"] == 300 and rows["Profit & Loss for the period"] == 380
    assert rows["Report Customer"] == 1525  # opening 1000 + invoice 525


def test_ledger_statement_running_balance(client, books):
    st = client.get(f"{API}/reports/ledger-statement", params={"ledgerId": books["cust"]}).json()
    assert st["rows"][-1]["side"] == "Dr" and Decimal(st["rows"][-1]["balance"]) == 1525
    assert any("Sales Account" in r["particulars"] for r in st["rows"])
    cash = client.get(f"{API}/reports/cash-book").json()
    assert Decimal(cash["totals"]["credit"]) == 120
    assert client.get(f"{API}/reports/cash-book", params={"ledgerId": SALES}).status_code == 422


def test_day_book_outstanding_and_ageing(client, books):
    dbk = client.get(f"{API}/reports/day-book").json()
    assert Decimal(dbk["totals"]["debit"]) == Decimal(dbk["totals"]["credit"])
    out = client.get(f"{API}/reports/outstanding", params={"kind": "debtors"}).json()
    assert Decimal(out["totals"]["amount"]) == 1525
    bills = client.get(f"{API}/reports/outstanding", params={"kind": "debtors", "billWise": True}).json()
    assert len(bills["rows"]) == 2
    cred = client.get(f"{API}/reports/outstanding", params={"kind": "creditors"}).json()
    assert Decimal(cred["totals"]["amount"]) == 700
    age = client.get(f"{API}/reports/ageing", params={"kind": "debtors", "asOf": day(3, 31)}).json()
    assert Decimal(age["totals"]["total"]) == 1525
    # opening bill due 31 Jan (59 days) and the invoice due 16 Feb (43 days) are both 31-60 days old on 31 March
    assert Decimal(age["totals"]["days31to60"]) == 1525
    by_bill = client.get(f"{API}/reports/ageing", params={"kind": "debtors", "asOf": day(3, 31), "basis": "bill"}).json()
    assert Decimal(by_bill["totals"]["days61to90"]) == 1000  # opening bill dated 1 Jan


def test_stock_vat_and_registers(client, books):
    stock = client.get(f"{API}/reports/stock-summary").json()
    assert Decimal(stock["totals"]["value"]) == 300 and Decimal(stock["rows"][0]["qty"]) == 3
    ledger = client.get(f"{API}/reports/stock-ledger", params={"productId": books["tyre"]["productId"]}).json()
    assert Decimal(ledger["rows"][-1]["balance"]) == 3
    vat = client.get(f"{API}/reports/vat").json()
    assert Decimal(vat["totals"]["outputVat"]) == 25 and Decimal(vat["summary"]["Net VAT payable"]) == 25
    sales = client.get(f"{API}/reports/sales-register").json()
    assert Decimal(sales["totals"]["grandTotal"]) == 525
    assert Decimal(client.get(f"{API}/reports/purchase-register").json()["totals"]["grandTotal"]) == 300
    assert client.get(f"{API}/reports/active-contracts").json()["rows"] == []
    assert "rows" in client.get(f"{API}/reports/vehicle-utilisation").json()


@pytest.mark.parametrize("path", ["trial-balance", "profit-and-loss", "balance-sheet", "day-book", "ageing", "vat",
                                  "stock-summary", "outstanding", "sales-register", "active-contracts"])
def test_exports(client, books, path):
    pdf = client.get(f"{API}/reports/{path}", params={"format": "pdf"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    xlsx = client.get(f"{API}/reports/{path}", params={"format": "xlsx"})
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"
    assert "attachment" in xlsx.headers["content-disposition"]
