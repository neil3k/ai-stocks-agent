# Design Document: Scanner AI Rationale

## Overview

The Scanner AI Rationale feature enriches each watchlist addition with a brief AI-generated explanation of why the Market Scanner flagged a ticker. When a ticker passes all screening criteria during a scan cycle, a new `RationaleGenerator` component invokes Amazon Bedrock (Claude) to produce a 2-4 sentence plain-English summary. This rationale is stored as an optional `ai_rationale` field on the existing `DiscoveryHistory` DynamoDB record and surfaced through the `GET /scanner/history` API response and the dashboard.

### Key Design Decisions

1. **Inline generation, sequential processing** — Rationale is generated synchronously during the scan cycle, one ticker at a time. This keeps latency predictable (~2-3s per ticker) and avoids concurrent Bedrock calls that could trigger throttling within the Lambda environment.

2. **Amazon Bedrock with IAM auth** — Uses `boto3` with the Lambda execution role's IAM credentials. No additional API keys to manage or rotate. The `bedrock-runtime` client calls `invoke_model` with Claude's model ID.

3. **Graceful degradation to null** — On any Bedrock failure (timeout, throttle, service error, invalid response), the rationale is set to `null` and the ticker is still added to the watchlist. Rationale is enrichment, not a gate.

4. **Budget-aware skipping** — If the scan cycle's elapsed time approaches the 5-minute budget, rationale generation is skipped for remaining tickers (stored as `null`). This ensures the scanner phase never overruns its allocation.

5. **Minimal schema change** — A single `ai_rationale: Optional[str]` field is added to the existing `DiscoveryRecord` model. No new DynamoDB tables, no new indexes. The field inherits the record's existing 90-day TTL.

6. **Reuse prompt pattern from OpenAI client** — The prompt construction follows the same structured-data-to-narrative pattern used by the existing `OpenAIClient` for thesis generation, but scoped to screening context rather than full analysis data.

## Architecture

### Integration with Market Scanner

```mermaid
sequenceDiagram
    participant MS as MarketScanner
    participant SF as ScreeningFilter
    participant RG as RationaleGenerator
    participant BR as Bedrock (Claude)
    participant DHS as DiscoveryHistoryService
    participant DDB as DynamoDB

    MS->>SF: screen(tickers, cursor, max_requests)
    SF-->>MS: ScreeningResult (passing_tickers)

    loop For each passing ticker (sequential)
        MS->>MS: Check scan budget remaining
        alt Budget remaining > threshold
            MS->>RG: generate_rationale(ticker, screening_context)
            RG->>RG: Build prompt from screening context
            RG->>BR: invoke_model(prompt)
            alt Bedrock success
                BR-->>RG: Response text
                RG->>RG: Validate (2-4 sentences, non-empty)
                RG-->>MS: rationale text
            else Bedrock failure/timeout
                BR-->>RG: Error
                RG->>RG: Log warning
                RG-->>MS: None
            end
        else Budget exhausted
            MS->>MS: Skip rationale (None)
        end
        MS->>DHS: record_addition(ticker, criteria_met, ai_rationale)
        DHS->>DDB: PutItem (DiscoveryHistory)
    end
```

### Component Placement

```
backend/src/services/
├── rationale_generator.py    ← NEW: RationaleGenerator + BedrockClient
├── market_scanner.py         ← MODIFIED: calls RationaleGenerator inline
└── discovery_history_service.py ← MODIFIED: accepts ai_rationale param

backend/src/models/
└── scanner.py                ← MODIFIED: ai_rationale field on DiscoveryRecord

backend/src/handlers/
└── api_scanner_history.py    ← MODIFIED: includes ai_rationale in response
```

## Components and Interfaces

### New Component: RationaleGenerator

```python
"""AI rationale generation for scanner-discovered tickers."""

import json
import logging
import time
from dataclasses import dataclass
from typing import Optional

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)

# Per-request timeout for Bedrock invocations (seconds)
BEDROCK_TIMEOUT_SECONDS = 3

# Claude model ID on Amazon Bedrock
DEFAULT_MODEL_ID = "anthropic.claude-3-haiku-20240307"

# Max tokens for rationale response (short output)
MAX_TOKENS = 200


@dataclass
class ScreeningContext:
    """Data payload describing why a ticker passed screening.

    Attributes:
        ticker: The ticker symbol that passed screening.
        criteria_met: List of criteria names that the ticker satisfied.
        market_cap: Market capitalisation value (None if not a criterion).
        market_cap_currency: Currency of market_cap ("USD" or "GBP").
        avg_daily_volume: Average daily trading volume (None if not a criterion).
        price_change_pct: Price change percentage over the lookback period.
        price_period_days: Number of days for the price lookback period.
        sector: Sector name (None if sector filtering is disabled).
    """

    ticker: str
    criteria_met: list[str]
    market_cap: Optional[float] = None
    market_cap_currency: Optional[str] = None
    avg_daily_volume: Optional[float] = None
    price_change_pct: Optional[float] = None
    price_period_days: Optional[int] = None
    sector: Optional[str] = None


class BedrockClient:
    """Thin wrapper around the Bedrock runtime client.

    Uses IAM credentials from the Lambda execution role.
    No additional API keys required.

    Args:
        model_id: Bedrock model identifier (default: Claude 3 Haiku).
        timeout_seconds: Per-request read timeout.
        region_name: AWS region for Bedrock (None uses default).
    """

    def __init__(
        self,
        model_id: str = DEFAULT_MODEL_ID,
        timeout_seconds: int = BEDROCK_TIMEOUT_SECONDS,
        region_name: Optional[str] = None,
    ):
        self._model_id = model_id
        self._timeout_seconds = timeout_seconds
        config = boto3.session.Config(
            read_timeout=timeout_seconds,
            connect_timeout=2,
            retries={"max_attempts": 0},  # No retries — fail fast
        )
        kwargs = {"config": config}
        if region_name:
            kwargs["region_name"] = region_name
        self._client = boto3.client("bedrock-runtime", **kwargs)

    def invoke(self, prompt: str) -> Optional[str]:
        """Invoke Claude via Bedrock InvokeModel API.

        Args:
            prompt: The user prompt to send to Claude.

        Returns:
            Response text from Claude, or None on any failure.

        Raises:
            No exceptions — all errors are caught and logged.
        """
        body = json.dumps({
            "anthropic_version": "bedrock-2023-05-31",
            "max_tokens": MAX_TOKENS,
            "temperature": 0.3,
            "messages": [
                {"role": "user", "content": prompt}
            ],
        })

        try:
            response = self._client.invoke_model(
                modelId=self._model_id,
                contentType="application/json",
                accept="application/json",
                body=body,
            )
            response_body = json.loads(response["body"].read())
            content = response_body.get("content", [])
            if content and content[0].get("type") == "text":
                return content[0].get("text")
            return None
        except (ClientError, Exception) as e:
            logger.warning("Bedrock invocation failed: %s", str(e))
            return None


class RationaleGenerator:
    """Generates AI rationale for scanner-discovered tickers.

    Orchestrates prompt building, Bedrock invocation, and response
    validation. Returns None on any failure without raising.

    Args:
        bedrock_client: BedrockClient instance for model invocation.
    """

    def __init__(self, bedrock_client: BedrockClient):
        self._bedrock_client = bedrock_client

    def generate_rationale(self, context: ScreeningContext) -> Optional[str]:
        """Generate a screening rationale for a ticker.

        Builds a prompt from the screening context, invokes Bedrock,
        and validates the response (2-4 sentences, non-empty).

        Args:
            context: ScreeningContext with ticker and criteria data.

        Returns:
            Rationale text (2-4 sentences) or None on failure.
        """
        try:
            prompt = self._build_prompt(context)
            response = self._bedrock_client.invoke(prompt)

            if response is None:
                logger.warning(
                    "Bedrock returned no response for %s", context.ticker
                )
                return None

            rationale = self._validate_response(response, context.ticker)
            return rationale

        except Exception as e:
            logger.warning(
                "Rationale generation failed for %s: %s",
                context.ticker,
                type(e).__name__,
            )
            return None

    def _build_prompt(self, context: ScreeningContext) -> str:
        """Build the Bedrock prompt from screening context.

        The prompt includes all screening criteria that passed and
        their measured values.
        """
        prompt = (
            f"You are a stock screening assistant. A market scanner flagged "
            f"the ticker {context.ticker} because it passed the following "
            f"screening criteria.\n\n"
            f"SCREENING CRITERIA MET:\n"
        )

        for criterion in context.criteria_met:
            prompt += f"- {criterion}\n"

        prompt += "\nMEASURED VALUES:\n"

        if context.market_cap is not None:
            currency = context.market_cap_currency or "USD"
            prompt += f"- Market Capitalisation: {currency} {context.market_cap:,.0f}\n"

        if context.avg_daily_volume is not None:
            prompt += f"- Average Daily Volume: {context.avg_daily_volume:,.0f}\n"

        if context.price_change_pct is not None:
            period = context.price_period_days or 10
            prompt += (
                f"- Price Change: {context.price_change_pct:+.1f}% "
                f"over {period} days\n"
            )

        if context.sector is not None:
            prompt += f"- Sector: {context.sector}\n"

        prompt += (
            "\nINSTRUCTIONS:\n"
            "Write a brief explanation (2 to 4 sentences) of why this ticker "
            "was flagged by the screening criteria. Reference the specific "
            "measured values. Write in plain English suitable for at-a-glance "
            "reading on an investment dashboard. Do not include disclaimers "
            "or caveats.\n"
        )

        return prompt

    def _validate_response(
        self, response: str, ticker: str
    ) -> Optional[str]:
        """Validate the Bedrock response.

        Checks:
        - Not empty or whitespace-only
        - Between 2 and 4 sentences

        Returns validated text or None.
        """
        if not response or not response.strip():
            logger.warning(
                "Empty/whitespace response for %s, treating as failure",
                ticker,
            )
            return None

        text = response.strip()
        sentence_count = _count_sentences(text)

        if sentence_count < 2 or sentence_count > 4:
            logger.warning(
                "Response for %s has %d sentences (expected 2-4), "
                "treating as failure",
                ticker,
                sentence_count,
            )
            return None

        return text


def _count_sentences(text: str) -> int:
    """Count sentences in text using period/exclamation/question terminators.

    A sentence ends with '.', '!', or '?' followed by whitespace or end of string.
    Handles common abbreviations (e.g., "U.S.", "Inc.") by requiring the
    terminator to be followed by a space and uppercase letter or end of string.
    """
    import re

    # Split on sentence-ending punctuation followed by space+uppercase or end
    # This is a simplified heuristic suitable for short AI-generated text
    sentences = re.split(r'(?<=[.!?])\s+(?=[A-Z])', text.strip())
    # Filter out empty strings
    return len([s for s in sentences if s.strip()])
```

### Modified Interface: DiscoveryHistoryService

```python
# Addition to existing DiscoveryHistoryService interface

class DiscoveryHistoryService:
    """Manages discovery history records (extended with ai_rationale)."""

    def record_addition(
        self,
        ticker: str,
        conviction_score: int,
        criteria_met: list[str],
        user_id: str,
        ai_rationale: Optional[str] = None,  # NEW PARAMETER
    ) -> None:
        """Record a watchlist addition event.

        Args:
            ticker: Ticker symbol added.
            conviction_score: Score at time of addition.
            criteria_met: List of screening criteria satisfied.
            user_id: Owner user ID.
            ai_rationale: AI-generated screening rationale (None on failure).
        """
        ...

    def record_removal(
        self,
        ticker: str,
        conviction_score: int,
        consecutive_count: int,
        reason: str,
        user_id: str,
    ) -> None:
        """Record a watchlist removal event.

        Note: Removal records do NOT include ai_rationale.
        """
        ...
```

### Modified Integration: MarketScanner.run_scan

```python
# Pseudocode showing where RationaleGenerator integrates into the scan cycle

class MarketScanner:
    def __init__(
        self,
        # ... existing params ...
        rationale_generator: Optional[RationaleGenerator] = None,
        scan_budget_seconds: int = 300,  # 5 minutes
    ):
        self._rationale_generator = rationale_generator
        self._scan_budget_seconds = scan_budget_seconds

    def run_scan(self, user_id: str) -> ScanSummary:
        scan_start = time.time()

        # ... existing universe build and screening logic ...

        for ticker in screening_result.passing_tickers:
            elapsed = time.time() - scan_start
            budget_remaining = self._scan_budget_seconds - elapsed

            # Generate rationale if budget allows and generator is available
            ai_rationale: Optional[str] = None
            if (
                self._rationale_generator is not None
                and budget_remaining > BEDROCK_TIMEOUT_SECONDS + 1
            ):
                context = self._build_screening_context(ticker, screening_data)
                ai_rationale = self._rationale_generator.generate_rationale(context)
            elif self._rationale_generator is not None:
                logger.info(
                    "Skipping rationale for %s — scan budget nearly exhausted "
                    "(%.1fs remaining)",
                    ticker,
                    budget_remaining,
                )

            # Add to watchlist (proceeds regardless of rationale result)
            self._history_service.record_addition(
                ticker=ticker,
                conviction_score=conviction_score,
                criteria_met=criteria_met,
                user_id=user_id,
                ai_rationale=ai_rationale,
            )

        # ... existing auto-removal and cursor logic ...
```

## Data Models

### Extended DiscoveryRecord

```python
class DiscoveryRecord(BaseModel):
    """A single discovery history entry (extended with AI rationale)."""

    record_id: str
    user_id: str
    ticker: str
    action: HistoryAction
    timestamp: datetime
    conviction_score: Optional[int] = None
    criteria_met: list[str] = Field(default_factory=list)
    consecutive_count: Optional[int] = None
    reason: Optional[str] = None
    ai_rationale: Optional[str] = None  # NEW FIELD
    expires_at: int  # TTL epoch seconds (90+ days)
```

### DynamoDB Schema Change: DiscoveryHistory Table

| Attribute | Type | Key | Description |
|-----------|------|-----|-------------|
| ai_rationale | String (optional) | — | AI-generated screening rationale (2-4 sentences) or absent/null |

The field is stored on the same item as the rest of the DiscoveryHistory record. It inherits the existing `expires_at` TTL. For removal records, this field is omitted (not written to DynamoDB).

### API Response Change: GET /scanner/history

The existing response is extended with the `ai_rationale` field on addition records:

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
      "reason": "scanner-add",
      "ai_rationale": "MSFT was flagged due to its substantial market capitalisation of USD 3.1T exceeding the $10B threshold, combined with strong average daily volume of 22.5M shares. The stock has risen 8.3% over the past 10 days, triggering the price movement filter."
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

Note: Removal records do not include `ai_rationale`.

## Error Handling

| Error Scenario | Handling | User Impact |
|----------------|----------|-------------|
| **Bedrock throttling (429)** | Return None immediately (no retry). Log warning with ticker. | Ticker added without rationale |
| **Bedrock timeout (>3s)** | Connection aborted by boto3 config. Return None. Log warning. | Ticker added without rationale |
| **Bedrock service error (5xx)** | Return None immediately. Log warning with error type. | Ticker added without rationale |
| **Bedrock validation error (4xx)** | Return None. Log warning. Likely prompt issue — review prompt format. | Ticker added without rationale |
| **Empty/whitespace response** | Treated as failure. Return None. Log warning. | Ticker added without rationale |
| **Response outside 2-4 sentence bounds** | Treated as failure. Return None. Log warning. | Ticker added without rationale |
| **Scan budget exhausted** | Skip rationale generation entirely for remaining tickers. Store null. | Remaining tickers added without rationale |
| **RationaleGenerator not configured** | Scanner runs normally without rationale. All records have null ai_rationale. | No rationale for any ticker (graceful feature toggle) |

### Retry Policy

The RationaleGenerator uses **no retries** for Bedrock calls. Rationale is non-critical enrichment, and retrying would double the latency per ticker (2×3s = 6s), risking budget overrun. The boto3 config explicitly sets `retries={"max_attempts": 0}`.

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Prompt Completeness

*For any* `ScreeningContext` with a non-empty `criteria_met` list and any combination of optional measured values (market_cap, avg_daily_volume, price_change_pct, sector), the prompt produced by `_build_prompt` SHALL contain the ticker symbol, every criterion name from `criteria_met`, and every non-None measured value formatted with its unit/label.

**Validates: Requirements 1.2**

### Property 2: Response Validation Boundaries

*For any* string response, the `_validate_response` function SHALL return `None` if the string is empty, contains only whitespace characters, has fewer than 2 sentences, or has more than 4 sentences. It SHALL return the stripped text if and only if the sentence count is between 2 and 4 inclusive and the text is non-empty after stripping.

**Validates: Requirements 1.3, 2.5**

### Property 3: Graceful Degradation on Bedrock Failure

*For any* Bedrock error (timeout, throttle, service error, client error, connection error), the `generate_rationale` method SHALL return `None` without raising an exception, and the calling code SHALL proceed to add the ticker to the watchlist with `ai_rationale=None`.

**Validates: Requirements 2.1, 2.2**

### Property 4: Addition Record Contains Rationale

*For any* ticker added to the watchlist during a scan cycle, the persisted `DiscoveryRecord` SHALL contain both a `criteria_met` list (non-empty) and an `ai_rationale` field (either a valid rationale string or None), stored on the same DynamoDB item.

**Validates: Requirements 1.5, 3.1, 3.2**

### Property 5: Removal Records Exclude Rationale

*For any* `DiscoveryRecord` with `action="removed"`, the `ai_rationale` field SHALL be None (or absent from the persisted item). Rationale is never generated or stored for removal events.

**Validates: Requirements 3.4**

### Property 6: API Response Includes Rationale Field

*For any* addition record returned by `GET /scanner/history`, the JSON response object SHALL include an `ai_rationale` key whose value is either a non-empty string or null. The field SHALL NOT appear on removal records.

**Validates: Requirements 4.3**

### Property 7: Budget-Exceeded Skips Rationale

*For any* scan cycle where elapsed time exceeds `scan_budget_seconds - BEDROCK_TIMEOUT_SECONDS - 1`, the `generate_rationale` method SHALL NOT be called for remaining tickers, and their `ai_rationale` SHALL be stored as None.

**Validates: Requirements 6.3**


## Testing Strategy

### Property-Based Tests (Hypothesis)

Property-based tests target the pure logic in `RationaleGenerator`:

| Property | Test Target | Generator Strategy |
|----------|-------------|-------------------|
| Prompt Completeness | `_build_prompt` | Random `ScreeningContext` with varying criteria combinations and optional fields |
| Response Validation | `_validate_response` | Random strings with 0-6 sentences, whitespace-only strings, empty strings |
| Graceful Degradation | `generate_rationale` | Mock `BedrockClient` raising various exception types |
| Budget-Exceeded Skip | Scanner loop logic | Random elapsed times around the budget threshold |

### Unit Tests (pytest)

| Test Area | Strategy |
|-----------|----------|
| `BedrockClient.invoke` | Mock `boto3` client; verify correct `invoke_model` call with expected body structure |
| `_count_sentences` | Specific examples: "One. Two.", "One. Two. Three.", abbreviations like "U.S. stocks rose." |
| `DiscoveryHistoryService.record_addition` | Verify DynamoDB `put_item` includes `ai_rationale` field |
| `DiscoveryHistoryService.record_removal` | Verify DynamoDB `put_item` does NOT include `ai_rationale` |
| API handler | Verify JSON response includes `ai_rationale` for additions, omits for removals |

### Integration Tests

| Test Area | Strategy |
|-----------|----------|
| End-to-end scan with rationale | Mock Bedrock, run scan cycle, verify records have rationale text |
| Bedrock failure mid-scan | Mock Bedrock to fail after N calls, verify remaining records have null rationale |
| Budget exhaustion | Set low budget, verify rationale skipped after timeout threshold |
