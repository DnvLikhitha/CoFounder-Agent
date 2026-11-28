"""Retrieve titles, snippets and URLs from SerpAPI."""
import logging

import httpx

from backend.agents.types import Research, Source, is_web_url
from backend.config import settings

logger = logging.getLogger(__name__)


async def search_web(query: str, num_results: int = 5) -> Research:
    key = settings.serpapi_api_key.get_secret_value()
    if not key:
        return Research()
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get("https://serpapi.com/search", params={
                "q": query, "api_key": key, "num": min(num_results, 10), "engine": "google",
            })
            response.raise_for_status()
            results = response.json().get("organic_results", [])
        sources: list[Source] = []
        for result in results[:num_results]:
            url = result.get("link", "")
            if isinstance(url, str) and len(url) <= 2048 and is_web_url(url):
                source: Source = {"url": url, "title": str(result.get("title", ""))[:250],
                                  "snippet": str(result.get("snippet", ""))[:700]}
                if date := result.get("date"):
                    source["date"] = str(date)[:100]
                sources.append(source)
    except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
        logger.warning("SerpAPI search unavailable (%s)", type(exc).__name__)
        return Research()
    text = "\n\n".join(f"{item['title']}\n{item['snippet']}\nSource: {item['url']}" for item in sources)
    return Research(text, sources)
