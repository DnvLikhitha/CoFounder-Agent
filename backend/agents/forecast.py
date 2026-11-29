"""Calculate and validate subscription forecasts using approved pricing."""
from decimal import Decimal

from pydantic import ConfigDict, Field, ValidationError

from backend.agents.outputs import Financials, Money, OneToTwelve, Output, Projection


class Prices(Output):
    model_config = ConfigDict(extra="forbid")
    price_monthly_usd: Money
    price_annual_usd: Money


class Customers(Output):
    model_config = ConfigDict(extra="forbid")
    monthly: int = Field(ge=0)
    annual: int = Field(ge=0)


class ForecastMonth(Output):
    month: OneToTwelve
    tier_customers: dict[str, Customers]
    total_costs_usd: Money
    direct_costs_usd: Money | None = None


class ForecastInputs(Output):
    assumptions: dict = Field(min_length=1)
    monthly_projections: list[ForecastMonth] = Field(min_length=12, max_length=12)
    ltv_usd: Money | None = None
    cac_usd: Money | None = None


class ForecastInputError(ValueError):
    """A forecast input that cannot be applied to the approved prices."""


class ReviewedProjection(Projection):
    tier_customers: dict[str, Customers]
    revenue_usd: Money
    total_costs_usd: Money
    cumulative_loss_usd: float


class ReviewedForecast(Financials):
    pricing_assumptions: dict[str, Prices]
    monthly_projections: list[ReviewedProjection] = Field(min_length=12, max_length=12)
    total_12mo_revenue_usd: Money
    total_12mo_costs_usd: Money
    arr_month_12_usd: Money


def approved_prices(pricing):
    return {tier["tier_name"]: {"price_monthly_usd": tier["price_monthly_usd"],
                               "price_annual_usd": tier["price_annual_usd"]} for tier in pricing["tiers"]}


def money(value):
    return Decimal(str(value))


def annual_rate(prices, allocations):
    return sum((money(prices[tier]["price_monthly_usd"]) * count["monthly"] * 12
                + money(prices[tier]["price_annual_usd"]) * count["annual"]
                for tier, count in allocations.items()), Decimal(0))


def calculate_forecast(content, pricing):
    prices = approved_prices(pricing)
    rows = []
    total_revenue = total_costs = cumulative = Decimal(0)
    for month, row in enumerate(content["monthly_projections"], 1):
        if row["month"] != month:
            raise ForecastInputError("Provide one forecast entry for each month from 1 to 12 in order.")
        allocations = row["tier_customers"]
        if allocations.keys() - prices.keys():
            raise ForecastInputError(f"Month {month} tier_customers must use the exact founder-approved tier names.")
        customers = sum(count["monthly"] + count["annual"] for count in allocations.values())
        run_rate = annual_rate(prices, allocations)
        revenue = round(run_rate / 12, 2)
        costs = round(money(row["total_costs_usd"]), 2)
        direct_costs = row.get("direct_costs_usd")
        gross_profit = None
        if direct_costs is not None:
            direct_costs = round(money(direct_costs), 2)
            if direct_costs > costs:
                raise ForecastInputError(f"Month {month} direct_costs_usd cannot exceed total_costs_usd.")
            gross_profit = float(revenue - direct_costs)
        profit = revenue - costs
        cumulative += profit
        total_revenue += revenue
        total_costs += costs
        rows.append({**row, "total_customers": customers, "mrr_usd": float(revenue), "revenue_usd": float(revenue),
                     "total_costs_usd": float(costs), "gross_profit_usd": gross_profit, "net_profit_usd": float(profit),
                     "cumulative_loss_usd": float(cumulative)})

    ltv, cac = content.get("ltv_usd"), content.get("cac_usd")
    ratio = float(round(money(ltv) / money(cac), 2)) if ltv is not None and cac else None
    breakeven = next((row["month"] for row in rows if row["net_profit_usd"] >= 0 and row["revenue_usd"] > 0), 0)
    return {**content, "pricing_assumptions": prices, "monthly_projections": rows,
            "total_12mo_revenue_usd": float(total_revenue), "total_12mo_costs_usd": float(total_costs),
            "arr_month_12_usd": float(round(run_rate, 2)), "breakeven_month": breakeven,
            "ltv_usd": ltv, "cac_usd": cac, "ltv_cac_ratio": ratio}


def reviewed_forecast_error(content, pricing):
    try:
        forecast = ReviewedForecast.model_validate(content)
    except ValidationError:
        return "The forecast must disclose its prices, customer allocations, and revenue calculations."
    approved = approved_prices(pricing)
    if {name: prices.model_dump() for name, prices in forecast.pricing_assumptions.items()} != approved:
        return "The forecast must use the founder-approved prices for every tier."

    annual_run_rate = Decimal(0)
    recognized_revenue = Decimal(0)
    for month in forecast.monthly_projections:
        if month.tier_customers.keys() - approved.keys() or sum(
                count.monthly + count.annual for count in month.tier_customers.values()) != month.total_customers:
            return f"Month {month.month} customer allocations must use approved tiers and match total customers."
        annual_run_rate = annual_rate(approved, {tier: count.model_dump() for tier, count in month.tier_customers.items()})
        for amount in (month.mrr_usd, month.revenue_usd):
            if abs(money(amount) * 12 - annual_run_rate) > Decimal("0.06"):
                return f"Month {month.month} recurring revenue must match the approved prices and customer allocations."
        recognized_revenue += money(month.revenue_usd)
    if abs(money(forecast.arr_month_12_usd) - annual_run_rate) > Decimal("0.005"):
        return "Year-end ARR must match the annualized revenue from the final month's customer allocations."
    if abs(money(forecast.total_12mo_revenue_usd) - recognized_revenue) > Decimal("0.005"):
        return "Total 12-month revenue must match the sum of monthly recognized revenue."
    return None
