"""
cost_agent.py  (Milestone 4 - Step 3)
Cost Optimization Agent built with LangGraph. Steps (nodes):
  load_data -> validate_data -> analyze -> find_opportunities -> build_alerts
            -> reword -> save                          (stops early if the data is bad)

It uses the rules in cost.py, turns every saving opportunity into an alert with a recommended
action, and saves them to cost_alerts. Claude only writes wording; amounts, priorities and actions
come from the rules (a rule-based text is used if Claude is not available).

Run:  python cost_agent.py --dry-run     (shows alerts, saves nothing)
      python cost_agent.py               (saves to cost_alerts + m3_agent_runs)
"""
import argparse
from datetime import datetime
from typing import Any, TypedDict

import pandas as pd
from langgraph.graph import END, START, StateGraph

import cost as cost_mod
from agent_common import SAVE_COLS, SEVERITY_RANK, get_engine, llm_reword, log_run, new_run_id, save_alerts

TABLE = "cost_alerts"
COLS = SAVE_COLS + ["amount_rs"]
ESCALATE = {"High": "Finance head + facility manager (within 1 day)", "Medium": "Facility manager (this week)",
            "Low": "Facility manager (monthly review)", "Info": "Facility manager (monthly review)"}
TITLES = {
    "duplicate_invoice": "Duplicate invoice", "rate_above_contract": "Overcharge", "underused_contract": "Unused contract hours",
    "budget_overrun": "Budget overrun", "emergency_premium": "Emergency call-out premium",
    "energy_recommendations": "Energy savings waiting", "underused_space": "Underused space",
}


class State(TypedDict, total=False):
    dry_run: bool
    run_id: str
    started: Any
    rep: Any
    bud: Any
    con: Any
    inv: Any
    problems: list
    stop: bool
    summ: Any
    bs: Any
    data_end: Any
    opps: Any
    notes: list
    alerts: list
    used_llm: bool
    created: int
    skipped: int


# ------------------------------------------------------------------ nodes
def load_data(s: State):
    rep, bud, con, inv = cost_mod.load(get_engine())
    return {"rep": rep, "bud": bud, "con": con, "inv": inv}


def validate_data(s: State):
    problems = cost_mod.validate(s["rep"], s["bud"], s["con"], s["inv"])
    return {"problems": problems, "stop": bool(problems)}


def analyze(s: State):
    return {"summ": cost_mod.cost_summary(s["rep"], s["bud"]), "bs": cost_mod.budget_status(s["rep"], s["bud"]),
            "data_end": s["rep"]["report_date"].max()}


def find_opportunities(s: State):
    opps = cost_mod.find_opportunities(s["rep"], s["bs"], s["con"], s["inv"])
    cross, notes = cost_mod.cross_agent_opportunities(get_engine())
    opps = pd.concat([opps, cross], ignore_index=True)
    return {"opps": opps, "notes": notes}


def build_alerts(s: State):
    names = cost_mod.FACILITY_NAMES
    inv_dates = s["inv"].set_index("invoice_id")["invoice_date"]
    alerts = []
    for r in s["opps"].itertuples():
        severity = "Info" if r.kind == "qualitative" else r.priority
        if pd.notna(r.invoice_id):
            when = inv_dates.get(int(r.invoice_id), s["data_end"])
            ident = f"inv{int(r.invoice_id)}"
        elif pd.notna(r.period_start):
            when = r.period_start
            ident = f"c{int(r.contract_id)}" if pd.notna(r.contract_id) else r.category.replace(" ", "")
        else:
            when, ident = s["data_end"], r.category.replace(" ", "")
        subject = r.vendor_name if isinstance(r.vendor_name, str) else r.category
        amount = None if pd.isna(r.amount_rs) else float(r.amount_rs)
        evidence = (f"{r.confidence}: {cost_mod.inr(amount)}" if amount is not None else "not estimated")
        alerts.append(dict(
            facility_id=int(r.facility_id), alert_type=r.opportunity_type, severity=severity, event_time=pd.Timestamp(when),
            title=f"{TITLES.get(r.opportunity_type, r.opportunity_type)}: {subject}", message=r.description,
            recommended_action=r.recommended_action, escalate_to=ESCALATE[severity], evidence=evidence, amount=amount,
            key=f"cost|{int(r.facility_id)}|{r.opportunity_type}|{ident}|{pd.Timestamp(when):%Y%m}",
            facts=dict(facility=names[int(r.facility_id)], subject=subject, finding=r.description, action=r.recommended_action),
            must_include=[subject]))
    alerts.sort(key=lambda a: (SEVERITY_RANK[a["severity"]], -(a["amount"] or 0)))
    return {"alerts": alerts}


def reword(s: State):
    msgs, used = llm_reword(s["alerts"])
    for a, m in zip(s["alerts"], msgs):
        a["message"] = m
    return {"alerts": s["alerts"], "used_llm": used}


def totals(opps):
    def tot(kinds):
        return float(opps[opps.kind.isin(kinds)].amount_rs.fillna(0).sum())
    return dict(measured=tot(["recoverable", "waste"]), recoverable=tot(["recoverable"]), waste=tot(["waste"]),
                estimate=tot(["estimate"]), overspend=tot(["overspend"]))


def save(s: State):
    engine = get_engine()
    now = datetime.now()
    rows = [dict(facility_id=a["facility_id"], agent="cost", alert_type=a["alert_type"], severity=a["severity"],
                 event_time=a["event_time"], created_at=now, title=a["title"], message=a["message"],
                 recommended_action=a["recommended_action"], escalate_to=a["escalate_to"], evidence=a["evidence"],
                 status="open", run_id=s["run_id"], dedupe_key=a["key"], amount_rs=a["amount"]) for a in s["alerts"]]
    df = pd.DataFrame(rows, columns=COLS)
    created, skipped = save_alerts(engine, TABLE, df, s["dry_run"])
    t = totals(s["opps"])
    log_run(engine, s["run_id"], "cost", s["started"], "ok", created, skipped, s["used_llm"],
            f"opportunities={len(s['opps'])}, measured_savings_rs={t['measured']:.0f}, estimates_rs={t['estimate']:.0f}", s["dry_run"])
    return {"created": created, "skipped": skipped}


def report_stop(s: State):
    print("\nCost Agent STOPPED. The data failed the checks:")
    for p in s["problems"]:
        print("  -", p)
    if not s["dry_run"]:
        log_run(get_engine(), s["run_id"], "cost", s["started"], "stopped", 0, 0, False, "; ".join(s["problems"]), False)
    return {"created": 0, "skipped": 0, "alerts": []}


def route(s: State):
    return "stop" if s["stop"] else "go"


def build_graph():
    g = StateGraph(State)
    for name, fn in [("load_data", load_data), ("validate_data", validate_data), ("analyze", analyze),
                     ("find_opportunities", find_opportunities), ("build_alerts", build_alerts),
                     ("reword", reword), ("save", save), ("report_stop", report_stop)]:
        g.add_node(name, fn)
    g.add_edge(START, "load_data")
    g.add_edge("load_data", "validate_data")
    g.add_conditional_edges("validate_data", route, {"stop": "report_stop", "go": "analyze"})
    for a, b in [("analyze", "find_opportunities"), ("find_opportunities", "build_alerts"), ("build_alerts", "reword"),
                 ("reword", "save"), ("save", END), ("report_stop", END)]:
        g.add_edge(a, b)
    return g.compile()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="show alerts but save nothing")
    args = ap.parse_args()
    out = build_graph().invoke({"dry_run": args.dry_run, "started": datetime.now(), "run_id": new_run_id("cost")})
    if out.get("stop"):
        return
    t = totals(out["opps"])
    inr = cost_mod.inr
    verb = "would save" if args.dry_run else "saved new"
    print(f"\nCost Agent {'(DRY RUN) ' if args.dry_run else ''}finished. Cost data up to {out['data_end']:%d %b %Y}")
    print(f"Alerts: {len(out['alerts'])} | {verb}: {out['created']} | already existed: {out['skipped']} "
          f"| Claude wording: {'yes' if out['used_llm'] else 'no (rule-based text)'}")
    print(f"Measured savings found: {inr(t['measured'])} (claim back {inr(t['recoverable'])} + unused hours {inr(t['waste'])})")
    print(f"Estimated savings (other agents and emergency repairs): {inr(t['estimate'])} | Overspend against budget: {inr(t['overspend'])}")
    print("Other agents:", "; ".join(out["notes"]), "\n")
    for a in out["alerts"]:
        amt = f" | {inr(a['amount'])}" if a["amount"] is not None else ""
        print(f"[{a['severity']:6s}] {a['title']} ({cost_mod.FACILITY_NAMES[a['facility_id']]}){amt}")
        print(f"          {a['message']}")
        print(f"          Action: {a['recommended_action']}")
        print(f"          Escalate to: {a['escalate_to']}")


if __name__ == "__main__":
    main()