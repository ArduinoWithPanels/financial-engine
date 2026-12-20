from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field
from app.schemas.simulation import SimulationRequest
from app.schemas.montecarlo import MonteCarloSettings


class OptimizationGoal(str, Enum):
    MAX_INCOME_PRESERVE_PRINCIPAL = "max_income_preserve_principal"
    MINIMIZE_BENEFICIARY_TAX = "minimize_beneficiary_tax"


class MaxIncomeObjective(str, Enum):
    PRESERVE_PRINCIPAL = "preserve_principal"
    AVOID_RUIN = "avoid_ruin"


class MaxIncomeRequest(BaseModel):
    simulation: SimulationRequest
    mc_settings: MonteCarloSettings = Field(default_factory=MonteCarloSettings)
    objective: MaxIncomeObjective = Field(
        default=MaxIncomeObjective.PRESERVE_PRINCIPAL,
        description="Metric to satisfy: preserve_principal (terminal >= retirement balance) or avoid_ruin (never hits $0)",
    )
    target_confidence: float = Field(
        default=0.90, ge=0.50, le=0.99, description="Required probability for the selected objective"
    )
    min_annual_spending: float = Field(default=30000.0, ge=0)
    max_annual_spending: float = Field(default=400000.0, gt=0)
    scale_phase_overrides: bool = Field(
        default=True,
        description="When spending phases use annual_budget_override, scale them proportionally with annual_living_expenses",
    )


class MaxIncomeResponse(BaseModel):
    objective: MaxIncomeObjective = MaxIncomeObjective.PRESERVE_PRINCIPAL
    optimal_annual_spending: float
    achieved_confidence: float
    probability_of_success: float = 0.0
    principal_preservation_rate: float = 0.0
    median_terminal_portfolio: float
    iterations_run: int


class RothConversionRequest(BaseModel):
    simulation: SimulationRequest
    heir_marginal_tax_rate: float = Field(
        default=0.24, ge=0.0, le=0.50, description="Assumed marginal tax rate of non-spouse beneficiaries"
    )
    heir_cap_gains_rate: float = Field(default=0.15, ge=0.0, le=0.30)
    candidate_bracket_ceilings: List[float] = Field(
        default=[0.12, 0.22, 0.24, 0.32],
        description="Marginal ordinary tax brackets to test filling via annual Roth conversions",
    )
    conversion_end_age: Optional[int] = Field(
        default=None, description="Defaults to RMD start age if omitted"
    )


class RothStrategyEvaluation(BaseModel):
    target_bracket_ceiling: float
    lifetime_owner_taxes: float
    estimated_heir_taxes: float
    combined_lifetime_taxes: float
    terminal_after_tax_heir_wealth: float


class RothConversionResponse(BaseModel):
    recommended_bracket_ceiling: float
    net_heir_wealth_gain_vs_baseline: float
    evaluations: List[RothStrategyEvaluation]