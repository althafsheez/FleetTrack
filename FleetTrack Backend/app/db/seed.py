"""Minimal Open Miracle / Balance reference data for a *new* database (local development and tests).

Production runs against the existing legacy database, which already contains all of this; never run
the seed there. Ids match the values the desktop app hard-codes (see LegacyIds in app/core/config.py).
"""
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db import models as m

GROUPS = [
    # id, name, under, nature, affects gross profit
    (1, "Capital Account", 0, "Liabilities", "No"),
    (2, "Current Liabilities", 0, "Liabilities", "No"),
    (3, "Loans (Liability)", 0, "Liabilities", "No"),
    (4, "Fixed Assets", 0, "Assets", "No"),
    (5, "Investments", 0, "Assets", "No"),
    (6, "Current Assets", 0, "Assets", "No"),
    (10, "Direct Income", 0, "Income", "Yes"),
    (11, "Indirect Income", 0, "Income", "No"),
    (12, "Direct Expenses", 0, "Expenses", "Yes"),
    (13, "Indirect Expenses", 0, "Expenses", "No"),
    (14, "Sales Account", 0, "Income", "Yes"),
    (15, "Purchase Account", 0, "Expenses", "Yes"),
    (20, "Duties & Taxes", 2, "Liabilities", "No"),
    (22, "Sundry Creditors", 2, "Liabilities", "No"),
    (26, "Sundry Debtors", 6, "Assets", "No"),
    (27, "Cash-in-Hand", 6, "Assets", "No"),
    (28, "Bank Account", 6, "Assets", "No"),
    (29, "Bank OD A/c", 3, "Liabilities", "No"),
    (30, "Loans & Advances (Asset)", 6, "Assets", "No"),
]

LEDGERS = [
    (1, "Cash", 27), (2, "Profit And Loss", 1), (3, "Salary Advance", 30), (4, "Salary", 13),
    (6, "PDC Payable", 2), (7, "PDC Receivable", 6), (8, "Discount Allowed", 13), (9, "Discount Received", 11),
    (10, "Sales Account", 14), (11, "Purchase Account", 15), (12, "Forex Gain/Loss", 11),
    (13, "Rental Income", 10), (1822, "Salik Income", 10), (1823, "Traffic Fine Income", 10),
]

VOUCHER_TYPES = [
    (1, "Opening Balance"), (2, "Opening Stock"), (3, "Contra Voucher"), (4, "Payment Voucher"),
    (5, "Receipt Voucher"), (6, "Journal Voucher"), (7, "PDC Payable"), (8, "PDC Receivable"),
    (9, "PDC Clearance"), (10, "Purchase Order"), (13, "Purchase Invoice"),
    (15, "Sales Quotation"), (17, "Delivery Note"), (19, "Sales Invoice"), (20, "Sales Return"),
    (22, "Credit Note"), (23, "Debit Note"), (24, "Stock Journal"), (25, "Physical Stock"),
    (26, "Advance Payment"), (27, "Monthly Salary Voucher"), (28, "Daily Salary Voucher"),
]
# Extra Sales Invoice voucher types the rental screens use (ids match LegacyIds).
SALES_INVOICE_TYPES = [(31, "Rental Invoice"), (32, "Salik Invoice"), (33, "Traffic Fine Invoice")]

SETTINGS = [("NegativeStockStatus", "Ignore"), ("Tax", "Yes"), ("MultiCurrency", "No"), ("Printer", "Laser")]


def seed(db: Session, *, admin_password: str = "admin", year: int | None = None) -> None:
    now = datetime.now()
    year = year or now.year
    common = {"extraDate": now, "extra1": "", "extra2": ""}
    db.add(m.Role(roleId=1, role="Admin", narration="", **common))
    db.add(m.User(userId=1, userName="admin", password=hash_password(admin_password), active=True, roleId=1,
                  narration="", **common))
    db.add(m.Company(companyId=1, companyName="Demo Rent A Car LLC", mailingName="Demo Rent A Car LLC",
                     currencyId=1, financialYearFrom=datetime(year, 1, 1), booksBeginingFrom=datetime(year, 1, 1),
                     **common))
    db.add(m.FinancialYear(financialYearId=1, fromDate=datetime(year, 1, 1), toDate=datetime(year, 12, 31, 23, 59, 59),
                           **common))
    db.add(m.Currency(currencyId=1, currencySymbol="AED", currencyName="UAE Dirham", subunitName="Fils",
                      noOfDecimalPlaces=2, isDefault=True, narration="", **common))
    db.add(m.ExchangeRate(exchangeRateId=1, currencyId=1, date=datetime(year, 1, 1), rate=1, narration="", **common))
    for gid, name, under, nature, agp in GROUPS:
        db.add(m.AccountGroup(accountGroupId=gid, accountGroupName=name, groupUnder=under, nature=nature,
                              affectGrossProfit=agp, isDefault=True, narration="", **common))
    for lid, name, group in LEDGERS:
        db.add(m.AccountLedger(ledgerId=lid, ledgerName=name, mailingName=name, accountGroupId=group,
                               openingBalance=0, crOrDr="Dr", isDefault=True, billByBill=False, creditPeriod=0,
                               creditLimit=0, narration="", **common))
    for vid, kind in VOUCHER_TYPES:
        db.add(m.VoucherType(voucherTypeId=vid, voucherTypeName=kind, typeOfVoucher=kind,
                             methodOfVoucherNumbering="Automatic", isTaxApplicable=kind in ("Sales Invoice", "Sales Return", "Purchase Invoice"),
                             isActive=True, isDefault=True, narration="", **common))
    for vid, name in SALES_INVOICE_TYPES:
        db.add(m.VoucherType(voucherTypeId=vid, voucherTypeName=name, typeOfVoucher="Sales Invoice",
                             methodOfVoucherNumbering="Automatic", isTaxApplicable=True, isActive=True, isDefault=False,
                             narration="", **common))
    db.add(m.Tax(taxId=1, taxName="NA", applicableOn="Product", rate=0, calculatingMode="Bill Amount",
                 isActive=True, narration="", **common))
    db.add(m.Unit(unitId=1, unitName="Nos", formalName="Numbers", noOfDecimalplaces=0, narration="", **common))
    db.add(m.Godown(godownId=1, godownName="Main Location", narration="", **common))
    db.add(m.Rack(rackId=1, rackName="NA", godownId=1, narration="", **common))
    db.add(m.Area(areaId=1, areaName="NA", narration="", **common))
    db.add(m.Route(routeId=1, routeName="NA", areaId=1, narration="", **common))
    db.add(m.ProductGroup(groupId=1, groupName="Primary", groupUnder=0, narration="", **common))
    db.add(m.PricingLevel(pricinglevelId=1, pricinglevelName="NA", narration="", **common))
    for i, (name, status) in enumerate(SETTINGS, start=1):
        db.add(m.Settings(settingsId=i, settingsName=name, status=status, **common))
    # Ids the desktop app tests for: 6 Salik toll, 7 Salik surcharge, 8 traffic fine, 9 fine surcharge, 23 parking.
    # Rental lines are found by name (see app/modules/fleet/rental_billing.py).
    for i, name in [(1, "Rental Rate"), (2, "Rental Driver Charges"), (3, "Rental Additional Driver Charges"),
                    (4, "Rental CDW"), (5, "Rental PAI"), (6, "Salik"), (7, "Salik Surcharge"), (8, "Traffic Fine"),
                    (9, "Traffic Fine Surcharge"), (10, "Other Charges"), (11, "Rental Excess KM"),
                    (12, "Rental Fuel Charges"), (23, "Parking")]:
        db.add(m.SalesDetailItemType(ItemType=i, ItemTypeName=name, IsActive=True, TaxId=1))
    seed_fleet(db)
    db.commit()


def _fill(table, values: dict) -> dict:
    """Give every NOT NULL column without a value a neutral default."""
    out = dict(values)
    for col in table.columns:
        if col.name in out or col.nullable or col.primary_key and col.autoincrement is True:
            continue
        try:
            py = col.type.python_type
        except NotImplementedError:  # pragma: no cover
            py = str
        out[col.name] = {int: 1, bool: False, str: "", datetime: datetime(2000, 1, 1)}.get(py, 0)
    return out


def seed_fleet(db: Session) -> None:
    """One usable row per fleet reference table, so the vehicle and contract forms have options."""
    from sqlalchemy import insert

    def add(obj, **values):
        table = getattr(obj, "__table__", obj)
        db.execute(insert(table).values(**_fill(table, values)))

    add(m.VtVehStateMaster, StateId=1, StateName="Dubai")
    add(m.VtVehPlateCategoryMaster, PlateCategoryId=1, PlateCategoryName="Private", StateId=1)
    add(m.VtVehPlateCodeMaster, PlateCodeId=1, PlateCodeName="A", PlateCategoryId=1, Code="A")
    add(m.VtVehMakeMaster, MakeId=1, MakeName="Toyota")
    add(m.VtVehModelMaster, ModelId=1, ModelName="Corolla", MakeId=1)
    add(m.VtVehEngineCapacityMaster, EngineCapacityId=1, EngineCapacity="1.6L", ModelId=1)
    add(m.VtVehTypeMaster, TypeId=1, TypeName="Sedan")
    add(m.VtVehFuelTypeMaster, FuelTypeId=1, FuelTypeName="Petrol")
    add(m.VtVehFuelCapacityUnitMaster, FuelCapUnitId=1, FuelCapUnit="Litre")
    add(m.VtVehTransmissionMaster, TransmissionId=1, TransmissionName="Automatic")
    add(m.VtVehColourMaster, ColourId=1, ColourName="White")
    add(m.VtVehInsurancePolicyMaster, InsurancePolicyId=1, InsurancePolicyNo="POL-001")
    add(m.VtVehInsuranceCompanyMaster, InsuranceCompanyId=1, InsuranceCompanyName="Demo Insurance")
    add(m.VtVehInsuranceTypeMaster, InsuranceTypeId=1, InsuranceTypeName="Comprehensive")
    add(m.VtVehTCNoMaster, TCNoId=1, TCNo="TC-001")
    add(m.VtVehTariffGroupMaster, TariffGroupId=1, TariffGroupName="Economy", DailyRate=100, WeeklyRate=600,
        MonthlyRate=2000, AllowedKmsPerDay=250)
    add(m.VtVehLocationMaster, LocationId=1, LocationName="Main Branch")
    add(m.VtCompanyBranchMaster, BranchId=1, BranchName="Head Office")
    for sid, name, kind in [(1, "Available", 1), (8, "Open", 2), (9, "Closed", 2), (10, "Active", 3), (11, "Closed", 3), (16, "Open", 4)]:
        add(m.VtStatusMaster, StatusId=sid, StatusName=name, StatusTypeId=kind)
    for cid, name in [(1, "Daily"), (2, "Weekly"), (3, "Monthly"), (4, "Lease")]:
        add(m.VehicleContractType, contractType=cid, contractTypeName=name, contractTypeCode=name[:1])
    add(m.VtVisaType, Id=1, Name="Resident")
    add(m.VtDLTypes, DLTypeId=1, DLTypeName="UAE")
    add(m.t_VT_Nationality, NationalityId="ARE", NationalityName="United Arab Emirates")
    add(m.VtVehFuelLevelMaster, FuelLevelId=1, FuelLevel="Full")
    add(m.PaymentMode, paymentMode=1, paymentModeName="Cash")
    for did, name in [(1, "Percentage"), (2, "Amount")]:
        add(m.t_VT_DiscountType, DiscountTypeId=did, DiscountType=name)
    for bid, name in [(1, "Month End"), (2, "Date to Date")]:
        add(m.t_tbl_SalesInvoiceBillingType, invoiceTypeId=bid, invoiceTypeName=name)
