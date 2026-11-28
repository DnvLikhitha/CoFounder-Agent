"""Deterministic checks for output schemas, calculations and source attribution."""
from copy import deepcopy
import json
import unittest
from unittest.mock import AsyncMock

from pydantic import ValidationError

from backend.evaluation import JudgeResult, citations_for, deterministic_issues, forecast_issues, judge, judge_system, validate_output
from backend.graph.agents import AGENTS
from backend.tests.provider_fixture import OUTPUTS, PASS, SOURCE, forecast


class JudgeRoutingTests(unittest.IsolatedAsyncioTestCase):
    def test_each_agent_has_its_own_rubric(self):
        prompts = {agent: judge_system(agent) for agent in AGENTS}
        self.assertEqual(len(set(prompts.values())), len(AGENTS))
        self.assertIn("only for the current agent's scope", prompts["startup_idea"])
        self.assertIn("Treat proposed advantages as hypotheses", prompts["startup_idea"])
        self.assertIn("approved pricing", prompts["financial_projections"])
        self.assertIn("empty competitor list with an explicit evidence limitation satisfies completeness",
                      prompts["competitor_analysis"])
        self.assertIn("uncertainty about segment pain, regulation", prompts["market_research"])

    async def test_only_problem_refiner_uses_pre_research_rubric(self):
        llm = AsyncMock()
        llm.complete.return_value = json.dumps(PASS)
        for agent in ("problem_refined", "market_research"):
            await judge(llm, agent, {"problem": "Students struggle to find internships."}, {}, {}, [], [], None)
        refiner, market = [call.kwargs["system"] for call in llm.complete.await_args_list]
        self.assertEqual([call.kwargs["tier"] for call in llm.complete.await_args_list], ["standard", "complex"])
        self.assertIn("founder's input as the grounding reference", refiner)
        self.assertIn("Reject invented study findings, figures, or citations", refiner)
        self.assertNotIn("pre-research problem framing", market)
        self.assertIn("factual claims are supported by supplied evidence", market)
        self.assertIn("null TAM, SAM, SOM, CAGR, and segment-size figures satisfy completeness", market)
        self.assertIn("Reject unsupported factual assertions", market)
        schema = llm.complete.await_args.kwargs["response_schema"]
        self.assertEqual(schema["properties"]["relevance"]["maximum"], 2)
        self.assertEqual(schema["properties"]["issues"]["maxItems"], 8)


class EvaluationTests(unittest.TestCase):
    def test_every_schema_rejects_empty_output(self):
        for agent in OUTPUTS:
            with self.subTest(agent=agent):
                self.assertTrue(validate_output(agent, "{}")[1])

    def test_wrong_numeric_types_and_nonfinite_values_are_rejected(self):
        output = deepcopy(OUTPUTS["pricing_strategy"])
        output["tiers"][0]["price_monthly_usd"] = "125"
        self.assertTrue(validate_output("pricing_strategy", json.dumps(output))[1])
        output["tiers"][0]["price_monthly_usd"] = float("nan")
        self.assertTrue(validate_output("pricing_strategy", json.dumps(output))[1])

    def test_approved_pricing_and_financial_calculations(self):
        pricing = deepcopy(OUTPUTS["pricing_strategy"])
        output = forecast(pricing["tiers"])
        self.assertEqual(forecast_issues(output, pricing), [])
        for field, error in (("mrr_usd", "approved prices"), ("net_profit_usd", "net profit"),
                             ("cumulative_loss_usd", "cumulative operating result")):
            with self.subTest(field=field):
                bad = deepcopy(output)
                bad["monthly_projections"][0][field] += 10
                self.assertIn(error, forecast_issues(bad, pricing)[0])
        pricing["tiers"][0]["price_annual_usd"] -= 100
        self.assertIn("approved prices", forecast_issues(output, pricing)[0])

    def test_citations_require_a_real_claim_and_retrieved_url(self):
        uri = SOURCE["url"]
        output = {"size": 5}
        claims = [{"claim_path": "/size", "source_url": uri}, {"claim_path": "/missing", "source_url": uri},
                  {"claim_path": "/size", "source_url": "https://example.org/invented"}]
        self.assertEqual(citations_for(output, claims, [SOURCE]), claims[:1])
        competitor = OUTPUTS["competitor_analysis"]
        self.assertIn("Cite retrieved evidence", deterministic_issues("competitor_analysis", competitor, {}, [], [SOURCE])[0])

    def test_investor_figures_match_accepted_forecast(self):
        upstream = {"market_research": OUTPUTS["market_research"],
                    "financial_projections": forecast(OUTPUTS["pricing_strategy"]["tiers"])}
        output = {"key_metrics_snapshot": {"12mo_arr": "$99,999"}}
        self.assertIn("12mo_arr", deterministic_issues("executive_summary", output, upstream, [], [])[0])

    def test_structured_judge_rejects_missing_feedback_and_inconsistent_pass(self):
        self.assertTrue(JudgeResult.model_validate(PASS).passed)
        for overrides in ({"passed": False}, {"issues": ["Wrong totals"]}, {"consistency": 9}, {"relevance": True}):
            with self.subTest(overrides=overrides), self.assertRaises(ValidationError):
                JudgeResult.model_validate({**PASS, **overrides})
