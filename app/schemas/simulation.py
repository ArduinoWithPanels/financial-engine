from enum import Enum
from typing import Dict, List, Literal, Optional, Union
from pydantic import BaseModel, Field

from app.schemas.tax import TaxConfiguration
from app.schemas.spending import RetirementSpendingPhases


class TaxTreatment(str, Enum):
    TAXABLE = "taxable"
    TAX_DEFERRED = "tax_deferred"
    TAX_FREE = "tax_free"


class Account(BaseModel):
    id: str
    name: str
    tax_treatment: TaxTreatment = TaxTreatment.TAX_DEFERRED
    balance: float = Field(default=0.0, ge=0.0)
    annual_contribution: float = Field(default=0.0, ge=0.0)
    contribution_growth_rate: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description="Annual compounding increase rate for contributions, e.g., 0.03 for 3%/year",
    )


class SocialSecurityStream(BaseModel):
    type: Literal["social_security"] = "social_security"
    name: str = "Social Security"
    pia_monthly: float = Field(..., ge=0.0, description="Primary Insurance Amount at FRA")
    full_retirement_age: float = Field(default=67.0, ge=65.0, le=67.0)
    claim_age: int = Field(default=67, ge=62, le=70)
    cola_adjusted: bool = True


class PensionStream(BaseModel):
    type: Literal["pension"] = "pension"
    name: str = "Pension"
    monthly_benefit: float = Field(..., ge=0.0)
    start_age: int = Field(default=65, ge=40, le=90)
    cola_rate: float = Field(default=0.0, ge=0.0, le=0.10)
    survivor_benefit_pct: float = Field(default=0.5, ge=0.0, le=1.0)


IncomeStream = Union[SocialSecurityStream, PensionStream]


class SimulationParameters(BaseModel):
    current_age: int = Field(default=50, ge=18, le=100)
    retirement_age: int = Field(default=63, ge=40, le=100)
    end_age: int = Field(default=95, ge=50, le=120)
    base_calendar_year: int = Field(default=2026, ge=2020, le=2100)
    annual_living_expenses: float = Field(default=85000.0, ge=0.0)
    inflation_rate: float = Field(default=0.025, ge=0.0, le=0.15)
    default_return_rate: float = Field(default=0.07, ge=-0.20, le=0.30)
    spending_phases: RetirementSpendingPhases = Field(
        default_factory=RetirementSpendingPhases
    )


class SimulationRequest(BaseModel):
    schema_version: str = "1.1"
    scenario_name: str = "Baseline Retirement Scenario"
    parameters: SimulationParameters = Field(default_factory=SimulationParameters)
    accounts: List[Account] = Field(default_factory=list)
    income_streams: List[IncomeStream] = Field(default_factory=list)
    tax_config: TaxConfiguration = Field(default_factory=TaxConfiguration)
    strategy_options: Dict[str, Union[str, int, float, bool, None]] = Field(
        default_factory=dict
    )


class YearlyProjection(BaseModel):
    year_index: int
    calendar_year: int
    age: int
    inflation_factor: float = 1.0
    living_expenses: float
    spending_phase: str = "flat_baseline"
    gross_income: float
    guaranteed_income: float = 0.0
    rmd_required: float = 0.0
    qcd_applied: float = 0.0
    roth_conversion: float = 0.0
    withdrawals: float
    portfolio_withdrawal_gross: float = 0.0
    agi: float = 0.0
    taxable_ss: float = 0.0
    federal_tax: float = 0.0
    state_tax: float = 0.0
    state_code: str = "CO"
    marginal_tax_rate: float = 0.0
    taxes_paid: float
    shortfall: float
    total_portfolio: float
    balances_by_treatment: Dict[str, float]


class SimulationResponse(BaseModel):
    scenario_name: str
    success: bool = True
    terminal_portfolio: float
    lifetime_taxes: float
    total_taxes_paid: float = 0.0
    shortfall_years: int
    projections: List[YearlyProjection]