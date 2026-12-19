# Balance ERP Backend (FastAPI)

Project documentation is in [`../docs`](../docs/README.md): current state, architecture, what each feature
writes to the database, testing and setup. This file is a short backend summary.

Web backend replacing the Balance WinForms desktop ERP (Open Miracle fork for UAE car rental).
Runs on the **existing legacy SQL Server database**: same `tbl_*` / `VT_*` tables.
Web authentication requires `dbo.tbl_User.password` to be `VARCHAR(255) NULL` for PBKDF2 hashes.
The legacy 50-character password procedures are incompatible with these hashes. Use the web API for account changes.

> **Status: feature-complete backend, not yet verified on the live database.** Every module below is
> built and covered by end-to-end tests on an in-memory SQLite copy of the schema (`pytest`). On the live
> SQL Server only sign-in has been checked so far. See "Verify on the live database" before going live.

## Run

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # fill in DB_* and SESSION_SECRET
uvicorn app.main:app --reload   # docs at http://127.0.0.1:8000/docs
```

Production: `docker build -t balance-api .` then run it with the `.env` settings (the image includes
Microsoft ODBC Driver 18), or use `deploy/balance-api.service` with a virtualenv. Health checks:
`GET /health` (process up) and `GET /health/ready` (database answers). Each request is logged on one line with
method, path, status, time and an `X-Request-ID`; bodies and query strings are never logged. With
`ENVIRONMENT=production` the app refuses to start on the built-in session secret.

Local dev without SQL Server: `DATABASE_URL=sqlite:///./balance_dev.db python scripts/init_dev_db.py`
(creates the schema + demo data; sign in as `admin` / `admin`). Tests: `pytest`.

## Frontend connection

The FleetTrack frontend talks to this backend through `FleetTrack Frontend/src/lib/api.ts` (its exported
functions keep their old names and types; inside they call `/api/v1/...`). Run the backend on port 8000 and the
frontend with `pnpm dev`; the Next.js rewrite proxies `/api/*` to the backend, so the session cookie is same-site.
If the frontend is served from another origin (e.g. a tunnel), add it to `CORS_ORIGINS`.

All 15 existing pages are connected: login, dashboard, customers, vehicles, tariffs, add contract, contract view,
contract print, rental invoices, payment / receipt / contra vouchers, PDC payables, PDC receivables, PDC clearances.

## Fleet module (`app/modules/fleet/`)

- `lookups.py`: dropdown data for the vehicle and contract forms (`/lookups/makes`, `/lookups/models?make_id=`, ...),
  returned with the original column names.
- `vehicles.py`, `tariffs.py`: `VT_Veh_VehicleMaster` and `VT_Veh_TariffGroupMaster`, with reference checks and
  delete protection.
- `contracts/`: contract create/edit/view, drivers, and the rental agreement PDF (ported from the FleetTrack backend).
- `rental_billing.py`: rental invoices for weekly, monthly and lease contracts. Invoices are draft Sales Invoices of
  voucher type `LEGACY_VOUCHER_RENTAL_INVOICE` (31) and post like any sales invoice. Rules, to confirm with the client:
  advance monthly invoices cover the month from the due date; in-arrears invoices cover last billed date to the day
  before the due date; month-end billing pro-rates a short first month by days; DiscountType 1 = percentage,
  2 = amount. Lines use the sales item types named "Rental Rate", "Rental Driver Charges",
  "Rental Additional Driver Charges", "Rental CDW" and "Rental PAI".

## Other modules

- **Banking** (`modules/banking`): bank reconciliation. `GET /bank-reconciliation` lists a bank ledger's postings
  with statement dates and gives book balance, uncleared deposits, unpresented cheques and the balance as per bank;
  `PUT` sets or clears statement dates.
- **Payroll** (`modules/payroll`): employees, pay heads, salary packages (additions minus deductions), holidays,
  daily attendance, monthly package assignment, bonus/deduction, advance payment (Salary Advance Dr / cash-bank Cr),
  monthly salary voucher (Salary Dr, Salary Advance Cr for advances recovered, cash-bank Cr), daily salary voucher
  for daily-wage staff, payslip PDF and email. Rules to confirm: loss of pay = package / days in month x absent days
  ("Half Day" = 0.5, absences on a holiday don't count); daily wage = dailyWage, half for a half day.
- **Assets** (`modules/assets`):
  - Vehicle finance: loan with an equal-EMI schedule (last instalment takes the rounding); finalising it issues one
    PDC payable per EMI.
  - Fixed assets: categories, assets, straight-line schedule with residual value, monthly depreciation run (one
    header per asset per month, as in the legacy tables), reverse the latest month, disposal with gain/loss.
    The legacy tables have no residual-value column, so it is derived as cost minus monthly charge x months.
  - Prepayments: an amount spread evenly over its months, posted by a monthly run.
  - Budgets: lines per ledger and budget-vs-actual variance.
  - Vehicle services: garages, service types, tyre/battery brands and suppliers, service records with tyre, battery,
    wheel alignment and rotation details, vehicles due for service, and registrations/insurance about to expire.
  - Documents: files attached to vehicles and contracts, stored under `UPLOAD_DIR` (the tables hold only the name).
  Automatic postings (depreciation `DEP<id>`, prepayments `PP<id>`, disposals `FAD<id>`) use the default Journal
  Voucher type. The depreciation and prepayment month is stored as a number `yyyymm`.
- **Reports** (`modules/reports`): trial balance, P&L, balance sheet, ledger statement, day book, cash book,
  outstanding, ageing, stock summary/ledger, VAT, sales/purchase registers, active contracts, vehicle utilisation.
  Each takes `format=json|pdf|xlsx`.
- **Prints** (`modules/prints`): `GET /prints/{kind}/{id}.pdf` for vouchers and invoices, and
  `POST /prints/{kind}/{id}/email` to send it. Email uses the `SMTP_*` settings; the SMTP tables in the legacy
  database are not read, so their stored passwords are never used or exposed.

Money in typed responses is returned as text ("100.00"); a few summary endpoints (calculations, previews,
reports) return plain JSON numbers, which the frontend already reads.

## Verify on the live database

1. Hard-coded ids (`LegacyIds`, overridable with `LEGACY_*`): account groups 26 debtors, 22 creditors, 27 cash,
   28 bank, 20 duties & taxes; ledgers 1 cash, 3 salary advance, 4 salary, 6/7 PDC payable/receivable,
   8/9 discounts, 1822 Salik, 1823 traffic fine; voucher types 31 rental, 32 Salik, 33 fine invoices; contract
   statuses 8 open / 9 closed; vehicle assignment statuses 10 active / 11 closed.
2. Item type names used by rental billing, fines and Salik (listed in the fleet section and `seed.py`).
3. Voucher types exist for "Daily Salary Voucher", "Advance Payment", "Monthly Salary Voucher" and "Journal Voucher".
4. How the desktop app stored `generatedMonth` (this backend writes `yyyymm`).
5. The rental billing and payroll rules marked "to confirm" above.

## Auth

`POST /api/v1/auth/login` sets an HttpOnly signed session cookie (`balance_session`). The frontend must send
requests with `credentials: "include"`. Users come from `tbl_User`; permissions from `tbl_Privilege`
(form + action, e.g. `frmPaymentVoucher` / `Save`); role 1 is admin. Plain-text legacy passwords are upgraded
to PBKDF2 hashes on first login. Changing a password ends that user's other sessions. Cross-site writes are
blocked by an Origin check.

## Architecture

```
app/
  main.py, api.py          app factory, router assembly (everything except /auth requires a session)
  core/                    config, database session, security, error handling
  db/models/               ORM models for all 233 legacy tables (generated by tools/generate_models.py)
  db/seed.py               demo reference data for new dev/test databases only
  shared/                  deps (user, privileges, financial year), pagination, CRUD factory,
                           document router factory
  accounting/              the engine every screen shares:
    numbering.py           voucher numbers + tbl_SuffixPrefix formatting
    ledger.py              double-entry postings to tbl_LedgerPosting (balance check)
    party_balance.py       bill-by-bill references in tbl_PartyBalance (New / Against / OnAccount)
    stock.py               tbl_StockPosting with unit conversion, negative-stock policy
    documents.py           generic voucher lifecycle: create, edit (revert + re-post), delete,
                           draft / post / unpost, audit trail (tbl_TransactionHistory)
    trade.py               invoice line math (gross, discount, tax, grand total)
  modules/
    auth, admin, masters (27 simple masters), accounts (groups, ledgers, customers, suppliers, taxes),
    vouchers (payment, receipt, journal, contra, credit/debit notes, PDC payable/receivable/clearance),
    sales (invoices, returns, quotations, delivery notes), purchase (invoices, orders),
    inventory (products, stock journal, physical stock), fleet (vehicles, tariffs, contracts, rental billing,
    check-in, fines, Salik), banking, payroll, assets (finance, fixed assets, prepayments, budgets, vehicle
    services, documents), reports, prints, lookups
deploy/                    systemd unit; Dockerfile at the top level
tests/                     end-to-end tests against an in-memory SQLite copy of the schema
```

Layering: router -> service (business rules) -> accounting engine -> ORM models.

## Posting rules (from the desktop forms)

- Payment: cash/bank Cr, line ledgers Dr. Receipt: the reverse. Contra Deposit: master account Dr.
- Sales invoice: customer Dr grand total; net Cr sales account, except item type 6 (Salik) -> ledger 1822 and
  8 (traffic fine) -> 1823; tax -> tax ledger Cr; bill discount -> Discount Allowed (8) Dr.
- Purchase invoice: supplier Cr; purchase account Dr; tax Dr; discount -> Discount Received (9) Cr; stock in.
- PDC payable: supplier Dr / PDC Payable (6) Cr; clearance moves it to the bank, or back to the party if bounced.
- Salary voucher: Salary (4) Dr salary + bonus - deductions - loss of pay; Salary Advance (3) Cr; cash/bank Cr net.
- Depreciation: depreciation ledger Dr / accumulated depreciation Cr. Disposal: asset Cr cost, accumulated
  depreciation Dr, cash/buyer Dr price, gain Cr or loss Dr.
- Opening balances: one-sided posting, voucher type 1, voucherNo = ledgerId, dated at the start of the year.

Hard-coded legacy ids are in `app/core/config.py` (`LegacyIds`) and can be overridden with `LEGACY_*` env vars.
