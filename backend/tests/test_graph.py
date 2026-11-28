"""Regression coverage for the native graph and conditional routing."""
from contextlib import ExitStack
import unittest

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from backend.graph.agents import AGENTS
from backend.graph.workflow import build_graph
from backend.tests.provider_fixture import FixtureProvider, mock_research

CONFIG = {"configurable": {"thread_id": "unit-workflow"}}
FOUNDER = {"problem": "Students need better access to verified flexible internships."}


class GraphTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = self.enterContext(ExitStack())
        for mock in mock_research():
            stack.enter_context(mock)

    async def test_all_agents_parallel_retry_and_pricing_revision(self):
        research_pair = {"market_research", "competitor_analysis"}
        provider = FixtureProvider(retry_pricing=True, parallel_pair=research_pair)
        graph = build_graph(provider, InMemorySaver())
        await graph.ainvoke({"founder": FOUNDER}, CONFIG)
        first = (await graph.aget_state(CONFIG)).interrupts[0]
        self.assertEqual(first.value["content"]["tiers"][0]["price_monthly_usd"], 125)
        self.assertIn("annual discount", provider.prompts["pricing_strategy"])
        self.assertEqual(provider.calls["financial_projections"], 0)
        self.assertEqual(provider.calls["pricing_strategy"], 2)
        self.assertTrue(research_pair <= provider.parallel)
        await graph.ainvoke(Command(resume={first.id: {"decision": "revise", "feedback": "Reduce prices to $100."}}), CONFIG)
        second = (await graph.aget_state(CONFIG)).interrupts[0]
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(second.value["content"]["tiers"][0]["price_monthly_usd"], 100)
        self.assertIn("Reduce prices to $100.", provider.prompts["pricing_strategy"])
        self.assertIn("Previous pricing draft", provider.prompts["pricing_strategy"])
        self.assertEqual(provider.judged["pricing_strategy"], 3)
        self.assertEqual(provider.calls["financial_projections"], 0)
        final = await graph.ainvoke(Command(resume={second.id: {"decision": "approve"}}), CONFIG)
        self.assertEqual(final["status"], "succeeded")
        self.assertEqual(set(final["outcomes"]), set(AGENTS))
        self.assertEqual(provider.calls["problem_refined"], 1)
        self.assertEqual(provider.calls["pricing_strategy"], 3)
        self.assertIn("CFO with 15 years", provider.prompts["financial_projections"])
        self.assertIn("Competitive Intelligence Analyst", provider.prompts["competitor_analysis"])
        self.assertEqual(final["outcomes"]["financial_projections"]["content"]["pricing_assumptions"]["Campus Pilot"]
                         ["price_monthly_usd"], 100)

    async def test_retries_are_bounded_and_dependents_skip_unverified_output(self):
        provider = FixtureProvider(fail_agent="pricing_strategy")
        graph = build_graph(provider, InMemorySaver(), evaluation_retries=2)
        final = await graph.ainvoke({"founder": FOUNDER}, CONFIG)
        self.assertEqual(final["status"], "partial")
        outcomes = final["outcomes"]
        self.assertEqual(len(outcomes), 16)
        self.assertEqual(outcomes["pricing_strategy"]["status"], "failed")
        self.assertNotIn("content", outcomes["pricing_strategy"])
        self.assertEqual(outcomes["financial_projections"]["status"], "skipped")
        self.assertEqual(outcomes["mvp_roadmap"]["status"], "succeeded")
        self.assertEqual(provider.calls["pricing_strategy"], 3)
        self.assertEqual(provider.judged["pricing_strategy"], 0)
        self.assertEqual(provider.calls["financial_projections"], 0)

    async def test_problem_refiner_logs_failed_schema_attempts_and_missing_field(self):
        provider = FixtureProvider(fail_agent="problem_refined")
        graph = build_graph(provider, InMemorySaver(), evaluation_retries=1)
        with self.assertLogs("backend.graph.workflow", level="WARNING") as captured:
            result = await graph.ainvoke({"founder": FOUNDER}, CONFIG)
        self.assertEqual(len(captured.output), 2)
        self.assertIn("\nProblem Refiner (problem_refined) | attempt 1/2 | stage=schema | retrying\n  Run unit-workflow",
                      captured.output[0])
        self.assertIn("attempt 2/2 | stage=schema | output withheld", captured.output[1])
        self.assertIn("\n  - problem_refined: Field required", captured.output[1])
        self.assertNotIn(FOUNDER["problem"], str(captured.output))
        self.assertIn("Leave market sizing to Market Research", provider.prompts["problem_refined"])
        self.assertEqual(result["outcomes"]["problem_refined"]["warnings"],
                         ["The output could not be verified and was withheld."])

    async def test_invalid_judgment_is_never_accepted_and_retry_limit_is_configurable(self):
        provider = FixtureProvider(judge_invalid=True)
        graph = build_graph(provider, InMemorySaver(), evaluation_retries=1)
        await graph.ainvoke({"founder": FOUNDER}, CONFIG)
        checkpoint = await graph.aget_state(CONFIG)
        result = await graph.ainvoke(Command(resume={checkpoint.interrupts[0].id: {"decision": "approve"}}), CONFIG)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(provider.judged["mvp_roadmap"], 2)
        self.assertEqual(result["outcomes"]["mvp_roadmap"]["evaluations"][-1]["stage"], "judge_schema")
