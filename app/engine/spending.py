from typing import Tuple
from app.schemas.spending import RetirementSpendingPhases, PhaseConfig, SpendingPhaseName


def resolve_annual_living_expenses(
    age: int,
    retirement_age: int,
    base_annual_expenses: float,
    inflation_factor: float,
    col_multiplier: float,
    phases: RetirementSpendingPhases,
) -> Tuple[float, str]:
    """
    Computes inflation- and COL-adjusted living expenses for a given age,
    applying Go-Go / Slow-Go / No-Go phase multipliers, real drift, and healthcare buffers.
    Returns (nominal_expenses_for_year, active_phase_label).
    """
    if age < retirement_age:
        return 0.0, "pre_retirement"

    if not phases.enabled:
        return base_annual_expenses * inflation_factor * col_multiplier, "flat_baseline"

    # Determine which phase applies to current age
    active_phase: PhaseConfig | None = None
    phase_label = "flat_baseline"

    ordered_phases = [
        (SpendingPhaseName.GO_GO.value, phases.go_go),
        (SpendingPhaseName.SLOW_GO.value, phases.slow_go),
        (SpendingPhaseName.NO_GO.value, phases.no_go),
    ]

    for label, cfg in ordered_phases:
        if cfg.enabled and cfg.start_age <= age <= cfg.end_age:
            active_phase = cfg
            phase_label = label
            break

    if active_phase is None:
        return base_annual_expenses * inflation_factor * col_multiplier, "unassigned_phase"

    # Base real budget in today's dollars
    real_core_spend = (
        active_phase.annual_budget_override
        if active_phase.annual_budget_override is not None
        else (base_annual_expenses * active_phase.spending_multiplier)
    )

    # Apply optional intra-phase real drift (e.g., gradual 1%/yr taper in Slow-Go)
    years_in_phase = max(0, age - active_phase.start_age)
    drift_factor = (1.0 + active_phase.real_annual_drift) ** years_in_phase

    total_real_spend = (real_core_spend * drift_factor) + active_phase.healthcare_buffer_annual
    nominal_spend = total_real_spend * inflation_factor * col_multiplier

    return nominal_spend, phase_label