"""Verify source metadata comes from the research API responses."""
import unittest
from unittest.mock import patch

import httpx
from pydantic import SecretStr

from backend.config import settings
from backend.tools.fred_client import fetch_fred_data
from backend.tools.search import search_web


class ResearchTests(unittest.IsolatedAsyncioTestCase):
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
