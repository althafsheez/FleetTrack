const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "/api";

type QueryValue = string | number | boolean | null | undefined;

export class ApiError extends Error {
  status: number;
  code?: string;
  ledgers: string[];
  canConfirm?: boolean;

  constructor(
    status: number,
    message: string,
    detail: { code?: string; ledgers?: string[]; canConfirm?: boolean } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = detail.code;
    this.ledgers = detail.ledgers ?? [];
    this.canConfirm = detail.canConfirm;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: "include",
    headers: {
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...(init.headers ?? {}),
    },
  });
  if (response.status === 204) return undefined as T;
  const contentType = response.headers.get("content-type") ?? "";
  const body = contentType.includes("application/json")
    ? await response.json()
    : await response.text();
  if (!response.ok) {
    // Balance backend errors look like {"error": {"code", "message", "details"}};
    // FastAPI validation errors look like {"detail": [...]}.
    const detail =
      typeof body === "object" && body && "error" in body
        ? (body as { error: unknown }).error
        : typeof body === "object" && body && "detail" in body
          ? (body as { detail: unknown }).detail
          : body;
    const structured =
      typeof detail === "object" && detail !== null && !Array.isArray(detail)
        ? (detail as {
            code?: unknown;
            message?: unknown;
            ledgers?: unknown;
            canConfirm?: unknown;
          })
        : null;
    const message = Array.isArray(detail)
      ? detail
          .map((item) =>
            typeof item === "object" && item && "msg" in item
              ? String(item.msg)
              : JSON.stringify(item),
          )
          .join("; ")
      : structured?.message
        ? String(structured.message)
        : String(detail || `Request failed with status ${response.status}`);
    if (response.status === 401)
      throw new ApiError(
        response.status,
        `Session expired. ${message}`,
      );
    throw new ApiError(response.status, message, {
      code: typeof structured?.code === "string" ? structured.code : undefined,
      ledgers: Array.isArray(structured?.ledgers)
        ? structured.ledgers.map(String)
        : [],
      canConfirm:
        typeof structured?.canConfirm === "boolean"
          ? structured.canConfirm
          : undefined,
    });
  }
  return body as T;
}

function qs(params: Record<string, QueryValue>) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params))
    if (value !== null && value !== undefined && value !== "")
      search.set(key, String(value));
  const text = search.toString();
  return text ? `?${text}` : "";
}

export type UserPrivilege = { formName: string; action: string };
export type AuthenticatedUser = {
  userId: number;
  userName: string;
  displayName: string;
  roleName?: string | null;
  isAdmin?: boolean;
  /** tbl_Privilege rows of the user's role (only from getCurrentUser). */
  privileges?: UserPrivilege[];
};
export type LookupRecord = Record<
  string,
  string | number | boolean | null | undefined
>;
export type Page<T> = {
  items: T[];
  total: number;
  offset: number;
  limit: number;
};

export type CustomerRecord = LookupRecord & {
  ledgerId: number;
  ledgerName: string;
  ledgerNameInArabic?: string | null;
  mailingName?: string | null;
  mobile?: string | null;
  phone?: string | null;
  email?: string | null;
  address?: string | null;
  emirateId?: number | null;
  CustomerIdNo?: string | null;
  CustomerIdExpiry?: string | null;
  tin?: string | null;
  Nationality?: string | null;
  openingBalance?: number | string | null;
  crOrDr?: string | null;
  creditPeriod?: number | null;
  creditLimit?: number | string | null;
  billByBill?: boolean | null;
  bankAccountNumber?: string | null;
  branchName?: string | null;
  branchCode?: string | null;
  routeId?: number | null;
  areaId?: number | null;
  narration?: string | null;
  isCorporate?: boolean | null;
};
export type CustomerPayload = Record<string, string | number | boolean | null>;

export type VehicleRecord = LookupRecord & {
  VehicleId: number;
  ModelId: number;
  EngineCapacityId: number;
  Year: number;
  PlateCodeId: number;
  PlateNo: string;
  VHType?: string | null;
  RegistrationStartDate: string;
  RegistrationExpiryDate: string;
  InsurancePolicyId: number;
  InsurancePolicyRecNo?: number | null;
  InsuranceExpDate: string;
  InsuranceCompanyId: number;
  InsuranceTypeId: number;
  TCNoId: number;
  TypeId: number;
  FuelCapacity: number;
  FuelCapacityUnitId: number;
  ChasisNo: string;
  EngineNo: string;
  TransmissionId: number;
  FuelTypeId: number;
  ColourId: number;
  SalikTag: string;
  InitialKmRdg: number;
  LatestKmRdg: number;
  TariffGroupId: number;
  StatusId: number;
  Remarks?: string | null;
  NextDueService?: number | null;
  AlertDate?: string | null;
  BranchId?: number | null;
  LocId?: number | null;
  FuelLevel?: number | null;
};
export type VehiclePayload = Record<string, string | number | boolean | null>;

export type TariffGroup = { TariffGroupId: number; TariffGroupName: string };
export type TariffRates = TariffGroup & Record<string, string | number | null>;

export type ContractPayload = Record<
  string,
  string | number | boolean | null | undefined | RentalInvoiceSettings
>;
export type ContractUpdate = Record<
  string,
  string | number | boolean | null | undefined
>;
export type ContractViewRow = {
  slNo: number;
  contractId: number;
  assignmentId?: number | null;
  agreementNo: string;
  customer: string;
  dateOut?: string | null;
  dateIn?: string | null;
  totalDays: number;
  rate: string | number;
  vehicleId?: number | null;
  vehicle?: string | null;
  rent: string | number;
  salik: string | number;
  fine: string | number;
  received: string | number;
  pendingAmount: string | number;
};
export type ContractDetail = {
  contract: LookupRecord;
  driver?: LookupRecord | null;
  vehicleAssignment?: LookupRecord | null;
};

export type RentalInvoiceSettings = {
  salesAccountId: number;
  exchangeRateId: number;
  creditPeriod: number;
  lpoNo?: string | null;
};
export type RentalInvoiceDueRow = {
  contractId: number;
  contractRefNo: string;
  customerId?: number | null;
  customerName?: string | null;
  contractType: number;
  paymentType: number;
  billingType?: number | null;
  nextInvoiceDate: string;
};
export type RentalInvoicePreview = {
  contractId: number;
  contractRefNo: string;
  invoiceDate: string;
  periodStart: string;
  periodEnd: string;
  nextInvoiceDate: string;
  taxAmount: string | number;
  totalAmount: string | number;
  grandTotal: string | number;
  narration: string;
  lines: RentalInvoiceLinePreview[];
};
export type RentalInvoiceLinePreview = {
  itemTypeId: number;
  itemTypeName: string;
  vehicleId: number;
  description: string;
  quantity: string | number;
  unitId: number;
  rate: string | number;
  taxId: number;
  taxAmount: string | number;
  amount: string | number;
};
export type SalesInvoiceRegisterRow = {
  salesMasterId: number;
  invoiceType: "rental" | "salik" | "fine" | "misc" | "vehicle";
  voucherTypeId: number;
  voucherNo?: string | null;
  invoiceNo?: string | null;
  invoiceDate?: string | null;
  customerName?: string | null;
  contractRefNo?: string | null;
  vehicleNos?: string | null;
  grandTotal: string | number;
  isPosted?: boolean | null;
};
export type SalesInvoiceResponse = SalesInvoiceRegisterRow & {
  customerId?: number | null;
  contractId?: number | null;
  creditPeriod: number;
  lpoNo?: string | null;
  salesAccountId?: number | null;
  salesAccountName?: string | null;
  exchangeRateId?: number | null;
  locationName?: string | null;
  taxAmount: string | number;
  billDiscount: string | number;
  totalAmount: string | number;
  narration?: string | null;
  lines: RentalInvoiceLinePreview[];
};
export type InvoiceLookup = {
  id: number;
  name: string;
  taxId?: number | null;
  taxRate?: string | number | null;
  rate?: string | number | null;
  currencyId?: number | null;
  currencyName?: string | null;
  currencySymbol?: string | null;
};

export type ContraDirection = "deposit" | "withdrawal";
export type ContraAccount = {
  id: number;
  name: string;
  accountGroupId?: number | null;
  accountGroupName?: string | null;
  isBank: boolean;
};
export type ContraExchangeRate = {
  id: number;
  currencyId: number;
  currencyName?: string | null;
  currencySymbol?: string | null;
  rate: string | number;
  date?: string | null;
};
export type ContraNumberingRule = {
  voucherTypeId: number;
  numberingMethod: string;
  automatic: boolean;
  suffixPrefixId: number;
  prefix?: string | null;
  suffix?: string | null;
  startIndex?: number | null;
  widthOfNumericalPart?: number | null;
  prefillWithZero?: boolean | null;
  nextVoucherNo?: string | null;
  nextInvoiceNo?: string | null;
  fromDate?: string | null;
  toDate?: string | null;
};
export type ContraVoucherLineInput = {
  contraDetailsId?: number | null;
  ledgerId: number;
  amount: string;
  exchangeRateId: number;
  chequeNo?: string | null;
  chequeDate?: string | null;
};
export type ContraVoucherPayload = {
  voucherDate: string;
  direction: ContraDirection;
  headerLedgerId: number;
  manualVoucherNo?: string | null;
  narration?: string | null;
  idempotencyKey?: string | null;
  confirmNegativeBalance: boolean;
  lines: ContraVoucherLineInput[];
};
export type ContraVoucherLine = ContraVoucherLineInput & {
  contraDetailsId: number;
  ledgerName?: string | null;
  exchangeRate: string | number;
  currencyId?: number | null;
  currencyName?: string | null;
  currencySymbol?: string | null;
  baseAmount: string | number;
};
export type ContraVoucherRegisterRow = {
  contraMasterId: number;
  voucherNo: string;
  invoiceNo: string;
  voucherDate: string;
  direction: ContraDirection;
  headerLedgerId: number;
  headerLedgerName?: string | null;
  offsetAccountNames: string[];
  lineCount: number;
  totalAmount: string | number;
  narration?: string | null;
};
export type ContraVoucherResponse = ContraVoucherRegisterRow & {
  voucherTypeId: number;
  suffixPrefixId: number;
  idempotencyKey?: string | null;
  userId: number;
  financialYearId: number;
  lines: ContraVoucherLine[];
};
export type ContraRegisterFilters = {
  fromDate?: string;
  toDate?: string;
  voucherNo?: string;
  ledgerId?: number | "";
  direction?: ContraDirection | "";
};

export type PaymentReferenceType = "against" | "new" | "on_account";
export type PaymentVoucherType = {
  id: number;
  name: string;
  numberingMethod?: string | null;
};
export type PaymentAccount = {
  id: number;
  name: string;
  accountGroupId?: number | null;
  accountGroupName?: string | null;
};
export type PaymentDetailAccount = PaymentAccount & { billByBill: boolean };
export type PaymentExchangeRate = {
  id: number;
  currencyId: number;
  currencyName?: string | null;
  currencySymbol?: string | null;
  rate: string | number;
  date?: string | null;
};
export type PaymentVehicle = { id: number; plateNo: string };
export type PaymentNumberingRule = ContraNumberingRule;
export type OpenPaymentReference = {
  ledgerId: number;
  sourceVoucherTypeId: number;
  sourceVoucherTypeName?: string | null;
  sourceVoucherNo: string;
  sourceInvoiceNo?: string | null;
  pendingAmount: string | number;
  exchangeRateId: number;
  exchangeRate: string | number;
  currencyId?: number | null;
  currencyName?: string | null;
  currencySymbol?: string | null;
  contractId?: number | null;
};
export type PaymentAllocationInput = {
  partyBalanceId?: number | null;
  referenceType: PaymentReferenceType;
  sourceVoucherTypeId?: number | null;
  sourceVoucherNo?: string | null;
  amount: string;
};
export type PaymentAllocation = PaymentAllocationInput & {
  partyBalanceId: number;
  sourceVoucherTypeName?: string | null;
  sourceInvoiceNo?: string | null;
  exchangeRateId: number;
  exchangeRate: string | number;
  currencyId?: number | null;
  contractId?: number | null;
};
export type PaymentVoucherLineInput = {
  paymentDetailsId?: number | null;
  ledgerId: number;
  amount: string;
  exchangeRateId: number;
  chequeNo?: string | null;
  chequeDate?: string | null;
  vehicleId?: number | null;
  allocations: PaymentAllocationInput[];
};
export type PaymentVoucherPayload = {
  voucherTypeId: number;
  voucherDate: string;
  payingLedgerId: number;
  manualVoucherNo?: string | null;
  narration?: string | null;
  idempotencyKey?: string | null;
  lines: PaymentVoucherLineInput[];
};
export type PaymentVoucherLine = Omit<
  PaymentVoucherLineInput,
  "allocations"
> & {
  paymentDetailsId: number;
  ledgerName?: string | null;
  exchangeRate: string | number;
  currencyId?: number | null;
  currencyName?: string | null;
  currencySymbol?: string | null;
  baseAmount: string | number;
  vehicleNo?: string | null;
  billByBill: boolean;
  allocations: PaymentAllocation[];
};
export type PaymentVoucherRegisterRow = {
  paymentMasterId: number;
  voucherNo: string;
  invoiceNo: string;
  voucherTypeId: number;
  voucherTypeName?: string | null;
  voucherDate: string;
  payingLedgerId: number;
  payingLedgerName?: string | null;
  totalAmount: string | number;
  narration?: string | null;
  isPosted: boolean;
  detailAccountNames: string[];
  lineCount: number;
};
export type PaymentVoucherResponse = PaymentVoucherRegisterRow & {
  suffixPrefixId: number;
  idempotencyKey?: string | null;
  userId: number;
  financialYearId: number;
  lines: PaymentVoucherLine[];
};
export type PaymentRegisterFilters = {
  fromDate?: string;
  toDate?: string;
  voucherNo?: string;
  voucherTypeId?: number | "";
  payingLedgerId?: number | "";
  amount?: string;
  partyLedgerId?: number | "";
  chequeNo?: string;
  posted?: boolean | "";
};

export type ReceiptReferenceType = "against" | "on_account";
export type ReceiptVoucherType = {
  id: number;
  name: string;
  numberingMethod?: string | null;
};
export type ReceiptAccount = {
  id: number;
  name: string;
  accountGroupId?: number | null;
  accountGroupName?: string | null;
};
export type ReceiptDetailAccount = ReceiptAccount & { billByBill: boolean };
export type ReceiptExchangeRate = PaymentExchangeRate;
export type ReceiptNumberingRule = ContraNumberingRule;
export type ReceiptContract = { id: number; contractRefNo: string };
export type OpenReceiptReference = {
  ledgerId: number;
  sourceVoucherTypeId: number;
  sourceVoucherTypeName?: string | null;
  sourceVoucherNo: string;
  sourceInvoiceNo?: string | null;
  pendingAmount: string | number;
  exchangeRateId: number;
  exchangeRate: string | number;
  currencyId?: number | null;
  currencyName?: string | null;
  currencySymbol?: string | null;
  contractId?: number | null;
};
export type ReceiptAllocationInput = {
  partyBalanceId?: number | null;
  referenceType: ReceiptReferenceType;
  sourceVoucherTypeId?: number | null;
  sourceVoucherNo?: string | null;
  contractId?: number | null;
  amount: string;
};
export type ReceiptAllocation = ReceiptAllocationInput & {
  partyBalanceId: number;
  sourceVoucherTypeName?: string | null;
  sourceInvoiceNo?: string | null;
  exchangeRateId: number;
  exchangeRate: string | number;
  currencyId?: number | null;
};
export type ReceiptVoucherLineInput = {
  receiptDetailsId?: number | null;
  ledgerId: number;
  amount: string;
  exchangeRateId: number;
  chequeNo?: string | null;
  chequeDate?: string | null;
  allocations: ReceiptAllocationInput[];
};
export type ReceiptVoucherPayload = {
  voucherTypeId: number;
  voucherDate: string;
  receivingLedgerId: number;
  manualVoucherNo?: string | null;
  narration?: string | null;
  idempotencyKey?: string | null;
  lines: ReceiptVoucherLineInput[];
};
export type ReceiptVoucherLine = Omit<
  ReceiptVoucherLineInput,
  "allocations"
> & {
  receiptDetailsId: number;
  ledgerName?: string | null;
  exchangeRate: string | number;
  currencyId?: number | null;
  currencyName?: string | null;
  currencySymbol?: string | null;
  baseAmount: string | number;
  billByBill: boolean;
  allocations: ReceiptAllocation[];
};
export type ReceiptVoucherRegisterRow = {
  receiptMasterId: number;
  voucherNo: string;
  invoiceNo: string;
  voucherTypeId: number;
  voucherTypeName?: string | null;
  voucherDate: string;
  receivingLedgerId: number;
  receivingLedgerName?: string | null;
  totalAmount: string | number;
  narration?: string | null;
  isPosted: boolean;
  detailAccountNames?: string[];
  lineCount?: number;
};
export type ReceiptVoucherResponse = ReceiptVoucherRegisterRow & {
  suffixPrefixId: number;
  idempotencyKey?: string | null;
  userId: number;
  financialYearId: number;
  lines: ReceiptVoucherLine[];
};
export type ReceiptRegisterFilters = {
  fromDate?: string;
  toDate?: string;
  voucherNo?: string;
  voucherTypeId?: number | "";
  receivingLedgerId?: number | "";
  amount?: string;
  partyLedgerId?: number | "";
  chequeNo?: string;
  posted?: boolean | "";
};

export type PDCSourceType = "payable" | "receivable";
export type PDCStatus = "Pending" | "Cleared" | "Bounced";
export type PDCLookup = { id: number; name: string; accountGroupName?: string | null };
export type PDCNumberingRule = { voucherTypeId: number; numberingMethod: string; automatic: boolean; nextVoucherNo?: string | null; nextInvoiceNo?: string | null };
export type PDCOpenReference = { ledgerId: number; sourceVoucherTypeId: number; sourceVoucherTypeName?: string | null; sourceVoucherNo: string; sourceInvoiceNo?: string | null; pendingAmount: string | number; currencySymbol?: string | null };
export type PDCAllocationInput = { ledgerId: number; sourceVoucherTypeId: number; sourceVoucherNo: string; amount: string };
export type PDCAllocation = PDCAllocationInput & { ledgerName?: string | null; sourceVoucherTypeName?: string | null; sourceInvoiceNo?: string | null };
export type PDCVoucherPayload = { voucherDate: string; controlLedgerId: number; partyLedgerId: number; bankLedgerId: number; amount: string; chequeNo: string; chequeDate: string; manualVoucherNo?: string | null; narration?: string | null; idempotencyKey?: string | null; allocations?: PDCAllocationInput[] };
export type PDCVoucherRegisterRow = { id: number; sourceType: PDCSourceType; invoiceNo: string; voucherTypeId: number; voucherTypeName: string; voucherDate: string; controlLedgerId: number; controlLedgerName?: string | null; partyLedgerId?: number | null; partyLedgerName?: string | null; bankLedgerId: number; bankLedgerName?: string | null; amount: string | number; chequeNo: string; chequeDate: string; narration?: string | null; status: PDCStatus };
export type PDCVoucherResponse = PDCVoucherRegisterRow & { voucherNo: string; financialYearId: number; idempotencyKey?: string | null; allocations: PDCAllocation[] };
export type PDCRegisterFilters = { fromDate?: string; toDate?: string; voucherNo?: string; ledgerId?: number | ""; bankId?: number | ""; amount?: string; chequeNo?: string; status?: string };
export type PDCClearancePayload = { clearanceDate: string; status: "Cleared" | "Bounced"; narration?: string | null; idempotencyKey?: string | null };
export type PDCClearance = { id: number; voucherNo: string; invoiceNo: string; voucherTypeId: number; clearanceDate: string; sourceType: PDCSourceType; sourceId: number; sourceInvoiceNo: string; controlLedgerId: number; controlLedgerName?: string | null; partyLedgerId?: number | null; partyLedgerName?: string | null; bankLedgerId: number; bankLedgerName?: string | null; amount: string | number; chequeNo: string; chequeDate: string; status: "Cleared" | "Bounced"; narration?: string | null; financialYearId: number; idempotencyKey?: string | null };
export type PDCClearanceFilters = { fromDate?: string; toDate?: string; sourceType?: PDCSourceType | ""; ledgerId?: number | ""; bankId?: number | ""; status?: string; chequeNo?: string };


// ---------------------------------------------------------------------------
// Balance ERP backend adapters.
// Every path below is under /api/v1 of the Balance FastAPI backend. Through the
// Next.js rewrite ("/api/:path*" -> backend) that is "/api/api/v1/...", and with
// NEXT_PUBLIC_API_BASE_URL pointing straight at the backend it is ".../api/v1/...".
// The exported types and function signatures are unchanged so pages keep working.
// ---------------------------------------------------------------------------
const V1 = "/api/v1";

type Json = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
type BackendPage = { items: Json[]; total: number; offset: number; limit: number };

function blankToNull<T extends Record<string, unknown>>(payload: T): T {
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(payload))
    out[key] = typeof value === "string" && value.trim() === "" ? null : value;
  return out as T;
}
function num(value: unknown) {
  const parsed = Number(value ?? 0);
  return Number.isFinite(parsed) ? parsed : 0;
}
function absAmount(value: unknown) {
  return Math.abs(num(value)).toFixed(5);
}
/** A bill reference row carries its amount in either debit or credit. */
function allocationAmount(row: Json) {
  return num(row.debit) > 0 ? String(row.debit) : String(row.credit ?? "0");
}
function toUser(user: Json): AuthenticatedUser {
  return {
    userId: user.userId, userName: user.userName, displayName: user.displayName ?? user.userName,
    roleName: user.roleName ?? null, isAdmin: Boolean(user.isAdmin),
    privileges: Array.isArray(user.privileges) ? user.privileges : [],
  };
}

/** Same rule as the desktop app's CheckUserPrivilege and the backend: admins can do everything, others need
 * the role privilege for that form and action, e.g. canDo(user, "frmCustomer", "Delete"). The backend checks
 * again on every request; this only decides whether to show the button. */
export function canDo(user: AuthenticatedUser | null | undefined, formName: string, action: string) {
  if (!user) return false;
  if (user.isAdmin) return true;
  return (user.privileges ?? []).some((p) => p.formName === formName && p.action === action);
}

const voucherTypeCache = new Map<string, Promise<Json[]>>();
/** Voucher types of one kind (tbl_VoucherType.typeOfVoucher), default first. */
async function voucherTypesOf(kind: string) {
  if (!voucherTypeCache.has(kind)) {
    const loader = request<BackendPage>(`${V1}/voucher-types${qs({ q: kind, limit: 200 })}`)
      .then((page) => page.items
        .filter((vt) => String(vt.typeOfVoucher ?? "").toLowerCase() === kind.toLowerCase() && vt.isActive !== false)
        .sort((a, b) => Number(Boolean(b.isDefault)) - Number(Boolean(a.isDefault))))
      .catch((error) => { voucherTypeCache.delete(kind); throw error; });
    voucherTypeCache.set(kind, loader);
  }
  return voucherTypeCache.get(kind)!;
}
async function defaultVoucherTypeId(kind: string) {
  const types = await voucherTypesOf(kind);
  if (!types.length) throw new ApiError(422, `No '${kind}' voucher type is configured.`);
  return Number(types[0].voucherTypeId);
}
async function numberingRule(voucherTypeId: number, voucherDate: string): Promise<ContraNumberingRule> {
  return request<ContraNumberingRule>(
    `${V1}/lookups/next-voucher-number${qs({ voucherTypeId, date: `${voucherDate}T00:00:00` })}`,
  );
}
async function exchangeRatesOn(voucherDate: string): Promise<PaymentExchangeRate[]> {
  const [rates, currencies] = await Promise.all([
    request<BackendPage>(`${V1}/exchange-rates${qs({ limit: 500 })}`),
    request<BackendPage>(`${V1}/currencies${qs({ limit: 500 })}`),
  ]);
  const byId = new Map(currencies.items.map((c) => [c.currencyId, c]));
  const cutoff = `${voucherDate}T23:59:59`;
  return rates.items
    .filter((r) => !r.date || String(r.date) <= cutoff)
    .sort((a, b) => String(b.date ?? "").localeCompare(String(a.date ?? "")))
    .map((r) => ({
      id: r.exchangeRateId, currencyId: r.currencyId, rate: r.rate, date: r.date,
      currencyName: byId.get(r.currencyId)?.currencyName ?? null,
      currencySymbol: byId.get(r.currencyId)?.currencySymbol ?? null,
    }));
}
function toAccount(ledger: Json) {
  return { id: ledger.ledgerId, name: ledger.ledgerName, accountGroupId: ledger.accountGroupId,
    accountGroupName: ledger.accountGroupName ?? null, billByBill: Boolean(ledger.billByBill) };
}
async function cashBankAccounts() {
  return (await request<Json[]>(`${V1}/lookups/cash-bank-ledgers`)).map(toAccount);
}
async function ledgerSearch(search: string, limit: number) {
  const page = await request<BackendPage>(`${V1}/ledgers${qs({ q: search, limit: Math.min(limit, 500) })}`);
  return page.items.map(toAccount);
}
async function partyLedgers(search: string, limit: number) {
  const rows = await request<Json[]>(`${V1}/lookups/party-ledgers${qs({ q: search })}`);
  return rows.slice(0, limit).map(toAccount);
}
/** Open bills of a party. Payments settle credit bills, receipts settle debit bills. */
async function openBills(ledgerId: number, side: "Dr" | "Cr") {
  const bills = await request<Json[]>(`${V1}/ledgers/${ledgerId}/open-bills`);
  return bills.filter((b) => b.side === side).map((b) => ({
    ledgerId, sourceVoucherTypeId: b.voucherTypeId, sourceVoucherTypeName: b.voucherTypeName,
    sourceVoucherNo: b.voucherNo, sourceInvoiceNo: b.invoiceNo, pendingAmount: absAmount(b.balance),
    exchangeRateId: 1, exchangeRate: 1, currencyId: null, currencyName: null, currencySymbol: null,
    contractId: null,
  }));
}
function registerDates(filters: { fromDate?: string; toDate?: string }) {
  return {
    fromDate: filters.fromDate ? `${filters.fromDate.slice(0, 10)}T00:00:00` : undefined,
    toDate: filters.toDate ? `${filters.toDate.slice(0, 10)}T00:00:00` : undefined,
  };
}

export async function login(username: string, password: string) {
  const result = await request<{ user: Json }>(`${V1}/auth/login`, {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
  return { user: toUser(result.user) };
}
export async function logout() {
  return request<void>(`${V1}/auth/logout`, { method: "POST" });
}
export async function getCurrentUser() {
  return toUser(await request<Json>(`${V1}/auth/me`));
}

export async function getCustomersPage(offset = 0, limit = 10, _order?: "asc" | "desc") {
  void _order; // the backend sorts customers by name
  return request<Page<CustomerRecord>>(`${V1}/customers${qs({ offset, limit })}`);
}
export async function searchCustomersPage(
  offset = 0,
  limit = 10,
  name?: string,
  mobile?: string,
  _order?: "asc" | "desc",
) {
  void _order;
  return request<Page<CustomerRecord>>(`${V1}/customers${qs({ offset, limit, q: name, mobile })}`);
}
export async function createCustomer(payload: CustomerPayload) {
  return request<CustomerRecord>(`${V1}/customers`, {
    method: "POST",
    body: JSON.stringify(blankToNull(payload)),
  });
}
export async function deleteCustomer(id: number) {
  return request<void>(`${V1}/customers/${id}`, { method: "DELETE" });
}
export async function updateCustomer(id: number, payload: CustomerPayload) {
  return request<CustomerRecord>(`${V1}/customers/${id}`, {
    method: "PUT",
    body: JSON.stringify(blankToNull(payload)),
  });
}

// ------------------------------------------------------------------ fleet: lookups, vehicles, tariffs
export async function getLookup(path: string) {
  return request<LookupRecord[]>(`${V1}/lookups/${path}`);
}

export async function getVehiclesPage(
  offset = 0,
  limit = 10,
  filters: { q?: string; plateNo?: string; fleetNo?: string } = {},
) {
  return request<Page<VehicleRecord>>(
    `${V1}/vehicles/page${qs({ offset, limit, q: filters.q, plate_no: filters.plateNo, fleet_no: filters.fleetNo })}`,
  );
}
export async function createVehicle(payload: VehiclePayload) {
  return request<VehicleRecord>(`${V1}/vehicles`, { method: "POST", body: JSON.stringify(blankToNull(payload)) });
}
export async function updateVehicle(id: number, payload: VehiclePayload) {
  return request<VehicleRecord>(`${V1}/vehicles/${id}`, { method: "PATCH", body: JSON.stringify(blankToNull(payload)) });
}

export async function deleteVehicle(id: number) {
  return request<void>(`${V1}/vehicles/${id}`, { method: "DELETE" });
}

export async function getTariffGroups(q = "") {
  return request<TariffGroup[]>(
    q ? `${V1}/vehicle-tariff-groups/search${qs({ q })}` : `${V1}/vehicle-tariff-groups`,
  );
}
export async function getTariffGroup(id: number) {
  return request<TariffRates>(`${V1}/vehicle-tariff-groups/${id}`);
}
export async function createTariffGroup(name: string) {
  return request<TariffGroup>(`${V1}/vehicle-tariff-groups`, {
    method: "POST",
    body: JSON.stringify({ TariffGroupName: name }),
  });
}
export async function deleteTariffGroup(id: number) {
  return request<void>(`${V1}/vehicle-tariff-groups/${id}`, { method: "DELETE" });
}
export async function updateTariffGroup(id: number, payload: Record<string, string | number | null>) {
  return request<TariffRates>(`${V1}/vehicle-tariff-groups/${id}`, {
    method: "PATCH",
    body: JSON.stringify(blankToNull(payload)),
  });
}

// ------------------------------------------------------------------ fleet: contracts
export async function createContract(payload: ContractPayload) {
  return request<ContractDetail>(`${V1}/contracts`, { method: "POST", body: JSON.stringify(payload) });
}
export async function getContractsPage(
  offset = 0,
  limit = 10,
  filters: { customerName?: string; agreementNo?: string; vehicle?: string } = {},
) {
  return request<Page<ContractViewRow>>(`${V1}/contracts/view/page${qs({ offset, limit, ...filters })}`);
}
export async function getContract(id: number) {
  return request<ContractDetail>(`${V1}/contracts/${id}`);
}
export async function updateContract(id: number, payload: ContractUpdate) {
  return request<ContractDetail>(`${V1}/contracts/${id}`, { method: "PATCH", body: JSON.stringify(payload) });
}
/** Address of the printable rental agreement PDF (opened directly by the browser). */
export function getContractPrintPdfUrl(contractId: number, assignmentId: number) {
  return `${API_BASE}${V1}/contracts/${contractId}/print.pdf${qs({ assignmentId })}`;
}

// ------------------------------------------------------------------ fleet: rental invoices
export async function getInvoiceLookup(name: string, params: Record<string, QueryValue> = {}): Promise<InvoiceLookup[]> {
  if (name === "exchange-rates") {
    const date = typeof params.date === "string" && params.date ? params.date.slice(0, 10) : new Date().toISOString().slice(0, 10);
    return (await exchangeRatesOn(date)).map((r) => ({
      id: r.id, name: `${r.currencySymbol ?? r.currencyName ?? "Rate"} ${num(r.rate)}`, rate: r.rate,
      currencyId: r.currencyId, currencyName: r.currencyName, currencySymbol: r.currencySymbol,
    }));
  }
  return request<InvoiceLookup[]>(`${V1}/lookups/${name}${qs(params)}`);
}
export async function getDueRentalInvoices(asOfDate?: string) {
  return request<RentalInvoiceDueRow[]>(`${V1}/rental-invoices/due${qs({ asOfDate })}`);
}
export async function previewRentalInvoice(
  contractId: number,
  payload: RentalInvoiceSettings & { asOfDate?: string | null },
) {
  return request<RentalInvoicePreview>(`${V1}/contracts/${contractId}/rental-invoices/preview`, {
    method: "POST", body: JSON.stringify(payload),
  });
}
function toSalesInvoice(doc: Json): SalesInvoiceResponse {
  return {
    salesMasterId: doc.salesMasterId, invoiceType: "rental", voucherTypeId: doc.voucherTypeId, voucherNo: doc.voucherNo,
    invoiceNo: doc.invoiceNo, invoiceDate: doc.date, customerName: doc.customerName, contractRefNo: doc.contractRefNo,
    vehicleNos: doc.vehicleNos, grandTotal: doc.grandTotal, isPosted: doc.isPosted, customerId: doc.ledgerId,
    contractId: doc.contractId || null, creditPeriod: doc.creditPeriod ?? 0, lpoNo: doc.lpoNo,
    salesAccountId: doc.salesAccount, salesAccountName: null, exchangeRateId: doc.exchangeRateId,
    locationName: doc.extra1 || null, taxAmount: doc.taxAmount, billDiscount: doc.billDiscount,
    totalAmount: doc.totalAmount, narration: doc.narration,
    lines: (doc.details ?? []).map((d: Json) => ({
      itemTypeId: d.itemTypeId, itemTypeName: d.description, vehicleId: d.vehicleId ?? 0, description: d.description,
      quantity: d.qty, unitId: d.unitId, rate: d.rate, taxId: d.taxId, taxAmount: d.taxAmount, amount: d.amount,
    })),
  };
}
export async function createRentalInvoice(
  contractId: number,
  payload: RentalInvoiceSettings & { asOfDate?: string | null },
) {
  return toSalesInvoice(await request<Json>(`${V1}/contracts/${contractId}/rental-invoices`, {
    method: "POST", body: JSON.stringify(payload),
  }));
}
export async function deleteRentalInvoice(contractId: number, salesMasterId: number) {
  return request<void>(`${V1}/contracts/${contractId}/rental-invoices/${salesMasterId}`, { method: "DELETE" });
}
export async function getSalesInvoicesPage(
  offset = 0,
  limit = 10,
  filters: { q?: string; invoiceType?: string; posted?: boolean | "" } = {},
) {
  return request<Page<SalesInvoiceRegisterRow>>(`${V1}/rental-invoices/register${qs({
    offset, limit, q: filters.q, invoiceType: filters.invoiceType, posted: filters.posted,
  })}`);
}

// ------------------------------------------------------------------ contra vouchers
const CONTRA = "Contra Voucher";
const toDirection = (type: unknown): ContraDirection => (type === "Withdraw" ? "withdrawal" : "deposit");

function toContra(doc: Json): ContraVoucherResponse {
  const lines: ContraVoucherLine[] = (doc.details ?? []).map((d: Json) => ({
    contraDetailsId: d.contraDetailsId, ledgerId: d.ledgerId, ledgerName: d.ledgerName, amount: String(d.amount),
    exchangeRateId: d.exchangeRateId, exchangeRate: d.exchangeRate ?? 1,
    baseAmount: (num(d.amount) * num(d.exchangeRate ?? 1)).toFixed(5),
    chequeNo: d.chequeNo || null, chequeDate: d.chequeNo ? d.chequeDate : null,
    currencyId: null, currencyName: null, currencySymbol: null,
  }));
  return {
    contraMasterId: doc.contraMasterId, voucherNo: doc.voucherNo, invoiceNo: doc.invoiceNo, voucherDate: doc.date,
    direction: toDirection(doc.type), headerLedgerId: doc.ledgerId, headerLedgerName: doc.ledgerName,
    offsetAccountNames: lines.map((l) => l.ledgerName ?? ""), lineCount: lines.length, totalAmount: doc.totalAmount,
    narration: doc.narration, voucherTypeId: doc.voucherTypeId, suffixPrefixId: doc.suffixPrefixId ?? 0,
    idempotencyKey: null, userId: doc.userId, financialYearId: doc.financialYearId, lines,
  };
}
async function contraBody(payload: ContraVoucherPayload) {
  return JSON.stringify({
    voucherTypeId: await defaultVoucherTypeId(CONTRA), voucherNo: payload.manualVoucherNo || null,
    date: payload.voucherDate, ledgerId: payload.headerLedgerId, narration: payload.narration || null,
    type: payload.direction === "withdrawal" ? "Withdraw" : "Deposit",
    lines: payload.lines.map((l) => ({ ledgerId: l.ledgerId, amount: l.amount, exchangeRateId: l.exchangeRateId,
      chequeNo: l.chequeNo || null, chequeDate: l.chequeNo ? l.chequeDate || null : null })),
  });
}

export async function getContraVouchersPage(offset = 0, limit = 25, filters: ContraRegisterFilters = {}) {
  const page = await request<BackendPage>(`${V1}/contra-vouchers${qs({
    offset, limit, ...registerDates(filters), voucherNo: filters.voucherNo, ledgerId: filters.ledgerId,
    type: filters.direction ? (filters.direction === "withdrawal" ? "Withdraw" : "Deposit") : undefined,
  })}`);
  return { ...page, items: page.items.map((r) => ({
    contraMasterId: r.contraMasterId, voucherNo: r.voucherNo, invoiceNo: r.invoiceNo, voucherDate: r.date,
    direction: toDirection(r.type), headerLedgerId: r.ledgerId, headerLedgerName: r.ledgerName,
    offsetAccountNames: r.detailAccountNames ?? [], lineCount: r.lineCount ?? 0, totalAmount: r.totalAmount,
    narration: r.narration,
  })) } as Page<ContraVoucherRegisterRow>;
}
export async function getContraVoucher(id: number) {
  return toContra(await request<Json>(`${V1}/contra-vouchers/${id}`));
}
export async function getContraAccounts(): Promise<ContraAccount[]> {
  return (await cashBankAccounts()).map((a) => ({ ...a, isBank: !/cash/i.test(a.accountGroupName ?? "") }));
}
export async function getContraExchangeRates(voucherDate: string): Promise<ContraExchangeRate[]> {
  return exchangeRatesOn(voucherDate);
}
export async function getContraNumberingRule(voucherDate: string) {
  return numberingRule(await defaultVoucherTypeId(CONTRA), voucherDate);
}
export async function createContraVoucher(payload: ContraVoucherPayload) {
  return toContra(await request<Json>(`${V1}/contra-vouchers`, { method: "POST", body: await contraBody(payload) }));
}
export async function updateContraVoucher(id: number, payload: ContraVoucherPayload) {
  return toContra(await request<Json>(`${V1}/contra-vouchers/${id}`, { method: "PUT", body: await contraBody(payload) }));
}
export async function deleteContraVoucher(id: number) {
  return request<void>(`${V1}/contra-vouchers/${id}`, { method: "DELETE" });
}
export async function getContraPrintData(id: number) {
  return getContraVoucher(id);
}

// ------------------------------------------------------------------ payment & receipt vouchers
const REF_TO_API = { against: "Against", new: "New", on_account: "OnAccount" } as const;
const REF_FROM_API: Record<string, PaymentReferenceType> = { Against: "against", New: "new", OnAccount: "on_account" };

type CashKind = {
  path: string; kind: string; idKey: string; detailIdKey: string; ledgerKey: "payingLedger" | "receivingLedger";
};
const PAYMENT: CashKind = { path: "payment-vouchers", kind: "Payment Voucher", idKey: "paymentMasterId",
  detailIdKey: "paymentDetailsId", ledgerKey: "payingLedger" };
const RECEIPT: CashKind = { path: "receipt-vouchers", kind: "Receipt Voucher", idKey: "receiptMasterId",
  detailIdKey: "receiptDetailsId", ledgerKey: "receivingLedger" };

function toCashAllocations(doc: Json, ledgerId: number) {
  return (doc.billAllocations ?? []).filter((r: Json) => r.ledgerId === ledgerId).map((r: Json) => {
    const against = r.referenceType === "Against";
    return {
      partyBalanceId: r.partyBalanceId ?? 0, referenceType: REF_FROM_API[r.referenceType] ?? "on_account",
      sourceVoucherTypeId: against ? r.voucherTypeId : null, sourceVoucherNo: against ? r.voucherNo : null,
      sourceVoucherTypeName: null, sourceInvoiceNo: against ? r.invoiceNo : null, amount: allocationAmount(r),
      exchangeRateId: r.exchangeRateId ?? 1, exchangeRate: 1, currencyId: null, contractId: r.contractId || null,
    };
  });
}
function toCashVoucher(cfg: CashKind, doc: Json) {
  const lines = (doc.details ?? []).map((d: Json) => ({
    [cfg.detailIdKey]: d[cfg.detailIdKey], ledgerId: d.ledgerId, ledgerName: d.ledgerName, amount: String(d.amount),
    exchangeRateId: d.exchangeRateId, exchangeRate: d.exchangeRate ?? 1,
    baseAmount: (num(d.amount) * num(d.exchangeRate ?? 1)).toFixed(5),
    chequeNo: d.chequeNo || null, chequeDate: d.chequeNo ? d.chequeDate : null,
    vehicleId: d.vehicleId || null, vehicleNo: d.vehicleNo ?? null, billByBill: Boolean(d.billByBill),
    currencyId: null, currencyName: null, currencySymbol: null,
    allocations: toCashAllocations(doc, d.ledgerId),
  }));
  return {
    [cfg.idKey]: doc[cfg.idKey], voucherNo: doc.voucherNo, invoiceNo: doc.invoiceNo, voucherTypeId: doc.voucherTypeId,
    voucherTypeName: doc.voucherTypeName, voucherDate: doc.date, [`${cfg.ledgerKey}Id`]: doc.ledgerId,
    [`${cfg.ledgerKey}Name`]: doc.ledgerName, totalAmount: doc.totalAmount, narration: doc.narration,
    isPosted: Boolean(doc.isPosted), detailAccountNames: lines.map((l: Json) => l.ledgerName ?? ""),
    lineCount: lines.length, suffixPrefixId: doc.suffixPrefixId ?? 0, idempotencyKey: null, userId: doc.userId,
    financialYearId: doc.financialYearId, lines,
  };
}
function toCashRegisterRow(cfg: CashKind, r: Json) {
  return {
    [cfg.idKey]: r[cfg.idKey], voucherNo: r.voucherNo, invoiceNo: r.invoiceNo, voucherTypeId: r.voucherTypeId,
    voucherTypeName: r.voucherTypeName, voucherDate: r.date, [`${cfg.ledgerKey}Id`]: r.ledgerId,
    [`${cfg.ledgerKey}Name`]: r.ledgerName, totalAmount: r.totalAmount, narration: r.narration,
    isPosted: Boolean(r.isPosted), detailAccountNames: r.detailAccountNames ?? [], lineCount: r.lineCount ?? 0,
  };
}
type CashPayload = {
  voucherTypeId: number; voucherDate: string; manualVoucherNo?: string | null; narration?: string | null;
  lines: { ledgerId: number; amount: string; exchangeRateId: number; chequeNo?: string | null; chequeDate?: string | null;
    vehicleId?: number | null;
    allocations: { referenceType: string; sourceVoucherTypeId?: number | null; sourceVoucherNo?: string | null;
      contractId?: number | null; amount: string }[] }[];
};
function cashBody(payload: CashPayload, ledgerId: number, post: boolean) {
  return JSON.stringify({
    voucherTypeId: payload.voucherTypeId, voucherNo: payload.manualVoucherNo || null, date: payload.voucherDate,
    ledgerId, narration: payload.narration || null, post,
    lines: payload.lines.map((l) => ({
      ledgerId: l.ledgerId, amount: l.amount, exchangeRateId: l.exchangeRateId, chequeNo: l.chequeNo || null,
      chequeDate: l.chequeNo ? l.chequeDate || null : null, vehicleId: l.vehicleId || null,
      allocations: l.allocations.map((a) => ({
        referenceType: REF_TO_API[a.referenceType as keyof typeof REF_TO_API] ?? "OnAccount", amount: a.amount,
        againstVoucherTypeId: a.referenceType === "against" ? a.sourceVoucherTypeId : null,
        againstVoucherNo: a.referenceType === "against" ? a.sourceVoucherNo : null,
        contractId: a.contractId || null,
      })),
    })),
  });
}
async function cashRegister(cfg: CashKind, offset: number, limit: number, f: PaymentRegisterFilters & ReceiptRegisterFilters) {
  const page = await request<BackendPage>(`${V1}/${cfg.path}${qs({
    offset, limit, ...registerDates(f), voucherNo: f.voucherNo, voucherTypeId: f.voucherTypeId,
    ledgerId: f.payingLedgerId ?? f.receivingLedgerId, amount: f.amount, lineLedgerId: f.partyLedgerId,
    chequeNo: f.chequeNo, posted: f.posted,
  })}`);
  return { ...page, items: page.items.map((r) => toCashRegisterRow(cfg, r)) };
}
async function cashGet(cfg: CashKind, id: number) {
  return toCashVoucher(cfg, await request<Json>(`${V1}/${cfg.path}/${id}`));
}
async function cashSave(cfg: CashKind, payload: CashPayload, ledgerId: number, id?: number) {
  if (id === undefined) // new vouchers are saved as drafts; the Post button posts them
    return toCashVoucher(cfg, await request<Json>(`${V1}/${cfg.path}`, { method: "POST", body: cashBody(payload, ledgerId, false) }));
  const current = await request<Json>(`${V1}/${cfg.path}/${id}`);
  return toCashVoucher(cfg, await request<Json>(`${V1}/${cfg.path}/${id}`, {
    method: "PUT", body: cashBody(payload, ledgerId, Boolean(current.isPosted)),
  }));
}
async function cashAction(cfg: CashKind, id: number, action: "post" | "unpost") {
  return toCashVoucher(cfg, await request<Json>(`${V1}/${cfg.path}/${id}/${action}`, { method: "POST" }));
}
async function cashVoucherTypes(cfg: CashKind) {
  return (await voucherTypesOf(cfg.kind)).map((vt) => ({ id: vt.voucherTypeId, name: vt.voucherTypeName,
    numberingMethod: vt.methodOfVoucherNumbering }));
}

export async function getPaymentVouchersPage(offset = 0, limit = 25, filters: PaymentRegisterFilters = {}) {
  return (await cashRegister(PAYMENT, offset, limit, filters)) as Page<PaymentVoucherRegisterRow>;
}
export async function getPaymentVoucher(id: number) {
  return (await cashGet(PAYMENT, id)) as unknown as PaymentVoucherResponse;
}
export async function getPaymentVoucherTypes(): Promise<PaymentVoucherType[]> {
  return cashVoucherTypes(PAYMENT);
}
export async function getPaymentPayingAccounts(): Promise<PaymentAccount[]> {
  return cashBankAccounts();
}
export async function getPaymentDetailAccounts(search = "", limit = 200): Promise<PaymentDetailAccount[]> {
  return ledgerSearch(search, limit);
}
export async function getPaymentPartyLedgers(search = "", limit = 200): Promise<PaymentDetailAccount[]> {
  return partyLedgers(search, limit);
}
export async function getPaymentExchangeRates(voucherDate: string) {
  return exchangeRatesOn(voucherDate);
}
export async function getPaymentVehicles(search = "", limit = 200) {
  return request<PaymentVehicle[]>(`${V1}/lookups/vehicles${qs({ search, limit })}`);
}
export async function getPaymentNumberingRule(voucherTypeId: number, voucherDate: string): Promise<PaymentNumberingRule> {
  return numberingRule(voucherTypeId, voucherDate);
}
export async function getPaymentOpenReferences(ledgerId: number): Promise<OpenPaymentReference[]> {
  return openBills(ledgerId, "Cr");
}
export async function createPaymentVoucher(payload: PaymentVoucherPayload) {
  return (await cashSave(PAYMENT, payload, payload.payingLedgerId)) as unknown as PaymentVoucherResponse;
}
export async function updatePaymentVoucher(id: number, payload: PaymentVoucherPayload) {
  return (await cashSave(PAYMENT, payload, payload.payingLedgerId, id)) as unknown as PaymentVoucherResponse;
}
export async function deletePaymentVoucher(id: number) {
  return request<void>(`${V1}/payment-vouchers/${id}`, { method: "DELETE" });
}
export async function postPaymentVoucher(id: number) {
  return (await cashAction(PAYMENT, id, "post")) as unknown as PaymentVoucherResponse;
}
export async function unpostPaymentVoucher(id: number) {
  return (await cashAction(PAYMENT, id, "unpost")) as unknown as PaymentVoucherResponse;
}
export async function getPaymentPrintData(id: number) {
  return getPaymentVoucher(id);
}

export async function getReceiptVouchersPage(offset = 0, limit = 25, filters: ReceiptRegisterFilters = {}) {
  return (await cashRegister(RECEIPT, offset, limit, filters)) as Page<ReceiptVoucherRegisterRow>;
}
export async function getReceiptVoucher(id: number) {
  return (await cashGet(RECEIPT, id)) as unknown as ReceiptVoucherResponse;
}
export async function getReceiptVoucherTypes(): Promise<ReceiptVoucherType[]> {
  return cashVoucherTypes(RECEIPT);
}
export async function getReceiptReceivingAccounts(): Promise<ReceiptAccount[]> {
  return cashBankAccounts();
}
export async function getReceiptDetailAccounts(search = "", limit = 200): Promise<ReceiptDetailAccount[]> {
  return ledgerSearch(search, limit);
}
export async function getReceiptPartyLedgers(search = "", limit = 200): Promise<ReceiptDetailAccount[]> {
  return partyLedgers(search, limit);
}
export async function getReceiptExchangeRates(voucherDate: string): Promise<ReceiptExchangeRate[]> {
  return exchangeRatesOn(voucherDate);
}
export async function getReceiptNumberingRule(voucherTypeId: number, voucherDate: string): Promise<ReceiptNumberingRule> {
  return numberingRule(voucherTypeId, voucherDate);
}
export async function getReceiptOpenReferences(ledgerId: number): Promise<OpenReceiptReference[]> {
  return openBills(ledgerId, "Dr");
}
export async function getReceiptPartyContracts(ledgerId: number) {
  return request<ReceiptContract[]>(`${V1}/lookups/contracts${qs({ customerId: ledgerId })}`);
}
export async function createReceiptVoucher(payload: ReceiptVoucherPayload) {
  return (await cashSave(RECEIPT, payload, payload.receivingLedgerId)) as unknown as ReceiptVoucherResponse;
}
export async function updateReceiptVoucher(id: number, payload: ReceiptVoucherPayload) {
  return (await cashSave(RECEIPT, payload, payload.receivingLedgerId, id)) as unknown as ReceiptVoucherResponse;
}
export async function deleteReceiptVoucher(id: number) {
  return request<void>(`${V1}/receipt-vouchers/${id}`, { method: "DELETE" });
}
export async function postReceiptVoucher(id: number) {
  return (await cashAction(RECEIPT, id, "post")) as unknown as ReceiptVoucherResponse;
}
export async function unpostReceiptVoucher(id: number) {
  return (await cashAction(RECEIPT, id, "unpost")) as unknown as ReceiptVoucherResponse;
}
export async function getReceiptPrintData(id: number) {
  return getReceiptVoucher(id);
}

// ------------------------------------------------------------------ PDC payable / receivable
const PDC_KIND = { payable: "PDC Payable", receivable: "PDC Receivable" } as const;
function pdcBase(kind: PDCSourceType) { return kind === "payable" ? `${V1}/pdc-payables` : `${V1}/pdc-receivables`; }
function pdcIdKey(kind: PDCSourceType) { return kind === "payable" ? "pdcPayableMasterId" : "pdcReceivableMasterId"; }

async function pdcInstruments(kind: PDCSourceType, params: Record<string, QueryValue>) {
  return request<Json[]>(`${V1}/pdc-instruments${qs({ pdcType: PDC_KIND[kind], ...params })}`);
}
function toPdcRow(kind: PDCSourceType, i: Json): PDCVoucherRegisterRow {
  return {
    id: i.pdcMasterId, sourceType: kind, invoiceNo: i.invoiceNo, voucherTypeId: i.voucherTypeId,
    voucherTypeName: i.voucherTypeName ?? "", voucherDate: i.date, controlLedgerId: i.controlLedgerId,
    controlLedgerName: i.controlLedgerName, partyLedgerId: i.ledgerId, partyLedgerName: i.ledgerName,
    bankLedgerId: i.bankId, bankLedgerName: i.bankName, amount: i.amount, chequeNo: i.chequeNo,
    chequeDate: i.chequeDate, narration: i.narration, status: i.status,
  };
}
async function pdcPayloadBody(kind: PDCSourceType, payload: PDCVoucherPayload) {
  const allocations = (payload.allocations ?? []).filter((a) => num(a.amount) > 0).map((a) => ({
    referenceType: "Against", againstVoucherTypeId: a.sourceVoucherTypeId, againstVoucherNo: a.sourceVoucherNo,
    amount: a.amount,
  }));
  const allocated = allocations.reduce((sum, a) => sum + num(a.amount), 0);
  const rest = num(payload.amount) - allocated;
  if (allocations.length && rest > 0.000001) // the unallocated part stays on account
    allocations.push({ referenceType: "OnAccount", amount: rest.toFixed(5), againstVoucherTypeId: null as unknown as number,
      againstVoucherNo: null as unknown as string });
  return JSON.stringify({
    voucherTypeId: await defaultVoucherTypeId(PDC_KIND[kind]), voucherNo: payload.manualVoucherNo || null,
    date: payload.voucherDate, ledgerId: payload.partyLedgerId, bankId: payload.bankLedgerId, amount: payload.amount,
    chequeNo: payload.chequeNo, chequeDate: payload.chequeDate, narration: payload.narration || null, allocations,
  });
}
async function toPdcVoucher(kind: PDCSourceType, doc: Json): Promise<PDCVoucherResponse> {
  const id = doc[pdcIdKey(kind)];
  const [instrument] = await pdcInstruments(kind, { ids: String(id) });
  const row = instrument ? toPdcRow(kind, instrument) : toPdcRow(kind, { ...doc, pdcMasterId: id, status: "Pending" });
  const allocations = (doc.billAllocations ?? []).filter((r: Json) => r.referenceType === "Against").map((r: Json) => ({
    ledgerId: r.ledgerId, ledgerName: r.ledgerName, sourceVoucherTypeId: r.voucherTypeId, sourceVoucherNo: r.voucherNo,
    sourceInvoiceNo: r.invoiceNo, sourceVoucherTypeName: null, amount: allocationAmount(r),
  }));
  return { ...row, voucherNo: doc.voucherNo, financialYearId: doc.financialYearId, idempotencyKey: null, allocations };
}

export async function getPDCVouchersPage(kind: PDCSourceType, offset = 0, limit = 25, filters: PDCRegisterFilters = {}) {
  const page = await request<BackendPage>(`${pdcBase(kind)}${qs({
    offset, limit, ...registerDates(filters), voucherNo: filters.voucherNo, ledgerId: filters.ledgerId,
    amount: filters.amount, chequeNo: filters.chequeNo,
  })}`);
  const ids = page.items.map((r) => r[pdcIdKey(kind)]);
  const instruments = ids.length ? await pdcInstruments(kind, { ids: ids.join(","), limit: 1000 }) : [];
  const byId = new Map(instruments.map((i) => [i.pdcMasterId, i]));
  let items = ids.map((id) => byId.get(id)).filter(Boolean).map((i) => toPdcRow(kind, i as Json));
  if (filters.bankId) items = items.filter((r) => r.bankLedgerId === Number(filters.bankId));
  if (filters.status) items = items.filter((r) => r.status === filters.status);
  return { ...page, items } as Page<PDCVoucherRegisterRow>;
}
export async function getPDCVoucher(kind: PDCSourceType, id: number) {
  return toPdcVoucher(kind, await request<Json>(`${pdcBase(kind)}/${id}`));
}
export async function getPDCLookups(kind: PDCSourceType, role: "accounts" | "control-accounts" | "banks" | "party-ledgers", search = ""): Promise<PDCLookup[]> {
  if (role === "control-accounts") {
    const control = await request<Json>(`${V1}/lookups/pdc-control-ledger${qs({ pdcType: PDC_KIND[kind] })}`);
    return [{ id: control.id, name: control.name }];
  }
  if (role === "banks")
    return (await getContraAccounts()).filter((a) => a.isBank && (!search || a.name.toLowerCase().includes(search.toLowerCase())));
  if (role === "party-ledgers") {
    const page = await request<BackendPage>(`${V1}/${kind === "payable" ? "suppliers" : "customers"}${qs({ q: search, limit: 200 })}`);
    return page.items.map(toAccount);
  }
  return ledgerSearch(search, 200);
}
export async function getPDCNumberingRule(kind: PDCSourceType, date: string): Promise<PDCNumberingRule> {
  return numberingRule(await defaultVoucherTypeId(PDC_KIND[kind]), date);
}
export async function getPDCOpenReferences(kind: PDCSourceType, ledgerId: number): Promise<PDCOpenReference[]> {
  return openBills(ledgerId, kind === "payable" ? "Cr" : "Dr");
}
export async function createPDCVoucher(kind: PDCSourceType, payload: PDCVoucherPayload) {
  const doc = await request<Json>(`${pdcBase(kind)}`, { method: "POST", body: await pdcPayloadBody(kind, payload) });
  return toPdcVoucher(kind, doc);
}
export async function updatePDCVoucher(kind: PDCSourceType, id: number, payload: PDCVoucherPayload) {
  const doc = await request<Json>(`${pdcBase(kind)}/${id}`, { method: "PUT", body: await pdcPayloadBody(kind, payload) });
  return toPdcVoucher(kind, doc);
}
export async function deletePDCVoucher(kind: PDCSourceType, id: number) {
  return request<void>(`${pdcBase(kind)}/${id}`, { method: "DELETE" });
}
export async function getPDCPrintData(kind: PDCSourceType, id: number) {
  return getPDCVoucher(kind, id);
}

// ------------------------------------------------------------------ PDC clearances
const PDC_CLEARANCE = "PDC Clearance";
const sourceTypeOf = (type: unknown): PDCSourceType => (type === "PDC Receivable" ? "receivable" : "payable");

async function toClearances(rows: Json[]): Promise<PDCClearance[]> {
  const idsByKind: Record<PDCSourceType, number[]> = { payable: [], receivable: [] };
  for (const r of rows) idsByKind[sourceTypeOf(r.type)].push(r.againstId);
  const instruments = new Map<string, Json>();
  for (const kind of ["payable", "receivable"] as PDCSourceType[])
    if (idsByKind[kind].length)
      for (const i of await pdcInstruments(kind, { ids: idsByKind[kind].join(","), limit: 1000 }))
        instruments.set(`${kind}:${i.pdcMasterId}`, i);
  return rows.map((r) => {
    const kind = sourceTypeOf(r.type);
    const i = instruments.get(`${kind}:${r.againstId}`) ?? {};
    return {
      id: r.PDCClearanceMasterId, voucherNo: r.voucherNo, invoiceNo: r.invoiceNo, voucherTypeId: r.voucherTypeId,
      clearanceDate: r.date, sourceType: kind, sourceId: r.againstId, sourceInvoiceNo: i.invoiceNo ?? "",
      controlLedgerId: i.controlLedgerId, controlLedgerName: i.ledgerName || i.controlLedgerName,
      partyLedgerId: i.ledgerId, partyLedgerName: i.ledgerName, bankLedgerId: i.bankId, bankLedgerName: i.bankName,
      amount: i.amount ?? 0, chequeNo: i.chequeNo ?? "", chequeDate: i.chequeDate, status: r.status,
      narration: r.narration, financialYearId: r.financialYearId, idempotencyKey: null,
    };
  });
}
async function clearanceBody(sourceType: PDCSourceType, sourceId: number, payload: PDCClearancePayload) {
  return JSON.stringify({
    voucherTypeId: await defaultVoucherTypeId(PDC_CLEARANCE), date: payload.clearanceDate,
    pdcType: PDC_KIND[sourceType], pdcMasterId: sourceId, status: payload.status, narration: payload.narration || null,
  });
}

export async function getPDCClearancesPage(offset = 0, limit = 25, filters: PDCClearanceFilters = {}) {
  const page = await request<BackendPage>(`${V1}/pdc-clearances${qs({
    offset, limit, ...registerDates(filters), ledgerId: filters.ledgerId,
    type: filters.sourceType ? PDC_KIND[filters.sourceType] : undefined,
  })}`);
  let items = await toClearances(page.items);
  if (filters.status) items = items.filter((c) => c.status === filters.status);
  if (filters.bankId) items = items.filter((c) => c.bankLedgerId === Number(filters.bankId));
  if (filters.chequeNo) items = items.filter((c) => c.chequeNo === filters.chequeNo);
  return { ...page, items } as Page<PDCClearance>;
}
export async function getPendingPDCInstruments(sourceType: PDCSourceType) {
  return (await pdcInstruments(sourceType, { status: "Pending", limit: 100 })).map((i) => toPdcRow(sourceType, i));
}
export async function createPDCClearance(sourceType: PDCSourceType, sourceId: number, payload: PDCClearancePayload) {
  const doc = await request<Json>(`${V1}/pdc-clearances`, { method: "POST", body: await clearanceBody(sourceType, sourceId, payload) });
  return (await toClearances([doc]))[0];
}
export async function getPDCClearance(id: number) {
  return (await toClearances([await request<Json>(`${V1}/pdc-clearances/${id}`)]))[0];
}
export async function updatePDCClearance(id: number, payload: PDCClearancePayload) {
  const current = await request<Json>(`${V1}/pdc-clearances/${id}`);
  const doc = await request<Json>(`${V1}/pdc-clearances/${id}`, {
    method: "PUT", body: await clearanceBody(sourceTypeOf(current.type), current.againstId, payload),
  });
  return (await toClearances([doc]))[0];
}
export async function deletePDCClearance(id: number) {
  return request<void>(`${V1}/pdc-clearances/${id}`, { method: "DELETE" });
}
export async function getPDCClearancePrintData(id: number) {
  return getPDCClearance(id);
}
