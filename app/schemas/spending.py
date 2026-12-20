from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field, model_validator


class SpendingPhaseName(str, Enum):
    GO_GO = "go_go"
    SLOW_GO = "slow_go"
    NO_GO = "no_go"


class PhaseConfig(BaseModel):
    enabled: bool = True
    start_age: int = Field(..., ge=40, le=120)
    end_age: int = Field(..., ge=40, le=120)
    # Supports either an explicit annual dollar budget (in today's dollars) OR a multiplier on base spending
    annual_budget_override: Optional[float] = Field(
        default=None, ge=0.0, description="Explicit annual spend in today's dollars; overrides multiplier if set"
    )
    spending_multiplier: float = Field(
        default=1.0, ge=0.0, le=3.0, description="Multiplier applied to base annual_living_expenses (e.g., 1.15 for Go-Go)"
    )
    # Optional real (above-inflation) annual drift rate (e.g., -0.01 for 1% annual real taper during Slow-Go)
    real_annual_drift: float = Field(
        default=0.0, ge=-0.15, le=0.15, description="Annual real growth/taper rate relative to inflation"
    )
    # Optional one-time or recurring healthcare/LTC buffer added during this phase (today's dollars)
    healthcare_buffer_annual: float = Field(
        default=0.0, ge=0.0, description="Additional annual medical/assisted-living buffer in today's dollars"
    )


class RetirementSpendingPhases(BaseModel):
    enabled: bool = Field(
        default=False,
        description="When False, engines fall back to flat annual_living_expenses",
    )
    go_go: PhaseConfig = Field(
        default_factory=lambda: PhaseConfig(
            start_age=63,
            end_age=74,
            spending_multiplier=1.15,
            real_annual_drift=0.0,
            healthcare_buffer_annual=0.0,
        )
    )
    slow_go: PhaseConfig = Field(
        default_factory=lambda: PhaseConfig(
            start_age=75,
            end_age=84,
            spending_multiplier=0.90,
            real_annual_drift=-0.01,
            healthcare_buffer_annual=4000.0,
        )
    )
    no_go: PhaseConfig = Field(
        default_factory=lambda: PhaseConfig(
            start_age=85,
            end_age=120,
            spending_multiplier=0.75,
            real_annual_drift=0.0,
            healthcare_buffer_annual=25000.0,
        )
    )

    @model_validator(mode="after")
    def validate_phase_boundaries(self) -> "RetirementSpendingPhases":
        if self.enabled:
            if self.go_go.start_age > self.go_go.end_age:
                raise ValueError("go_go.start_age must be <= go_go.end_age")
            if self.slow_go.start_age > self.slow_go.end_age:
                raise ValueError("slow_go.start_age must be <= slow_go.end_age")
            if self.no_go.start_age > self.no_go.end_age:
                raise ValueError("no_go.start_age must be <= no_go.end_age")
        return self