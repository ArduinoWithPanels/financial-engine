const API_BASE = "http://localhost:8000/api/v1";

// Keep Chart.js instances outside Alpine's reactive Proxy wrapper
let mcChartInstance = null;
let detChartInstance = null;

function defaultSpendingPhases() {
  return {
    enabled: false,
    go_go: {
      enabled: true,
      start_age: 63,
      end_age: 74,
      spending_multiplier: 1.15,
      real_annual_drift: 0.0,
      healthcare_buffer_annual: 0,
    },
    slow_go: {
      enabled: true,
      start_age: 75,
      end_age: 84,
      spending_multiplier: 0.9,
      real_annual_drift: -0.01,
      healthcare_buffer_annual: 4000,
    },
    no_go: {
      enabled: true,
      start_age: 85,
      end_age: 120,
      spending_multiplier: 0.75,
      real_annual_drift: 0.0,
      healthcare_buffer_annual: 25000,
    },
  };
}

function normalizeScenario(loaded) {
  if (!loaded.parameters) loaded.parameters = {};
  if (!loaded.parameters.spending_phases) {
    loaded.parameters.spending_phases = defaultSpendingPhases();
  }
  if (Array.isArray(loaded.accounts)) {
    loaded.accounts.forEach((a) => {
      if (
        a.contribution_growth_rate === undefined ||
        a.contribution_growth_rate === null
      ) {
        a.contribution_growth_rate = 0.0;
      }
    });
  } else {
    loaded.accounts = [];
  }
  if (!Array.isArray(loaded.income_streams)) {
    loaded.income_streams = [];
  }
  return loaded;
}

function retirementApp() {
  return {
    activeTab: "montecarlo",
    loading: false,
    optimizing: false,
    errorMessage: null,
    scenario: {
      schema_version: "1.1",
      scenario_name: "Loading...",
      parameters: {
        current_age: 50,
        retirement_age: 63,
        end_age: 95,
        base_calendar_year: 2026,
        annual_living_expenses: 85000,
        inflation_rate: 0.025,
        default_return_rate: 0.07,
        spending_phases: defaultSpendingPhases(),
      },
      accounts: [],
      income_streams: [],
      tax_config: {
        filing_status: "married_filing_jointly",
        birth_year: 1976,
        ss_taxation_mode: "current_law",
        taxable_account_gain_ratio: 0.5,
        state_schedules: [],
        tax_schedules: [],
      },
      strategy_options: {},
    },
    mcSettings: {
      num_trials: 1000,
      inflation_volatility: 0.012,
      random_seed: null,
    },
    detResult: null,
    mcResult: null,
    optObjective: "preserve_principal",
    optIncomeConfidence: 0.9,
    optMinSpending: 30000,
    optMaxSpending: 400000,
    optScalePhaseOverrides: true,
    maxIncomeResult: null,
    heirTaxRate: 0.24,
    rothResult: null,

    // AI Prompt Modal State
    aiModalOpen: false,
    aiFocus: "general_audit",
    aiAnonymize: true,
    aiCustomQuestion: "",
    aiPromptText: "",
    aiTokens: 0,
    copied: false,

    async init() {
      await this.loadTemplate();
    },

    async loadTemplate() {
      this.errorMessage = null;
      try {
        const res = await fetch(`${API_BASE}/scenarios/template`);
        if (!res.ok) throw new Error(`Template HTTP ${res.status}`);
        const loaded = await res.json();
        this.scenario = normalizeScenario(loaded);
        await this.runAllSimulations();
      } catch (err) {
        console.error(err);
        this.errorMessage = "Could not connect to API at http://localhost:8000.";
      }
    },

    getMcPayloadSettings() {
      const rawSeed = this.mcSettings.random_seed;
      const seed =
        rawSeed === "" || rawSeed === null || rawSeed === undefined
          ? null
          : Number(rawSeed);
      return {
        num_trials: Number(this.mcSettings.num_trials) || 1000,
        inflation_volatility: Number(this.mcSettings.inflation_volatility) || 0,
        random_seed: Number.isFinite(seed) ? seed : null,
      };
    },

    async runAllSimulations() {
      if (this.loading) return;
      this.loading = true;
      this.errorMessage = null;
      try {
        const [detRes, mcRes] = await Promise.all([
          fetch(`${API_BASE}/simulate/deterministic`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(this.scenario),
          }),
          fetch(`${API_BASE}/simulate/montecarlo`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              simulation: this.scenario,
              mc_settings: this.getMcPayloadSettings(),
            }),
          }),
        ]);

        if (!detRes.ok) {
          const errText = await detRes.text();
          throw new Error(`Deterministic API error (${detRes.status}): ${errText}`);
        }
        if (!mcRes.ok) {
          const errText = await mcRes.text();
          throw new Error(`Monte Carlo API error (${mcRes.status}): ${errText}`);
        }

        const detData = await detRes.json();
        const mcData = await mcRes.json();

        this.detResult = detData;
        this.mcResult = mcData;

        this.$nextTick(() => {
          requestAnimationFrame(() => this.renderCharts());
        });
      } catch (err) {
        console.error("Simulation error:", err);
        this.errorMessage = err.message || "Failed to run simulation.";
      } finally {
        this.loading = false;
      }
    },

    async runMaxIncomeOpt() {
      this.optimizing = true;
      this.errorMessage = null;
      try {
        const res = await fetch(`${API_BASE}/optimize/max-income`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            simulation: this.scenario,
            mc_settings: this.getMcPayloadSettings(),
            objective: this.optObjective,
            target_confidence: this.optIncomeConfidence,
            min_annual_spending: this.optMinSpending,
            max_annual_spending: this.optMaxSpending,
            scale_phase_overrides: this.optScalePhaseOverrides,
          }),
        });
        if (!res.ok) {
          const errText = await res.text();
          throw new Error(`Max Income API error (${res.status}): ${errText}`);
        }
        this.maxIncomeResult = await res.json();
      } catch (err) {
        console.error(err);
        this.errorMessage = err.message || "Failed to run max-income optimizer.";
      } finally {
        this.optimizing = false;
      }
    },

    applyOptimalSpending() {
      if (!this.maxIncomeResult) return;
      const oldSpend = this.scenario.parameters.annual_living_expenses;
      const newSpend = Math.round(this.maxIncomeResult.optimal_annual_spending);
      this.scenario.parameters.annual_living_expenses = newSpend;
      if (
        this.optScalePhaseOverrides &&
        oldSpend > 0 &&
        this.scenario.parameters.spending_phases?.enabled
      ) {
        const scale = newSpend / oldSpend;
        const sp = this.scenario.parameters.spending_phases;
        ["go_go", "slow_go", "no_go"].forEach((key) => {
          if (sp[key] && sp[key].annual_budget_override != null) {
            sp[key].annual_budget_override = Math.round(
              sp[key].annual_budget_override * scale
            );
          }
        });
      }
      this.runAllSimulations();
    },

    async runRothOpt() {
      this.optimizing = true;
      this.errorMessage = null;
      try {
        const res = await fetch(`${API_BASE}/optimize/roth-conversions`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            simulation: this.scenario,
            heir_marginal_tax_rate: this.heirTaxRate,
          }),
        });
        if (!res.ok) {
          const errText = await res.text();
          throw new Error(`Roth Optimizer API error (${res.status}): ${errText}`);
        }
        this.rothResult = await res.json();
      } catch (err) {
        console.error(err);
        this.errorMessage = err.message || "Failed to run Roth conversion optimizer.";
      } finally {
        this.optimizing = false;
      }
    },

    async openAiModal() {
      this.aiModalOpen = true;
      this.copied = false;
      await this.fetchAiPrompt();
    },

    async fetchAiPrompt() {
      this.errorMessage = null;
      try {
        const res = await fetch(`${API_BASE}/export/ai-prompt`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            simulation: this.scenario,
            focus: this.aiFocus,
            anonymize_labels: this.aiAnonymize,
            custom_user_question: this.aiCustomQuestion || null,
          }),
        });
        if (!res.ok) {
          const errText = await res.text();
          throw new Error(`AI Prompt API error (${res.status}): ${errText}`);
        }
        const data = await res.json();
        this.aiPromptText = data.prompt_text;
        this.aiTokens = data.estimated_tokens;
      } catch (err) {
        console.error(err);
        this.errorMessage = err.message || "Failed to generate AI prompt.";
      }
    },

    async copyAiPrompt() {
      await navigator.clipboard.writeText(this.aiPromptText);
      this.copied = true;
      setTimeout(() => (this.copied = false), 2000);
    },

    addAccount() {
      this.scenario.accounts.push({
        id: "acct_" + Date.now(),
        name: "New Account",
        tax_treatment: "tax_deferred",
        balance: 50000,
        annual_contribution: 0,
        contribution_growth_rate: 0.03,
      });
    },

    addSocialSecurity() {
      this.scenario.income_streams.push({
        type: "social_security",
        name: "Spouse Social Security",
        pia_monthly: 2200,
        full_retirement_age: 67.0,
        claim_age: 67,
        cola_adjusted: true,
      });
    },

    addPension() {
      this.scenario.income_streams.push({
        type: "pension",
        name: "Pension Stream",
        monthly_benefit: 1500,
        start_age: 65,
        cola_rate: 0.02,
        survivor_benefit_pct: 0.5,
      });
    },

    addStateSchedule() {
      const last = this.scenario.tax_config.state_schedules.slice(-1)[0];
      const nextYear = last
        ? (last.effective_end_year ? last.effective_end_year + 1 : last.effective_start_year + 10)
        : (this.scenario.parameters.base_calendar_year || 2026);
      this.scenario.tax_config.state_schedules.push({
        state_code: "TX",
        effective_start_year: nextYear,
        effective_end_year: null,
        effective_rate: 0.0,
        exempt_social_security: true,
        annual_retirement_income_deduction: 0,
        deduction_eligible_age: 65,
        cost_of_living_multiplier: 0.92,
      });
    },

    peakMarginalBracket() {
      if (!this.detResult?.projections?.length) return "--";
      const peak = Math.max(
        ...this.detResult.projections.map((p) => p.marginal_tax_rate || 0)
      );
      return (peak * 100).toFixed(1) + "%";
    },

    exportJson() {
      const blob = new Blob([JSON.stringify(this.scenario, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      const slug = (this.scenario.scenario_name || "scenario")
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "_");
      a.download = `${slug}.json`;
      a.click();
      URL.revokeObjectURL(url);
    },

    importJson(event) {
      const file = event.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = async (e) => {
        try {
          const loaded = JSON.parse(e.target.result);
          this.scenario = normalizeScenario(loaded);
          await this.runAllSimulations();
        } catch (err) {
          alert("Invalid JSON scenario file.");
        }
      };
      reader.readAsText(file);
    },

    formatCurrency(val) {
      if (val === null || val === undefined || Number.isNaN(Number(val))) {
        return "$0";
      }
      return new Intl.NumberFormat("en-US", {
        style: "currency",
        currency: "USD",
        maximumFractionDigits: 0,
      }).format(val);
    },

    renderCharts() {
      const mcCanvas = document.getElementById("mcChart");
      if (
        this.activeTab === "montecarlo" &&
        this.mcResult?.trajectory?.length &&
        mcCanvas
      ) {
        if (mcChartInstance) {
          mcChartInstance.destroy();
          mcChartInstance = null;
        }

        const labels = this.mcResult.trajectory.map((p) => `Age ${p.age}`);
        mcChartInstance = new Chart(mcCanvas.getContext("2d"), {
          type: "line",
          data: {
            labels,
            datasets: [
              {
                label: "P90 (Upside)",
                data: this.mcResult.trajectory.map((p) => p.p90_portfolio),
                borderColor: "rgba(56, 189, 248, 0.6)",
                borderDash: [4, 4],
                pointRadius: 0,
                fill: false,
              },
              {
                label: "P75",
                data: this.mcResult.trajectory.map((p) => p.p75_portfolio),
                borderColor: "rgba(16, 185, 129, 0.35)",
                backgroundColor: "rgba(16, 185, 129, 0.10)",
                pointRadius: 0,
                fill: "+1",
              },
              {
                label: "P50 (Median)",
                data: this.mcResult.trajectory.map((p) => p.p50_portfolio),
                borderColor: "#10b981",
                borderWidth: 2.5,
                pointRadius: 0,
                fill: false,
              },
              {
                label: "P25",
                data: this.mcResult.trajectory.map((p) => p.p25_portfolio),
                borderColor: "rgba(16, 185, 129, 0.35)",
                backgroundColor: "rgba(16, 185, 129, 0.10)",
                pointRadius: 0,
                fill: "-1",
              },
              {
                label: "P10 (Downside)",
                data: this.mcResult.trajectory.map((p) => p.p10_portfolio),
                borderColor: "#f43f5e",
                borderWidth: 1.5,
                borderDash: [4, 4],
                pointRadius: 0,
                fill: false,
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: "index", intersect: false },
            plugins: {
              legend: { labels: { color: "#cbd5e1" } },
            },
            scales: {
              x: { ticks: { color: "#94a3b8" }, grid: { color: "#1e293b" } },
              y: {
                ticks: {
                  color: "#94a3b8",
                  callback: (v) => "$" + (v / 1000000).toFixed(1) + "M",
                },
                grid: { color: "#1e293b" },
              },
            },
          },
        });
      }

      const detCanvas = document.getElementById("detChart");
      if (
        this.activeTab === "deterministic" &&
        this.detResult?.projections?.length &&
        detCanvas
      ) {
        if (detChartInstance) {
          detChartInstance.destroy();
          detChartInstance = null;
        }

        const labels = this.detResult.projections.map((p) => `Age ${p.age}`);
        detChartInstance = new Chart(detCanvas.getContext("2d"), {
          type: "bar",
          data: {
            labels,
            datasets: [
              {
                label: "Taxable",
                data: this.detResult.projections.map(
                  (p) => p.balances_by_treatment.taxable || 0
                ),
                backgroundColor: "#38bdf8",
              },
              {
                label: "Tax-Deferred (401k/IRA)",
                data: this.detResult.projections.map(
                  (p) => p.balances_by_treatment.tax_deferred || 0
                ),
                backgroundColor: "#f59e0b",
              },
              {
                label: "Tax-Free (Roth)",
                data: this.detResult.projections.map(
                  (p) => p.balances_by_treatment.tax_free || 0
                ),
                backgroundColor: "#10b981",
              },
            ],
          },
          options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
              x: {
                stacked: true,
                ticks: { color: "#94a3b8" },
                grid: { color: "#1e293b" },
              },
              y: {
                stacked: true,
                ticks: {
                  color: "#94a3b8",
                  callback: (v) => "$" + (v / 1000000).toFixed(1) + "M",
                },
                grid: { color: "#1e293b" },
              },
            },
            plugins: {
              legend: { labels: { color: "#cbd5e1" } },
            },
          },
        });
      }
    },
  };
}