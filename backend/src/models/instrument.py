"""Instrument classification models."""

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class SecurityCategory(str, Enum):
    """Allowed security categories for investment."""

    BROAD_MARKET_ETF = "BROAD_MARKET_ETF"
    LARGE_CAP_US = "LARGE_CAP_US"
    LARGE_CAP_UK = "LARGE_CAP_UK"
    HIGH_QUALITY_GROWTH = "HIGH_QUALITY_GROWTH"
    DIVIDEND = "DIVIDEND"
    CASH = "CASH"


class ProhibitedType(str, Enum):
    """Types of prohibited instruments."""

    MARGIN = "MARGIN"
    LEVERAGE = "LEVERAGE"
    OPTIONS = "OPTIONS"
    CFD = "CFD"
    FUTURES = "FUTURES"
    SHORT_SELLING = "SHORT_SELLING"
    CRYPTOCURRENCY = "CRYPTOCURRENCY"
    PENNY_STOCK = "PENNY_STOCK"
    ILLIQUID = "ILLIQUID"
    LEVERAGED_ETF = "LEVERAGED_ETF"


class ClassificationResult(BaseModel):
    """Result of classifying a security."""

    ticker: str = Field(description="The ticker symbol that was classified")
    is_allowed: bool = Field(description="Whether the security is allowed for trading")
    category: Optional[SecurityCategory] = Field(
        default=None, description="The allowed category if classified"
    )
    prohibited_type: Optional[ProhibitedType] = Field(
        default=None, description="The prohibited type if rejected"
    )
    reason: str = Field(
        description="Human-readable explanation of the classification"
    )


class InstrumentInfo(BaseModel):
    """Information about an instrument used for classification."""

    ticker: str = Field(description="Standard ticker symbol")
    name: Optional[str] = Field(default=None, description="Instrument name")
    instrument_type: Optional[str] = Field(
        default=None, description="Instrument type (ETF, stock, etc.)"
    )
    market_cap: Optional[float] = Field(
        default=None, description="Market capitalisation in native currency"
    )
    market_cap_currency: Optional[str] = Field(
        default=None, description="Currency of market cap (USD or GBP)"
    )
    exchange: Optional[str] = Field(
        default=None, description="Exchange (e.g. 'LSE', 'NYSE', 'NASDAQ')"
    )
    sector: Optional[str] = Field(default=None, description="Sector classification")
    dividend_yield: Optional[float] = Field(
        default=None, description="Dividend yield as a decimal"
    )
    revenue_growth_3y: Optional[float] = Field(
        default=None, description="3-year revenue growth rate"
    )
    return_on_equity: Optional[float] = Field(
        default=None, description="Return on equity"
    )
    is_leveraged: bool = Field(
        default=False, description="Whether the instrument uses leverage"
    )
    underlying_assets: list[str] = Field(
        default_factory=list,
        description="Underlying asset types or tracking indices",
    )
    description: Optional[str] = Field(
        default=None, description="Instrument description for keyword detection"
    )
