# Retirement Modeling Engine

A FastAPI + NumPy retirement cash-flow, progressive tax/RMD, Monte Carlo, and optimization engine with a lightweight Tailwind / Alpine.js / Chart.js web interface.

![Retirement Modeling Engine API Architecture](docs/api-architecture.svg)

## Features

- **Deterministic Cash-Flow Engine** — Year-by-year projection with ordered withdrawals (`Taxable → Tax-Deferred → Tax-Free`), fixed-point tax deduction, surplus reinvestment, per-account contribution growth, and optional bracket-filling Roth conversions.
- **Progressive Tax & RMD Engine** — Date-resolved 2026 federal ordinary & stacked capital gains brackets, IRS provisional Social Security taxation, NIIT (3.8%), state tax & cost-of-living schedules, SECURE 2.0 RMDs (IRS Uniform Lifetime Table), and Qualified Charitable Distributions (QCDs).
- **Adjustable Spending Phases** — Optional **Go-Go**, **Slow-Go**, and **No-Go** retirement phases with per-phase age ranges, spending multipliers or explicit annual budget overrides, intra-phase real drift, and healthcare/LTC buffers.
- **Monte Carlo Simulation** — Vectorized stochastic projections with inflation volatility, optional balance-weighted `account_allocations`, percentile trajectories (P10/P25/P50/P75/P90), survival rates, and principal preservation tracking.
- **Optimizers**
  - **Max Sustainable Spending:** Binary search over `annual_living_expenses` to meet a target principal preservation confidence level.
  - **Roth Conversions:** Sweeps candidate bracket ceilings prior to RMD start age to maximize after-tax wealth under SECURE Act 10-year beneficiary rules.
- **AI Prompt Export** — Builds a token-estimated, optionally anonymized CFP analysis prompt from exact simulation outputs across four focus modes (`general_audit`, `roth_conversion`, `ss_claiming`, `legacy_tax`).

---

## Getting Started

### Option 1: Docker Compose (Recommended)

Requires Docker Desktop (or Docker Engine with Compose).

```bash
docker compose up --build
```

Services started:
- **Web UI:** http://localhost:3000 (Nginx serving `./frontend`)
- **API:** http://localhost:8000 (FastAPI with `--reload` mounted to `./app`)
- **Interactive API Docs (Swagger):** http://localhost:8000/docs

To stop:

```bash
docker compose down
```

### Option 2: Run Locally Without Docker

Requires Python 3.12+.

```bash
python -m venv .venv
source .venv/bin/activate        # Git Bash / macOS / Linux
# .venv\Scripts\Activate.ps1     # Windows PowerShell

pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Serve the static UI in another terminal (or open `frontend/index.html` via a local server):

```bash
python -m http.server 3000 --directory frontend
```

---

## Basic Operation

### Using the Web UI

1. Open http://localhost:3000. On load, the app fetches the starter scenario from `GET /api/v1/scenarios/template` and runs both deterministic and Monte Carlo projections.
2. Adjust inputs in the left sidebar:
   - **Core Assumptions:** Current age, retirement age, end age, base calendar year, annual living expenses, return rate, and inflation.
   - **Spending Phases:** Toggle **Enable** to activate Go-Go, Slow-Go, and No-Go age bands with multipliers, real drift rates, and annual healthcare buffers.
   - **Accounts:** Add/edit `taxable`, `tax_deferred`, or `tax_free` accounts, starting balances, annual contributions, and annual contribution growth rates.
   - **Income Streams:** Add Social Security streams (PIA, FRA, claim age) and pensions (monthly benefit, start age, COLA).
   - **Tax & State Schedules:** Set filing status, birth year, taxable gain ratio, and date-effective state tax / cost-of-living schedules (e.g., relocating from CO to TX in a future year).
3. Click **Run Simulation** to refresh charts and summary metrics across the **Monte Carlo** and **Deterministic** tabs.
4. Use the **Optimizers** tab to:
   - Solve for maximum sustainable annual spending at a chosen confidence level (and click **Apply to Scenario** to update inputs).
   - Sweep annual Roth conversion bracket ceilings and compare lifetime owner taxes, heir taxes, and net heir wealth.
5. Click **AI Prompt** to generate a structured review prompt (toggle label anonymization, choose a focus area, or add a custom question) and copy it to your clipboard.
6. Use **Export JSON** / **Import JSON** to save and reload scenarios locally.

### Quick API Usage

Fetch the starter scenario template and run a deterministic simulation:

```bash
curl -s http://localhost:8000/api/v1/scenarios/template > scenario.json

curl -s -X POST http://localhost:8000/api/v1/simulate/deterministic \
  -H "Content-Type: application/json" \
  -d @scenario.json | python -m json.tool | head -n 40
```

Check API health:

```bash
curl http://localhost:8000/api/v1/health
```

---

## API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/health` | Service status and engine version (`0.3.0`) |
| `GET` | `/api/v1/scenarios/template` | Starter `SimulationRequest` JSON with 2026 federal tax schedule |
| `POST` | `/api/v1/simulate/deterministic` | Year-by-year cash-flow, tax, RMD, QCD, and balance projection |
| `POST` | `/api/v1/simulate/montecarlo` | Stochastic portfolio percentile trajectory & success rates |
| `POST` | `/api/v1/optimize/max-income` | Binary search for max sustainable annual living expenses |
| `POST` | `/api/v1/optimize/roth-conversions` | Bracket-filling Roth conversion sweep for after-tax heir wealth |
| `POST` | `/api/v1/export/ai-prompt` | Formatted CFP review prompt with estimated token count |

> **Note:** When **Spending Phases** are enabled, `max-income` defaults to `scale_phase_overrides: true` so any phase with an explicit `annual_budget_override` scales proportionally with `annual_living_expenses`. Set `objective` to `preserve_principal` (default, ending balance ≥ retirement balance) or `avoid_ruin` (never hits `$0`).

---

## Project Structure

```text
retirement-engine/
├── app/
│   ├── main.py                 # FastAPI app, CORS, router registration
│   ├── api/
│   │   ├── v1.py               # Health, template, deterministic & Monte Carlo routes
│   │   ├── optimize.py         # Max-income & Roth conversion routes
│   │   └── export.py           # AI prompt builder route
│   ├── engine/
│   │   ├── deterministic.py    # Cash-flow, fixed-point tax, RMD, Roth conversion engine
│   │   ├── montecarlo.py       # Vectorized Monte Carlo simulation engine
│   │   ├── optimizer.py        # Max-income bisection & Roth conversion sweep
│   │   ├── spending.py         # Go-Go / Slow-Go / No-Go expense resolver
│   │   └── taxes.py            # Federal/state schedules, SS tax, NIIT, RMDs
│   └── schemas/
│       ├── simulation.py       # Accounts, income streams, request/response models
│       ├── spending.py         # Spending phase config models
│       ├── tax.py              # Tax brackets, state configs, RMD rules
│       ├── montecarlo.py       # Asset assumptions, correlations, fan-chart output
│       └── optimization.py     # Optimizer request/response models
├── docs/
│   └── api-architecture.svg    # API frame & module architecture diagram
├── frontend/
│   ├── index.html              # Tailwind + Alpine.js UI
│   └── app.js                  # State management, API client, Chart.js rendering
├── docker-compose.yml
├── Dockerfile
└── requirements.txt
```
