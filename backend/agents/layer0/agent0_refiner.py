"""
Layer 0: Agent 0 — Problem Refiner
Clarifies and enriches raw user input before passing to all other agents.
"""
from backend.agents.types import safe_text
from backend.context import AgentInputs


PROMPT_TEMPLATE = """You are an expert startup advisor and problem analyst.

A user has submitted this raw problem statement:
<user_problem>{problem_raw}</user_problem>

Domain hint: {domain}
Geography: {geography}

Your task is to REFINE and ENRICH this problem statement so it is:
1. Specific (not vague)
2. Focused on a real user pain point
3. Framed as an opportunity

Think step by step about:
- WHO specifically suffers from this problem?
- WHEN and WHERE does this problem occur?
- WHY existing solutions fail?
- What scale, if any, did the founder report?

Use the founder's input as the only source. Describe inferred pain, frequency, and scale as hypotheses.
Do not invent market-size figures, studies, or citations. Leave market sizing to Market Research.
Use "unknown" for pain_intensity unless the founder reports a severity. If the founder does not name
existing solutions or their shortcomings, use an empty list and describe any proposed gaps as hypotheses.

Then output EXACTLY this JSON:

```json
{{
  "problem_refined": "A 2-3 sentence crisp problem statement",
  "target_user": "Specific description of the primary user who has this problem",
  "pain_intensity": "high|medium|low|unknown",
  "existing_solutions": ["solution1", "solution2", "solution3"],
  "why_existing_solutions_fail": "Brief explanation",
  "problem_tags": ["tag1", "tag2", "tag3"],
  "domain_confirmed": "The confirmed domain/industry",
  "opportunity_statement": "One sentence framing this as a market opportunity"
}}
```
"""


def build_prompt(ctx: AgentInputs, external_research: str = "") -> str:
    return PROMPT_TEMPLATE.format(
        problem_raw=safe_text(ctx.problem_raw),
        domain=ctx.domain or "Not specified",
        geography=ctx.geography or "Global",
    )
