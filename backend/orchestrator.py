"""
orchestrator.py  (Milestone 4 - Step 5)
Cross-agent orchestration with LangGraph. One run does, in order:

  refresh_analytics -> run_agents -> run_intelligence -> combine_alerts
        -> escalate -> create_tickets -> send_notifications -> save_and_report

  1. refreshes the analytics (occupancy, forecast, security rules, cost)
  2. runs the five agents (Energy, Maintenance, Occupancy, Security, Cost)
  3. runs the Facility Intelligence Engine (health scores)
  4. combines every agent's alerts into ONE table, facility_alerts (alerts never duplicate on re-run)
  5. escalates alerts nobody acknowledged (Critical: after 1 h -> Facility head, after 4 h -> Operations director;
     High: 8 h and 24 h; Medium: 72 h)
  6. creates tickets for Critical and High alerts (with a due time)
  7. sends notifications (email, SMS, Slack, Teams). Default is SIMULATE: nothing is sent, messages are only recorded.

Run:   python orchestrator.py --dry-run                 preview, writes and sends nothing
       python orchestrator.py                           full run
       python orchestrator.py --skip-refresh --skip-agents    only combine, escalate, ticket, notify (fast)
       python orchestrator.py --simulate-hours 5        pretend 5 hours passed (to show escalations)
       python orchestrator.py --ack 3 7                 acknowledge alerts 3 and 7 (stops their escalation)
       python orchestrator.py --resolve 3               mark alert 3 resolved

Saves: facility_alerts, tickets, alert_escalations, notification_outbox, orchestrator_runs, orchestrator_steps
"""
import argparse
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, TypedDict

import numpy as np
import pandas as pd
from langgraph.graph import END, START, StateGraph
from sqlalchemy import inspect

import cost as cost_mod
from agent_common import get_engine, new_run_id
from notify import Notifier

BASE = Path(__file__).resolve().parent
FAC = cost_mod.FACILITY_NAMES
REFRESH = [("Occupancy analytics", "occupancy.py"), ("Occupancy forecast", "occupancy_forecast.py"),
           ("Security rules", "security.py"), ("Cost analytics", "cost.py")]
AGENTS = [("Maintenance Agent", "maintenance_agent.py"), ("Occupancy Agent", "occupancy_agent.py"),
          ("Security Agent", "security_agent.py"), ("Cost Agent", "cost_agent.py")]
INTEL = [("Facility Intelligence Engine", "intelligence.py")]

SEV_RANK = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3, "Info": 4}
ESCALATION_RULES = {"Critical": [(1, 1), (2, 4)], "High": [(1, 8), (2, 24)], "Medium": [(1, 72)]}   # (level, hours unacknowledged)
ESCALATION_TO = {1: "Facility head", 2: "Operations director"}
TICKET_SLA_HOURS = {"Critical": 4, "High": 24}
TEAMS = {"maintenance": "Maintenance team", "security": "Security desk", "cost": "Finance team",
         "occupancy": "Facility operations", "energy": "Energy team"}
TICKET_TYPE = {"maintenance": "Maintenance", "security": "Security incident", "cost": "Finance review",
               "occupancy": "Space management", "energy": "Energy action"}
CHANNELS = {"Critical": ["email", "sms", "slack"], "High": ["email", "slack"]}
CONTENT = ["alert_uid", "source_agent", "facility_id", "alert_type", "severity", "title", "message", "recommended_action",
           "escalate_to", "evidence", "amount_rs", "event_time"]
STATE_COLS = ["alert_id", "status", "first_seen_at", "last_seen_at", "acknowledged_at", "escalation_level",
              "escalated_at", "ticket_id", "notified_at"]
TIME_COLS = ["event_time", "first_seen_at", "last_seen_at", "acknowledged_at", "escalated_at", "notified_at"]


class State(TypedDict, total=False):
    dry_run: bool
    skip_refresh: bool
    skip_agents: bool
    simulate_hours: float
    max_notify: int
    run_id: str
    started: Any
    now: Any
    now_eval: Any
    steps: list
    src_notes: list
    alerts: Any
    new_ids: list
    escalations: list
    tickets: list
    outbox: list
    deferred: int


def norm_sev(x):
    s = str(x).lower()
    if "crit" in s:
        return "Critical"
    if "high" in s or "urgent" in s or "emerg" in s:
        return "High"
    if "warn" in s or "med" in s:
        return "Medium"
    if "low" in s:
        return "Low"
    if "info" in s:
        return "Info"
    return "Medium"


def fmt_asset(a):
    """7.0 -> '7' (an integer column with a missing value turns into decimals); missing -> ''"""
    if a is None or (isinstance(a, float) and np.isnan(a)):
        return ""
    try:
        return str(int(float(a)))
    except (TypeError, ValueError):
        return str(a)


def parse_times(df):
    for c in TIME_COLS:
        if c in df.columns:
            df[c] = pd.to_datetime(df[c], errors="coerce").astype("datetime64[ns]")     # same precision everywhere
    return df


def table_count(engine, table):
    if not inspect(engine).has_table(table):
        return None
    return int(pd.read_sql(f"SELECT COUNT(*) AS n FROM {table}", engine)["n"].iloc[0])


def next_id(engine, table, col):
    if not inspect(engine).has_table(table):
        return 1
    v = pd.read_sql(f"SELECT MAX({col}) AS m FROM {table}", engine)["m"].iloc[0]
    return 1 if pd.isna(v) else int(v) + 1


# ------------------------------------------------------------------ running the other scripts
def run_script(file):
    path = BASE / file
    if not path.exists():
        return "skipped", f"{file} not found"
    t = time.time()
    try:
        env = {**__import__("os").environ, "PYTHONIOENCODING": "utf-8"}
        r = subprocess.run([sys.executable, str(path)], cwd=BASE, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=900, env=env)
        lines = [x for x in (r.stdout if r.returncode == 0 else r.stderr or r.stdout).splitlines() if x.strip()]
        plain = [x for x in lines if not x[0].isspace() and not x.startswith("[")]          # skip indented and alert lines
        pick = next((x for x in plain if "alerts" in x.lower() or "saved" in x.lower()), None)
        detail = (pick or (plain[-1] if plain else lines[-1] if lines else ""))[:110]
        return ("ok" if r.returncode == 0 else "failed"), detail, round(time.time() - t, 1)
    except Exception as e:
        return "failed", f"{type(e).__name__}: {str(e)[:80]}", round(time.time() - t, 1)


def run_energy():
    t = time.time()
    try:
        from agent import run_energy_agent
    except Exception as e:
        return "skipped", f"agent.py could not be imported ({type(e).__name__})", 0.0
    try:
        for fid in FAC:
            run_energy_agent(fid)
        return "ok", f"ran for {len(FAC)} facilities", round(time.time() - t, 1)
    except Exception as e:
        return "failed", f"{type(e).__name__}: {str(e)[:80]}", round(time.time() - t, 1)


def step_result(name, res):
    status, detail = res[0], res[1]
    return dict(step=name, status=status, seconds=res[2] if len(res) > 2 else 0.0, detail=detail)


# ------------------------------------------------------------------ reading every agent's alerts
def read_sources(engine):
    frames, notes = [], []
    insp = inspect(engine)
    for table, agent in [("occupancy_alerts", "occupancy"), ("security_alerts", "security"), ("cost_alerts", "cost")]:
        if not insp.has_table(table):
            notes.append(f"{table}: not found")
            continue
        d = pd.read_sql(f"SELECT * FROM {table}", engine)
        amt = d["amount_rs"].values if "amount_rs" in d.columns else np.nan
        frames.append(pd.DataFrame(dict(alert_uid=d.dedupe_key, source_agent=agent, facility_id=d.facility_id, alert_type=d.alert_type,
                                        severity=d.severity.map(norm_sev), title=d.title, message=d.message,
                                        recommended_action=d.recommended_action, escalate_to=d.escalate_to, evidence=d.evidence,
                                        amount_rs=amt, event_time=pd.to_datetime(d.event_time))))
        notes.append(f"{table}: {len(d)}")
    if insp.has_table("alerts"):                                   # Milestone 2 alerts (11 columns)
        d = pd.read_sql("SELECT * FROM alerts", engine)
        if {"facility_id", "alert_type", "severity", "title", "message"} <= set(d.columns):
            asset = [fmt_asset(a) for a in d["asset_id"]] if "asset_id" in d.columns else [""] * len(d)
            notify = d["notify"].fillna("").astype(str) if "notify" in d.columns else pd.Series([""] * len(d))
            when = pd.to_datetime(d["created_at"]) if "created_at" in d.columns else pd.NaT
            frames.append(pd.DataFrame(dict(
                alert_uid=["maint|%s|%s|%s|%s" % (f, a, t, ti) for f, a, t, ti in zip(d.facility_id, asset, d.alert_type, d.title)],
                source_agent="maintenance", facility_id=d.facility_id, alert_type=d.alert_type, severity=d.severity.map(norm_sev),
                title=d.title, message=d.message,
                recommended_action=["Review the maintenance work order for asset %s." % a if a != "" else "Review the maintenance work orders." for a in asset],
                escalate_to=[n if n.strip() else "Maintenance manager" for n in notify],
                evidence=["asset %s" % a if a != "" else "" for a in asset], amount_rs=np.nan, event_time=when)))
            notes.append(f"alerts (Milestone 2): {len(d)}")
        else:
            notes.append("alerts (Milestone 2): unexpected columns, skipped")
    else:
        notes.append("alerts (Milestone 2): not found")
    if insp.has_table("energy_recommendations"):
        try:
            d = pd.read_sql("SELECT facility_id, title, detail, priority, est_saving_rs, created_at FROM energy_recommendations", engine)
            frames.append(pd.DataFrame(dict(
                alert_uid=["energy|%s|%s" % (f, t) for f, t in zip(d.facility_id, d.title)], source_agent="energy", facility_id=d.facility_id,
                alert_type="energy_recommendation", severity=d.priority.map(norm_sev), title=d.title, message=d.detail,
                recommended_action="Approve and schedule this energy recommendation.", escalate_to="Energy team lead",
                evidence=["Energy Agent estimate" for _ in range(len(d))], amount_rs=d.est_saving_rs.values,
                event_time=pd.to_datetime(d.created_at, errors="coerce"))))
            notes.append(f"energy_recommendations: {len(d)}")
        except Exception as e:
            notes.append(f"energy_recommendations skipped ({type(e).__name__})")
    else:
        notes.append("energy_recommendations: not found")
    cur = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=CONTENT)
    cur = cur[cur.facility_id.isin(FAC.keys())]
    return cur[CONTENT], notes


def combine(cur, existing, now):
    cur = cur.drop_duplicates("alert_uid").reset_index(drop=True)
    if existing is None or existing.empty:
        merged, keep, start = cur.copy(), pd.DataFrame(columns=CONTENT + STATE_COLS), 1
        for c in STATE_COLS:
            merged[c] = None
    else:
        ex = parse_times(existing.copy())
        merged = cur.merge(ex[["alert_uid"] + STATE_COLS], on="alert_uid", how="left")
        keep, start = ex[~ex.alert_uid.isin(cur.alert_uid)], int(ex.alert_id.max()) + 1
    is_new = merged["alert_id"].isna()
    order = merged[is_new].assign(_r=merged[is_new].severity.map(SEV_RANK)).sort_values(["_r", "event_time"], ascending=[True, False]).index
    merged.loc[order, "alert_id"] = np.arange(start, start + len(order))
    merged.loc[is_new, "status"] = "open"
    merged.loc[is_new, "first_seen_at"] = now
    merged.loc[is_new, "escalation_level"] = 0
    merged["last_seen_at"] = now
    final = pd.concat([merged, keep], ignore_index=True)
    final["alert_id"] = final["alert_id"].astype(int)
    final["escalation_level"] = final["escalation_level"].fillna(0).astype(int)
    final = parse_times(final)
    return final.sort_values("alert_id").reset_index(drop=True), [int(i) for i in merged.loc[is_new, "alert_id"]]


# ------------------------------------------------------------------ nodes
def refresh_analytics(s: State):
    steps = []
    for name, f in REFRESH:
        steps.append(step_result(name, ("skipped", "dry run" if s["dry_run"] else "--skip-refresh") if (s["dry_run"] or s["skip_refresh"]) else run_script(f)))
    return {"steps": s.get("steps", []) + steps}


def run_agents(s: State):
    steps = []
    if s["dry_run"] or s["skip_agents"]:
        why = "dry run" if s["dry_run"] else "--skip-agents"
        steps = [step_result(n, ("skipped", why)) for n in ["Energy Agent"] + [a for a, _ in AGENTS]]
    else:
        engine = get_engine()
        steps.append(step_result("Energy Agent", run_energy()))
        for n, f in AGENTS:
            before = {t: table_count(engine, t) for t in ("work_orders", "alerts")} if n == "Maintenance Agent" else None
            res = step_result(n, run_script(f))
            if before is not None:                      # safety check: does the Maintenance Agent add duplicates when re-run?
                after = {t: table_count(engine, t) for t in before}
                grown = [f"{t} {before[t]} -> {after[t]}" for t in before if before[t] is not None and after[t] is not None and after[t] > before[t]]
                if grown:
                    res["detail"] += " | WARNING rows grew: " + ", ".join(grown) + " (it may be adding duplicates)"
            steps.append(res)
    return {"steps": s["steps"] + steps}


def run_intelligence(s: State):
    skip = s["dry_run"] or s["skip_agents"]
    steps = [step_result(n, ("skipped", "dry run" if s["dry_run"] else "--skip-agents") if skip else run_script(f)) for n, f in INTEL]
    return {"steps": s["steps"] + steps}


def combine_alerts(s: State):
    engine = get_engine()
    cur, notes = read_sources(engine)
    existing = pd.read_sql("SELECT * FROM facility_alerts", engine) if inspect(engine).has_table("facility_alerts") else None
    final, new_ids = combine(cur, existing, s["now"])
    return {"alerts": final, "new_ids": new_ids, "src_notes": notes}


def escalate(s: State):
    final, esc = s["alerts"].copy(), []
    for i, r in final[final.status.isin(["open", "escalated"])].iterrows():
        rules = ESCALATION_RULES.get(r.severity)
        if not rules or pd.isna(r.first_seen_at):
            continue
        age = (s["now_eval"] - r.first_seen_at).total_seconds() / 3600
        level = int(r.escalation_level)
        target = max([lv for lv, h in rules if age >= h], default=0)
        for lv in range(level + 1, target + 1):
            esc.append(dict(alert_id=int(r.alert_id), level=lv, to_role=ESCALATION_TO[lv], escalated_at=s["now_eval"],
                            reason=f"{r.severity} alert not acknowledged after {age:.1f} hours"))
        if target > level:
            final.at[i, "escalation_level"], final.at[i, "escalated_at"], final.at[i, "status"] = target, s["now_eval"], "escalated"
    return {"alerts": final, "escalations": esc}


def create_tickets(s: State):
    final, tickets = s["alerts"].copy(), []
    engine = get_engine()
    n = 1
    if inspect(engine).has_table("tickets"):
        ids = pd.read_sql("SELECT ticket_id FROM tickets", engine)["ticket_id"]
        n = int(ids.str.replace("TKT-", "", regex=False).astype(int).max()) + 1 if len(ids) else 1
    final["ticket_id"] = final["ticket_id"].astype(object)
    for i, r in final[final.severity.isin(["Critical", "High"]) & final.ticket_id.isna() & (final.status != "resolved")].iterrows():
        tid = f"TKT-{n:04d}"
        n += 1
        tickets.append(dict(ticket_id=tid, alert_id=int(r.alert_id), facility_id=int(r.facility_id), ticket_type=TICKET_TYPE[r.source_agent],
                            priority=r.severity, title=r.title, description=f"{r.message} Action: {r.recommended_action}",
                            assigned_team=TEAMS[r.source_agent], status="open", created_at=s["now"],
                            due_at=s["now"] + timedelta(hours=TICKET_SLA_HOURS[r.severity])))
        final.at[i, "ticket_id"] = tid
    return {"alerts": final, "tickets": tickets}


def alert_text(r, prefix=""):
    amt = f"\nAmount: {cost_mod.inr(r.amount_rs)}" if pd.notna(r.amount_rs) and r.amount_rs > 0 else ""
    tk = f"\nTicket: {r.ticket_id}" if isinstance(r.ticket_id, str) else ""
    subject = f"{prefix}[{r.severity}] {r.title} ({FAC[int(r.facility_id)]})"
    body = (f"{r.message}\nAction: {r.recommended_action}\nTo: {r.escalate_to}\nEvidence: {r.evidence}{amt}{tk}\nAlert ID: {r.alert_id}")
    return subject, body


def send_notifications(s: State):
    nt, final, out = Notifier(), s["alerts"].copy(), []
    extra = ["teams"] if nt.teams_configured else []
    by_id = final.set_index("alert_id")
    new = set(s["new_ids"])
    due = final[final.notified_at.isna() & final.severity.isin(CHANNELS) & final.status.isin(["open", "escalated"])]
    due = due.assign(_r=due.severity.map(SEV_RANK), _a=due.amount_rs.fillna(0)).sort_values(["_r", "_a"], ascending=[True, False])
    chosen = due.head(s["max_notify"])
    plan = []
    for r in chosen.itertuples():
        sub, body = alert_text(r)
        plan += [(int(r.alert_id), ch, sub, body, "alert") for ch in CHANNELS[r.severity] + extra]
    for e in s["escalations"]:
        r = by_id.loc[e["alert_id"]].copy()
        r["alert_id"] = e["alert_id"]
        sub, body = alert_text(r, prefix=f"ESCALATION level {e['level']} to {e['to_role']}: ")
        plan += [(e["alert_id"], ch, sub, body + f"\nReason: {e['reason']}", "escalation") for ch in ["email", "slack"] + (["sms"] if e["level"] >= 2 else []) + extra]
    if new:
        n = final[final.alert_id.isin(new)]
        c = n.severity.value_counts()
        top = n.assign(_r=n.severity.map(SEV_RANK)).sort_values("_r").head(3).title.tolist()
        body = ("New alerts this run: " + ", ".join(f"{int(c[k])} {k}" for k in SEV_RANK if k in c) + "\nTop: " + "; ".join(top))
        plan += [(0, ch, f"Facility alert digest: {len(new)} new alerts", body, "digest") for ch in ["email", "slack"] + extra]
    done = {}
    for aid, ch, sub, body, kind in plan:
        if s["dry_run"]:
            status, detail, who = "would send", "dry run", nt.recipient(ch)
        else:
            status, detail, who = nt.send(ch, sub, body)
        out.append(dict(alert_id=aid, channel=ch, kind=kind, recipient=who, subject=sub, body=body, status=status, detail=detail, created_at=s["now"]))
        if kind == "alert" and status != "failed":
            done[aid] = True
    for aid in done:
        final.loc[final.alert_id == aid, "notified_at"] = s["now"]
    return {"alerts": final, "outbox": out, "deferred": max(len(due) - len(chosen), 0)}


def save_and_report(s: State):
    engine, f = get_engine(), s["alerts"]
    run_row = dict(run_id=s["run_id"], started_at=s["started"], finished_at=datetime.now(), mode=Notifier().mode,
                   steps_ok=sum(x["status"] == "ok" for x in s["steps"]), steps_failed=sum(x["status"] == "failed" for x in s["steps"]),
                   new_alerts=len(s["new_ids"]), tickets_created=len(s["tickets"]), escalations=len(s["escalations"]),
                   notifications=len(s["outbox"]))
    if not s["dry_run"]:
        f.to_sql("facility_alerts", engine, if_exists="replace", index=False)
        if s["tickets"]:
            pd.DataFrame(s["tickets"]).to_sql("tickets", engine, if_exists="append", index=False)
        if s["escalations"]:
            e = pd.DataFrame(s["escalations"])
            e.insert(0, "escalation_id", np.arange(next_id(engine, "alert_escalations", "escalation_id"), next_id(engine, "alert_escalations", "escalation_id") + len(e)))
            e.to_sql("alert_escalations", engine, if_exists="append", index=False)
        if s["outbox"]:
            o = pd.DataFrame(s["outbox"])
            o.insert(0, "notification_id", np.arange(next_id(engine, "notification_outbox", "notification_id"), next_id(engine, "notification_outbox", "notification_id") + len(o)))
            o.to_sql("notification_outbox", engine, if_exists="append", index=False)
        pd.DataFrame([dict(run_id=s["run_id"], **x) for x in s["steps"]]).to_sql("orchestrator_steps", engine, if_exists="append", index=False)
        pd.DataFrame([run_row]).to_sql("orchestrator_runs", engine, if_exists="append", index=False)

    pd.set_option("display.width", 200, "display.max_columns", 20)
    tag = " (DRY RUN: nothing saved or sent)" if s["dry_run"] else ""
    print(f"\nOrchestrator{tag} | mode: {run_row['mode']} | clock for escalation: +{s['simulate_hours']:g} h")
    print("\n=== Steps ===")
    for x in s["steps"]:
        print(f"  {x['status']:8s} {x['step']:30s} {x['seconds']:>6}s  {x['detail']}")
    print("\n=== Alert sources ===\n  " + "; ".join(s["src_notes"]))
    print(f"\n=== Combined alerts: {len(f)} in total, {len(s['new_ids'])} new this run ===")
    print(f.groupby(["source_agent", "severity"]).size().unstack(fill_value=0).reindex(columns=[k for k in SEV_RANK if k in f.severity.values]).to_string())
    print(f"\nStatus: {f.status.value_counts().to_dict()}")
    print(f"Tickets created this run: {len(s['tickets'])}")
    for t in s["tickets"][:4]:
        print(f"  {t['ticket_id']} [{t['priority']}] {t['ticket_type']} -> {t['assigned_team']}: {t['title']} (due {t['due_at']:%d %b %H:%M})")
    print(f"Escalations this run: {len(s['escalations'])}")
    for e in s["escalations"][:4]:
        r = f.set_index("alert_id").loc[e["alert_id"]]
        print(f"  alert {e['alert_id']} -> {e['to_role']} (level {e['level']}): {r.title}")
    ob = pd.DataFrame(s["outbox"])
    print(f"Notifications this run: {len(ob)}" + (f" | deferred to the next run (cap of {s['max_notify']} alerts): {s['deferred']}" if s["deferred"] else ""))
    if len(ob):
        print(ob.groupby(["channel", "status"]).size().unstack(fill_value=0).to_string())
        print("Example message:\n  " + ob.iloc[0].subject + "\n  " + ob.iloc[0].body.replace("\n", "\n  "))
    return {}


def build_graph():
    g = StateGraph(State)
    nodes = [("refresh_analytics", refresh_analytics), ("run_agents", run_agents), ("run_intelligence", run_intelligence),
             ("combine_alerts", combine_alerts), ("escalate", escalate), ("create_tickets", create_tickets),
             ("send_notifications", send_notifications), ("save_and_report", save_and_report)]
    for n, fn in nodes:
        g.add_node(n, fn)
    g.add_edge(START, nodes[0][0])
    for (a, _), (b, _) in zip(nodes, nodes[1:]):
        g.add_edge(a, b)
    g.add_edge(nodes[-1][0], END)
    return g.compile()


def change_status(ids, status):
    engine = get_engine()
    if not inspect(engine).has_table("facility_alerts"):
        raise SystemExit("facility_alerts does not exist yet. Run python orchestrator.py first.")
    df = parse_times(pd.read_sql("SELECT * FROM facility_alerts", engine))
    missing = [i for i in ids if i not in set(df.alert_id)]
    if missing:
        raise SystemExit(f"No such alert id: {missing}")
    m = df.alert_id.isin(ids)
    df.loc[m, "status"] = status
    df.loc[m, "acknowledged_at"] = datetime.now()
    df.to_sql("facility_alerts", engine, if_exists="replace", index=False)
    for r in df[m].itertuples():
        print(f"alert {r.alert_id} -> {status}: {r.title} ({FAC[int(r.facility_id)]})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="preview: write and send nothing, run no other scripts")
    ap.add_argument("--skip-refresh", action="store_true", help="do not re-run the analytics scripts")
    ap.add_argument("--skip-agents", action="store_true", help="do not re-run the agents and the intelligence engine")
    ap.add_argument("--simulate-hours", type=float, default=0.0, help="pretend this many hours passed (to show escalation)")
    ap.add_argument("--max-notify", type=int, default=15, help="most individual alerts to notify per run")
    ap.add_argument("--ack", type=int, nargs="+", help="acknowledge alert ids")
    ap.add_argument("--resolve", type=int, nargs="+", help="mark alert ids resolved")
    a = ap.parse_args()
    if a.ack or a.resolve:
        if a.ack:
            change_status(a.ack, "acknowledged")
        if a.resolve:
            change_status(a.resolve, "resolved")
        return
    now = datetime.now()
    build_graph().invoke(dict(dry_run=a.dry_run, skip_refresh=a.skip_refresh, skip_agents=a.skip_agents, simulate_hours=a.simulate_hours,
                              max_notify=a.max_notify, run_id=new_run_id("orchestrator"), started=now, now=now,
                              now_eval=now + timedelta(hours=a.simulate_hours), steps=[], src_notes=[], new_ids=[],
                              escalations=[], tickets=[], outbox=[], deferred=0))


if __name__ == "__main__":
    main()