"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const paths: Record<string, string> = {
  dashboard: "M3 10 12 3l9 7v10H3z M9 20v-7h6v7",
  customers: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM5 21v-2a7 7 0 0 1 14 0v2z",
  vehicles: "M5 17H3v-5l2-6h14l2 6v5h-2 M5 17v2m14-2v2M3 12h18M7 15h.01M17 15h.01",
  tariffs: "M3 4h9l9 9-8 8-10-10z M7 8h.01",
  document: "M6 3h12v18H6z M9 8h6M9 12h6M9 16h6",
  finance: "M4 7h16v13H4z M4 7l3-3h11v3M16 13h4",
  logout: "M10 17l5-5-5-5 M15 12H3 M12 3h8v18h-8",
  settings: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M19 5l-1.5 1.5m-11 11L5 19",
};
function Icon({ name }: { name: string }) { return <svg aria-hidden="true" className="ft-side-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>; }

const operations = [
  { href: "/customers", label: "Customers", icon: "customers" },
  { href: "/vehicles", label: "Vehicles", icon: "vehicles" },
  { href: "/tariffs", label: "Tariffs", icon: "tariffs" },
  { href: "/contracts", label: "Contracts", icon: "document" },
  { href: "/rental-invoices", label: "Rental Invoices", icon: "document" },
];
const finance = [
  { href: "/contra-vouchers", label: "Contra Vouchers" },
  { href: "/payment-vouchers", label: "Payment Vouchers" },
  { href: "/receipt-vouchers", label: "Receipt Vouchers" },
  { href: "/pdc-payables", label: "PDC Payables" },
  { href: "/pdc-receivables", label: "PDC Receivables" },
  { href: "/pdc-clearances", label: "PDC Clearance" },
];
export function FleetSidebar({ user, onLogout }: { user?: { displayName: string; userName: string }; onLogout?: () => void }) {
  const pathname = usePathname();
  const link = (page: { href: string; label: string; icon: string }) => <Link title={page.label} className={`ft-nav-link ${pathname === page.href || (page.href === "/contracts" && pathname.startsWith("/contracts/")) ? "ft-nav-active" : ""}`} href={page.href} key={page.href}><Icon name={page.icon} /><span>{page.label}</span></Link>;
  return <aside className="ft-sidenav">
    <div className="ft-nav-top">
      <div className="ft-brand"><div className="ft-brand-mark"><Icon name="vehicles" /></div><div><div className="ft-brand-name">FleetTrack</div><div className="ft-brand-version">Enterprise Logistics ERP</div></div></div>
      <nav className="ft-nav" aria-label="Main navigation">
        <span className="ft-nav-section">Workspace</span>
        {link({ href: "/dashboard", label: "Dashboard", icon: "dashboard" })}
        <span className="ft-nav-section">Operations</span>
        {operations.map((page) => <div key={page.href}>{link(page)}{page.href === "/contracts" && pathname.startsWith("/contracts") && <div className="ft-contract-subnav"><Link href="/contracts">Add Contract</Link><Link href="/contracts/list">Contract View</Link></div>}</div>)}
        <span className="ft-nav-section">Finance</span>
        {finance.map((page) => link({ ...page, icon: "finance" }))}
      </nav>
    </div>
    <div className="ft-nav-bottom"><span className="ft-settings"><Icon name="settings" /><span>Settings</span></span>{user && <div className="ft-side-account"><span className="ft-side-avatar">{user.displayName.slice(0, 2).toUpperCase()}</span><span className="ft-side-account-name"><strong>{user.displayName}</strong><small>{user.userName}</small></span><button type="button" aria-label="Logout" title="Logout" onClick={onLogout}><Icon name="logout" /></button></div>}</div>
  </aside>;
}
