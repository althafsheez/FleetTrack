from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, status
from pydantic import Field
from sqlalchemy import select

from app.core.exceptions import NotFound
from app.db import models as m
from app.shared.crud import CrudResource, build_router
from app.shared.deps import CurrentUserDep, DbSession, FinancialYearDep, require_privilege
from app.shared.pagination import PageParams, page_params, paginate
from app.shared.schemas import APIModel

from . import services as s

router = APIRouter()


# ------------------------------------------------------------------ vehicle finance
class FinanceIn(APIModel):
    financeNo: str | None = None
    docDate: datetime
    vehicleId: int | None = None
    assetId: int | None = None
    purchaseMasterId: int | None = None
    ledgerId: int = Field(description="Finance company / bank loan account")
    bankId: int = Field(description="Bank the EMI cheques are drawn on")
    purchasedAmount: Decimal = Field(gt=0)
    loanAmount: Decimal = Field(gt=0)
    noOfInstallments: int = Field(gt=0, le=240)
    firstEmiDate: datetime
    chequeNoFrom: str | None = Field(None, description="First cheque number; later EMIs count up from it")
    narration: str | None = None


finance = APIRouter(prefix="/vehicle-finance", tags=["Vehicle finance"])
FIN = "frmVehicleFinance"


@finance.get("", dependencies=[require_privilege(FIN, "View")])
def list_finance(db: DbSession, page: PageParams = Depends(page_params)):
    data = paginate(db, select(m.FinanceHeader).order_by(m.FinanceHeader.financeHeaderId.desc()), page)
    data["items"] = [s.finance_out(db, x) for x in data["items"]]
    return data


@finance.get("/{finance_id}", dependencies=[require_privilege(FIN, "View")])
def get_finance(finance_id: int, db: DbSession):
    header = db.get(m.FinanceHeader, finance_id)
    if header is None:
        raise NotFound(f"Finance {finance_id} not found")
    return s.finance_out(db, header)


@finance.post("", status_code=status.HTTP_201_CREATED, dependencies=[require_privilege(FIN, "Save")],
              summary="Create a loan with its EMI schedule (equal instalments, last absorbs rounding)")
def create_finance(body: FinanceIn, db: DbSession, user: CurrentUserDep):
    return s.finance_out(db, s.create_finance(db, body, user))


@finance.post("/{finance_id}/finalize", dependencies=[require_privilege(FIN, "Save")],
              summary="Issue one PDC payable per EMI to the finance company")
def finalize_finance(finance_id: int, db: DbSession, user: CurrentUserDep, fy: FinancialYearDep):
    return s.finance_out(db, s.finalize_finance(db, finance_id, user, fy))


@finance.delete("/{finance_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[require_privilege(FIN, "Delete")])
def delete_finance(finance_id: int, db: DbSession):
    s.delete_finance(db, finance_id)


# ------------------------------------------------------------------ fixed assets
class ScheduleIn(APIModel):
    cost: Decimal = Field(gt=0)
    residualValue: Decimal = Field(Decimal(0), ge=0)
    periodFrom: datetime
    months: int | None = Field(None, gt=0, description="Defaults to the asset's or category's period")


class DisposalIn(APIModel):
    date: datetime
    disposalType: int
    sellingPrice: Decimal = Field(Decimal(0), ge=0)
    receivedLedgerId: int = Field(description="Cash, bank or buyer account the sale price goes to")


router.include_router(build_router(CrudResource(
    m.FixedAssetCategory, "/fixed-asset-categories", "Fixed assets", "Fixed asset category",
    required=("faCategoryName", "assetLedgerId", "deprLedgerId", "accDeprLedgerId"), name_field="faCategoryName",
    order_by="faCategoryName", form_name="frmFixedAssetCategory",
    in_use_by=(m.FixedAssetMaster.fixedAssetCategory,))))
router.include_router(build_router(CrudResource(
    m.FixedAssetDisposalType, "/fixed-asset-disposal-types", "Fixed assets", "Disposal type",
    required=("AssetDisposalType",), order_by="AssetDisposalType", form_name="frmFixedAssetCategory")))
router.include_router(build_router(CrudResource(
    m.FixedAssetMaster, "/fixed-assets", "Fixed assets", "Fixed asset",
    required=("fixedAssetCode", "fixedAssetCategory"), name_field="fixedAssetCode", defaults={"isActive": True},
    search_fields=("fixedAssetCode", "fixedAssetDescription"), order_by="fixedAssetCode", form_name="frmFixedAsset",
    in_use_by=(m.FixedAssetDeprSchedule.fixedAssetId,))))

assets = APIRouter(tags=["Fixed assets"])
FA = "frmFixedAsset"


@assets.get("/fixed-assets/{asset_id}/schedule", dependencies=[require_privilege(FA, "View")])
def get_schedule(asset_id: int, db: DbSession):
    asset = db.get(m.FixedAssetMaster, asset_id)
    if asset is None:
        raise NotFound(f"Fixed asset {asset_id} not found")
    return s.asset_out(db, asset)


@assets.put("/fixed-assets/{asset_id}/schedule", dependencies=[require_privilege(FA, "Save")],
            summary="Set cost, residual value and straight-line period (only before depreciation starts)")
def put_schedule(asset_id: int, body: ScheduleIn, db: DbSession):
    s.set_schedule(db, asset_id, body)
    return s.asset_out(db, db.get(m.FixedAssetMaster, asset_id))


@assets.post("/fixed-assets/{asset_id}/dispose", dependencies=[require_privilege(FA, "Save")],
             summary="Sell or scrap: removes cost and accumulated depreciation and books the gain or loss")
def dispose(asset_id: int, body: DisposalIn, db: DbSession, user: CurrentUserDep):
    return s.dispose_asset(db, asset_id, body, user)


@assets.get("/depreciation-runs", dependencies=[require_privilege("frmDepreciation", "View")],
            summary="Months depreciated so far (generatedMonth is yyyymm)")
def list_runs(db: DbSession):
    return s.depreciation_runs(db)


@assets.post("/depreciation-runs", status_code=status.HTTP_201_CREATED,
             dependencies=[require_privilege("frmDepreciation", "Save")],
             summary="Post one month's straight-line depreciation for every active asset")
def run_depreciation(month: datetime, db: DbSession, user: CurrentUserDep):
    return s.run_depreciation(db, month, user)


@assets.delete("/depreciation-runs", dependencies=[require_privilege("frmDepreciation", "Delete")],
               summary="Reverse the latest month's depreciation")
def delete_run(month: datetime, db: DbSession):
    return {"deleted": s.delete_depreciation(db, month)}


# ------------------------------------------------------------------ prepayments
class PrepaymentIn(APIModel):
    reference: str | None = None
    prepaymentLedgerId: int = Field(description="Prepaid expense (asset) account")
    expenseLedgerId: int
    periodFrom: datetime
    periodTo: datetime
    amount: Decimal = Field(gt=0)
    narration: str | None = None


prepay = APIRouter(tags=["Prepayments"])
PP = "frmPrepayment"


@prepay.get("/prepayments", dependencies=[require_privilege(PP, "View")])
def list_prepayments(db: DbSession, page: PageParams = Depends(page_params)):
    data = paginate(db, select(m.PrepaymentSchedule).order_by(m.PrepaymentSchedule.prepaymentSchedule.desc()), page)
    data["items"] = [s.prepayment_out(db, x) for x in data["items"]]
    return data


@prepay.post("/prepayments", status_code=status.HTTP_201_CREATED, dependencies=[require_privilege(PP, "Save")],
             summary="Spread a prepaid expense evenly over its months")
def create_prepayment(body: PrepaymentIn, db: DbSession):
    return s.prepayment_out(db, s.create_prepayment(db, body))


@prepay.delete("/prepayments/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT,
               dependencies=[require_privilege(PP, "Delete")])
def delete_prepayment(schedule_id: int, db: DbSession):
    from app.core.exceptions import Conflict
    row = db.get(m.PrepaymentSchedule, schedule_id)
    if row is None:
        raise NotFound("Prepayment not found")
    if db.scalar(select(m.Prepayments.prepayment).where(m.Prepayments.prepaymentSchedule == schedule_id).limit(1)):
        raise Conflict("Amortisation has been posted; delete those runs first")
    db.delete(row)
    db.commit()


@prepay.post("/prepayment-runs", dependencies=[require_privilege(PP, "Save")],
             summary="Post the month's share of every prepayment (skips ones already posted)")
def run_prepayments(month: datetime, db: DbSession):
    return s.run_prepayments(db, month)


@prepay.delete("/prepayment-runs", dependencies=[require_privilege(PP, "Delete")])
def delete_prepayment_run(month: datetime, db: DbSession):
    return {"deleted": s.delete_prepayment_run(db, month)}


# ------------------------------------------------------------------ budgets
class BudgetLine(APIModel):
    ledgerId: int
    debit: Decimal = Field(Decimal(0), ge=0)
    credit: Decimal = Field(Decimal(0), ge=0)


router.include_router(build_router(CrudResource(
    m.BudgetMaster, "/budgets", "Budgets", "Budget", required=("budgetName", "fromDate", "toDate"), name_field="budgetName",
    defaults={"totalDr": Decimal(0), "totalCr": Decimal(0), "type": "Ledger"}, order_by="budgetName", form_name="frmBudget")))
budgets = APIRouter(tags=["Budgets"])


@budgets.put("/budgets/{budget_id}/lines", status_code=status.HTTP_204_NO_CONTENT,
             dependencies=[require_privilege("frmBudget", "Save")])
def put_budget_lines(budget_id: int, lines: list[BudgetLine], db: DbSession):
    s.set_budget_lines(db, budget_id, lines)


@budgets.get("/budgets/{budget_id}/variance", dependencies=[require_privilege("frmBudget", "View")],
             summary="Budget against actual postings for the budget period (positive variance = under budget)")
def budget_variance(budget_id: int, db: DbSession):
    return s.budget_variance(db, budget_id)


# ------------------------------------------------------------------ vehicle services
class TyreIn(APIModel):
    TyreQty: int = Field(gt=0)
    TyreBrandId: int
    TyreSupplierId: int
    TyreUnitPrice: Decimal = Field(ge=0)


class BatteryIn(APIModel):
    BatteryBrandId: int
    BatterySupplierId: int
    BatteryUnitPrice: Decimal = Field(ge=0)
    BatteryInvoiceNo: str = Field("", max_length=50)
    BatteryWarrantyNo: str | None = Field(None, max_length=50)


class WheelWorkIn(APIModel):
    TyreQty: int = Field(gt=0)
    UnitPrice: Decimal = Field(ge=0)
    SupplierId: int


class ServiceIn(APIModel):
    VehicleId: int
    ServiceDate: datetime
    ServiceKm: int = Field(ge=0)
    GarageId: int
    Remarks: str | None = None
    NextDueService: int | None = Field(None, ge=0, description="Km reading when the next service is due")
    AlertDate: datetime | None = None
    serviceIds: list[int] = []
    tyres: list[TyreIn] = []
    batteries: list[BatteryIn] = []
    wheelAlignments: list[WheelWorkIn] = []
    wheelRotations: list[WheelWorkIn] = []


router.include_router(build_router(CrudResource(
    m.VtGarageMaster, "/garages", "Vehicle services", "Garage", required=("GarageName",), name_field="GarageName",
    defaults={"GarageActive": True}, order_by="GarageName", form_name="frmVehicleService")))
router.include_router(build_router(CrudResource(
    m.VtVehServiceMaster, "/service-types", "Vehicle services", "Service type", required=("ServiceName",),
    name_field="ServiceName", order_by="ServiceName", form_name="frmVehicleService")))
for model, path, label, name, in_use in (
        (m.VtTyreBrandMaster, "/tyre-brands", "Tyre brand", "TyreBrandName", (m.VtVehicleTyreServiceDtls.TyreBrandId,)),
        (m.VtTyreSupplierMaster, "/tyre-suppliers", "Tyre supplier", "TyreSupplierName", (m.VtVehicleTyreServiceDtls.TyreSupplierId,)),
        (m.VtBatteryBrandMaster, "/battery-brands", "Battery brand", "BatteryBrandName", (m.VtVehicleBatteryServiceDtls.BatteryBrandId,)),
        (m.VtBatterySupplierMaster, "/battery-suppliers", "Battery supplier", "BatterySupplierName",
         (m.VtVehicleBatteryServiceDtls.BatterySupplierId,))):
    router.include_router(build_router(CrudResource(model, path, "Vehicle services", label, name_field=name,
                                                    defaults={"Active": True}, form_name="frmVehicleService",
                                                    in_use_by=in_use)))
for model, path, label, name, in_use in (
        (m.VtVehInsuranceCompanyMaster, "/insurance-companies", "Insurance company", "InsuranceCompanyName",
         (m.VtVehVehicleMaster.InsuranceCompanyId,)),
        (m.VtVehInsuranceTypeMaster, "/insurance-types", "Insurance type", "InsuranceTypeName", (m.VtVehVehicleMaster.InsuranceTypeId,)),
        (m.VtVehInsurancePolicyMaster, "/insurance-policies", "Insurance policy", "InsurancePolicyNo",
         (m.VtVehVehicleMaster.InsurancePolicyId,))):
    router.include_router(build_router(CrudResource(model, path, "Vehicle insurance", label, name_field=name,
                                                    form_name="frmVehicleMaster", in_use_by=in_use)))
services = APIRouter(tags=["Vehicle services"])
VS = "frmVehicleService"
H = s.SERVICE


@services.get("/vehicle-services", dependencies=[require_privilege(VS, "View")])
def list_services(db: DbSession, vehicleId: int | None = None, page: PageParams = Depends(page_params)):
    stmt = select(H.c.VehicleServiceId).order_by(H.c.ServiceDate.desc())
    if vehicleId:
        stmt = stmt.where(H.c.VehicleId == vehicleId)
    data = paginate(db, stmt, page)
    data["items"] = [s.service_out(db, i) for i in data["items"]]
    return data


@services.get("/vehicle-services/due", dependencies=[require_privilege(VS, "View")],
              summary="Vehicles whose km reading or alert date has reached the next service")
def services_due(db: DbSession, asOf: datetime | None = None):
    return s.services_due(db, asOf or datetime.now())


@services.get("/vehicle-documents/expiring", dependencies=[require_privilege("frmVehicleMaster", "View")],
              summary="Registrations and insurance that expire within the given number of days")
def expiring_documents(db: DbSession, days: int = 30, asOf: datetime | None = None):
    return s.expiring(db, asOf or datetime.now(), days)


@services.get("/vehicle-services/{service_id}", dependencies=[require_privilege(VS, "View")])
def get_service(service_id: int, db: DbSession):
    return s.service_out(db, service_id)


@services.post("/vehicle-services", status_code=status.HTTP_201_CREATED, dependencies=[require_privilege(VS, "Save")])
def create_service(body: ServiceIn, db: DbSession, user: CurrentUserDep):
    return s.save_service(db, body, user)


@services.put("/vehicle-services/{service_id}", dependencies=[require_privilege(VS, "Save")])
def update_service(service_id: int, body: ServiceIn, db: DbSession, user: CurrentUserDep):
    return s.save_service(db, body, user, service_id)


@services.delete("/vehicle-services/{service_id}", status_code=status.HTTP_204_NO_CONTENT,
                 dependencies=[require_privilege(VS, "Delete")])
def delete_service(service_id: int, db: DbSession):
    from sqlalchemy import delete
    s.service_out(db, service_id)
    db.execute(delete(s.SERVICE_ITEMS).where(s.SERVICE_ITEMS.c.VehicleServiceId == service_id))
    s.delete_parts(db, service_id)
    db.execute(delete(H).where(H.c.VehicleServiceId == service_id))
    db.commit()


for sub in (finance, assets, prepay, budgets, services):
    router.include_router(sub)

from .documents import router as documents_router  # noqa: E402

router.include_router(documents_router)
