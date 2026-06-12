# Design Document: Market Scanner

## Overview

The Market Scanner extends the AI Stock Trading Agent with automatic discovery of investment opportunities beyond the manually-curated watchlist. It proactively screens FTSE 100, S&P 500 constituents, and popular UK/US ETFs against configurable criteria, then feeds qualifying tickers into the existing AnalysisEngine pipeline for full evaluation.

### Key Design Decisions

1. **Integrated into existing Lambda** — The scanner runs as part of the scheduled analysis Lambda rather than a separate function. This avoids cold-start overhead and shares the existing secrets/config loading. The scanner's screening phase runs first (target: ≤5 minutes), followed by full analysis of the watchlist tickers (remaining ≤10 minutes).

2. **yfinance-only for screening** — Screening uses exclusively yfinance for price, volume, and market cap data. This preserves the limited Alpha Vantage quota (25/day) for the full analysis phase where fundamentals fallback is needed.

3. **Cursor-based resumption** — With potentially 600+ instruments in the universe (FTSE 100 + S&P 500 + ETFs), a single scan may not complete within the request limit (default 300). A DynamoDB-persisted cursor allows resumption across scan cycles.

4. **Watchlist size cap** — Maximum watchlist size (default 20) ensures full analysis of all watchlist tickers fits within the 15-minute Lambda timeout. At ~45 seconds per ticker for full analysis, 20 tickers uses ~10 minutes.

5. **Conservative auto-removal** — Requiring 5 consecutive below-threshold scores before removal prevents premature removal during temporary market dips. Combined with pinning, this gives users full control.

6. **Reuse existing DynamoDB Configuration table** — Scanner config is stored as additional key-value pairs in the existing Configuration table rather than creating a new table, keeping the architecture simple.

## Architecture

### Scanner Integration Architecture

```mermaid
graph TB
    subgraph "Scheduling"
        EB[EventBridge<br/>Weekdays 08:00, 12:00, 15:00 UTC]
    end

    subgraph "Scanner Phase (≤5 min)"
        MS[MarketScanner]
        UB[UniverseBuilder]
        SF[ScreeningFilter]
        WM[WatchlistManager]
    end

    subgraph "Analysis Phase (≤10 min)"
        SA[ScheduledAnalysis<br/>Existing Handler]
        AE[AnalysisEngine]
        RE[RiskEngine]
        RG[RecommendationGenerator]
    end

    subgraph "Data Sources"
        T212[Trading 212<br/>/equity/metadata/instruments]
        YF[yfinance<br/>Price/Volume/MarketCap]
    end

    subgraph "Data Layer"
        DDB_CONFIG[DynamoDB<br/>Configuration]
        DDB_HISTORY[DynamoDB<br/>DiscoveryHistory]
        DDB_RECS[DynamoDB<br/>Recommendations]
        DDB_PORT[DynamoDB<br/>Portfolio]
    end

    EB --> MS
    MS --> UB
    UB --> T212
    UB --> DDB_CONFIG
    UB --> DDB_PORT
    UB --> DDB_RECS
    UB --> SF
    SF --> YF
    SF --> WM
    WM --> DDB_CONFIG
    WM --> DDB_HISTORY
    WM --> SA
    SA --> AE
    AE --> RE
    RE --> RG
    RG --> DDB_RECS
```

### Scanner Execution Flow

```mermaid
sequenceDiagram
    participant EB as EventBridge
    participant L as Lambda
    participant MS as MarketScanner
    participant T212 as Trading 212
    participant IC as InstrumentClassifier
    participant YF as yfinance
    participant WM as WatchlistManager
    participant DDB as DynamoDB
    participant SA as ScheduledAnalysis

    EB->>L: Trigger (cron)
    L->>DDB: Load scanner config + watchlist + blocked/pinned lists
    L->>MS: Start scan cycle

    MS->>DDB: Load cursor (resume position)
    MS->>T212: GET /equity/metadata/instruments
    T212-->>MS: Full instrument list

    MS->>IC: Filter to allowed instruments (FTSE 100 + S&P 500 + ETFs)
    IC-->>MS: Filtered universe

    MS->>DDB: Get portfolio positions + pending recommendations
    MS->>MS: Exclude held, pending, blocked tickers

    loop For each instrument (from cursor, up to request limit)
        MS->>YF: Fetch price/volume/market cap (200ms pacing)
        YF-->>MS: Screening data
        MS->>MS: Apply screening filters
    end

    MS->>DDB: Save cursor position

    loop For each screening pass with score >= auto_add_threshold
        MS->>WM: Add to watchlist (if not full)
        WM->>DDB: Update watchlist + create history record
    end

    MS->>WM: Evaluate auto-removals (consecutive low scores)
    WM->>DDB: Remove tickers + create history records
    MS->>DDB: Persist scan summary

    L->>SA: Continue with full analysis (existing flow)
    SA->>SA: Analyse all watchlist tickers
```

### Watchlist Management State Machine

```mermaid
stateDiagram-v2
    [*] --> Discovered: Passes screening + score >= threshold
    Discovered --> OnWatchlist: Watchlist has capacity
    Discovered --> Rejected: Watchlist full
    Discovered --> Rejected: Blocked by user

    OnWatchlist --> Pinned: User pins
    OnWatchlist --> UnderReview: Score < remove threshold
    OnWatchlist --> Removed: User manual remove
    OnWatchlist --> Removed: Consecutive low scores met

    Pinned --> OnWatchlist: User unpins
    Pinned --> Removed: User manual remove

    UnderReview --> OnWatchlist: Score recovers
    UnderReview --> Removed: Count reaches threshold

    Removed --> [*]
    Rejected --> [*]
```

## Components and Interfaces

### New Components

| Component | Responsibility | Technology |
|-----------|---------------|------------|
| **MarketScanner** | Orchestrates the scan cycle: builds universe, applies filters, manages watchlist. Entry point for scanner feature. | Python |
| **UniverseBuilder** | Fetches Trading 212 instrument list, filters to target indices/ETFs, excludes prohibited/held/pending/blocked instruments. | Python, requests |
| **ScreeningFilter** | Applies configurable screening criteria (market cap, volume, price movement, sector) using yfinance data. | Python, yfinance |
| **WatchlistManager** | Manages watchlist state: auto-add, auto-remove, pin/unpin, block/unblock. Enforces size limits. Creates history records. | Python |
| **ScannerConfigLoader** | Loads and validates scanner configuration from DynamoDB. Applies defaults for missing/invalid values. | Python |
| **DiscoveryHistoryService** | Persists and queries discovery history records. Handles TTL calculation and pagination. | Python, boto3 |

### Component Interfaces

```python
# MarketScanner Interface
class MarketScanner:
    """Orchestrates the market scanning cycle."""

    def __init__(
        self,
        universe_builder: UniverseBuilder,
        screening_filter: ScreeningFilter,
        watchlist_manager: WatchlistManager,
        config_loader: ScannerConfigLoader,
        history_service: DiscoveryHistoryService,
    ):
        ...

    def run_scan(self, user_id: str) -> ScanSummary:
        """Execute a full scan cycle.

        1. Load config and cursor
        2. Build filtered universe
        3. Screen instruments (up to request limit)
        4. Auto-add passing instruments to watchlist
        5. Evaluate auto-removals
        6. Persist scan summary and cursor

        Returns:
            ScanSummary with counts and status.
        """
        ...


# UniverseBuilder Interface
class UniverseBuilder:
    """Builds the filtered market universe for scanning."""

    def __init__(
        self,
        instrument_classifier: InstrumentClassifier,
        broker_client: BrokerClient,
    ):
        ...

    def build_universe(
        self,
        portfolio_tickers: set[str],
        pending_tickers: set[str],
        blocked_tickers: set[str],
    ) -> list[str]:
        """Fetch and filter the market universe.

        Retrieves all instruments from Trading 212, filters to
        FTSE 100 + S&P 500 + popular ETFs, then excludes prohibited,
        held, pending, and blocked tickers.

        Args:
            portfolio_tickers: Tickers currently held.
            pending_tickers: Tickers with pending recommendations.
            blocked_tickers: User-blocked tickers.

        Returns:
            List of ticker symbols eligible for screening.

        Raises:
            UniverseFetchError: If Trading 212 API is unavailable.
        """
        ...


# ScreeningFilter Interface
class ScreeningFilter:
    """Applies fast screening criteria to candidate instruments."""

    def __init__(self, config: ScannerConfig):
        ...

    def screen(
        self,
        tickers: list[str],
        cursor: int,
        max_requests: int,
    ) -> ScreeningResult:
        """Screen tickers starting from cursor position.

        Fetches price/volume/market cap from yfinance with 200ms pacing.
        Applies all configured filters. Stops at max_requests limit.

        Args:
            tickers: Full list of candidate tickers.
            cursor: Index to resume from.
            max_requests: Maximum yfinance requests this cycle.

        Returns:
            ScreeningResult with passing tickers, new cursor, and stats.
        """
        ...

    def apply_filters(
        self,
        ticker: str,
        market_cap: float,
        market_cap_currency: str,
        avg_volume: float,
        price_change_pct: float,
        sector: Optional[str],
    ) -> bool:
        """Apply all screening filters to a single instrument.

        Returns True if the instrument passes all active filters.
        """
        ...


# WatchlistManager Interface
class WatchlistManager:
    """Manages watchlist state and automatic add/remove logic."""

    def __init__(
        self,
        config: ScannerConfig,
        history_service: DiscoveryHistoryService,
    ):
        ...

    def auto_add(
        self,
        ticker: str,
        conviction_score: int,
        screening_criteria_met: list[str],
        watchlist: list[WatchlistEntry],
    ) -> bool:
        """Attempt to auto-add a ticker to the watchlist.

        Checks watchlist capacity and blocked status.
        Creates history record on success.

        Returns True if added, False if rejected (full or blocked).
        """
        ...

    def evaluate_removals(
        self,
        watchlist: list[WatchlistEntry],
        score_history: dict[str, list[int]],
    ) -> list[str]:
        """Evaluate which tickers should be auto-removed.

        Checks consecutive low-score count against threshold.
        Respects pinned status.

        Returns list of tickers removed.
        """
        ...

    def pin_ticker(self, ticker: str) -> None:
        """Mark a ticker as pinned (prevent auto-removal)."""
        ...

    def unpin_ticker(self, ticker: str) -> None:
        """Remove pinned status from a ticker."""
        ...

    def block_ticker(self, ticker: str) -> None:
        """Block a ticker from being auto-added."""
        ...

    def unblock_ticker(self, ticker: str) -> None:
        """Remove blocked status from a ticker."""
        ...

    def manual_add(self, ticker: str, watchlist: list[WatchlistEntry]) -> bool:
        """Manually add a ticker, bypassing screening criteria.

        Requires: ticker is an allowed security, watchlist not full.
        """
        ...

    def manual_remove(self, ticker: str) -> None:
        """Manually remove a ticker immediately."""
        ...


# ScannerConfigLoader Interface
class ScannerConfigLoader:
    """Loads and validates scanner configuration."""

    def load(self, user_id: str) -> ScannerConfig:
        """Load scanner config from DynamoDB Configuration table.

        Uses defaults for missing or invalid parameters.
        Logs errors for invalid values.

        Returns:
            Validated ScannerConfig instance.
        """
        ...

    def update(self, user_id: str, updates: dict) -> ScannerConfig:
        """Validate and persist config updates.

        Args:
            user_id: Owner user ID.
            updates: Dict of param_name -> new_value.

        Returns:
            Updated ScannerConfig.

        Raises:
            ValidationError: If any value is outside valid range.
        """
        ...


# DiscoveryHistoryService Interface
class DiscoveryHistoryService:
    """Manages discovery history records."""

    def record_addition(
        self,
        ticker: str,
        conviction_score: int,
        criteria_met: list[str],
        user_id: str,
    ) -> None:
        """Record a watchlist addition event."""
        ...

    def record_removal(
        self,
        ticker: str,
        conviction_score: int,
        consecutive_count: int,
        reason: str,
        user_id: str,
    ) -> None:
        """Record a watchlist removal event."""
        ...

    def record_scan_summary(self, summary: ScanSummary, user_id: str) -> None:
        """Persist scan cycle summary."""
        ...

    def query_history(
        self,
        user_id: str,
        limit: int = 20,
        next_token: Optional[str] = None,
    ) -> PaginatedHistory:
        """Query history in reverse chronological order with pagination."""
        ...
```

## Data Models

### New Data Structures

```python
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class WatchlistSource(str, Enum):
    """How a ticker was added to the watchlist."""
    MANUAL = "manual"
    SCANNER = "scanner"


class HistoryAction(str, Enum):
    """Action taken on a watchlist entry."""
    ADDED = "added"
    REMOVED = "removed"


class RemovalReason(str, Enum):
    """Reason for watchlist removal."""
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
    expires_at: int  # TTL epoch seconds (90+ days)


class PaginatedHistory(BaseModel):
    """Paginated discovery history response."""
    records: list[DiscoveryRecord]
    next_token: Optional[str] = None
```

### DynamoDB Table Design

#### Table: DiscoveryHistory (New)

| Attribute | Type | Key | Description |
|-----------|------|-----|-------------|
| user_id | String | PK | Owner user ID |
| record_id | String (ULID) | SK | Unique record identifier (sortable by time) |
| ticker | String | — | Ticker symbol |
| action | String | — | "added" or "removed" |
| timestamp | String (ISO 8601) | — | When the action occurred |
| conviction_score | Number | — | Score at time of action |
| criteria_met | List[String] | — | Screening criteria satisfied (for additions) |
| consecutive_count | Number | — | Consecutive low-score count (for removals) |
| reason | String | — | "auto-removal", "user-initiated", "scanner-add", "manual-add" |
| scan_id | String | — | ID of the scan cycle that triggered this |
| expires_at | Number (TTL) | — | 90 days after creation (epoch seconds) |

**TTL attribute**: `expires_at` — DynamoDB auto-deletes expired records.

#### Table: ScanSummaries (New)

| Attribute | Type | Key | Description |
|-----------|------|-----|-------------|
| user_id | String | PK | Owner user ID |
| scan_id | String (ULID) | SK | Unique scan identifier (sortable) |
| timestamp | String (ISO 8601) | — | Scan completion time |
| universe_size | Number | — | Total instruments in universe |
| screened_count | Number | — | Instruments screened this cycle |
| passing_count | Number | — | Instruments passing all filters |
| tickers_added | Number | — | Tickers added to watchlist |
| tickers_removed | Number | — | Tickers removed from watchlist |
| cursor_position | Number | — | Resume position for next cycle |
| completed_full_universe | Boolean | — | Whether full universe was covered |
| errors | List[Map] | — | Errors during scan |
| expires_at | Number (TTL) | — | 90 days after creation |

#### Existing Table: Configuration (Additional Keys)

The following keys are added to the existing Configuration table (PK: user_id, SK: config_key):

| config_key | config_value format | Description |
|-----------|-------------------|-------------|
| `scanner_market_cap_min_usd` | Number string | Min market cap USD |
| `scanner_market_cap_min_gbp` | Number string | Min market cap GBP |
| `scanner_volume_min` | Number string | Min avg daily volume |
| `scanner_price_drop_pct` | Number string | Price decline threshold % |
| `scanner_price_gain_pct` | Number string | Price gain threshold % |
| `scanner_price_period_days` | Number string | Lookback period for price movement |
| `scanner_auto_add_threshold` | Number string | Min conviction to auto-add |
| `scanner_auto_remove_threshold` | Number string | Max conviction before removal count |
| `scanner_consecutive_removal_count` | Number string | Consecutive runs before removal |
| `scanner_max_watchlist_size` | Number string | Max tickers on watchlist |
| `scanner_sector_filter_enabled` | Boolean string | Whether sector filter is active |
| `scanner_sectors` | JSON array string | Allowed sectors when filter enabled |
| `scanner_max_requests_per_cycle` | Number string | Max yfinance calls per scan |
| `scanner_cursor` | Number string | Resume position in universe |
| `scanner_blocked_tickers` | JSON array string | User-blocked tickers |
| `scanner_pinned_tickers` | JSON array string | User-pinned tickers |

#### Existing Table: Recommendations (Additional Field)

| Attribute | Type | Description |
|-----------|------|-------------|
| source | String | "manual" or "scanner" — indicates origin of recommendation |

### API Endpoint Specifications

#### GET /scanner/watchlist

Returns the current watchlist with scanner metadata.

**Response 200:**
```json
{
  "watchlist": [
    {
      "ticker": "AAPL",
      "source": "scanner",
      "added_at": "2024-01-15T08:05:00Z",
      "latest_conviction_score": 72,
      "is_pinned": false,
      "consecutive_low_count": 0
    },
    {
      "ticker": "VWRL.L",
      "source": "manual",
      "added_at": "2024-01-10T12:00:00Z",
      "latest_conviction_score": 65,
      "is_pinned": true,
      "consecutive_low_count": 0
    }
  ],
  "total_count": 12,
  "max_size": 20
}
```

#### GET /scanner/history

Returns discovery history with pagination.

**Query Parameters:** `limit` (default: 20, max: 100), `next_token` (pagination cursor)

**Response 200:**
```json
{
  "records": [
    {
      "record_id": "01HX...",
      "ticker": "MSFT",
      "action": "added",
      "timestamp": "2024-01-15T08:05:00Z",
      "conviction_score": 75,
      "criteria_met": ["market_cap", "volume", "price_movement"],
      "reason": "scanner-add"
    },
    {
      "record_id": "01HW...",
      "ticker": "TSLA",
      "action": "removed",
      "timestamp": "2024-01-14T15:02:00Z",
      "conviction_score": 35,
      "consecutive_count": 5,
      "reason": "auto-removal"
    }
  ],
  "next_token": "eyJ..."
}
```

#### GET /scanner/config

Returns current scanner configuration.

**Response 200:**
```json
{
  "market_cap_min_usd": 10000000000,
  "market_cap_min_gbp": 10000000000,
  "volume_min": 500000,
  "price_drop_pct": 5.0,
  "price_gain_pct": 8.0,
  "price_period_days": 10,
  "auto_add_threshold": 50,
  "auto_remove_threshold": 40,
  "consecutive_removal_count": 5,
  "max_watchlist_size": 20,
  "sector_filter_enabled": false,
  "sectors": [],
  "max_requests_per_cycle": 300
}
```

#### PUT /scanner/config

Updates scanner configuration. Accepts partial updates.

**Request Body:**
```json
{
  "auto_add_threshold": 55,
  "max_watchlist_size": 25,
  "sector_filter_enabled": true,
  "sectors": ["Technology", "Healthcare"]
}
```

**Response 200:**
```json
{
  "message": "Configuration updated",
  "config": {
    "market_cap_min_usd": 10000000000,
    "auto_add_threshold": 55,
    "max_watchlist_size": 25,
    "sector_filter_enabled": true,
    "sectors": ["Technology", "Healthcare"]
  }
}
```

**Response 400 (Validation Error):**
```json
{
  "error": "VALIDATION_ERROR",
  "message": "Invalid configuration values",
  "details": [
    {"field": "max_watchlist_size", "message": "Must be between 1 and 50", "value": 100}
  ]
}
```

#### POST /scanner/watchlist/{ticker}/pin

Pins a ticker to prevent auto-removal.

**Response 200:**
```json
{
  "ticker": "AAPL",
  "is_pinned": true,
  "message": "Ticker pinned successfully"
}
```

**Response 404:**
```json
{
  "error": "NOT_FOUND",
  "message": "Ticker 'XYZ' is not on the watchlist"
}
```

#### DELETE /scanner/watchlist/{ticker}/pin

Unpins a ticker.

**Response 200:**
```json
{
  "ticker": "AAPL",
  "is_pinned": false,
  "message": "Ticker unpinned successfully"
}
```

#### POST /scanner/blocked/{ticker}

Blocks a ticker from being auto-added.

**Response 200:**
```json
{
  "ticker": "TSLA",
  "is_blocked": true,
  "message": "Ticker blocked successfully"
}
```

#### DELETE /scanner/blocked/{ticker}

Unblocks a ticker.

**Response 200:**
```json
{
  "ticker": "TSLA",
  "is_blocked": false,
  "message": "Ticker unblocked successfully"
}
```

#### POST /scanner/watchlist/{ticker}

Manually adds a ticker to the watchlist (bypasses screening).

**Response 200:**
```json
{
  "ticker": "NVDA",
  "source": "manual",
  "added_at": "2024-01-15T10:30:00Z",
  "message": "Ticker added to watchlist"
}
```

**Response 409 (Watchlist Full):**
```json
{
  "error": "WATCHLIST_FULL",
  "message": "Watchlist has reached maximum size (20). Remove a ticker first."
}
```

**Response 400 (Prohibited Instrument):**
```json
{
  "error": "PROHIBITED_INSTRUMENT",
  "message": "Ticker 'BTCUSD' is a prohibited instrument: cryptocurrency"
}
```

#### DELETE /scanner/watchlist/{ticker}

Manually removes a ticker from the watchlist.

**Response 200:**
```json
{
  "ticker": "NVDA",
  "message": "Ticker removed from watchlist",
  "history_record_id": "01HX..."
}
```

## Error Handling

### Scanner-Specific Error Handling

| Error Category | Handling | User Impact |
|----------------|----------|-------------|
| **Trading 212 instruments API unavailable** | Use cached universe from last successful fetch (stored in InstrumentCache table). Log warning. If no cache exists, skip scan cycle. | Scan uses slightly stale universe or is skipped |
| **yfinance rate limit (HTTP 429)** | Wait 30 seconds, retry up to 2 times. After 2 failures, skip that ticker and continue with next. Log warning. | Individual ticker skipped, scan continues |
| **yfinance connection error** | Same retry policy as rate limit. | Individual ticker skipped |
| **yfinance incomplete data** | Exclude instrument from current scan cycle. Log warning with ticker and missing field. | Ticker may be picked up in future cycle |
| **Request limit reached mid-scan** | Save cursor position to DynamoDB. Remaining instruments processed in next cycle. | Transparent to user — scan resumes automatically |
| **Watchlist at capacity during auto-add** | Log notice indicating capacity reached. Do not add ticker. | User sees scanner found opportunities but watchlist full |
| **Invalid config parameter** | Use default value. Log error identifying parameter and valid range. | Scanner continues with safe defaults |
| **Scanner exceeds 5-minute budget** | Stop screening at current position, save cursor, proceed to analysis phase. | Partial scan; completes over multiple cycles |
| **DynamoDB transient error** | Exponential backoff, retry up to 3 times (same as existing pattern). | Brief delay, transparent to user |
| **InstrumentClassifier error for a ticker** | Skip ticker, log warning. | Individual ticker excluded from universe |

### Retry Configuration (Scanner-Specific)

```python
SCANNER_RETRY_CONFIG = {
    "yfinance_retry_wait_seconds": 30,
    "yfinance_max_retries": 2,
    "request_pacing_ms": 200,
    "dynamodb_max_retries": 3,
    "dynamodb_base_delay_ms": 100,
    "dynamodb_backoff_multiplier": 2,
    "scan_timeout_minutes": 5,
}
```

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Universe Exclusion Completeness

*For any* market universe construction given a set of prohibited instruments, portfolio tickers, pending recommendation tickers, and blocked tickers, the resulting universe SHALL NOT contain any ticker that belongs to any of those exclusion sets.

**Validates: Requirements 1.2, 1.3, 1.4, 1.5**

### Property 2: Screening Filter Conjunction

*For any* instrument that appears in the screening results, it SHALL satisfy ALL active screening criteria simultaneously: market cap at or above threshold, average daily volume at or above minimum, price movement within configured ranges, and (if sector filtering is enabled) belonging to an allowed sector.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.6**

### Property 3: Watchlist Size Invariant

*For any* sequence of auto-add, auto-remove, manual-add, and manual-remove operations, the watchlist size SHALL never exceed the configured Maximum_Watchlist_Size at any point during or after processing.

**Validates: Requirements 3.2, 3.7**

### Property 4: Auto-Add Threshold Gate

*For any* instrument that passes all screening criteria, if its Conviction_Score from the AnalysisEngine is below the configured Auto_Add_Threshold, it SHALL NOT be automatically added to the watchlist.

**Validates: Requirements 3.1**

### Property 5: Pinned Ticker Immunity

*For any* ticker marked as pinned, regardless of its Conviction_Score history (even if it scores below Auto_Remove_Threshold for any number of consecutive runs), the auto-removal process SHALL NOT remove it from the watchlist.

**Validates: Requirements 3.4, 5.1**

### Property 6: Auto-Removal Consecutive Count

*For any* non-pinned ticker on the watchlist, it SHALL be removed if and only if it has scored below the Auto_Remove_Threshold for exactly the configured Consecutive_Removal_Count consecutive analysis runs. Fewer consecutive low scores SHALL NOT trigger removal.

**Validates: Requirements 3.3**

### Property 7: Discovery History Record Completeness

*For any* watchlist mutation (addition or removal), a Discovery_History record SHALL be created containing: ticker symbol, action type, timestamp, and conviction_score. For additions, the record SHALL additionally contain the screening criteria satisfied. For removals, the record SHALL additionally contain the consecutive low-score count and the reason.

**Validates: Requirements 3.6, 4.2, 4.3**

### Property 8: History TTL Minimum Duration

*For any* Discovery_History record created, its TTL expiration timestamp SHALL be at least 90 days after the record's creation timestamp.

**Validates: Requirements 4.4**

### Property 9: History Ordering

*For any* paginated query of Discovery_History records, the records in each page SHALL be in strictly descending order by timestamp, and the last record of page N SHALL have a timestamp greater than or equal to the first record of page N+1.

**Validates: Requirements 4.5**

### Property 10: Configuration Defaults and Validation

*For any* scanner configuration parameter that is missing from the Configuration table or has a value outside its valid range, the system SHALL use the documented default value. Specifically: for any max_watchlist_size outside [1, 50] the default 20 SHALL be used, for any auto_add_threshold outside [1, 100] the default 50 SHALL be used, for any auto_remove_threshold outside [1, 100] the default 40 SHALL be used, for any consecutive_removal_count outside [1, 20] the default 5 SHALL be used, for any volume_min less than 1 the default 500000 SHALL be used, and for any price_period_days outside [1, 90] the default 10 SHALL be used.

**Validates: Requirements 6.2, 6.3, 6.5**

### Property 11: Scanner-to-Analysis Pass-Through

*For any* set of tickers discovered by the scanner that pass screening, only those tickers that are successfully added to the watchlist (not rejected due to capacity or blocking) SHALL be passed to the AnalysisEngine for full evaluation.

**Validates: Requirements 7.2**

### Property 12: Scanner Source Attribution

*For any* recommendation generated from a ticker that was added to the watchlist by the Market_Scanner, the recommendation's source field SHALL be set to "scanner".

**Validates: Requirements 7.4**

### Property 13: Config API Validation

*For any* PUT /scanner/config request containing parameter values outside their valid ranges, the API SHALL reject the entire request with a 400 status and SHALL NOT persist any of the invalid values to the Configuration table.

**Validates: Requirements 9.4, 6.5**

### Property 14: Request Limit with Cursor Resumption

*For any* scan cycle where the market universe contains more instruments than the configured max_requests_per_cycle, the scanner SHALL process exactly max_requests_per_cycle instruments, persist a cursor pointing to the next unprocessed instrument, and the subsequent scan cycle SHALL resume from that cursor position.

**Validates: Requirements 10.4, 10.5**

### Property 15: Manual Add Bypasses Screening

*For any* ticker that is a valid allowed security (passes InstrumentClassifier) and the watchlist is not at maximum capacity, a manual add SHALL succeed regardless of whether the ticker would pass the screening criteria (market cap, volume, price movement, sector).

**Validates: Requirements 5.5**

### Property 16: Blocked Ticker Exclusion from Addition

*For any* ticker marked as blocked, regardless of its Conviction_Score or screening results, it SHALL NOT be added to the watchlist through any automatic process.

**Validates: Requirements 3.5, 5.3**

## Testing Strategy

### Property-Based Testing (Hypothesis)

The project already uses Python's `hypothesis` library for property-based testing. Each correctness property above will be implemented as a hypothesis test with minimum 100 iterations.

**Test Configuration:**
```python
from hypothesis import settings, given, strategies as st

@settings(max_examples=100)
```

**Tag Format:** Each test will include a docstring comment:
```python
"""Feature: market-scanner, Property {N}: {property_text}"""
```

**Key Generators Needed:**
- `st_instrument_list()` — generates lists of instruments with various index memberships, market caps, volumes
- `st_scanner_config()` — generates valid ScannerConfig instances
- `st_watchlist()` — generates watchlist states with various sizes, sources, pin states
- `st_score_history()` — generates consecutive score histories for tickers
- `st_discovery_records()` — generates history records with timestamps

### Unit Tests (pytest)

Unit tests complement property tests for specific examples, edge cases, and integration points:

- **Universe building**: Specific FTSE 100/S&P 500 ticker identification
- **Screening edge cases**: Instruments with exactly-threshold values, missing fields, NaN values
- **Watchlist operations**: Pin/unpin/block/unblock state transitions
- **API handlers**: Request/response format, authentication, error codes
- **Config loading**: Specific DynamoDB response formats, partial configs
- **Rate limiting**: Timing verification for 200ms pacing
- **Retry logic**: Specific HTTP 429 and connection error scenarios

### Integration Tests

- **End-to-end scan cycle**: Mock yfinance and Trading 212, verify full pipeline
- **DynamoDB operations**: Verify correct table interactions using moto
- **API Gateway integration**: Test endpoint routing and JWT validation
- **EventBridge trigger**: Verify Lambda is invoked on schedule
