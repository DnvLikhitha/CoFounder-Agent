"""Regression coverage for the native graph and conditional routing."""
import asyncio
from contextlib import ExitStack
import json
import unittest
from unittest.mock import patch

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from backend.graph.agents import AGENTS
from backend.graph.workflow import build_graph
from backend.llm.client import ProviderError
from backend.tests.provider_fixture import FixtureProvider, mock_research

CONFIG = {"configurable": {"thread_id": "unit-workflow"}}
FOUNDER = {"problem": "Students need better access to verified flexible internships."}


class GraphTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        stack = self.enterContext(ExitStack())
        for mock in mock_research():
            stack.enter_context(mock)

    async def test_competitor_schema_retry_survives_temporary_generation_failure(self):
        prompts = []

        class BusyCompetitor(FixtureProvider):
            async def complete(self, prompt, **options):
                if prompt.startswith("Agent: Competitor Analysis\n"):
                    prompts.append(prompt)
                    if len(prompts) == 1:
                        return json.dumps({"competitors": [{"name": "Example", "strengths": "Unsupported",
                                                           "weaknesses": []}], "market_gaps": ["Example gap"]})
                    if len(prompts) in (2, 3):
                        raise ProviderError("Upstream capacity reached.", retryable=True)
                return await super().complete(prompt, **options)

        provider = BusyCompetitor()
        graph = build_graph(provider, InMemorySaver(), evaluation_retries=1)
        with patch("backend.graph.workflow.time", return_value=1000), patch("backend.graph.workflow.sleep") as wait:
            await graph.ainvoke({"founder": FOUNDER}, CONFIG)
        self.assertEqual([call.args[0] for call in wait.await_args_list], [30, 60])
        self.assertEqual(len(prompts), 4)
        self.assertIn("must each be a JSON array of strings", prompts[0])
        self.assertIn("competitors.0.strengths: Input should be a valid list", prompts[1])
        self.assertEqual(prompts[1:], [prompts[1]] * 3)
        saved = await graph.aget_state(CONFIG)
        self.assertEqual(saved.values["outcomes"]["competitor_analysis"]["status"], "succeeded")

    async def test_generation_respects_provider_reset_and_stops_after_two_cooldowns(self):
        class UnavailableProvider(FixtureProvider):
            async def complete(self, prompt, **options):
                self.calls["problem_refined"] += 1
                raise ProviderError("Free quota is exhausted.", retryable=True, retry_after_seconds=120)

        provider = UnavailableProvider()
        graph = build_graph(provider, InMemorySaver())
        with patch("backend.graph.workflow.time", return_value=1000), patch("backend.graph.workflow.sleep") as wait:
            final = await graph.ainvoke({"founder": FOUNDER}, CONFIG)
        self.assertEqual([call.args[0] for call in wait.await_args_list], [120, 120])
        self.assertEqual(provider.calls["problem_refined"], 3)
        outcome = final["outcomes"]["problem_refined"]
        self.assertEqual(outcome["status"], "failed")
        self.assertEqual(outcome["warnings"], ["Free quota is exhausted."])

    async def test_resume_preserves_remaining_generation_cooldown(self):
        class BusyOnce(FixtureProvider):
            busy = True

            async def complete(self, prompt, **options):
                if self.busy:
                    self.busy = False
                    raise ProviderError("Temporarily unavailable.", retryable=True)
                return await super().complete(prompt, **options)

        provider = BusyOnce(fail_agent="startup_idea")
        graph = build_graph(provider, InMemorySaver(), evaluation_retries=0)
        sleeping = asyncio.Event()

        async def pause(_):
            sleeping.set()
            await asyncio.Future()

        with patch("backend.graph.workflow.time", return_value=1000), \
             patch("backend.graph.workflow.sleep", side_effect=pause):
            task = asyncio.create_task(graph.ainvoke({"founder": FOUNDER}, CONFIG, durability="sync"))
            await asyncio.wait_for(sleeping.wait(), timeout=5)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        with patch("backend.graph.workflow.time", return_value=1010), patch("backend.graph.workflow.sleep") as wait:
            final = await graph.ainvoke(None, CONFIG, durability="sync")
        wait.assert_awaited_once_with(20)
        self.assertEqual(provider.calls["problem_refined"], 1)
        self.assertEqual(final["outcomes"]["problem_refined"]["status"], "succeeded")

    async def test_all_agents_parallel_retry_and_pricing_revision(self):
        research_pair = {"market_research", "competitor_analysis"}
        provider = FixtureProvider(retry_pricing=True, parallel_pair=research_pair)
        graph = build_graph(provider, InMemorySaver())
        await graph.ainvoke({"founder": FOUNDER}, CONFIG)
        first = (await graph.aget_state(CONFIG)).interrupts[0]
        self.assertEqual(first.value["content"]["tiers"][0]["price_monthly_usd"], 125)
        self.assertIn("Annual pricing must not exceed twelve monthly payments.", provider.prompts["pricing_strategy"])
        self.assertEqual(provider.calls["financial_projections"], 0)
        self.assertEqual(provider.calls["pricing_strategy"], 2)
        self.assertTrue(research_pair <= provider.parallel)
        await graph.ainvoke(Command(resume={first.id: {"decision": "revise", "feedback": "Reduce prices to $100."}}), CONFIG)
        second = (await graph.aget_state(CONFIG)).interrupts[0]
        self.assertNotEqual(first.id, second.id)
        self.assertEqual(second.value["content"]["tiers"][0]["price_monthly_usd"], 100)
        self.assertIn("Reduce prices to $100.", provider.prompts["pricing_strategy"])
        self.assertIn("Previous pricing draft", provider.prompts["pricing_strategy"])
        self.assertEqual(provider.calls["financial_projections"], 0)
        final = await graph.ainvoke(Command(resume={second.id: {"decision": "approve"}}), CONFIG)
        self.assertEqual(final["status"], "succeeded")
        self.assertEqual(set(final["outcomes"]), set(AGENTS))
        self.assertEqual(provider.calls["problem_refined"], 1)
        self.assertEqual(provider.calls, {agent: 3 if agent == "pricing_strategy" else 1 for agent in AGENTS})
        self.assertIn("CFO with 15 years", provider.prompts["financial_projections"])
        self.assertIn("Competitive Intelligence Analyst", provider.prompts["competitor_analysis"])
        forecast = final["outcomes"]["financial_projections"]["content"]
        self.assertEqual(forecast["pricing_assumptions"]["Campus Pilot"]["price_monthly_usd"], 100)
        self.assertEqual(forecast["monthly_projections"][0]["mrr_usd"], 91.67)
        self.assertEqual(forecast["monthly_projections"][0]["net_profit_usd"], -708.33)
        self.assertEqual(forecast["arr_month_12_usd"], 13800)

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
