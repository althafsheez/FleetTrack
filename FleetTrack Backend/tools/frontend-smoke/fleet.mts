let cookie = "";
const realFetch = globalThis.fetch;
globalThis.fetch = (async (input: any, init: any = {}) => {
  const res = await realFetch(input, { ...init, headers: { ...(init.headers ?? {}), ...(cookie ? { cookie } : {}) } });
  const set = res.headers.get("set-cookie"); if (set) cookie = set.split(";")[0];
  return res;
}) as typeof fetch;
const api = await import(process.argv[2]);
const year = new Date().getFullYear();
let failures = 0;
async function step(name: string, fn: () => Promise<unknown>) {
  try { const out = await fn(); console.log(`PASS ${name}${out !== undefined ? ` -> ${JSON.stringify(out).slice(0, 130)}` : ""}`); return out; }
  catch (e: any) { failures++; console.log(`FAIL ${name}: ${e?.message ?? e}`); return undefined; }
}
const must = (c: unknown, m: string) => { if (!c) throw new Error(m); };
const user: any = await step("login", async () => (await api.login("admin", "admin")).user);

// vehicles page
for (const path of ["states", "makes", "vehicle-types", "fuel-types", "fuel-capacity-units", "transmission-types", "colours",
  "insurance-policies", "insurance-companies", "insurance-types", "tc-nos", "tariff-groups", "company-branches", "locations", "statuses", "fuel-levels"])
  await step(`getLookup ${path}`, async () => { const r = await api.getLookup(path); must(r.length >= 1, "empty"); return Object.keys(r[0]).slice(0, 2); });
await step("dependent lookups", async () => {
  const models = await api.getLookup("models?make_id=1"); const caps = await api.getLookup("engine-capacities?model_id=1");
  const cats = await api.getLookup("plate-categories?state_id=1"); const codes = await api.getLookup("plate-codes?plate_category_id=1");
  must(models.length && caps.length && cats.length && codes.length, "dependent"); return [models[0].ModelName, codes[0].PlateCodeName];
});
const veh: any = await step("createVehicle", () => api.createVehicle({ ModelId: 1, EngineCapacityId: 1, Year: 2025, PlateCodeId: 1, PlateNo: "55555",
  RegistrationStartDate: `${year}-01-01T00:00`, RegistrationExpiryDate: `${year + 1}-01-01T00:00`, InsurancePolicyId: 1, InsurancePolicyRecNo: 0,
  InsuranceExpDate: `${year + 1}-01-01T00:00`, InsuranceCompanyId: 1, InsuranceTypeId: 1, TCNoId: 1, TypeId: 1, FuelCapacity: 60, FuelCapacityUnitId: 1,
  ChasisNo: "SMK-CH", EngineNo: "SMK-EN", TransmissionId: 1, FuelTypeId: 1, ColourId: 1, SalikTag: "SMK-TAG", InitialKmRdg: 10, TariffGroupId: 1,
  StatusId: 1, VHType: "077", Remarks: "", CreatedBy: user.userId }));
await step("getVehiclesPage + filters", async () => { const p = await api.getVehiclesPage(0, 10, { plateNo: "555", fleetNo: "077" }); must(p.total === 1, "page"); return p.items[0].PlateNo; });
await step("updateVehicle", async () => (await api.updateVehicle(veh.VehicleId, { LatestKmRdg: 250, LastUpdatedBy: user.userId })).LatestKmRdg);

// tariffs page
const tg: any = await step("createTariffGroup", () => api.createTariffGroup("Smoke Group"));
await step("updateTariffGroup", async () => (await api.updateTariffGroup(tg.TariffGroupId, { MonthlyRate: "2500.00", TariffGroupName: "Smoke Group" })).MonthlyRate);
await step("getTariffGroups / search / get", async () => { const all = await api.getTariffGroups(); const s = await api.getTariffGroups("Smoke"); const g = await api.getTariffGroup(tg.TariffGroupId); must(all.length >= 2 && s.length === 1 && Number(g.MonthlyRate) === 2500, "tariffs"); return all.length; });

// contracts page
for (const path of ["contract-types", "sales-persons", "billing-types", "visa-types", "license-types", "nationalities", "application-users", "payment-modes", "discount-types", "customers"])
  await step(`getLookup ${path}`, async () => (await api.getLookup(path)).length);
const accounts: any = await step("getInvoiceLookup sales-accounts", async () => { const r = await api.getInvoiceLookup("sales-accounts"); must(r.length, "none"); return r; });
const rates: any = await step("getInvoiceLookup exchange-rates", async () => { const r = await api.getInvoiceLookup("exchange-rates"); must(r[0].currencySymbol === "AED", "rate"); return r; });
const cust: any = await api.createCustomer({ ledgerName: "SMOKE LEASE CO", mobile: "0501111111", isCorporate: true });
await step("getLookup customer-users", async () => (await api.getLookup(`customer-users?customer_id=${cust.ledgerId}`)).length);
const rental = accounts.find((a: any) => a.name === "Rental Income") ?? accounts[0];
const contract: any = await step("createContract (monthly, advance invoice)", async () => {
  const payload: any = { ContractRefNo: 9001, ContractType: 3, ContractStartDate: `${year}-01-15T10:00`, ContractExpectedEndDate: `${year}-07-15T10:00`,
    ContractLocId: 1, CustomerId: cust.ledgerId, UserName: "SMOKE DRIVER", VehicleId: veh.VehicleId, DateOfBirth: "1990-05-05", Nationality: "ARE",
    VisaType: 1, VisaExpiryDate: `${year + 1}-01-01`, DrivingLicenseType: 1, DrivingLicenseNo: "DL-9", DLPlaceOfIssue: "DUBAI", DLIssueDate: "2020-01-01",
    DLExpiryDate: `${year + 3}-01-01`, PaymentMode: 1, DiscountType: 1, BillingType: 2, DatetimeOut: `${year}-01-15T10:30`, KmOut: 250, FuelLevelIdOut: 1,
    CheckedOutBy: null, LocationOut: null, SalesPersonId: null, Discount: 0, Advance: 0, Subtotal: 2000, ConfirmationRefValue: null, Remarks: null,
    CreatedBy: user.userId, IsAdvanceInvoice: true,
    initialRentalInvoice: { salesAccountId: rental.id, exchangeRateId: rates[0].id, creditPeriod: 30, lpoNo: null },
    Rate: 2000, DriverCharges: 0, AddDriverCharges: 0, CDW: 100, PAI: 0, ExcessKmCharge: 0, FuelCharges: 0, SalikCharges: 0, ExcessInsCharges: 0,
    TrafficCharges: 0, MileageCap: 0, OtherCharges: 0 };
  const c = await api.createContract(payload); must((c as any).ContractId && (c as any).initialRentalInvoiceNo, "initial invoice"); return c;
});
const page: any = await step("getContractsPage (Contract View)", async () => { const p = await api.getContractsPage(0, 10, { customerName: "SMOKE" }); must(p.total === 1, "view"); return p.items[0]; });
await step("getContract", async () => { const d = await api.getContract(contract.ContractId); must(d.driver && d.vehicleAssignment, "detail"); return d.vehicleAssignment?.Id; });
await step("updateContract", async () => { const d = await api.updateContract(contract.ContractId, { Remarks: "smoke edit", UpdatedBy: user.userId }); return d.contract.Remarks; });
await step("contract print PDF", async () => {
  const url = api.getContractPrintPdfUrl(contract.ContractId, page.assignmentId); const r = await fetch(url);
  const bytes = new Uint8Array(await r.arrayBuffer()); must(r.status === 200 && String.fromCharCode(...bytes.slice(0, 4)) === "%PDF", `pdf ${r.status}`); return `${url} ${bytes.length} bytes`;
});

// rental invoices page
await step("getSalesInvoicesPage (rental register)", async () => { const p = await api.getSalesInvoicesPage(0, 10, { invoiceType: "rental", posted: "" }); must(p.total === 1 && p.items[0].contractRefNo === "9001", "register"); return p.items[0]; });
const asOf = `${year}-02-15T00:00:00`;
await step("getDueRentalInvoices", async () => { const d = await api.getDueRentalInvoices(asOf); must(d.length === 1 && d[0].contractId === contract.ContractId, "due"); return d[0]; });
const settings = { salesAccountId: rental.id, exchangeRateId: rates[0].id, creditPeriod: 30, lpoNo: null, asOfDate: asOf };
await step("previewRentalInvoice", async () => { const p = await api.previewRentalInvoice(contract.ContractId, settings); must(Number(p.totalAmount) === 2100 && p.lines.length === 2, "preview"); return [p.periodStart, p.periodEnd, p.grandTotal]; });
const inv: any = await step("createRentalInvoice", async () => { const i = await api.createRentalInvoice(contract.ContractId, settings); must(i.salesMasterId && i.lines.length === 2, "create"); return i; });
await step("nothing more due", async () => { const d = await api.getDueRentalInvoices(asOf); must(d.length === 0, "still due"); return d.length; });
await step("deleteRentalInvoice", () => api.deleteRentalInvoice(contract.ContractId, inv.salesMasterId));
await step("due again after delete", async () => (await api.getDueRentalInvoices(asOf)).length);
console.log(failures ? `\n${failures} FAILED` : "\nALL PASSED");
process.exit(failures ? 1 : 0);
