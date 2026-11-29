"""
Layer 2: Agent 9 — Financial Projection Analyst (parallel-eligible)
Builds 12-month P&L projection with unit economics.
Uses FRED for interest rates, inflation, and macro context.
"""
import json

from backend.agents.investor_metrics import format_metric
from backend.agents.types import Research
from backend.context import AgentInputs
from backend.tools.fred_client import fetch_fred_data


PROMPT_TEMPLATE = """You are a CFO with 15 years of experience building financial models for Series A startups.

Startup: {startup_name}
Estimated SAM: {sam}
GTM Strategy: {gtm_channels}
{external_research_block}

Estimate customer counts and costs for a conservative 12-month subscription forecast. Consider supplied macroeconomic data when relevant. Use these planning phases:
- Months 1-2: Pre-launch / beta (0 to beta users)
- Months 3-6: Early traction (initial paying customers)
- Months 7-12: Growth phase (scaling)

For every month, use tier_customers to estimate active subscribers at month-end. Use exact approved tier names.
Each tier entry has monthly and annual integer counts for its two billing plans. Count each customer once.
Use an empty tier_customers object for months without subscribers. Use nonnegative USD amounts for estimated total costs and optional direct costs.
The backend applies approved prices and calculates revenue, customer totals, profit, ARR, break-even, and LTV/CAC.
Explain material assumptions, any revenue excluded from the subscription forecast, and that cumulative operating profit is a simplified planning measure.

Return JSON in this shape, with entries for all twelve months in chronological order:

```json
{{
  "assumptions": {{
    "avg_monthly_churn_percent": 5,
    "monthly_marketing_spend_usd": 2000,
    "team_monthly_cost_usd": 8000,
    "infrastructure_monthly_usd": 500
  }},
  "monthly_projections": [
    {{
      "month": 1,
      "month_name": "Month 1 (Pre-launch)",
      "new_customers": 0,
      "churned_customers": 0,
      "tier_customers": {{ {example_tier}: {{ "monthly": 0, "annual": 0 }} }},
      "total_costs_usd": 10500,
      "direct_costs_usd": 500
    }}
  ],
  "ltv_usd": null,
  "cac_usd": null,
  "payback_period_months": null,
  "key_assumptions_note": "Based on conservative S-curve growth; actual results depend on marketing execution",
  "sensitivity_top_factors": [
    {{
      "factor": "CAC",
      "sensitivity_level": "high|medium|low",
      "what_happens_if_higher": "Short note",
      "what_happens_if_lower": "Short note"
    }}
  ]
}}
```

Use null for unavailable cost breakdowns or unit economics estimates. Treat the figures in the example as placeholders.

Approved tiers: {pricing_tiers}
"""


async def fetch_research(ctx: AgentInputs) -> Research:
    fred_res = await fetch_fred_data()
    return fred_res

def build_prompt(ctx: AgentInputs, external_research: str = "") -> str:
    idea = ctx.startup_idea
    market = ctx.market_research
    biz = ctx.business_model
    tiers = ctx.pricing_strategy.get("tiers", [])
    acq = biz.get("customer_acquisition_strategy") or {}
    channels = acq.get("primary_channel", "direct outreach") if isinstance(acq, dict) else str(biz.get("gtm_channels", "direct outreach"))
    block = f"\nCurrent Economic Data (use for cost of capital, inflation assumptions):\n{external_research}\n" if external_research else ""
    return PROMPT_TEMPLATE.format(
        startup_name=idea.get("startup_name", "Our Startup"),
        pricing_tiers=json.dumps(tiers, ensure_ascii=False),
        example_tier=json.dumps(tiers[0]["tier_name"] if tiers else "Approved tier name", ensure_ascii=False),
        sam=format_metric(market.get("sam_usd_billions"), "${:g}B"),
        gtm_channels=str(channels),
        external_research_block=block,
    )
