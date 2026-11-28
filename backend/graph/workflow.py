"""A dependency graph of 16 agents, each with local validation and retries."""
from asyncio import sleep
from datetime import datetime, timezone
import json
import logging
from time import time
from typing import Annotated, Literal, TypedDict

from langgraph.config import get_config, get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import JsonValue, ValidationError

from backend.agents.types import Research, Source
from backend.context import AgentInputs
from backend.evaluation import (
    RESEARCH_AGENTS, citations_for, deterministic_issues, json_issue, judge, validate_output, validation_issues,
)
from backend.graph.agents import AGENTS, model_tier
from backend.llm.client import ProviderError

LOGGER = logging.getLogger(__name__)
PRICING = "pricing_strategy"
PROVIDER_COOLDOWNS = (30, 60)


class Outcome(TypedDict, total=False):
    status: Literal["succeeded", "failed", "skipped"]
    content: JsonValue
    warnings: list[str]
    sources: list[Source]
    citations: list[dict[str, str]]
    evaluations: list[dict]


def merge_outcomes(left: dict[str, Outcome], right: dict[str, Outcome]) -> dict[str, Outcome]:
    return left | right


class RunState(TypedDict, total=False):
    founder: dict[str, str | None]
    outcomes: Annotated[dict[str, Outcome], merge_outcomes]
    completed_at: str
    status: Literal["succeeded", "partial", "failed"]


class AgentInput(TypedDict):
    founder: dict[str, str | None]
    outcomes: dict[str, Outcome]


class AgentOutput(TypedDict):
    outcomes: dict[str, Outcome]


class AgentState(AgentInput, total=False):
    upstream: dict[str, JsonValue]
    research: str
    sources: list[Source]
    warnings: list[str]
    candidate: str
    attempt: int
    evaluated: Outcome
    feedback: str
    founder_feedback: str
    provider_failed: bool
    provider_issue: str
    generation_cooldowns: int
    generation_retry_at: float | None
    judge_cooldowns: int
    judge_retry_at: float | None
    previous_pricing: JsonValue


RESEARCH_GUIDANCE = (
    "\nDistinguish retrieved observations from estimates and assumptions. Cite only supplied evidence. "
    "Use null for unavailable numeric metrics. Do not claim that FRED macro observations support industry market sizes."
)
CITATION_GUIDANCE = (
    '\nAdd evidence_claims to the output object for important sourced claims. Each entry must use '
    '{"claim_path": "/field/0/name", "source_url": "the exact supplied URL"} with a JSON Pointer '
    "to the actual value in your response. Omit evidence_claims when there are no sourced claims."
)
INVESTOR_GUIDANCE = (
    "\nUse only supplied business and financial values. Label estimates and projections. Omit unavailable claims. "
    "Do not invent traction, team members, funding, or sources."
)
FORECAST_GUIDANCE = (
    "\nUse the founder-approved tier prices below. Include pricing_assumptions keyed by exact tier name and "
    "copy each price_monthly_usd and price_annual_usd. For each month include tier_customers keyed by tier "
    "with nonnegative integer monthly and annual customer counts adding up to total_customers. "
    "Use subscription revenue only and explain excluded revenue. Calculate mrr_usd and revenue_usd as monthly "
    "customers times monthly price plus annual customers times annual price divided by 12. Round to cents. "
    "Derive net_profit_usd from revenue minus total_costs_usd and cumulative_loss_usd from the sum of net "
    "profit to date. Explain that cumulative operating profit is a simplified planning measure. "
    "Break-even is the first revenue-generating month with nonnegative net profit, or 0. "
    "Total the monthly revenue and costs. Set year-end ARR to the final month's annualized amount before "
    "rounding MRR. Derive LTV/CAC consistently or set it to null."
)


def agent_graph(agent_id, spec, llm, retries):
    def run_id():
        return get_config().get("configurable", {}).get("thread_id", "unknown")

    def provider_cooldown(exc, used):
        if exc.retryable and used < len(PROVIDER_COOLDOWNS):
            return exc.retry_after_seconds or PROVIDER_COOLDOWNS[used]
        return None

    def log_cooldown(stage, used, delay, issue):
        LOGGER.warning("\n%s | %s cooldown %d/%d | retrying in %.0f seconds\n  Run %s\n  - %s",
                       spec.label, stage, used + 1, len(PROVIDER_COOLDOWNS), delay, run_id(), issue)

    async def prepare(state: AgentState):
        outcomes = state.get("outcomes", {})
        upstream = {name: outcomes[name]["content"] for name in spec.required + spec.optional
                    if outcomes.get(name, {}).get("status") == "succeeded"}
        missing = [AGENTS[name].label for name in spec.required if name not in upstream]
        if missing:
            return {"evaluated": {"status": "skipped", "warnings": [
                "Required results unavailable: " + ", ".join(missing) + "."]}}
        get_stream_writer()({"type": "agent_started", "agent": agent_id})
        inputs = prompt_inputs(state["founder"], upstream)
        fetch = getattr(spec.module, "fetch_research", None)
        research = await fetch(inputs) if fetch else Research()
        sources = {source["url"]: source for name in upstream for source in outcomes[name].get("sources", [])}
        sources.update({source["url"]: source for source in research.sources})
        warnings = [f"{AGENTS[name].label} was unavailable as optional context."
                    for name in spec.optional if name not in upstream]
        if agent_id in RESEARCH_AGENTS and not research.sources:
            warnings.append("External research for this agent was unavailable. Review assumptions and estimates.")
        return {"upstream": upstream, "research": research.text, "sources": list(sources.values()), "warnings": warnings}

    async def generate(state: AgentState):
        attempt = state.get("attempt", 0) + 1
        if attempt > 1 or state.get("founder_feedback"):
            get_stream_writer()({"type": "agent_retrying", "agent": agent_id})
        upstream = state["upstream"]
        inputs = prompt_inputs(state["founder"], upstream)
        prompt = f"Agent: {spec.label}\n" + spec.module.build_prompt(inputs, state["research"])
        prompt += "\n\nFounder requirements: " + json.dumps(state["founder"], ensure_ascii=False)
        if agent_id in RESEARCH_AGENTS:
            prompt += RESEARCH_GUIDANCE
        if agent_id == "competitor_analysis":
            prompt += (" Use an empty competitors list if no profiles can be supported. For each included competitor "
                       "cite /competitors/{index}/name and leave unverified pricing or funding fields null.")
        if agent_id == "market_research":
            prompt += " Cite the evidence underlying market sizes when available, or leave unsupported sizes null."
        if state["sources"] and agent_id != "customer_personas":
            prompt += CITATION_GUIDANCE + "\nSupplied sources: " + json.dumps(state["sources"], ensure_ascii=False)
        if agent_id in {"pitch_deck", "executive_summary"}:
            prompt += INVESTOR_GUIDANCE
            if agent_id == "pitch_deck":
                prompt += (" Return an object containing slides and key_metrics_snapshot. In the snapshot copy "
                           "arr_month_12_usd and breakeven_month from the accepted financial projection exactly. "
                           + json.dumps({key: upstream["financial_projections"][key]
                                         for key in ("arr_month_12_usd", "breakeven_month")}))
        if agent_id == "tech_architecture":
            prompt += (" Add feature_components mapping each exact must-have product feature to the component that "
                       "supports it: " + json.dumps([row["feature"] for row in upstream["product_design"]["must_have_features"]]))
        if agent_id == "financial_projections":
            prompt += FORECAST_GUIDANCE + "\nApproved tiers: " + json.dumps(upstream[PRICING]["tiers"])
        if agent_id == "risk_register":
            prompt += "\nUse distinct risk IDs and lowercase high, medium or low for probability and impact."
        if state.get("founder_feedback"):
            prompt += "\nPrevious pricing draft: " + json.dumps(state["previous_pricing"], ensure_ascii=False)
            prompt += "\nFounder request for pricing changes: " + json.dumps(state["founder_feedback"], ensure_ascii=False)
        if state.get("feedback"):
            prompt += "\nCorrect these issues in the complete regenerated output: " + json.dumps(state["feedback"], ensure_ascii=False)
        max_tokens = {"financial_projections": 8192, "risk_register": 6144}.get(agent_id, 4096)
        try:
            candidate = await llm.complete(prompt, max_tokens=max_tokens, tier=model_tier(agent_id),
                                           log_context=f"{spec.label} | {run_id()} | generation {attempt}")
        except ProviderError as exc:
            cooldowns = state.get("generation_cooldowns", 0)
            delay = provider_cooldown(exc, cooldowns)
            if delay is not None:
                log_cooldown("generation", cooldowns, delay, str(exc))
                return {"generation_cooldowns": cooldowns + 1, "generation_retry_at": time() + delay}
            return {"provider_failed": True, "provider_issue": str(exc), "candidate": "", "attempt": attempt}
        return {"provider_failed": False, "candidate": candidate, "attempt": attempt,
                "judge_cooldowns": 0, "judge_retry_at": None}

    async def evaluate(state: AgentState):
        history = state.get("evaluated", {}).get("evaluations", [])
        if state["provider_failed"]:
            issue = state.get("provider_issue") or "The AI provider could not generate a response."
            return rejected(state, "provider", [issue], history, retry=False)
        content, errors = validate_output(agent_id, state["candidate"])
        if errors:
            return rejected(state, "schema", errors, history)
        sources = state["sources"]
        declared = content.pop("evidence_claims", []) if isinstance(content, dict) else []
        if isinstance(content, dict):
            for key in ("tool_evidence", "founder_price_revision", "analysis_basis"):
                content.pop(key, None)
            if "data_sources_referenced" in content:
                supplied = {source["url"] for source in sources}
                references = content["data_sources_referenced"]
                content["data_sources_referenced"] = [url for url in references if isinstance(url, str) and url in supplied
                                                      ] if isinstance(references, list) else []
        citations = citations_for(content, declared, sources)
        issues = deterministic_issues(agent_id, content, state["upstream"], citations, sources)
        if issues:
            return rejected(state, "deterministic", issues, history)
        review_context = None
        if state.get("founder_feedback"):
            review_context = {"request": state["founder_feedback"], "previous_draft": state["previous_pricing"]}
        cooldowns = state.get("judge_cooldowns", 0)
        try:
            judgment = await judge(llm, agent_id, state["founder"], state["upstream"], content, sources, citations,
                                   review_context,
                                   log_context=f"{spec.label} | {run_id()} | judge {state['attempt']}.{cooldowns + 1}")
        except ProviderError as exc:
            issue = str(exc) or "The AI judge was unavailable."
            delay = provider_cooldown(exc, cooldowns)
            if delay is not None:
                log_cooldown("judge", cooldowns, delay, issue)
                return {"judge_cooldowns": cooldowns + 1, "judge_retry_at": time() + delay,
                        "evaluated": {"status": "failed", "evaluations": [*history, {
                            "stage": "judge_provider", "attempt": state["attempt"], "issues": [issue],
                        }]}}
            return rejected(state, "judge_provider", [issue], history, retry=False)
        except ValidationError as exc:
            return reject_judge_response(state, history, validation_issues(exc))
        except json.JSONDecodeError as exc:
            return reject_judge_response(state, history, [json_issue(exc)])
        except (TypeError, ValueError, RecursionError):
            return reject_judge_response(state, history)
        assessment = judgment.model_dump()
        if not judgment.passed:
            return rejected(state, "judge", [*judgment.issues, judgment.feedback], history, assessment=assessment)
        warnings = list(state["warnings"])
        if agent_id in {"market_research", "competitor_analysis"} and not citations:
            warnings.append("No claim-level citations were available. Treat this analysis as provisional.")
        return {"evaluated": {"status": "succeeded", "content": content, "sources": sources, "citations": citations,
                              "warnings": warnings,
                              "evaluations": [*history, {"stage": "judge", "attempt": state["attempt"],
                                                         "assessment": assessment}]}}

    def reject_judge_response(state, history, details=None):
        return rejected(state, "judge_schema",
                        ["The judge returned an invalid assessment. Regenerate a concise complete output."],
                        history, details=details)

    def rejected(state, stage, issues, history, *, retry=True, assessment=None, details=None):
        attempt = state["attempt"]
        will_retry = retry and attempt <= retries
        diagnostics = details or issues
        evaluation = {"stage": stage, "attempt": attempt, "issues": diagnostics, "assessment": assessment}
        lines = "\n".join(f"  - {json.dumps(issue, ensure_ascii=False)[1:-1]}" for issue in diagnostics)
        LOGGER.warning(
            "\n%s (%s) | attempt %d/%d | stage=%s | %s\n  Run %s\n%s",
            spec.label, agent_id, attempt, retries + 1, stage,
            "retrying" if will_retry else "output withheld", run_id(), lines[:3000],
        )
        warning = (issues[0] if stage in {"provider", "judge_provider"}
                   else "The output could not be verified and was withheld.")
        return {"feedback": "\n".join(issues)[:3000] if will_retry else "",
                "evaluated": {"status": "failed", "warnings": [warning], "evaluations": [*history, evaluation]}}

    def route_evaluation(state: AgentState):
        if state.get("judge_retry_at") is not None:
            return "judge_cooldown"
        if state["evaluated"]["status"] == "succeeded":
            return "review" if agent_id == PRICING else "publish"
        return "generate" if state["feedback"] else "publish"

    def cooldown_node(deadline_key):
        async def wait(state: AgentState):
            get_stream_writer()({"type": "agent_retrying", "agent": agent_id})
            remaining = state[deadline_key] - time()
            if remaining > 0:
                await sleep(remaining)
            return {deadline_key: None}
        return wait

    def review_pricing(state: AgentState):
        outcome = state["evaluated"]
        decision = interrupt({key: outcome[key] for key in ("content", "sources", "citations", "warnings")})
        if decision["decision"] == "approve":
            return {"founder_feedback": ""}
        return {"founder_feedback": decision["feedback"], "previous_pricing": outcome["content"],
                "feedback": "", "attempt": 0, "generation_cooldowns": 0}

    def publish(state: AgentState):
        outcome = state["evaluated"]
        return {"outcomes": {agent_id: outcome}}

    graph = StateGraph(AgentState, input_schema=AgentInput, output_schema=AgentOutput)
    graph.add_node("prepare", prepare)
    graph.add_node("generate", generate)
    graph.add_node("evaluate", evaluate)
    graph.add_node("generation_cooldown", cooldown_node("generation_retry_at"))
    graph.add_node("judge_cooldown", cooldown_node("judge_retry_at"))
    graph.add_node("publish", publish)
    graph.add_edge(START, "prepare")
    graph.add_conditional_edges("prepare", lambda state: "publish" if "evaluated" in state else "generate",
                                ["publish", "generate"])
    graph.add_conditional_edges("generate", lambda state: "generation_cooldown"
                                if state.get("generation_retry_at") is not None else "evaluate",
                                ["generation_cooldown", "evaluate"])
    graph.add_edge("generation_cooldown", "generate")
    graph.add_edge("judge_cooldown", "evaluate")
    routes = ["generate", "publish", "judge_cooldown"]
    if agent_id == PRICING:
        graph.add_node("review", review_pricing)
        graph.add_conditional_edges("review", lambda state: "generate" if state["founder_feedback"] else "publish",
                                    ["generate", "publish"])
        routes.append("review")
    graph.add_conditional_edges("evaluate", route_evaluation, routes)
    graph.add_edge("publish", END)
    return graph.compile()


def prompt_inputs(founder, upstream):
    inputs = dict(upstream)
    if "problem_refined" in inputs:
        inputs["problem_refined"] = inputs["problem_refined"]["problem_refined"]
    return AgentInputs(problem_raw=founder["problem"], domain=founder.get("domain"),
                       geography=founder.get("geography"), **inputs)


def finish(state: RunState):
    outcomes = state["outcomes"]
    accepted = sum(result["status"] == "succeeded" for result in outcomes.values())
    clean = accepted == len(AGENTS) and not any(result.get("warnings") for result in outcomes.values())
    return {"completed_at": datetime.now(timezone.utc).isoformat(),
            "status": "succeeded" if clean else "partial" if accepted else "failed"}


def build_graph(llm, checkpointer, evaluation_retries=2):
    graph = StateGraph(RunState)
    dependencies = {name: list(spec.required + spec.optional) for name, spec in AGENTS.items()}
    for name, spec in AGENTS.items():
        graph.add_node(name, agent_graph(name, spec, llm, evaluation_retries))
    for name, upstream in dependencies.items():
        graph.add_edge(upstream or START, name)
    leaves = [name for name in AGENTS if all(name not in upstream for upstream in dependencies.values())]
    graph.add_node("finish", finish)
    graph.add_edge(leaves, "finish")
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=checkpointer)
