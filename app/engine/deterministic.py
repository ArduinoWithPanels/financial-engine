from typing import Dict, List, Optional, Tuple
from app.schemas.simulation import (
    SimulationRequest,
    YearlyProjection,
    SimulationResponse,
    TaxTreatment,
)
from app.engine.spending import resolve_annual_living_expenses
from app.engine.taxes import (
    calculate_annual_taxes,
    calculate_rmd_amount,
    get_rmd_start_age,
    resolve_state_config,
    resolve_tax_schedule,
)


def _compute_social_security_benefit(
    stream, age: int, inflation_factor: float
) -> float:
    if age < stream.claim_age:
        return 0.0
    # Approximate early/delayed adjustment relative to FRA (67 default)
    months_diff = (stream.claim_age - stream.full_retirement_age) * 12.0
    if months_diff < 0:
        # 5/9% per month for first 36 months, 5/12% thereafter
        early = abs(months_diff)
        reduction = min(early, 36) * (5.0 / 9.0 / 100.0) + max(0.0, early - 36) * (5.0 / 12.0 / 100.0)
        factor = max(0.70, 1.0 - reduction)
    else:
        # Delayed retirement credits: 8% per year (2/3% per month)
        factor = 1.0 + months_diff * (2.0 / 3.0 / 100.0)

    annual = stream.pia_monthly * 12.0 * factor
    if getattr(stream, "cola_adjusted", True):
        annual *= inflation_factor
    return annual


def _get_active_state_schedule(tax_config, calendar_year: int):
    """Kept for backward compatibility; delegates to date-aware tax resolver."""
    return resolve_state_config(calendar_year, getattr(tax_config, "state_schedules", []))


def _withdraw_from_treatment(
    balances: Dict[str, float],
    treatments: Dict[str, str],
    treatment_type: str,
    amount: float,
) -> float:
    if amount <= 0:
        return 0.0
    remaining = amount
    taken_total = 0.0
    for aid, t_type in treatments.items():
        if t_type == treatment_type and balances[aid] > 0:
            take = min(balances[aid], remaining)
            balances[aid] -= take
            remaining -= take
            taken_total += take
            if remaining <= 1e-9:
                break
    return taken_total


def _withdraw_ordered(
    balances: Dict[str, float],
    treatments: Dict[str, str],
    amount: float,
    order: Tuple[str, ...] = ("taxable", "tax_deferred", "tax_free"),
) -> Tuple[float, float, float, float]:
    remaining = max(0.0, amount)
    taken = {"taxable": 0.0, "tax_deferred": 0.0, "tax_free": 0.0}
    for t_type in order:
        if remaining <= 1e-9:
            break
        got = _withdraw_from_treatment(balances, treatments, t_type, remaining)
        taken[t_type] += got
        remaining -= got
    return taken["taxable"], taken["tax_deferred"], taken["tax_free"], max(0.0, remaining)


def _deposit_to_treatment(
    balances: Dict[str, float],
    treatments: Dict[str, str],
    treatment_type: str,
    amount: float,
    fallback_id: str,
) -> None:
    if amount <= 0:
        return
    for aid, t_type in treatments.items():
        if t_type == treatment_type:
            balances[aid] += amount
            return
    # Ensure surplus/conversions are never lost if user has no account of that type
    treatments[fallback_id] = treatment_type
    balances[fallback_id] = balances.get(fallback_id, 0.0) + amount


def _compute_bracket_conversion_room(
    calendar_year: int,
    age: int,
    inflation_rate: float,
    current_ordinary_ex_ss: float,
    taxable_ss: float,
    tax_cfg,
    target_ceiling_rate: float,
) -> float:
    schedule = resolve_tax_schedule(calendar_year, tax_cfg.tax_schedules)
    status = tax_cfg.filing_status
    years_from_base = max(0, calendar_year - schedule.base_year)
    bracket_index = ((1.0 + inflation_rate) ** years_from_base) if schedule.index_brackets_to_inflation else 1.0

    std_ded = schedule.standard_deduction[status] * bracket_index
    if age >= 65:
        std_ded += schedule.age_65_extra_deduction[status] * bracket_index

    target_ceiling = 0.0
    for b in schedule.ordinary_brackets[status]:
        if b.rate <= target_ceiling_rate and b.up_to is not None:
            target_ceiling = b.up_to * bracket_index

    if target_ceiling <= 0:
        return 0.0

    current_taxable_ord = max(0.0, (current_ordinary_ex_ss + taxable_ss) - std_ded)
    return max(0.0, target_ceiling - current_taxable_ord)


def run_deterministic_simulation(
    req: SimulationRequest,
    roth_conversion_ceiling: Optional[float] = None,
    roth_conversion_end_age: Optional[int] = None,
) -> SimulationResponse:
    params = req.parameters
    tax_cfg = req.tax_config
    spending_phases = getattr(params, "spending_phases", None)

    balances: Dict[str, float] = {a.id: float(a.balance) for a in req.accounts}
    treatments: Dict[str, str] = {
        a.id: (a.tax_treatment.value if isinstance(a.tax_treatment, TaxTreatment) else str(a.tax_treatment))
        for a in req.accounts
    }
    contribs: Dict[str, float] = {a.id: float(a.annual_contribution) for a in req.accounts}
    contrib_growth: Dict[str, float] = {
        a.id: float(getattr(a, "contribution_growth_rate", 0.0)) for a in req.accounts
    }

    rmd_start_age = get_rmd_start_age(tax_cfg.birth_year, tax_cfg.rmd_rules)
    conv_end_age = roth_conversion_end_age if roth_conversion_end_age is not None else rmd_start_age

    projections: List[YearlyProjection] = []
    lifetime_taxes = 0.0
    shortfall_years = 0

    for year_idx in range(params.end_age - params.current_age + 1):
        age = params.current_age + year_idx
        cal_year = params.base_calendar_year + year_idx
        inflation_factor = (1.0 + params.inflation_rate) ** year_idx
        active_state = resolve_state_config(cal_year, tax_cfg.state_schedules)

        # Snapshot prior year-end tax-deferred total before current-year growth for RMD
        prior_deferred_total = sum(
            max(0.0, balances[aid]) for aid, t in treatments.items() if t == "tax_deferred"
        )

        # 1. Growth & pre-retirement contributions (with per-account annual increase)
        for aid in list(balances.keys()):
            balances[aid] *= 1.0 + params.default_return_rate
            if age < params.retirement_age and aid in contribs:
                growth_factor = (1.0 + contrib_growth[aid]) ** year_idx
                balances[aid] += contribs[aid] * growth_factor

        # 2. Living expenses (supports optional Go-Go / Slow-Go / No-Go phases)
        if spending_phases is not None:
            living_expenses, phase_label = resolve_annual_living_expenses(
                age=age,
                retirement_age=params.retirement_age,
                base_annual_expenses=params.annual_living_expenses,
                inflation_factor=inflation_factor,
                col_multiplier=active_state.cost_of_living_multiplier,
                phases=spending_phases,
            )
        else:
            living_expenses = (
                params.annual_living_expenses * inflation_factor * active_state.cost_of_living_multiplier
                if age >= params.retirement_age
                else 0.0
            )
            phase_label = "pre_retirement" if age < params.retirement_age else "flat_baseline"

        # 3. Fixed income streams (Social Security + Pensions)
        ss_income = 0.0
        pension_income = 0.0
        for stream in req.income_streams:
            if stream.type == "social_security":
                ss_income += _compute_social_security_benefit(stream, age, inflation_factor)
            elif stream.type == "pension" and age >= stream.start_age:
                yrs = age - stream.start_age
                pension_income += stream.monthly_benefit * 12.0 * ((1.0 + stream.cola_rate) ** yrs)

        guaranteed_income = ss_income + pension_income

        # 4. Mandatory RMD & optional QCD
        rmd_required = calculate_rmd_amount(
            age=age,
            prior_year_end_balance=prior_deferred_total,
            birth_year=tax_cfg.birth_year,
            rules=tax_cfg.rmd_rules,
        )
        rmd_wd = _withdraw_from_treatment(balances, treatments, "tax_deferred", rmd_required)

        qcd_applied = 0.0
        if (
            tax_cfg.rmd_rules.annual_qcd_amount > 0
            and age >= tax_cfg.rmd_rules.qcd_start_age
            and rmd_wd > 0
        ):
            qcd_nominal = tax_cfg.rmd_rules.annual_qcd_amount * inflation_factor
            qcd_applied = min(rmd_wd, qcd_nominal)

        rmd_spendable = rmd_wd - qcd_applied
        available_cash = guaranteed_income + rmd_spendable

        # 5. Withdrawals to cover living expenses + taxes (fixed-point iteration)
        taxable_wd = 0.0
        extra_deferred_wd = 0.0
        roth_wd = 0.0
        shortfall = 0.0
        roth_conversion_amt = 0.0

        if age >= params.retirement_age:
            est_tax = 0.0
            base_balances = balances.copy()
            base_treatments = treatments.copy()
            tax_info = {}

            for _ in range(6):
                trial_bal = base_balances.copy()
                cash_needed = max(0.0, living_expenses + est_tax - available_cash)
                t_wd, d_wd, r_wd, rem = _withdraw_ordered(trial_bal, base_treatments, cash_needed)

                ordinary_ex_ss = pension_income + rmd_wd + d_wd
                cap_gains = t_wd * getattr(tax_cfg, "taxable_account_gain_ratio", 0.5)
                tax_info = calculate_annual_taxes(
                    calendar_year=cal_year,
                    age=age,
                    inflation_factor=inflation_factor,
                    ordinary_income_ex_ss=ordinary_ex_ss,
                    gross_ss_income=ss_income,
                    cap_gains_income=cap_gains,
                    qcd_amount=qcd_applied,
                    tax_config=tax_cfg,
                    base_calendar_year=params.base_calendar_year,
                    inflation_rate=params.inflation_rate,
                )
                new_tax = tax_info["total_tax"]
                taxable_wd, extra_deferred_wd, roth_wd, shortfall = t_wd, d_wd, r_wd, rem
                if abs(new_tax - est_tax) < 1.0:
                    balances = trial_bal
                    break
                est_tax = new_tax
            else:
                balances = trial_bal

            # Reinvest surplus guaranteed income / excess RMD into taxable bucket
            surplus = max(0.0, available_cash - (living_expenses + tax_info["total_tax"]))
            if surplus > 0:
                _deposit_to_treatment(balances, treatments, "taxable", surplus, "_surplus_taxable")

            # 6. Optional bracket-filling Roth conversion
            if (
                roth_conversion_ceiling is not None
                and roth_conversion_ceiling > 0
                and age < conv_end_age
            ):
                base_ordinary_ex_ss = pension_income + rmd_wd + extra_deferred_wd
                room = _compute_bracket_conversion_room(
                    calendar_year=cal_year,
                    age=age,
                    inflation_rate=params.inflation_rate,
                    current_ordinary_ex_ss=max(0.0, base_ordinary_ex_ss - qcd_applied),
                    taxable_ss=tax_info["taxable_ss"],
                    tax_cfg=tax_cfg,
                    target_ceiling_rate=roth_conversion_ceiling,
                )
                if room > 0:
                    roth_conversion_amt = _withdraw_from_treatment(
                        balances, treatments, "tax_deferred", room
                    )
                    if roth_conversion_amt > 0:
                        _deposit_to_treatment(
                            balances, treatments, "tax_free", roth_conversion_amt, "_roth_converted"
                        )
                        prev_tax = tax_info["total_tax"]
                        cap_gains = taxable_wd * getattr(tax_cfg, "taxable_account_gain_ratio", 0.5)
                        tax_info = calculate_annual_taxes(
                            calendar_year=cal_year,
                            age=age,
                            inflation_factor=inflation_factor,
                            ordinary_income_ex_ss=base_ordinary_ex_ss + roth_conversion_amt,
                            gross_ss_income=ss_income,
                            cap_gains_income=cap_gains,
                            qcd_amount=qcd_applied,
                            tax_config=tax_cfg,
                            base_calendar_year=params.base_calendar_year,
                            inflation_rate=params.inflation_rate,
                        )
                        delta_tax = max(0.0, tax_info["total_tax"] - prev_tax)
                        if delta_tax > 0:
                            # Pay conversion tax outside-in: taxable -> tax_free -> tax_deferred
                            _, _, _, rem_tax = _withdraw_ordered(
                                balances,
                                treatments,
                                delta_tax,
                                order=("taxable", "tax_free", "tax_deferred"),
                            )
                            shortfall += rem_tax
        else:
            # Pre-retirement: compute taxes on any active pension/SS/RMD streams
            ordinary_ex_ss = pension_income + rmd_wd
            tax_info = calculate_annual_taxes(
                calendar_year=cal_year,
                age=age,
                inflation_factor=inflation_factor,
                ordinary_income_ex_ss=ordinary_ex_ss,
                gross_ss_income=ss_income,
                cap_gains_income=0.0,
                qcd_amount=qcd_applied,
                tax_config=tax_cfg,
                base_calendar_year=params.base_calendar_year,
                inflation_rate=params.inflation_rate,
            )

        if shortfall > 1.0:
            shortfall_years += 1

        total_tax = tax_info["total_tax"]
        lifetime_taxes += total_tax

        total_withdrawals = rmd_wd + taxable_wd + extra_deferred_wd + roth_wd

        # Group balances by tax treatment
        by_treatment = {"taxable": 0.0, "tax_deferred": 0.0, "tax_free": 0.0}
        for aid, bal in balances.items():
            t_type = treatments[aid]
            by_treatment[t_type] = by_treatment.get(t_type, 0.0) + max(0.0, bal)

        total_portfolio = sum(by_treatment.values())

        projections.append(
            YearlyProjection(
                year_index=year_idx,
                calendar_year=cal_year,
                age=age,
                inflation_factor=round(inflation_factor, 6),
                living_expenses=round(living_expenses, 2),
                spending_phase=phase_label,
                gross_income=round(guaranteed_income, 2),
                guaranteed_income=round(guaranteed_income, 2),
                rmd_required=round(rmd_required, 2),
                qcd_applied=round(qcd_applied, 2),
                roth_conversion=round(roth_conversion_amt, 2),
                withdrawals=round(total_withdrawals, 2),
                portfolio_withdrawal_gross=round(total_withdrawals, 2),
                agi=round(tax_info["agi"], 2),
                taxable_ss=round(tax_info["taxable_ss"], 2),
                federal_tax=round(tax_info["federal_tax"], 2),
                state_tax=round(tax_info["state_tax"], 2),
                state_code=tax_info["state_code"],
                marginal_tax_rate=round(tax_info["marginal_rate"], 4),
                taxes_paid=round(total_tax, 2),
                shortfall=round(shortfall, 2),
                total_portfolio=round(total_portfolio, 2),
                balances_by_treatment={k: round(v, 2) for k, v in by_treatment.items()},
            )
        )

    terminal_portfolio = projections[-1].total_portfolio if projections else 0.0
    rounded_taxes = round(lifetime_taxes, 2)
    return SimulationResponse(
        scenario_name=req.scenario_name,
        success=(shortfall_years == 0),
        terminal_portfolio=round(terminal_portfolio, 2),
        lifetime_taxes=rounded_taxes,
        total_taxes_paid=rounded_taxes,
        shortfall_years=shortfall_years,
        projections=projections,
    )
