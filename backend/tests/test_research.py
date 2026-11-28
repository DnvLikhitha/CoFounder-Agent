"""Verify source metadata comes from the research API responses."""
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from pydantic import SecretStr

from backend.agents.layer1 import agent2_market, agent3_competitors
from backend.agents.types import Research
from backend.config import settings
from backend.context import AgentInputs
from backend.tools.fred_client import fetch_fred_data
from backend.tools.search import search_web


class ResearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_market_and_competitor_searches_use_the_concept_and_geography(self):
        context = AgentInputs(startup_idea={"startup_name": "Example Brand", "one_liner": "Internship matching for students"},
                              domain="Education", geography="India")
        with patch.object(agent2_market, "search_web", AsyncMock(return_value=Research())) as market, \
             patch.object(agent2_market, "fetch_fred_data", AsyncMock(return_value=Research())), \
             patch.object(agent3_competitors, "search_web", AsyncMock(return_value=Research())) as rivals:
            await agent2_market.fetch_research(context)
            await agent3_competitors.fetch_research(context)
        market.assert_awaited_once_with("Internship matching for students India market size demand survey latest report",
                                        num_results=5)
        rivals.assert_awaited_once_with("Internship matching for students India existing platforms alternatives pricing",
                                        num_results=8)

    async def test_serpapi_keeps_retrieved_metadata_and_discards_invalid_links(self):
        def respond(request):
            self.assertEqual(request.url.host, "serpapi.com")
            self.assertEqual(request.url.params["engine"], "google")
            return httpx.Response(200, json={"organic_results": [
                {"title": "Original report", "snippet": "University data", "date": "2026", "link": "https://example.org/report"},
                {"title": "Invalid", "link": "javascript:alert(1)"},
            ]})

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch("backend.tools.search.httpx.AsyncClient", return_value=client), \
             patch.object(settings, "serpapi_api_key", SecretStr("fixture")):
            research = await search_web("internship market")
        self.assertEqual(research.sources, [{"title": "Original report", "snippet": "University data",
                                            "date": "2026", "url": "https://example.org/report"}])
        self.assertIn("Source: https://example.org/report", research.text)

    async def test_fred_uses_the_most_recent_available_observation(self):
        def respond(request):
            self.assertEqual(request.url.params["series_id"], "FEDFUNDS")
            return httpx.Response(200, json={"observations": [{"date": "2026-01-02", "value": "."},
                                                           {"date": "2026-01-01", "value": "4.25"}]})

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch("backend.tools.fred_client.httpx.AsyncClient", return_value=client), \
             patch.object(settings, "fred_api_key", SecretStr("fixture")):
            research = await fetch_fred_data(["FEDFUNDS"])
        self.assertEqual(research.sources[0]["url"], "https://fred.stlouisfed.org/series/FEDFUNDS")
        self.assertEqual(research.sources[0]["date"], "2026-01-01")
        self.assertIn("4.25", research.text)
