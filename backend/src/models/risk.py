"""Risk engine result models."""

from pydantic import BaseModel, Field


class RiskViolation(BaseModel):
    """A single risk rule violation."""

    rule: str = Field(description="Rule identifier (e.g. 'max_position_pct')")
    description: str = Field(description="Human-readable violation description")
    computed_value: float = Field(
        description="The computed value that triggered the violation"
    )
    threshold: float = Field(description="The threshold that was exceeded")


class RiskResult(BaseModel):
    """Result from risk engine validation."""

    approved: bool = Field(description="Whether the recommendation passed all rules")
    violations: list[RiskViolation] = Field(
        default_factory=list,
        description="All rule violations found (empty if approved)",
    )
    ticker: str = Field(description="Ticker that was evaluated")
    recommendation_value_gbp: float = Field(
        description="Proposed position value in GBP"
    )
    portfolio_value_gbp: float = Field(
        description="Total portfolio value at time of evaluation"
    )
