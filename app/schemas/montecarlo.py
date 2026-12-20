from typing import List, Optional, Dict
from pydantic import BaseModel, Field
from app.schemas.simulation import SimulationRequest


class AssetClassAssumption(BaseModel):
    id: str
    name: str
    expected_return: float = Field(..., description="Arithmetic mean annual return, e.g., 0.085")
    volatility: float = Field(..., ge=0.0, description="Annual standard deviation, e.g., 0.16")


class MonteCarloSettings(BaseModel):
    num_trials: int = Field(default=1000, ge=100, le=10000)
    random_seed: Optional[int] = Field(default=None, description="Set integer seed for reproducible trials")
    inflation_volatility: float = Field(default=0.012, ge=0.0, le=0.10)
    asset_classes: List[AssetClassAssumption] = Field(
        default_factory=lambda: [
            AssetClassAssumption(id="us_equity", name="US Equities", expected_return=0.085, volatility=0.16),
            AssetClassAssumption(id="intl_equity", name="International Equities", expected_return=0.080, volatility=0.18),
            AssetClassAssumption(id="bonds", name="US Aggregate Bonds", expected_return=0.042, volatility=0.06),
            AssetClassAssumption(id="cash", name="Cash / Money Market", expected_return=0.030, volatility=0.015),
        ]
    )
    correlation_matrix: List[List[float]] = Field(
        default_factory=lambda: [
            [1.00, 0.85, 0.15, 0.05],
            [0.85, 1.00, 0.15, 0.05],
            [0.15, 0.15, 1.00, 0.25],
            [0.05, 0.05, 0.25, 1.00],
        ]
    )
    account_allocations: Dict[str, Dict[str, float]] = Field(default_factory=dict)


class MonteCarloRequest(BaseModel):
    simulation: SimulationRequest
    mc_settings: MonteCarloSettings = Field(default_factory=MonteCarloSettings)


class PercentileBandPoint(BaseModel):
    year_index: int
    calendar_year: int
    age: int
    p10_portfolio: float
    p25_portfolio: float
    p50_portfolio: float
    p75_portfolio: float
    p90_portfolio: float
    p50_taxes_paid: float
    survival_rate_at_age: float = Field(..., description="Percentage of trials with portfolio > $0 at this age")


class MonteCarloResponse(BaseModel):
    num_trials: int
    probability_of_success: float = Field(..., description="0.0 to 1.0 fraction of trials with zero shortfall")
    principal_preservation_rate: float = Field(
        ..., description="Fraction of trials ending with terminal portfolio >= retirement-date portfolio"
    )
    median_terminal_portfolio: float
    p10_terminal_portfolio: float
    p90_terminal_portfolio: float
    median_lifetime_taxes: float
    trajectory: List[PercentileBandPoint]