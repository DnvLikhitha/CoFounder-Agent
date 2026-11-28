"""Retrieve recent macroeconomic observations from FRED."""
import asyncio
import logging

import httpx

from backend.agents.types import Research, Source
from backend.config import settings

logger = logging.getLogger(__name__)

FRED_SERIES = {
    "FEDFUNDS": "Federal Funds Rate (%)",
    "CPIAUCSL": "Consumer Price Index (inflation proxy)",
    "UNRATE": "Unemployment Rate (%)",
    "GDP": "Gross Domestic Product",
    "DFF": "Effective Federal Funds Rate",
}


async def fetch_fred_data(series_ids: list[str] | None = None) -> Research:
    key = settings.fred_api_key.get_secret_value()
    if not key:
        return Research()
    ids = series_ids or ["FEDFUNDS", "DFF", "UNRATE"]
    async with httpx.AsyncClient(timeout=10) as client:
        async def fetch(series_id: str) -> Source | None:
            try:
                response = await client.get("https://api.stlouisfed.org/fred/series/observations", params={
                    "series_id": series_id, "api_key": key, "file_type": "json", "sort_order": "desc", "limit": 3,
                })
                response.raise_for_status()
                for observation in response.json().get("observations", []):
                    if observation.get("value") not in (None, ".", ""):
                        return {"url": f"https://fred.stlouisfed.org/series/{series_id}",
                                "title": FRED_SERIES.get(series_id, series_id),
                                "snippet": str(observation["value"]), "date": observation["date"]}
            except httpx.HTTPStatusError as exc:
                logger.warning("FRED observation unavailable (series=%s, HTTP %d)", series_id, exc.response.status_code)
            except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError) as exc:
                logger.warning("FRED observation unavailable (series=%s, %s)", series_id, type(exc).__name__)
            return None

        results = await asyncio.gather(*(fetch(series_id) for series_id in ids[:5]))
    sources = [source for source in results if source]
    text = "\n".join(f"- {item['title']}: {item['snippet']} (as of {item['date']})\nSource: {item['url']}"
                     for item in sources)
    return Research(text, sources)
