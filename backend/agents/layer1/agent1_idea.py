"""
Layer 1: Agent 1 — Startup Idea Generator
Generates 3 startup concepts and selects the strongest one.
Uses SerpAPI to validate similar startups exist and find naming conflicts.
"""
from backend.agents.types import Research
from backend.context import AgentInputs
from backend.tools.search import search_web


PROMPT_TEMPLATE = """You are a serial entrepreneur and YC partner who has seen 1000+ startup pitches.

Problem Statement: {problem_refined}
Domain: {domain}
Target Geography: {geography}
{external_research_block}

Step 1: Generate EXACTLY 3 distinct startup ideas that solve this problem in fundamentally different ways.
Step 2: Compare each on potential reach, differentiation, feasibility, and timing. Treat these as hypotheses.
Step 3: Select the BEST one.

Describe the benefits and advantages as proposals to validate. Use supplied research only for factual claims.
Do not invent an existing dataset, user traction, measured performance, or confirmed competitive advantage.

For your selected idea, output EXACTLY this JSON:

```json
{{
  "startup_name": "Two or three memorable words (e.g. 'NestFinder AI')",
  "tagline": "Under 10 words that captures the essence",
  "one_liner": "One sentence explaining what it does and who it's for",
  "value_proposition": "The benefit the proposed product aims to deliver",
  "target_customer": "Specific description (e.g. 'B2B SaaS for HR teams at 50-200 person companies')",
  "key_differentiator": "The proposed capability that distinguishes the idea",
  "unfair_advantage": "A potential advantage to validate, or unknown",
  "business_type": "B2B|B2C|B2B2C|Marketplace|Platform",
  "rejected_ideas": [
    {{"name": "Idea 1 name", "reason_rejected": "why not chosen"}},
    {{"name": "Idea 2 name", "reason_rejected": "why not chosen"}}
  ]
}}
```
"""


async def fetch_research(ctx: AgentInputs) -> Research:
    query = f"startups solving {ctx.problem_refined or ctx.problem_raw[:100]} {ctx.domain or ''}"
    text = await search_web(query, num_results=5)
    return text

def build_prompt(ctx: AgentInputs, external_research: str = "") -> str:
    block = f"\nExternal Research (use to validate ideas, avoid naming conflicts):\n{external_research}\n" if external_research else ""
    return PROMPT_TEMPLATE.format(
        problem_refined=ctx.problem_refined or ctx.problem_raw,
        domain=ctx.domain or "General",
        geography=ctx.geography or "Global",
        external_research_block=block,
    )
