# Architecture

```
Browser ──> Next.js frontend (pages call src/lib/api.ts)
              │  /api/*  is proxied by next.config.ts to the backend
              ▼
           FastAPI backend   /api/v1/...
              │  router → service → accounting engine → ORM models
              ▼
           SQL Server (the existing Balance database)
```

The browser path is `/api/api/v1/...`: the first `/api` is the Next.js proxy, `/api/v1` is the backend
prefix. The session cookie is set by the backend and travels through the proxy, so it is same-site.

## Backend layout (`FleetTrack Backend/`)

```
app/
  main.py            app factory: CORS, CSRF origin check, request logging, error handlers, /health
  api.py             mounts every module router under /api/v1 (all need a session except /auth)
  core/              config (.env settings + fixed legacy ids), database engine/session, errors,
                     password hashing + session tokens, outgoing mail
  db/
    base.py          Base class and the LegacyId / Money column types
    models/          ORM classes for all 233 legacy tables (GENERATED, do not edit by hand)
    seed.py          demo data for empty dev/test databases only
  shared/            used by every module:
    deps.py          current user, privilege checks, financial year
    crud.py          factory that builds list/get/create/update/delete for simple masters
    documents_api.py factory that builds the endpoints for any voucher/invoice type
    pagination.py, schemas.py, money.py
  accounting/        the engine every transaction shares:
    documents.py     voucher lifecycle: create, edit (reverse + re-post), delete, draft/post/unpost, audit
    numbering.py     voucher numbers with tbl_SuffixPrefix prefixes/suffixes
    ledger.py        double-entry rows in tbl_LedgerPosting (refuses unbalanced entries)
    party_balance.py bill-by-bill rows in tbl_PartyBalance (New / Against / OnAccount)
    stock.py         tbl_StockPosting with unit conversion and the negative-stock setting
    trade.py         invoice line maths (gross, discount, tax, total)
    exchange.py, voucher_types.py, audit.py
  modules/           one folder per business area (see below)
tests/               end-to-end API tests on an in-memory SQLite copy of the schema
tools/               generate_models.py (ORM from the schema dump), generate_api_docs.py (docs/API.md)
scripts/init_dev_db.py  creates a local SQLite database with demo data (refuses SQL Server)
deploy/              systemd unit;  Dockerfile at the top of the backend folder
```

Each module folder has `router.py` (HTTP endpoints), and usually `schemas.py` (request/response shapes) and
`service.py` / `services.py` (business rules). Simple masters have no service: they are declared in one line
with `CrudResource` and get their endpoints from `shared/crud.py`.

| Module | What is in it |
|---|---|
| `auth` | login, logout, current user, change password |
| `admin` | users, roles, privileges, company, financial years, settings, voucher types, numbering |
| `masters` | 27 simple masters (areas, units, brands, designations, pay heads, holidays, ...) |
| `accounts` | account groups, ledgers, customers, suppliers, taxes, opening balances, balances, open bills |
| `vouchers` | payment, receipt, journal, contra, credit/debit notes, PDC payable/receivable/clearance |
| `sales` | sales invoice, sales return, quotation, delivery note |
| `purchase` | purchase invoice, purchase order |
| `inventory` | products, stock journal, physical stock |
| `fleet` | vehicles, tariffs, lookups, `contracts/`, rental billing, check-in, fines, Salik |
| `banking` | bank reconciliation |
| `payroll` | employees, packages, attendance, advances, monthly and daily salary vouchers, payslips |
| `assets` | vehicle finance, fixed assets, prepayments, budgets, vehicle services, documents |
| `reports` | 15 reports; `export.py` turns any report into PDF or Excel |
| `prints` | printable PDFs of vouchers and invoices, and emailing them |
| `lookups` | small dropdown endpoints shared by pages |

## Where to find things

| You want | Look in |
|---|---|
| The endpoint behind a URL | search the path in [API.md](API.md), then its tag tells you the module |
| What happens when a customer is saved | `modules/accounts/service.py` → `save_ledger`, `_post_opening` |
| How any voucher is saved, edited, deleted | `accounting/documents.py` (`DocumentService`) |
| The rules of one voucher type | `modules/vouchers/services.py` (each class's `master_values`, `validate`, `apply`) |
| The accounting entries of a voucher | the `apply` method of its service class |
| Sales / purchase invoice maths | `accounting/trade.py`, `modules/sales/services.py`, `modules/purchase/services.py` |
| Rental invoice schedule | `modules/fleet/rental_billing.py` |
| Check-in, fines, Salik | `modules/fleet/operations.py` |
| Contract create / edit / print | `modules/fleet/contracts/` (`service.py`, `repository.py`, `pdf.py`) |
| Who may call an endpoint | `require_privilege("frmX", "Action")` on the route; `shared/deps.py` |
| Fixed ids (cash ledger, debtors group, ...) | `core/config.py` → `LegacyIds` |
| A table's columns | `db/models/<area>.py` |
| What the frontend calls | `FleetTrack Frontend/src/lib/api.ts` |

## Rules the code follows

- The database is authoritative: no tables, columns or constraints are changed (one approved exception:
  `tbl_User.password` widened to `VARCHAR(255)`, see [DATABASE.md](DATABASE.md)).
- `db/models/` is generated by `tools/generate_models.py` from the FleetTrack schema dump. Change the
  generator (for example `COLUMN_OVERRIDES`), never the generated files.
- Every write happens in one database transaction per request: if anything fails, nothing is saved.
- Every voucher's ledger postings must balance, or the save is refused.
- Business rules taken from the desktop forms are commented in the code; rules not yet confirmed by the
  client are marked `[confirm]`.
