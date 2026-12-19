// Checks role-based delete through the frontend's api.ts: admin can delete, a role without the
// Delete privilege sees canDo() = false and is refused by the backend. Dev SQLite database only.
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
const base = `${process.env.NEXT_PUBLIC_API_BASE_URL}/api/v1`;
let failures = 0;
async function step(name: string, fn: () => Promise<unknown>) {
  try { const out = await fn(); console.log(`PASS ${name}${out !== undefined ? ` -> ${JSON.stringify(out).slice(0, 120)}` : ""}`); }
  catch (e: any) { failures++; console.log(`FAIL ${name}: ${e?.message ?? e}`); }
}
const must = (cond: unknown, msg: string) => { if (!cond) throw new Error(msg); };
async function refused(fn: () => Promise<unknown>, text: string) {
  try { await fn(); } catch (e: any) { must(String(e.message).toLowerCase().includes(text), `wrong error: ${e.message}`); return e.message; }
  throw new Error("was not refused");
}
const raw = (path: string, body: unknown, method = "POST") =>
  fetch(`${base}${path}`, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(async (r) => {
    const json = r.status === 204 ? null : await r.json(); if (!r.ok) throw new Error(JSON.stringify(json)); return json; });

await api.login("admin", "admin");
const admin = await api.getCurrentUser();
await step("admin canDo delete", async () => { must(admin.isAdmin && api.canDo(admin, "frmCustomer", "Delete"), "admin cannot delete"); });
await step("admin deletes an unused customer", async () => {
  const c = await api.createCustomer({ ledgerName: "DELETE ME", mobile: "0501112222", emirateId: 1, isCorporate: false } as any);
  await api.deleteCustomer(c.ledgerId);
  return await refused(() => api.updateCustomer(c.ledgerId, { ledgerName: "X", mobile: "0501112222", emirateId: 1 } as any), "not found");
});
await step("admin deletes an unused tariff group", async () => {
  const g = await api.createTariffGroup("Delete Test Group");
  await api.deleteTariffGroup(g.TariffGroupId);
  return await refused(() => api.getTariffGroup(g.TariffGroupId), "not found");
});
await step("deleteVehicle reaches the backend", async () => refused(() => api.deleteVehicle(999999), "not found"));

let clerkCustomer = 0;
await step("set up a clerk role without Delete", async () => {
  const role = await raw("/roles", { role: "Clerk", narration: "" });
  await raw(`/roles/${role.roleId}/privileges`, { roleId: role.roleId, privileges: [
    { formName: "frmCustomer", action: "View" }, { formName: "frmCustomer", action: "Save" }] }, "PUT");
  await raw("/users", { userName: "clerk", password: "clerk-test-1", roleId: role.roleId, active: true });
  clerkCustomer = (await api.createCustomer({ ledgerName: "CLERK TEST", mobile: "0503334444", emirateId: 1, isCorporate: true } as any)).ledgerId;
});
await api.logout(); cookie = "";
await api.login("clerk", "clerk-test-1");
const clerk = await api.getCurrentUser();
await step("clerk: can view, cannot delete", async () => {
  must(!clerk.isAdmin, "clerk is admin"); must(api.canDo(clerk, "frmCustomer", "View"), "no view");
  must(!api.canDo(clerk, "frmCustomer", "Delete"), "delete shown"); must(!api.canDo(clerk, "frmVehicleMaster", "Delete"), "vehicle delete shown");
});
await step("clerk delete refused by backend", async () => refused(() => api.deleteCustomer(clerkCustomer), "privilege"));
console.log(failures ? `${failures} FAILED` : "all passed");
