"""
intelligence.py  (Milestone 4 - Step 4)
Facility Intelligence Engine: combines what the five agents know into
  1. a facility health score (0-100) from five component scores,
  2. cross-agent insights (days when several agents raised problems together),
  3. simple operational forecasts, and
  4. a ranked list of recommendations for decision makers.

Component scores (each 0-100). These are DESIGN CHOICES, written down so they can be changed:
  Energy       = the Energy Agent's efficiency score (Milestone 1)
  Maintenance  = average equipment health score (Milestone 2)
  Occupancy    = 100 - 5 x overcrowding incidents (last 30 days) - 5 x underused zones
  Security     = 100 - 10 x Critical - 4 x High - 1.5 x Medium - 0.5 x Low security events (last 30 days)
  Cost         = 100 - 40 x (share of budget lines over budget) - 3 x (savings leakage as % of spend)
Weights: Energy 25, Maintenance 25, Occupancy 15, Security 20, Cost 15.
If a component cannot be read, it is left out and the weights of the others are scaled up (marked "partial").
Bands (same as Milestone 2): Excellent 85+, Good 70-84, Warning 50-69, Critical below 50.

Saves: facility_health, facility_health_detail, intel_insights, intel_forecasts, intel_recommendations
"""
import os
from pathlib import Path

import numpy as np
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect

import cost as cost_mod

load_dotenv(Path(__file__).resolve().parent / ".env")

FAC = cost_mod.FACILITY_NAMES
WEIGHTS = {"Energy": 25, "Maintenance": 25, "Occupancy": 15, "Security": 20, "Cost": 15}
SEC_PENALTY = {"Critical": 10, "High": 4, "Medium": 1.5, "Low": 0.5}
WINDOW_DAYS = 30
SEV_RANK = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3, "Info": 4}
MAX_PER_AGENT, TOP_N = 3, 8


def band(score):
    return "Excellent" if score >= 85 else "Good" if score >= 70 else "Warning" if score >= 50 else "Critical"


def clip(x):
    return float(max(0.0, min(100.0, x)))


def has(engine, name):
    return inspect(engine).has_table(name)


def walk(d, prefix=""):
    """All (key, value) pairs of a nested dict."""
    if isinstance(d, dict):
        for k, v in d.items():
            yield from walk(v, f"{prefix}{k}.")
    else:
        yield prefix.rstrip("."), d


# ------------------------------------------------------------------ component readers
def energy_component():
    """From the Milestone 1 modules (analytics.py and anomaly.py)."""
    out, items, notes = {}, {}, []
    try:
        import analytics
        import anomaly
    except Exception as e:
        return out, items, [f"Energy: could not import analytics/anomaly ({type(e).__name__}); left out"]
    for fid in FAC:
        try:
            k = analytics.summary(analytics.load_energy(fid))
            val = next((float(v) for key, v in walk(k) if "efficien" in key.lower() and isinstance(v, (int, float))), None)
            a = anomaly.get_anomalies(fid)
            hi = sum(1 for x in a if str(x.get("severity", "")).lower() == "high")
            items[fid] = a
            if val is None:
                notes.append(f"Energy: no efficiency value found in analytics.summary for facility {fid}; left out")
            else:
                out[fid] = (clip(val), f"efficiency {val:.1f}, {len(a)} anomalies ({hi} high)")
        except Exception as e:
            notes.append(f"Energy: facility {fid} could not be read ({type(e).__name__}: {str(e)[:60]}); left out")
    if out:
        notes.append("Energy: used analytics.summary (efficiency) and anomaly.get_anomalies")
    return out, items, notes


def maintenance_component(engine):
    """From the Milestone 2 table asset_health (columns are detected by name)."""
    out, notes = {}, []
    if not has(engine, "asset_health"):
        return out, ["Maintenance: table asset_health not found; left out"]
    try:
        df = pd.read_sql("SELECT * FROM asset_health", engine)
        low = {c.lower(): c for c in df.columns}
        score_col = next((low[c] for c in ("health_score", "score", "health") if c in low), None) or \
            next((c for c in df.columns if "score" in c.lower()), None)
        if score_col is None:
            return out, [f"Maintenance: no score column in asset_health (columns: {list(df.columns)}); left out"]
        if "facility_id" not in low:
            if has(engine, "assets") and "asset_id" in low:
                df = df.merge(pd.read_sql("SELECT asset_id, facility_id FROM assets", engine), left_on=low["asset_id"], right_on="asset_id", how="left")
            else:
                return out, ["Maintenance: cannot tell which facility each asset belongs to; left out"]
        time_col = next((low[c] for c in ("snapshot_date", "as_of", "date", "computed_at", "created_at", "timestamp", "reading_date") if c in low), None)
        id_col = low.get("asset_id", "asset_id")
        if time_col and id_col in df.columns:
            df[time_col] = pd.to_datetime(df[time_col])
            df = df[df[time_col] == df.groupby(id_col)[time_col].transform("max")]        # latest score of each machine
        for fid, g in df.groupby("facility_id"):
            if int(fid) in FAC:
                s = pd.to_numeric(g[score_col], errors="coerce").dropna()
                out[int(fid)] = (clip(s.mean()), f"{len(s)} machines, average health {s.mean():.1f}, {int((s < 50).sum())} critical")
        notes.append(f"Maintenance: used asset_health.{score_col}" + (f" (latest by {time_col})" if time_col else ""))
    except Exception as e:
        notes.append(f"Maintenance: asset_health could not be read ({type(e).__name__}: {str(e)[:60]}); left out")
    return out, notes


def occupancy_component(engine, as_of):
    out, notes = {}, []
    if not (has(engine, "occupancy_incidents") and has(engine, "occupancy_zone_summary")):
        return out, ["Occupancy: tables not found; left out"]
    inc = pd.read_sql("SELECT facility_id, end_time FROM occupancy_incidents", engine)
    inc["end_time"] = pd.to_datetime(inc["end_time"])
    z = pd.read_sql("SELECT facility_id, status FROM occupancy_zone_summary", engine)
    for fid in FAC:
        n = int(((inc.facility_id == fid) & (inc.end_time >= as_of - pd.Timedelta(days=WINDOW_DAYS))).sum())
        u = int(((z.facility_id == fid) & (z.status == "Underused")).sum())
        out[fid] = (clip(100 - 5 * n - 5 * u), f"{n} overcrowding incident(s) in {WINDOW_DAYS} days, {u} underused zone(s)")
    return out, notes


def security_component(engine, as_of):
    out, notes = {}, []
    if not has(engine, "security_events"):
        return out, ["Security: security_events not found; left out"]
    ev = pd.read_sql("SELECT facility_id, severity, timestamp FROM security_events", engine)
    ev["timestamp"] = pd.to_datetime(ev["timestamp"])
    for fid in FAC:
        e = ev[(ev.facility_id == fid) & (ev.timestamp >= as_of - pd.Timedelta(days=WINDOW_DAYS))]
        c = e.severity.value_counts()
        pen = sum(SEC_PENALTY.get(s, 0) * n for s, n in c.items())
        out[fid] = (clip(100 - pen), f"{len(e)} security event(s) in {WINDOW_DAYS} days ({int(c.get('Critical', 0))} critical, {int(c.get('High', 0))} high)")
    return out, notes


def cost_component(engine):
    out, notes = {}, []
    if not (has(engine, "cost_reports") and has(engine, "vendor_invoices")):
        return out, ["Cost: cost tables not found; left out"], None
    rep, bud, con, inv = cost_mod.load(engine)
    bs = cost_mod.budget_status(rep, bud)
    opps = cost_mod.find_opportunities(rep, bs, con, inv)
    for fid in FAC:
        lines = bs[bs.facility_id == fid]
        over = int((lines.status == "Over budget").sum())
        spend = float(rep[rep.facility_id == fid].amount.sum())
        leak = float(opps[(opps.facility_id == fid) & opps.kind.isin(["recoverable", "waste"])].amount_rs.sum())
        leak_pct = leak / spend * 100
        out[fid] = (clip(100 - 40 * over / max(len(lines), 1) - 3 * leak_pct),
                    f"{over} of {len(lines)} budget lines over budget, savings leakage {leak_pct:.1f}% of spend ({cost_mod.inr(leak)})")
    return out, notes, (rep, bud, con, inv)


# ------------------------------------------------------------------ health score
def health_scores(parts, as_of):
    rows, detail = [], []
    for fid, name in FAC.items():
        comp = {c: parts[c][fid] for c in WEIGHTS if fid in parts.get(c, {})}
        wsum = sum(WEIGHTS[c] for c in comp)
        overall = sum(comp[c][0] * WEIGHTS[c] for c in comp) / wsum if wsum else np.nan
        for c in WEIGHTS:
            if c in comp:
                detail.append(dict(facility_id=fid, component=c, score=round(comp[c][0], 1), weight=WEIGHTS[c],
                                   points=round(comp[c][0] * WEIGHTS[c] / wsum, 1), band=band(comp[c][0]), facts=comp[c][1]))
            else:
                detail.append(dict(facility_id=fid, component=c, score=None, weight=WEIGHTS[c], points=None, band="Not available", facts="could not be read"))
        weakest = min(comp, key=lambda c: comp[c][0]) if comp else None
        rows.append(dict(facility_id=fid, facility_name=name, as_of=as_of, overall_score=round(overall, 1) if wsum else None,
                         band=band(overall) if wsum else "Not available",
                         **{f"{c.lower()}_score": (round(comp[c][0], 1) if c in comp else None) for c in WEIGHTS},
                         components_used=len(comp), partial=len(comp) < len(WEIGHTS), weakest_area=weakest,
                         summary=(f"{name} scores {overall:.0f}/100 ({band(overall)}). Weakest area: {weakest} ({comp[weakest][0]:.0f})." if comp else "No data")))
    return pd.DataFrame(rows), pd.DataFrame(detail)


# ------------------------------------------------------------------ cross-agent insights
def collect_events(engine, rep, energy_items):
    ev = []
    if has(engine, "security_events"):
        s = pd.read_sql("SELECT facility_id, severity, timestamp, event_type FROM security_events WHERE severity IN ('Critical','High')", engine)
        for r in s.itertuples():
            ev.append((r.facility_id, pd.Timestamp(r.timestamp).normalize(), "Security", f"{r.severity} {r.event_type.replace('_', ' ')}"))
    if has(engine, "occupancy_incidents"):
        o = pd.read_sql("SELECT facility_id, start_time, zone, severity FROM occupancy_incidents WHERE severity IN ('Critical','High')", engine)
        for r in o.itertuples():
            ev.append((r.facility_id, pd.Timestamp(r.start_time).normalize(), "Occupancy", f"{r.severity} overcrowding in {r.zone}"))
    if rep is not None:
        tot = rep.groupby(["facility_id", "report_date"]).amount.sum().reset_index()
        tot["weekend"] = tot.report_date.dt.day_of_week >= 5
        for (fid, wk), g in tot.groupby(["facility_id", "weekend"]):
            med = g.amount.median()
            mad = (g.amount - med).abs().median() or 1.0
            for r in g[0.6745 * (g.amount - med) / mad > 3.5].itertuples():
                ev.append((fid, pd.Timestamp(r.report_date).normalize(), "Cost", f"daily cost spike ({cost_mod.inr(r.amount)})"))
    for fid, items in energy_items.items():
        for a in items:
            if str(a.get("severity", "")).lower() != "high":
                continue
            ts = next((a[k] for k in ("timestamp", "ts", "time", "datetime", "date") if k in a), None)
            ts = pd.to_datetime(ts, errors="coerce")
            if pd.notna(ts):
                ev.append((fid, pd.Timestamp(ts).normalize(), "Energy", "high energy anomaly"))
    return pd.DataFrame(ev, columns=["facility_id", "date", "source", "what"])


def insights(ev):
    if ev.empty:
        return pd.DataFrame(columns=["facility_id", "date", "agents", "n_agents", "what"])
    g = ev.groupby(["facility_id", "date"]).agg(agents=("source", lambda s: ", ".join(sorted(set(s)))), n_agents=("source", "nunique"),
                                                 what=("what", lambda s: "; ".join(sorted(set(s))))).reset_index()
    g = g[g.n_agents >= 2].sort_values(["n_agents", "date"], ascending=[False, False]).reset_index(drop=True)
    g["date"] = g["date"].dt.strftime("%Y-%m-%d")
    return g


# ------------------------------------------------------------------ forecasts (simple run-rate projections)
def forecasts(engine, rep, as_of):
    rows = []
    if has(engine, "occupancy_forecast"):
        f = pd.read_sql("SELECT facility_id, zone, timestamp, predicted_utilization FROM occupancy_forecast", engine)
        f["timestamp"] = pd.to_datetime(f["timestamp"])
        for fid in FAC:
            g = f[f.facility_id == fid]
            if len(g):
                r = g.loc[g.predicted_utilization.idxmax()]
                rows.append(dict(facility_id=fid, area="Occupancy", metric="Busiest zone, next 7 days", horizon="7 days",
                                 value=f"{r.zone} at {r.predicted_utilization:.0f}% of capacity", detail=f"around {r.timestamp:%d %b %H:%M} (Occupancy forecast model)"))
    if rep is not None:
        end = rep.report_date.max()
        for fid in FAC:
            r = rep[rep.facility_id == fid]
            last28 = r[r.report_date > end - pd.Timedelta(days=28)].amount.sum() / 28
            prev28 = r[(r.report_date <= end - pd.Timedelta(days=28)) & (r.report_date > end - pd.Timedelta(days=56))].amount.sum() / 28
            rows.append(dict(facility_id=fid, area="Cost", metric="Projected spend, next 30 days", horizon="30 days",
                             value=cost_mod.inr(last28 * 30), detail=f"run-rate of the last 28 days ({(last28 / prev28 - 1) * 100:+.1f}% against the 28 days before)"))
    if has(engine, "security_events"):
        ev = pd.read_sql("SELECT facility_id, timestamp FROM security_events", engine)
        ev["timestamp"] = pd.to_datetime(ev["timestamp"])
        for fid in FAC:
            n60 = int(((ev.facility_id == fid) & (ev.timestamp >= as_of - pd.Timedelta(days=60))).sum())
            rows.append(dict(facility_id=fid, area="Security", metric="Expected security events, next 30 days", horizon="30 days",
                             value=f"about {n60 / 2:.0f}", detail="run-rate of the last 60 days"))
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ recommendations
def recommendations(engine):
    parts, notes = [], []
    for table, agent in [("occupancy_alerts", "Occupancy"), ("security_alerts", "Security"), ("cost_alerts", "Cost")]:
        if has(engine, table):
            d = pd.read_sql(f"SELECT * FROM {table}", engine)
            amt = d["amount_rs"] if "amount_rs" in d.columns else np.nan
            parts.append(pd.DataFrame(dict(facility_id=d.facility_id, source_agent=agent, severity=d.severity, title=d.title,
                                           recommendation=d.recommended_action, amount_rs=amt, evidence=d.evidence)))
            notes.append(f"{table}: {len(d)}")
        else:
            notes.append(f"{table}: not found")
    if has(engine, "energy_recommendations"):
        try:
            e = pd.read_sql("SELECT facility_id, title, detail, priority, est_saving_rs FROM energy_recommendations", engine)
            parts.append(pd.DataFrame(dict(facility_id=e.facility_id, source_agent="Energy", severity=e.priority.str.capitalize(), title=e.title,
                                           recommendation=e.detail, amount_rs=e.est_saving_rs, evidence="Energy Agent estimate")))
            notes.append(f"energy_recommendations: {len(e)}")
        except Exception as ex:
            notes.append(f"energy_recommendations skipped ({type(ex).__name__})")
    if not parts:
        return pd.DataFrame(), notes
    a = pd.concat(parts, ignore_index=True)
    a["_r"] = a.severity.map(SEV_RANK).fillna(9)
    a = a.sort_values(["_r", "amount_rs"], ascending=[True, False], na_position="last")
    picked = []
    for fid in FAC:
        g = a[a.facility_id == fid]
        g = g.groupby("source_agent", group_keys=False).head(MAX_PER_AGENT).sort_values(["_r", "amount_rs"], ascending=[True, False], na_position="last")
        picked.append(g.head(TOP_N).assign(rank=lambda x: np.arange(1, len(x) + 1)))
    out = pd.concat(picked).drop(columns="_r").reset_index(drop=True)
    return out[["facility_id", "rank", "source_agent", "severity", "title", "recommendation", "amount_rs", "evidence"]], notes


# ------------------------------------------------------------------ main
def main():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL not found. Check backend/.env")
    engine = create_engine(url)
    if has(engine, "occupancy_records"):
        as_of = pd.to_datetime(pd.read_sql("SELECT MAX(timestamp) AS t FROM occupancy_records", engine)["t"].iloc[0])
    elif has(engine, "cost_reports"):
        as_of = pd.to_datetime(pd.read_sql("SELECT MAX(report_date) AS t FROM cost_reports", engine)["t"].iloc[0])
    else:
        raise SystemExit("No occupancy or cost data found. Run the earlier steps first.")

    notes = []
    energy, energy_items, n = energy_component(); notes += n
    maint, n = maintenance_component(engine); notes += n
    occ, n = occupancy_component(engine, as_of); notes += n
    sec, n = security_component(engine, as_of); notes += n
    cst, n, cost_data = cost_component(engine); notes += n
    parts = {"Energy": energy, "Maintenance": maint, "Occupancy": occ, "Security": sec, "Cost": cst}
    if not any(parts.values()):
        raise SystemExit("No agent data could be read. Run the earlier milestones first.")
    rep = cost_data[0] if cost_data else None

    health, detail = health_scores(parts, as_of)
    ins = insights(collect_events(engine, rep, energy_items))
    fc = forecasts(engine, rep, as_of)
    rec, rnotes = recommendations(engine)

    for name, d in [("facility_health", health), ("facility_health_detail", detail), ("intel_insights", ins),
                    ("intel_forecasts", fc), ("intel_recommendations", rec)]:
        d.to_sql(name, engine, if_exists="replace", index=False)

    pd.set_option("display.width", 220, "display.max_columns", 30, "display.max_colwidth", 90)
    print(f"Facility Intelligence Engine | data up to {as_of:%d %b %Y}")
    print("\n=== Data sources ===")
    for x in notes + [f"Recommendations from -> " + ", ".join(rnotes)]:
        print("  -", x)
    print("\n=== Facility health score ===")
    for r in health.itertuples():
        flag = "  (partial: " + str(r.components_used) + " of 5 components)" if r.partial else ""
        print(f"{r.facility_name:18s} {r.overall_score}  {r.band}{flag}")
        print("   " + r.summary)
    print()
    print(detail.pivot(index="component", columns="facility_id", values="score").reindex(list(WEIGHTS)).to_string())
    print("\n=== Component facts ===")
    for r in detail[detail.score.notna()].itertuples():
        print(f"  {FAC[r.facility_id]:18s} {r.component:12s} {r.score:5.1f} {r.band:9s} {r.facts}")
    print(f"\n=== Cross-agent insights (days when 2+ agents raised problems): {len(ins)} ===")
    print(ins.head(6).to_string(index=False) if len(ins) else "  none")
    print("\n=== Forecasts (simple run-rate projections) ===")
    print(fc[["facility_id", "area", "metric", "value", "detail"]].to_string(index=False))
    print("\n=== Top recommendations ===")
    for fid in FAC:
        print(f" {FAC[fid]}")
        for r in rec[rec.facility_id == fid].head(5).itertuples():
            amt = f" | {cost_mod.inr(r.amount_rs)}" if pd.notna(r.amount_rs) and r.amount_rs > 0 else ""
            print(f"   {r.rank}. [{r.severity}] ({r.source_agent}) {r.title}{amt}")
    print("\nSaved: facility_health, facility_health_detail, intel_insights, intel_forecasts, intel_recommendations. Next: orchestrator.py")


if __name__ == "__main__":
    main()