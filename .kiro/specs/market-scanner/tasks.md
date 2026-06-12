# Implementation Plan: Market Scanner

## Overview

This plan implements the Market Scanner feature that extends the AI Stock Trading Agent with automatic discovery of investment opportunities. The scanner screens FTSE 100, S&P 500, and popular UK/US ETFs against configurable criteria, manages the watchlist automatically, and integrates with the existing analysis pipeline. Implementation uses Python for backend services with pytest + Hypothesis for testing, adds API endpoints for scanner data, and creates frontend components for the dashboard.

## Tasks

- [ ] 1. Implement scanner data models and configuration
  - [ ] 1.1 Create scanner data models and enums
    - Create `backend/src/models/scanner.py` with Pydantic models: `ScannerConfig`, `WatchlistEntry`, `ScreeningResult`, `ScanSummary`, `DiscoveryRecord`, `PaginatedHistory`
    - Create enums: `WatchlistSource`, `HistoryAction`, `RemovalReason`
    - Include field validation constraints matching design (e.g., max_watchlist_size 1-50, auto_add_threshold 1-100)
    - _Requirements: 6.2, 6.5_

  - [ ] 1.2 Implement ScannerConfigLoader with defaults and validation
    - Create `backend/src/services/scanner_config_loader.py`
    - Load scanner config parameters from DynamoDB Configuration table (keys prefixed with `scanner_`)
    - Apply default values for missing parameters: market_cap_min_usd=10B, volume_min=500000, auto_add_threshold=50, auto_remove_threshold=40, consecutive_removal_count=5, max_watchlist_size=20, etc.
    - Validate parameter ranges; log error and use default for out-of-range values
    - Implement `update()` method to validate and persist config changes
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5_

  - [ ]* 1.3 Write property test for configuration defaults and validation
    - **Property 10: Configuration Defaults and Validation**
    - **Validates: Requirements 6.2, 6.3, 6.5**

- [ ] 2. Implement universe building
  - [ ] 2.1 Implement UniverseBuilder
    - Create `backend/src/services/universe_builder.py`
    - Fetch full instrument list from Trading 212 `/equity/metadata/instruments` endpoint via existing BrokerClient
    - Filter to instruments belonging to FTSE 100 index, S&P 500 index, or classified as popular UK/US ETFs
    - Exclude instruments classified as Prohibited by InstrumentClassifier
    - Exclude tickers currently held in portfolio, with pending recommendations, or marked as blocked
    - Use cached instrument list from InstrumentCache table if Trading 212 API unavailable
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5, 1.6_

  - [ ]* 2.2 Write property test for universe exclusion completeness
    - **Property 1: Universe Exclusion Completeness**
    - **Validates: Requirements 1.2, 1.3, 1.4, 1.5**

- [ ] 3. Implement screening filter
  - [ ] 3.1 Implement ScreeningFilter with yfinance data fetching
    - Create `backend/src/services/screening_filter.py`
    - Fetch price, volume, and market cap data exclusively from yfinance (no Alpha Vantage usage)
    - Implement 200ms request pacing between consecutive yfinance calls
    - Apply market cap filter (>= threshold based on currency: USD or GBP)
    - Apply average daily volume filter (20-day average >= configured minimum)
    - Apply price movement filter (declined > X% OR gained > Y% over configured period)
    - Apply sector filter (if enabled, retain only instruments in configured sectors)
    - Exclude instruments with incomplete/missing yfinance data (log warning)
    - Stop processing at max_requests_per_cycle limit and return cursor position
    - Implement retry logic: wait 30s on HTTP 429 or connection error, abandon after 2 retries
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 10.1, 10.2, 10.3, 10.4_

  - [ ]* 3.2 Write property test for screening filter conjunction
    - **Property 2: Screening Filter Conjunction**
    - **Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.6**

- [ ] 4. Checkpoint - Core screening components
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 5. Implement watchlist manager
  - [ ] 5.1 Implement WatchlistManager auto-add logic
    - Create `backend/src/services/watchlist_manager.py`
    - Implement `auto_add()`: add ticker if conviction score >= auto_add_threshold AND watchlist not at capacity AND ticker not blocked
    - Log notice when watchlist at capacity and addition rejected
    - Create DiscoveryHistory record on successful addition with criteria met
    - Enforce watchlist size never exceeds max_watchlist_size during any operation
    - _Requirements: 3.1, 3.2, 3.5, 3.6, 3.7_

  - [ ] 5.2 Implement WatchlistManager auto-removal logic
    - Implement `evaluate_removals()`: remove non-pinned tickers scoring below auto_remove_threshold for consecutive_removal_count consecutive runs
    - Respect pinned ticker immunity (never auto-remove pinned tickers)
    - Create DiscoveryHistory record on removal with consecutive count and reason
    - _Requirements: 3.3, 3.4, 3.6_

  - [ ] 5.3 Implement WatchlistManager user overrides
    - Implement `pin_ticker()`, `unpin_ticker()`, `block_ticker()`, `unblock_ticker()`
    - Implement `manual_add()`: bypass screening criteria, check allowed security and capacity
    - Implement `manual_remove()`: immediate removal with history record (reason: "user-initiated")
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6_

  - [ ]* 5.4 Write property test for watchlist size invariant
    - **Property 3: Watchlist Size Invariant**
    - **Validates: Requirements 3.2, 3.7**

  - [ ]* 5.5 Write property test for auto-add threshold gate
    - **Property 4: Auto-Add Threshold Gate**
    - **Validates: Requirements 3.1**

  - [ ]* 5.6 Write property test for pinned ticker immunity
    - **Property 5: Pinned Ticker Immunity**
    - **Validates: Requirements 3.4, 5.1**

  - [ ]* 5.7 Write property test for auto-removal consecutive count
    - **Property 6: Auto-Removal Consecutive Count**
    - **Validates: Requirements 3.3**

  - [ ]* 5.8 Write property test for blocked ticker exclusion
    - **Property 16: Blocked Ticker Exclusion from Addition**
    - **Validates: Requirements 3.5, 5.3**

  - [ ]* 5.9 Write property test for manual add bypasses screening
    - **Property 15: Manual Add Bypasses Screening**
    - **Validates: Requirements 5.5**

- [ ] 6. Implement discovery history service
  - [ ] 6.1 Implement DiscoveryHistoryService
    - Create `backend/src/services/discovery_history_service.py`
    - Implement `record_addition()`: persist record with ticker, action, timestamp, conviction_score, criteria_met
    - Implement `record_removal()`: persist record with ticker, action, timestamp, conviction_score, consecutive_count, reason
    - Implement `record_scan_summary()`: persist ScanSummary to ScanSummaries table
    - Implement `query_history()`: return records in reverse chronological order with pagination (default page size 20)
    - Set TTL (expires_at) to at least 90 days from creation for all records
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_

  - [ ]* 6.2 Write property test for discovery history record completeness
    - **Property 7: Discovery History Record Completeness**
    - **Validates: Requirements 3.6, 4.2, 4.3**

  - [ ]* 6.3 Write property test for history TTL minimum duration
    - **Property 8: History TTL Minimum Duration**
    - **Validates: Requirements 4.4**

  - [ ]* 6.4 Write property test for history ordering
    - **Property 9: History Ordering**
    - **Validates: Requirements 4.5**

- [ ] 7. Checkpoint - Watchlist and history services
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 8. Implement MarketScanner orchestrator
  - [ ] 8.1 Implement MarketScanner run_scan orchestration
    - Create `backend/src/services/market_scanner.py`
    - Orchestrate: load config → load cursor → build universe → screen instruments → auto-add passing tickers → evaluate removals → persist scan summary → save cursor
    - Load cursor from DynamoDB Configuration table to resume from previous position
    - Pass only successfully-added tickers to the analysis pipeline (not rejected ones)
    - Enforce 5-minute scan timeout: stop screening at current position if exceeded
    - Persist scan summary with universe_size, screened_count, passing_count, tickers_added, tickers_removed
    - _Requirements: 1.6, 7.1, 7.2, 7.5, 10.5_

  - [ ]* 8.2 Write property test for scanner-to-analysis pass-through
    - **Property 11: Scanner-to-Analysis Pass-Through**
    - **Validates: Requirements 7.2**

  - [ ]* 8.3 Write property test for request limit with cursor resumption
    - **Property 14: Request Limit with Cursor Resumption**
    - **Validates: Requirements 10.4, 10.5**

- [ ] 9. Integrate scanner into scheduled analysis handler
  - [ ] 9.1 Modify scheduled-analysis Lambda handler to include scanner phase
    - Update `backend/src/handlers/scheduled_analysis.py` to run MarketScanner.run_scan() before existing watchlist analysis
    - Scanner phase runs first (≤5 minutes), followed by full analysis (≤10 minutes)
    - Add source field ("scanner" or "manual") to recommendations generated from scanner-discovered tickers
    - Ensure scanner-originated recommendations follow same Human_Approval workflow
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5_

  - [ ]* 9.2 Write property test for scanner source attribution
    - **Property 12: Scanner Source Attribution**
    - **Validates: Requirements 7.4**

- [ ] 10. Checkpoint - Scanner core logic complete
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 11. Implement scanner API handlers
  - [ ] 11.1 Implement GET /scanner/watchlist handler
    - Create `backend/src/handlers/scanner_watchlist.py`
    - Return current watchlist with ticker, source, added_at, latest_conviction_score, is_pinned, consecutive_low_count
    - Include total_count and max_size in response
    - Protected by JWT authorizer
    - _Requirements: 9.1, 9.7_

  - [ ] 11.2 Implement GET /scanner/history handler
    - Create `backend/src/handlers/scanner_history.py`
    - Return Discovery_History records with pagination (query params: limit, next_token)
    - Default page size 20, max 100
    - Protected by JWT authorizer
    - _Requirements: 9.2, 9.7_

  - [ ] 11.3 Implement GET /scanner/config and PUT /scanner/config handlers
    - Create `backend/src/handlers/scanner_config.py`
    - GET: return current scanner configuration values
    - PUT: validate parameters against ranges, reject entire request with 400 if any invalid, persist valid updates
    - Protected by JWT authorizer
    - _Requirements: 9.3, 9.4, 9.7_

  - [ ]* 11.4 Write property test for config API validation
    - **Property 13: Config API Validation**
    - **Validates: Requirements 9.4, 6.5**

  - [ ] 11.5 Implement POST/DELETE /scanner/watchlist/{ticker}/pin handlers
    - Create `backend/src/handlers/scanner_pin.py`
    - POST: mark ticker as pinned, return 404 if not on watchlist
    - DELETE: unpin ticker, return 404 if not on watchlist
    - Protected by JWT authorizer
    - _Requirements: 9.5, 9.7_

  - [ ] 11.6 Implement POST/DELETE /scanner/blocked/{ticker} handlers
    - Create `backend/src/handlers/scanner_blocked.py`
    - POST: block ticker from auto-addition
    - DELETE: unblock ticker
    - Protected by JWT authorizer
    - _Requirements: 9.6, 9.7_

  - [ ] 11.7 Implement POST/DELETE /scanner/watchlist/{ticker} handlers
    - Create `backend/src/handlers/scanner_watchlist_manage.py`
    - POST: manually add ticker (bypass screening, validate allowed security + capacity)
    - DELETE: manually remove ticker, create history record with reason "user-initiated"
    - Return 409 if watchlist full, 400 if prohibited instrument
    - Protected by JWT authorizer
    - _Requirements: 5.5, 5.6, 9.7_

  - [ ]* 11.8 Write unit tests for scanner API handlers
    - Test each handler with mock DynamoDB (moto) and mock dependencies
    - Test error responses (400, 401, 404, 409)
    - Test pagination for history endpoint
    - Test config validation rejection for invalid values
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7_

- [ ] 12. Checkpoint - API layer complete
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 13. Implement CDK infrastructure updates
  - [ ] 13.1 Add DiscoveryHistory and ScanSummaries DynamoDB tables to data_stack
    - Define DiscoveryHistory table: PK=user_id, SK=record_id (ULID), TTL on expires_at
    - Define ScanSummaries table: PK=user_id, SK=scan_id (ULID), TTL on expires_at
    - Enable encryption at rest, point-in-time recovery, pay-per-request billing
    - Add scanner config keys to existing Configuration table documentation
    - _Requirements: 4.4, 6.1_

  - [ ] 13.2 Add scanner API routes to api_stack
    - Add routes: GET /scanner/watchlist, GET /scanner/history, GET /scanner/config, PUT /scanner/config
    - Add routes: POST/DELETE /scanner/watchlist/{ticker}/pin, POST/DELETE /scanner/blocked/{ticker}
    - Add routes: POST/DELETE /scanner/watchlist/{ticker}
    - Configure Cognito JWT authorizer for all scanner endpoints
    - Configure CORS (allow CloudFront domain)
    - _Requirements: 9.7_

  - [ ] 13.3 Update compute_stack for scanner Lambda permissions
    - Add IAM permissions for scheduled-analysis Lambda to access DiscoveryHistory and ScanSummaries tables
    - Add IAM permissions for scanner API Lambda handlers to access Configuration, DiscoveryHistory tables
    - Create new Lambda functions for scanner API endpoints with appropriate timeouts and memory
    - _Requirements: 7.5_

  - [ ]* 13.4 Write CDK infrastructure tests for scanner additions
    - Assert DiscoveryHistory and ScanSummaries table schemas and TTL configuration
    - Assert scanner API routes are defined with JWT authorizer
    - Assert IAM policies for scanner Lambda functions
    - Snapshot tests for updated stacks

- [ ] 14. Implement frontend scanner components
  - [ ] 14.1 Implement Scanner Watchlist page
    - Create scanner page accessible from navigation showing current watchlist
    - Display each ticker's latest conviction score, source (manual/scanner), pinned status
    - Add pin/unpin action buttons for each ticker
    - Add manual add/remove ticker functionality
    - Create `useScannerWatchlist` hook with auto-refresh
    - _Requirements: 8.2, 8.5_

  - [ ] 14.2 Implement Discovery History section
    - Display chronological list of discovery events: ticker, action (added/removed), date, score, reason
    - Implement pagination with "Load more" button
    - Create `useDiscoveryHistory` hook
    - _Requirements: 8.3_

  - [ ] 14.3 Implement Scanner Configuration panel
    - Display current scanner config values (market cap threshold, volume minimum, price movement params, thresholds, max watchlist size)
    - Allow editing config values with form validation matching API constraints
    - Submit updates via PUT /scanner/config
    - Show validation errors from API
    - _Requirements: 8.4_

  - [ ] 14.4 Integrate scanner activity into Agent Activity page
    - Display scan summary in Agent Activity page: tickers scanned, passing screening, added, removed
    - Follow existing authentication and error-handling patterns (JWT auth, error banners, loading states)
    - _Requirements: 8.1, 8.5_

  - [ ]* 14.5 Write frontend unit tests for scanner components
    - Test watchlist display with various states (empty, full, mixed sources)
    - Test pin/unpin interactions
    - Test config form validation
    - Test history pagination
    - Test error banner display and loading states
    - _Requirements: 8.2, 8.3, 8.4, 8.5_

- [ ] 15. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties (16 properties from design)
- Unit tests validate specific examples and edge cases
- Backend uses Python with pytest + Hypothesis for property-based testing
- Frontend uses TypeScript with Vitest + React Testing Library
- Infrastructure uses CDK assertions with pytest
- Scanner integrates into the existing scheduled-analysis Lambda (not a separate function)
- yfinance is used exclusively for screening data (preserves Alpha Vantage quota for full analysis)
- Cursor-based resumption handles large universes across multiple scan cycles

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1"] },
    { "id": 2, "tasks": ["1.3", "2.2", "3.1"] },
    { "id": 3, "tasks": ["3.2", "5.1", "6.1"] },
    { "id": 4, "tasks": ["5.2", "5.3", "6.2", "6.3", "6.4"] },
    { "id": 5, "tasks": ["5.4", "5.5", "5.6", "5.7", "5.8", "5.9"] },
    { "id": 6, "tasks": ["8.1"] },
    { "id": 7, "tasks": ["8.2", "8.3", "9.1"] },
    { "id": 8, "tasks": ["9.2", "11.1", "11.2", "11.3"] },
    { "id": 9, "tasks": ["11.4", "11.5", "11.6", "11.7"] },
    { "id": 10, "tasks": ["11.8", "13.1", "13.2"] },
    { "id": 11, "tasks": ["13.3", "13.4"] },
    { "id": 12, "tasks": ["14.1", "14.2", "14.3", "14.4"] },
    { "id": 13, "tasks": ["14.5"] }
  ]
}
```
