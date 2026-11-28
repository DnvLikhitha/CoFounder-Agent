"""Exercise the shared provider client at its HTTP boundary."""
import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import json
import unittest
from unittest.mock import patch

import httpx

from backend.config import Settings
from backend.evaluation import JudgeResult
from backend.llm.client import ENDPOINTS, ProviderClient, ProviderError, retry_after


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.replies = []

        async def transport(request):
            self.requests.append(request)
            reply = self.replies.pop(0)
            if reply == "hang":
                await asyncio.Event().wait()
            status, headers, error = reply
            error_data = error if isinstance(error, dict) else {"code": error, "message": "private secret"}
            payload = {"error": error_data} if status != 200 else {
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            }
            return httpx.Response(status, headers=headers, json=payload)

        self.http = await self.enterAsyncContext(httpx.AsyncClient(transport=httpx.MockTransport(transport)))
        self.client = self.make_client(groq_free_plan=True)

    def make_client(self, *, groq_free_plan=False, openrouter_key="openrouter-key"):
        return ProviderClient(Settings(_env_file=None, openrouter_api_key=openrouter_key,
                                       groq_api_key="groq-key", groq_free_plan=groq_free_plan), self.http)

    @property
    def models(self):
        return [json.loads(request.content)["model"] for request in self.requests]

    async def test_openrouter_only_uses_the_free_model_for_each_tier(self):
        client = self.make_client()
        self.replies = [(200, {}, None)] * 2
        await client.complete("draft")
        await client.complete("forecast", tier="complex")
        self.assertEqual(self.models, ["baidu/ernie-5.5-flash-preview:free", "nvidia/nemotron-3.5-super-vl:free"])
        for request in self.requests:
            self.assertEqual(str(request.url), ENDPOINTS["openrouter"])
            self.assertEqual(request.headers["Authorization"], "Bearer openrouter-key")
            self.assertEqual(json.loads(request.content)["max_tokens"], 4096)
        self.assertFalse(self.make_client(openrouter_key="").configured)

    async def test_groq_free_account_uses_smaller_model_for_standard_work(self):
        self.replies = [(200, {}, None)]
        await self.client.complete("draft")
        request = self.requests[0]
        self.assertEqual(str(request.url), ENDPOINTS["groq"])
        self.assertEqual(request.headers["Authorization"], "Bearer groq-key")
        self.assertEqual(self.models, ["openai/gpt-oss-20b"])
        body = json.loads(request.content)
        self.assertEqual(body["max_completion_tokens"], 4096)
        self.assertNotIn("response_format", body)

    async def test_schema_and_model_tier_survive_a_cross_provider_rate_limit(self):
        self.replies = [(429, {"Retry-After": "120"}, "rate_limit"), (200, {}, None)]
        schema = JudgeResult.model_json_schema()
        with patch("backend.llm.client.uniform", return_value=0), self.assertLogs("backend.llm.client") as logs:
            await self.client.complete("judge JSON", tier="complex", response_schema=schema,
                                       log_context="Financial Projections | judge 1")
        self.assertEqual(self.models, ["nvidia/nemotron-3.5-super-vl:free", "openai/gpt-oss-120b"])
        self.assertEqual([str(request.url) for request in self.requests], [ENDPOINTS["openrouter"], ENDPOINTS["groq"]])
        for request in self.requests:
            self.assertEqual(json.loads(request.content)["response_format"]["json_schema"]["schema"], schema)
        self.assertEqual(json.loads(self.requests[0].content)["provider"], {"require_parameters": True})
        self.assertIn("[Financial Projections | judge 1] openrouter", logs.output[0])

    async def test_rate_limit_honors_retry_after_on_same_provider(self):
        client = self.make_client()
        self.replies = [(429, {"Retry-After": "2"}, "rate_limit"), (200, {}, None)]
        with patch("backend.llm.client.asyncio.sleep") as wait:
            self.assertEqual(await client.complete("private prompt"), "{}")
        wait.assert_awaited_once_with(2)
        self.assertEqual(self.models, ["baidu/ernie-5.5-flash-preview:free"] * 2)

    async def test_upstream_rate_limit_switches_to_another_openrouter_free_model(self):
        upstream = {"metadata": {"limit_source": "upstream_provider_shared_pool"}}
        self.replies = [(429, {"Retry-After": "120"}, upstream), (200, {}, None)]
        with patch("backend.llm.client.uniform", return_value=0):
            await self.make_client().complete("Idea draft", response_schema=JudgeResult.model_json_schema())
        self.assertEqual(self.models, ["baidu/ernie-5.5-flash-preview:free", "particle-ai/particle-1:free"])
        self.assertTrue(all(json.loads(r.content)["provider"]["require_parameters"] for r in self.requests))

    async def test_openrouter_minute_limit_waits_for_the_account_reset(self):
        minute = {"metadata": {"limit_source": "openrouter_free_tier_per_minute"}}
        self.replies = [(429, {"X-RateLimit-Reset": "1012000"}, minute), (200, {}, None)]
        with patch("backend.llm.client.time", return_value=1000), patch("backend.llm.client.asyncio.sleep") as wait:
            await self.make_client().complete("Idea draft")
        wait.assert_awaited_once_with(12)
        self.assertEqual(self.models, ["baidu/ernie-5.5-flash-preview:free"] * 2)

    async def test_openrouter_daily_limit_stops_without_trying_another_openrouter_model(self):
        daily = {"metadata": {"limit_source": "openrouter_free_tier_daily"}}
        self.replies = [(429, {}, daily)]
        with self.assertRaisesRegex(ProviderError, "daily free-request quota is exhausted"):
            await self.make_client().complete("Idea draft")
        self.assertEqual(self.models, ["baidu/ernie-5.5-flash-preview:free"])

    async def test_openrouter_daily_limit_can_fall_back_to_groq_free_plan(self):
        daily = {"metadata": {"limit_source": "openrouter_free_tier_daily"}}
        self.replies = [(429, {"Retry-After": "3600"}, daily), (200, {}, None)]
        with patch("backend.llm.client.uniform", return_value=0):
            await self.client.complete("Forecast", tier="complex")
        self.assertEqual(self.models, ["nvidia/nemotron-3.5-super-vl:free", "openai/gpt-oss-120b"])

    async def test_transient_errors_use_three_attempts_and_bounded_backoff(self):
        self.replies = [(503, {}, "unavailable")] * 3
        with patch("backend.llm.client.asyncio.sleep") as wait, patch("backend.llm.client.uniform", side_effect=lambda a, b: b):
            with self.assertRaises(ProviderError):
                await self.client.complete("private prompt")
        self.assertEqual([call.args[0] for call in wait.await_args_list], [0.5, 1.0])
        self.assertEqual(self.models, ["openai/gpt-oss-20b", "openai/gpt-oss-20b", "baidu/ernie-5.5-flash-preview:free"])

    async def test_unavailable_model_falls_back_and_bad_credentials_terminate(self):
        self.replies = [(404, {}, "model_not_found"), (401, {}, "invalid_api_key")]
        with patch("backend.llm.client.uniform", return_value=0), \
             self.assertLogs("backend.llm.client", level="WARNING") as captured, self.assertRaises(ProviderError):
            await self.client.complete("private prompt")
        self.assertEqual(self.models, ["openai/gpt-oss-20b", "baidu/ernie-5.5-flash-preview:free"])
        self.assertNotIn("secret", str(captured.output))
        self.assertNotIn("private prompt", str(captured.output))

    async def test_inactive_transport_times_out(self):
        self.replies = ["hang"] * 3
        with patch("backend.llm.client.ATTEMPT_TIMEOUT", 0.3), patch("backend.llm.client.uniform", return_value=0):
            with self.assertRaises(ProviderError):
                await self.client.complete("private prompt")
        self.assertEqual(len(self.requests), 3)

    async def test_retry_after_beyond_deadline_stops_dispatch(self):
        self.replies = [(429, {"Retry-After": "120"}, "rate_limit")]
        with self.assertRaises(ProviderError):
            await self.make_client().complete("private prompt")
        self.assertEqual(len(self.requests), 1)
        timestamp = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=5))
        self.assertGreater(retry_after({"Retry-After": timestamp}), 0)
