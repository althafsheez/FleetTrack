# Database

The backend runs on the client's existing Balance SQL Server database. The database is the authority: the
code adapts to it, and tables, columns, constraints and foreign keys are not changed.

## The one schema change

`tbl_User.password` was widened to `VARCHAR(255) NULL` on the live database (approved by the user and done
by the user's own Claude Code session). It is needed for PBKDF2 password hashes (about 90 characters).

- Do not run that change again, and do not revert it.
- `tools/generate_models.py` keeps the 255 length through `COLUMN_OVERRIDES`.
- The legacy password stored procedures (`LoginCheck`, `UserAdd`, ...) expect 50-character plain text and
  must not be used. Create users and change passwords through the web API.
- Old plain-text passwords still work and are replaced by a hash the first time each user signs in.

## How the code maps the tables

- `FleetTrack Backend/app/db/models/` has an ORM class for each of the 233 tables. It is generated from the
  FleetTrack schema dump with `tools/generate_models.py`; never edit it by hand.
- Ids that are `DECIMAL`/`NUMERIC` in the legacy schema are read as whole numbers (`LegacyId` type).
- Tables without a primary key (for example `VT_Veh_VehicleDocuments`) are written with SQL Core statements.

## Fixed ids

The desktop app hard-codes these ids, and so does this backend. They are in `app/core/config.py` →
`LegacyIds` and can be changed without code changes with `LEGACY_*` variables in `.env` (for example
`LEGACY_LEDGER_SALIK=1822`).

| Kind | Id | Meaning |
|---|---|---|
| Account group | 26 / 22 | Sundry Debtors (customers) / Sundry Creditors (suppliers) |
| Account group | 27 / 28 / 29 | Cash in hand / Bank accounts / Bank OD |
| Account group | 20 | Duties & taxes (tax ledgers) |
| Ledger | 1 | Cash |
| Ledger | 3 / 4 | Salary Advance / Salary |
| Ledger | 6 / 7 | PDC Payable / PDC Receivable |
| Ledger | 8 / 9 | Discount Allowed / Discount Received |
| Ledger | 12 | Forex gain / loss |
| Ledger | 1822 / 1823 | Salik / Traffic fine income |
| Voucher type | 1 / 2 | Opening balance / opening stock |
| Voucher type | 31 / 32 / 33 | Rental / Salik / Traffic fine invoices (all "Sales Invoice" types) |
| Sales item type | 6 → 1822, 8 → 1823 | Salik and fine lines post to those ledgers |
| Contract status | 8 / 9 | Open / Closed |
| Vehicle assignment status | 10 / 11 | Active / Closed |
| Role | 1 | Admin (all privileges) |

Item type **names** are also looked up: "Rental Rate", "Rental Driver Charges", "Rental Additional Driver
Charges", "Rental CDW", "Rental PAI", "Rental Excess KM", "Rental Fuel Charges", "Other Charges", "Salik",
"Salik Surcharge", "Traffic Fine", "Traffic Fine Surcharge".

## How the main tables link

| From | To | Through |
|---|---|---|
| Customer / supplier / any account | `tbl_AccountLedger` | `ledgerId`; `accountGroupId` → `tbl_AccountGroup` |
| Any posted voucher | its ledger rows | `tbl_LedgerPosting.voucherTypeId` + `voucherNo` |
| Bills and payments against them | `tbl_PartyBalance` | `voucherTypeId` + `voucherNo` (the bill) and `againstVoucherTypeId` + `againstVoucherNo` (the payment); open amount = debit − credit per bill |
| Stock movements | `tbl_StockPosting` | `voucherTypeId` + `voucherNo`, `productId` |
| Contract | customer | `VT_ContractMaster.CustomerId` → `tbl_AccountLedger.ledgerId` |
| Contract | vehicles over time | `VT_ContractVehicleMaster.ContractId` (one row per assignment; the latest is the current vehicle) |
| Rental / fine / Salik invoice | contract | `tbl_SalesMaster` of voucher type 31 / 32 / 33, `contractRefNo`; the contract also on the bill in `tbl_PartyBalance.contractId` |
| Fine / toll | contract | found by vehicle (plate) and the assignment's time window |
| Vehicle finance EMI | PDC payable | `tbl_FinanceDetail.PDCId` → `tbl_PDCPayableMaster` |
| Depreciation row | asset schedule | `tbl_FixedAssetDepreciationHeader.depreciationSchedule` → `tbl_FixedAssetDeprSchedule` |
| Every voucher | audit trail | `tbl_TransactionHistory` (voucher type, number, amount, user, time) |

## Deleting

All deletes are **hard** deletes; the legacy tables have no "is deleted" column.
- Masters are refused while in use.
- Vouchers are refused while another voucher settles their bill.
- Automatic runs (depreciation, prepayments, rental invoices) can only be removed latest first.
- `tbl_TransactionHistory` keeps a line for every voucher deletion, without its contents.

`tbl_SalesMaster_Deleted` / `tbl_SalesDetails_Deleted` exist, but the desktop code never writes to them. A
database trigger might. Check with `SELECT name, OBJECT_NAME(parent_id) FROM sys.triggers;`.

## Verify on the live database

Nothing below has been checked on the live database yet.

1. The fixed ids in the table above exist and mean what is listed.
2. The item type names above exist with exactly that spelling.
3. Voucher types exist for "Daily Salary Voucher", "Advance Payment", "Monthly Salary Voucher" and
   "Journal Voucher" (the dev seed uses 28, 26, 27).
4. How the desktop app stored `generatedMonth` in `tbl_FixedAssetDepreciationHeader` and `tbl_Prepayments`.
   This backend writes `yyyymm`, e.g. 202603.
5. Whether a trigger copies deleted sales invoices (see above).

Test writes on a **copy** of the database first ([TESTING.md](TESTING.md#3-manual-testing)).
