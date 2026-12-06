// FacilityHealthPage.jsx - Executive tab 1: one health score from all five agents (Milestone 4)
import React from "react";
import { useOutletContext } from "react-router-dom";
import { exApi, inr } from "../../m4/m4api.js";
import { useApi } from "../../m3/m3hooks.js";
import { Async, BarList, DataTable, KpiCard, Panel, SeverityBadge, StatusBadge } from "../../m3/m3components.jsx";
import M4Page from "../../m4/M4Page.jsx";

const bandColor = { Excellent: "var(--m3-teal)", Good: "var(--m3-teal)", Warning: "var(--m3-amber)", Critical: "var(--m3-red)" };
const bandTone = { Excellent: "teal", Good: "teal", Warning: "amber", Critical: "red" };

export default function FacilityHealthPage() {
  const { facilityId } = useOutletContext();
  const portfolio = useApi(() => exApi.portfolio(), []);
  const overview = useApi(() => exApi.overview(facilityId), [facilityId]);
  const forecasts = useApi(() => exApi.forecasts(facilityId), [facilityId]);
  const insights = useApi(() => exApi.insights(facilityId), [facilityId]);
  const recs = useApi(() => exApi.recommendations(facilityId), [facilityId]);

  return (
    <M4Page>
      <Async state={portfolio}>
        {(rows) => (
          <div className="m3-kpis">
            {rows.map((r) => (
              <KpiCard key={r.facility_id} label={`Health score: ${r.facility_name}`} value={r.overall_score === null ? "-" : r.overall_score}
                sub={`${r.band} | weakest: ${r.weakest_area || "-"}${r.partial ? " | partial data" : ""}`} tone={bandTone[r.band] || "navy"} />
            ))}
          </div>
        )}
      </Async>

      <Panel title="What makes up the score" note="Each area is scored 0-100, then combined using the weights shown. Excellent 85+, Good 70-84, Warning 50-69, Critical below 50."
        right={<a className="m3-btn" href={exApi.reportUrl(facilityId)} target="_blank" rel="noreferrer">Open facility report</a>}>
        <Async state={overview}>
          {(o) => (
            <>
              <p><span className="m3-bigscore">{o.health.overall_score}</span> <StatusBadge status={o.health.band} /> {o.health.summary}</p>
              <BarList max={100} unit="" items={o.components.map((c) => ({
                label: c.component, value: c.score === null ? 0 : c.score,
                text: c.score === null ? "not available" : `${c.score} (weight ${c.weight}%)`, color: bandColor[c.band] || "#8aa0b5" }))} />
              <DataTable rows={o.components} columns={[
                { key: "component", label: "Area" }, { key: "score", label: "Score", render: (r) => (r.score === null ? "-" : r.score) },
                { key: "weight", label: "Weight %" }, { key: "band", label: "Band", render: (r) => <StatusBadge status={r.band} /> },
                { key: "facts", label: "Based on" }]} />
            </>
          )}
        </Async>
      </Panel>

      <Panel title="Top recommendations" note="From all agents, ranked by severity then rupee amount (at most 3 per agent).">
        <Async state={recs}>
          {(rows) => (
            <DataTable rows={rows} columns={[
              { key: "rank", label: "#" }, { key: "source_agent", label: "From" },
              { key: "severity", label: "Severity", render: (r) => <SeverityBadge severity={r.severity} /> },
              { key: "title", label: "Recommendation" },
              { key: "amount_rs", label: "Amount", render: (r) => (r.amount_rs > 0 ? inr(r.amount_rs) : "") }]} />
          )}
        </Async>
      </Panel>

      <Panel title="Forecasts" note="Occupancy uses the forecast model. Cost and security are simple run-rate projections.">
        <Async state={forecasts}>
          {(rows) => (
            <DataTable rows={rows} columns={[
              { key: "area", label: "Area" }, { key: "metric", label: "What" }, { key: "value", label: "Value" }, { key: "detail", label: "Basis" }]} />
          )}
        </Async>
      </Panel>

      <Panel title="Days to look at" note="Days when two or more agents raised problems together. These are coincidences worth checking, not proof that one caused another.">
        <Async state={insights}>
          {(d) => (
            <>
              <p className="m3-note">{d.total} such days in the data. Showing the most important {d.items.length}.</p>
              <DataTable rows={d.items} empty="No such days." columns={[
                { key: "date", label: "Date" }, { key: "agents", label: "Agents" }, { key: "what", label: "What happened" }]} />
            </>
          )}
        </Async>
      </Panel>
    </M4Page>
  );
}