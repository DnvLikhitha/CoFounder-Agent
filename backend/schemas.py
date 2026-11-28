"""Input shared by FastAPI and the startup graph."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


class RunInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    problem: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)]
    domain: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None
    geography: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None


class PricingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    review_id: str = Field(min_length=1, max_length=100)
    decision: Literal["approve", "revise"]
    feedback: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)] | None = None

    @model_validator(mode="after")
    def require_feedback(self):
        if self.decision == "revise" and not self.feedback:
            raise ValueError("Enter feedback to request a pricing change.")
        return self
