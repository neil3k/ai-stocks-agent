"""Recommendation models."""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Action(str, Enum):
    """Recommendation action types."""

    BUY = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"
    WAIT = "WAIT"


class RecommendationStatus(str, Enum):
    """Recommendation lifecycle status."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class OrderStatus(str, Enum):
    """Order submission status."""

    NOT_SUBMITTED = "not_submitted"
    SUBMITTED = "submitted"
    AMBIGUOUS = "ambiguous"
    FAILED = "failed"


class DraftRecommendation(BaseModel):
    """A recommendation before risk validation.

    Used as input to the RiskEngine for validation.
    """

    ticker: str = Field(description="Standard ticker symbol")
    action: Action = Field(description="Recommended action")
    conviction_score: int = Field(ge=0, le=100, description="Conviction score (0-100)")
    suggested_allocation_gbp: float = Field(
        ge=0.0, description="Suggested allocation in GBP"
    )
    quantity: float = Field(ge=0.0, description="Share quantity (up to 4 decimals)")
    holding_period_months: int = Field(ge=1, description="Expected holding period")
    estimated_fees: float = Field(
        default=0.0, ge=0.0, description="Estimated trading fees in GBP"
    )


class Recommendation(BaseModel):
    """A complete recommendation with thesis, risks, and allocation."""

    recommendation_id: str = Field(description="Unique recommendation identifier (ULID)")
    user_id: str = Field(description="Owner user ID")
    ticker: str = Field(description="Standard ticker symbol")
    trading212_ticker: Optional[str] = Field(
        default=None, description="Resolved Trading 212 ticker"
    )
    company_name: Optional[str] = Field(default=None, description="Company name")
    action: Action = Field(description="Recommended action")
    conviction_score: int = Field(ge=0, le=100, description="Conviction score (0-100)")
    suggested_allocation_gbp: float = Field(
        ge=0.0, description="Suggested allocation in GBP"
    )
    quantity: float = Field(ge=0.0, description="Share quantity (up to 4 decimals)")
    holding_period_months: int = Field(ge=1, description="Expected holding period")
    thesis: str = Field(
        max_length=500, description="Investment thesis (max 500 chars)"
    )
    risks: list[str] = Field(
        min_length=1, max_length=5, description="Identified risks (1-5 items)"
    )
    sub_scores: dict[str, Optional[int]] = Field(
        default_factory=dict, description="Analysis sub-scores"
    )
    status: RecommendationStatus = Field(
        default=RecommendationStatus.PENDING, description="Current status"
    )
    created_at: datetime = Field(
        default_factory=_utcnow, description="Creation timestamp"
    )
    decision_at: Optional[datetime] = Field(
        default=None, description="When approved/rejected"
    )
    entry_price: Optional[float] = Field(
        default=None, description="Price at time of approval"
    )
    idempotency_key: Optional[str] = Field(
        default=None, description="Unique key for order deduplication"
    )
    order_status: OrderStatus = Field(
        default=OrderStatus.NOT_SUBMITTED, description="Order submission status"
    )
    risk_violations: list[dict] = Field(
        default_factory=list, description="Risk rule violations"
    )
    ai_generated: bool = Field(
        default=True, description="Whether thesis was AI-generated"
    )
    expires_at: Optional[int] = Field(
        default=None, description="TTL: 60 minutes after creation (epoch seconds)"
    )
