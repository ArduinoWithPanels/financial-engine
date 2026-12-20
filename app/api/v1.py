from fastapi import APIRouter
from app.schemas.simulation import (
    SimulationRequest,
    SimulationResponse,
    SimulationParameters,
    Account,
    TaxTreatment,
    SocialSecurityStream,
    PensionStream,
)
from app.schemas.montecarlo import MonteCarloRequest, MonteCarloResponse
from app.engine.deterministic import run_deterministic_simulation
from app.engine.montecarlo import run_monte_carlo_simulation
from app.engine.taxes import get_default_2026_schedule

router = APIRouter(prefix="/api/v1", tags=["Simulation & Scenarios"])


@router.get("/health")
def health_check():
    return {"status": "ok", "engine_version": "0.3.0"}


@router.get("/scenarios/template", response_model=SimulationRequest)
def get_scenario_template():
    """Returns a valid starter JSON payload with default 2026 tax schedules."""
    req = SimulationRequest(
        schema_version="1.1",
        scenario_name="Sample Retirement Scenario",
        parameters=SimulationParameters(
            current_age=50,
            retirement_age=63,
            end_age=95,
            annual_living_expenses=85000,
            inflation_rate=0.025,
            default_return_rate=0.07,
        ),
        accounts=[
            Account(
                id="acct_401k",
                name="Traditional 401(k)",
                tax_treatment=TaxTreatment.TAX_DEFERRED,
                balance=450000,
                annual_contribution=23000,
            ),
            Account(
                id="acct_roth",
                name="Roth IRA",
                tax_treatment=TaxTreatment.TAX_FREE,
                balance=120000,
                annual_contribution=7000,
            ),
            Account(
                id="acct_taxable",
                name="Brokerage Account",
                tax_treatment=TaxTreatment.TAXABLE,
                balance=150000,
                annual_contribution=6000,
            ),
        ],
        income_streams=[
            SocialSecurityStream(
                name="Primary Social Security",
                pia_monthly=2800,
                claim_age=67,
            ),
            PensionStream(
                name="Employer Pension",
                monthly_benefit=1800,
                start_age=63,
                cola_rate=0.02,
            ),
        ],
    )
    req.tax_config.tax_schedules = [get_default_2026_schedule()]
    return req


@router.post("/simulate/deterministic", response_model=SimulationResponse)
def simulate_deterministic(payload: SimulationRequest):
    return run_deterministic_simulation(payload)


@router.post("/simulate/montecarlo", response_model=MonteCarloResponse)
def simulate_montecarlo(payload: MonteCarloRequest):
    return run_monte_carlo_simulation(payload)