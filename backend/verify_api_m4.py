"""
verify_api_m4.py  (Milestone 4 - Step 6)
Checks every Executive endpoint of the RUNNING API (including the acknowledge action).
Start the API first:  uvicorn main:app --reload
Then run:             python verify_api_m4.py            (or: python verify_api_m4.py http://127.0.0.1:8000)
"""
import json
import sys
import urllib.error
import urllib.request

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8000"
X = "/api/executive"


def call(path, method="GET"):
    try:
        req = urllib.request.Request(BASE + path, method=method, data=b"" if method == "POST" else None)
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode()
            return r.status, (json.loads(body) if r.headers.get("content-type", "").startswith("application/json") else body)
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception as e:
        return 0, str(e)


results = []


def check(name, path, test, expect_status=200, method="GET"):
    status, data = call(path, method)
    ok, note = status == expect_status, ""
    if ok and expect_status == 200:
        try:
            ok, note = test(data)
        except Exception as e:
            ok, note = False, f"unexpected data: {e}"
    elif not ok:
        note = f"status {status}" + (f" ({data})" if status == 0 else "")
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name:36s} {note}")
    return data


print(f"Checking {BASE}\n")
if call(X + "/facilities-health")[0] == 0:
    print("Cannot reach the API. Start it first in another terminal:\n    cd C:\\facilityops\\backend\n    uvicorn main:app --reload")
    sys.exit(1)
if call(X + "/facilities-health")[0] == 404:
    print("The API is running but the Executive routes are missing.\nAdd the 2 lines for executive_api to main.py (see the Step 6 instructions) and restart uvicorn.")
    sys.exit(1)
if call(X + "/facilities-health")[0] == 503:
    print("The tables are missing. Run: python intelligence.py  and  python orchestrator.py --skip-refresh --skip-agents")
    sys.exit(1)

check("portfolio health", X + "/facilities-health", lambda d: (len(d) == 2, f"{[(r['facility_name'], r['overall_score']) for r in d]}"))
for f in (1, 2):
    check(f"overview (facility {f})", f"{X}/overview?facility_id={f}", lambda d: (len(d["components"]) == 5, f"score {d['health']['overall_score']} {d['health']['band']}"))
    check(f"forecasts (facility {f})", f"{X}/forecasts?facility_id={f}", lambda d: (len(d) >= 3, f"{len(d)} forecasts"))
    check(f"insights (facility {f})", f"{X}/insights?facility_id={f}", lambda d: ("total" in d, f"{d['total']} days"))
    check(f"recommendations (facility {f})", f"{X}/recommendations?facility_id={f}", lambda d: (len(d) > 0, f"{len(d)} rows"))
    check(f"cost summary (facility {f})", f"{X}/cost/summary?facility_id={f}", lambda d: (len(d["categories"]) == 4, f"measured savings {d['savings']['measured']:,.0f}"))
    check(f"cost budget (facility {f})", f"{X}/cost/budget?facility_id={f}", lambda d: (len(d) == 12, f"{len(d)} budget lines"))
    check(f"cost opportunities (facility {f})", f"{X}/cost/opportunities?facility_id={f}", lambda d: (len(d) > 0, f"{len(d)} opportunities"))
    check(f"cost vendors (facility {f})", f"{X}/cost/vendors?facility_id={f}", lambda d: (len(d) >= 8, f"{len(d)} contracts"))
    check(f"cost daily (facility {f})", f"{X}/cost/daily?facility_id={f}", lambda d: (len(d) == 90, f"{len(d)} days"))
    check(f"alerts (facility {f})", f"{X}/alerts?facility_id={f}", lambda d: (len(d) > 0, f"{len(d)} alerts"))
    check(f"alerts summary (facility {f})", f"{X}/alerts/summary?facility_id={f}", lambda d: ("open" in d, f"{d['open']} open, {d['tickets_open']} tickets"))
    check(f"tickets (facility {f})", f"{X}/tickets?facility_id={f}", lambda d: (isinstance(d, list), f"{len(d)} tickets"))
    check(f"escalations (facility {f})", f"{X}/escalations?facility_id={f}", lambda d: (isinstance(d, list), f"{len(d)} escalations"))
check("operations", X + "/operations", lambda d: (d["last_run"] is not None, f"mode {d['mode']}, {len(d['steps'])} steps"))
check("report (html)", X + "/report.html?facility_id=1", lambda d: ("Facility Intelligence Report" in d and "Health score by area" in d, f"{len(d):,} characters"))

al = call(f"{X}/alerts?facility_id=1&status=open")[1] or []
if al:
    aid, before = al[0]["alert_id"], call(f"{X}/alerts/summary?facility_id=1")[1]["open"]
    check(f"acknowledge alert {aid}", f"{X}/alerts/{aid}/acknowledge", lambda d: (d["status"] == "acknowledged", "status acknowledged"), method="POST")
    after = call(f"{X}/alerts/summary?facility_id=1")[1]["open"]
    results.append(after == before - 1)
    print(f"{'PASS' if after == before - 1 else 'FAIL'}  open alerts went down by one           {before} -> {after}")
else:
    print("SKIP  acknowledge test (no open alert to try)")
check("error: unknown facility", X + "/overview?facility_id=9", lambda d: (True, ""), expect_status=404)
check("error: unknown alert", X + "/alerts/999999/acknowledge", lambda d: (True, ""), expect_status=404, method="POST")
check("error: bad action", X + "/alerts/1/delete", lambda d: (True, ""), expect_status=400, method="POST")

print(f"\n{sum(results)} of {len(results)} checks passed")
sys.exit(0 if all(results) else 1)