from enum import Enum
from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class FilingStatus(str, Enum):
    SINGLE = "single"
    MARRIED_FILING_JOINTLY = "married_filing_jointly"
    HEAD_OF_HOUSEHOLD = "head_of_household"


class TaxBracket(BaseModel):
    rate: float = Field(..., ge=0.0, le=1.0, description="e.g., 0.22 for 22%")
    up_to: Optional[float] = Field(
        None, description="Upper taxable income limit in base_year dollars; None for top bracket"
    )


class TaxSchedule(BaseModel):
    regime_id: str
    name: str
    base_year: int = 2026
    effective_start_year: int = 2026
    effective_end_year: Optional[int] = None
    index_brackets_to_inflation: bool = True
    surtax_multiplier: float = Field(default=1.0, ge=0.5, le=2.0)
    standard_deduction: dict[FilingStatus, float]
    age_65_extra_deduction: dict[FilingStatus, float]
    ordinary_brackets: dict[FilingStatus, List[TaxBracket]]
    cap_gains_brackets: dict[FilingStatus, List[TaxBracket]]
    niit_rate: float = 0.038
    niit_threshold: dict[FilingStatus, float] = Field(
        default_factory=lambda: {
            FilingStatus.SINGLE: 200000.0,
            FilingStatus.MARRIED_FILING_JOINTLY: 250000.0,
            FilingStatus.HEAD_OF_HOUSEHOLD: 200000.0,
        }
    )
    index_niit_threshold: bool = False


class RMDRules(BaseModel):
    enabled: bool = True
    birth_year_start_ages: dict[int, int] = Field(
        default_factory=lambda: {
            1960: 75,
            1951: 73,
            1900: 72,
        }
    )
    manual_start_age_override: Optional[int] = Field(None, ge=65, le=85)
    exempt_roth_accounts: bool = True
    annual_qcd_amount: float = Field(
        default=0.0, ge=0.0, description="Qualified Charitable Distribution in today's dollars"
    )
    qcd_start_age: int = Field(default=70)
    custom_divisors: Optional[dict[int, float]] = None


class StateTaxConfig(BaseModel):
    state_code: str = Field(default="CO", description="Two-letter state code, e.g., CO, TX, FL, WY")
    effective_start_year: int = 2026
    effective_end_year: Optional[int] = None
    effective_rate: float = Field(default=0.044, ge=0.0, le=0.15)
    exempt_social_security: bool = True
    annual_retirement_income_deduction: float = Field(
        default=24000.0, ge=0.0, description="Annual state exclusion for pension/IRA withdrawals"
    )
    deduction_eligible_age: int = Field(default=65)
    cost_of_living_multiplier: float = Field(
        default=1.0,
        ge=0.5,
        le=2.5,
        description="Multiplier applied to living expenses while residing in this state",
    )


class TaxConfiguration(BaseModel):
    filing_status: FilingStatus = FilingStatus.MARRIED_FILING_JOINTLY
    birth_year: int = 1976
    spouse_birth_year: Optional[int] = None
    switch_to_single_on_spouse_death: bool = True
    ss_taxation_mode: Literal["current_law", "exempt", "flat_85_pct"] = "current_law"
    taxable_account_gain_ratio: float = Field(default=0.50, ge=0.0, le=1.0)
    rmd_rules: RMDRules = Field(default_factory=RMDRules)
    state_schedules: List[StateTaxConfig] = Field(default_factory=list)
    tax_schedules: List[TaxSchedule] = Field(default_factory=list)