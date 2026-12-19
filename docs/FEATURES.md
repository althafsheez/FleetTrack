# Features and what they change in the database

For each feature: the endpoints (full list in [API.md](API.md)), the tables written, and the accounting
entries. Rules marked **to confirm** were taken from the desktop forms or chosen sensibly, but still need the
client's confirmation. Ledger and group numbers refer to the fixed ids in [DATABASE.md](DATABASE.md#fixed-ids).

## Who can delete

As in the desktop app, a delete needs the role privilege for that screen in `tbl_Privilege` (for example
`frmCustomer` / `Delete`). The admin role (1) has every privilege. The backend checks on every request. The
customers, vehicles and tariffs pages show the Delete button only to users who have it (`canDo()` in
`api.ts`). The desktop app had no delete for vehicles or contracts; the web app adds vehicle delete for roles
with the privilege, and contracts still have none (close them with check-in instead).

## How every voucher and invoice behaves

All vouchers and invoices go through `accounting/documents.py`, so these rules apply to every type below.

| Action | What happens in the database |
|---|---|
| **Save** | 1 row in the type's master table (e.g. `tbl_PaymentMaster`) + 1 row per line in its details table. The voucher number comes from the voucher type's numbering (`tbl_VoucherType`, `tbl_SuffixPrefix`). 1 row in `tbl_TransactionHistory` ("Adding"). |
| **Save as posted** | Also writes the accounting effects: rows in `tbl_LedgerPosting` (must balance), bill-by-bill rows in `tbl_PartyBalance`, stock rows in `tbl_StockPosting` where goods move. |
| **Save as draft** (payment, receipt, sales invoice, sales return, purchase invoice) | `isPosted = 0`; **no** ledger or stock rows. Bill allocations are parked in `tbl_PartyBalance_Unposted`. |
| **Post** a draft | Writes the ledger / party balance / stock rows and moves the parked allocations into `tbl_PartyBalance`. |
| **Unpost** | Removes the ledger / party balance / stock rows; the voucher stays as a draft. |
| **Edit** | All old effects are removed, the lines are rewritten, and the effects are written again (row ids change). `tbl_TransactionHistory` gets "Editing". |
| **Delete** | Effects, lines and master are removed (hard delete). `tbl_TransactionHistory` gets "Deleting" (number, amount, user, time only). |
| **Blocked** | Edit/delete is refused if another voucher has settled this voucher's bill (e.g. a receipt against an invoice): remove that one first. Dates must fall inside the financial year. |

## Masters and accounts

| Feature | Tables written | Notes |
|---|---|---|
| **Customer** add/edit | `tbl_AccountLedger` (group 26 Sundry Debtors) | No separate customer table. |
| … with opening balance | + `tbl_LedgerPosting`: one-sided row, voucher type 1, `voucherNo` = ledgerId, dated the first day of the financial year | Editing rewrites it; balance 0 removes it. |
| … with Bill-by-Bill | + `tbl_PartyBalance`: `referenceType = 'New'`, the credit period | Unticking removes it. Editing is refused once a receipt is matched against it. |
| Customer delete | Removes the ledger and its opening rows | Refused if the customer has any transaction or rental contract. |
| **Supplier** | Same as customer, group 22 Sundry Creditors | |
| **Ledger** (any account) | Same, any group | Default ledgers cannot be deleted or moved. |
| **Tax** | `tbl_Tax` + a ledger of the same name in group 20 Duties & Taxes | |
| Account groups, 27 simple masters, users, roles, privileges, settings, voucher types | Their own table only | Deletes refused while in use. |

## Vouchers

| Voucher | Accounting entries when posted |
|---|---|
| Payment | Cash/bank Cr; each line account Dr. Bill-by-bill lines settle supplier bills (`Against`) or leave `OnAccount`. |
| Receipt | Cash/bank Dr; each line account Cr; settles customer bills the same way. |
| Journal, credit note, debit note | Each line Dr or Cr as entered; must balance. |
| Contra | Deposit: master (cash/bank) Dr, lines Cr. Withdraw: the reverse. |
| PDC payable | Supplier Dr / PDC Payable (6) Cr. |
| PDC receivable | PDC Receivable (7) Dr / customer Cr. |
| PDC clearance | Cleared: PDC account → bank. Bounced: back to the party. A cleared PDC cannot be edited. |

## Sales, purchase, inventory

| Document | Entries / effects |
|---|---|
| Sales invoice | Customer Dr grand total; sales account Cr net; Salik lines (item type 6) Cr ledger 1822, traffic-fine lines (8) Cr 1823; tax Cr its tax ledger; bill discount Dr Discount Allowed (8); product lines move stock out (`tbl_StockPosting`). Tax per bill in `tbl_SalesBillTax`. |
| Sales return | The reverse of a sales invoice; stock comes back in. |
| Purchase invoice | Supplier Cr; purchase account Dr; tax Dr; discount Cr Discount Received (9); stock in. |
| Quotation, delivery note, purchase order | Their own tables only; no accounting. |
| Products | `tbl_Product` (+ unit conversions, standard rates, price lists). |
| Stock journal, physical stock | `tbl_StockPosting` only. Stock is valued at weighted average cost. Negative stock follows the `NegativeStockStatus` setting. |

## Fleet

| Feature | Tables written |
|---|---|
| **Vehicle** add/edit | `VT_Veh_VehicleMaster` (references checked; engine capacity must belong to the model). Delete refused if contracts, movements, services, etc. use it. |
| **Tariff group** | `VT_Veh_TariffGroupMaster` (rates up to 2 decimals). Delete refused while a vehicle uses it. |
| **Contract** create | `VT_ContractMaster` (status 8 Open) + `VT_ContractVehicleMaster` (the vehicle assignment, status 10 Active, km/fuel out) + `VT_ContractDriverDtls` (drivers). With `initialRentalInvoice`: a **draft** rental invoice (below). |
| **Rental invoice** | A **draft** sales invoice of voucher type 31 (`tbl_SalesMaster` / `tbl_SalesDetails`) with lines Rental Rate, Driver, Additional Driver, CDW, PAI. Updates the contract's `NextInvStDate`, `LastInvoiceDate`, `RentalInvoiced`. Deleting is allowed for the **latest draft** only and restores those dates. It reaches the ledgers when posted. |
| **Check-in** | Assignment: `DatetimeIn`, `KmIn`, fuel, location, status 11 Closed. Vehicle: `LatestKmRdg`. With `closeContract`: contract status 9 Closed + `ContractActualEndDate`. Returns km driven, days, and excess km. |
| **Closing invoice** | A draft sales invoice (type 31) for excess km, fuel and other charges; sets the contract's `RentalInvoiced`, `ExcessKmCharged`, `OtherChargesCharged`. |
| **Replace vehicle** | Old assignment closed (status 11, km in); new assignment (status 10); a row in `VT_Veh_VehicleReplacement`; old vehicle's km updated; contract's `VehicleId` changed. |
| **Traffic fine** add/edit/delete | `Traffic_Fine`. The contract is found from the vehicle and the date. |
| **Fine invoice** | A draft sales invoice of type 33 per contract (items Traffic Fine + Traffic Fine Surcharge → ledger 1823); fines get `VOUCHERNO`, `ISPOSTED = 1`; contract `FineInvoiced = 1`. |
| **Salik invoice** | A draft sales invoice of type 32 per contract (items Salik + Salik Surcharge → ledger 1822), tolls matched by plate; tolls get `INVOICENO`, `ISPOSTED = 1`; contract `SalikInvoiced = 1`. |

Rental billing rules (**to confirm**):
- Advance monthly invoices cover the month from the due date.
- In-arrears invoices cover from the last billed date to the day before the due date.
- Month-end billing pro-rates a short first month by days.
- Discount type 1 is a percentage, type 2 an amount.
- Allowed km = the contract's mileage cap, otherwise the tariff's allowed km per day × days.

## Banking

| Feature | Tables written |
|---|---|
| Bank reconciliation | Sets or clears the statement date and reconcile id on bank rows in `tbl_BankReconciliation`. No postings. Returns book balance, uncleared deposits, unpresented cheques and the balance as per bank. |

## Payroll

| Feature | Tables written / entries |
|---|---|
| Employee | `tbl_Employee` (code unique). Delete refused once paid or attended. |
| Salary package | `tbl_SalaryPackage` + `tbl_SalaryPackageDetails`; total = additions − deductions. |
| Attendance | `tbl_DailyAttendanceMaster` + `Details` for the day (saving a day replaces it). |
| Holidays, bonus/deduction, monthly package assignment | `tbl_Holiday`, `tbl_BonusDeduction`, `tbl_MonthlySalary` + `Details`. |
| Advance payment (type 26) | `tbl_AdvancePayment`; Salary Advance (3) Dr / cash-bank Cr. |
| Monthly salary voucher (type 27) | `tbl_SalaryVoucherMaster` + `Details`; Salary (4) Dr salary + bonus − deductions − loss of pay; Salary Advance (3) Cr advances recovered; cash-bank Cr net. One payment per employee per month. |
| Daily salary voucher (type 28) | `tbl_DailySalaryVoucherMaster` + `Details`; Salary (4) Dr / cash-bank Cr. Daily-wage staff only, one payment per day. |
| Payslip | PDF, or emailed; nothing written. |

Payroll rules (**to confirm**):
- Loss of pay = package ÷ days in month × absent days.
- A "Half Day" counts as 0.5 absent.
- Absences on a holiday don't count.
- Daily wage = `dailyWage` for Present, half for Half Day.

## Assets, finance, prepayments, budgets

| Feature | Tables written / entries |
|---|---|
| Vehicle finance | `tbl_FinanceHeader` + `tbl_FinanceDetail` (equal EMIs, the last takes the rounding; cheque numbers count up). **Finalise** creates one PDC payable per EMI (entries as PDC payable) and stores its id on the EMI. |
| Fixed asset category, asset | `tbl_FixedAssetCategory`, `tbl_FixedAssetMaster`. |
| Depreciation schedule | `tbl_FixedAssetDeprSchedule` (cost, monthly charge, period). Residual value has no column: it is cost − monthly charge × months (**to confirm**). |
| Depreciation run (month) | Per asset: `tbl_FixedAssetDepreciationHeader` + 2 detail rows; journal `DEP<id>`: depreciation Dr / accumulated depreciation Cr; the schedule's balance goes down. Only the latest month can be reversed. |
| Disposal | `tbl_FixedAssetDisposalDetails`; journal `FAD<id>`: asset Cr cost, accumulated depreciation Dr, cash/buyer Dr price, gain Cr or loss Dr; asset made inactive. |
| Prepayment | `tbl_PrepaymentSchedule`; each monthly run adds `tbl_Prepayments` + journal `PP<id>`: expense Dr / prepaid Cr. |
| Budget | `tbl_BudgetMaster` + `tbl_BudgetDetails`; variance compares with actual postings (nothing written). |
| Vehicle service | `VT_VehicleServiceHeader` + services + tyre / battery / wheel alignment / rotation detail tables; vehicle `LatestKmRdg`, `NextDueService`, `AlertDate` updated. |
| Vehicle / contract documents | Row in `VT_Veh_VehicleDocuments` / `VT_ContractDocuments` + the file under `UPLOAD_DIR`. |

The `DEP`, `FAD` and `PP` journals use the default Journal Voucher type. Months are stored as `yyyymm`
(**to confirm**: see [DATABASE.md](DATABASE.md#verify-on-the-live-database)).

## Reports, prints, email

All read-only. Reports: trial balance, P&L, balance sheet, ledger statement, day book, cash book, outstanding,
ageing, stock summary, stock ledger, VAT, sales register, purchase register, active contracts and vehicle
utilisation. Each comes as `format=json|pdf|xlsx`.

- Income and expense reset each financial year; earlier results show as "P&L brought forward".
- Prints: 16 voucher/invoice types as PDF, with or without letterhead, plus payslips.
- Email sends the same PDF through the `SMTP_*` settings.
