from fastapi import APIRouter
from app.schemas.optimization import (
    MaxIncomeRequest,
    MaxIncomeResponse,
    RothConversionRequest,
    RothConversionResponse,
)
from app.engine.optimizer import optimize_max_income, optimize_roth_conversions

router = APIRouter(prefix="/api/v1/optimize", tags=["Optimization"])


@router.post("/max-income", response_model=MaxIncomeResponse)
def find_max_sustainable_income(payload: MaxIncomeRequest):
    """
    Solves for the highest inflation-adjusted annual spending that meets
    the target Monte Carlo confidence level for the chosen objective
    (preserve_principal or avoid_ruin).
    """
    return optimize_max_income(payload)


@router.post("/roth-conversions", response_model=RothConversionResponse)
def find_optimal_roth_conversions(payload: RothConversionRequest):
    """
    Evaluates annual Roth conversion bracket ceilings to minimize combined
    owner + SECURE Act 10-year beneficiary tax burden.
    """
    return optimize_roth_conversions(payload)