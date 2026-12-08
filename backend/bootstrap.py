"""
bootstrap.py  (Milestone 4 - Step 7)
Fills a NEW, EMPTY database by running every data and analysis script of Milestones 1-4 in the right order.
Use it once on a fresh deployment (it is also handy on a new laptop).

  python bootstrap.py --list              show the steps, run nothing
  python bootstrap.py                     run everything (takes a few minutes)
  python bootstrap.py --only m3 m4 final  run only some groups
  python bootstrap.py --continue          keep going after a failed step (default: stop at the first failure)

In Docker:  docker compose --env-file .env.production run --rm backend python bootstrap.py
A script that does not exist is reported as "skipped".
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent

GROUPS = {
    "m1": [("Energy data", ["generate_data.py"]), ("Load energy data", ["load_data.py"]),
           ("Energy Agent (both facilities)", ["-c", "from agent import run_energy_agent as r; [r(i) for i in (1, 2)]"])],
    "m2": [("Maintenance data", ["generate_assets.py"]), ("Load maintenance data", ["load_assests.py"]),
           ("Health scores", ["health.py"]), ("Abnormal behaviour", ["behavior.py"]), ("Failure prediction", ["predict.py"]),
           ("Maintenance schedule", ["schedule.py"]), ("Maintenance Agent", ["maintenance_agent.py"])],
    "m3": [("Occupancy and security data", ["generate_occupancy_security.py"]), ("Load occupancy and security data", ["load_occupancy_security.py"]),
           ("Occupancy analytics", ["occupancy.py"]), ("Occupancy forecast", ["occupancy_forecast.py"]), ("Security rules", ["security.py"]),
           ("Occupancy Agent", ["occupancy_agent.py"]), ("Security Agent", ["security_agent.py"])],
    "m4": [("Cost data", ["generate_cost.py"]), ("Load cost data", ["load_cost.py"]), ("Cost analytics", ["cost.py"]),
           ("Cost Agent", ["cost_agent.py"]), ("Facility Intelligence Engine", ["intelligence.py"])],
    "final": [("Combine alerts, tickets, notifications", ["orchestrator.py", "--skip-refresh", "--skip-agents"])],
}


def runnable(args):
    if args[0] == "-c":                      # the Energy Agent step needs your agent.py from Milestone 1
        return (BASE / "agent.py").exists()
    return (BASE / args[0]).exists()


def run(args):
    t = time.time()
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable] + args, cwd=BASE, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=1800)
    return r, round(time.time() - t, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only", nargs="+", choices=list(GROUPS))
    ap.add_argument("--continue", dest="keep_going", action="store_true")
    a = ap.parse_args()
    if not a.list and not os.getenv("DATABASE_URL") and not (BASE / ".env").exists():
        raise SystemExit("DATABASE_URL is not set and backend/.env does not exist.")
    failed = 0
    for g in (a.only or list(GROUPS)):
        print(f"\n== {g.upper()} ==")
        for name, args in GROUPS[g]:
            if a.list:
                print(f"  {name:38s} python {' '.join(args)[:70]}")
                continue
            if not runnable(args):
                print(f"  skipped  {name:38s} ({'agent.py' if args[0] == '-c' else args[0]} not found)")
                continue
            r, secs = run(args)
            if r.returncode == 0:
                print(f"  ok       {name:38s} {secs}s")
            else:
                failed += 1
                print(f"  FAILED   {name:38s} {secs}s")
                print("    " + "\n    ".join((r.stderr or r.stdout).strip().splitlines()[-12:]))
                if not a.keep_going:
                    raise SystemExit(f"\nStopped at '{name}'. Fix it and run again (use --only to skip finished groups).")
    if not a.list:
        print("\nAll done." if not failed else f"\nFinished with {failed} failed step(s).")


if __name__ == "__main__":
    main()