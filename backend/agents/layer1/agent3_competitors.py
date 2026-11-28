"""
Layer 1: Agent 3 — Competitor Intelligence Agent
Analyzes supported competitors and identifies potential market gaps.
Uses SerpAPI to discover real competitors and their pricing.
"""
from backend.agents.types import Research
from backend.context import AgentInputs
from backend.tools.search import search_web


PROMPT_TEMPLATE = """You are a Competitive Intelligence Analyst specializing in startup ecosystems.

Startup: {startup_name}
Problem Being Solved: {problem_refined}
Domain: {domain}
Our Value Proposition: {value_prop}
{external_research_block}

Analyze the competitive landscape using the supplied research. Include up to five supported competitor profiles.
For every profile, strengths and weaknesses must each be a JSON array of strings. Use [] for an unsupported
list and ["one item"] for a single observation. Use an empty competitors array if no profiles are supported.
If the research does not establish a gap, keep market_gaps as a nonempty array with a sentence explaining that
no gaps were verified, or explicitly label proposed gaps as hypotheses. Use "unknown" for an unsupported threat
level. Clearly label proposed competitive advantages as hypotheses. Ignore unrelated results.

Output EXACTLY this JSON:

```json
{{
  "competitors": [
    {{
      "name": "Competitor name",
      "founded_year": 2019,
      "funding_stage": "Series B",
      "estimated_funding_usd_millions": 50,
      "pricing_model": "SaaS subscription",
      "starting_price_monthly": 99,
      "target_customer": "SMBs",
      "strengths": ["Brand recognition", "Strong API"],
      "weaknesses": ["Expensive", "Complex setup", "No mobile app"],
      "market_position": "leader|challenger|niche|follower"
    }}
  ],
  "market_gaps": [
    "Gap 1: What competitors are NOT doing that customers want",
    "Gap 2: Underserved segment or use case",
    "Gap 3: Price-performance gap"
  ],
  "our_competitive_advantages": ["advantage1", "advantage2", "advantage3"],
  "threat_level": "low|medium|high|unknown",
  "competitive_moat_recommendation": "What moat should our startup build? (e.g. data network effects, switching costs, brand)"
}}
```
"""


async def fetch_research(ctx: AgentInputs) -> Research:
    concept = ctx.startup_idea.get("one_liner") or ctx.problem_refined or ctx.problem_raw or ctx.domain or "startup"
    query = " ".join(filter(None, (concept[:180], ctx.geography, "existing platforms alternatives pricing")))
    return await search_web(query, num_results=8)

def build_prompt(ctx: AgentInputs, external_research: str = "") -> str:
    idea = ctx.startup_idea
    block = f"\nExternal Research (real competitors and pricing - use these when possible):\n{external_research}\n" if external_research else ""
    return PROMPT_TEMPLATE.format(
        startup_name=idea.get("startup_name", "Our Startup"),
        problem_refined=ctx.problem_refined,
        domain=ctx.domain or "General",
        value_prop=idea.get("value_proposition", ""),
        external_research_block=block,
    )
