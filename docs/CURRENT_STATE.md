# Current state

Last updated: 19 Dec 2026, branch `balance-erp-backend`.

## Summary

- **Backend:** feature-complete for everything the client's database supports, apart from the gaps listed
  below. 542 endpoints ([API.md](API.md)).
- **Frontend:** the 15 pages that existed before are connected to the new backend. Most backend features
  have no page yet.
- **Verified on the live SQL Server:** sign-in only (login, current user, customer list, logout), done by the
  user's own Claude Code session after the password column was widened. **Everything else is UNKNOWN on the
  live database** and has only run against an SQLite copy of the schema.

## What was actually tested

| Check | Result |
|---|---|
| Backend test suite (`pytest`, in-memory SQLite copy of the schema) | 74 passed |
| Frontend `api.ts` voucher smoke test against a running backend (`smoke.mts`) | 46 / 46 steps passed |
| Frontend `api.ts` fleet smoke test against a running backend (`fleet.mts`) | 49 / 49 steps passed |
| Frontend `tsc --noEmit` | 0 errors |
| Frontend `next build` | passed (last run when `api.ts` changed) |
| Docker image build | UNKNOWN: no Docker daemon in the build environment |
| Live SQL Server, beyond sign-in | UNKNOWN |
| Click-through in a browser | done by the user for the customers page; other pages UNKNOWN |

## Backend modules

| Area | Status | Notes |
|---|---|---|
| Auth, users, roles, privileges | Built, tested; sign-in verified live | Session cookie; PBKDF2 hashes; legacy plain-text passwords upgraded on login |
| Company, financial years, settings, voucher types, numbering | Built, tested | |
| Masters (27 simple tables) | Built, tested | 4 reference masters editable by any signed-in user (see known issues) |
| Account groups, ledgers, customers, suppliers, taxes, opening balances | Built, tested | |
| Payment, receipt, journal, contra, credit/debit notes | Built, tested | Draft / post / unpost |
| PDC payable / receivable / clearance (incl. bounce) | Built, tested | |
| Sales invoice, return, quotation, delivery note | Built, tested | |
| Purchase invoice, purchase order | Built, tested | |
| Products, stock journal, physical stock | Built, tested | Weighted-average valuation |
| Vehicles, tariffs, fleet lookups | Built, tested, page connected | |
| Contracts, drivers, rental agreement PDF | Built, tested, page connected | |
| Rental invoices (schedule, preview, create, delete latest) | Built, tested, page connected | Billing rules to confirm |
| Check-in, closing invoice, vehicle replacement | Built, tested | No page |
| Traffic fines, Salik tolls and their invoices | Built, tested | No page; no Salik file import |
| Bank reconciliation | Built, tested | No page |
| Payroll (employees, packages, attendance, holidays, advances, monthly and daily salary vouchers, payslips) | Built, tested | No page; rules to confirm |
| Vehicle finance (EMI schedule → PDCs) | Built, tested | No page |
| Fixed assets, depreciation, disposal | Built, tested | No page |
| Prepayments, budgets | Built, tested | No page |
| Vehicle services (tyres, battery, wheels), garages, insurance masters, expiring documents | Built, tested | No page |
| Vehicle / contract document uploads | Built; vehicle side tested | Contract uploads share the code but have no own test |
| Reports (15, JSON / PDF / Excel) | Built, tested | No page |
| Voucher and invoice print PDFs (16 kinds), email | Built, tested | Email needs `SMTP_*` settings |
| Health checks, request logging, Docker, systemd | Built; health and logging tested | |

## Not built yet (the database has tables for these)

- Customer tariffs (`CustomerTariff`), vehicle movements, Salik toll file import, vehicle profit report,
  customer document expiry (licence / visa)
- Cash flow, fund flow, cheque report, monthly attendance report, UAE VAT return in the official layout,
  batch expiry report, overdue purchase orders
- POS counter sales, personal reminders, barcode printing, bulk product / ledger creation, bulk product tax
  change, voucher search across types

Desktop screens with **no tables in the database** (inherited from Open Miracle, so probably never used):
purchase return, sales order, material receipt, rejection in / out. About 30 desktop-only screens (company
selection, database connection, copy data, menu customisation, popups) are not needed in a web app.

## Known issues

1. Deleting a customer does not check rental contracts. A customer with a contract but no invoice or receipt
   yet could be deleted. (`LEDGER_REFERENCES` in `app/modules/accounts/service.py` lacks
   `VtContractMaster.CustomerId`.)
2. Credit card types, emirates, nationalities and payment modes can be created, edited and deleted by any
   signed-in user (no privilege form set).
3. A few summary endpoints (calculations, previews, reports) return money as JSON numbers; typed endpoints
   return text such as `"100.00"`. Kept as-is because the rental invoice page reads the numbers.
4. All deletes are hard deletes; see [DATABASE.md](DATABASE.md#deleting).
5. The customers page shows emirates as numbers (`Emirate #1`) and the form offers 1–7 instead of names.

## To confirm with the client / on the live database

See [DATABASE.md](DATABASE.md#verify-on-the-live-database) for the list of fixed ids, item type names and
storage formats, and [FEATURES.md](FEATURES.md) for rules marked **to confirm** (rental billing, loss of pay,
daily wages, residual value).

## Not available

The repo rule asks for a Gmail notification after big tasks. Gmail was not connected in the sessions that built
this, so no notifications were sent.
