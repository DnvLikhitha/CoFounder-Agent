"""Deterministic checks for output schemas, calculations and source attribution."""
from copy import deepcopy
import json
import unittest

from backend.agents.forecast import ForecastInputError, calculate_forecast
from backend.evaluation import citations_for, deterministic_issues, forecast_issues, validate_output
from backend.tests.provider_fixture import OUTPUTS, SOURCE, forecast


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

    def test_forecast_calculates_rounded_totals_from_approved_billing_plans(self):
        pricing = {"tiers": [
            {"tier_name": "Student", "price_monthly_usd": 10, "price_annual_usd": 100},
            {"tier_name": "Campus", "price_monthly_usd": 20, "price_annual_usd": 200},
        ]}
        inputs = {
            "assumptions": {"growth": "Illustrative"},
            "monthly_projections": [
                {"month": month, "tier_customers": {}, "total_costs_usd": 15, "direct_costs_usd": 5}
                for month in range(1, 13)
            ],
            "ltv_usd": 100, "cac_usd": 30,
        }
        inputs["monthly_projections"][-1].update(
            tier_customers={"Student": {"monthly": 1, "annual": 1}, "Campus": {"monthly": 1, "annual": 0}},
            mrr_usd=999,
        )
        candidate, errors = validate_output("financial_projections", json.dumps(inputs))
        self.assertEqual(errors, [])
        output = calculate_forecast(candidate, pricing)
        self.assertEqual(forecast_issues(output, pricing), [])
        last_month = output["monthly_projections"][-1]
        self.assertEqual(last_month["total_customers"], 3)
        self.assertEqual(last_month["mrr_usd"], 38.33)
        self.assertEqual(last_month["gross_profit_usd"], 33.33)
        self.assertEqual(last_month["net_profit_usd"], 23.33)
        self.assertEqual(last_month["cumulative_loss_usd"], -141.67)
        self.assertEqual(output["total_12mo_revenue_usd"], 38.33)
        self.assertEqual(output["total_12mo_costs_usd"], 180)
        self.assertEqual(output["arr_month_12_usd"], 460)
        self.assertEqual(output["breakeven_month"], 12)
        self.assertEqual(output["ltv_cac_ratio"], 3.33)

        candidate["monthly_projections"][0]["tier_customers"] = {"Unapproved": {"monthly": 1, "annual": 0}}
        with self.assertRaisesRegex(ForecastInputError, "Month 1 tier_customers"):
            calculate_forecast(candidate, pricing)
        del inputs["monthly_projections"][0]["tier_customers"]
        self.assertIn("monthly_projections.0.tier_customers: Field required",
                      validate_output("financial_projections", json.dumps(inputs))[1])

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
