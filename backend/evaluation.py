"""Schema checks and deterministic constraints."""
from decimal import Decimal
import json
from math import isclose
import re

from pydantic import JsonValue, TypeAdapter, ValidationError

from backend.agents.forecast import reviewed_forecast_error
from backend.agents.investor_metrics import investor_metrics
from backend.graph.agents import AGENTS

JSON_VALUE = TypeAdapter(JsonValue)
JSON_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)
RESEARCH_AGENTS = {"startup_idea", "market_research", "competitor_analysis", "financial_projections"}
UNIQUE = {
    "competitor_analysis": ("competitors", "name"), "product_design": ("must_have_features", "feature"),
    "mvp_roadmap": ("sprints", "sprint_number"), "pricing_strategy": ("tiers", "tier_name"),
    "risk_register": ("risks", "risk_id"), "database_schema": ("entities", "entity"),
}
METRICS = (
    "tam_usd_billions", "sam_usd_billions", "som_usd_millions", "cagr_percent",
    "arr_month_12_usd", "ltv_usd", "cac_usd", "ltv_cac_ratio", "breakeven_month",
)


def parse_json(raw):
    fenced = JSON_FENCE.fullmatch(raw.strip())
    return json.loads(fenced[1] if fenced else raw)


def validation_issues(exc):
    return [
        f"{'.'.join(map(str, error['loc'])) or 'Output'}: {error['msg']}"
        for error in exc.errors(include_input=False, include_url=False)[:8]
    ]


def json_issue(exc):
    return f"Invalid JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}."


def validate_output(agent, raw):
    if not raw or not raw.strip():
        return None, ["The provider returned an empty response. Return the requested JSON output."]
    try:
        value = parse_json(raw)
        if agent == "customer_personas" and isinstance(value, dict):
            value = value.get("personas")
        if agent == "pitch_deck" and isinstance(value, list):
            value = {"slides": value}
        AGENTS[agent].output.model_validate(value)
        JSON_VALUE.validate_python(value)
        json.dumps(value, allow_nan=False)
    except ValidationError as exc:
        return None, validation_issues(exc)
    except json.JSONDecodeError as exc:
        return None, [json_issue(exc)]
    except (TypeError, ValueError, RecursionError):
        return None, ["Return one complete, finite JSON value using the requested structure."]
    return value, []


def claim_paths(value, path=""):
    if isinstance(value, dict):
        for key, child in value.items():
            pointer = key.replace("~", "~0").replace("/", "~1")
            yield from claim_paths(child, f"{path}/{pointer}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from claim_paths(child, f"{path}/{index}")
    elif value is not None:
        yield path


def citations_for(content, declared, sources):
    paths = set(claim_paths(content))
    urls = {item["url"] for item in sources}
    pairs = []
    for claim in declared[:50] if isinstance(declared, list) else ():
        if not isinstance(claim, dict):
            continue
        path, url = claim.get("claim_path"), claim.get("source_url")
        if isinstance(path, str) and path in paths and isinstance(url, str) and url in urls and (path, url) not in pairs:
            pairs.append((path, url))
    return [{"claim_path": path, "source_url": url} for path, url in pairs]


def money(value):
    return Decimal(str(value))


def forecast_issues(content, pricing):
    error = reviewed_forecast_error(content, pricing)
    if error:
        return [error]
    rows = content["monthly_projections"]
    cumulative = Decimal(0)
    for index, row in enumerate(rows, 1):
        expected = money(row["revenue_usd"]) - money(row["total_costs_usd"])
        cumulative += expected
        if abs(money(row["net_profit_usd"]) - expected) > Decimal(".01"):
            return [f"Month {index} net profit must equal revenue minus total costs."]
        if abs(money(row["cumulative_loss_usd"]) - cumulative) > Decimal(".01"):
            return [f"Month {index} cumulative operating result must equal the sum of net profits to date."]
    if abs(money(content["total_12mo_costs_usd"]) - sum(money(row["total_costs_usd"]) for row in rows)) > Decimal(".01"):
        return ["Total 12-month costs must equal the sum of monthly costs."]
    breakeven = next((row["month"] for row in rows if row["net_profit_usd"] >= 0 and row["revenue_usd"] > 0), 0)
    if content["breakeven_month"] != breakeven:
        return ["Break-even must be the first revenue-generating month with nonnegative net profit, or 0."]
    ltv, cac, ratio = (content[key] for key in ("ltv_usd", "cac_usd", "ltv_cac_ratio"))
    if ratio is not None and (ltv is None or not cac or not isclose(ratio, ltv / cac, rel_tol=.01, abs_tol=.01)):
        return ["Report a consistent LTV/CAC ratio or null if LTV or positive CAC is unavailable."]
    return []


def deterministic_issues(agent, content, upstream, citations, sources):
    issues = []
    if agent in UNIQUE or agent == "customer_personas":
        rows, field = (content, "name") if agent == "customer_personas" else (
            content[UNIQUE[agent][0]], UNIQUE[agent][1])
        names = [str(row[field]).strip().casefold() for row in rows]
        if len(names) != len(set(names)):
            issues.append(f"Use unique values for {field}.")
    if agent == "market_research":
        tam, sam, som = (content[key] for key in METRICS[:3])
        sizes = [value for value in (tam, sam, None if som is None else som / 1000) if value is not None]
        if sizes != sorted(sizes, reverse=True):
            issues.append("Market estimates must satisfy TAM ≥ SAM ≥ SOM after converting units.")
        if sources and sizes and not any(c["claim_path"] in {f"/{key}" for key in METRICS[:3]} for c in citations):
            issues.append("Cite the evidence underlying at least one market size estimate, or leave unsupported sizes null.")
    if agent == "competitor_analysis":
        paths = {c["claim_path"] for c in citations}
        for index, rival in enumerate(content["competitors"]):
            if f"/competitors/{index}/name" not in paths:
                issues.append(f"Cite retrieved evidence for {rival['name'][:100]} or omit its profile.")
    if agent == "mvp_roadmap":
        sprints = content["sprints"]
        if [row["sprint_number"] for row in sprints] != list(range(1, len(sprints) + 1)):
            issues.append("Sprint numbers must be contiguous and chronological.")
        if content["total_weeks"] != sum(row["duration_weeks"] for row in sprints):
            issues.append("Total weeks must equal the sum of sprint durations.")
    if agent == "pricing_strategy" and any(
        money(tier["price_annual_usd"]) > money(tier["price_monthly_usd"]) * 12 + Decimal(".01")
        for tier in content["tiers"]
    ):
        issues.append("Annual pricing must not exceed twelve monthly payments.")
    if agent == "tech_architecture":
        features = {row["feature"] for row in upstream["product_design"]["must_have_features"]}
        components = content.get("feature_components")
        if not isinstance(components, dict) or set(components) != features or any(
            not isinstance(value, str) or not value.strip() for value in components.values()
        ):
            issues.append("Map each exact must-have product feature to a supporting component.")
    if agent == "financial_projections":
        issues.extend(forecast_issues(content, upstream["pricing_strategy"]))
    if agent in {"pitch_deck", "executive_summary"}:
        expected = {key: data[key] for name in ("market_research", "financial_projections")
                    for data in (upstream[name],) for key in METRICS if key in data}
        display_metrics = investor_metrics(upstream["market_research"], upstream["financial_projections"])
        display_metrics.update({key: display_metrics[alias] for key, alias in
                                {"market_size": "tam", "growth_rate": "cagr", "break_even": "breakeven",
                                 "12mo_arr": "arr"}.items()})
        snapshot = content.get("key_metrics_snapshot", {})
        if agent == "pitch_deck" and (not isinstance(snapshot, dict) or any(
            key not in snapshot or snapshot[key] != expected[key] for key in ("arr_month_12_usd", "breakeven_month")
        )):
            issues.append("Copy arr_month_12_usd and breakeven_month from the accepted forecast into key_metrics_snapshot.")
        for key, actual in snapshot.items() if isinstance(snapshot, dict) else ():
            if (key in expected and actual is not None and actual != expected[key]) or (
                key in display_metrics and actual is not None and str(actual) != display_metrics[key]
            ):
                issues.append(f"Use the accepted upstream value for {key}, or omit the metric.")
    return issues
