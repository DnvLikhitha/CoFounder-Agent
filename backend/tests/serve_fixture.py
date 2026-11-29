"""Run the real FastAPI app with test-only Groq and research responses."""
import asyncio
from contextlib import ExitStack
import json
import os

import uvicorn

from backend.config import Settings
from backend.database import migrate
from backend.main import create_app
from backend.tests.provider_fixture import FixtureProvider, mock_research


class BrowserProvider(FixtureProvider):
    async def complete(self, prompt, **options):
        if prompt.startswith("Agent: Risk Analyst") and "partial output check" in prompt:
            return "{}"
        result = await super().complete(prompt, **options)
        if prompt.startswith("Agent: Executive Summary"):
            summary = json.loads(result)
            summary["executive_summary"] += " See the **pilot findings** in [the pilot report](https://example.com/pilot)."
            return json.dumps(summary)
        return result


async def main():
    database = os.environ["TEST_DATABASE_URL"]
    await migrate(database)
    with ExitStack() as stack:
        for mock in mock_research():
            stack.enter_context(mock)
        config = Settings(_env_file=None, database_url=database)
        provider = BrowserProvider(pause=0.1, retry_pricing=True, gate_agent="problem_refined")
        app = create_app(config, provider=provider)

        @app.middleware("http")
        async def release_first_run_on_stream(request, call_next):
            response = await call_next(request)
            if response.headers.get("content-type", "").startswith("text/event-stream"):
                # The browser drops its first connection before it reaches the API.
                provider.gate.set()
            return response

        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8001, access_log=False,
                                              timeout_graceful_shutdown=2))
        await server.serve()


if __name__ == "__main__":
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(main())
