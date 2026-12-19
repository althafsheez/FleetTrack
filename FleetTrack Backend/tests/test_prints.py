from decimal import Decimal

import pytest

from app.modules.prints.words import amount_in_words
from tests.conftest import day

API = "/api/v1"


def test_amount_in_words():
    assert amount_in_words(Decimal("2850.50")) == "Dirhams Two Thousand Eight Hundred Fifty and Fils Fifty Only"
    assert amount_in_words(0) == "Dirhams Zero Only"


@pytest.fixture()
def docs(client):
    cust = client.post(f"{API}/customers", json={"ledgerName": "Print Customer", "tin": "100200300400003"}).json()["ledgerId"]
    sup = client.post(f"{API}/suppliers", json={"ledgerName": "Print Supplier"}).json()["ledgerId"]
    return {
        "sales-invoices": client.post(f"{API}/sales-invoices", json={"voucherTypeId": 19, "date": day(2, 1), "ledgerId": cust,
                                      "salesAccount": 10, "lines": [{"itemTypeId": 1, "qty": "2", "rate": "150"}]}).json()["salesMasterId"],
        "payment-vouchers": client.post(f"{API}/payment-vouchers", json={"voucherTypeId": 4, "date": day(2, 1), "ledgerId": 1,
                                        "lines": [{"ledgerId": 4, "amount": "75"}]}).json()["paymentMasterId"],
        "journal-vouchers": client.post(f"{API}/journal-vouchers", json={"voucherTypeId": 6, "date": day(2, 1), "lines": [
            {"ledgerId": 8, "debit": "10"}, {"ledgerId": 9, "credit": "10"}]}).json()["journalMasterId"],
        "purchase-invoices": client.post(f"{API}/purchase-invoices", json={"voucherTypeId": 13, "date": day(2, 1), "ledgerId": sup,
                                         "purchaseAccount": 11, "lines": [{"description": "Service", "qty": "1", "rate": "40"}]}).json()["purchaseMasterId"],
    }


def test_prints_render(client, docs):
    for kind, mid in docs.items():
        r = client.get(f"{API}/prints/{kind}/{mid}.pdf")
        assert r.status_code == 200, (kind, r.text)
        assert r.content.startswith(b"%PDF") and r.headers["content-type"] == "application/pdf"
    assert client.get(f"{API}/prints/sales-invoices/{docs['sales-invoices']}.pdf", params={"letterhead": False}).status_code == 200
    assert client.get(f"{API}/prints/unknown/1.pdf").status_code == 404
    assert client.get(f"{API}/prints/sales-invoices/999.pdf").status_code == 404
