# FleetTrack: project overview

FleetTrack is the web replacement for **Balance**, a Windows desktop ERP used by a UAE car-rental company.
Balance is a customised fork of Open Miracle (an open-source accounting ERP) with a car-rental module added.
The web app keeps using Balance's **existing SQL Server database**: the same `tbl_*` (accounting) and `VT_*`
(fleet) tables, with no redesign.

| Part | Folder | Technology |
|---|---|---|
| Backend | `FleetTrack Backend/` | Python, FastAPI, SQLAlchemy 2 ORM, Pydantic v2, pyodbc |
| Frontend | `FleetTrack Frontend/` | Next.js, TypeScript |
| Database | the client's SQL Server | the legacy Balance schema (233 tables) |

Working branch: `balance-erp-backend`. It replaced the earlier FleetTrack backend completely; the frontend
pages were kept and reconnected through `FleetTrack Frontend/src/lib/api.ts`.

## Core business workflow

Customer → Vehicle → Tariff → Contract → Checkout → Active rental → Fines / Salik → Check-in → Invoice → Receipt

| Step | Backend | Frontend page |
|---|---|---|
| Customer | `/customers` | Customers |
| Vehicle | `/vehicles` | Vehicles |
| Tariff | `/vehicle-tariff-groups` | Tariffs |
| Contract + checkout | `/contracts` (creates the vehicle assignment and first rental invoice) | Contracts (add / view / print) |
| Active rental billing | `/rental-invoices`, `/contracts/{id}/rental-invoices` | Rental Invoices |
| Fines / Salik | `/traffic-fines`, `/salik-tolls` (+ `/invoice`) | none yet |
| Vehicle replacement | `/contracts/{id}/replace-vehicle` | none yet |
| Check-in | `/contracts/{id}/check-in` | none yet |
| Closing invoice | `/contracts/{id}/closing-invoice` | none yet |
| Receipt | `/receipt-vouchers` | Receipt Vouchers |
| Registers | `/rental-invoices/register`, `/receipt-vouchers` | Rental Invoices, Receipt Vouchers |

Everything else Balance did (full accounting, sales, purchase, inventory, payroll, fixed assets, banking,
reports) is in the backend too; see [CURRENT_STATE.md](CURRENT_STATE.md).

## Documents

- [CURRENT_STATE.md](CURRENT_STATE.md): what is built, what is verified, what is missing
- [ARCHITECTURE.md](ARCHITECTURE.md): code layout and where to find things
- [FEATURES.md](FEATURES.md): every feature and what it changes in the database
- [DATABASE.md](DATABASE.md): database rules, fixed ids, links between tables, open questions
- [TESTING.md](TESTING.md): automated tests and how to test by hand
- [SETUP.md](SETUP.md): running locally and in production
- [API.md](API.md): every endpoint (generated from the code)
