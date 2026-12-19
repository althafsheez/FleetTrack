# FleetTrack MVP

FleetTrack is a vehicle rental and fleet-management MVP built around an existing MSSQL ERP database. It combines fleet masters, rental contracts, invoicing, payments, PDC workflows, bank reconciliation, traffic fines, purchase documents, and vehicle finance into a web application for daily rental operations.

The project is intentionally practical: it preserves the legacy database schema, uses generated SQLAlchemy mappings as read-only table definitions, and adds FastAPI/Next.js workflows around verified business slices.

## Screenshots

Customer identifiers in the customer-management screen have been redacted.

### Sign in

![FleetTrack sign-in screen](reference/screenshots/login.png)

### Customer Management

![FleetTrack customer-management screen with redacted customer data](reference/screenshots/customers-anonymized.png)

### Vehicle Management

![FleetTrack vehicle-management screen](reference/screenshots/vehicles.png)

### Vehicle Tariffs

![FleetTrack vehicle-tariff screen](reference/screenshots/tariffs.png)

### Rental Contracts

![FleetTrack add-contract screen](reference/screenshots/contracts.png)

## Tech Stack

- **Backend:** FastAPI, Python, SQLAlchemy 2 ORM, Pydantic v2, pyodbc
- **Database:** the client's existing Balance SQL Server database (233 legacy tables, unchanged apart from one
  approved column widening)
- **Frontend:** Next.js, TypeScript
- **Backend structure:** router -> service -> shared accounting engine -> generated ORM models

## What Is Implemented

The backend covers what the Balance desktop ERP did on this database: accounting, vouchers, PDCs, sales,
purchase, inventory, the rental workflow (vehicles, tariffs, contracts, rental billing, check-in, fines, Salik),
banking, payroll, fixed assets, vehicle finance, reports with PDF / Excel export, print PDFs and email.
The 15 existing frontend pages are connected; most other features have no page yet.

Only sign-in has been verified on the live database so far; everything else is tested on an SQLite copy of the
schema (74 backend tests, 95 frontend smoke steps). Details, gaps and known issues:
[`docs/CURRENT_STATE.md`](docs/CURRENT_STATE.md).

## Repository Layout

```text
FleetTrack/
├── FleetTrack Backend/       # FastAPI backend (see docs/ARCHITECTURE.md)
│   ├── app/
│   │   ├── main.py           # app setup, security middleware, health checks
│   │   ├── api.py            # mounts every module under /api/v1
│   │   ├── core/             # settings, database, security, errors, mail
│   │   ├── db/models/        # generated ORM models for all legacy tables (read-only)
│   │   ├── accounting/       # shared engine: numbering, ledger, bill-by-bill, stock, voucher lifecycle
│   │   ├── shared/           # privileges, CRUD and document router factories
│   │   └── modules/          # one folder per business area
│   ├── tests/                # end-to-end API tests (SQLite)
│   ├── tools/                # model and API-doc generators, frontend smoke tests
│   └── Dockerfile, deploy/   # production
├── FleetTrack Frontend/      # Next.js frontend; pages call src/lib/api.ts
├── docs/                     # project documentation
└── reference/                # screenshots and reference material
```

## Quick Start

```bash
cd "FleetTrack Backend"
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # set DB_* and SESSION_SECRET; see docs/SETUP.md
uvicorn app.main:app --reload --port 8000
```

```bash
cd "FleetTrack Frontend"
pnpm install
pnpm dev
```

- Frontend: `http://localhost:3000`
- Backend API docs: `http://127.0.0.1:8000/docs`

Full setup, settings and deployment: [`docs/SETUP.md`](docs/SETUP.md).

## Documentation

- [`docs/PROJECT.md`](docs/PROJECT.md) - overview and the rental workflow
- [`docs/CURRENT_STATE.md`](docs/CURRENT_STATE.md) - what is built, verified and missing
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) - code layout and where to find things
- [`docs/FEATURES.md`](docs/FEATURES.md) - what each feature changes in the database
- [`docs/DATABASE.md`](docs/DATABASE.md) - database rules, fixed ids, table links
- [`docs/TESTING.md`](docs/TESTING.md) - automated and manual testing
- [`docs/SETUP.md`](docs/SETUP.md) - setup and deployment
- [`docs/API.md`](docs/API.md) - every endpoint (generated)

## Development Notes

- Do not edit `FleetTrack Backend/app/db/models/` by hand; change `tools/generate_models.py` instead.
- Do not change the SQL Server tables to fit the app.
- Test writes on a copy of the database, not the live one.
- After changing routes, regenerate `docs/API.md` with `python tools/generate_api_docs.py`.
