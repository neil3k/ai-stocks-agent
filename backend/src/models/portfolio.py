"""Portfolio and position models."""

from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Position(BaseModel):
    """A single holding within the portfolio."""

    ticker: str = Field(description="Standard ticker symbol")
    trading212_ticker: Optional[str] = Field(
        default=None, description="Resolved Trading 212 ticker"
    )
    quantity: float = Field(ge=0.0, description="Share quantity held")
    average_cost: float = Field(ge=0.0, description="Average purchase price (GBP)")
    current_price: float = Field(ge=0.0, description="Latest market price")
    current_value: float = Field(ge=0.0, description="quantity × current_price")
    unrealised_pnl: float = Field(
        default=0.0, description="Current unrealised profit/loss"
    )
    last_updated: datetime = Field(
        default_factory=_utcnow, description="Last price update timestamp"
    )


class Portfolio(BaseModel):
    """Current state of portfolio holdings and cash."""

    user_id: str = Field(description="Owner user ID")
    positions: list[Position] = Field(
        default_factory=list, description="Open positions"
    )
    available_cash: float = Field(ge=0.0, description="Available cash balance (GBP)")
    total_value: float = Field(
        ge=0.0,
        description="Total account value (cash + sum of position values)",
    )
    overall_return_pct: float = Field(
        default=0.0, description="Overall return percentage"
    )
    last_updated: datetime = Field(
        default_factory=_utcnow, description="Last portfolio update timestamp"
    )
