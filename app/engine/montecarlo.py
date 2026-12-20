import numpy as np
from typing import List
from app.schemas.montecarlo import (
    MonteCarloRequest,
    MonteCarloResponse,
    PercentileBandPoint,
)
from app.engine.deterministic import (
    _compute_social_security_benefit,
)
from app.engine.taxes import resolve_state_config
from app.engine.spending import resolve_annual_living_expenses


def run_montecarlo_simulation(req: MonteCarloRequest) -> MonteCarloResponse:
    sim = req.simulation
    mc = req.mc_settings
    params = sim.parameters
    tax_cfg = sim.tax_config
    spending_phases = getattr(params, "spending_phases", None)

    num_trials = mc.num_trials
    num_years = params.end_age - params.current_age + 1
    rng = np.random.default_rng(mc.random_seed)

    # Portfolio return mean & volatility from asset_classes / fallback
    if mc.asset_classes:
        means = np.array([ac.expected_return for ac in mc.asset_classes], dtype=float)
        vols = np.array([ac.volatility for ac in mc.asset_classes], dtype=float)
        corr = np.array(mc.correlation_matrix, dtype=float)
        if corr.shape != (len(means), len(means)):
            corr = np.eye(len(means))
        cov = np.outer(vols, vols) * corr
        # Portfolio weights: balance-weighted from account_allocations if provided, else balanced default
        asset_ids = [ac.id for ac in mc.asset_classes]
        weights = None
        if mc.account_allocations and sim.accounts:
            total_bal = sum(a.balance for a in sim.accounts)
            if total_bal > 0:
                agg = np.zeros(len(means), dtype=float)
                matched = False
                for acct in sim.accounts:
                    alloc = mc.account_allocations.get(acct.id)
                    if alloc:
                        w_acct = np.array([float(alloc.get(aid, 0.0)) for aid in asset_ids], dtype=float)
                        w_sum = w_acct.sum()
                        if w_sum > 0:
                            agg += (acct.balance / total_bal) * (w_acct / w_sum)
                            matched = True
                if matched and agg.sum() > 0:
                    weights = agg / agg.sum()

        if weights is None:
            weights = np.array([0.50, 0.20, 0.25, 0.05])
            if len(weights) != len(means):
                weights = np.ones(len(means)) / len(means)
        port_mean = float(weights @ means)
        port_vol = float(np.sqrt(weights @ cov @ weights))
    else:
        port_mean = params.default_return_rate
        port_vol = 0.12

    # Generate correlated-free annual portfolio returns & inflation shocks
    annual_returns = rng.normal(loc=port_mean, scale=port_vol, size=(num_trials, num_years))
    annual_inflation = rng.normal(
        loc=params.inflation_rate,
        scale=mc.inflation_volatility,
        size=(num_trials, num_years),
    )

    initial_total = sum(a.balance for a in sim.accounts)

    portfolios = np.full(num_trials, float(initial_total), dtype=float)
    cum_inflation = np.ones(num_trials, dtype=float)
    lifetime_taxes = np.zeros(num_trials, dtype=float)
    had_shortfall = np.zeros(num_trials, dtype=bool)
    ret_date_portfolios = np.full(num_trials, float(initial_total), dtype=float)

    trajectory: List[PercentileBandPoint] = []

    for year_idx in range(num_years):
        age = params.current_age + year_idx
        cal_year = params.base_calendar_year + year_idx
        active_state = resolve_state_config(cal_year, tax_cfg.state_schedules)

        if year_idx > 0:
            cum_inflation *= np.maximum(0.95, 1.0 + annual_inflation[:, year_idx])

        # Portfolio growth + pre-retirement contributions (with per-account annual increase)
        portfolios = portfolios * (1.0 + annual_returns[:, year_idx])
        if age < params.retirement_age:
            yearly_contrib_total = sum(
                float(a.annual_contribution)
                * ((1.0 + float(getattr(a, "contribution_growth_rate", 0.0))) ** year_idx)
                for a in sim.accounts
            )
            portfolios += yearly_contrib_total

        if age == params.retirement_age:
            ret_date_portfolios = portfolios.copy()

        # Expenses per trial using cumulative stochastic inflation
        if spending_phases is not None:
            # Resolve scalar real spending factor for age, then scale by trial inflation
            unit_nominal, _ = resolve_annual_living_expenses(
                age=age,
                retirement_age=params.retirement_age,
                base_annual_expenses=params.annual_living_expenses,
                inflation_factor=1.0,
                col_multiplier=active_state.cost_of_living_multiplier,
                phases=spending_phases,
            )
            expenses = unit_nominal * cum_inflation
        else:
            expenses = (
                params.annual_living_expenses
                * active_state.cost_of_living_multiplier
                * cum_inflation
                if age >= params.retirement_age
                else np.zeros(num_trials)
            )

        # Fixed income streams (track SS separately for state exemption)
        ss_income = np.zeros(num_trials, dtype=float)
        pension_income = np.zeros(num_trials, dtype=float)
        for stream in sim.income_streams:
            if stream.type == "social_security" and age >= stream.claim_age:
                base_ss = _compute_social_security_benefit(stream, age, 1.0)
                ss_income += base_ss * (cum_inflation if getattr(stream, "cola_adjusted", True) else 1.0)
            elif stream.type == "pension" and age >= stream.start_age:
                yrs = age - stream.start_age
                pension_income += stream.monthly_benefit * 12.0 * ((1.0 + stream.cola_rate) ** yrs)

        fixed_income = ss_income + pension_income
        net_withdrawal = np.maximum(0.0, expenses - fixed_income)

        # Vectorized effective tax estimate aligned with state config and SS taxation mode
        ss_mode = getattr(tax_cfg, "ss_taxation_mode", "current_law")
        ss_tax_factor = 0.0 if ss_mode == "exempt" else 0.85
        fed_taxable_est = net_withdrawal + pension_income + (ss_income * ss_tax_factor)
        state_base_est = net_withdrawal + pension_income
        if not active_state.exempt_social_security:
            state_base_est = state_base_est + (ss_income * ss_tax_factor)
        if age >= active_state.deduction_eligible_age:
            state_base_est = np.maximum(
                0.0,
                state_base_est - (active_state.annual_retirement_income_deduction * cum_inflation),
            )
        taxes_this_year = (fed_taxable_est * 0.12) + (state_base_est * active_state.effective_rate)
        if age >= params.retirement_age:
            lifetime_taxes += taxes_this_year
            portfolios -= net_withdrawal + taxes_this_year
        else:
            lifetime_taxes += np.minimum(fixed_income, taxes_this_year)

        shortfall_mask = portfolios < 0.0
        had_shortfall |= shortfall_mask
        portfolios = np.maximum(0.0, portfolios)

        p10, p25, p50, p75, p90 = np.percentile(portfolios, [10, 25, 50, 75, 90])
        median_tax = float(np.median(taxes_this_year))
        survival_rate = float(np.mean(portfolios > 0.0))

        trajectory.append(
            PercentileBandPoint(
                year_index=year_idx,
                calendar_year=cal_year,
                age=age,
                p10_portfolio=round(float(p10), 2),
                p25_portfolio=round(float(p25), 2),
                p50_portfolio=round(float(p50), 2),
                p75_portfolio=round(float(p75), 2),
                p90_portfolio=round(float(p90), 2),
                p50_taxes_paid=round(median_tax, 2),
                survival_rate_at_age=round(survival_rate, 4),
            )
        )

    success_rate = float(np.mean(~had_shortfall))
    preservation_rate = float(np.mean(portfolios >= ret_date_portfolios))
    term_p10, term_p50, term_p90 = np.percentile(portfolios, [10, 50, 90])

    return MonteCarloResponse(
        num_trials=num_trials,
        probability_of_success=round(success_rate, 4),
        principal_preservation_rate=round(preservation_rate, 4),
        median_terminal_portfolio=round(float(term_p50), 2),
        p10_terminal_portfolio=round(float(term_p10), 2),
        p90_terminal_portfolio=round(float(term_p90), 2),
        median_lifetime_taxes=round(float(np.median(lifetime_taxes)), 2),
        trajectory=trajectory,
    )


# Alias so both run_montecarlo_simulation and run_monte_carlo_simulation work
run_monte_carlo_simulation = run_montecarlo_simulation