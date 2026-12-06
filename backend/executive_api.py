"""
executive_api.py  (Milestone 4 - Step 6)
Endpoints for the Executive dashboard and the Facility Intelligence Report.
Almost all are read-only. The only changes are acknowledge / resolve on an alert (POST).
Data comes from the tables made by cost.py, intelligence.py and orchestrator.py.
"""
import html
from datetime import datetime
from typing import Optional

import pandas as pd
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import text

import cost as cost_mod
from api_utils import FACILITIES, SEVERITY_RANK, check_facility, clean, engine, need_tables, q, table_exists

router = APIRouter(prefix="/api/executive", tags=["executive"])
COMPONENT_ORDER = ["Energy", "Maintenance", "Occupancy", "Security", "Cost"]
inr = cost_mod.inr


def _components(df):
    df = df.copy()
    df["_o"] = df["component"].map({c: i for i, c in enumerate(COMPONENT_ORDER)})
    return df.sort_values("_o").drop(columns="_o")


# ------------------------------------------------------------------ facility health
@router.get("/facilities-health")
def facilities_health():
    need_tables("facility_health")
    d = q("SELECT facility_id, facility_name, overall_score, band, weakest_area, as_of, partial FROM facility_health ORDER BY facility_id")
    return clean(d, time_cols=("as_of",))


@router.get("/overview")
def overview(facility_id: int):
    check_facility(facility_id)
    need_tables("facility_health", "facility_health_detail")
    h = q("SELECT * FROM facility_health WHERE facility_id = :f", f=facility_id)
    if h.empty:
        raise HTTPException(404, "No health score yet. Run python intelligence.py")
    d = q("SELECT component, score, weight, points, band, facts FROM facility_health_detail WHERE facility_id = :f", f=facility_id)
    return {"health": clean(h, time_cols=("as_of",))[0], "components": clean(_components(d))}


@router.get("/forecasts")
def forecasts(facility_id: int):
    check_facility(facility_id)
    need_tables("intel_forecasts")
    return clean(q("SELECT area, metric, horizon, value, detail FROM intel_forecasts WHERE facility_id = :f", f=facility_id))


@router.get("/insights")
def insights(facility_id: int, limit: int = Query(10, ge=1, le=100)):
    check_facility(facility_id)
    need_tables("intel_insights")
    d = q("SELECT date, agents, n_agents, what FROM intel_insights WHERE facility_id = :f", f=facility_id)
    return {"total": int(len(d)), "items": clean(d.head(limit))}


@router.get("/recommendations")
def recommendations(facility_id: int):
    check_facility(facility_id)
    need_tables("intel_recommendations")
    return clean(q("SELECT rank, source_agent, severity, title, recommendation, amount_rs, evidence FROM intel_recommendations "
                   "WHERE facility_id = :f ORDER BY rank", f=facility_id))


# ------------------------------------------------------------------ cost
@router.get("/cost/summary")
def cost_summary(facility_id: int):
    check_facility(facility_id)
    need_tables("cost_summary", "cost_opportunities")
    s = q("SELECT * FROM cost_summary WHERE facility_id = :f", f=facility_id)
    if s.empty:
        raise HTTPException(404, "No cost summary. Run python cost.py")
    r = s.iloc[0]
    cats = [{"category": c, "amount": float(r[k]), "share_pct": round(float(r[k]) / float(r["total_cost"]) * 100, 1)}
            for c, k in [("Energy", "energy_cost"), ("Maintenance", "maintenance_cost"),
                         ("Security Operations", "security_operations_cost"), ("Administrative", "administrative_cost")]]
    o = q("SELECT kind, amount_rs FROM cost_opportunities WHERE facility_id = :f", f=facility_id)
    tot = lambda kinds: float(o[o.kind.isin(kinds)].amount_rs.fillna(0).sum())
    roi = q("SELECT * FROM cost_roi WHERE facility_id = 0") if table_exists("cost_roi") else pd.DataFrame()
    return {"summary": clean(s)[0], "categories": cats,
            "savings": {"measured": tot(["recoverable", "waste"]), "recoverable": tot(["recoverable"]), "waste": tot(["waste"]),
                        "estimate": tot(["estimate"]), "overspend": tot(["overspend"])},
            "roi": clean(roi)[0] if len(roi) else None, "platform_cost_assumption_rs": cost_mod.PLATFORM_COST_PER_YEAR_RS}


@router.get("/cost/budget")
def cost_budget(facility_id: int):
    check_facility(facility_id)
    need_tables("cost_budget_status")
    return clean(q("SELECT category, budget_month, budget_amount, actual, variance, variance_pct, status FROM cost_budget_status "
                   "WHERE facility_id = :f ORDER BY category, budget_month", f=facility_id), time_cols=("budget_month",))


@router.get("/cost/opportunities")
def cost_opportunities(facility_id: int, kind: Optional[str] = None):
    check_facility(facility_id)
    need_tables("cost_opportunities")
    d = q("SELECT opportunity_id, opportunity_type, kind, category, vendor_name, amount_rs, confidence, description, recommended_action, priority "
          "FROM cost_opportunities WHERE facility_id = :f ORDER BY opportunity_id", f=facility_id)
    if kind:
        d = d[d["kind"] == kind]
    return clean(d)


@router.get("/cost/vendors")
def cost_vendors(facility_id: int):
    check_facility(facility_id)
    need_tables("vendor_performance")
    return clean(q("SELECT vendor_name, service, category, contracted_hours_per_month, avg_hours_used, utilization_pct, agreed_rate, total_paid, "
                   "emergency_paid, status FROM vendor_performance WHERE facility_id = :f ORDER BY category, vendor_name", f=facility_id))


@router.get("/cost/daily")
def cost_daily(facility_id: int):
    check_facility(facility_id)
    need_tables("cost_reports")
    d = q("SELECT report_date, SUM(amount) AS amount FROM cost_reports WHERE facility_id = :f GROUP BY report_date ORDER BY report_date", f=facility_id)
    d["report_date"] = pd.to_datetime(d["report_date"]).dt.strftime("%Y-%m-%d")
    d["amount"] = d["amount"].round(0)
    return clean(d)


# ------------------------------------------------------------------ alerts, tickets, escalations, operations
@router.get("/alerts")
def alerts(facility_id: int, severity: Optional[str] = None, status: Optional[str] = None, source: Optional[str] = None,
           limit: int = Query(100, ge=1, le=500)):
    check_facility(facility_id)
    need_tables("facility_alerts")
    d = q("SELECT alert_id, source_agent, alert_type, severity, title, message, recommended_action, escalate_to, evidence, amount_rs, "
          "event_time, status, escalation_level, ticket_id FROM facility_alerts WHERE facility_id = :f", f=facility_id)
    for col, val in (("severity", severity), ("status", status), ("source_agent", source)):
        if val:
            d = d[d[col] == val]
    d = d.assign(_r=d["severity"].map(SEVERITY_RANK).fillna(9), _t=pd.to_datetime(d["event_time"], errors="coerce"))
    d = d.sort_values(["_r", "_t"], ascending=[True, False]).drop(columns=["_r", "_t"]).head(limit)
    return clean(d, time_cols=("event_time",))


@router.get("/alerts/summary")
def alerts_summary(facility_id: int):
    check_facility(facility_id)
    need_tables("facility_alerts")
    d = q("SELECT status, severity FROM facility_alerts WHERE facility_id = :f", f=facility_id)
    op = d["status"].isin(["open", "escalated"])
    tickets_open = 0
    if table_exists("tickets"):
        tickets_open = int(q("SELECT COUNT(*) AS n FROM tickets WHERE facility_id = :f AND status = 'open'", f=facility_id)["n"].iloc[0])
    return {"total": int(len(d)), "open": int(op.sum()), "escalated": int((d.status == "escalated").sum()),
            "acknowledged": int((d.status == "acknowledged").sum()), "resolved": int((d.status == "resolved").sum()),
            "open_critical": int((op & (d.severity == "Critical")).sum()), "open_high": int((op & (d.severity == "High")).sum()),
            "tickets_open": tickets_open}


@router.post("/alerts/{alert_id}/{action}")
def alert_action(alert_id: int, action: str):
    if action not in ("acknowledge", "resolve"):
        raise HTTPException(400, "action must be acknowledge or resolve")
    need_tables("facility_alerts")
    if q("SELECT alert_id FROM facility_alerts WHERE alert_id = :i", i=alert_id).empty:
        raise HTTPException(404, f"No alert {alert_id}")
    status = "acknowledged" if action == "acknowledge" else "resolved"
    with engine().begin() as c:
        c.execute(text("UPDATE facility_alerts SET status = :s, acknowledged_at = :t WHERE alert_id = :i"),
                  {"s": status, "t": datetime.now(), "i": alert_id})
    return {"alert_id": alert_id, "status": status}


@router.get("/tickets")
def tickets(facility_id: int):
    check_facility(facility_id)
    if not table_exists("tickets"):
        return []
    return clean(q("SELECT ticket_id, ticket_type, priority, title, assigned_team, status, due_at FROM tickets "
                   "WHERE facility_id = :f ORDER BY due_at, ticket_id", f=facility_id), time_cols=("due_at",))


@router.get("/escalations")
def escalations(facility_id: int):
    check_facility(facility_id)
    if not (table_exists("alert_escalations") and table_exists("facility_alerts")):
        return []
    return clean(q("SELECT e.alert_id, e.level, e.to_role, e.escalated_at, e.reason, a.title, a.severity FROM alert_escalations e "
                   "JOIN facility_alerts a ON a.alert_id = e.alert_id WHERE a.facility_id = :f ORDER BY e.escalation_id DESC LIMIT 30",
                   f=facility_id), time_cols=("escalated_at",))


@router.get("/operations")
def operations():
    out = {"last_run": None, "steps": [], "notifications": [], "mode": None}
    if table_exists("orchestrator_runs"):
        r = q("SELECT * FROM orchestrator_runs ORDER BY started_at DESC LIMIT 1")
        if len(r):
            out["last_run"] = clean(r, time_cols=("started_at", "finished_at"))[0]
            out["mode"] = out["last_run"].get("mode")
            if table_exists("orchestrator_steps"):
                out["steps"] = clean(q("SELECT step, status, seconds, detail FROM orchestrator_steps WHERE run_id = :r", r=out["last_run"]["run_id"]))
    if table_exists("notification_outbox"):
        out["notifications"] = clean(q("SELECT channel, status, COUNT(*) AS n FROM notification_outbox GROUP BY channel, status ORDER BY channel, status"))
    return out


# ------------------------------------------------------------------ the printable report
def _table(headers, rows):
    th = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    tr = "".join("<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>"


@router.get("/report.html", response_class=HTMLResponse)
def report(facility_id: int):
    check_facility(facility_id)
    need_tables("facility_health", "facility_health_detail")
    name = FACILITIES[facility_id]
    h = q("SELECT * FROM facility_health WHERE facility_id = :f", f=facility_id)
    if h.empty:
        raise HTTPException(404, "No health score yet. Run python intelligence.py")
    h = h.iloc[0]
    comps = _components(q("SELECT component, score, weight, band, facts FROM facility_health_detail WHERE facility_id = :f", f=facility_id))
    parts = []
    parts.append(f"<h1>Facility Intelligence Report</h1><p class='sub'>{html.escape(name)} | data up to {pd.to_datetime(h['as_of']):%d %B %Y} | "
                 f"prepared {datetime.now():%d %B %Y}</p>")
    parts.append(f"<div class='score'><div class='big'>{h['overall_score']}</div><div><b>{html.escape(str(h['band']))}</b><br>"
                 f"{html.escape(str(h['summary']))}</div></div>")
    parts.append("<h2>1. Health score by area</h2>" + _table(["Area", "Score", "Weight", "Band", "What it is based on"],
                 [(r.component, "n/a" if pd.isna(r.score) else f"{r.score:.1f}", f"{r.weight}%", r.band, r.facts) for r in comps.itertuples()]))
    if table_exists("intel_recommendations"):
        rec = q("SELECT rank, source_agent, severity, title, amount_rs FROM intel_recommendations WHERE facility_id = :f ORDER BY rank LIMIT 8", f=facility_id)
        parts.append("<h2>2. Top recommendations</h2>" + _table(["#", "From", "Severity", "Recommendation", "Amount"],
                     [(r.rank, r.source_agent, r.severity, r.title, inr(r.amount_rs) if pd.notna(r.amount_rs) and r.amount_rs > 0 else "") for r in rec.itertuples()]))
    if table_exists("cost_summary"):
        s = q("SELECT * FROM cost_summary WHERE facility_id = :f", f=facility_id).iloc[0]
        o = q("SELECT kind, amount_rs FROM cost_opportunities WHERE facility_id = :f", f=facility_id) if table_exists("cost_opportunities") else pd.DataFrame(columns=["kind", "amount_rs"])
        tot = lambda ks: float(o[o.kind.isin(ks)].amount_rs.fillna(0).sum())
        rows = [("Total spend (90 days)", inr(s["total_cost"])), ("Against budget", f"{s['variance_pct']:+.1f}%"),
                ("Measured savings found (claim back + unused hours)", inr(tot(["recoverable", "waste"]))),
                ("Estimated savings (other agents, emergency repairs)", inr(tot(["estimate"]))),
                ("Overspend in months over budget (not counted as savings)", inr(tot(["overspend"])))]
        parts.append("<h2>3. Cost and savings</h2>" + _table(["Item", "Value"], rows))
    if table_exists("intel_forecasts"):
        f = q("SELECT metric, value, detail FROM intel_forecasts WHERE facility_id = :f", f=facility_id)
        parts.append("<h2>4. Forecasts</h2>" + _table(["What", "Value", "Basis"], [(r.metric, r.value, r.detail) for r in f.itertuples()]))
    if table_exists("intel_insights"):
        i = q("SELECT date, agents, what FROM intel_insights WHERE facility_id = :f LIMIT 5", f=facility_id)
        parts.append("<h2>5. Days to look at (several agents raised problems on the same day)</h2>" +
                     _table(["Date", "Agents", "What happened"], [(r.date, r.agents, r.what) for r in i.itertuples()]))
    if table_exists("facility_alerts"):
        a = q("SELECT status, severity FROM facility_alerts WHERE facility_id = :f", f=facility_id)
        op = a[a.status.isin(["open", "escalated"])]
        parts.append(f"<h2>6. Alerts</h2><p>{len(op)} open alerts ({int((op.severity == 'Critical').sum())} Critical, "
                     f"{int((op.severity == 'High').sum())} High), {int((a.status == 'escalated').sum())} escalated, "
                     f"{int((a.status == 'resolved').sum())} resolved.</p>")
    parts.append("<p class='note'>Notes: all data in this system is simulated. The health score is a weighted mix of five agent scores "
                 "(Energy 25, Maintenance 25, Occupancy 15, Security 20, Cost 15); the weights and penalties are design choices. "
                 "Savings marked as estimates are not measured.</p>")
    page = ("<!doctype html><html><head><meta charset='utf-8'><title>Facility Intelligence Report - " + html.escape(name) + "</title><style>"
            "body{font-family:Calibri,Segoe UI,Arial,sans-serif;color:#1b2733;max-width:900px;margin:24px auto;padding:0 16px}"
            "h1{font-family:Cambria,Georgia,serif;color:#0B2A4A;margin-bottom:0}h2{font-family:Cambria,Georgia,serif;color:#0B7F8C;margin-top:26px;border-bottom:2px solid #0B7F8C;padding-bottom:4px}"
            ".sub{color:#5f6b76;margin-top:4px}.score{display:flex;gap:18px;align-items:center;background:#EAF1F6;border-left:6px solid #F5A524;padding:14px;border-radius:6px;margin-top:14px}"
            ".big{font-family:Cambria,Georgia,serif;font-size:54px;font-weight:700;color:#0B2A4A}table{border-collapse:collapse;width:100%;font-size:13px;margin-top:8px}"
            "th{background:#0B2A4A;color:#fff;text-align:left;padding:6px 8px}td{border-bottom:1px solid #CBD5E1;padding:6px 8px;vertical-align:top}"
            ".note{font-size:12px;color:#5f6b76;margin-top:28px}@media print{body{margin:0}}</style></head><body>" + "".join(parts) + "</body></html>")
    return HTMLResponse(page)