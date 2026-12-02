"""
generate_cost.py  (Milestone 4 - Step 1)
Creates SIMULATED cost data for the 2 facilities, over the same 90 days as the other milestones.
Saves CSV files to ../data/m4/  (seeded, so results are repeatable).

Tables:
  cost_reports      daily cost per facility and category (matches the project schema)
  budgets           monthly budget per facility and category
  vendor_contracts  18 contracts (vendor, service, contracted hours, agreed rate)
  vendor_invoices   monthly invoices + emergency call-outs
  cost_scenarios    ANSWER KEY of planted cost problems, used only for grading

Energy cost uses the Milestone 1 totals: Rs 12,14,071 (Tech Park) and Rs 19,43,726 (Hospital).
The other categories are sized so the split is about Energy 38%, Maintenance 25%,
Security Operations 18%, Administrative 19% (the split shown in the project document).
"""
import numpy as np
import pandas as pd
from pathlib import Path

SEED = 42
START = pd.Timestamp("2026-08-01")
DAYS = 90
END_DATE = START + pd.Timedelta(days=DAYS - 1)
OUT = Path(__file__).resolve().parent.parent / "data" / "m4"
rng = np.random.default_rng(SEED)

FACILITIES = {1: "Tech Park Block A", 2: "City Hospital"}
ENERGY_TOTAL = {1: 1214071.0, 2: 1943726.0}                      # Rs over 90 days, from Milestone 1
SHARE_VS_ENERGY = {"Maintenance": 25 / 38, "Security Operations": 18 / 38, "Administrative": 19 / 38}
MONTHS = [(m0, (min(m0 + pd.offsets.MonthEnd(0), END_DATE) - m0).days + 1) for m0 in pd.date_range("2026-08-01", periods=3, freq="MS")]

CONTRACTS = [  # facility_id, vendor, category, service, contracted hours per month, agreed rate per hour (Rs)
    (1, "CoolAir HVAC Services", "Maintenance", "HVAC maintenance", 120, 850),
    (1, "LiftTech Elevators", "Maintenance", "Elevator service", 40, 1100),
    (1, "PowerGrid Electricals", "Maintenance", "Electrical maintenance", 60, 700),
    (1, "SafeGuard Security", "Security Operations", "Guard staffing", 500, 200),
    (1, "CCTV Care Systems", "Security Operations", "CCTV monitoring", 100, 350),
    (1, "CleanPro Facilities", "Administrative", "Housekeeping", 400, 180),
    (1, "GreenScape Gardens", "Administrative", "Landscaping", 80, 300),
    (1, "OfficeServe Staffing", "Administrative", "Facility administration staff", 150, 300),
    (2, "CoolAir HVAC Services", "Maintenance", "HVAC maintenance", 200, 900),
    (2, "AquaFlow Plumbing", "Maintenance", "Medical gas and plumbing", 60, 1000),
    (2, "LiftTech Elevators", "Maintenance", "Elevator service", 40, 1150),
    (2, "PowerGrid Electricals", "Maintenance", "Electrical maintenance", 20, 700),
    (2, "SafeGuard Security", "Security Operations", "Guard staffing", 700, 210),
    (2, "CCTV Care Systems", "Security Operations", "CCTV monitoring", 160, 350),
    (2, "CleanPro Facilities", "Administrative", "Housekeeping and sanitation", 600, 200),
    (2, "FreshLinen Laundry", "Administrative", "Laundry and linen", 300, 250),
    (2, "GreenScape Gardens", "Administrative", "Landscaping", 60, 300),
    (2, "OfficeServe Staffing", "Administrative", "Facility administration staff", 40, 350),
]
contracts = pd.DataFrame(CONTRACTS, columns=["facility_id", "vendor_name", "category", "service",
                                              "contracted_hours_per_month", "contract_rate_per_hour"])
contracts.insert(0, "contract_id", np.arange(1, len(contracts) + 1))


def cid(fid, vendor):
    return int(contracts[(contracts.facility_id == fid) & (contracts.vendor_name == vendor)].contract_id.iloc[0])


# ---- the planted problems (the answer key)
UNDERUSED = [cid(1, "LiftTech Elevators"), cid(1, "GreenScape Gardens"), cid(2, "FreshLinen Laundry")]
RATE_HIKE = [(cid(2, "CoolAir HVAC Services"), 1), (cid(1, "SafeGuard Security"), 2), (cid(2, "CleanPro Facilities"), 0)]
DUPLICATES = [(cid(1, "PowerGrid Electricals"), 0), (cid(2, "SafeGuard Security"), 1), (cid(1, "CleanPro Facilities"), 2)]
OVERRUNS = [(2, "Energy", 2, 1.18), (1, "Maintenance", 1, 1.20), (2, "Security Operations", 0, 1.14)]   # facility, category, month index, overrun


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


def make_invoices():
    rows, key = [], []
    for c in contracts.itertuples():
        for mi, (m0, nd) in enumerate(MONTHS):
            u = rng.uniform(0.38, 0.55) if c.contract_id in UNDERUSED else float(np.clip(rng.normal(0.93, 0.04), 0.82, 1.04))
            used = round(c.contracted_hours_per_month * u, 1)
            billed = max(used, c.contracted_hours_per_month)                 # pay the contracted hours, extra if more is used
            rate = float(c.contract_rate_per_hour)
            hiked = any(cc == c.contract_id and mm == mi for cc, mm in RATE_HIKE)
            if hiked:
                rate = round(rate * rng.uniform(1.20, 1.35))
            rows.append(dict(facility_id=c.facility_id, contract_id=c.contract_id, vendor_name=c.vendor_name,
                             category=c.category, service=c.service,
                             invoice_date=m0 + pd.Timedelta(days=nd - int(rng.integers(1, 4))), invoice_month=m0,
                             invoice_type="Recurring", hours_used=used, hours_billed=billed,
                             contracted_hours=c.contracted_hours_per_month, rate_per_hour=rate,
                             amount=round(billed * rate, 2), _hiked=hiked, _dup=False))
    inv = pd.DataFrame(rows)
    for cc, mm in DUPLICATES:                                                # the same invoice is paid twice
        src = inv[(inv.contract_id == cc) & (inv.invoice_month == MONTHS[mm][0])].iloc[0].copy()
        src["invoice_date"] = min(src["invoice_date"] + pd.Timedelta(days=int(rng.integers(2, 6))), END_DATE)
        src["_dup"] = True
        inv = pd.concat([inv, src.to_frame().T], ignore_index=True)
    em = []
    for fid in (1, 2):                                                       # emergency call-outs (2.5x the normal rate)
        mc = contracts[(contracts.facility_id == fid) & (contracts.category == "Maintenance")]
        for _ in range(5):
            c = mc.iloc[int(rng.integers(len(mc)))]
            d = START + pd.Timedelta(days=int(rng.integers(0, DAYS)))
            h = round(float(rng.uniform(3, 10)), 1)
            rate = float(c.contract_rate_per_hour) * 2.5
            em.append(dict(facility_id=fid, contract_id=int(c.contract_id), vendor_name=c.vendor_name, category=c.category,
                           service=c.service, invoice_date=d, invoice_month=d.replace(day=1), invoice_type="Emergency",
                           hours_used=h, hours_billed=h, contracted_hours=0, rate_per_hour=rate,
                           amount=round(h * rate, 2), _hiked=False, _dup=False))
    inv = pd.concat([inv, pd.DataFrame(em)], ignore_index=True)
    inv["invoice_date"] = pd.to_datetime(inv["invoice_date"])
    inv["invoice_month"] = pd.to_datetime(inv["invoice_month"])
    inv = inv.sort_values(["invoice_date", "contract_id"]).reset_index(drop=True)
    inv.insert(0, "invoice_id", np.arange(1, len(inv) + 1))
    return inv


def make_reports(inv):
    dates = pd.date_range(START, periods=DAYS)
    mon = np.array([d.month - 8 for d in dates])                              # Aug=0, Sep=1, Oct=2
    weekend = np.asarray(dates.dayofweek >= 5)
    pattern = {"Maintenance": np.where(weekend, 0.3, 1.0), "Security Operations": np.ones(DAYS),
               "Administrative": np.where(weekend, 0.35, 1.0)}
    rows = []
    for fid in FACILITIES:
        w = np.where(weekend, 0.8, 1.0) * rng.lognormal(0, 0.06, DAYS)
        energy = w / w.sum() * ENERGY_TOTAL[fid]
        e_m = [energy[mon == k].sum() for k in range(3)]
        for d, a in zip(dates, energy):
            rows.append((fid, "Energy", round(float(a), 2), d))
        for cat, share in SHARE_VS_ENERGY.items():
            target = np.array(e_m) * share
            cc = contracts[(contracts.facility_id == fid) & (contracts.category == cat)]
            nominal = float((cc.contracted_hours_per_month * cc.contract_rate_per_hour).sum())
            in_house = np.maximum(target - nominal, 0.12 * target)            # staff, parts and other costs without a vendor
            daily = np.zeros(DAYS)
            sel = inv[(inv.facility_id == fid) & (inv.category == cat)]
            for k in range(3):
                m = mon == k
                v = float(sel[(sel.invoice_type == "Recurring") & (sel.invoice_month == MONTHS[k][0])].amount.sum())
                daily[m] += v / m.sum()
            for r in sel[sel.invoice_type == "Emergency"].itertuples():
                daily[(r.invoice_date - START).days] += r.amount
            w2 = pattern[cat] * rng.lognormal(0, 0.08, DAYS)
            for k in range(3):
                m = mon == k
                daily[m] += w2[m] / w2[m].sum() * in_house[k]
            for d, a in zip(dates, daily):
                rows.append((fid, cat, round(float(a), 2), d))
    rep = pd.DataFrame(rows, columns=["facility_id", "category", "amount", "report_date"])
    rep = rep.sort_values(["facility_id", "report_date", "category"]).reset_index(drop=True)
    rep.insert(0, "report_id", np.arange(1, len(rep) + 1))
    return rep


def make_budgets(rep):
    rep = rep.assign(month=rep.report_date.dt.to_period("M").dt.to_timestamp())
    act = rep.groupby(["facility_id", "category", "month"]).amount.sum().reset_index()
    rows = []
    for r in act.itertuples():
        mi = r.month.month - 8
        over = next((o for f, c, m, o in OVERRUNS if f == r.facility_id and c == r.category and m == mi), None)
        b = r.amount / over if over else r.amount * rng.uniform(1.01, 1.07)
        rows.append(dict(facility_id=r.facility_id, category=r.category, budget_month=r.month, budget_amount=round(round(b, -2), 2)))
    bud = pd.DataFrame(rows)
    bud.insert(0, "budget_id", np.arange(1, len(bud) + 1))
    return bud, act


def make_key(inv, rep, bud, act):
    key = []
    for c in UNDERUSED:
        s = inv[(inv.contract_id == c) & (inv.invoice_type == "Recurring") & (~inv._dup.astype(bool))]
        waste = float(((s.contracted_hours - s.hours_used) * s.rate_per_hour).sum())
        r = contracts[contracts.contract_id == c].iloc[0]
        key.append(dict(scenario_type="underused_contract", facility_id=int(r.facility_id), category=r.category,
                        vendor_name=r.vendor_name, contract_id=c, invoice_id=None, period_start=MONTHS[0][0],
                        est_waste_rs=round(waste, 2), details=f"{r.service}: only about half of the paid hours were used"))
    for r in inv[inv._hiked.astype(bool)].itertuples():
        base = float(contracts[contracts.contract_id == r.contract_id].contract_rate_per_hour.iloc[0])
        key.append(dict(scenario_type="rate_above_contract", facility_id=int(r.facility_id), category=r.category,
                        vendor_name=r.vendor_name, contract_id=int(r.contract_id), invoice_id=int(r.invoice_id),
                        period_start=r.invoice_month, est_waste_rs=round((r.rate_per_hour - base) * r.hours_billed, 2),
                        details=f"billed Rs {r.rate_per_hour:.0f}/h against an agreed Rs {base:.0f}/h"))
    for r in inv[inv._dup.astype(bool)].itertuples():
        key.append(dict(scenario_type="duplicate_invoice", facility_id=int(r.facility_id), category=r.category,
                        vendor_name=r.vendor_name, contract_id=int(r.contract_id), invoice_id=int(r.invoice_id),
                        period_start=r.invoice_month, est_waste_rs=float(r.amount), details="same invoice paid twice"))
    for f, cat, mi, o in OVERRUNS:
        a = act[(act.facility_id == f) & (act.category == cat) & (act.month == MONTHS[mi][0])].amount.iloc[0]
        b = bud[(bud.facility_id == f) & (bud.category == cat) & (bud.budget_month == MONTHS[mi][0])].budget_amount.iloc[0]
        key.append(dict(scenario_type="budget_overrun", facility_id=f, category=cat, vendor_name=None, contract_id=None,
                        invoice_id=None, period_start=MONTHS[mi][0], est_waste_rs=round(float(a - b), 2),
                        details=f"spent {inr(a)} against a budget of {inr(b)}"))
    k = pd.DataFrame(key).sort_values(["scenario_type", "facility_id", "period_start"]).reset_index(drop=True)
    k.insert(0, "scenario_id", np.arange(1, len(k) + 1))
    return k


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    inv = make_invoices()
    rep = make_reports(inv)
    bud, act = make_budgets(rep)
    key = make_key(inv, rep, bud, act)
    inv_out = inv.drop(columns=["_hiked", "_dup"])
    for name, df in [("cost_reports", rep), ("budgets", bud), ("vendor_contracts", contracts),
                     ("vendor_invoices", inv_out), ("cost_scenarios", key)]:
        df.to_csv(OUT / f"{name}.csv", index=False)
        print(f"{name:18s} {len(df):>6,} rows")

    print("\nTotal cost over 90 days:")
    tot = rep.groupby(["facility_id", "category"]).amount.sum().unstack()
    for fid, name in FACILITIES.items():
        print(f"  {name:18s} {inr(tot.loc[fid].sum())}   " +
              "  ".join(f"{c.split()[0]} {tot.loc[fid, c] / tot.loc[fid].sum() * 100:.0f}%" for c in tot.columns))
    allshare = (tot.sum() / tot.sum().sum() * 100).round(1)
    print("  Both facilities, share:", ", ".join(f"{c} {v}%" for c, v in allshare.items()))
    print("  Energy check (Milestone 1):", ", ".join(f"{FACILITIES[f]} {inr(tot.loc[f, 'Energy'])}" for f in FACILITIES))
    print("\nPlanted cost problems (answer key, used only for grading):")
    print(key.groupby("scenario_type").agg(count=("scenario_id", "size"), est_waste=("est_waste_rs", "sum")).round(0).to_string())
    print(f"\nSaved to {OUT}")


if __name__ == "__main__":
    main()