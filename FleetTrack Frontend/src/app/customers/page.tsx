"use client";

import { useEffect, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { createPortal } from "react-dom";
import { canDo, createCustomer, deleteCustomer, getCurrentUser, getCustomersPage, logout, searchCustomersPage, updateCustomer, type AuthenticatedUser, type CustomerPayload, type CustomerRecord } from "@/lib/api";
import { FleetSidebar } from "@/components/fleet-sidebar";

type Customer = {
  id: string; apiId?: number; raw?: CustomerRecord; name: string; arabicName: string; corporate: boolean; mobile: string;
  email: string; emirate: string; customerIdNo: string; expiry: string; creditLimit: string;
};

const demoCustomers: Customer[] = [
  { id: "CUST-DEMO-1041", name: "Demo Logistics LLC", arabicName: "[Demo] Logistics account", corporate: true, mobile: "+971 50 882 1904", email: "demo.logistics@example.test", emirate: "Dubai", customerIdNo: "DEMO-DXB-992014", expiry: "14 Dec 2026", creditLimit: "AED 100,000.00" },
  { id: "CUST-DEMO-1042", name: "Demo Distribution", arabicName: "[Demo] Corporate account", corporate: true, mobile: "+971 52 411 9002", email: "demo.distribution@example.test", emirate: "Dubai", customerIdNo: "DEMO-DXB-441029", expiry: "28 Jun 2027", creditLimit: "AED 250,000.00" },
  { id: "CUST-DEMO-1043", name: "Demo Individual A", arabicName: "[Demo] Individual account", corporate: false, mobile: "+971 50 119 4432", email: "demo.individual.a@example.test", emirate: "Abu Dhabi", customerIdNo: "DEMO-EID-001", expiry: "04 May 2027", creditLimit: "AED 15,000.00" },
  { id: "CUST-DEMO-1044", name: "Demo Travel Services", arabicName: "[Demo] Corporate account", corporate: true, mobile: "+971 55 304 1178", email: "demo.travel@example.test", emirate: "Sharjah", customerIdNo: "DEMO-SHJ-220817", expiry: "19 Feb 2028", creditLimit: "AED 75,000.00" },
  { id: "CUST-DEMO-1045", name: "Demo Individual B", arabicName: "[Demo] Individual account", corporate: false, mobile: "+971 56 720 4510", email: "demo.individual.b@example.test", emirate: "Dubai", customerIdNo: "DEMO-EID-002", expiry: "10 Aug 2027", creditLimit: "AED 10,000.00" },
  { id: "CUST-DEMO-1046", name: "Demo Construction Co.", arabicName: "[Demo] Corporate account", corporate: true, mobile: "+971 54 871 6609", email: "demo.construction@example.test", emirate: "Ajman", customerIdNo: "DEMO-AJM-094117", expiry: "23 Nov 2026", creditLimit: "AED 130,000.00" },
  { id: "CUST-DEMO-1047", name: "Demo Hospitality Group", arabicName: "[Demo] Corporate account", corporate: true, mobile: "+971 58 244 1730", email: "demo.hospitality@example.test", emirate: "Ras Al Khaimah", customerIdNo: "DEMO-RAK-774011", expiry: "08 Mar 2028", creditLimit: "AED 90,000.00" },
  { id: "CUST-DEMO-1048", name: "Demo Individual C", arabicName: "[Demo] Individual account", corporate: false, mobile: "+971 50 675 3921", email: "demo.individual.c@example.test", emirate: "Fujairah", customerIdNo: "DEMO-EID-003", expiry: "16 Sep 2027", creditLimit: "AED 12,000.00" },
  { id: "CUST-DEMO-1049", name: "Demo Events Management", arabicName: "[Demo] Corporate account", corporate: true, mobile: "+971 55 902 8634", email: "demo.events@example.test", emirate: "Dubai", customerIdNo: "DEMO-DXB-551068", expiry: "25 Jan 2028", creditLimit: "AED 65,000.00" },
  { id: "CUST-DEMO-1050", name: "Demo Individual D", arabicName: "[Demo] Individual account", corporate: false, mobile: "+971 52 376 1940", email: "demo.individual.d@example.test", emirate: "Umm Al Quwain", customerIdNo: "DEMO-EID-004", expiry: "30 Jul 2027", creditLimit: "AED 8,000.00" },
];

function customerFromApi(record: CustomerRecord): Customer {
  const expiry = record.CustomerIdExpiry ? new Date(record.CustomerIdExpiry).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" }) : "—";
  const credit = record.creditLimit === null || record.creditLimit === undefined ? "—" : `AED ${Number(record.creditLimit).toLocaleString("en-AE", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  return {
    id: record.ledgerId ? `LEDGER-${record.ledgerId}` : "LEDGER—",
    apiId: record.ledgerId,
    raw: record,
    name: record.ledgerName || "Unnamed customer",
    arabicName: record.ledgerNameInArabic || "—",
    corporate: Boolean(record.isCorporate),
    mobile: record.mobile || "—",
    email: record.email || "—",
    emirate: record.emirateId ? `Emirate #${record.emirateId}` : "—",
    customerIdNo: record.CustomerIdNo || "—",
    expiry,
    creditLimit: credit,
  };
}

const glyph: Record<string, string> = { dashboard: "⊞", group: "♙", directions_car: "◆", payments: "¤", description: "▤", expand_more: "⌄", storefront: "⌂", notifications: "●", logout: "⇥", add: "+", visibility: "◉", edit: "✎", delete: "×", close: "×", save: "✓", person_add: "⊕", settings: "⚙", sensors: "◌", menu_open: "≪", filter: "⌕" };
function Icon({ name }: { name: string }) { return <span aria-hidden className="cu-icon">{glyph[name] ?? "•"}</span>; }

export default function CustomersPage() {
  const router = useRouter();
  const [user, setUser] = useState<AuthenticatedUser | null>(null);
  const [checking, setChecking] = useState(true);
  const [nameQuery, setNameQuery] = useState("");
  const [mobileQuery, setMobileQuery] = useState("");
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [totalCustomers, setTotalCustomers] = useState(0);
  const [offset, setOffset] = useState(0);
  const pageSize = 50;
  const [order, setOrder] = useState<"asc" | "desc">("asc");
  const [loadingCustomers, setLoadingCustomers] = useState(true);
  const [customerError, setCustomerError] = useState<string | null>(null);
  const [drawer, setDrawer] = useState<"create" | "view" | "edit" | null>(null);
  const [selected, setSelected] = useState<Customer>(demoCustomers[0]);
  const [actionMenu, setActionMenu] = useState<{ customer: Customer; top: number; right: number } | null>(null);

  useEffect(() => {
    if (!actionMenu) return;
    const dismiss = (event: MouseEvent) => { if (!(event.target as Element).closest("[data-customer-actions]")) setActionMenu(null); };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") setActionMenu(null); };
    const scroll = () => setActionMenu(null);
    document.addEventListener("click", dismiss);
    document.addEventListener("keydown", escape);
    window.addEventListener("scroll", scroll, true);
    window.addEventListener("resize", scroll);
    return () => { document.removeEventListener("click", dismiss); document.removeEventListener("keydown", escape); window.removeEventListener("scroll", scroll, true); window.removeEventListener("resize", scroll); };
  }, [actionMenu]);

  useEffect(() => {
    async function load() {
      try {
        const activeUser = await getCurrentUser();
        setUser(activeUser);
        const page = await getCustomersPage(0, 50);
        setCustomers(page.items.map(customerFromApi));
        setTotalCustomers(page.total);
      } catch (error) {
        if (error instanceof Error && error.message.includes("session")) router.replace("/login");
        else setCustomerError(error instanceof Error ? error.message : "Customer records could not be loaded.");
      } finally {
        setChecking(false);
        setLoadingCustomers(false);
      }
    }
    void load();
  }, [router]);
  const visibleCustomers = useMemo(() => customers, [customers]);
  const totalPages = Math.max(1, Math.ceil(totalCustomers / pageSize));
  const currentPage = Math.floor(offset / pageSize) + 1;
  const firstVisiblePage = Math.max(1, Math.min(currentPage - 2, totalPages - 4));
  const pageNumbers = Array.from({ length: Math.min(5, totalPages) }, (_, index) => firstVisiblePage + index);
  async function signOut() { try { await logout(); } finally { router.replace("/login"); } }
  async function loadPage(nextOffset: number, search = Boolean(nameQuery.trim() || mobileQuery.trim()), limit = pageSize, direction = order) {
    setLoadingCustomers(true); setCustomerError(null);
    try {
      const page = search ? await searchCustomersPage(nextOffset, limit, nameQuery, mobileQuery, direction) : await getCustomersPage(nextOffset, limit, direction);
      setCustomers(page.items.map(customerFromApi)); setTotalCustomers(page.total); setOffset(page.offset); setOrder(direction);
    } catch (error) { setCustomerError(error instanceof Error ? error.message : "Customer records could not be completed."); }
    finally { setLoadingCustomers(false); }
  }
  async function runSearch() { await loadPage(0, true); }
  async function clearSearch() {
    setNameQuery(""); setMobileQuery(""); setLoadingCustomers(true); setCustomerError(null);
    try {
      const page = await getCustomersPage(0, pageSize, order);
      setCustomers(page.items.map(customerFromApi)); setTotalCustomers(page.total); setOffset(page.offset);
    } catch (error) { setCustomerError(error instanceof Error ? error.message : "Customer records could not be loaded."); }
    finally { setLoadingCustomers(false); }
  }
  function open(customer: Customer, mode: "view" | "edit") { setSelected(customer); setDrawer(mode); }
  const canDelete = canDo(user, "frmCustomer", "Delete");
  async function removeCustomer(customer: Customer) {
    setActionMenu(null);
    if (!customer.apiId) return;
    if (!window.confirm(`Delete customer ${customer.name}? This cannot be undone. Customers with invoices, receipts or contracts cannot be deleted.`)) return;
    setLoadingCustomers(true); setCustomerError(null);
    try {
      await deleteCustomer(customer.apiId);
      await loadPage(customers.length === 1 && offset > 0 ? Math.max(0, offset - pageSize) : offset);
    } catch (error) {
      setCustomerError(error instanceof Error ? error.message : "The customer could not be deleted.");
      setLoadingCustomers(false);
    }
  }
  if (checking) return <main className="ft-loading">Checking your FleetTrack session…</main>;
  if (!user) return null;

  return <div className="cu-app">
    <FleetSidebar user={user} onLogout={signOut} />
    <div className="cu-frame">
      <main className="cu-main cu-customers-main">
        <div className="cu-page-heading"><h1>Customers</h1></div>
        <form className="cu-toolbar" onSubmit={(event) => { event.preventDefault(); void runSearch(); }}>
          <label className="cu-search"><span aria-hidden="true">⌕</span><input aria-label="Search customers by name" onChange={(event) => setNameQuery(event.target.value)} placeholder="Search customers..." value={nameQuery} /></label>
          <input className="cu-mobile-search" aria-label="Search by mobile number" onChange={(event) => setMobileQuery(event.target.value)} placeholder="Mobile number" value={mobileQuery} />
          <button className="cu-search-submit" type="submit">Search</button>
          {(nameQuery || mobileQuery) && <button className="cu-clear" onClick={() => void clearSearch()} type="button">Clear</button>}

          <button className="cu-primary" onClick={() => setDrawer("create")} type="button"><Icon name="add" />Add Customer</button>
        </form>
        {customerError && <p className="cu-api-error" role="alert">{customerError}</p>}
        <section className="cu-table-card cu-customer-register"><div className="cu-table-wrap"><table><colgroup><col style={{width:96}} /><col /><col style={{width:154}} /><col style={{width:159}} /><col style={{width:179}} /><col style={{width:173}} /><col style={{width:153}} /><col style={{width:100}} /></colgroup><thead><tr><th aria-sort={order === "asc" ? "ascending" : "descending"}><button className="cu-sort-serial" type="button" disabled={loadingCustomers} onClick={() => void loadPage(0, Boolean(nameQuery.trim() || mobileQuery.trim()), pageSize, order === "asc" ? "desc" : "asc")}>Sl. No. <span aria-hidden="true">{order === "asc" ? "↑" : "↓"}</span><span className="cu-sr-only">, sorted {order === "asc" ? "ascending; select for descending" : "descending; select for ascending"}</span></button></th><th>Customer name</th><th>Nationality</th><th>Type</th><th>Mobile</th><th>Emirate</th><th>ID expiry</th><th className="cu-actions-heading"><span>Actions</span></th></tr></thead><tbody>{visibleCustomers.map((customer, index) => <tr key={customer.id}><td>{order === "asc" ? offset + index + 1 : totalCustomers - offset - index}</td><td><b>{customer.name}</b></td><td>{customer.raw?.Nationality || "—"}</td><td>{customer.corporate ? "Corporate" : "Individual"}</td><td>{customer.mobile}</td><td>{customer.emirate}</td><td>{customer.expiry}</td><td><button data-customer-actions className="cu-action-trigger" aria-label={`Actions for ${customer.name}`} aria-expanded={actionMenu?.customer.id === customer.id} aria-haspopup="menu" onClick={(event) => { const rect = event.currentTarget.getBoundingClientRect(); setActionMenu(actionMenu?.customer.id === customer.id ? null : { customer, top: Math.max(8, Math.min(rect.bottom + 4, window.innerHeight - 150)), right: Math.max(8, window.innerWidth - rect.right) }); }} type="button">•••</button></td></tr>)}</tbody></table>{!loadingCustomers && !visibleCustomers.length && <p className="cu-empty">No customers found.</p>}</div><footer className="cu-pagination"><div className="cu-page-controls"><span>{visibleCustomers.length ? offset + 1 : 0}–{visibleCustomers.length ? offset + visibleCustomers.length : 0} of {totalCustomers}</span><button aria-label="Previous page" disabled={offset === 0 || loadingCustomers} onClick={() => void loadPage(Math.max(0, offset - pageSize))} type="button">‹</button>{pageNumbers.map((page) => <button aria-current={page === currentPage ? "page" : undefined} className={page === currentPage ? "cu-page-active" : ""} disabled={loadingCustomers || page === currentPage} key={page} onClick={() => void loadPage((page - 1) * pageSize)} type="button">{page}</button>)}<button aria-label="Next page" disabled={offset + pageSize >= totalCustomers || loadingCustomers} onClick={() => void loadPage(offset + pageSize)} type="button">›</button></div></footer></section>
      </main>
    </div>
    {actionMenu && createPortal(<div data-customer-actions className="cu-action-menu" role="menu" style={{ top: actionMenu.top, right: actionMenu.right }}><button role="menuitem" onClick={() => { open(actionMenu.customer, "view"); setActionMenu(null); }} type="button"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg> View Customer</button><button role="menuitem" onClick={() => { open(actionMenu.customer, "edit"); setActionMenu(null); }} type="button"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="m4 20 4-.8L20 7.2 16.8 4 4.8 16Z M14.8 6l3.2 3.2"/></svg> Edit Customer</button><button className="cu-action-delete" role="menuitem" disabled={!canDelete} title={canDelete ? "Delete this customer" : "Your role does not have the Delete privilege for customers"} onClick={() => void removeCustomer(actionMenu.customer)} type="button"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M4 7h16M9 7V4h6v3M7 7l1 13h8l1-13M10 11v5M14 11v5"/></svg> Delete Customer</button></div>, document.body)}
    {drawer && <CustomerDrawer customer={selected} mode={drawer} onClose={() => setDrawer(null)} onEdit={() => setDrawer("edit")} onSaved={() => { setDrawer(null); void loadPage(offset); }} />}
  </div>;
}

function CustomerDrawer({ customer, mode, onClose, onEdit, onSaved }: { customer: Customer; mode: "create" | "view" | "edit"; onClose: () => void; onEdit: () => void; onSaved: () => void }) {
  const editable = mode !== "view";
  const title = mode === "create" ? "Add Customer" : mode === "edit" ? "Edit Customer" : "Customer Details";
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function submit(form: HTMLFormElement) {
    const values = new FormData(form);
    const optionalText = (name: string) => String(values.get(name) || "").trim() || null;
    const optionalNumber = (name: string) => {
      const value = optionalText(name);
      return value === null ? null : Number(value);
    };
    const ledgerName = String(values.get("ledgerName") || "").trim();
    const mobile = String(values.get("mobile") || "").trim();
    const emirateId = Number(values.get("emirateId"));
    const email = optionalText("email");
    if (!ledgerName) { setError("Customer Name is required."); return; }
    if (mobile.length < 10) { setError("Mobile Number must contain at least 10 characters."); return; }
    if (!Number.isInteger(emirateId) || emirateId < 1 || emirateId > 7) { setError("Please choose a valid Emirate."); return; }
    if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) { setError("Enter a valid email address, for example name@company.ae."); return; }
    const payload: CustomerPayload = {
      ledgerName,
      ledgerNameInArabic: optionalText("ledgerNameInArabic"),
      openingBalance: optionalNumber("openingBalance"),
      crOrDr: optionalText("crOrDr"),
      emirateId,
      mailingName: optionalText("mailingName"),
      bankAccountNumber: optionalText("bankAccountNumber"),
      branchName: optionalText("branchName"),
      branchCode: optionalText("branchCode"),
      phone: optionalText("phone"),
      mobile,
      email,
      address: optionalText("address"),
      creditPeriod: optionalNumber("creditPeriod"),
      creditLimit: optionalNumber("creditLimit"),
      billByBill: values.get("billByBill") === "on",
      tin: optionalText("tin"),
      narration: optionalText("narration"),
      Nationality: optionalText("Nationality"),
      CustomerIdNo: optionalText("CustomerIdNo"),
      CustomerIdExpiry: optionalText("CustomerIdExpiry"),
      routeId: optionalNumber("routeId"),
      areaId: optionalNumber("areaId"),
      isCorporate: values.get("isCorporate") === "true",
    };
    setSaving(true); setError(null);
    try {
      if (mode === "create") await createCustomer(payload);
      else if (customer.apiId) await updateCustomer(customer.apiId, payload);
      else throw new Error("This customer record has no editable ledger ID.");
      onSaved();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "The customer could not be saved."); }
    finally { setSaving(false); }
  }
  return <div className="cu-drawer-backdrop" role="presentation"><aside aria-label={title} className="cu-drawer"><header><div><small>{mode === "create" ? "NEW CUSTOMER" : "CUSTOMER RECORD"}</small><h2>{title}</h2></div><button aria-label="Close drawer" onClick={onClose} type="button"><Icon name="close" /></button></header>
    <div className="cu-drawer-content">{error && <p className="cu-api-error">{error}</p>}{editable ? <CustomerForm customer={mode === "create" ? undefined : customer} onSubmit={submit} /> : <CustomerView customer={customer} />}</div>
    <footer>{mode === "view" ? <><button onClick={onClose} type="button">Close</button><button className="cu-primary" onClick={onEdit} type="button"><Icon name="edit" />Edit Customer</button></> : <><button onClick={onClose} type="button">Cancel</button><button className="cu-primary" disabled={saving} form="customer-form" type="submit"><Icon name={mode === "create" ? "person_add" : "save"} />{saving ? "Saving…" : mode === "create" ? "Save Customer" : "Update Customer"}</button></>}<p>{editable ? "Changes are sent to the FleetTrack customer API only when you save." : "Customer record loaded from the FleetTrack customer API."}</p></footer>
  </aside></div>;
}

function CustomerView({ customer }: { customer: Customer }) {
  const record = customer.raw;
  const value = (entry: unknown) => entry === null || entry === undefined || entry === "" ? "—" : String(entry);
  return <div className="cu-details"><DetailSection title="1. Basic"><Detail label="Customer Name" value={customer.name} /><Detail label="Arabic / secondary name" value={customer.arabicName} /><Detail label="Customer Type" value={customer.corporate ? "Corporate" : "Individual"} /><Detail label="Emirate" value={customer.emirate} /><Detail label="Mailing name" value={value(record?.mailingName)} /></DetailSection><DetailSection title="2. Contact"><Detail label="Mobile" value={customer.mobile} /><Detail label="Email" value={customer.email} /><Detail label="Phone" value={value(record?.phone)} /><Detail label="Address" value={value(record?.address)} /></DetailSection><DetailSection title="3. Identification"><Detail label="Customer ID number" value={customer.customerIdNo} /><Detail label="Customer ID expiry" value={customer.expiry} /><Detail label="Tax number / TRN" value={value(record?.tin)} /><Detail label="Nationality" value={value(record?.Nationality)} /></DetailSection><DetailSection title="4. Account"><Detail label="Opening balance" value={value(record?.openingBalance)} /><Detail label="Debit / credit" value={value(record?.crOrDr)} /><Detail label="Credit limit" value={customer.creditLimit} /><Detail label="Credit period" value={record?.creditPeriod === null || record?.creditPeriod === undefined ? "—" : `${record.creditPeriod} days`} /><Detail label="Bill-by-Bill" value={record?.billByBill ? "Enabled" : "Not enabled"} /><Detail label="Bank account" value={value(record?.bankAccountNumber)} /></DetailSection><DetailSection title="5. Organization & Notes"><Detail label="Branch" value={value(record?.branchName)} /><Detail label="Branch code" value={value(record?.branchCode)} /><Detail label="Route ID" value={value(record?.routeId)} /><Detail label="Area ID" value={value(record?.areaId)} /><Detail label="Narration" value={value(record?.narration)} /></DetailSection></div>;
}
function DetailSection({ title, children }: { title: string; children: React.ReactNode }) { return <section><h3>{title}</h3><div>{children}</div></section>; }
function Detail({ label, value }: { label: string; value: string }) { return <p><small>{label}</small><b>{value}</b></p>; }

function CustomerForm({ customer, onSubmit }: { customer?: Customer; onSubmit: (form: HTMLFormElement) => Promise<void> }) {
  const record = customer?.raw;
  const date = record?.CustomerIdExpiry?.slice(0, 10) || "";
  return <form className="cu-form" id="customer-form" onSubmit={(event) => { event.preventDefault(); void onSubmit(event.currentTarget); }}>
    <FormSection title="1. Basic"><Field label="Customer Name *" name="ledgerName" defaultValue={record?.ledgerName} required /><Field label="Arabic Name" name="ledgerNameInArabic" defaultValue={record?.ledgerNameInArabic || ""} /><Field label="Mailing Name" name="mailingName" defaultValue={record?.mailingName || ""} /><Choice defaultCorporate={record?.isCorporate} label="Customer Type" /></FormSection>
    <FormSection title="2. Contact"><Field label="Mobile Number *" name="mobile" defaultValue={record?.mobile || ""} required type="tel" /><Field label="Phone Number" name="phone" defaultValue={record?.phone || ""} /><Field label="Email" name="email" defaultValue={record?.email || ""} type="email" /><Field label="Address" name="address" defaultValue={record?.address || ""} area /></FormSection>
    <FormSection title="3. Identification"><Field label="Customer ID Number" name="CustomerIdNo" defaultValue={record?.CustomerIdNo || ""} /><Field label="Customer ID Expiry" name="CustomerIdExpiry" defaultValue={date} type="date" /><Field label="Tax Number (TRN)" name="tin" defaultValue={record?.tin || ""} /><Field label="Nationality (max 3 chars)" name="Nationality" defaultValue={record?.Nationality || ""} maxLength={3} /></FormSection>
    <FormSection title="4. Account"><Field label="Opening Balance" name="openingBalance" defaultValue={record?.openingBalance?.toString() || ""} type="number" /><SelectField label="Debit / Credit" name="crOrDr" value={record?.crOrDr || "Dr"} options={["Dr", "Cr"]} /><Field label="Credit Period (days)" name="creditPeriod" defaultValue={record?.creditPeriod?.toString() || ""} type="number" /><Field label="Credit Limit" name="creditLimit" defaultValue={record?.creditLimit?.toString() || ""} type="number" /><Check defaultChecked={record?.billByBill || false} label="Bill-by-Bill Settlement" /><Field label="Bank Account Number" name="bankAccountNumber" defaultValue={record?.bankAccountNumber || ""} /></FormSection>
    <FormSection title="5. Organization"><SelectField label="Emirate *" name="emirateId" value={String(record?.emirateId || 1)} options={["1", "2", "3", "4", "5", "6", "7"]} /><Field label="Branch Name" name="branchName" defaultValue={record?.branchName || ""} /><Field label="Branch Code" name="branchCode" defaultValue={record?.branchCode || ""} /><Field label="Route ID" name="routeId" defaultValue={record?.routeId?.toString() || ""} type="number" /><Field label="Area ID" name="areaId" defaultValue={record?.areaId?.toString() || ""} type="number" /></FormSection>
    <FormSection title="6. Notes"><Field label="Narration" name="narration" defaultValue={record?.narration || ""} area /></FormSection>
  </form>;
}
function FormSection({ title, children }: { title: string; children: React.ReactNode }) { return <section><h3>{title}</h3><div className="cu-form-grid">{children}</div></section>; }
function Field({ label, name, defaultValue, required, type = "text", area = false, maxLength }: { label: string; name: string; defaultValue?: string; required?: boolean; type?: string; area?: boolean; maxLength?: number }) { return <label className={area ? "cu-form-full" : ""}>{label}{area ? <textarea defaultValue={defaultValue} name={name} /> : <input defaultValue={defaultValue} maxLength={maxLength} name={name} required={required} type={type} />}</label>; }
function SelectField({ label, name, options, value }: { label: string; name: string; options: string[]; value: string }) { return <label>{label}<select defaultValue={value} name={name}>{options.map((option) => <option key={option} value={option}>{name === "emirateId" ? `${option} — UAE Emirate` : option}</option>)}</select></label>; }
function Choice({ label, defaultCorporate }: { label: string; defaultCorporate?: boolean | null }) { return <fieldset><legend>{label}</legend><label><input defaultChecked={defaultCorporate !== false} name="isCorporate" type="radio" value="true" />Corporate</label><label><input defaultChecked={defaultCorporate === false} name="isCorporate" type="radio" value="false" />Individual</label></fieldset>; }
function Check({ label, defaultChecked }: { label: string; defaultChecked: boolean }) { return <label className="cu-check"><input defaultChecked={defaultChecked} name="billByBill" type="checkbox" />{label}</label>; }
