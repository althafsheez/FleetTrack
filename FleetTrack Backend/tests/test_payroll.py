from decimal import Decimal

from tests.conftest import YEAR, day

API = "/api/v1"


def _bal(client, ledger_id):
    b = client.get(f"{API}/ledgers/{ledger_id}/balance").json()
    return Decimal(b["balance"]) * (1 if b["side"] == "Dr" else -1)


def test_monthly_payroll(client):
    desig = client.post(f"{API}/designations", json={"designationName": "Driver"}).json()["designationId"]
    basic = client.post(f"{API}/pay-heads", json={"payHeadName": "Basic", "type": "Addition"}).json()["payHeadId"]
    housing = client.post(f"{API}/pay-heads", json={"payHeadName": "Housing", "type": "Addition"}).json()["payHeadId"]
    pension = client.post(f"{API}/pay-heads", json={"payHeadName": "Pension", "type": "Deduction"}).json()["payHeadId"]
    pkg = client.post(f"{API}/salary-packages", json={"salaryPackageName": "Driver A", "items": [
        {"payHeadId": basic, "amount": "2500"}, {"payHeadId": housing, "amount": "700"}, {"payHeadId": pension, "amount": "100"}]})
    assert pkg.status_code == 201, pkg.text
    assert Decimal(pkg.json()["totalAmount"]) == 3100
    emp = client.post(f"{API}/employees", json={"employeeName": "Ali", "employeeCode": "E1", "designationId": desig,
                                                "defaultPackageId": pkg.json()["salaryPackageId"]})
    assert emp.status_code == 201, emp.text
    eid = emp.json()["employeeId"]
    assert client.post(f"{API}/employees", json={"employeeName": "Dup", "employeeCode": "e1", "designationId": desig}).status_code == 409

    # 1 absent day and 1 half day in a 31-day month (March): 1.5 days loss of pay
    client.put(f"{API}/attendance/{YEAR}-03-05T00:00:00", json={"entries": [{"employeeId": eid, "status": "Absent"}]})
    client.put(f"{API}/attendance/{YEAR}-03-06T00:00:00", json={"entries": [{"employeeId": eid, "status": "Half Day"}]})
    client.put(f"{API}/attendance/{YEAR}-03-07T00:00:00", json={"entries": [{"employeeId": eid, "status": "Present"}]})
    client.post(f"{API}/bonus-deductions", json={"employeeId": eid, "month": f"{YEAR}-03-01T00:00:00", "bonusAmount": "200",
                                                  "deductionAmount": "50"})
    adv = client.post(f"{API}/advance-payments", json={"voucherTypeId": 26, "date": day(3, 10), "employeeId": eid, "ledgerId": 1,
                                                       "amount": "500", "salaryMonth": f"{YEAR}-03-01T00:00:00"})
    assert adv.status_code == 201, adv.text
    assert _bal(client, 3) == 500

    calc = client.get(f"{API}/salary-vouchers/calculate", params={"month": f"{YEAR}-03-01T00:00:00"}).json()
    row = next(r for r in calc if r["employeeId"] == eid)
    assert Decimal(row["lop"]) == Decimal("150.00")  # 3100 / 31 x 1.5
    assert Decimal(row["netPay"]) == Decimal("2600")  # 3100 + 200 - 50 - 150 - 500

    line = {k: row[k] for k in ("employeeId", "salary", "bonus", "deduction", "lop", "advance")}
    r = client.post(f"{API}/salary-vouchers", json={"voucherTypeId": 27, "date": day(3, 31), "month": f"{YEAR}-03-01T00:00:00",
                                                    "ledgerId": 1, "lines": [line]})
    assert r.status_code == 201, r.text
    assert Decimal(r.json()["totalAmount"]) == 2600
    assert _bal(client, 4) == 3100     # salary expense: 3100 + 200 - 50 - 150
    assert _bal(client, 3) == 0        # advance recovered
    assert _bal(client, 1) == -3100    # cash: 500 advance + 2600 net
    dup = client.post(f"{API}/salary-vouchers", json={"voucherTypeId": 27, "date": day(3, 31), "month": f"{YEAR}-03-01T00:00:00",
                                                      "ledgerId": 1, "lines": [line]})
    assert dup.status_code == 409
    assert client.get(f"{API}/salary-vouchers/calculate", params={"month": f"{YEAR}-03-01T00:00:00"}).json()[0]["alreadyPaid"]
    slip = client.get(f"{API}/salary-vouchers/{r.json()['salaryVoucherMasterId']}/payslips/{eid}.pdf")
    assert slip.status_code == 200 and slip.content.startswith(b"%PDF")
    assert client.delete(f"{API}/employees/{eid}").status_code == 409


def test_daily_wages_and_holidays(client):
    desig = client.post(f"{API}/designations", json={"designationName": "Cleaner"}).json()["designationId"]
    daily = client.post(f"{API}/employees", json={"employeeName": "Ravi", "employeeCode": "D1", "designationId": desig,
                                                  "salaryType": "Daily", "dailyWage": "120"}).json()["employeeId"]
    head = client.post(f"{API}/pay-heads", json={"payHeadName": "Basic", "type": "Addition"}).json()["payHeadId"]
    pkg = client.post(f"{API}/salary-packages", json={"salaryPackageName": "Office", "items": [
        {"payHeadId": head, "amount": "3000"}]}).json()["salaryPackageId"]
    monthly = client.post(f"{API}/employees", json={"employeeName": "Sara", "employeeCode": "M1", "designationId": desig,
                                                    "defaultPackageId": pkg}).json()["employeeId"]
    # an absence on a holiday is not loss of pay (April has 30 days)
    client.post(f"{API}/holidays", json={"date": f"{YEAR}-04-10T00:00:00", "holidayName": "Eid"})
    for date, status in (("04-10", "Absent"), ("04-11", "Absent")):
        client.put(f"{API}/attendance/{YEAR}-{date}T00:00:00", json={"entries": [
            {"employeeId": monthly, "status": status}, {"employeeId": daily, "status": "Half Day"}]})
    calc = client.get(f"{API}/salary-vouchers/calculate", params={"month": f"{YEAR}-04-01T00:00:00"}).json()
    assert [r["employeeId"] for r in calc] == [monthly]  # daily-wage staff are not in the monthly run
    assert Decimal(str(calc[0]["lop"])) == 100  # one day only: 3000 / 30
    bad = client.post(f"{API}/salary-vouchers", json={"voucherTypeId": 27, "date": day(4, 30), "month": f"{YEAR}-04-01T00:00:00",
                                                      "ledgerId": 1, "lines": [{"employeeId": daily, "salary": "100"}]})
    assert bad.status_code == 422

    rows = client.get(f"{API}/daily-salary-vouchers/calculate", params={"date": f"{YEAR}-04-11T00:00:00"}).json()
    assert [(r["employeeId"], Decimal(str(r["wage"]))) for r in rows] == [(daily, Decimal(60))]
    body = {"voucherTypeId": 28, "date": day(4, 11), "salaryDate": f"{YEAR}-04-11T00:00:00", "ledgerId": 1,
            "lines": [{"employeeId": daily, "wage": "60"}]}
    r = client.post(f"{API}/daily-salary-vouchers", json=body)
    assert r.status_code == 201, r.text
    assert _bal(client, 4) == 60 and _bal(client, 1) == -60
    assert client.post(f"{API}/daily-salary-vouchers", json=body).status_code == 409
    body["lines"] = [{"employeeId": monthly, "wage": "60"}]
    assert client.post(f"{API}/daily-salary-vouchers", json=body).status_code == 422
