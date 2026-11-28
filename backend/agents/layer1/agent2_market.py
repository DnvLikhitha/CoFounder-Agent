"""
Layer 1: Agent 2 — Market Research Analyst
Estimates market size, growth, and dynamics like a McKinsey analyst.
Uses SerpAPI for market data + FRED for macro economic indicators.
"""
import asyncio

from backend.agents.types import Research
from backend.context import AgentInputs
from backend.tools.search import search_web
from backend.tools.fred_client import fetch_fred_data


PROMPT_TEMPLATE = """You are a Senior Market Research Analyst at McKinsey & Company.

Startup: {startup_name}
Problem: {problem_refined}
Domain: {domain}
Target Customer: {target_customer}
{external_research_block}

Conduct a comprehensive market sizing analysis.

Use the TAM-SAM-SOM framework:
- TAM (Total Addressable Market): Everyone who has this problem globally
- SAM (Serviceable Addressable Market): The portion you can realistically reach
- SOM (Serviceable Obtainable Market): What you can capture in years 1-3

Output EXACTLY this JSON:

```json
{{
  "tam_usd_billions": 12.5,
  "sam_usd_billions": 2.1,
  "som_usd_millions": 45,
  "cagr_percent": 18.5,
  "market_maturity": "emerging|growing|mature|declining",
  "market_trends": [
    "Trend 1: description",
    "Trend 2: description",
    "Trend 3: description"
  ],
  "target_segments": [
    {{"segment": "Segment name", "size_percent": 40, "pain_level": "high"}},
    {{"segment": "Segment name", "size_percent": 35, "pain_level": "medium"}}
  ],
  "key_market_drivers": ["driver1", "driver2", "driver3"],
  "regulatory_environment": "Cited observations on relevant regulations, or unknown pending verification",
  "market_timing": "Explain what the evidence suggests about launch timing, or state that it is uncertain",
  "data_sources_referenced": []
}}
```

Label market sizes as estimates and describe the basis in market_timing. Keep market_timing a nonempty string
even when evidence is limited. Use null for unsupported numeric estimates such as TAM, SAM, SOM, CAGR, and
segment sizes. Clearly distinguish supported observations from hypotheses. If the sources do not establish any
market trends, use a nonempty market_trends array with a sentence explaining that the trends are unverified.
List only sources available in the input. Treat FRED observations as macroeconomic context.
Set each segment's pain_level to "unknown" unless supplied evidence supports the assessment. Report the
regulatory environment as unknown pending verification when the supplied evidence does not establish it.
"""


async def fetch_research(ctx: AgentInputs) -> Research:
    concept = ctx.startup_idea.get("one_liner") or ctx.problem_refined or ctx.problem_raw or ctx.domain or "market"
    search_q = " ".join(filter(None, (concept[:180], ctx.geography, "market size demand survey latest report")))
    search_res, fred_res = await asyncio.gather(search_web(search_q, num_results=5), fetch_fred_data())
    return Research("\n\n".join(part for part in (search_res.text, fred_res.text) if part),
                    search_res.sources + fred_res.sources)

def build_prompt(ctx: AgentInputs, external_research: str = "") -> str:
    idea = ctx.startup_idea
    block = f"\nExternal Research (use to ground your estimates):\n{external_research}\n" if external_research else ""
    return PROMPT_TEMPLATE.format(
        startup_name=idea.get("startup_name", "Our Startup"),
        problem_refined=ctx.problem_refined,
        domain=ctx.domain or "General",
        target_customer=idea.get("target_customer", ""),
        external_research_block=block,
    )
