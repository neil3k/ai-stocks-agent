"""Scanner data models for discovery history and watchlist management."""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class WatchlistSource(str, Enum):
    """Source of a watchlist entry."""

    SCANNER = "scanner"
    MANUAL = "manual"


class HistoryAction(str, Enum):
    """Action type for discovery history records."""

    ADDED = "added"
    REMOVED = "removed"


class RemovalReason(str, Enum):
    """Reason for removing a ticker from the watchlist."""

    AUTO_REMOVAL = "auto-removal"
    USER_INITIATED = "user-initiated"


class ScannerConfig(BaseModel):
    """Scanner configuration parameters with validation."""

    market_cap_min_usd: float = Field(default=10_000_000_000, ge=0)
    market_cap_min_gbp: float = Field(default=10_000_000_000, ge=0)
    volume_min: int = Field(default=500_000, ge=1)
    price_drop_pct: float = Field(default=5.0, ge=0, le=100)
    price_gain_pct: float = Field(default=8.0, ge=0, le=100)
    price_period_days: int = Field(default=10, ge=1, le=90)
    auto_add_threshold: int = Field(default=50, ge=1, le=100)
    auto_remove_threshold: int = Field(default=40, ge=1, le=100)
    consecutive_removal_count: int = Field(default=5, ge=1, le=20)
    max_watchlist_size: int = Field(default=20, ge=1, le=50)
    sector_filter_enabled: bool = Field(default=False)
    sectors: list[str] = Field(default_factory=list)
    max_requests_per_cycle: int = Field(default=300, ge=1)
    request_pacing_ms: int = Field(default=200, ge=0)


class WatchlistEntry(BaseModel):
    """A ticker on the watchlist with metadata."""

    ticker: str
    source: WatchlistSource
    added_at: datetime
    latest_conviction_score: Optional[int] = None
    is_pinned: bool = False
    consecutive_low_count: int = 0


class ScreeningResult(BaseModel):
    """Result of a screening pass."""

    passing_tickers: list[str]
    screened_count: int
    excluded_count: int
    new_cursor: int
    completed: bool  # True if entire universe was screened


class ScanSummary(BaseModel):
    """Summary of a scan cycle."""

    scan_id: str
    user_id: str
    timestamp: datetime
    universe_size: int
    screened_count: int
    passing_count: int
    tickers_added: int
    tickers_removed: int
    cursor_position: int
    completed_full_universe: bool
    errors: list[dict] = Field(default_factory=list)


class DiscoveryRecord(BaseModel):
    """A single discovery history entry."""

    record_id: str
    user_id: str
    ticker: str
    action: HistoryAction
    timestamp: datetime
    conviction_score: Optional[int] = None
    criteria_met: list[str] = Field(default_factory=list)
    consecutive_count: Optional[int] = None
    reason: Optional[str] = None
    ai_rationale: Optional[str] = None
    expires_at: int  # TTL epoch seconds (90+ days)


class PaginatedHistory(BaseModel):
    """Paginated discovery history response."""

    records: list[DiscoveryRecord]
    next_token: Optional[str] = None
