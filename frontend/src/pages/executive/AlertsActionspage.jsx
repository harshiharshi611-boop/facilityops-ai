// AlertsActionsPage.jsx - Executive tab 3: all alerts, tickets, escalations and notifications (Milestone 4)
import React, { useState } from "react";
import { useOutletContext } from "react-router-dom";
import { exApi, inr } from "../../m4/m4api.js";
import { useApi } from "../../m3/m3hooks.js";
import { Async, DataTable, KpiCard, Panel, SeverityBadge, StatusBadge } from "../../m3/m3components.jsx";
import M4Page from "../../m4/M4Page.jsx";

export default function AlertsActionsPage() {
  const { facilityId } = useOutletContext();
  const [severity, setSeverity] = useState("");
  const [status, setStatus] = useState("");
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  const summary = useApi(() => exApi.alertsSummary(facilityId), [facilityId, reload]);
  const alerts = useApi(() => exApi.alerts(facilityId, severity, status), [facilityId, severity, status, reload]);
  const tickets = useApi(() => exApi.tickets(facilityId), [facilityId, reload]);
  const esc = useApi(() => exApi.escalations(facilityId), [facilityId, reload]);
  const ops = useApi(() => exApi.operations(), [reload]);

  const act = async (id, action) => {
    setBusy(id); setError(null);
    try { await exApi.act(id, action); setReload((n) => n + 1); }
    catch (e) { setError(e.message); }
    finally { setBusy(null); }
  };

  return (
    <M4Page>
      <Async state={summary}>
        {(s) => (
          <div className="m3-kpis">
            <KpiCard label="Open alerts" value={s.open} sub={`${s.open_critical} critical, ${s.open_high} high`} tone="amber" />
            <KpiCard label="Escalated" value={s.escalated} sub="not acknowledged in time" tone="red" />
            <KpiCard label="Open tickets" value={s.tickets_open} sub="Critical and High alerts" tone="navy" />
            <KpiCard label="Acknowledged / resolved" value={`${s.acknowledged} / ${s.resolved}`} sub={`of ${s.total} alerts`} tone="teal" />
            <KpiCard label="Notifications" value={ops.data && ops.data.mode ? ops.data.mode : "-"} sub="simulate = nothing is sent" tone="navy" />
          </div>
        )}
      </Async>

      <Panel title="Alerts from all agents" note="Acknowledging an alert stops its escalation. Escalation times: Critical 1 h and 4 h, High 8 h and 24 h, Medium 72 h."
        right={<span>
          <select value={severity} onChange={(e) => setSeverity(e.target.value)}>
            <option value="">All severities</option><option>Critical</option><option>High</option><option>Medium</option><option>Low</option><option>Info</option></select>{" "}
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All statuses</option><option>open</option><option>escalated</option><option>acknowledged</option><option>resolved</option></select></span>}>
        {error ? <div className="m3-error">Could not update the alert: {error}</div> : null}
        <Async state={alerts}>
          {(list) => list.length === 0 ? <div className="m3-empty">No alerts match.</div> : (
            <div className="m3-alerts">{list.map((a) => (
              <div className="m3-alert" key={a.alert_id}>
                <div className="m3-alert-top"><SeverityBadge severity={a.severity} /><StatusBadge status={a.status} /><b>#{a.alert_id} {a.title}</b></div>
                <div>{a.message}</div>
                <div className="m3-alert-action">Action: {a.recommended_action}</div>
                <div className="m3-alert-meta">From: {a.source_agent} | To: {a.escalate_to}{a.escalation_level > 0 ? ` | escalation level ${a.escalation_level}` : ""}
                  {a.ticket_id ? ` | ticket ${a.ticket_id}` : ""}{a.amount_rs > 0 ? ` | ${inr(a.amount_rs)}` : ""}</div>
                {a.status === "open" || a.status === "escalated" ? (
                  <div className="m3-actions">
                    <button className="m3-btn" disabled={busy === a.alert_id} onClick={() => act(a.alert_id, "acknowledge")}>Acknowledge</button>
                    <button className="m3-btn" disabled={busy === a.alert_id} onClick={() => act(a.alert_id, "resolve")}>Resolve</button>
                  </div>) : null}
              </div>))}</div>
          )}
        </Async>
      </Panel>

      <Panel title="Tickets" note="Created automatically for Critical and High alerts, with a due time (Critical 4 h, High 24 h).">
        <Async state={tickets}>
          {(rows) => (
            <DataTable rows={rows} empty="No tickets yet." columns={[
              { key: "ticket_id", label: "Ticket" }, { key: "ticket_type", label: "Type" },
              { key: "priority", label: "Priority", render: (r) => <SeverityBadge severity={r.priority} /> },
              { key: "title", label: "About" }, { key: "assigned_team", label: "Team" }, { key: "due_at", label: "Due" }, { key: "status", label: "Status" }]} />
          )}
        </Async>
      </Panel>

      <Panel title="Escalations">
        <Async state={esc}>
          {(rows) => (
            <DataTable rows={rows} empty="No escalations yet." columns={[
              { key: "escalated_at", label: "When" }, { key: "alert_id", label: "Alert" }, { key: "title", label: "About" },
              { key: "level", label: "Level" }, { key: "to_role", label: "Sent to" }, { key: "reason", label: "Why" }]} />
          )}
        </Async>
      </Panel>

      <Panel title="Orchestrator" note="The last time the platform ran all agents, combined alerts, and sent notifications.">
        <Async state={ops}>
          {(o) => !o.last_run ? <div className="m3-empty">The orchestrator has not run yet. Run: python orchestrator.py</div> : (
            <>
              <p className="m3-note">Last run {o.last_run.started_at} | mode {o.last_run.mode} | {o.last_run.steps_ok} steps ok, {o.last_run.steps_failed} failed |
                {" "}{o.last_run.new_alerts} new alerts, {o.last_run.tickets_created} tickets, {o.last_run.escalations} escalations, {o.last_run.notifications} notifications</p>
              <DataTable rows={o.steps} columns={[
                { key: "step", label: "Step" }, { key: "status", label: "Result", render: (r) => <StatusBadge status={r.status === "ok" ? "OK" : r.status} /> },
                { key: "seconds", label: "Seconds" }, { key: "detail", label: "Detail" }]} />
              <h4>Notifications by channel</h4>
              <DataTable rows={o.notifications} empty="None sent or recorded yet." columns={[
                { key: "channel", label: "Channel" }, { key: "status", label: "Status" }, { key: "n", label: "Messages" }]} />
            </>
          )}
        </Async>
      </Panel>
    </M4Page>
  );
}