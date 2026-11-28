import { formatTimestamp } from "../utils/auditFormat";
import React, { useEffect, useState } from "react";
import { dashboardApi } from "../api/endpoints";
import { Icon, Spinner, ErrorBanner } from "../components/ui";
import { fmtDate, personLabel } from "../utils/constants";
import { useAuthStore } from "../store/auth";
import { dashboardTiles } from "../utils/dashboardTiles";

const DUE_SOON_DAYS = 60;
const REFRESH_MS = 5 * 60 * 1000;

const SERVICED = ["Approved", "Active", "Inactive", "Marked for Exit"];
// Statuses listed under Client Data Maintenance (existing clients); the rest are in New Client Onboarding.
const EXISTING_STATUSES = [...SERVICED, "Exited"];


// "Kalyan Rao" → "Kalyan"; a name starting with initials ("S T Krishna") is used in full.
const firstName = (name) => { const first = name.trim().split(/\s+/)[0]; return first.length > 2 ? first : name.trim(); };

const greeting = () => {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
};

// Icon chip tones for the KPI tiles (decoration only; the number and label carry the meaning).
const TONES = {
  navy: "bg-brand-50 text-brand-600",
  gold: "bg-amber-50 text-amber-700",
  green: "bg-emerald-50 text-emerald-700",
  slate: "bg-slate-100 text-slate-600",
};

function StatCard({ label, value, hint, attention, icon, tone = "navy", onClick }) {
  const hot = attention && value > 0;
  return (
    <button onClick={onClick}
      className="text-left bg-white rounded-2xl border border-[#ECEAE4] shadow-[0_1px_3px_rgba(60,50,20,0.05)] px-4 py-4 hover:border-brand-200 hover:shadow-md transition-all group">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-xs font-medium text-gray-500 leading-snug line-clamp-2">{label}</div>
          <div className="text-[28px] leading-8 font-semibold text-gray-900 mt-1.5">{value}</div>
        </div>
        <span className={`w-9 h-9 rounded-lg flex items-center justify-center flex-shrink-0 ${TONES[tone]}`}>
          <Icon name={icon} size={18} />
        </span>
      </div>
      <div className={`text-[11px] mt-1.5 ${hot ? "text-amber-700 font-medium" : "text-gray-500 group-hover:text-brand-600"}`}>
        {hot ? hint : value > 0 ? "View →" : "All clear"}
      </div>
    </button>
  );
}

function Panel({ title, right, children }) {
  return (
    <section className="bg-white rounded-2xl border border-[#ECEAE4] shadow-[0_1px_3px_rgba(60,50,20,0.05)]">
      <header className="flex items-center justify-between px-4 py-3 border-b border-gray-100">
        <h3 className="text-sm font-semibold text-gray-800">{title}</h3>
        {right}
      </header>
      {children}
    </section>
  );
}

/** Triam UAT 06-11-2026: pending approvals in two tabs, one per level. */
function PendingApprovals({ rows, onOpen }) {
  const [level, setLevel] = useState("Compliance");
  const LEVELS = [["Compliance", "Awaiting Compliance Approval"], ["Approver", "Awaiting Final Approval"]];
  const shown = rows.filter((r) => r.level === level);
  return (
    <section className="bg-white rounded-2xl border border-[#ECEAE4] shadow-[0_1px_3px_rgba(60,50,20,0.05)]">
      <div className="flex flex-wrap gap-1 px-3 pt-2 border-b border-gray-100" role="tablist">
        {LEVELS.map(([key, label]) => (
          <button key={key} role="tab" aria-selected={level === key} onClick={() => setLevel(key)}
            className={`px-3 py-2 text-sm -mb-px border-b-2 ${level === key ? "border-brand-500 text-brand-700 font-semibold" : "border-transparent text-gray-500 hover:text-gray-700"}`}>
            {label} <span className="ml-1 text-xs tabular-nums">{rows.filter((r) => r.level === key).length}</span>
          </button>
        ))}
      </div>
      {shown.length === 0 ? <EmptyState text="Nothing waiting at this level." /> : (
        <ul className="divide-y divide-gray-50">
          {shown.map((r) => (
            <li key={`${r.request_type}-${r.account_id}`}>
              <button onClick={() => onOpen(r.account_id)} className="w-full flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-left hover:bg-gray-50">
                <span className="min-w-0">
                  <span className="block text-sm font-medium text-gray-800 truncate">{r.company_name}</span>
                  <span className="block text-xs text-gray-500">{r.request_type === "client_profile" ? "New client" : "Client amendment"}{r.submitted_by ? ` · submitted by ${r.submitted_by}` : ""}</span>
                </span>
                <span className="text-xs text-gray-500 whitespace-nowrap">{fmtDate(r.submitted_at)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function EmptyState({ text }) {
  return (
    <div className="flex items-center gap-2 px-4 py-6 text-sm text-gray-500">
      <span className="w-6 h-6 rounded-full bg-emerald-50 text-emerald-500 flex items-center justify-center"><Icon name="check" size={14} /></span>
      {text}
    </div>
  );
}

// The lifecycle's statuses grouped into phases (BRD §9; onboarding statuses of Triam UAT 18-11-2026).
const PHASES = [
  ["Onboarding", ["New", "WIP", "Pending with Client", "Pending with Regn Authority", "On Hold", "Rejected"]],
  ["Approval", ["Awaiting Approval"]],
  ["Serviced", ["Approved", "Active", "Inactive", "Marked for Exit"]],
  ["Closed", ["Exited", "Dropped"]],
];
const PLOT_H = 120; // px of column height for the largest stage

/** BRD §9 — the client pipeline: one column per status, grouped by phase, each opening its own list.
 * Single series (clients per status), so one hue and no legend; the count rides each column's cap. */
function Pipeline({ statuses, onOpen }) {
  const count = Object.fromEntries(statuses.map((s) => [s.status, s.count]));
  const known = new Set(PHASES.flatMap(([, list]) => list));
  const phases = [...PHASES, ["Other", statuses.map((s) => s.status).filter((s) => !known.has(s))]]
    .map(([name, list]) => [name, list.filter((s) => s in count)]).filter(([, list]) => list.length);
  const max = Math.max(1, ...statuses.map((s) => s.count));
  return (
    <div className="overflow-x-auto">
      <div className="flex min-w-[760px] gap-3">
        {phases.map(([phase, list]) => (
          <div key={phase} className="flex flex-col" style={{ flex: list.length }}>
            <div className="flex items-end border-b border-gray-200" style={{ height: PLOT_H + 22 }}>
              {list.map((status) => {
                const n = count[status];
                return (
                  <button key={status} onClick={() => onOpen(status)} title={`${status}: ${n} client${n === 1 ? "" : "s"} · open the list`}
                    aria-label={`${status}: ${n}`} className="group flex-1 h-full flex flex-col items-center justify-end px-1 rounded-t-md hover:bg-brand-50/60">
                    <span className={`text-xs font-semibold mb-1 ${n ? "text-gray-800" : "text-gray-300"}`}>{n}</span>
                    {n > 0 && (
                      <span className="w-full max-w-[24px] rounded-t-[4px] bg-brand-600 group-hover:bg-brand-500 transition-colors"
                        style={{ height: Math.max(4, (n / max) * PLOT_H) }} />
                    )}
                  </button>
                );
              })}
            </div>
            <div className="flex">
              {list.map((status) => (
                <span key={status} className="flex-1 px-0.5 pt-1.5 text-[10.5px] leading-tight text-center text-gray-500">{status}</span>
              ))}
            </div>
            <div className="mt-2 pt-1.5 border-t border-gray-100 text-[10px] font-semibold uppercase tracking-[0.12em] text-gray-500 text-center">{phase}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function Dashboard({ onNavigate = () => {} } = {}) {
  const user = useAuthStore((s) => s.user);
  const coordinator = useAuthStore((s) => s.isProspectCoordinator());
  const isAdmin = useAuthStore((s) => s.isAdmin());
  const readOnly = useAuthStore((s) => s.isReadOnly());
  const can = useAuthStore((s) => s.can);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [updatedAt, setUpdatedAt] = useState(null);
  const [showAllDue, setShowAllDue] = useState(false);
  const [myWork, setMyWork] = useState([]);

  const load = async () => {
    try {
      setError(null);
      const [dash, work] = await Promise.all([dashboardApi.get(), dashboardApi.myWork().catch(() => [])]);
      setData(dash);
      setMyWork(work || []);
      setUpdatedAt(new Date());
    } catch (e) {
      setError(e.response?.data?.detail || "Failed to load dashboard");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    const t = setInterval(load, REFRESH_MS);
    return () => clearInterval(t);
  }, []);

  if (loading) return <Spinner />;
  if (error) return <ErrorBanner message={error} onRetry={load} />;
  if (!data) return null;

  const kpis = data.kpis;
  const goClient = (id) => onNavigate({ page: "accounts", accountId: id });

  // Due soon: dates on the clients Triam services, overdue first - computed by the server over every client the
  // user may see (review 22-11-2026), not from the first page of clients.
  const due = (data.due_soon || []).map((d) => ({ ...d, id: d.account_id, company: d.company_name }));
  const dueShown = showAllDue ? due : due.slice(0, 8);

  // Review 22-11-2026 (package 5): each desk sees the numbers it acts on. Someone holding several roles sees the
  // tiles of each; administrators and Inquiry & Reports see them all.
  const go = (page) => () => onNavigate({ page });
  const tiles = {
    approver: <StatCard label="Awaiting final approval" value={data.approvals_pending.approver} attention hint="Your decision" icon="shield" tone="gold" onClick={go("approvals")} />,
    compliance: <StatCard label="Awaiting Compliance" value={data.approvals_pending.compliance} attention hint="Review and decide" icon="shield" tone="gold" onClick={go("approvals")} />,
    toRaise: <StatCard label="Invoices to raise" value={kpis.invoices_to_raise} attention hint="Requested by RMs" icon="invoices" tone="gold" onClick={go("invoices")} />,
    overdue: <StatCard label="Overdue invoices" value={kpis.invoices_overdue} attention hint="Chase payment" icon="warn" tone="gold" onClick={go("invoices")} />,
    // Triam UAT 28-11-2026: one prospects tile, "Unassigned prospects" (was "Open prospects" and "Prospects to assign").
    unassigned: <StatCard label="Unassigned prospects" value={kpis.prospects_unassigned} attention hint={coordinator ? "Assign an RM" : "Available to take"} icon="kanban" tone="gold" onClick={go("prospects")} />,
    preparing: <StatCard label="Clients being prepared" value={kpis.clients_in_progress} icon="accounts" tone="navy" onClick={go("accounts")} />,
    awaiting: <StatCard label="Awaiting approval" value={kpis.clients_awaiting_approval} attention hint="With Compliance / Approver" icon="shield" tone="gold" onClick={go("approvals")} />,
    active: <StatCard label="Approved & active clients" value={kpis.clients_active} icon="check" tone="green" onClick={go("maintenance")} />,
    requests: <StatCard label="Open service requests" value={kpis.service_requests_open} icon="instructions" tone="slate" onClick={go("instructions")} />,
    unpaid: <StatCard label="Unpaid invoices" value={kpis.invoices_unpaid} attention hint="Follow up payment" icon="invoices" tone="gold" onClick={go("invoices")} />,
    aml: <StatCard label={`AML reviews due (${DUE_SOON_DAYS} days)`} value={kpis.aml_reviews_due} attention hint="Plan the reviews" icon="calendar" tone="slate" onClick={go("reports")} />,
  };
  const people = data.portfolio_by_rm || [];
  const tileKeys = dashboardTiles({ isAdmin, readOnly, coordinator, can, handlesClients: user?.handles_clients !== false });
  const maxClients = Math.max(1, ...people.map((p) => p.total));

  return (
    <div className="max-w-[1400px] mx-auto space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold text-gray-900 tracking-tight">{greeting()}{user?.name ? `, ${firstName(user.name)}` : ""}</h1>
          {user?.previous_login_at && <p className="text-xs text-gray-500 mt-0.5">Last login {formatTimestamp(user.previous_login_at)}</p>}
        </div>
        <button onClick={load} className="text-xs text-gray-500 hover:text-brand-600">
          Updated {updatedAt?.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · Refresh
        </button>
      </div>

      {/* BRD §2 — role-level dashboard: the work waiting for this user. */}
      {myWork.some((w) => w.count > 0) && (
        <Panel title="My work" right={<span className="text-xs text-gray-500">{user?.business_role_name || ""}</span>}>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2 p-3">
            {myWork.filter((w) => w.count > 0).map((w) => (
              <button key={w.key} onClick={() => onNavigate({ page: w.page })}
                className="group flex items-center gap-3 text-left rounded-lg border border-gray-100 bg-gray-50/40 hover:bg-white hover:border-brand-200 hover:shadow-sm px-3 py-2.5 transition-all">
                <span className="min-w-[40px] h-10 px-2 rounded-lg bg-brand-600 text-white text-lg font-semibold flex items-center justify-center">{w.count}</span>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium text-gray-800">{w.label}</span>
                  {w.hint && <span className="block text-[11px] text-gray-500">{w.hint}</span>}
                </span>
                <Icon name="chevronRight" size={16} className="text-gray-300 group-hover:text-brand-500 flex-shrink-0" />
              </button>
            ))}
          </div>
        </Panel>
      )}

      {/* BRD §2 — snapshot MI. */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {tileKeys.map((k) => <React.Fragment key={k}>{tiles[k]}</React.Fragment>)}
      </div>

      <Panel title="Client pipeline"
        right={<span className="text-xs text-gray-500">With Compliance {data.approvals_pending.compliance} · With the Approver {data.approvals_pending.approver}</span>}>
        <div className="px-4 pt-4 pb-3">
          {/* Each stage opens its own list, filtered to that status: onboarding stages in New Client
              Onboarding, existing-client stages in Client Data Maintenance. */}
          <Pipeline statuses={data.client_status_breakdown || []}
            onOpen={(status) => onNavigate({ page: EXISTING_STATUSES.includes(status) ? "maintenance" : "accounts", status, nonce: Date.now() })} />
        </div>
      </Panel>

      <PendingApprovals rows={data.pending_approvals || []} onOpen={goClient} />

      {/* Triam UAT 05-11-2026: rejected cases with who rejected them, when and why. */}
      {(data.rejected_clients || []).length > 0 && (
        <Panel title="Rejected clients" right={<span className="text-xs font-medium text-red-600">{data.rejected_clients.length}</span>}>
          <ul className="divide-y divide-gray-50">
            {data.rejected_clients.map((r) => (
              <li key={r.account_id}>
                <button onClick={() => goClient(r.account_id)} className="w-full text-left px-4 py-2.5 hover:bg-gray-50">
                  <span className="block text-sm font-medium text-gray-800">{r.company_name}</span>
                  <span className="block text-xs text-red-700">Rejected by {r.rejected_by || "—"} ({r.level === "Approver" ? "Approver" : "Compliance"}) · {fmtDate(r.rejected_at)}</span>
                  <span className="block text-xs text-gray-500 line-clamp-2">{r.reason_code ? `${r.reason_code}. ` : ""}{r.reason_text}</span>
                </button>
              </li>
            ))}
          </ul>
        </Panel>
      )}


      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <Panel title={`Due soon (next ${DUE_SOON_DAYS} days)`} right={due.length > 0 && <span className="text-xs font-medium text-gray-500">{due.length}</span>}>
          {due.length === 0 ? <EmptyState text={`Nothing due in the next ${DUE_SOON_DAYS} days.`} /> : (
            <>
              <ul className="divide-y divide-gray-50">
                {dueShown.map((d) => (
                  <li key={d.key}>
                    <button onClick={() => (d.kind === "next_action" ? onNavigate({ page: "activities" }) : goClient(d.id))} className="w-full flex items-center gap-3 px-4 py-2.5 hover:bg-gray-50 text-left">
                      <span className="flex-1 min-w-0">
                        <span className="block text-sm font-medium text-gray-800 truncate">{d.company}</span>
                        <span className="block text-xs text-gray-500">{d.what} · {fmtDate(d.date)}</span>
                      </span>
                      <span className={`text-xs font-medium whitespace-nowrap px-2 py-0.5 rounded-md tabular-nums
                        ${d.days < 0 ? "bg-red-50 text-red-600" : d.days <= 14 ? "bg-amber-50 text-amber-700" : "bg-gray-100 text-gray-600"}`}>
                        {d.days < 0 ? `${-d.days}d overdue` : d.days === 0 ? "Today" : `${d.days}d`}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
              {due.length > 8 && (
                <button onClick={() => setShowAllDue((v) => !v)} className="w-full text-xs text-brand-600 hover:underline py-2 border-t border-gray-100">
                  {showAllDue ? "Show fewer" : `Show all ${due.length}`}
                </button>
              )}
            </>
          )}
        </Panel>

        <Panel title="Portfolio by RM">
          {people.length === 0 ? <EmptyState text="No relationship managers with clients yet." /> : (
            <ul className="divide-y divide-gray-50">
              {people.map((r) => { const label = personLabel(r, people); return (
                <li key={r.user_id} className="flex items-center gap-3 px-4 py-2.5">
                  <span className="w-40 min-w-0 truncate text-sm font-medium text-gray-800" title={label}>{label}</span>
                  <span className="flex-1 hidden sm:block">
                    <span className="block h-1.5 rounded-full bg-gray-100 overflow-hidden">
                      <span className="block h-full rounded-full bg-brand-500" style={{ width: `${(r.total / maxClients) * 100}%` }} />
                    </span>
                  </span>
                  <span className="text-xs text-gray-500 whitespace-nowrap">
                    <span className="font-semibold text-gray-800">{r.total}</span> client{r.total === 1 ? "" : "s"} · {r.in_progress} onboarding · {r.active} active
                  </span>
                </li>
              ); })}
            </ul>
          )}
        </Panel>
      </div>
    </div>
  );
}
