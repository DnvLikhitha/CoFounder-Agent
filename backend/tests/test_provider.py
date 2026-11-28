"""Exercise Groq's real SDK using an in-memory HTTP transport."""
import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import json
import unittest
from unittest.mock import patch

from groq import AsyncGroq
import httpx

from backend.config import Settings
from backend.llm.client import GroqClient, ProviderError, retry_after


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.requests = []
        self.replies = []

        async def transport(request):
            args = json.loads(request.content)
            self.requests.append((str(request.url), args))
            reply = self.replies.pop(0)
            if reply == "hang":
                await asyncio.Event().wait()
            status, headers, error = reply
            if status != 200:
                return httpx.Response(status, headers=headers, json={"error": {"code": error, "message": "private secret"}})
            return httpx.Response(200, json={
                "id": "test", "object": "chat.completion", "model": args["model"], "created": 1,
                "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "{}"}}],
            })

        sdk = httpx.AsyncClient(transport=httpx.MockTransport(transport))
        with patch("backend.llm.client.AsyncGroq", side_effect=lambda **kw: AsyncGroq(**kw, http_client=sdk)):
            self.client = GroqClient(Settings(_env_file=None, groq_api_key="test-key", groq_model="primary",
                                               groq_fallback_model="fallback"))
        self.addAsyncCleanup(self.client.groq.close)

    async def test_rate_limit_honors_retry_after_and_falls_back(self):
        self.replies = [(429, {"Retry-After": "2"}, "rate_limit"), (200, {}, None)]
        with patch("backend.llm.client.asyncio.sleep") as wait:
            self.assertEqual(await self.client.complete("private prompt"), "{}")
        wait.assert_awaited_once_with(2)
        self.assertEqual([req["model"] for _, req in self.requests], ["primary", "fallback"])
        for url, req in self.requests:
            self.assertEqual(url, "https://api.groq.com/openai/v1/chat/completions")
            self.assertEqual(req["max_completion_tokens"], 4096)

    async def test_transient_errors_use_three_attempts_and_bounded_backoff(self):
        self.replies = [(503, {}, "unavailable")] * 3
        with patch("backend.llm.client.asyncio.sleep") as wait, patch("backend.llm.client.uniform", side_effect=lambda a, b: b):
            with self.assertRaises(ProviderError):
                await self.client.complete("private prompt")
        self.assertEqual([call.args[0] for call in wait.await_args_list], [0.5, 1.0])
        self.assertEqual([req["model"] for _, req in self.requests], ["primary", "primary", "fallback"])

    async def test_judge_schema_and_context_survive_model_fallback(self):
        self.client.primary = "openai/gpt-oss-120b"
        self.client.fallback = "openai/gpt-oss-20b"
        self.replies = [(429, {}, "rate_limit"), (200, {}, None), (200, {}, None)]
        schema = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}
        with patch("backend.llm.client.uniform", return_value=0), self.assertLogs("backend.llm.client") as logs:
            await self.client.complete("judge JSON", response_schema=schema, log_context="Idea Generator | judge 1")
        for _, request in self.requests:
            self.assertEqual(request["response_format"], {"type": "json_schema", "json_schema": {
                "name": "judge_result", "strict": True, "schema": schema,
            }})
        self.assertIn("[Idea Generator | judge 1] Groq", logs.output[0])
        await self.client.complete("generate")
        self.assertNotIn("response_format", self.requests[-1][1])

    async def test_retired_model_falls_back_and_bad_credentials_terminate(self):
        self.replies = [(404, {}, "model_not_found"), (401, {}, "invalid_api_key")]
        with patch("backend.llm.client.uniform", return_value=0), \
             self.assertLogs("backend.llm.client", level="WARNING") as captured, self.assertRaises(ProviderError):
            await self.client.complete("private prompt")
        self.assertEqual([req["model"] for _, req in self.requests], ["primary", "fallback"])
        self.assertNotIn("secret", str(captured.output))
        self.assertNotIn("private prompt", str(captured.output))

    async def test_inactive_transport_times_out(self):
        self.replies = ["hang"] * 3
        with patch("backend.llm.client.ATTEMPT_TIMEOUT", 0.6), patch("backend.llm.client.uniform", return_value=0):
            with self.assertRaises(ProviderError):
                await self.client.complete("private prompt")
        self.assertEqual(len(self.requests), 3)

    async def test_retry_after_beyond_deadline_stops_dispatch(self):
        self.replies = [(429, {"Retry-After": "120"}, "rate_limit")]
        with self.assertRaises(ProviderError):
            await self.client.complete("private prompt")
        self.assertEqual(len(self.requests), 1)
        timestamp = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=5))
        self.assertGreater(retry_after({"Retry-After": timestamp}), 0)
