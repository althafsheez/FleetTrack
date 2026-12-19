"""Simple master tables. Each entry here becomes a full CRUD endpoint set."""
from fastapi import APIRouter

from app.db import models as m
from app.shared.crud import CrudResource, build_router

RESOURCES: list[CrudResource] = [
    # --- accounting masters
    CrudResource(m.Currency, "/currencies", "Masters: Accounts", "Currency", name_field="currencyName",
                 required=("currencySymbol",), form_name="frmCurrency",
                 in_use_by=(m.ExchangeRate.currencyId, m.Company.currencyId)),
    CrudResource(m.ExchangeRate, "/exchange-rates", "Masters: Accounts", "Exchange rate",
                 required=("currencyId", "date", "rate"), form_name="frmExchangeRate", order_by="date",
                 in_use_by=(m.PaymentDetails.exchangeRateId, m.ReceiptDetails.exchangeRateId,
                            m.JournalDetails.exchangeRateId, m.SalesMaster.exchangeRateId,
                            m.PurchaseMaster.exchangeRateId)),
    CrudResource(m.Area, "/areas", "Masters: Accounts", "Area", name_field="areaName", form_name="frmArea",
                 in_use_by=(m.AccountLedger.areaId, m.Route.areaId)),
    CrudResource(m.Route, "/routes", "Masters: Accounts", "Route", name_field="routeName", form_name="frmRoute",
                 required=("areaId",), in_use_by=(m.AccountLedger.routeId,)),
    CrudResource(m.BudgetMaster, "/budgets", "Masters: Accounts", "Budget", name_field="budgetName",
                 form_name="frmBudget"),
    # --- inventory masters
    CrudResource(m.Unit, "/units", "Masters: Inventory", "Unit", name_field="unitName", form_name="frmUnit",
                 in_use_by=(m.Product.unitId, m.UnitConvertion.unitId)),
    CrudResource(m.Godown, "/godowns", "Masters: Inventory", "Godown", name_field="godownName",
                 form_name="frmGodown", in_use_by=(m.Product.godownId, m.Rack.godownId, m.StockPosting.godownId)),
    CrudResource(m.Rack, "/racks", "Masters: Inventory", "Rack", name_field="rackName", form_name="frmRack",
                 required=("godownId",), in_use_by=(m.Product.rackId, m.StockPosting.rackId)),
    CrudResource(m.Brand, "/brands", "Masters: Inventory", "Brand", name_field="brandName", form_name="frmBrand",
                 in_use_by=(m.Product.brandId,)),
    CrudResource(m.Size, "/sizes", "Masters: Inventory", "Size", name_field="size", form_name="frmSize",
                 in_use_by=(m.Product.sizeId,)),
    CrudResource(m.ModelNo, "/model-numbers", "Masters: Inventory", "Model number", name_field="modelNo",
                 form_name="frmModalNo", in_use_by=(m.Product.modelNoId,)),
    CrudResource(m.ProductGroup, "/product-groups", "Masters: Inventory", "Product group", name_field="groupName",
                 form_name="frmProductGroup", in_use_by=(m.Product.groupId, m.ProductGroup.groupUnder)),
    CrudResource(m.PricingLevel, "/pricing-levels", "Masters: Inventory", "Pricing level",
                 name_field="pricinglevelName", form_name="frmPricingLevel",
                 in_use_by=(m.PriceList.pricinglevelId, m.AccountLedger.pricinglevelId)),
    CrudResource(m.PriceList, "/price-lists", "Masters: Inventory", "Price list entry",
                 required=("productId", "pricinglevelId", "rate"), form_name="frmPriceList", order_by="productId"),
    CrudResource(m.StandardRate, "/standard-rates", "Masters: Inventory", "Standard rate",
                 required=("productId", "rate", "applicableFrom", "applicableTo"), form_name="frmStandardRate",
                 order_by="applicableFrom"),
    CrudResource(m.Batch, "/batches", "Masters: Inventory", "Batch", required=("batchNo", "productId"),
                 search_fields=("batchNo", "barcode"), form_name="frmBatch", order_by="batchNo",
                 in_use_by=(m.StockPosting.batchId,)),
    CrudResource(m.Counter, "/counters", "Masters: Inventory", "Counter", name_field="counterName",
                 form_name="frmCounter", in_use_by=(m.SalesMaster.counterId,)),
    # --- payroll masters
    CrudResource(m.Designation, "/designations", "Masters: Payroll", "Designation", name_field="designationName",
                 form_name="frmDesignation", in_use_by=(m.Employee.designationId,)),
    CrudResource(m.PayHead, "/pay-heads", "Masters: Payroll", "Pay head", name_field="payHeadName",
                 required=("type",), form_name="frmPayHead", in_use_by=(m.SalaryPackageDetails.payHeadId,)),
    CrudResource(m.Holiday, "/holidays", "Masters: Payroll", "Holiday", required=("date",),
                 search_fields=("holidayName",), form_name="frmHolidaySettings", order_by="date"),
    # --- services
    CrudResource(m.ServiceCategory, "/service-categories", "Masters: Services", "Service category",
                 name_field="categoryName", form_name="frmServiceCategory", in_use_by=(m.Service.serviceCategoryId,)),
    CrudResource(m.Service, "/services", "Masters: Services", "Service", name_field="serviceName",
                 form_name="frmServices"),
    # --- sales
    CrudResource(m.SalesDetailItemType, "/sales-item-types", "Masters: Sales", "Sales item type",
                 name_field="ItemTypeName", form_name="frmSalesDetailType",
                 in_use_by=(m.SalesDetails.itemTypeId,)),
    # --- reference lists
    CrudResource(m.Emirate, "/emirates", "Masters: Reference", "Emirate", name_field="EmirateName",
                 in_use_by=(m.AccountLedger.emirateId,)),
    CrudResource(m.Nationality, "/nationalities", "Masters: Reference", "Nationality",
                 name_field="nationalityName"),
    CrudResource(m.PaymentMode, "/payment-modes", "Masters: Reference", "Payment mode",
                 name_field="paymentModeName"),
    CrudResource(m.CreditCardType, "/credit-card-types", "Masters: Reference", "Credit card type",
                 name_field="creditCardTypeName"),
]


def build() -> APIRouter:
    router = APIRouter()
    for res in RESOURCES:
        router.include_router(build_router(res))
    return router
