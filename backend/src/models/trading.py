"""Trading models for orders and paper trades."""

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OrderSide(str, Enum):
    """Order side."""

    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    """Trading 212 order types."""

    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"
    STOP_LIMIT = "STOP_LIMIT"


class TimeValidity(str, Enum):
    """Order time validity."""

    DAY = "DAY"
    GOOD_TILL_CANCEL = "GOOD_TILL_CANCEL"


class PaperTradeStatus(str, Enum):
    """Paper trade lifecycle status."""

    OPEN = "open"
    CLOSED = "closed"
    STALE = "stale"


class Order(BaseModel):
    """An order formatted for Trading 212 submission."""

    trading212_ticker: str = Field(description="Trading 212 instrument ticker")
    side: OrderSide = Field(description="BUY or SELL")
    quantity: float = Field(
        description="Positive for buy, negative for sell (up to 4 decimals)"
    )
    order_type: OrderType = Field(
        default=OrderType.MARKET, description="Order type"
    )
    limit_price: Optional[float] = Field(
        default=None, description="Limit price (for LIMIT/STOP_LIMIT orders)"
    )
    stop_price: Optional[float] = Field(
        default=None, description="Stop price (for STOP/STOP_LIMIT orders)"
    )
    time_validity: TimeValidity = Field(
        default=TimeValidity.GOOD_TILL_CANCEL, description="Order time validity"
    )
    currency: str = Field(default="GBP", description="Order currency")
    strategy: str = Field(default="QUANTITY", description="Order strategy")
    idempotency_key: str = Field(description="Unique idempotency key")


class OrderResult(BaseModel):
    """Result from a Trading 212 order submission."""

    order_id: Optional[str] = Field(
        default=None, description="Trading 212 order ID"
    )
    status: str = Field(description="Order result status")
    fill_price: Optional[float] = Field(
        default=None, description="Fill price if executed"
    )
    filled_quantity: Optional[float] = Field(
        default=None, description="Filled quantity"
    )
    error_message: Optional[str] = Field(
        default=None, description="Error message if failed"
    )
    submitted_at: datetime = Field(
        default_factory=_utcnow, description="Submission timestamp"
    )


class PaperTrade(BaseModel):
    """A simulated trade for performance tracking."""

    trade_id: str = Field(description="Unique trade identifier (ULID)")
    user_id: str = Field(description="Owner user ID")
    recommendation_id: str = Field(description="Linked recommendation ID")
    ticker: str = Field(description="Standard ticker symbol")
    entry_price: float = Field(ge=0.0, description="Price at entry")
    exit_price: Optional[float] = Field(
        default=None, description="Price at exit (None if open)"
    )
    quantity: float = Field(gt=0.0, description="Shares traded")
    entry_date: datetime = Field(description="Entry timestamp")
    exit_date: Optional[datetime] = Field(
        default=None, description="Exit timestamp (None if open)"
    )
    current_price: float = Field(ge=0.0, description="Latest price")
    unrealised_pnl: float = Field(
        default=0.0, description="Open P&L: (current_price - entry_price) × quantity"
    )
    realised_pnl: Optional[float] = Field(
        default=None, description="Closed P&L (None if open)"
    )
    status: PaperTradeStatus = Field(
        default=PaperTradeStatus.OPEN, description="Trade status"
    )
    last_price_update: datetime = Field(
        default_factory=_utcnow, description="Last price refresh timestamp"
    )
