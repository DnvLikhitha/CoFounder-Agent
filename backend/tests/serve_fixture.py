"""Run the real FastAPI app with test-only Groq and research responses."""
import asyncio
from contextlib import ExitStack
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
        return await super().complete(prompt, **options)


async def main():
    database = os.environ["TEST_DATABASE_URL"]
    await migrate(database)
    with ExitStack() as stack:
        for mock in mock_research():
            stack.enter_context(mock)
        config = Settings(_env_file=None, database_url=database)
        app = create_app(config, provider=BrowserProvider(pause=0.1, retry_pricing=True))
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8001, access_log=False,
                                              timeout_graceful_shutdown=2))
        await server.serve()


if __name__ == "__main__":
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(main())
