"""Market data models for price history and fundamentals."""

from datetime import date, datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OHLCVBar(BaseModel):
    """Single day OHLCV price bar."""

    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int


class PriceHistory(BaseModel):
    """Daily OHLCV price history for a ticker."""

    ticker: str = Field(description="Standard ticker symbol (e.g. 'AAPL', 'VWRL.L')")
    bars: list[OHLCVBar] = Field(default_factory=list, description="Daily OHLCV bars")
    start_date: date = Field(description="Earliest date in the history")
    end_date: date = Field(description="Latest date in the history")
    fetched_at: datetime = Field(
        default_factory=_utcnow, description="Timestamp when data was fetched"
    )


class Fundamentals(BaseModel):
    """Fundamental data for a ticker."""

    ticker: str = Field(description="Standard ticker symbol")
    pe_ratio: Optional[float] = Field(
        default=None, description="Price-to-earnings ratio"
    )
    ps_ratio: Optional[float] = Field(
        default=None, description="Price-to-sales ratio"
    )
    dividend_yield: Optional[float] = Field(
        default=None, description="Dividend yield as a decimal (e.g. 0.03 for 3%)"
    )
    market_cap: Optional[float] = Field(
        default=None, description="Market capitalisation in native currency"
    )
    market_cap_currency: Optional[str] = Field(
        default=None, description="Currency of market cap (USD or GBP)"
    )
    revenue_growth_3y: Optional[float] = Field(
        default=None, description="Revenue growth rate over trailing 3 years"
    )
    net_profit_margin: Optional[float] = Field(
        default=None, description="Net profit margin as a decimal"
    )
    return_on_equity: Optional[float] = Field(
        default=None, description="Return on equity as a decimal"
    )
    pe_5y_avg: Optional[float] = Field(
        default=None, description="5-year average P/E ratio"
    )
    ps_5y_avg: Optional[float] = Field(
        default=None, description="5-year average P/S ratio"
    )
    sector: Optional[str] = Field(default=None, description="Sector classification")
    fetched_at: datetime = Field(
        default_factory=_utcnow, description="Timestamp when data was fetched"
    )
