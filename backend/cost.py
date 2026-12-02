"""
cost.py  (Milestone 4 - Step 2)
Cost analytics and savings opportunities, read from the database.

RULES (written down BEFORE grading against the answer key):
  underused_contract   : a vendor used less than 70% of the paid hours in at least 2 of the 3 months
  duplicate_invoice    : same contract, same month and same amount invoiced again (keep the first one)
  rate_above_contract  : billed rate more than 10% above the agreed contract rate
  budget_overrun       : a monthly category spend more than 10% over its budget
  emergency_premium    : emergency call-outs are billed at 2.5x the rate; if planned, about 60% of that cost is saved
  energy / space       : taken from the Energy Agent (energy_recommendations) and Occupancy Agent (underused zones)

Saves: cost_summary, cost_budget_status, vendor_performance, cost_opportunities, cost_roi, cost_eval_metrics
"""
import os
from pathlib import Path

import numpy as np
import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect

load_dotenv(Path(__file__).resolve().parent / ".env")

FACILITY_NAMES = {1: "Tech Park Block A", 2: "City Hospital"}
UNDERUSED_BELOW, UNDERUSED_MONTHS = 0.70, 2
RATE_ABOVE = 0.10
OVERRUN_ABOVE = 0.10
EMERGENCY_MULTIPLIER, PLANNED_SAVING_SHARE = 2.5, 0.60
PLATFORM_COST_PER_YEAR_RS = 600000      # ASSUMPTION (placeholder). Replace with the real running cost of the platform.
DATA_DAYS = 90
HIGH, MEDIUM = 100000, 30000
BUDGET_ACTIONS = {
    "Energy": "Check the Energy Agent's anomalies and recommendations for that month.",
    "Maintenance": "Review emergency call-outs and plan repairs early using the Maintenance Agent's predictions.",
    "Security Operations": "Review guard hours, overtime and CCTV monitoring hours.",
    "Administrative": "Review discretionary administrative spend and vendor hours.",
}


def inr(x):
    """Indian number format, e.g. 1214071 -> Rs 12,14,071"""
    s = f"{int(round(x)):d}"
    if len(s) <= 3:
        return "Rs " + s
    rest, parts = s[:-3], []
    while len(rest) > 2:
        parts.insert(0, rest[-2:])
        rest = rest[:-2]
    if rest:
        parts.insert(0, rest)
    return "Rs " + ",".join(parts + [s[-3:]])


# ------------------------------------------------------------------ load + check
def load(engine):
    rep = pd.read_sql("SELECT facility_id, category, amount, report_date FROM cost_reports", engine)
    bud = pd.read_sql("SELECT facility_id, category, budget_month, budget_amount FROM budgets", engine)
    con = pd.read_sql("SELECT * FROM vendor_contracts", engine)
    inv = pd.read_sql("SELECT * FROM vendor_invoices", engine)
    for d, cols in [(rep, ["report_date"]), (bud, ["budget_month"]), (inv, ["invoice_date", "invoice_month"])]:
        for c in cols:
            d[c] = pd.to_datetime(d[c]).astype("datetime64[ns]")        # needed for PostgreSQL data
    return rep, bud, con, inv


def validate(rep, bud, con, inv):
    problems = []
    if rep.empty or bud.empty or con.empty or inv.empty:
        problems.append("a cost table is empty")
        return problems
    if rep["amount"].isna().any() or (rep["amount"] < 0).any():
        problems.append("cost_reports has missing or negative amounts")
    if not set(inv["contract_id"]) <= set(con["contract_id"]):
        problems.append("vendor_invoices refers to unknown contracts")
    if (inv["amount"] < 0).any():
        problems.append("vendor_invoices has negative amounts")
    return problems


# ------------------------------------------------------------------ summaries
def cost_summary(rep, bud):
    t = rep.groupby(["facility_id", "category"])["amount"].sum().unstack(fill_value=0)
    out = pd.DataFrame({"facility_id": t.index, "total_cost": t.sum(axis=1).round(2).values})
    for c in t.columns:
        out[c.lower().replace(" ", "_") + "_cost"] = t[c].round(2).values
    out["energy_share_pct"] = (t["Energy"] / t.sum(axis=1) * 100).round(1).values
    out["cost_per_day"] = (out["total_cost"] / DATA_DAYS).round(0)
    out["budget_total"] = bud.groupby("facility_id")["budget_amount"].sum().reindex(out.facility_id).round(2).values
    out["variance_pct"] = ((out["total_cost"] / out["budget_total"] - 1) * 100).round(1)
    out.insert(1, "facility_name", out["facility_id"].map(FACILITY_NAMES))
    return out


def budget_status(rep, bud):
    r = rep.assign(budget_month=rep["report_date"].dt.to_period("M").dt.to_timestamp()).astype({"budget_month": "datetime64[ns]"})
    act = r.groupby(["facility_id", "category", "budget_month"], as_index=False)["amount"].sum().rename(columns={"amount": "actual"})
    m = bud.merge(act, on=["facility_id", "category", "budget_month"], how="left")
    m["actual"] = m["actual"].fillna(0).round(2)
    m["variance"] = (m["actual"] - m["budget_amount"]).round(2)
    m["variance_pct"] = (m["variance"] / m["budget_amount"] * 100).round(1)
    m["status"] = np.where(m["variance_pct"] > OVERRUN_ABOVE * 100, "Over budget",
                           np.where(m["variance_pct"] > 0, "Slightly over", "Within budget"))
    return m.sort_values(["facility_id", "category", "budget_month"]).reset_index(drop=True)


# ------------------------------------------------------------------ opportunity rules
def rule_duplicates(inv):
    rec = inv[inv.invoice_type == "Recurring"].sort_values(["invoice_date", "invoice_id"])
    first = rec.drop_duplicates(["contract_id", "invoice_month", "amount"], keep="first")[["contract_id", "invoice_month", "amount", "invoice_id"]]
    dups = rec[rec.duplicated(["contract_id", "invoice_month", "amount"], keep="first")]
    return dups.merge(first, on=["contract_id", "invoice_month", "amount"], suffixes=("", "_orig"))


def rule_rates(inv, con, dup_ids):
    rec = inv[(inv.invoice_type == "Recurring") & (~inv.invoice_id.isin(dup_ids))]
    m = rec.merge(con[["contract_id", "contract_rate_per_hour"]], on="contract_id")
    return m[m.rate_per_hour > m.contract_rate_per_hour * (1 + RATE_ABOVE)]


def rule_underused(inv, con, dup_ids):
    rec = inv[(inv.invoice_type == "Recurring") & (~inv.invoice_id.isin(dup_ids))].copy()
    rec["util"] = rec["hours_used"] / rec["contracted_hours"]
    rec["unused_cost"] = ((rec["contracted_hours"] - rec["hours_used"]).clip(lower=0) * rec["rate_per_hour"])
    g = rec.groupby("contract_id").agg(months=("util", "size"), low_months=("util", lambda s: int((s < UNDERUSED_BELOW).sum())),
                                       avg_util=("util", "mean"), avg_used=("hours_used", "mean"),
                                       waste=("unused_cost", "sum")).reset_index()
    return g[g.low_months >= UNDERUSED_MONTHS].merge(con, on="contract_id")


def priority(amount):
    return "High" if amount >= HIGH else "Medium" if amount >= MEDIUM else "Low"


def find_opportunities(rep, bud_status, con, inv):
    rows = []
    fac = FACILITY_NAMES
    dups = rule_duplicates(inv)
    for r in dups.itertuples():
        rows.append(dict(facility_id=r.facility_id, opportunity_type="duplicate_invoice", kind="recoverable", category=r.category,
                         vendor_name=r.vendor_name, contract_id=r.contract_id, invoice_id=r.invoice_id, period_start=r.invoice_month,
                         amount_rs=float(r.amount), annual_projection_rs=None, confidence="Measured",
                         description=f"Invoice #{r.invoice_id} from {r.vendor_name} ({r.service}) at {fac[r.facility_id]} repeats invoice #{r.invoice_id_orig}: same month, same amount ({inr(r.amount)}).",
                         recommended_action="Ask the vendor for a credit note or refund, and block payment of repeat invoices.", priority=priority(r.amount)))
    for r in rule_rates(inv, con, set(dups.invoice_id)).itertuples():
        over = (r.rate_per_hour - r.contract_rate_per_hour) * r.hours_billed
        rows.append(dict(facility_id=r.facility_id, opportunity_type="rate_above_contract", kind="recoverable", category=r.category,
                         vendor_name=r.vendor_name, contract_id=r.contract_id, invoice_id=r.invoice_id, period_start=r.invoice_month,
                         amount_rs=float(round(over, 2)), annual_projection_rs=None, confidence="Measured",
                         description=f"{r.vendor_name} billed Rs {r.rate_per_hour:.0f}/h against the agreed Rs {r.contract_rate_per_hour:.0f}/h for {r.service} at {fac[r.facility_id]} in {r.invoice_month:%b %Y}.",
                         recommended_action="Dispute the invoice and recover the overcharge.", priority=priority(over)))
    for r in rule_underused(inv, con, set(dups.invoice_id)).itertuples():
        rows.append(dict(facility_id=r.facility_id, opportunity_type="underused_contract", kind="waste", category=r.category,
                         vendor_name=r.vendor_name, contract_id=r.contract_id, invoice_id=None, period_start=inv.invoice_month.min(),
                         amount_rs=float(round(r.waste, 2)), annual_projection_rs=float(round(r.waste / r.months * 12, 2)), confidence="Measured",
                         description=f"{r.vendor_name} ({r.service}) at {fac[r.facility_id]}: only {r.avg_util * 100:.0f}% of the {r.contracted_hours_per_month} paid hours per month were used. Unused hours cost {inr(r.waste)} over {r.months} months.",
                         recommended_action=f"Renegotiate the contract down to about {int(round(r.avg_used / 5.0) * 5)} hours per month.", priority=priority(r.waste)))
    for r in bud_status[bud_status.status == "Over budget"].itertuples():
        rows.append(dict(facility_id=r.facility_id, opportunity_type="budget_overrun", kind="overspend", category=r.category,
                         vendor_name=None, contract_id=None, invoice_id=None, period_start=r.budget_month,
                         amount_rs=float(r.variance), annual_projection_rs=None, confidence="Measured",
                         description=f"{r.category} at {fac[r.facility_id]} spent {inr(r.actual)} against a budget of {inr(r.budget_amount)} in {r.budget_month:%b %Y} ({r.variance_pct:.0f}% over).",
                         recommended_action=BUDGET_ACTIONS.get(r.category, "Review the spend."), priority="High" if r.variance_pct >= 15 else "Medium"))
    em = inv[inv.invoice_type == "Emergency"].groupby("facility_id").agg(n=("invoice_id", "size"), total=("amount", "sum")).reset_index()
    for r in em.itertuples():
        saving = r.total * PLANNED_SAVING_SHARE
        rows.append(dict(facility_id=r.facility_id, opportunity_type="emergency_premium", kind="estimate", category="Maintenance",
                         vendor_name=None, contract_id=None, invoice_id=None, period_start=inv.invoice_month.min(),
                         amount_rs=float(round(saving, 2)), annual_projection_rs=float(round(saving * 365 / DATA_DAYS, 2)), confidence="Estimate",
                         description=f"{r.n} emergency call-outs at {fac[r.facility_id]} cost {inr(r.total)}, billed at {EMERGENCY_MULTIPLIER} times the normal rate. Planned repairs would save about {inr(saving)}.",
                         recommended_action="Use the Maintenance Agent's failure predictions to plan these repairs before they break.", priority=priority(saving)))
    return pd.DataFrame(rows)


def cross_agent_opportunities(engine):
    """Savings found by the other agents. Skipped quietly if their tables are not there."""
    rows, notes = [], []
    insp = inspect(engine)
    if insp.has_table("energy_recommendations"):
        try:
            e = pd.read_sql("SELECT facility_id, est_saving_rs FROM energy_recommendations", engine)
            for fid, g in e.groupby("facility_id"):
                tot = float(g["est_saving_rs"].fillna(0).sum())
                if tot > 0 and fid in FACILITY_NAMES:
                    rows.append(dict(facility_id=int(fid), opportunity_type="energy_recommendations", kind="estimate", category="Energy",
                                     vendor_name=None, contract_id=None, invoice_id=None, period_start=None, amount_rs=round(tot, 2),
                                     annual_projection_rs=None, confidence="Estimate",
                                     description=f"The Energy Agent's {len(g)} recommendations for {FACILITY_NAMES[int(fid)]} are worth about {inr(tot)} (its own estimate).",
                                     recommended_action="Approve and schedule the Energy Agent's recommendations.", priority=priority(tot)))
            notes.append(f"energy_recommendations: {len(e)} rows used")
        except Exception as ex:
            notes.append(f"energy_recommendations skipped ({type(ex).__name__})")
    else:
        notes.append("energy_recommendations table not found, skipped")
    if insp.has_table("occupancy_zone_summary"):
        z = pd.read_sql("SELECT facility_id, zone, busy_hours_utilization FROM occupancy_zone_summary WHERE status = 'Underused'", engine)
        for r in z.itertuples():
            rows.append(dict(facility_id=int(r.facility_id), opportunity_type="underused_space", kind="qualitative", category="Energy",
                             vendor_name=None, contract_id=None, invoice_id=None, period_start=None, amount_rs=None,
                             annual_projection_rs=None, confidence="Not estimated",
                             description=f"{r.zone} at {FACILITY_NAMES[int(r.facility_id)]} is only {r.busy_hours_utilization:.0f}% full in busy hours (Occupancy Agent).",
                             recommended_action="Share or repurpose the space and reduce its heating, cooling and lighting.", priority="Low"))
        notes.append(f"occupancy_zone_summary: {len(z)} underused zone(s)")
    else:
        notes.append("occupancy_zone_summary table not found, skipped")
    return pd.DataFrame(rows), notes


def vendor_performance(con, inv, opps):
    rec = inv[inv.invoice_type == "Recurring"]
    flagged = {t: set(opps[opps.opportunity_type == t].contract_id.dropna().astype(int)) for t in ("underused_contract", "rate_above_contract", "duplicate_invoice")}
    first = rec.sort_values("invoice_date").drop_duplicates(["contract_id", "invoice_month"])
    rows = []
    for c in con.itertuples():
        s = first[first.contract_id == c.contract_id]
        allinv = inv[inv.contract_id == c.contract_id]
        status = ("Underused" if c.contract_id in flagged["underused_contract"] else "Billed above rate" if c.contract_id in flagged["rate_above_contract"]
                  else "Duplicate invoice" if c.contract_id in flagged["duplicate_invoice"] else "OK")
        rows.append(dict(contract_id=c.contract_id, facility_id=c.facility_id, vendor_name=c.vendor_name, category=c.category, service=c.service,
                         contracted_hours_per_month=c.contracted_hours_per_month, avg_hours_used=round(float(s.hours_used.mean()), 1),
                         utilization_pct=round(float((s.hours_used / s.contracted_hours).mean() * 100), 1),
                         agreed_rate=c.contract_rate_per_hour, total_paid=round(float(allinv.amount.sum()), 2),
                         emergency_paid=round(float(allinv[allinv.invoice_type == "Emergency"].amount.sum()), 2), status=status))
    return pd.DataFrame(rows)


def roi_report(opps):
    rows = []
    for fid, name in list(FACILITY_NAMES.items()) + [(0, "Both facilities")]:
        o = opps if fid == 0 else opps[opps.facility_id == fid]
        one_time = float(o[o.opportunity_type.isin(["duplicate_invoice", "rate_above_contract"])].amount_rs.sum())
        run_rate = float(o[o.opportunity_type == "underused_contract"].annual_projection_rs.sum())
        est = float(o[o.kind == "estimate"].amount_rs.sum())
        rows.append(dict(facility_id=fid, facility_name=name, one_time_recovery_rs=round(one_time, 2),
                         yearly_run_rate_saving_rs=round(run_rate, 2), estimated_other_rs=round(est, 2),
                         measured_year1_rs=round(one_time + run_rate, 2)))
    r = pd.DataFrame(rows)
    both = r[r.facility_id == 0].iloc[0]
    cost = PLATFORM_COST_PER_YEAR_RS
    r["assumed_platform_cost_rs"] = np.where(r.facility_id == 0, cost, np.nan)
    r["roi_pct"] = np.where(r.facility_id == 0, round((both.measured_year1_rs - cost) / cost * 100, 1), np.nan)
    r["payback_months"] = np.where(r.facility_id == 0, round(cost / (both.measured_year1_rs / 12), 1) if both.measured_year1_rs else np.nan, np.nan)
    return r


# ------------------------------------------------------------------ grading
def grade(opps, key):
    def same(t, e, k):
        if t == "duplicate_invoice" or t == "rate_above_contract":
            return e.invoice_id == k.invoice_id
        if t == "underused_contract":
            return e.contract_id == k.contract_id
        return e.facility_id == k.facility_id and e.category == k.category and pd.Timestamp(e.period_start) == pd.Timestamp(k.period_start)
    rows = []
    for t in sorted(key.scenario_type.unique()):
        k = key[key.scenario_type == t]
        e = opps[opps.opportunity_type == t]
        found = sum(any(same(t, er, kr) for er in e.itertuples()) for kr in k.itertuples())
        tp = sum(any(same(t, er, kr) for kr in k.itertuples()) for er in e.itertuples())
        rows.append(dict(opportunity_type=t, planted=len(k), detected=len(e), found=found, false_alarms=len(e) - tp,
                         recall_pct=round(100 * found / len(k), 1), precision_pct=round(100 * tp / len(e), 1) if len(e) else 0.0,
                         planted_waste_rs=round(float(k.est_waste_rs.sum()), 0), found_waste_rs=round(float(e.amount_rs.sum()), 0)))
    res = pd.DataFrame(rows)
    p, d, f, fa = res.planted.sum(), res.detected.sum(), res.found.sum(), res.false_alarms.sum()
    res.loc[len(res)] = dict(opportunity_type="ALL", planted=p, detected=d, found=f, false_alarms=fa, recall_pct=round(100 * f / p, 1),
                             precision_pct=round(100 * (d - fa) / d, 1) if d else 0.0, planted_waste_rs=res.planted_waste_rs.sum(),
                             found_waste_rs=res.found_waste_rs.sum())
    return res


# ------------------------------------------------------------------ main
def main():
    url = os.getenv("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL not found. Check backend/.env")
    engine = create_engine(url)
    rep, bud, con, inv = load(engine)
    problems = validate(rep, bud, con, inv)
    if problems:
        raise SystemExit("Data check failed: " + "; ".join(problems))
    print(f"Data OK: {len(rep):,} daily cost rows, {len(con)} contracts, {len(inv)} invoices")

    summ = cost_summary(rep, bud)
    bs = budget_status(rep, bud)
    opps = find_opportunities(rep, bs, con, inv)
    cross, notes = cross_agent_opportunities(engine)
    opps = pd.concat([opps, cross], ignore_index=True)
    opps["_p"] = opps["priority"].map({"High": 0, "Medium": 1, "Low": 2})
    opps = opps.sort_values(["_p", "amount_rs"], ascending=[True, False], na_position="last").drop(columns="_p").reset_index(drop=True)
    opps.insert(0, "opportunity_id", np.arange(1, len(opps) + 1))
    perf = vendor_performance(con, inv, opps)
    roi = roi_report(opps)
    key = pd.read_sql("SELECT * FROM cost_scenarios", engine)
    key["period_start"] = pd.to_datetime(key["period_start"]).astype("datetime64[ns]")
    res = grade(opps, key)

    for name, d in [("cost_summary", summ), ("cost_budget_status", bs), ("vendor_performance", perf), ("cost_opportunities", opps),
                    ("cost_roi", roi), ("cost_eval_metrics", res)]:
        d.to_sql(name, engine, if_exists="replace", index=False)

    pd.set_option("display.width", 220, "display.max_columns", 30)
    print("\n=== Spend over 90 days ===")
    for r in summ.itertuples():
        print(f"{r.facility_name:18s} total {inr(r.total_cost)} | per day {inr(r.cost_per_day)} | energy {r.energy_share_pct}% | vs budget {r.variance_pct:+.1f}%")
    print("\n=== Budget compliance (over budget by more than 10%) ===")
    ob = bs[bs.status == "Over budget"]
    print(ob[["facility_id", "category", "budget_month", "budget_amount", "actual", "variance_pct"]].to_string(index=False))
    print(f"Lines within budget or slightly over: {len(bs) - len(ob)} of {len(bs)}")
    print("\n=== Savings opportunities ===")
    kinds = opps.groupby(["opportunity_type", "kind"]).agg(count=("opportunity_id", "size"), amount_rs=("amount_rs", "sum")).round(0)
    print(kinds.to_string())
    print("\nTop opportunities:")
    for r in opps.head(5).itertuples():
        print(f"  [{r.priority:6s}] {r.opportunity_type}: {r.description}")
    print("\n=== Other agents ===", "; ".join(notes))
    print("\n=== Vendor contracts that need attention ===")
    print(perf[perf.status != "OK"][["facility_id", "vendor_name", "service", "utilization_pct", "status"]].to_string(index=False))
    print("\n=== ROI report (platform cost is an ASSUMPTION of " + inr(PLATFORM_COST_PER_YEAR_RS) + " per year) ===")
    print(roi[["facility_name", "one_time_recovery_rs", "yearly_run_rate_saving_rs", "estimated_other_rs", "measured_year1_rs", "roi_pct", "payback_months"]].to_string(index=False))
    print("\n=== Check against planted answer key ===")
    print(res.to_string(index=False))
    print("\nSaved: cost_summary, cost_budget_status, vendor_performance, cost_opportunities, cost_roi, cost_eval_metrics. Next: cost_agent.py")


if __name__ == "__main__":
    main()