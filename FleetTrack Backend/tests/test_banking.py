from decimal import Decimal

from tests.conftest import day

API = "/api/v1"


def test_bank_reconciliation(client):
    bank = client.post(f"{API}/ledgers", json={"ledgerName": "ENBD", "accountGroupId": 28}).json()["ledgerId"]
    client.post(f"{API}/receipt-vouchers", json={"voucherTypeId": 5, "date": day(4, 1), "ledgerId": bank,
                                                 "lines": [{"ledgerId": 13, "amount": "1000"}]})
    client.post(f"{API}/payment-vouchers", json={"voucherTypeId": 4, "date": day(4, 2), "ledgerId": bank, "lines": [
        {"ledgerId": 4, "amount": "300", "chequeNo": "CHQ-1", "chequeDate": day(4, 2)}]})
    st = client.get(f"{API}/bank-reconciliation", params={"ledgerId": bank, "toDate": day(4, 30)}).json()
    assert Decimal(st["bookBalance"]) == 700 and Decimal(st["bankBalance"]) == 0  # nothing cleared yet
    receipt = next(r for r in st["rows"] if Decimal(r["debit"]) > 0)
    r = client.put(f"{API}/bank-reconciliation", json={"ledgerId": bank, "items": [
        {"ledgerPostingId": receipt["ledgerPostingId"], "statementDate": day(4, 3)}]})
    assert r.status_code == 200, r.text
    st = client.get(f"{API}/bank-reconciliation", params={"ledgerId": bank, "toDate": day(4, 30)}).json()
    assert Decimal(st["bankBalance"]) == 1000 and Decimal(st["chequesNotPresented"]) == 300
    assert len(client.get(f"{API}/bank-reconciliation", params={"ledgerId": bank, "status": "unreconciled"}).json()["rows"]) == 1
    assert client.put(f"{API}/bank-reconciliation", json={"ledgerId": bank, "items": [
        {"ledgerPostingId": receipt["ledgerPostingId"], "statementDate": day(3, 1)}]}).status_code == 422
    assert client.get(f"{API}/bank-reconciliation", params={"ledgerId": 4}).status_code == 422
