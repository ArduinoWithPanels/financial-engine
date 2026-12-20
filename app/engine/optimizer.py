from copy import deepcopy
from app.schemas.optimization import (
    MaxIncomeObjective,
    MaxIncomeRequest,
    MaxIncomeResponse,
    RothConversionRequest,
    RothConversionResponse,
    RothStrategyEvaluation,
)
from app.schemas.montecarlo import MonteCarloRequest
from app.schemas.simulation import TaxTreatment
from app.engine.montecarlo import run_monte_carlo_simulation
from app.engine.deterministic import run_deterministic_simulation
from app.engine.taxes import get_rmd_start_age


def _metric_for_objective(mc_res, objective: MaxIncomeObjective) -> float:
    if objective == MaxIncomeObjective.AVOID_RUIN:
        return mc_res.probability_of_success
    return mc_res.principal_preservation_rate


def _apply_candidate_spending(sim, candidate_spend: float, base_spend: float, scale_overrides: bool) -> None:
    sim.parameters.annual_living_expenses = candidate_spend
    if scale_overrides and base_spend > 0 and sim.parameters.spending_phases.enabled:
        scale = candidate_spend / base_spend
        sp = sim.parameters.spending_phases
        for phase in (sp.go_go, sp.slow_go, sp.no_go):
            if phase.annual_budget_override is not None:
                phase.annual_budget_override = phase.annual_budget_override * scale


def optimize_max_income(req: MaxIncomeRequest) -> MaxIncomeResponse:
    """
    Uses binary search over annual_living_expenses to find the maximum sustainable
    spending level meeting target_confidence for the chosen objective
    (preserve_principal or avoid_ruin).
    """
    low = req.min_annual_spending
    high = req.max_annual_spending
    if high < low:
        low, high = high, low

    base_spend = req.simulation.parameters.annual_living_expenses
    best_spend = low
    best_conf = 0.0
    best_pos = 0.0
    best_ppr = 0.0
    best_median_terminal = 0.0
    found_feasible = False
    iterations = 0

    # Lock seed during optimization so stochastic noise doesn't bounce the bisection search
    fixed_mc = deepcopy(req.mc_settings)
    if fixed_mc.random_seed is None:
        fixed_mc.random_seed = 42

    for _ in range(12):  # 12 iterations narrows a $370k range to within ~$90/yr
        iterations += 1
        mid = (low + high) / 2.0

        candidate_sim = deepcopy(req.simulation)
        _apply_candidate_spending(candidate_sim, mid, base_spend, req.scale_phase_overrides)

        mc_res = run_monte_carlo_simulation(
            MonteCarloRequest(simulation=candidate_sim, mc_settings=fixed_mc)
        )
        metric = _metric_for_objective(mc_res, req.objective)

        if metric >= req.target_confidence:
            found_feasible = True
            best_spend = mid
            best_conf = metric
            best_pos = mc_res.probability_of_success
            best_ppr = mc_res.principal_preservation_rate
            best_median_terminal = mc_res.median_terminal_portfolio
            low = mid
        else:
            high = mid

        if (high - low) < 250.0:
            break

    if not found_feasible:
        # Report actual metrics at min_annual_spending rather than 0.0
        floor_sim = deepcopy(req.simulation)
        _apply_candidate_spending(floor_sim, req.min_annual_spending, base_spend, req.scale_phase_overrides)
        floor_mc = run_monte_carlo_simulation(
            MonteCarloRequest(simulation=floor_sim, mc_settings=fixed_mc)
        )
        best_spend = req.min_annual_spending
        best_conf = _metric_for_objective(floor_mc, req.objective)
        best_pos = floor_mc.probability_of_success
        best_ppr = floor_mc.principal_preservation_rate
        best_median_terminal = floor_mc.median_terminal_portfolio

    return MaxIncomeResponse(
        objective=req.objective,
        optimal_annual_spending=round(best_spend, 2),
        achieved_confidence=round(best_conf, 4),
        probability_of_success=round(best_pos, 4),
        principal_preservation_rate=round(best_ppr, 4),
        median_terminal_portfolio=round(best_median_terminal, 2),
        iterations_run=iterations,
    )


def _evaluate_heir_after_tax_wealth(
    terminal_by_treatment: dict[str, float],
    heir_marginal_rate: float,
) -> tuple[float, float]:
    """
    Applies SECURE Act 10-year ordinary income tax on Tax-Deferred balances,
    0% tax on Roth (Tax-Free), and step-up in basis on Taxable brokerage at death.
    """
    roth_val = terminal_by_treatment.get(TaxTreatment.TAX_FREE.value, 0.0)
    taxable_val = terminal_by_treatment.get(TaxTreatment.TAXABLE.value, 0.0)
    deferred_val = terminal_by_treatment.get(TaxTreatment.TAX_DEFERRED.value, 0.0)

    heir_tax = deferred_val * heir_marginal_rate
    net_heir_wealth = roth_val + taxable_val + (deferred_val - heir_tax)
    return net_heir_wealth, heir_tax


def optimize_roth_conversions(req: RothConversionRequest) -> RothConversionResponse:
    """
    Evaluates annual Roth conversion bracket ceilings (e.g., filling 12%, 22%, 24% brackets)
    prior to RMD start age using full year-by-year deterministic simulation.
    """
    base_sim = req.simulation
    rmd_age = get_rmd_start_age(base_sim.tax_config.birth_year, base_sim.tax_config.rmd_rules)
    stop_conv_age = req.conversion_end_age if req.conversion_end_age is not None else rmd_age

    # Baseline (0% conversion target)
    baseline_res = run_deterministic_simulation(base_sim)
    base_final_buckets = baseline_res.projections[-1].balances_by_treatment if baseline_res.projections else {}
    base_heir_net, base_heir_tax = _evaluate_heir_after_tax_wealth(
        base_final_buckets, req.heir_marginal_tax_rate
    )

    evaluations: list[RothStrategyEvaluation] = [
        RothStrategyEvaluation(
            target_bracket_ceiling=0.0,
            lifetime_owner_taxes=round(baseline_res.lifetime_taxes, 2),
            estimated_heir_taxes=round(base_heir_tax, 2),
            combined_lifetime_taxes=round(baseline_res.lifetime_taxes + base_heir_tax, 2),
            terminal_after_tax_heir_wealth=round(base_heir_net, 2),
        )
    ]

    for bracket_rate in req.candidate_bracket_ceilings:
        conv_res = run_deterministic_simulation(
            base_sim,
            roth_conversion_ceiling=bracket_rate,
            roth_conversion_end_age=stop_conv_age,
        )
        final_buckets = conv_res.projections[-1].balances_by_treatment if conv_res.projections else {}
        heir_net, heir_tax = _evaluate_heir_after_tax_wealth(final_buckets, req.heir_marginal_tax_rate)
        total_owner_tax = conv_res.lifetime_taxes

        evaluations.append(
            RothStrategyEvaluation(
                target_bracket_ceiling=bracket_rate,
                lifetime_owner_taxes=round(total_owner_tax, 2),
                estimated_heir_taxes=round(heir_tax, 2),
                combined_lifetime_taxes=round(total_owner_tax + heir_tax, 2),
                terminal_after_tax_heir_wealth=round(heir_net, 2),
            )
        )

    best_eval = max(evaluations, key=lambda e: e.terminal_after_tax_heir_wealth)

    return RothConversionResponse(
        recommended_bracket_ceiling=best_eval.target_bracket_ceiling,
        net_heir_wealth_gain_vs_baseline=round(best_eval.terminal_after_tax_heir_wealth - base_heir_net, 2),
        evaluations=evaluations,
    )
