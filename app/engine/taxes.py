from typing import Tuple
from app.schemas.tax import (
    FilingStatus,
    TaxBracket,
    TaxSchedule,
    TaxConfiguration,
    StateTaxConfig,
    RMDRules,
)

# IRS Uniform Lifetime Table (Publication 590-B)
IRS_UNIFORM_LIFETIME_TABLE: dict[int, float] = {
    72: 27.4, 73: 26.5, 74: 25.5, 75: 24.6, 76: 23.7, 77: 22.9, 78: 22.0, 79: 21.1,
    80: 20.2, 81: 19.4, 82: 18.5, 83: 17.7, 84: 16.8, 85: 16.0, 86: 15.2, 87: 14.4,
    88: 13.7, 89: 12.9, 90: 12.2, 91: 11.5, 92: 10.8, 93: 10.1, 94: 9.5, 95: 8.9,
    96: 8.4, 97: 7.8, 98: 7.3, 99: 6.8, 100: 6.4, 101: 6.0, 102: 5.6, 103: 5.2,
    104: 4.9, 105: 4.6, 106: 4.3, 107: 4.1, 108: 3.9, 109: 3.7, 110: 3.5,
}


def get_default_2026_schedule() -> TaxSchedule:
    """Provides baseline 2026 federal tax brackets and deductions."""
    return TaxSchedule(
        regime_id="fed_2026_baseline",
        name="2026 Federal Baseline",
        base_year=2026,
        effective_start_year=2026,
        effective_end_year=None,
        index_brackets_to_inflation=True,
        surtax_multiplier=1.0,
        standard_deduction={
            FilingStatus.SINGLE: 16100.0,
            FilingStatus.MARRIED_FILING_JOINTLY: 32200.0,
            FilingStatus.HEAD_OF_HOUSEHOLD: 24150.0,
        },
        age_65_extra_deduction={
            FilingStatus.SINGLE: 2050.0,
            FilingStatus.MARRIED_FILING_JOINTLY: 3300.0,
            FilingStatus.HEAD_OF_HOUSEHOLD: 2050.0,
        },
        ordinary_brackets={
            FilingStatus.SINGLE: [
                TaxBracket(rate=0.10, up_to=12400),
                TaxBracket(rate=0.12, up_to=50400),
                TaxBracket(rate=0.22, up_to=105700),
                TaxBracket(rate=0.24, up_to=201775),
                TaxBracket(rate=0.32, up_to=256225),
                TaxBracket(rate=0.35, up_to=640600),
                TaxBracket(rate=0.37, up_to=None),
            ],
            FilingStatus.MARRIED_FILING_JOINTLY: [
                TaxBracket(rate=0.10, up_to=24800),
                TaxBracket(rate=0.12, up_to=100800),
                TaxBracket(rate=0.22, up_to=211400),
                TaxBracket(rate=0.24, up_to=403550),
                TaxBracket(rate=0.32, up_to=512450),
                TaxBracket(rate=0.35, up_to=768700),
                TaxBracket(rate=0.37, up_to=None),
            ],
            FilingStatus.HEAD_OF_HOUSEHOLD: [
                TaxBracket(rate=0.10, up_to=17700),
                TaxBracket(rate=0.12, up_to=67450),
                TaxBracket(rate=0.22, up_to=105700),
                TaxBracket(rate=0.24, up_to=201750),
                TaxBracket(rate=0.32, up_to=256200),
                TaxBracket(rate=0.35, up_to=640600),
                TaxBracket(rate=0.37, up_to=None),
            ],
        },
        cap_gains_brackets={
            FilingStatus.SINGLE: [
                TaxBracket(rate=0.00, up_to=49450),
                TaxBracket(rate=0.15, up_to=545500),
                TaxBracket(rate=0.20, up_to=None),
            ],
            FilingStatus.MARRIED_FILING_JOINTLY: [
                TaxBracket(rate=0.00, up_to=98900),
                TaxBracket(rate=0.15, up_to=613700),
                TaxBracket(rate=0.20, up_to=None),
            ],
            FilingStatus.HEAD_OF_HOUSEHOLD: [
                TaxBracket(rate=0.00, up_to=66200),
                TaxBracket(rate=0.15, up_to=579600),
                TaxBracket(rate=0.20, up_to=None),
            ],
        },
    )


def resolve_tax_schedule(calendar_year: int, schedules: list[TaxSchedule]) -> TaxSchedule:
    """Finds the active federal TaxSchedule for a given calendar year, falling back to 2026 baseline."""
    if not schedules:
        return get_default_2026_schedule()

    ordered = sorted(schedules, key=lambda s: s.effective_start_year)
    for sched in ordered:
        end_ok = sched.effective_end_year is None or calendar_year <= sched.effective_end_year
        if sched.effective_start_year <= calendar_year and end_ok:
            return sched

    prior = [s for s in ordered if s.effective_start_year <= calendar_year]
    if prior:
        return prior[-1]
    return get_default_2026_schedule()


def resolve_state_config(calendar_year: int, state_schedules: list[StateTaxConfig]) -> StateTaxConfig:
    """Finds the active StateTaxConfig for a given calendar year, falling back to default CO config."""
    if not state_schedules:
        return StateTaxConfig()

    ordered = sorted(state_schedules, key=lambda s: s.effective_start_year)
    for state_cfg in ordered:
        end_ok = state_cfg.effective_end_year is None or calendar_year <= state_cfg.effective_end_year
        if state_cfg.effective_start_year <= calendar_year and end_ok:
            return state_cfg

    prior = [s for s in ordered if s.effective_start_year <= calendar_year]
    if prior:
        return prior[-1]
    return StateTaxConfig()


def get_rmd_start_age(birth_year: int, rules: RMDRules) -> int:
    if rules.manual_start_age_override is not None:
        return rules.manual_start_age_override

    for min_birth_year in sorted(rules.birth_year_start_ages.keys(), reverse=True):
        if birth_year >= min_birth_year:
            return rules.birth_year_start_ages[min_birth_year]
    return 73


def calculate_rmd_amount(age: int, prior_year_end_balance: float, birth_year: int, rules: RMDRules) -> float:
    """Computes the mandatory RMD dollar amount for a given age and prior-year balance."""
    if not rules.enabled or prior_year_end_balance <= 0:
        return 0.0

    start_age = get_rmd_start_age(birth_year, rules)
    if age < start_age:
        return 0.0

    table = rules.custom_divisors if rules.custom_divisors else IRS_UNIFORM_LIFETIME_TABLE
    divisor = table.get(age, 3.5 if age > 110 else 27.4)
    return prior_year_end_balance / divisor


def calculate_taxable_social_security(
    gross_ss: float,
    other_ordinary_income: float,
    cap_gains_income: float,
    filing_status: FilingStatus,
    mode: str,
) -> float:
    """Implements the IRS Provisional Income worksheet (up to 85% taxable)."""
    if gross_ss <= 0 or mode == "exempt":
        return 0.0
    if mode == "flat_85_pct":
        return gross_ss * 0.85

    provisional_income = other_ordinary_income + cap_gains_income + (0.5 * gross_ss)

    if filing_status == FilingStatus.MARRIED_FILING_JOINTLY:
        base_thresh, upper_thresh = 32000.0, 44000.0
    else:
        base_thresh, upper_thresh = 25000.0, 34000.0

    if provisional_income <= base_thresh:
        return 0.0
    elif provisional_income <= upper_thresh:
        taxable = 0.5 * (provisional_income - base_thresh)
        return min(taxable, 0.5 * gross_ss)
    else:
        base_portion = 0.5 * (upper_thresh - base_thresh)
        excess_portion = 0.85 * (provisional_income - upper_thresh)
        return min(base_portion + excess_portion, 0.85 * gross_ss)


def _apply_progressive_brackets(
    taxable_amount: float,
    brackets: list[TaxBracket],
    index_factor: float,
    starting_income_floor: float = 0.0,
) -> Tuple[float, float]:
    """
    Computes tax across progressive brackets, supporting stacked income (e.g., cap gains on top of ordinary).
    Returns (total_tax, marginal_rate_hit).
    """
    if taxable_amount <= 0:
        return 0.0, brackets[0].rate if brackets else 0.0

    tax = 0.0
    marginal_rate = brackets[0].rate
    prev_limit = 0.0
    income_ceiling = starting_income_floor + taxable_amount

    for bracket in brackets:
        limit = (bracket.up_to * index_factor) if bracket.up_to is not None else float("inf")
        if income_ceiling <= prev_limit:
            break

        band_start = max(prev_limit, starting_income_floor)
        band_end = min(limit, income_ceiling)

        if band_end > band_start:
            tax += (band_end - band_start) * bracket.rate
            marginal_rate = bracket.rate

        prev_limit = limit

    return tax, marginal_rate


def calculate_annual_taxes(
    calendar_year: int,
    age: int,
    inflation_factor: float,
    ordinary_income_ex_ss: float,
    gross_ss_income: float,
    cap_gains_income: float,
    qcd_amount: float,
    tax_config: TaxConfiguration,
    base_calendar_year: int = 2026,
    inflation_rate: float | None = None,
) -> dict:
    """
    Computes Federal Ordinary Tax, Long-Term Capital Gains Tax, NIIT, and Date-Resolved State Tax.
    Returns a detailed tax breakdown dictionary.
    """
    schedule = resolve_tax_schedule(calendar_year, tax_config.tax_schedules)
    state_cfg = resolve_state_config(calendar_year, tax_config.state_schedules)
    status = tax_config.filing_status

    years_from_base = max(0, calendar_year - schedule.base_year)
    if inflation_rate is not None:
        annual_inf = inflation_rate
    else:
        elapsed = calendar_year - base_calendar_year
        annual_inf = (inflation_factor ** (1.0 / elapsed)) - 1.0 if elapsed > 0 and inflation_factor > 0 else 0.025
    bracket_index = ((1.0 + annual_inf) ** years_from_base) if schedule.index_brackets_to_inflation else 1.0

    # QCD reduces ordinary taxable income (already applied by caller if deducted from RMD,
    # kept here as an explicit safeguard when non-zero).
    taxable_ordinary_ex_ss = max(0.0, ordinary_income_ex_ss - max(0.0, qcd_amount))

    # 1. Determine Taxable Social Security
    taxable_ss = calculate_taxable_social_security(
        gross_ss=gross_ss_income,
        other_ordinary_income=taxable_ordinary_ex_ss,
        cap_gains_income=cap_gains_income,
        filing_status=status,
        mode=tax_config.ss_taxation_mode,
    )

    agi = taxable_ordinary_ex_ss + taxable_ss + cap_gains_income

    # 2. Standard Deduction (indexed + age 65 bonus)
    std_ded = schedule.standard_deduction[status] * bracket_index
    if age >= 65:
        std_ded += schedule.age_65_extra_deduction[status] * bracket_index

    total_ordinary = taxable_ordinary_ex_ss + taxable_ss
    taxable_ordinary = max(0.0, total_ordinary - std_ded)
    unused_deduction = max(0.0, std_ded - total_ordinary)
    taxable_cap_gains = max(0.0, cap_gains_income - unused_deduction)

    # 3. Federal Ordinary Income Tax
    fed_ordinary_tax, marginal_rate = _apply_progressive_brackets(
        taxable_amount=taxable_ordinary,
        brackets=schedule.ordinary_brackets[status],
        index_factor=bracket_index,
        starting_income_floor=0.0,
    )

    # 4. Federal Capital Gains Tax (stacked on top of taxable_ordinary)
    fed_cg_tax, _ = _apply_progressive_brackets(
        taxable_amount=taxable_cap_gains,
        brackets=schedule.cap_gains_brackets[status],
        index_factor=bracket_index,
        starting_income_floor=taxable_ordinary,
    )

    # 5. Net Investment Income Tax (NIIT - 3.8%)
    niit_thresh = schedule.niit_threshold[status] * (bracket_index if schedule.index_niit_threshold else 1.0)
    niit_excess = max(0.0, agi - niit_thresh)
    niit_tax = min(cap_gains_income, niit_excess) * schedule.niit_rate

    federal_total = (fed_ordinary_tax + fed_cg_tax + niit_tax) * schedule.surtax_multiplier

    # 6. State Income Tax (resolved for active calendar_year state)
    state_taxable = taxable_ordinary_ex_ss + cap_gains_income
    if not state_cfg.exempt_social_security:
        state_taxable += taxable_ss
    if age >= state_cfg.deduction_eligible_age:
        state_taxable = max(0.0, state_taxable - (state_cfg.annual_retirement_income_deduction * inflation_factor))

    state_tax = state_taxable * state_cfg.effective_rate

    return {
        "federal_tax": round(federal_total, 2),
        "state_tax": round(state_tax, 2),
        "state_code": state_cfg.state_code,
        "total_tax": round(federal_total + state_tax, 2),
        "agi": round(agi, 2),
        "taxable_ss": round(taxable_ss, 2),
        "marginal_rate": round(marginal_rate * schedule.surtax_multiplier, 4),
    }