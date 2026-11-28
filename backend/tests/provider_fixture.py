"""Deterministic responses at the provider boundary, shared by graph and browser tests."""
import asyncio
from collections import Counter
from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path
from unittest.mock import patch

from backend.agents.types import Research
from backend.evaluation import judge_system
from backend.graph.agents import AGENTS

OUTPUTS = json.loads(Path(__file__).with_name("fixtures").joinpath("agent_outputs.json").read_text(encoding="utf-8"))
BY_LABEL = {spec.label: name for name, spec in AGENTS.items()}
PASS = {"passed": True, "relevance": 2, "completeness": 2, "consistency": 2, "grounding": 2,
        "issues": [], "feedback": ""}
SOURCE = {"url": "https://example.org/campus-report", "title": "Campus internship report",
          "snippet": "The report describes demand and lists CareerFork.", "date": "2026-01-01"}
FRED = {"url": "https://fred.stlouisfed.org/series/FEDFUNDS", "title": "Federal Funds Rate",
        "snippet": "4.25", "date": "2026-01-01"}


def mock_research():
    async def web(*args, **kwargs):
        return Research("Campus internship report", [SOURCE])

    async def fred():
        return Research("Federal Funds Rate: 4.25", [FRED])

    return (
        patch.multiple("backend.agents.layer1.agent2_market", search_web=web, fetch_fred_data=fred),
        patch("backend.agents.layer1.agent1_idea.search_web", web),
        patch("backend.agents.layer1.agent3_competitors.search_web", web),
        patch("backend.agents.layer2.agent9_financials.fetch_fred_data", fred),
    )


def forecast(tiers):
    content = deepcopy(OUTPUTS["financial_projections"])
    tier = tiers[0]
    name = tier["tier_name"]
    monthly_price = Decimal(str(tier["price_monthly_usd"]))
    annual_price = Decimal(str(tier["price_annual_usd"]))
    prices = {name: {key: tier[key] for key in ("price_monthly_usd", "price_annual_usd")}}
    total_revenue = total_costs = cumulative = Decimal(0)
    for row in content["monthly_projections"]:
        annual = (row["total_customers"] + 1) // 2
        monthly = row["total_customers"] - annual
        run_rate = monthly * monthly_price * 12 + annual * annual_price
        revenue = round(run_rate / 12, 2)
        costs = Decimal(800)
        profit = revenue - costs
        cumulative += profit
        total_revenue += revenue
        total_costs += costs
        row.update(tier_customers={name: {"monthly": monthly, "annual": annual}}, mrr_usd=float(revenue),
                   revenue_usd=float(revenue), total_costs_usd=float(costs), net_profit_usd=float(profit),
                   cumulative_loss_usd=float(cumulative))
    content.update(pricing_assumptions=prices, total_12mo_revenue_usd=float(total_revenue),
                   total_12mo_costs_usd=float(total_costs), arr_month_12_usd=float(run_rate),
                   breakeven_month=next((row["month"] for row in content["monthly_projections"]
                                         if row["net_profit_usd"] >= 0), 0))
    return content


class FixtureProvider:
    def __init__(self, *, pause=0.02, fail_agent=None, gate_agent=None, judge_invalid=False, retry_pricing=False,
                 parallel_pair=()):
        self.pause = pause
        self.fail_agent = fail_agent
        self.gate_agent = gate_agent
        self.judge_invalid = judge_invalid
        self.retry_pricing = retry_pricing
        self.gate = asyncio.Event()
        self.entered = asyncio.Event()
        self.calls = Counter()
        self.judged = Counter()
        self.prompts = {}
        self.running = set()
        self.parallel = set()
        self.parallel_pair = set(parallel_pair)
        self.parallel_started = asyncio.Event()
        self.pricing = deepcopy(OUTPUTS["pricing_strategy"]["tiers"])

    async def complete(self, prompt, *, system="", **options):
        if options.get("response_schema") is not None:
            data = json.loads(prompt)
            agent = data["agent"]
            assert system == judge_system(agent)
            self.judged[agent] += 1
            if self.judge_invalid and agent == "mvp_roadmap":
                return '{"passed":true}'
            if self.retry_pricing and agent == "pricing_strategy" and self.judged[agent] == 1:
                return json.dumps({**PASS, "passed": False, "completeness": 0,
                                   "issues": ["Describe the annual discount."],
                                   "feedback": "Explain the annual discount in pricing_rationale."})
            return json.dumps(PASS)
        agent = BY_LABEL[prompt.splitlines()[0].removeprefix("Agent: ")]
        self.calls[agent] += 1
        self.prompts[agent] = prompt
        self.running.add(agent)
        if len(self.running) > 1:
            self.parallel.update(self.running)
        try:
            if agent in self.parallel_pair:
                if self.parallel_pair <= self.running:
                    self.parallel_started.set()
                await asyncio.wait_for(self.parallel_started.wait(), timeout=5)
            if agent == self.gate_agent:
                self.entered.set()
                await self.gate.wait()
            await asyncio.sleep(self.pause)
        finally:
            self.running.remove(agent)
        if agent == self.fail_agent:
            return "{}"
        output = deepcopy(OUTPUTS[agent])
        citation = lambda path: {"claim_path": path, "source_url": SOURCE["url"]}
        if agent == "market_research":
            output["evidence_claims"] = [citation("/tam_usd_billions")]
        if agent == "competitor_analysis":
            output["evidence_claims"] = [citation(f"/competitors/{i}/name") for i, _ in enumerate(output["competitors"])]
        if agent == "tech_architecture":
            output["feature_components"] = {feature["feature"]: "Search service"
                                            for feature in OUTPUTS["product_design"]["must_have_features"]}
        if agent == "pricing_strategy":
            if "Founder request for pricing changes" in prompt:
                output["tiers"][0].update(price_monthly_usd=100, price_annual_usd=1100)
            self.pricing = output["tiers"]
        if agent == "financial_projections":
            marker = "\nApproved tiers: "
            tiers, _ = json.JSONDecoder().raw_decode(prompt.split(marker, 1)[1])
            return json.dumps(forecast(tiers))
        if agent in {"pitch_deck", "executive_summary"}:
            financials = forecast(self.pricing)
            stats = {"arr_month_12_usd": financials["arr_month_12_usd"],
                     "breakeven_month": financials["breakeven_month"]}
            if agent == "pitch_deck":
                output = {"slides": output, "key_metrics_snapshot": stats}
            else:
                output["key_metrics_snapshot"] = stats
        return json.dumps(output)
