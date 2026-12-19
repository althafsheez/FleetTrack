// Drives the frontend's lib/api.ts against a running Balance backend, the way the pages do.
let cookie = "";
const realFetch = globalThis.fetch;
globalThis.fetch = (async (input: any, init: any = {}) => {
  const headers = { ...(init.headers ?? {}), ...(cookie ? { cookie } : {}) };
  const res = await realFetch(input, { ...init, headers });
  const set = res.headers.get("set-cookie");
  if (set) cookie = set.split(";")[0];
  return res;
}) as typeof fetch;

const api = await import(process.argv[2]);
const today = new Date().toISOString().slice(0, 10);
let failures = 0;
async function step(name: string, fn: () => Promise<unknown>) {
  try { const out = await fn(); console.log(`PASS ${name}${out !== undefined ? ` -> ${JSON.stringify(out).slice(0, 140)}` : ""}`); return out; }
  catch (e: any) { failures++; console.log(`FAIL ${name}: ${e?.message ?? e}`); return undefined; }
}
const must = (cond: unknown, msg: string) => { if (!cond) throw new Error(msg); };

// login / dashboard
await step("login", async () => (await api.login("admin", "admin")).user);
await step("getCurrentUser", async () => { const u = await api.getCurrentUser(); must(u.displayName === "admin", "displayName"); return u; });

// customers page
const cust: any = await step("createCustomer", async () => api.createCustomer({ ledgerName: "SMOKE CUSTOMER", mobile: "0501234567", email: "", emirateId: null, openingBalance: "500", crOrDr: "Dr" }));
await step("getCustomersPage", async () => { const p = await api.getCustomersPage(0, 10); must(p.total >= 1, "total"); return p.total; });
await step("searchCustomersPage", async () => { const p = await api.searchCustomersPage(0, 10, "smoke"); must(p.items[0]?.ledgerName === "SMOKE CUSTOMER", "search"); return p.items.length; });
await step("updateCustomer", async () => (await api.updateCustomer(cust.ledgerId, { ledgerName: "SMOKE CUSTOMER", mobile: "0509999999", openingBalance: "500", crOrDr: "Dr" })).mobile);

// payment voucher page (supplier with opening bill)
const sup = await (await realFetch("http://127.0.0.1:8000/api/v1/suppliers", { method: "POST", headers: { "content-type": "application/json", cookie }, body: JSON.stringify({ ledgerName: "SMOKE SUPPLIER", openingBalance: "800", crOrDr: "Cr" }) })).json();
const types: any = await step("getPaymentVoucherTypes", () => api.getPaymentVoucherTypes());
const paying: any = await step("getPaymentPayingAccounts", () => api.getPaymentPayingAccounts());
await step("getPaymentDetailAccounts", async () => (await api.getPaymentDetailAccounts("", 200)).length);
await step("getPaymentPartyLedgers", async () => (await api.getPaymentPartyLedgers("smoke", 200)).map((x: any) => x.name));
const rates: any = await step("getPaymentExchangeRates", () => api.getPaymentExchangeRates(today));
await step("getPaymentVehicles", () => api.getPaymentVehicles("", 200));
await step("getPaymentNumberingRule", async () => { const r = await api.getPaymentNumberingRule(types[0].id, today); must(r.automatic && r.nextVoucherNo === "1", "rule"); return r.nextInvoiceNo; });
const refs: any = await step("getPaymentOpenReferences", async () => { const r = await api.getPaymentOpenReferences(sup.ledgerId); must(r.length === 1 && Number(r[0].pendingAmount) === 800, "refs"); return r; });
const pay: any = await step("createPaymentVoucher (draft)", async () => {
  const v = await api.createPaymentVoucher({ voucherTypeId: types[0].id, voucherDate: today, payingLedgerId: paying[0].id, narration: "smoke", lines: [{ ledgerId: sup.ledgerId, amount: "300.00000", exchangeRateId: rates[0].id, chequeNo: null, chequeDate: null, vehicleId: null, allocations: [{ referenceType: "against", sourceVoucherTypeId: refs[0].sourceVoucherTypeId, sourceVoucherNo: refs[0].sourceVoucherNo, amount: "300.00000" }] }] });
  must(v.isPosted === false && v.lines[0].allocations[0].referenceType === "against" && v.lines[0].ledgerName === "SMOKE SUPPLIER", "draft shape");
  return { id: v.paymentMasterId, invoiceNo: v.invoiceNo };
});
await step("postPaymentVoucher", async () => { const v = await api.postPaymentVoucher(pay.id); must(v.isPosted, "posted"); return v.isPosted; });
await step("open bill reduced", async () => { const r = await api.getPaymentOpenReferences(sup.ledgerId); must(Number(r[0].pendingAmount) === 500, `pending ${r[0]?.pendingAmount}`); return r[0].pendingAmount; });
await step("updatePaymentVoucher keeps posted", async () => {
  const v = await api.updatePaymentVoucher(pay.id, { voucherTypeId: types[0].id, voucherDate: today, payingLedgerId: paying[0].id, narration: "smoke edited", lines: [{ ledgerId: sup.ledgerId, amount: "350.00000", exchangeRateId: rates[0].id, allocations: [{ referenceType: "against", sourceVoucherTypeId: refs[0].sourceVoucherTypeId, sourceVoucherNo: refs[0].sourceVoucherNo, amount: "350.00000" }] }] });
  must(v.isPosted && Number(v.totalAmount) === 350, "edit"); return v.totalAmount;
});
await step("getPaymentVouchersPage + filters", async () => { const p = await api.getPaymentVouchersPage(0, 25, { partyLedgerId: sup.ledgerId, posted: true, fromDate: today, toDate: today }); must(p.total === 1 && p.items[0].detailAccountNames[0] === "SMOKE SUPPLIER", "register"); return p.items[0]; });
await step("unpostPaymentVoucher", async () => (await api.unpostPaymentVoucher(pay.id)).isPosted);
await step("getPaymentPrintData", async () => (await api.getPaymentPrintData(pay.id)).invoiceNo);
await step("deletePaymentVoucher", () => api.deletePaymentVoucher(pay.id));

// receipt voucher page
const rtypes: any = await step("getReceiptVoucherTypes", () => api.getReceiptVoucherTypes());
const rrefs: any = await step("getReceiptOpenReferences", async () => { const r = await api.getReceiptOpenReferences(cust.ledgerId); must(r.length === 1, "receipt refs"); return r; });
await step("getReceiptPartyContracts", () => api.getReceiptPartyContracts(cust.ledgerId));
const rec: any = await step("createReceiptVoucher + post", async () => {
  const v = await api.createReceiptVoucher({ voucherTypeId: rtypes[0].id, voucherDate: today, receivingLedgerId: paying[0].id, lines: [{ ledgerId: cust.ledgerId, amount: "500.00000", exchangeRateId: 1, allocations: [{ referenceType: "against", sourceVoucherTypeId: rrefs[0].sourceVoucherTypeId, sourceVoucherNo: rrefs[0].sourceVoucherNo, amount: "500.00000" }] }] });
  const p = await api.postReceiptVoucher(v.receiptMasterId); must(p.isPosted, "post"); return v.receiptMasterId;
});
await step("receipt settled the bill", async () => { const r = await api.getReceiptOpenReferences(cust.ledgerId); must(r.length === 0, "still open"); return r.length; });
await step("getReceiptVouchersPage", async () => (await api.getReceiptVouchersPage(0, 25, {})).total);

// contra page: create a bank, deposit cash
await realFetch("http://127.0.0.1:8000/api/v1/ledgers", { method: "POST", headers: { "content-type": "application/json", cookie }, body: JSON.stringify({ ledgerName: "SMOKE BANK", accountGroupId: 28 }) });
const accounts: any = await step("getContraAccounts", async () => { const a = await api.getContraAccounts(); must(a.some((x: any) => x.isBank) && a.some((x: any) => !x.isBank), "isBank"); return a; });
await step("getContraNumberingRule", async () => (await api.getContraNumberingRule(today)).nextInvoiceNo);
const bank = accounts.find((a: any) => a.isBank), cash = accounts.find((a: any) => !a.isBank);
const contra: any = await step("createContraVoucher", async () => { const v = await api.createContraVoucher({ voucherDate: today, direction: "deposit", headerLedgerId: bank.id, confirmNegativeBalance: false, lines: [{ ledgerId: cash.id, amount: "200.00000", exchangeRateId: 1 }] }); must(v.direction === "deposit" && v.lines[0].ledgerName, "contra"); return v.contraMasterId; });
await step("updateContraVoucher to withdrawal", async () => (await api.updateContraVoucher(contra, { voucherDate: today, direction: "withdrawal", headerLedgerId: bank.id, confirmNegativeBalance: false, lines: [{ ledgerId: cash.id, amount: "50.00000", exchangeRateId: 1 }] })).direction);
await step("getContraVouchersPage direction filter", async () => { const p = await api.getContraVouchersPage(0, 25, { direction: "withdrawal" }); must(p.total === 1 && p.items[0].offsetAccountNames.length === 1, "contra reg"); return p.total; });

// PDC payable + clearance
await step("getPDCLookups control/banks/party", async () => { const c = await api.getPDCLookups("payable", "control-accounts"); const b = await api.getPDCLookups("payable", "banks"); const p = await api.getPDCLookups("payable", "party-ledgers", "smoke"); must(c[0].name === "PDC Payable" && b.length && p.length, "pdc lookups"); return [c[0].name, b.length, p.length]; });
await step("getPDCNumberingRule", async () => (await api.getPDCNumberingRule("payable", today)).nextVoucherNo);
const prefs: any = await api.getPDCOpenReferences("payable", sup.ledgerId);
const pdc: any = await step("createPDCVoucher (partial allocation)", async () => { const v = await api.createPDCVoucher("payable", { voucherDate: today, controlLedgerId: 6, partyLedgerId: sup.ledgerId, bankLedgerId: bank.id, amount: "400.00000", chequeNo: "SMK-1", chequeDate: today, allocations: [{ ledgerId: sup.ledgerId, sourceVoucherTypeId: prefs[0].sourceVoucherTypeId, sourceVoucherNo: prefs[0].sourceVoucherNo, amount: "100.00000" }] }); must(v.status === "Pending" && v.bankLedgerName === "SMOKE BANK" && v.allocations.length === 1, "pdc"); return v.id; });
await step("getPDCVouchersPage", async () => { const p = await api.getPDCVouchersPage("payable", 0, 25, { status: "Pending" }); must(p.items.length === 1, "pdc reg"); return p.items[0].status; });
await step("getPendingPDCInstruments", async () => (await api.getPendingPDCInstruments("payable")).length);
const clr: any = await step("createPDCClearance", async () => { const c = await api.createPDCClearance("payable", pdc, { clearanceDate: today, status: "Cleared" }); must(c.status === "Cleared" && c.chequeNo === "SMK-1", "clearance"); return c.id; });
await step("getPDCClearancesPage", async () => { const p = await api.getPDCClearancesPage(0, 25, { sourceType: "payable" }); must(p.items[0].bankLedgerName === "SMOKE BANK", "clr reg"); return p.total; });
await step("updatePDCClearance to Bounced", async () => (await api.updatePDCClearance(clr, { clearanceDate: today, status: "Bounced" })).status);
await step("deletePDCClearance", () => api.deletePDCClearance(clr));
await step("PDC back to pending", async () => (await api.getPDCVoucher("payable", pdc)).status);

// error shape
await step("errors surface backend message", async () => {
  try { await api.createPaymentVoucher({ voucherTypeId: types[0].id, voucherDate: "1999-01-01", payingLedgerId: paying[0].id, lines: [{ ledgerId: sup.ledgerId, amount: "1", exchangeRateId: 1, allocations: [] }] }); }
  catch (e: any) { must(/financial year/.test(e.message), e.message); return e.message; }
  throw new Error("expected an error");
});
await step("logout", () => api.logout());
await step("session ended", async () => { try { await api.getCurrentUser(); } catch (e: any) { must(e.status === 401, "401"); return e.status; } throw new Error("still signed in"); });
console.log(failures ? `\n${failures} FAILED` : "\nALL PASSED");
process.exit(failures ? 1 : 0);
