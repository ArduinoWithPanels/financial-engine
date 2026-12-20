from enum import Enum
from pydantic import BaseModel, Field
from fastapi import APIRouter
from app.schemas.simulation import SimulationRequest
from app.engine.deterministic import run_deterministic_simulation
from app.engine.taxes import get_rmd_start_age

router = APIRouter(prefix="/api/v1/export", tags=["AI Prompt Builder"])


class AnalysisFocus(str, Enum):
    GENERAL_AUDIT = "general_audit"
    ROTH_CONVERSION = "roth_conversion"
    SS_CLAIMING = "ss_claiming"
    LEGACY_TAX = "legacy_tax"


class PromptExportRequest(BaseModel):
    simulation: SimulationRequest
    focus: AnalysisFocus = AnalysisFocus.GENERAL_AUDIT
    anonymize_labels: bool = Field(default=True)
    custom_user_question: str | None = Field(default=None)


class PromptExportResponse(BaseModel):
    prompt_text: str
    estimated_tokens: int


FOCUS_INSTRUCTIONS = {
    AnalysisFocus.GENERAL_AUDIT: (
        "1. Identify the top 3 vulnerabilities or hidden risks in this cash-flow projection.\n"
        "2. Evaluate the withdrawal sequencing (Taxable -> Tax-Deferred -> Tax-Free) for tax efficiency.\n"
        "3. Suggest 2 concrete parameter adjustments I should test next in my simulator."
    ),
    AnalysisFocus.ROTH_CONVERSION: (
        "1. Identify low-income 'gap years' between retirement and RMD start age.\n"
        "2. Recommend a target marginal tax bracket ceiling for annual Roth conversions to reduce future RMDs.\n"
        "3. Highlight any potential IRMAA Medicare surcharge cliffs or Social Security 'tax torpedo' interactions."
    ),
    AnalysisFocus.SS_CLAIMING: (
        "1. Analyze the trade-offs of my current Social Security claiming age(s) relative to portfolio drawdown.\n"
        "2. Evaluate how delaying benefits impacts sequence-of-returns risk in early retirement.\n"
        "3. Assess survivor benefit implications if applicable."
    ),
    AnalysisFocus.LEGACY_TAX: (
        "1. Evaluate the terminal asset mix (Tax-Deferred vs. Roth vs. Taxable) from a beneficiary tax perspective.\n"
        "2. Explain how the SECURE Act 10-year distribution rule would impact non-spouse heirs inheriting the Tax-Deferred balance.\n"
        "3. Propose strategies to maximize after-tax wealth transferred to heirs."
    ),
}


@router.post("/ai-prompt", response_model=PromptExportResponse)
def generate_ai_prompt(req: PromptExportRequest):
    sim = req.simulation
    result = run_deterministic_simulation(sim)
    p = sim.parameters
    rmd_age = get_rmd_start_age(sim.tax_config.birth_year, sim.tax_config.rmd_rules)

    first_rmd_row = next((r for r in result.projections if r.rmd_required > 0), None)
    first_rmd_str = f"${first_rmd_row.rmd_required:,.0f} at age {first_rmd_row.age}" if first_rmd_row else "None triggered"
    peak_marginal = max((r.marginal_tax_rate for r in result.projections), default=0.0)

    acct_lines = []
    for idx, acct in enumerate(sim.accounts, start=1):
        label = f"Account {idx} ({acct.tax_treatment.value})" if req.anonymize_labels else f"{acct.name} ({acct.tax_treatment.value})"
        acct_lines.append(f"- {label}: ${acct.balance:,.0f} balance, ${acct.annual_contribution:,.0f}/yr contribution")

    stream_lines = []
    for idx, s in enumerate(sim.income_streams, start=1):
        name = f"Stream {idx} ({s.type})" if req.anonymize_labels else f"{s.name} ({s.type})"
        if s.type == "social_security":
            stream_lines.append(f"- {name}: PIA ${s.pia_monthly:,.0f}/mo, claiming age {s.claim_age} (COLA: {s.cola_adjusted})")
        elif s.type == "pension":
            stream_lines.append(f"- {name}: ${s.monthly_benefit:,.0f}/mo starting age {s.start_age} (COLA: {s.cola_rate:.1%})")
        else:
            stream_lines.append(f"- {name}: configured stream")

    spending_summary = f"- Target Retirement Spending: ${p.annual_living_expenses:,.0f}/yr (today's dollars)"
    if p.spending_phases.enabled:
        sp = p.spending_phases
        phase_parts = []
        for label, cfg in [("Go-Go", sp.go_go), ("Slow-Go", sp.slow_go), ("No-Go", sp.no_go)]:
            if cfg.enabled:
                base_str = (
                    f"${cfg.annual_budget_override:,.0f}/yr"
                    if cfg.annual_budget_override is not None
                    else f"{cfg.spending_multiplier:.2f}x base"
                )
                phase_parts.append(
                    f"  - {label} (Ages {cfg.start_age}-{cfg.end_age}): {base_str}, "
                    f"drift {cfg.real_annual_drift:.1%}/yr, +${cfg.healthcare_buffer_annual:,.0f}/yr healthcare"
                )
        if phase_parts:
            spending_summary += "\n- Spending Phases (Enabled):\n" + "\n".join(phase_parts)

    milestone_rows = ["Age | Phase | Living Exp | Guaranteed Inc | RMD | Gross W/D | AGI | Taxes | Ending Portfolio"]
    for row in result.projections:
        if row.age == p.current_age or row.age == p.retirement_age or row.age == rmd_age or row.age == p.end_age or row.age % 5 == 0:
            milestone_rows.append(
                f"{row.age} | {row.spending_phase} | ${row.living_expenses:,.0f} | ${row.guaranteed_income:,.0f} | "
                f"${row.rmd_required:,.0f} | ${row.portfolio_withdrawal_gross:,.0f} | "
                f"${row.agi:,.0f} | ${row.taxes_paid:,.0f} | ${row.total_portfolio:,.0f}"
            )

    extra_q = f"\nAdditional Specific Question:\n{req.custom_user_question.strip()}\n" if req.custom_user_question else ""

    prompt = f"""Act as an objective, fee-only Certified Financial Planner (CFP) and retirement tax strategist. Analyze the following retirement cash-flow simulation using the exact numbers computed below.

### 1. Core Assumptions & Tax Profile
- Current Age: {p.current_age} | Target Retirement Age: {p.retirement_age} | Plan End Age: {p.end_age} (Start Year: {p.base_calendar_year})
- Filing Status: {sim.tax_config.filing_status.value} | RMD Start Age: {rmd_age}
{spending_summary}
- Assumed Inflation: {p.inflation_rate:.2%} | Default Nominal Return: {p.default_return_rate:.2%}

### 2. Accounts
{chr(10).join(acct_lines) if acct_lines else "- None configured"}

### 3. Income Streams
{chr(10).join(stream_lines) if stream_lines else "- None configured"}

### 4. Simulation Outcomes & Tax Telemetry
- Plan Status: {"SUCCEEDED (No Shortfall)" if result.success else f"SHORTFALL DETECTED ({result.shortfall_years} years)"}
- Projected Terminal Portfolio (Age {p.end_age}): ${result.terminal_portfolio:,.0f} (nominal)
- Cumulative Lifetime Taxes Paid: ${result.lifetime_taxes:,.0f}
- First RMD Triggered: {first_rmd_str}
- Peak Marginal Federal Bracket Hit: {peak_marginal:.1%}

Milestone Projection Table:
{chr(10).join(milestone_rows)}

### 5. Requested Analysis
{FOCUS_INSTRUCTIONS[req.focus]}
{extra_q}"""

    return PromptExportResponse(
        prompt_text=prompt,
        estimated_tokens=int(len(prompt.split()) * 1.3),
    )