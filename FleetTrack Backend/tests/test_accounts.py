from decimal import Decimal

from tests.conftest import day


def test_master_crud_and_unique_names(client):
    r = client.post("/api/v1/units", json={"unitName": "Box", "noOfDecimalplaces": 0})
    assert r.status_code == 201, r.text
    assert client.post("/api/v1/units", json={"unitName": "box"}).status_code == 409
    uid = r.json()["unitId"]
    assert client.put(f"/api/v1/units/{uid}", json={"unitName": "Carton"}).json()["unitName"] == "Carton"
    assert client.get("/api/v1/units", params={"q": "cart"}).json()["total"] == 1
    assert client.delete(f"/api/v1/units/{uid}").status_code == 204
    assert client.delete("/api/v1/units/1").status_code in (204, 409)


def test_customer_opening_balance_posts_ledger_and_bill(client):
    r = client.post("/api/v1/customers", json={
        "ledgerName": "acme trading", "openingBalance": "1500", "crOrDr": "Dr", "creditPeriod": 30})
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["accountGroupId"] == 26 and c["billByBill"] is True
    bal = client.get(f"/api/v1/customers/{c['ledgerId']}/balance").json()
    assert Decimal(bal["balance"]) == 1500 and bal["side"] == "Dr"
    bills = client.get(f"/api/v1/customers/{c['ledgerId']}/open-bills").json()
    assert len(bills) == 1 and Decimal(bills[0]["balance"]) == 1500
    # editing re-posts instead of duplicating
    body = {**{k: c[k] for k in ("ledgerName",)}, "openingBalance": "900", "crOrDr": "Dr"}
    client.put(f"/api/v1/customers/{c['ledgerId']}", json=body)
    assert Decimal(client.get(f"/api/v1/customers/{c['ledgerId']}/balance").json()["balance"]) == 900
    # suppliers endpoint does not see customers
    assert client.get(f"/api/v1/suppliers/{c['ledgerId']}").status_code == 404


def test_account_group_tree_and_rules(client):
    r = client.post("/api/v1/account-groups", json={"accountGroupName": "Vehicle Expenses", "groupUnder": 13})
    assert r.status_code == 201
    g = r.json()
    assert g["nature"] == "Expenses"
    tree = client.get("/api/v1/account-groups/tree").json()
    assert any(n["accountGroupName"] == "Indirect Expenses" and n["children"] for n in tree)
    assert client.delete("/api/v1/account-groups/26").status_code == 409


def test_tax_creates_ledger(client):
    r = client.post("/api/v1/taxes", json={"taxName": "VAT 5%", "rate": "5"})
    assert r.status_code == 201, r.text
    assert r.json()["ledgerId"] is not None
    led = client.get(f"/api/v1/ledgers/{r.json()['ledgerId']}").json()
    assert led["accountGroupId"] == 20


def test_currency_and_exchange_rate_ids_are_numbers(client):
    currencies = client.get("/api/v1/currencies?limit=500")
    rates = client.get("/api/v1/exchange-rates?limit=500")
    assert currencies.status_code == rates.status_code == 200
    currency = currencies.json()["items"][0]
    rate = rates.json()["items"][0]
    assert isinstance(currency["currencyId"], int)
    assert isinstance(rate["exchangeRateId"], int)
    assert rate["currencyId"] == currency["currencyId"]
