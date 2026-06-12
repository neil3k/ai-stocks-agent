# Implementation Plan: AI Stock Trading Agent

## Overview

This plan implements a cloud-hosted AI-powered stock trading research and recommendation agent. The backend is Python (Lambda/ECS) with DynamoDB storage, the frontend is Next.js (TypeScript) on S3/CloudFront, and infrastructure is managed with AWS CDK (Python). Implementation proceeds from core data models and services through API layer, frontend, and infrastructure, with property-based and unit tests integrated at each step.

## Tasks

- [x] 1. Set up project structure and core interfaces
  - [x] 1.1 Create backend project structure with Python packaging
    - Create `backend/` directory with `pyproject.toml`, `requirements.txt`, and module structure (`src/models/`, `src/services/`, `src/handlers/`, `src/utils/`)
    - Define shared data models as Python dataclasses/Pydantic models: `PriceHistory`, `Fundamentals`, `AnalysisResult`, `DraftRecommendation`, `Recommendation`, `Portfolio`, `Position`, `Order`, `OrderResult`, `PaperTrade`, `RiskResult`
    - Create abstract base classes/protocols for `MarketDataService`, `AnalysisEngine`, `RiskEngine`, `BrokerClient`, `RecommendationGenerator`
    - _Requirements: 2.8, 4.1, 6.1_

  - [x] 1.2 Create frontend project structure with Next.js and TypeScript
    - Initialize Next.js app with TypeScript, Tailwind CSS, static export configuration
    - Create `src/types/index.ts` with all TypeScript type definitions matching API response schemas
    - Set up `src/lib/api-client.ts` skeleton, `src/lib/auth.ts`, `src/lib/constants.ts`
    - Configure `next.config.js` for static export (SSG)
    - _Requirements: 17.1_

  - [x] 1.3 Create CDK project structure with stack skeletons
    - Initialize CDK app in `cdk/` directory with `app.py` and `stacks/` folder
    - Create skeleton stack files: `compute_stack.py`, `api_stack.py`, `data_stack.py`, `auth_stack.py`, `frontend_stack.py`, `scheduler_stack.py`, `monitoring_stack.py`, `secrets_stack.py`
    - Add `cdk/requirements.txt` with CDK dependencies
    - _Requirements: 15.4_

- [x] 2. Implement configuration and environment management
  - [x] 2.1 Implement ConfigManager with environment detection and validation
    - Detect environment via `AWS_LAMBDA_FUNCTION_NAME` or `ECS_CONTAINER_METADATA_URI` env vars
    - Load API keys from `.env` (local via python-dotenv) or Secrets Manager (AWS)
    - Load configurable parameters (cash_reserve_pct, max_position_pct, max_positions, min_conviction) with defaults: 10%, 50%, 3, 60
    - Validate parameter ranges; exit with non-zero code and descriptive error for missing keys, invalid values, or unparseable config
    - Determine Trading 212 environment from `TRADING212_ENVIRONMENT` variable, defaulting to "demo"
    - Create `.env.example` listing all required variable names without values
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.6, 10.7, 10.8, 10.9_

  - [x] 2.2 Write property test for configuration validation
    - **Property 17: Configuration validation**
    - **Validates: Requirements 10.4, 10.5, 10.7**

- [x] 3. Implement instrument classification
  - [x] 3.1 Implement InstrumentClassifier
    - Classify securities into allowed categories: broad market ETF, large-cap US, large-cap UK, high-quality growth, dividend, cash
    - Classify as Prohibited: margin, leverage, options, CFDs, futures, short selling, cryptocurrency, penny stocks, illiquid securities, leveraged ETFs
    - Enforce market cap thresholds: ≥$10B USD (US) or ≥£10B GBP (UK) for large-cap
    - Detect prohibited underlying instruments regardless of wrapper type
    - Decline unclassifiable securities with user notification
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 1.5_

  - [x] 3.2 Write property test for instrument classification
    - **Property 10: Instrument classification correctness**
    - **Validates: Requirements 1.5, 7.1, 7.2, 7.3, 7.4, 7.5**

- [x] 4. Implement market data service
  - [x] 4.1 Implement MarketDataService with yfinance and Alpha Vantage
    - Fetch daily OHLCV price history for at least 3 years (or all available) using yfinance
    - Use LSE suffix format for UK securities (e.g. "VWRL.L") and standard tickers for US
    - Fetch fundamentals (P/E, dividend yield, market cap) from yfinance, fallback to Alpha Vantage
    - Return null for individual fields not available from either source
    - Enforce 30-second timeout with descriptive error
    - Validate ticker against InstrumentClassifier before fetching; reject Prohibited instruments
    - Return error for unrecognised ticker symbols
    - _Requirements: 1.1, 1.2, 1.4, 1.5, 1.6_

  - [x] 4.2 Implement Alpha Vantage daily rate limit tracking
    - Track requests per calendar day; enforce maximum 25 requests
    - Distribute requests across scheduled runs (approximately 8 per run)
    - Reject additional requests until next calendar day when limit reached
    - _Requirements: 1.3, 19.3_

  - [x] 4.3 Write property test for Alpha Vantage rate limiting
    - **Property 11: Alpha Vantage daily rate limit enforcement**
    - **Validates: Requirements 1.3**

- [ ] 5. Checkpoint - Core services foundation
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Implement analysis engine
  - [x] 6.1 Implement AnalysisEngine with sub-score calculations
    - Compute quality sub-score (1–100) from revenue growth, net profit margin, return on equity
    - Compute valuation sub-score (1–100) comparing P/E, P/S to 5-year averages and sector peers
    - Compute trend sub-score (1–100) from MA50, MA200, and RSI(14)
    - Compute risk sub-score (1–100) from maximum drawdown over trailing 5 years
    - Compute upside estimate (3-year % return) from quality and valuation assessments
    - Produce weighted Conviction Score (1–100) from all sub-scores
    - Skip unavailable assessments, exclude from weighting, include notice of skipped assessments
    - Return structured result with ticker, sub-scores, ConvictionScore, skipped list, and timestamp
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8_

  - [x] 6.2 Write property test for analysis sub-score bounds
    - **Property 1: Analysis sub-scores are bounded**
    - **Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5**

  - [x] 6.3 Write property test for Conviction Score bounds
    - **Property 2: Conviction Score is a bounded weighted combination**
    - **Validates: Requirements 2.6, 2.7**

  - [x] 6.4 Write property test for analysis result completeness
    - **Property 3: Analysis result completeness**
    - **Validates: Requirements 2.8**

- [x] 7. Implement risk engine
  - [x] 7.1 Implement RiskEngine with position sizing rules
    - Reject if proposed position value > 50% of total account value
    - Reject if remaining cash after purchase < 10% of total account value
    - Reject if distinct open positions would exceed 3
    - Reject if fee ratio > 1% of position value
    - Evaluate ALL rules and enumerate each violation before rejecting
    - Log rejection reason, violated rule, and computed values to Recommendation Store
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7_

  - [x] 7.2 Write property test for risk engine rules
    - **Property 4: Risk engine enforces all position sizing rules**
    - **Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.7**

- [x] 8. Implement Trading 212 integration
  - [x] 8.1 Implement RateLimiter (token-bucket per endpoint)
    - Enforce 50 requests/min for market order submissions and cancellations
    - Enforce 1 request/2s for limit, stop, and stop-limit orders
    - Enforce 1 request/5s for pending orders fetch
    - Enforce 1 request/1s for single order fetch
    - Queue excess requests for delayed execution (never drop)
    - Handle HTTP 429 with Retry-After header (or 60s default)
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6_

  - [x] 8.2 Write property test for Trading 212 rate limiter
    - **Property 12: Trading 212 rate limiter correctness**
    - **Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5**

  - [x] 8.3 Implement TickerResolver with cached instrument list
    - Fetch full instrument list from Trading 212 `/equity/metadata/instruments` at startup
    - Cache in memory; refresh at most once per 24 hours
    - Resolve standard tickers (e.g. "AAPL", "VWRL.L") to Trading 212 format (e.g. "AAPL_US_EQ")
    - Return error if ticker not found in cache; use stale cache if refresh fails (log warning)
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5_

  - [x] 8.4 Write property test for ticker resolution
    - **Property 14: Ticker resolution from cached instrument list**
    - **Validates: Requirements 11.2, 11.4**

  - [x] 8.5 Implement BrokerClient with order formatting and idempotency
    - Format Buy orders with positive quantity, Sell with negative quantity
    - Use QUANTITY strategy, GBP currency, up to 4 decimal places precision
    - Set timeValidity to GOOD_TILL_CANCEL for limit/stop orders (unless user specifies DAY)
    - Generate and persist unique Idempotency_Key before sending API request
    - On timeout/ambiguous error: query GET /equity/orders to check pending, do NOT auto-retry
    - If order found after ambiguous failure: mark as submitted
    - If not found: mark as ambiguous, require human approval for retry
    - Reject duplicate submissions (idempotency key already marked submitted)
    - Enforce max 50 pending orders per ticker
    - Support both Demo and Live environments (differ only in base URL)
    - _Requirements: 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 14.1, 14.2, 14.3, 14.4, 14.5, 14.6, 8.1, 8.2, 8.4, 8.5, 8.6_

  - [x] 8.6 Write property test for order formatting
    - **Property 13: Order formatting correctness**
    - **Validates: Requirements 13.1, 13.2, 13.3, 13.5, 13.6**

  - [x] 8.7 Write property test for idempotency key duplicate prevention
    - **Property 15: Idempotency key prevents duplicate submissions**
    - **Validates: Requirements 14.5**

  - [x] 8.8 Write property test for pending order limit
    - **Property 16: Pending order limit per ticker**
    - **Validates: Requirements 14.6**

- [x] 9. Checkpoint - Backend services complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 10. Implement OpenAI integration and recommendation generation
  - [x] 10.1 Implement OpenAIClient with fallback
    - Generate investment thesis (100–500 words) with summary, data points, and directional conclusion
    - Generate 2–5 distinct risks referencing underlying data points
    - 30-second timeout; fallback to template-based output on error
    - Include quantitative data values (price, volume, P/E, MAs) alongside narrative
    - Indicate to user when fallback template was used (non-AI)
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5_

  - [x] 10.2 Write property test for quantitative data inclusion
    - **Property 18: Quantitative data inclusion in recommendations**
    - **Validates: Requirements 9.4**

  - [x] 10.3 Implement RecommendationGenerator orchestration
    - Orchestrate: MarketDataService → AnalysisEngine → RiskEngine → OpenAIClient
    - Generate complete recommendation with all required fields (ticker, company name, thesis ≤500 chars, 2–5 risks, ConvictionScore 0–100, allocation £0.01–available balance, holding period ≥12 months for Buy, action, quantity with ≤4 decimals)
    - Produce WAIT_IN_CASH (allocation £0.00) when all scores < 60
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_

  - [x] 10.4 Write property test for recommendation field completeness
    - **Property 5: Recommendation field completeness and constraints**
    - **Validates: Requirements 4.1, 4.3, 4.4, 4.5, 13.6**

  - [x] 10.5 Write property test for low conviction WAIT_IN_CASH
    - **Property 6: Low conviction produces WAIT_IN_CASH**
    - **Validates: Requirements 4.2**

- [x] 11. Implement portfolio and performance tracking
  - [x] 11.1 Implement PortfolioService
    - Manage portfolio state: positions, cash balance, total account value
    - Calculate position values (quantity × current_price)
    - Track distinct open positions count
    - _Requirements: 3.1, 3.2, 3.3, 17.3_

  - [x] 11.2 Implement PerformanceTracker with paper trade management
    - Create paper trade records on approval (entry price = market price at approval time)
    - Calculate unrealised P&L: (current_price - entry_price) × quantity
    - Update prices at least once every 24 hours
    - Flag stale trades (no price update within 48 hours)
    - Compute performance summary: total return, win rate, average holding period
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5_

  - [x] 11.3 Write property test for paper trade P&L calculation
    - **Property 8: Paper trade P&L calculation correctness**
    - **Validates: Requirements 6.3, 6.4**

  - [x] 11.4 Write property test for paper trade staleness detection
    - **Property 9: Paper trade staleness detection**
    - **Validates: Requirements 6.5**

- [x] 12. Implement human approval workflow
  - [x] 12.1 Implement recommendation approval/rejection/expiration logic
    - Present recommendation with ticker, action, quantity, estimated cost for approval
    - Never submit orders without Human_Approval
    - Log approval/rejection to Recommendation Store with decision timestamp
    - On approval: proceed to order submission, record entry price
    - On rejection: log and take no further action
    - Mark as expired after 60 minutes without response; require new recommendation cycle
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5_

  - [x] 12.2 Write property test for recommendation expiration
    - **Property 7: Recommendation expiration at 60 minutes**
    - **Validates: Requirements 5.5**

- [x] 13. Checkpoint - Business logic complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 14. Implement Lambda handlers and API layer
  - [x] 14.1 Implement Lambda handler: api-portfolio
    - Handle GET /portfolio requests
    - Return positions (ticker, quantity, current_price, current_value, unrealised_pnl), total_value, available_cash, overall_return_pct
    - _Requirements: 18.3_

  - [x] 14.2 Implement Lambda handler: api-recommendations
    - Handle GET /recommendations with optional status filter, limit, pagination (next_token)
    - Return recommendations sorted by creation timestamp descending
    - _Requirements: 18.4_

  - [x] 14.3 Implement Lambda handler: api-approve
    - Handle POST /recommendations/{id}/approve
    - Update status to approved, trigger order submission via BrokerClient
    - Return updated recommendation with entry_price, order_status
    - Handle ambiguous order state with 409 Conflict response
    - Return 404 for non-existent recommendation ID
    - _Requirements: 18.5, 18.11_

  - [x] 14.4 Implement Lambda handler: api-reject
    - Handle POST /recommendations/{id}/reject
    - Update status to rejected, return updated recommendation
    - Return 404 for non-existent recommendation ID
    - _Requirements: 18.6, 18.11_

  - [x] 14.5 Implement Lambda handler: api-performance
    - Handle GET /performance
    - Return total_return, win_rate, average_holding_days, closed/open/stale trade counts
    - _Requirements: 18.7_

  - [x] 14.6 Implement Lambda handler: api-market-trends
    - Handle GET /market-trends/{ticker}
    - Return price_history, moving_averages (ma50, ma200), rsi_14, sector_performance
    - _Requirements: 18.8_

  - [x] 14.7 Implement Lambda handler: api-agent-activity
    - Handle GET /agent-activity with pagination
    - Return paginated list of agent run records
    - _Requirements: 18.9_

  - [x] 14.8 Implement Lambda handler: scheduled-analysis
    - Triggered by EventBridge on cron schedule
    - Fetch secrets, load watchlist and portfolio state
    - Analyse all watchlist tickers, generate recommendations for ConvictionScore ≥ threshold
    - Store recommendations with status "pending"
    - Log agent activity record with start/end time, tickers analysed, errors
    - Emit CloudWatch metrics
    - _Requirements: 19.1, 19.2, 19.3, 19.4_

  - [x] 14.9 Implement Lambda handler: price-updater
    - Triggered by EventBridge every 24 hours
    - Update current_price for all open paper trades and portfolio positions
    - Flag stale trades where price update exceeds 48 hours
    - _Requirements: 6.3, 6.5_

  - [x] 14.10 Write unit tests for Lambda handlers
    - Test each handler with mock DynamoDB (moto) and mock HTTP responses
    - Test error responses (401, 404, 409, 500)
    - Test retry logic with exponential backoff for transient errors
    - _Requirements: 15.9, 18.2, 18.11_

- [x] 15. Implement CDK infrastructure stacks
  - [x] 15.1 Implement data_stack (DynamoDB tables)
    - Define 6 tables: Recommendations, Portfolio, PaperTrades, AgentActivity, Configuration, InstrumentCache
    - Configure GSIs (UserRecommendationsIndex, UserTradesIndex, UserActivityIndex)
    - Enable encryption at rest, point-in-time recovery, pay-per-request billing
    - _Requirements: 15.3_

  - [x] 15.2 Implement auth_stack (Cognito)
    - Create Cognito User Pool with single user account
    - Configure password policy (min 8, uppercase, lowercase, number, special)
    - Set token expiry: 1 hour access, 30 days refresh
    - Configure account lockout after 5 failed attempts for 15 minutes
    - Create app client for frontend
    - _Requirements: 16.1, 16.2, 16.4, 16.5_

  - [x] 15.3 Implement secrets_stack (Secrets Manager)
    - Define secrets for Trading 212 API Key/Secret, OpenAI API Key, Alpha Vantage API Key
    - Enable 90-day rotation
    - _Requirements: 15.8_

  - [x] 15.4 Implement compute_stack (Lambda functions)
    - Define 9 Lambda functions with appropriate timeouts, memory, and IAM roles
    - Configure least-privilege IAM policies (specific table access, specific secret ARNs)
    - Package Python dependencies as Lambda layers
    - _Requirements: 15.1, 15.6_

  - [x] 15.5 Implement api_stack (API Gateway)
    - Create REST API with Cognito JWT authorizer
    - Define routes: GET /portfolio, GET /recommendations, POST /recommendations/{id}/approve, POST /recommendations/{id}/reject, GET /performance, GET /market-trends/{ticker}, GET /agent-activity
    - Configure CORS (allow only CloudFront domain)
    - Return 401/403 for auth failures
    - _Requirements: 15.2, 18.1, 18.2, 18.10_

  - [x] 15.6 Implement frontend_stack (S3 + CloudFront)
    - Create private S3 bucket for static assets
    - Create CloudFront distribution with OAI, HTTPS-only, TLS 1.2+
    - _Requirements: 15.5, 17.1_

  - [x] 15.7 Implement scheduler_stack (EventBridge)
    - Create rule for scheduled-analysis: weekdays 08:00, 12:00, 15:00 UTC
    - Create rule for price-updater: every 24 hours
    - Support configurable cron expressions
    - _Requirements: 15.7, 19.1, 19.6_

  - [x] 15.8 Implement monitoring_stack (CloudWatch)
    - Create log groups for all Lambda functions
    - Create alarm for scheduled-analysis failures (Lambda timeout, runtime errors)
    - _Requirements: 15.6, 19.4, 19.5_

  - [x] 15.9 Write CDK infrastructure tests
    - Snapshot tests for all stacks
    - Assert DynamoDB table schemas and GSIs
    - Assert IAM policy least-privilege
    - Assert API Gateway route configuration
    - Assert CloudFront distribution settings
    - Assert EventBridge schedule expressions
    - _Requirements: 15.4_

- [x] 16. Checkpoint - Backend and infrastructure complete
  - Ensure all tests pass, ask the user if questions arise.

- [x] 17. Implement frontend authentication
  - [x] 17.1 Implement AuthProvider and login flow
    - Create `AuthProvider.tsx` with Cognito authentication context
    - Implement login redirect to Cognito Hosted UI (or custom login page)
    - Store tokens in memory (not localStorage)
    - Implement token refresh using refresh token
    - Create `ProtectedRoute.tsx` route guard redirecting unauthenticated users
    - _Requirements: 16.3, 16.4, 16.6, 16.7, 17.2_

  - [x] 17.2 Implement ApiClient with JWT attachment
    - Create centralized HTTP client in `src/lib/api-client.ts`
    - Attach JWT access token to all requests
    - Handle 401 (attempt token refresh, redirect to login if fails)
    - Handle errors (404, 409, 500) with appropriate user feedback
    - _Requirements: 16.7, 17.10_

- [x] 18. Implement frontend pages
  - [x] 18.1 Implement Portfolio Overview page
    - Display positions table (ticker, quantity, current price, value, P&L)
    - Display total portfolio value, available cash, overall return percentage
    - Create `usePortfolio` hook with 60-second auto-refresh
    - Mobile-responsive layout (≥375px viewport)
    - _Requirements: 17.3, 17.8, 17.9_

  - [x] 18.2 Implement Recommendations page
    - Display pending recommendations with approve/reject buttons
    - Show recommendation details: ticker, action, conviction score, thesis, risks, allocation
    - Implement optimistic updates for approve/reject actions
    - Display historical recommendations (approved, rejected, expired)
    - Create `useRecommendations` hook with auto-refresh
    - _Requirements: 17.4, 17.8_

  - [x] 18.3 Implement Market Trends page
    - Interactive price charts with MA50, MA200 overlays
    - RSI(14) chart below price chart
    - Sector performance display
    - Use Recharts or Chart.js for rendering
    - Create `useMarketTrends` hook
    - _Requirements: 17.5_

  - [x] 18.4 Implement Performance History page
    - Time-series chart showing total return over time
    - Display win rate and return percentage
    - Create `usePerformance` hook with auto-refresh
    - _Requirements: 17.6_

  - [x] 18.5 Implement Agent Activity page
    - Chronological log of agent runs with timestamps, tickers analysed, decisions, errors
    - Create `useAgentActivity` hook with pagination
    - _Requirements: 17.7_

  - [x] 18.6 Implement shared components (Navbar, ErrorBanner, LoadingSpinner)
    - Navigation bar with links to all pages
    - Error banner with retry button; retain last-loaded data on error
    - Loading spinner for async operations
    - Manual refresh button on each page
    - _Requirements: 17.8, 17.10_

  - [x] 18.7 Write frontend unit tests (Vitest + React Testing Library)
    - Test component rendering with various data states (empty, loading, error, populated)
    - Test approve/reject button interactions
    - Test authentication flow (login, token refresh, session expiry)
    - Test error banner display and data retention on failure
    - Test auto-refresh behaviour (60-second interval)
    - _Requirements: 17.2, 17.4, 17.8, 17.10_

- [x] 19. Implement phased deployment support
  - [x] 19.1 Implement environment switching (demo ↔ live)
    - BrokerClient defaults to Demo_Environment (https://demo.trading212.com/api/v0)
    - Require explicit user confirmation to switch to Live_Environment
    - Submit orders within 30 seconds of approval in live mode
    - Notify user of broker errors and remain in safe state
    - Same implementation for both environments (differ only in base URL)
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6_

- [x] 20. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation
- Property tests validate universal correctness properties (18 properties from design)
- Unit tests validate specific examples and edge cases
- Backend uses Python with pytest + Hypothesis for testing
- Frontend uses TypeScript with Vitest + React Testing Library
- Infrastructure uses CDK assertions with pytest
- All Lambda handlers include exponential backoff retry for transient AWS errors (3 retries max)

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "1.3"] },
    { "id": 1, "tasks": ["2.1", "3.1"] },
    { "id": 2, "tasks": ["2.2", "3.2", "4.1"] },
    { "id": 3, "tasks": ["4.2", "4.3", "6.1"] },
    { "id": 4, "tasks": ["6.2", "6.3", "6.4", "7.1"] },
    { "id": 5, "tasks": ["7.2", "8.1", "8.3"] },
    { "id": 6, "tasks": ["8.2", "8.4", "8.5"] },
    { "id": 7, "tasks": ["8.6", "8.7", "8.8", "10.1"] },
    { "id": 8, "tasks": ["10.2", "10.3", "11.1"] },
    { "id": 9, "tasks": ["10.4", "10.5", "11.2", "12.1"] },
    { "id": 10, "tasks": ["11.3", "11.4", "12.2"] },
    { "id": 11, "tasks": ["14.1", "14.2", "14.5", "14.6", "14.7"] },
    { "id": 12, "tasks": ["14.3", "14.4", "14.8", "14.9"] },
    { "id": 13, "tasks": ["14.10", "15.1", "15.2", "15.3"] },
    { "id": 14, "tasks": ["15.4", "15.5", "15.6", "15.7", "15.8"] },
    { "id": 15, "tasks": ["15.9", "17.1"] },
    { "id": 16, "tasks": ["17.2", "19.1"] },
    { "id": 17, "tasks": ["18.1", "18.2", "18.3", "18.4", "18.5", "18.6"] },
    { "id": 18, "tasks": ["18.7"] }
  ]
}
```
