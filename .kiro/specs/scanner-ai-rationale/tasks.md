# Implementation Plan: Scanner AI Rationale

## Overview

Add AI-generated screening rationale to each ticker discovered by the Market Scanner. Implementation creates a new `RationaleGenerator` service with a `BedrockClient`, extends the `DiscoveryRecord` model with an `ai_rationale` field, integrates rationale generation into the scan cycle with budget-aware skipping, and surfaces the rationale through the API and dashboard.

## Tasks

- [x] 1. Create RationaleGenerator service with BedrockClient
  - [x] 1.1 Create `backend/src/services/rationale_generator.py` with `ScreeningContext` dataclass, `BedrockClient` class, and `RationaleGenerator` class
    - Implement `ScreeningContext` dataclass with fields: ticker, criteria_met, market_cap, market_cap_currency, avg_daily_volume, price_change_pct, price_period_days, sector
    - Implement `BedrockClient` with boto3 bedrock-runtime client, IAM auth (no API keys), configurable timeout (default 3s), zero retries, and `invoke()` method that returns Optional[str]
    - Implement `RationaleGenerator` with `generate_rationale(context)` method, `_build_prompt(context)`, `_validate_response(response, ticker)`, and module-level `_count_sentences(text)` helper
    - All Bedrock errors caught and logged as warnings; never raises to caller
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 2.1, 2.3, 2.4, 2.5, 5.1, 5.2, 5.3_

  - [x] 1.2 Write property test: Prompt Completeness (Property 1)
    - **Property 1: Prompt Completeness**
    - Test that for any `ScreeningContext` with non-empty `criteria_met` and varying optional values, `_build_prompt` output contains the ticker symbol, every criterion name, and every non-None measured value with its unit
    - Use Hypothesis strategies to generate random `ScreeningContext` instances
    - Create file: `backend/tests/property/test_rationale_prompt_completeness_properties.py`
    - **Validates: Requirements 1.2**

  - [x] 1.3 Write property test: Response Validation Boundaries (Property 2)
    - **Property 2: Response Validation Boundaries**
    - Test that `_validate_response` returns None for empty/whitespace strings, strings with <2 or >4 sentences, and returns stripped text for valid 2-4 sentence responses
    - Use Hypothesis `text()` strategy and structured sentence generators
    - Create file: `backend/tests/property/test_rationale_validation_properties.py`
    - **Validates: Requirements 1.3, 2.5**

  - [x] 1.4 Write property test: Graceful Degradation on Bedrock Failure (Property 3)
    - **Property 3: Graceful Degradation on Bedrock Failure**
    - Test that `generate_rationale` returns None without raising for any mocked Bedrock error type (ClientError, timeout, ConnectionError, generic Exception)
    - Use Hypothesis `sampled_from` for error types with mock `BedrockClient`
    - Create file: `backend/tests/property/test_rationale_degradation_properties.py`
    - **Validates: Requirements 2.1, 2.2**

  - [x] 1.5 Write unit tests for RationaleGenerator
    - Test `_count_sentences` with specific examples: "One. Two.", "One. Two. Three.", abbreviations like "U.S. stocks rose."
    - Test `BedrockClient.invoke` with mocked boto3 verifying correct `invoke_model` call structure
    - Test `generate_rationale` end-to-end with mocked BedrockClient (success and failure paths)
    - Create file: `backend/tests/test_rationale_generator.py`
    - _Requirements: 1.1, 1.2, 1.3, 2.1, 2.3, 2.5_

- [x] 2. Extend DiscoveryRecord model with ai_rationale field
  - [x] 2.1 Add `ai_rationale: Optional[str] = None` field to `DiscoveryRecord` in `backend/src/models/scanner.py`
    - Field is Optional[str] defaulting to None
    - Field follows same TTL expiration as parent record (no additional TTL logic needed)
    - _Requirements: 3.1, 3.3_

  - [x] 2.2 Write property test: Addition Record Contains Rationale (Property 4)
    - **Property 4: Addition Record Contains Rationale**
    - Test that any `DiscoveryRecord` with action="added" has both a non-empty `criteria_met` list and an `ai_rationale` field (string or None) present on the model
    - Use Hypothesis to generate valid addition records with varying ai_rationale values
    - Create file: `backend/tests/property/test_rationale_record_properties.py`
    - **Validates: Requirements 1.5, 3.1, 3.2**

  - [x] 2.3 Write property test: Removal Records Exclude Rationale (Property 5)
    - **Property 5: Removal Records Exclude Rationale**
    - Test that any `DiscoveryRecord` with action="removed" always has `ai_rationale=None`
    - Use Hypothesis to generate removal records and assert ai_rationale is always None
    - Add to file: `backend/tests/property/test_rationale_record_properties.py`
    - **Validates: Requirements 3.4**

- [x] 3. Modify DiscoveryHistoryService to accept ai_rationale
  - [x] 3.1 Update `record_addition` method in `backend/src/services/discovery_history_service.py` to accept and persist `ai_rationale` parameter
    - Add `ai_rationale: Optional[str] = None` parameter to `record_addition`
    - Include `ai_rationale` in the DynamoDB `put_item` call for addition records
    - Ensure `record_removal` does NOT include `ai_rationale` in persisted item
    - _Requirements: 3.1, 3.2, 3.4_

  - [x] 3.2 Write unit tests for DiscoveryHistoryService ai_rationale handling
    - Test `record_addition` includes `ai_rationale` in DynamoDB put_item (both string and None values)
    - Test `record_removal` does NOT include `ai_rationale` in DynamoDB put_item
    - Create file: `backend/tests/test_discovery_history_rationale.py`
    - _Requirements: 3.1, 3.2, 3.4_

- [x] 4. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 5. Integrate RationaleGenerator into MarketScanner
  - [x] 5.1 Update `MarketScanner` in `backend/src/services/market_scanner.py` to instantiate and call `RationaleGenerator` inline during scan cycle
    - Add `rationale_generator: Optional[RationaleGenerator]` constructor parameter
    - Add `scan_budget_seconds: int = 300` constructor parameter
    - In the scan loop, check budget remaining before calling `generate_rationale`
    - Build `ScreeningContext` from screening data for each passing ticker
    - Pass `ai_rationale` to `record_addition` call
    - If budget exhausted, skip rationale and store None
    - _Requirements: 1.1, 1.5, 6.1, 6.2, 6.3, 6.4_

  - [x] 5.2 Write property test: Budget-Exceeded Skips Rationale (Property 7)
    - **Property 7: Budget-Exceeded Skips Rationale**
    - Test that when elapsed time exceeds `scan_budget_seconds - BEDROCK_TIMEOUT_SECONDS - 1`, `generate_rationale` is NOT called for remaining tickers and their `ai_rationale` is None
    - Use Hypothesis to generate random elapsed times around the budget threshold
    - Create file: `backend/tests/property/test_rationale_budget_properties.py`
    - **Validates: Requirements 6.3**

  - [x] 5.3 Write unit tests for MarketScanner rationale integration
    - Test scan cycle calls `generate_rationale` for each passing ticker when budget allows
    - Test scan cycle skips rationale when budget nearly exhausted
    - Test scan cycle proceeds normally when `rationale_generator` is None (feature toggle)
    - Add to file: `backend/tests/test_market_scanner_rationale.py`
    - _Requirements: 1.1, 6.1, 6.2, 6.3_

- [x] 6. Update scanner API handler to include ai_rationale in response
  - [x] 6.1 Modify the scanner history API handler in `backend/src/handlers/` to include `ai_rationale` field in GET /scanner/history response
    - Include `ai_rationale` (string or null) on addition records in JSON response
    - Omit `ai_rationale` from removal records in JSON response
    - _Requirements: 4.1, 4.2, 4.3_

  - [x] 6.2 Write property test: API Response Includes Rationale Field (Property 6)
    - **Property 6: API Response Includes Rationale Field**
    - Test that for any addition record in the API response, `ai_rationale` key is present (string or null); for removal records, the field is absent
    - Use Hypothesis to generate mixed lists of addition/removal records
    - Create file: `backend/tests/property/test_rationale_api_response_properties.py`
    - **Validates: Requirements 4.3**

  - [x] 6.3 Write unit tests for scanner history API handler
    - Test JSON response includes `ai_rationale` for addition records
    - Test JSON response omits `ai_rationale` for removal records
    - Add to file: `backend/tests/test_handlers/test_api_scanner_history.py`
    - _Requirements: 4.1, 4.2, 4.3_

- [x] 7. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 8. Display AI rationale on frontend dashboard
  - [x] 8.1 Update the dashboard history view to display `ai_rationale` text for addition records with non-null rationale
    - Display AI rationale text alongside existing criteria_met information for addition records
    - Do not show an AI explanation section when `ai_rationale` is null
    - _Requirements: 4.1, 4.2_

  - [x] 8.2 Update the watchlist view to display AI rationale from the most recent addition record for each scanner-added ticker
    - Show the `ai_rationale` from the latest addition record for each ticker
    - Handle null gracefully (no rationale section shown)
    - _Requirements: 4.4_

- [x] 9. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties from the design document
- Unit tests validate specific examples and edge cases
- The market-scanner spec is a prerequisite — tasks here are additive (modifying files that the market-scanner spec will create)
- The `RationaleGenerator` is designed as an independent service that can be developed and tested in isolation before integration
- Frontend tasks (8.x) depend on the API handler changes in task 6.1

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "2.1"] },
    { "id": 1, "tasks": ["1.2", "1.3", "1.4", "1.5", "2.2", "2.3", "3.1"] },
    { "id": 2, "tasks": ["3.2", "5.1"] },
    { "id": 3, "tasks": ["5.2", "5.3", "6.1"] },
    { "id": 4, "tasks": ["6.2", "6.3", "8.1", "8.2"] }
  ]
}
```
