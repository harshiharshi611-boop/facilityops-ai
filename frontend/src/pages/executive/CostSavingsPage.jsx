// CostSavingsPage.jsx - Executive tab 2: spend, budgets, savings opportunities, vendors, ROI (Milestone 4)
import React, { useState } from "react";
import { useOutletContext } from "react-router-dom";
import { exApi, inr, pretty } from "../../m4/m4api.js";
import { useApi } from "../../m3/m3hooks.js";
import { Async, BarList, DataTable, KpiCard, LineChart, Panel, SeverityBadge, StatusBadge } from "../../m3/m3components.jsx";
import M4Page from "../../m4/M4Page.jsx";

const KINDS = [["", "All"], ["recoverable", "Claim back"], ["waste", "Unused hours"], ["overspend", "Over budget"], ["estimate", "Estimates"], ["qualitative", "Not priced"]];

export default function CostSavingsPage() {
  const { facilityId } = useOutletContext();
  const [kind, setKind] = useState("");
  const summary = useApi(() => exApi.costSummary(facilityId), [facilityId]);
  const daily = useApi(() => exApi.costDaily(facilityId), [facilityId]);
  const budget = useApi(() => exApi.costBudget(facilityId), [facilityId]);
  const opps = useApi(() => exApi.costOpps(facilityId, kind), [facilityId, kind]);
  const vendors = useApi(() => exApi.costVendors(facilityId), [facilityId]);

  return (
    <M4Page>
      <Async state={summary}>
        {(s) => (
          <div className="m3-kpis">
            <KpiCard label="Total spend, 90 days" value={inr(s.summary.total_cost)} sub={`${inr(s.summary.cost_per_day)} per day`} tone="navy" />
            <KpiCard label="Against budget" value={`${s.summary.variance_pct > 0 ? "+" : ""}${s.summary.variance_pct}%`} sub="whole period" tone={s.summary.variance_pct > 0 ? "red" : "teal"} />
            <KpiCard label="Measured savings" value={inr(s.savings.measured)} sub="claim back + unused hours" tone="teal" />
            <KpiCard label="Estimated savings" value={inr(s.savings.estimate)} sub="not measured" tone="amber" />
            <KpiCard label="ROI, both facilities" value={s.roi ? `${s.roi.roi_pct}%` : "-"} sub={s.roi ? `payback ${s.roi.payback_months} months (assumed cost)` : ""} tone="navy" />
          </div>
        )}
      </Async>

      <Panel title="Where the money goes" note="Share of total spend by category.">
        <Async state={summary}>
          {(s) => <BarList max={Math.max(...s.categories.map((c) => c.amount))} unit="" items={s.categories.map((c) => ({
            label: c.category, value: c.amount, text: `${inr(c.amount)} (${c.share_pct}%)` }))} />}
        </Async>
      </Panel>

      <Panel title="Daily cost" note="All categories together, 90 days.">
        <Async state={daily}>
          {(rows) => {
            const ticks = rows.map((r, i) => ({ i, label: r.report_date.slice(5) })).filter((t) => t.i % 15 === 0);
            return <LineChart xTicks={ticks} height={180} series={[{ name: "Daily cost (Rs)", color: "var(--m3-teal)", values: rows.map((r) => r.amount) }]} />;
          }}
        </Async>
      </Panel>

      <Panel title="Savings opportunities" note="Found by the Cost Optimization Agent. Measured = from invoices. Estimate = based on an assumption or another agent."
        right={<select value={kind} onChange={(e) => setKind(e.target.value)}>{KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>}>
        <Async state={opps}>
          {(list) => list.length === 0 ? <div className="m3-empty">Nothing in this group.</div> : (
            <div className="m3-alerts">{list.map((o) => (
              <div className="m3-alert" key={o.opportunity_id}>
                <div className="m3-alert-top"><SeverityBadge severity={o.priority} /><b>{pretty(o.opportunity_type)}</b>
                  {o.amount_rs > 0 ? ` | ${inr(o.amount_rs)}` : ""} <span className="m3-alert-meta"> ({o.confidence})</span></div>
                <div>{o.description}</div>
                <div className="m3-alert-action">Action: {o.recommended_action}</div>
              </div>))}</div>
          )}
        </Async>
      </Panel>

      <Panel title="Budget compliance" note="Over budget = more than 10% above the monthly budget.">
        <Async state={budget}>
          {(rows) => (
            <DataTable rows={rows} columns={[
              { key: "category", label: "Category" }, { key: "budget_month", label: "Month", render: (r) => r.budget_month.slice(0, 7) },
              { key: "budget_amount", label: "Budget", render: (r) => inr(r.budget_amount) }, { key: "actual", label: "Actual", render: (r) => inr(r.actual) },
              { key: "variance_pct", label: "Variance %" }, { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> }]} />
          )}
        </Async>
      </Panel>

      <Panel title="Vendor contracts" note="Hours used against hours paid, and billing checks.">
        <Async state={vendors}>
          {(rows) => (
            <DataTable rows={rows} columns={[
              { key: "vendor_name", label: "Vendor" }, { key: "service", label: "Service" },
              { key: "hours", label: "Used / paid hours", render: (r) => `${r.avg_hours_used} / ${r.contracted_hours_per_month}` },
              { key: "utilization_pct", label: "Used %" }, { key: "agreed_rate", label: "Agreed Rs/h" },
              { key: "total_paid", label: "Paid", render: (r) => inr(r.total_paid) },
              { key: "status", label: "Status", render: (r) => <StatusBadge status={r.status} /> }]} />
          )}
        </Async>
      </Panel>

      <Panel title="ROI (return on the platform)">
        <Async state={summary}>
          {(s) => s.roi ? (
            <ul className="m3-honest">
              <li>One-time money to claim back (duplicates and overcharges): {inr(s.roi.one_time_recovery_rs)}</li>
              <li>Yearly saving if unused contract hours are cut: {inr(s.roi.yearly_run_rate_saving_rs)} (assumes the pattern continues for 12 months)</li>
              <li>Measured first-year return: {inr(s.roi.measured_year1_rs)} for both facilities together</li>
              <li>ROI {s.roi.roi_pct}% and payback {s.roi.payback_months} months, assuming a platform cost of {inr(s.platform_cost_assumption_rs)} per year. That cost is a placeholder, not a real figure.</li>
              <li>Estimated savings are shown separately and are not in this return.</li>
            </ul>
          ) : <div className="m3-empty">No ROI yet. Run python cost.py</div>}
        </Async>
      </Panel>
    </M4Page>
  );
}