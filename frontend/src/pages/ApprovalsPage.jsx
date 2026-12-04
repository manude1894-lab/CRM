import React, { useEffect, useState } from "react";
import { amendmentApi, workflowApi } from "../api/endpoints";
import ClientDocumentsFolder from "../components/accounts/ClientDocumentsFolder";
import { Modal, Spinner, ErrorBanner, PageHeader } from "../components/ui";
import { Pager, SortTh, useListView } from "../components/listing";
import { useMasters } from "../hooks/useMasters";
import { formatTimestamp } from "../utils/auditFormat";
import { toast } from "../store/toast";
import { useAuthStore } from "../store/auth";
import { ChangeList, DecisionButtons, REQUEST_TYPE_LABEL } from "../components/compliance/ComplianceParts";

// Triam UAT 05-11-2026: pending work is split by level. Each tab reads one status from the server; the two
// pending tabs then keep the requests at their level.
const LEVEL_TABS = { "Awaiting Compliance Approval": "Compliance", "Awaiting Final Approval": "Approver" };
const CLOSED_TABS = ["Approved", "Rejected", "Withdrawn"];
const levelOf = (r) => (r.request_type === "client_profile" ? r.stage || "Compliance" : "Compliance");
const TYPES = [["", "All"], ["client_profile", "New Clients"], ["client_amendment", "Client Amendments"]];
const TYPE_STYLE = { client_profile: "bg-blue-50 text-blue-700", client_amendment: "bg-amber-50 text-amber-800" };

/**
 * The Compliance review desk: new clients (Compliance, then the Approver — BRD §7–§10) and client
 * amendments (Compliance only — BRD §11). A checker can never approve their own submission.
 */
export default function ApprovalsPage({ onNavigate }) {
  const seesCompliance = useAuthStore((s) => s.can("client.approve") || s.isReadOnly());
  const TABS = [...Object.keys(LEVEL_TABS).filter((t) => seesCompliance || LEVEL_TABS[t] === "Approver"), ...CLOSED_TABS];
  const [tab, setTab] = useState(TABS[0]);
  const level = LEVEL_TABS[tab];
  const [type, setType] = useState("");
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [review, setReview] = useState(null); // the row being reviewed in a modal
  const reasons = useMasters("rejection_reason", []);
  const readOnly = useAuthStore((s) => s.isReadOnly());

  const load = async () => {
    setLoading(true); setError(null);
    try {
      const found = await workflowApi.inbox(level ? "Pending" : tab, type);
      setRows(level ? found.filter((r) => levelOf(r) === level) : found);
    }
    catch (e) { setError(e.response?.data?.detail || "Failed to load the Compliance inbox"); }
    finally { setLoading(false); }
  };
  useEffect(() => { load(); }, [tab, type]);

  // Triam 22-11-2026: sortable columns and a page size.
  const view = useListView(rows, { key: "approvals", defaultSort: { by: "submitted", dir: "desc" }, resetOn: [tab, type],
    valueOf: (r, by) => ({ type: REQUEST_TYPE_LABEL[r.request_type] || r.request_type, client: r.company_name, maker: r.maker_name,
      submitted: r.submitted_at, decided: r.decided_at, waiting: (r.pending_with || []).join(", ") }[by]) });

  const open = (r) => {
    // New client profiles are reviewed on the client screen itself, next to the information.
    if (r.request_type === "client_profile") onNavigate?.({ page: "accounts", accountId: r.account_id, openForm: true });
    else setReview(r);
  };

  return (
    <div className="space-y-4">
      <PageHeader title="Compliance Approval"
        subtitle={level ? `${rows.length} waiting for a decision` : undefined} />
      <div className="flex gap-1 border-b border-gray-200">
        {TABS.map((t) => (
          <button key={t} onClick={() => setTab(t)}
            className={`px-4 py-2 text-sm -mb-px border-b-2 ${tab === t ? "border-brand-500 text-brand-700 font-medium" : "border-transparent text-gray-500 hover:text-gray-700"}`}>
            {t}
          </button>
        ))}
      </div>
      <div className="flex flex-wrap gap-1.5">
        {TYPES.map(([code, label]) => (
          <button key={code || "all"} onClick={() => setType(code)}
            className={`px-3 py-1 text-xs rounded-full border ${type === code ? "border-brand-500 bg-brand-50 text-brand-700 font-medium" : "border-gray-200 text-gray-500 hover:bg-gray-50"}`}>
            {label}
          </button>
        ))}
      </div>
      {loading ? <Spinner /> : error ? <ErrorBanner message={error} onRetry={load} /> : (
        <div className="bg-white rounded-xl border border-gray-100 shadow-sm overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-gray-100 bg-gray-50 text-xs text-gray-500">
                <SortTh label="Type" by="type" sort={view.sort} onSort={view.setSort} />
                <SortTh label="Client" by="client" sort={view.sort} onSort={view.setSort} />
                <SortTh label="Submitted by" by="maker" sort={view.sort} onSort={view.setSort} />
                <SortTh label="Submitted" by="submitted" sort={view.sort} onSort={view.setSort} firstDir="desc" />
                {level && <SortTh label="Pending with" by="waiting" sort={view.sort} onSort={view.setSort} />}
                {!level && <SortTh label="Decision" by="decided" sort={view.sort} onSort={view.setSort} firstDir="desc" />}
                <th className="py-2.5 px-4" />
              </tr>
            </thead>
            <tbody>
              {view.rows.map((r) => (
                <tr key={r.id} className="border-b border-gray-50 align-top">
                  <td className="py-2.5 px-4">
                    <span className={`text-[11px] font-semibold px-2 py-0.5 rounded ${TYPE_STYLE[r.request_type] || "bg-gray-100 text-gray-600"}`}>
                      {REQUEST_TYPE_LABEL[r.request_type] || r.request_type}
                    </span>
                    {r.changes?.count > 0 && <div className="text-[11px] text-gray-500 mt-1">{r.changes.count} change{r.changes.count === 1 ? "" : "s"}</div>}
                    {r.request_type === "client_profile" && r.status === "Pending" && (
                      <div className="text-[11px] text-amber-700 mt-1">{r.stage === "Approver" ? "With the Approver" : "With Compliance"}</div>
                    )}
                  </td>
                  <td className="py-2.5 px-4">
                    <div className="font-medium text-gray-800">{r.company_name}</div>
                    <div className="text-xs text-gray-500">
                      <span className="font-mono">{r.client_id || r.temp_id || "—"}</span>
                      {r.account_type && <> · {r.account_type}</>}
                    </div>
                    {r.maker_comment && <div className="text-xs text-gray-500 mt-0.5">“{r.maker_comment}”</div>}
                  </td>
                  <td className="py-2.5 px-4 text-xs text-gray-600">{r.maker_name || "—"}</td>
                  <td className="py-2.5 px-4 text-xs text-gray-600">{formatTimestamp(r.submitted_at)}</td>
                  {level && (
                    <td className="py-2.5 px-4 text-xs text-gray-700">
                      {(r.pending_with || []).length ? r.pending_with.join(", ") : <span className="text-gray-400">No one can approve it yet</span>}
                    </td>
                  )}
                  {!level && (
                    <td className="py-2.5 px-4 text-xs text-gray-600">
                      {r.checker_name || "—"} · {formatTimestamp(r.decided_at)}
                      {r.reason_code && <div className="text-red-600">{reasons.labelOf(r.reason_code)}. {r.reason_text}</div>}
                    </td>
                  )}
                  <td className="py-2.5 px-4 text-right">
                    <button onClick={() => open(r)} className="px-3 py-1.5 text-xs text-white rounded-lg bg-brand-600 hover:bg-brand-700">
                      {level && !readOnly ? "Review" : "Open"}
                    </button>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr><td colSpan={7} className="py-10 text-center text-sm text-gray-500">{level ? "Nothing waiting at this level." : `No ${tab.toLowerCase()} requests.`}</td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      {!loading && !error && <Pager {...view.pager} label="Requests" />}
      {review && (
        <ReviewModal row={review} onNavigate={onNavigate} onClose={() => setReview(null)} onDecided={() => { setReview(null); load(); }} />
      )}
    </div>
  );
}

/** Review of a client amendment: the old and new values, with the decision buttons. */
function ReviewModal({ row, onClose, onDecided, onNavigate }) {
  const [state, setState] = useState(null);
  const [busy, setBusy] = useState(false);
  const readOnly = useAuthStore((s) => s.isReadOnly());

  useEffect(() => {
    amendmentApi.get(row.account_id).then(setState).catch(() => setState({ actions: [] }));
  }, [row.id]);

  // The pending request is the one being reviewed; past requests in the inbox are read-only.
  const isCurrent = row.status === "Pending" && state?.request?.id === row.id;
  const actions = isCurrent ? (state?.actions || []).filter((a) => ["approve", "reject"].includes(a)) : [];
  const diff = row.changes || (isCurrent ? state?.diff : null);

  const act = async (action, body) => {
    setBusy(true);
    try {
      await amendmentApi.act(row.account_id, action, body);
      toast.success({ approve: "Approved", reject: "Rejected and returned to the maker", withdraw: "Withdrawn" }[action] || "Done");
      onDecided();
      return true;
    } catch (e) {
      toast.error(e.response?.data?.detail || "Action failed");
      return false;
    } finally { setBusy(false); }
  };

  const goto = () => {
    onClose();
    onNavigate?.({ page: "accounts", accountId: row.account_id, openForm: true });
  };

  return (
    <Modal title={`${REQUEST_TYPE_LABEL[row.request_type]}: ${row.company_name}`} onClose={onClose}>
      <div className="space-y-3">
        <div className="text-xs text-gray-500">
          Submitted by <strong className="text-gray-700">{row.maker_name || "—"}</strong> {formatTimestamp(row.submitted_at)}
          {row.maker_comment && <div className="mt-0.5">Maker's note: “{row.maker_comment}”</div>}
        </div>
        {!state ? <Spinner /> : (
          <>
            {diff && <ChangeList diff={diff} />}
            {isCurrent && (state.documents || []).length > 0 && (
              <div>
                <div className="text-xs font-semibold text-gray-700 mb-1.5">Supporting documents</div>
                <ClientDocumentsFolder accountId={row.account_id} amendmentId={row.id} viewOnly />
              </div>
            )}
            {row.status !== "Pending" && (
              <p className="text-xs text-gray-500">{row.status} by {row.checker_name || "—"} {formatTimestamp(row.decided_at)}{row.reason_text ? ` — ${row.reason_text}` : ""}</p>
            )}
          </>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-gray-100">
          <button onClick={goto} className="text-xs text-brand-600 hover:underline">Open the full client</button>
          {actions.length > 0 && <DecisionButtons actions={actions} busy={busy} onAction={act} />}
          {isCurrent && actions.length === 0 && !readOnly && (
            <span className="text-[11px] text-gray-600">
              {state?.blocked_reason ? `${state.blocked_reason}.` : "Only Compliance (CO / MLRO) approves an amendment."}
              {(state?.pending_with || []).length > 0 && <> Pending with: <strong>{state.pending_with.join(", ")}</strong>.</>}
            </span>
          )}
        </div>
      </div>
    </Modal>
  );
}
