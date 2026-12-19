# Testing

## 1. Automated backend tests

```bash
cd "FleetTrack Backend"
source venv/bin/activate
pytest -q                 # about 2 minutes; last result: 75 passed
pytest tests/test_payroll.py -q     # one area
```

The tests start the real app against an **in-memory SQLite** copy of the full schema, seeded with demo data
(`app/db/seed.py`). They never touch SQL Server. Each test signs in and calls the API like the frontend does,
then checks the results and the ledger balances.

| File | Covers |
|---|---|
| `test_auth.py` | login, sessions, password change, privileges |
| `test_accounts.py` | groups, ledgers, customers, opening balances, taxes |
| `test_vouchers.py` | payment, receipt, journal, contra, notes, PDC, bill-by-bill |
| `test_trade.py` | sales and purchase invoices, returns, stock |
| `test_fleet.py`, `test_fleet_operations.py` | vehicles, tariffs, contracts, rental billing, check-in, fines, Salik, replacement |
| `test_banking.py`, `test_payroll.py`, `test_assets.py` | bank reconciliation, payroll, finance, fixed assets, prepayments, budgets, services |
| `test_reports.py`, `test_prints.py` | reports (JSON / PDF / Excel), print PDFs |
| `test_extras.py`, `test_health.py` | service parts, insurance, documents, email, health checks |

## 2. Frontend smoke tests

These drive the frontend's `src/lib/api.ts` against a running backend, the way the pages do. They **create
data and sign in as the dev database's demo admin**, so run them only against a fresh local SQLite database:

```bash
cd "FleetTrack Backend"
rm -f /tmp/smoke.db
DATABASE_URL=sqlite:////tmp/smoke.db python scripts/init_dev_db.py
DATABASE_URL=sqlite:////tmp/smoke.db uvicorn app.main:app --port 8000 &

cd tools/frontend-smoke
export NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
npx tsx smoke.mts "../../../FleetTrack Frontend/src/lib/api.ts"   # vouchers, customers: 46 steps
npx tsx fleet.mts "../../../FleetTrack Frontend/src/lib/api.ts"   # vehicles, tariffs, contracts, rental: 49 steps
npx tsx delete.mts "../../../FleetTrack Frontend/src/lib/api.ts"  # role-based delete: 7 steps
```

Every line prints PASS or FAIL. Run each script once per fresh database: a second run fails on "already
exists".

Frontend checks after changing `api.ts`: `cd "FleetTrack Frontend" && npx tsc --noEmit && pnpm build`.

## 3. Manual testing

### Set up

1. Restore a backup of the live database as a **copy** (for example `Balance_Test`). Tests write real rows.
2. Point the backend at the copy in `.env`:
   - `DB_*` set to the copy
   - `ENVIRONMENT=development`
   - `SESSION_COOKIE_SECURE=false` (needed over plain http, or the browser drops the login cookie)
3. Run the backend and frontend ([SETUP.md](SETUP.md)), then sign in at http://localhost:3000/login.
4. Keep SQL Server Management Studio open on the copy to watch the tables.

You can see the hidden effects in two ways:
- **SQL**: the queries below show the raw rows.
- **API page**: http://localhost:8000/docs. Sign in with `POST /api/v1/auth/login` ("Try it out"), then use for
  example `GET /api/v1/customers/{id}/balance` and `/open-bills`.

[FEATURES.md](FEATURES.md) lists what each action should write.

### Example: customers page

The page has list, search (name / mobile), sort, add, view, edit and delete. Delete is enabled only for users
whose role has the `frmCustomer` / `Delete` privilege (admins always).

Watch these after every save:

```sql
DECLARE @id bigint = (SELECT ledgerId FROM tbl_AccountLedger WHERE ledgerName = 'TEST CUSTOMER 1');
SELECT ledgerId, ledgerName, accountGroupId, openingBalance, crOrDr, billByBill, creditPeriod FROM tbl_AccountLedger WHERE ledgerId = @id;
SELECT ledgerPostingId, date, voucherTypeId, voucherNo, debit, credit FROM tbl_LedgerPosting WHERE ledgerId = @id;
SELECT partyBalanceId, referenceType, voucherNo, againstVoucherNo, debit, credit, creditPeriod FROM tbl_PartyBalance WHERE ledgerId = @id;
```

| # | Do | Expect |
|---|---|---|
| 1 | Add `TEST CUSTOMER 1`, mobile `0501234567`, no opening balance | 1 ledger row, `accountGroupId = 26`; nothing else |
| 2 | Edit: opening 5000 Dr, Bill-by-Bill off | + 1 posting: type 1, `voucherNo` = ledgerId, debit 5000 |
| 3 | Edit: tick Bill-by-Bill, credit period 30 | + 1 party balance: `New`, debit 5000, period 30 |
| 4 | Edit: opening 3000 Cr | Both rows show credit 3000 |
| 5 | Edit: opening 0 | Posting and party balance gone |
| 6 | Add the same name again | Error; still one ledger |
| 7 | Search, sort, view | Matches the database; nothing written |
| 8 | Opening 5000 Dr + Bill-by-Bill, then a receipt of 2000 against that bill | + party balance `Against`, credit 2000; editing the opening balance is now refused |
| 9 | **•••** → **Delete Customer** | Refused ("has transactions"); delete the receipt first, then it works and all rows are gone |
| 10 | Sign in as a user whose role has no Delete privilege | Delete Customer is greyed out |

Use the same method for other pages: do one action, compare the tables with [FEATURES.md](FEATURES.md),
then do the next.

### Before going live

Work through [DATABASE.md → Verify on the live database](DATABASE.md#verify-on-the-live-database) on the
copy first.
