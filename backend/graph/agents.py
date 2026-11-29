"""The sixteen agents, their output schemas, and their dependencies."""
from dataclasses import dataclass
from types import ModuleType

from pydantic import BaseModel

from backend import agents
from backend.agents import outputs
from backend.agents.forecast import ForecastInputs


@dataclass(frozen=True)
class Agent:
    required: tuple[str, ...]
    optional: tuple[str, ...]
    output: type[BaseModel]
    module: ModuleType
    label: str
    phase: str = "Business"


AGENTS = {
    "problem_refined": Agent((), (), outputs.RefinedProblem, agents.agent0_refiner,
                             "Problem Refiner", "Foundation"),
    "startup_idea": Agent(("problem_refined",), (), outputs.StartupIdea, agents.agent1_idea,
                          "Idea Generator", "Foundation"),
    "market_research": Agent(("problem_refined", "startup_idea"), (), outputs.MarketResearch,
                             agents.agent2_market, "Market Research", "Research"),
    "competitor_analysis": Agent(("problem_refined", "startup_idea"), (), outputs.CompetitorAnalysis,
                                 agents.agent3_competitors, "Competitor Analysis", "Research"),
    "customer_personas": Agent(("problem_refined", "startup_idea", "market_research"), (),
                               outputs.CustomerPersonas, agents.agent4_personas, "Customer Personas", "Research"),
    "product_design": Agent(("problem_refined", "startup_idea", "customer_personas"), (),
                            outputs.ProductDesign, agents.agent5_product, "Product Designer", "Product"),
    "mvp_roadmap": Agent(("startup_idea", "product_design"), (), outputs.Roadmap,
                         agents.agent6_roadmap, "MVP Roadmap", "Product"),
    "business_model": Agent(("startup_idea", "market_research", "competitor_analysis"), (),
                            outputs.BusinessModel, agents.agent7_bizmodel, "Business Model"),
    "pricing_strategy": Agent(("startup_idea", "business_model"), ("competitor_analysis", "customer_personas"),
                              outputs.Pricing, agents.agent8_pricing, "Pricing Strategy"),
    "financial_projections": Agent(("startup_idea", "market_research", "business_model", "pricing_strategy"), (),
                                   ForecastInputs, agents.agent9_financials, "Financial Projections"),
    "risk_register": Agent(("startup_idea", "business_model"), (), outputs.RiskRegister,
                            agents.agent10_risk, "Risk Analyst"),
    "tech_architecture": Agent(("startup_idea", "product_design"), ("market_research",),
                               outputs.Architecture, agents.agent11_architecture, "Technical Architecture", "Technical"),
    "database_schema": Agent(("startup_idea", "product_design", "business_model", "customer_personas"), (),
                              outputs.DatabaseSchema, agents.agent12_database, "Database Schema", "Technical"),
    "security_compliance": Agent(("startup_idea", "product_design"), (), outputs.SecurityCompliance,
                                  agents.agent13_security, "Security and Compliance", "Technical"),
    "pitch_deck": Agent(("problem_refined", "startup_idea", "market_research", "business_model",
                         "pricing_strategy", "financial_projections"), ("competitor_analysis",),
                        outputs.PitchDeck, agents.agent14_pitchdeck, "Pitch Deck", "Investor"),
    "executive_summary": Agent(("problem_refined", "startup_idea", "market_research", "business_model",
                                 "pricing_strategy", "financial_projections"), ("risk_register",),
                                outputs.ExecutiveSummary, agents.agent15_execsummary, "Executive Summary", "Investor"),
}


COMPLEX_AGENTS = frozenset({
    "market_research", "pricing_strategy", "financial_projections", "tech_architecture",
    "database_schema", "security_compliance", "pitch_deck", "executive_summary",
})


def model_tier(agent_id):
    return "complex" if agent_id in COMPLEX_AGENTS else "standard"
