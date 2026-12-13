# Agentic FacilityOps AI Platform

AI-powered building operations and facility intelligence system. Five autonomous agents (Energy, Maintenance, Occupancy, Security, Cost Optimization) monitor two facilities. A Facility Intelligence Engine combines them into one health score, and an orchestrator combines all alerts, escalates them, opens tickets and sends notifications. A React dashboard sits on top.

**Intern:** M. Harshitha (Infosys Springboard) | **Mentor:** Swethaa B

> **Important:** All data in this project is **simulated** (seeded, so results are repeatable). No real facility, sensor, badge, visitor or invoice data is used.

---

## Live demo (Render, free tier)

- **Dashboard:** https://facilityops-ui.onrender.com        
- **API:** https://facilityops-api.onrender.com  (interactive docs at `/docs`, health check at `/health`)   

Hosted on Render's free plan: PostgreSQL (free), FastAPI web service (free) and React static site (free).
The API sleeps after 15 minutes without traffic and takes about a minute to wake up, so the first page can be slow. The free database expires 30 days after it was created.

---

## Project status

| Milestone | Weeks | Scope | Status |
|---|---|---|---|
| M1 | 1-2 | Energy Intelligence and Monitoring | Done |
| M2 | 3-4 | Predictive Maintenance | Done (tag `milestone-2`) |
| M3 | 5-6 | Occupancy and Security Intelligence | Done (tag `milestone-3`) |
| M4 | 7-8 | Cost Optimization, executive dashboard, orchestration, deployment | Done (tag `milestone-4`) and deployed on Render |

---

## How it works

```
simulated data -> PostgreSQL -> analytics and ML models -> 5 LangGraph agents -> Facility Intelligence Engine
                                                                               -> Orchestrator (combine alerts, escalate, tickets, notify)
                                                                               -> FastAPI -> React dashboard (5 modules x 3 tabs)
```

## Tech stack

- **Backend:** Python, FastAPI
- **Agents:** LangGraph (Energy, Maintenance, Occupancy, Security, Cost agents and the orchestrator)
- **ML:** scikit-learn (Isolation Forest, Random Forest, Gradient Boosting, Logistic Regression), pandas, numpy, joblib
- **Database:** PostgreSQL
- **Frontend:** React (Vite), React Router
- **Deployment:** Render (free tier), Docker and Docker Compose, nginx
- **LLM (optional):** Anthropic Claude, used only to write wording. A rule-based fallback is used when it is unavailable.
- **Notifications:** email (SMTP), SMS (Twilio), Slack and Teams webhooks. Off by default (`NOTIFY_MODE=simulate`).

---

## Folder structure

```
facilityops/
├── backend/
│   ├── M1 (energy):        generate_data.py, load_data.py, analytics.py, anomaly.py, agent.py
│   ├── M2 (maintenance):   generate_assets.py, load_assests.py, health.py, behavior.py, predict.py,
│   │                       schedule.py, maintenance_agent.py, maintenance_api.py, verify_api.py
│   ├── M3 (occupancy and security): generate_occupancy_security.py, load_occupancy_security.py, occupancy.py,
│   │                       occupancy_forecast.py, security.py, occupancy_agent.py, security_agent.py, agent_common.py,
│   │                       api_utils.py, occupancy_api.py, security_api.py, verify_api_m3.py
│   ├── M4 (cost, intelligence, orchestration): generate_cost.py, load_cost.py, cost.py, cost_agent.py,
│   │                       intelligence.py, notify.py, orchestrator.py, executive_api.py, verify_api_m4.py
│   ├── main.py             # FastAPI app (all modules) + /health
│   ├── bootstrap.py        # fills an EMPTY database by running every script in order
│   ├── Dockerfile, requirements.txt
│   └── .env                # DATABASE_URL, ANTHROPIC_API_KEY (never committed)
├── frontend/
│   ├── Dockerfile, nginx.conf
│   └── src/  App.jsx, main.jsx, pages/ (energy, maintenance/, occupancy/, security/, executive/), m3/, m4/
├── docker-compose.yml, .env.production.example, .dockerignore
└── data/                   # generated CSV files
```

---

## Run it on your laptop (Windows, PowerShell)

**Setup**
```powershell
cd C:\facilityops\backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
Create a PostgreSQL database named `facilityops` and a file `backend\.env` containing `DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/facilityops` (and optionally `ANTHROPIC_API_KEY`). In `frontend\`, run `npm install`.

**Fill the database**
```powershell
python bootstrap.py --list      # show the steps, run nothing
python bootstrap.py             # run everything, in order (new, EMPTY database only)
```
Run order of the scripts:
- M1: `generate_data.py`, `load_data.py`, then the Energy Agent
- M2: `generate_assets.py`, `load_assests.py`, `health.py`, `behavior.py`, `predict.py`, `schedule.py`, `maintenance_agent.py`
- M3: `generate_occupancy_security.py`, `load_occupancy_security.py`, `occupancy.py`, `occupancy_forecast.py`, `security.py`, `occupancy_agent.py`, `security_agent.py`
- M4: `generate_cost.py`, `load_cost.py`, `cost.py`, `cost_agent.py`, `intelligence.py`, `orchestrator.py`

**Start the API and the dashboard**
```powershell
uvicorn main:app --reload        # in backend\   -> http://127.0.0.1:8000/docs
npm run dev                      # in frontend\  -> http://localhost:5173
```

**Check the API** (start the API first)
```powershell
python verify_api.py             # maintenance endpoints
python verify_api_m3.py          # occupancy and security endpoints (35 checks)
python verify_api_m4.py          # executive endpoints (34 checks); note: it acknowledges one alert
```

**Run the whole platform once** (refresh analytics, run all agents, combine alerts, escalate, ticket, notify):
```powershell
python orchestrator.py --dry-run                            # preview, writes and sends nothing
python orchestrator.py                                      # full run
python orchestrator.py --skip-refresh --skip-agents         # fast: only combine, escalate, ticket, notify
python orchestrator.py --ack 3                              # acknowledge alert 3
python orchestrator.py --simulate-hours 5                   # pretend 5 hours passed, to show escalation
```

The dashboard has five modules, each with three tabs: **Energy, Maintenance, Occupancy, Security, Executive**. One facility selector applies to all.

---

## Deploy

### Option A: Render free tier (used for the live demo)

1. **Database:** New, PostgreSQL, Free plan, database name `facilityops`.
2. **Fill it** from a laptop (the free plan has no shell). With the database's **External URL**:
   ```powershell
   cd backend
   $env:DATABASE_URL = "EXTERNAL-DATABASE-URL"
   python bootstrap.py
   ```
3. **API:** New, Web Service, from this GitHub repository.

   | Setting | Value |
   |---|---|
   | Root Directory | `backend` |
   | Build Command | `pip install -r requirements.txt` |
   | Start Command | `uvicorn main:app --host 0.0.0.0 --port $PORT` |
   | Health Check Path | `/health` |
   | Environment | `DATABASE_URL` (the **Internal** URL), `PYTHON_VERSION` (same as the laptop), `NOTIFY_MODE=simulate`, `ALLOWED_ORIGINS` (the dashboard address) |

4. **Dashboard:** New, Static Site.

   | Setting | Value |
   |---|---|
   | Root Directory | `frontend` |
   | Build Command | `npm install && npm run build` |
   | Publish Directory | `dist` |
   | Environment | `VITE_API_URL` = the API address (no slash at the end) |
   | Rewrite rule | `/*` to `/index.html` |

Render's free-tier limits that matter here: the API sleeps after 15 idle minutes and takes about a minute to wake; the free database is 1 GB, has no backups and expires 30 days after creation; outbound SMTP ports are blocked, so live email cannot work on the free plan.

### Option B: Docker (laptop or any cloud VM)

```powershell
copy .env.production.example .env.production      # then edit POSTGRES_PASSWORD (and the two addresses on a server)
docker compose --env-file .env.production up -d --build
docker compose --env-file .env.production run --rm backend python bootstrap.py
```
Dashboard: http://localhost:8080 | API: http://localhost:8000 | Health check: http://localhost:8000/health

---

## Milestone 1: Energy Intelligence

- 4,320 hourly records across 2 facilities; Energy Agent (LangGraph: load, validate, detect, analyze, recommend, save).
- Anomaly detection accuracy **99.9%** (target 85% or more), precision / recall / F1 **99.1%**, Isolation Forest **99.4%**.
- Dashboard: Overview, Analytics and Anomalies, AI Agent.

## Milestone 2: Predictive Maintenance

- 48 machines (24 per facility, 8 equipment types), 103,098 hourly sensor readings over 90 days, 216 maintenance records.
- Health score 0-100: sensors 55%, age 15%, overdue maintenance 15%, recent failures 15%. Bands: Excellent 85+, Good 70-84, Warning 50-69, Critical below 50.
- Abnormal behaviour detection warned before 10 of 10 breakdowns (about 11.6 days ahead) with 0 false alarms.
- Failure prediction (Random Forest): precision 93.6%, recall 86.3%, F1 89.8%, ROC-AUC 0.946. A simple rule scores 89.4% F1.
- 29-job maintenance schedule; Maintenance Agent (LangGraph, 9 nodes) creates work orders and alerts.
- Dashboard: Equipment Health, Predictions and Schedule, Work Orders and Alerts.

## Milestone 3: Occupancy and Security Intelligence

- 16 zones, 34,560 hourly occupancy records, 65,549 badge swipes, 4,426 CCTV events, 1,582 visitors, plus a hidden answer key (20 overcrowding events, 74 security incidents) used only for grading.
- **Occupancy:** overcrowding detection found 20 of 20 planted events (precision 61.3%, because 12 flagged peaks were natural). 7-day forecast accuracy **84.5%** (target 80% or more) on 27 unseen days. A simple hour-of-week average scores 85.0%.
- **Security:** 9 rules raised 75 alerts and found 74 of 74 planted incidents with 1 false alarm. An Isolation Forest found far fewer badge incidents than the rules.
- Occupancy Agent and Security Agent (LangGraph, 8 steps each); 18 API endpoints.
- Dashboard: Occupancy (Space Utilization, Forecast, Incidents and Alerts) and Security (Overview, Alerts and Investigation, Visitors and Accuracy).

## Milestone 4: Cost Optimization, Intelligence and Orchestration

- **Cost data (simulated):** 720 daily cost rows, 24 monthly budgets, 18 vendor contracts, 67 invoices. Energy cost matches Milestone 1 (Rs 12,14,071 and Rs 19,43,726). 12 cost problems were planted and hidden for grading.
- **Cost analytics:** budget compliance, vendor review and savings opportunities found 12 of 12 planted problems with 0 false alarms.
  - **Measured savings: Rs 6,02,815** (claim back Rs 3,65,900 + unused contract hours Rs 2,36,915).
  - Estimated savings (Rs 1,58,041) and overspend against budget (Rs 1,82,142) are kept separate and not counted as measured.
- **ROI:** 118.9% with a 5.5-month payback, **assuming a platform cost of Rs 6,00,000 per year (a placeholder, not a real figure)**.
- **Cost Optimization Agent** (LangGraph, 7 steps) turns each opportunity into an alert with an amount, an action and an escalation target.
- **Facility Intelligence Engine:** one health score from five components (Energy 25, Maintenance 25, Occupancy 15, Security 20, Cost 15). Tech Park Block A **70.1 (Good)**, City Hospital **75.6 (Good)**; the weakest area at both is Security. It also gives cross-agent insights, forecasts and ranked recommendations.
- **Orchestrator** (LangGraph, 8 steps): refreshes the analytics, runs all agents, combines every alert into one table (no duplicates on re-run), escalates unacknowledged alerts (Critical after 1 h and 4 h, High after 8 h and 24 h, Medium after 72 h), opens tickets for Critical and High alerts with due times, and sends notifications. Notifications are in **simulate mode by default**; live email, SMS, Slack and Teams sending is available through the `notify.py` settings.
- **Executive dashboard:** Facility Health, Cost and Savings, Alerts and Actions (acknowledge and resolve alerts), plus a printable **Facility Intelligence Report** at `/api/executive/report.html?facility_id=1` (then Print to PDF). 17 endpoints.

---

## Limitations (stated openly)

- All data and all planted problems are **simulated**. Real data will be messier, and the detection scores (security 74 of 74, cost 12 of 12, overcrowding 20 of 20) are best-case numbers.
- Test sets are small, and simple methods are almost as good as ML here (the simple rule in M2, the hour-of-week average in M3).
- The occupancy forecast cannot predict sudden overcrowding.
- The **health score formula, weights and penalties are design choices**, not a standard. Security pulls the scores down because the simulated incidents are dense.
- **Savings marked Estimate are not measured.** The ROI depends on a placeholder platform cost, and its yearly figure assumes the unused-hours pattern continues for 12 months.
- "Days to look at" in the intelligence engine are same-day coincidences, not proof of cause.
- **Notifications have only been tested against local stand-in servers, not real email, SMS, Slack or Teams services.** All alerts go to one configured address per channel; roles such as "Facility head" appear only in the message text. Live email cannot work on Render's free plan.
- Escalation runs only when the orchestrator runs; schedule it for real use. Tickets are records in a table, not a link to a ticket system.
- The dashboard has **no login**. Anyone who can open it can acknowledge or resolve alerts. A real deployment needs authentication and restricted access.
- On Render's free plan the API sleeps when idle and the database expires after 30 days, so the live demo is for demonstration only.
- The Claude wording path is used only when credits are available; otherwise rule-based wording is used.

---

## Future work

- Login and role-based access for the dashboard.
- Real sensor, badge and invoice data instead of simulated data.
- Connect tickets to a real ticket system and send notifications to a staff directory.
- Run the orchestrator on a schedule so escalations happen without anyone starting it.
