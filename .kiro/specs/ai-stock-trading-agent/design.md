# Design Document: AI Stock Trading Agent

## Overview

The AI Stock Trading Agent is a cloud-hosted investment research and recommendation system for a solo investor. It fetches market data, performs multi-factor analysis using AI, enforces strict risk rules, and produces actionable buy/hold/sell/wait recommendations that require explicit human approval before order submission. The system integrates with Trading 212 as the broker (demo and live environments) and is hosted on AWS with a React/Next.js web dashboard for portfolio management.

### Key Design Decisions

1. **Serverless-first architecture** — Lambda for scheduled analysis (≤15 min), ECS Fargate as fallback for long-running tasks. This minimises cost for a single-user system with predictable daily workloads.
2. **DynamoDB over RDS** — Chosen for serverless alignment, zero-management overhead, and pay-per-request pricing suitable for low-traffic single-user workloads. Access patterns are well-defined and key-value oriented.
3. **Next.js on S3/CloudFront** — Static export (SSG) served via CloudFront for global HTTPS delivery. No server-side rendering needed since all dynamic data comes from the API.
4. **Human-in-the-loop** — All trade orders require explicit dashboard approval. The system is designed to never execute autonomously.
5. **Environment parity** — Broker client uses identical logic for demo and live environments, differing only in base URL configuration.

## Architecture

### High-Level Architecture Diagram

```mermaid
graph TB
    subgraph "Client Layer"
        WD[Web Dashboard<br/>Next.js SPA]
    end

    subgraph "Edge & Auth"
        CF[CloudFront CDN]
        S3[S3 Static Hosting]
        CUP[Cognito User Pool]
    end

    subgraph "API Layer"
        APIGW[API Gateway<br/>REST API]
        AUTH[JWT Authorizer]
    end

    subgraph "Compute Layer"
        LAMBDA_API[Lambda<br/>API Handlers]
        LAMBDA_SCHED[Lambda<br/>Scheduled Analysis]
        ECS[ECS Fargate<br/>Long-Running Tasks]
    end

    subgraph "Data Layer"
        DDB_REC[DynamoDB<br/>Recommendations]
        DDB_PORT[DynamoDB<br/>Portfolio]
        DDB_CONFIG[DynamoDB<br/>Configuration]
        DDB_ACTIVITY[DynamoDB<br/>Agent Activity]
    end

    subgraph "External Services"
        T212[Trading 212 API]
        YF[yfinance]
        AV[Alpha Vantage]
        OAI[OpenAI API]
    end

    subgraph "Orchestration & Secrets"
        EB[EventBridge Scheduler]
        SM[Secrets Manager]
        CW[CloudWatch Logs & Alarms]
    end

    WD --> CF
    CF --> S3
    WD --> APIGW
    APIGW --> AUTH
    AUTH --> CUP
    APIGW --> LAMBDA_API
    EB --> LAMBDA_SCHED
    EB --> ECS

    LAMBDA_API --> DDB_REC
    LAMBDA_API --> DDB_PORT
    LAMBDA_API --> DDB_ACTIVITY
    LAMBDA_SCHED --> DDB_REC
    LAMBDA_SCHED --> DDB_PORT
    LAMBDA_SCHED --> DDB_ACTIVITY
    LAMBDA_SCHED --> DDB_CONFIG

    LAMBDA_SCHED --> YF
    LAMBDA_SCHED --> AV
    LAMBDA_SCHED --> OAI
    LAMBDA_SCHED --> T212
    LAMBDA_API --> T212

    LAMBDA_SCHED --> SM
    LAMBDA_API --> SM
    LAMBDA_SCHED --> CW
    LAMBDA_API --> CW
```

### Scheduled Analysis Flow

```mermaid
sequenceDiagram
    participant EB as EventBridge
    participant L as Lambda (Analysis)
    participant SM as Secrets Manager
    participant MDS as Market Data Service
    participant AE as Analysis Engine
    participant RE as Risk Engine
    participant OAI as OpenAI
    participant DDB as DynamoDB
    participant CW as CloudWatch

    EB->>L: Trigger (cron: weekdays 08:00, 12:00, 15:00 UTC)
    L->>SM: Fetch API keys
    L->>DDB: Get watchlist & portfolio state
    loop For each ticker in watchlist
        L->>MDS: Fetch market data (yfinance/Alpha Vantage)
        MDS-->>L: Price history + fundamentals
        L->>AE: Run analysis (quality, valuation, trend, risk, upside)
        AE-->>L: Sub-scores + Conviction Score
    end
    L->>RE: Validate top opportunities against risk rules
    RE-->>L: Approved/Rejected with reasons
    alt Conviction >= 60 and Risk Approved
        L->>OAI: Generate thesis + risks
        OAI-->>L: AI-generated narrative
        L->>DDB: Store recommendation (status: pending)
    else Conviction < 60
        L->>DDB: Store WAIT_IN_CASH recommendation
    end
    L->>DDB: Log agent activity record
    L->>CW: Emit execution metrics
```

### Recommendation Approval Flow

```mermaid
sequenceDiagram
    participant U as User (Dashboard)
    participant CF as CloudFront
    participant APIGW as API Gateway
    participant AUTH as JWT Authorizer
    participant L as Lambda (API)
    participant DDB as DynamoDB
    participant BC as Broker Client
    participant T212 as Trading 212

    U->>CF: POST /recommendations/{id}/approve
    CF->>APIGW: Forward request
    APIGW->>AUTH: Validate JWT
    AUTH-->>APIGW: Token valid
    APIGW->>L: Invoke handler
    L->>DDB: Get recommendation by ID
    L->>DDB: Check idempotency key not already submitted
    L->>BC: Resolve ticker to Trading 212 format
    BC->>T212: Submit order (with rate limiting)
    alt Order successful
        T212-->>BC: Order confirmed
        BC-->>L: Fill price + order ID
        L->>DDB: Update recommendation (approved, entry price)
        L->>DDB: Create paper trade record
        L-->>U: 200 OK + updated recommendation
    else Order failed / ambiguous
        T212-->>BC: Error / timeout
        BC->>T212: GET /equity/orders (check pending)
        alt Order found
            BC-->>L: Order already created
            L->>DDB: Mark as submitted
        else Order not found
            L->>DDB: Mark as ambiguous
            L-->>U: 409 Conflict - manual review required
        end
    end
```

### Order Submission Flow (Duplicate Protection)

```mermaid
sequenceDiagram
    participant L as Lambda
    participant DDB as DynamoDB
    participant RL as Rate Limiter
    participant BC as Broker Client
    participant T212 as Trading 212

    L->>DDB: Generate & persist idempotency key
    L->>DDB: Check no existing submission for this recommendation
    alt Already submitted
        DDB-->>L: Idempotency key exists (submitted)
        L-->>L: Reject duplicate
    else New submission
        L->>RL: Acquire rate limit slot
        RL-->>L: Slot available (or wait)
        L->>BC: Format order (positive/negative qty, GBP, QUANTITY strategy)
        BC->>T212: POST /equity/orders
        alt Success
            T212-->>BC: 201 Created
            L->>DDB: Mark idempotency key as submitted
        else Timeout / ambiguous
            L->>T212: GET /equity/orders (check)
            alt Found
                L->>DDB: Mark as submitted
            else Not found
                L->>DDB: Mark as ambiguous, require human retry
            end
        end
    end
```

## Components and Interfaces

### Backend Components

| Component | Responsibility | Technology |
|-----------|---------------|------------|
| **MarketDataService** | Fetches price history and fundamentals from yfinance (primary) and Alpha Vantage (fallback). Enforces 25/day Alpha Vantage limit. | Python, yfinance, requests |
| **AnalysisEngine** | Computes quality, valuation, trend, risk, and upside sub-scores. Produces weighted Conviction Score. | Python, pandas, numpy, ta |
| **RiskEngine** | Validates recommendations against position sizing rules (max 50% position, 10% cash reserve, max 3 positions, max 1% fee ratio). | Python |
| **RecommendationGenerator** | Orchestrates analysis + risk check + AI thesis generation. Produces structured recommendations. | Python |
| **OpenAIClient** | Generates investment thesis and risk narratives. Falls back to template if API unavailable. | Python, openai SDK |
| **BrokerClient** | Communicates with Trading 212 API. Handles ticker resolution, order formatting, rate limiting, idempotency. | Python, requests |
| **RateLimiter** | Token-bucket rate limiter enforcing per-endpoint Trading 212 limits. | Python |
| **TickerResolver** | Resolves standard tickers to Trading 212 format using cached instrument list (refreshed every 24h). | Python |
| **InstrumentClassifier** | Classifies securities into allowed/prohibited categories. Validates market cap thresholds. | Python |
| **ConfigManager** | Loads configuration from .env (local) or Secrets Manager (AWS). Validates parameter ranges. | Python, python-dotenv, boto3 |
| **PortfolioService** | Manages portfolio state, calculates position values, cash balance, total account value. | Python |
| **PerformanceTracker** | Tracks paper trade P&L, computes win rate, average holding period, total return. Updates prices daily. | Python |

### Frontend Components

| Component | Responsibility |
|-----------|---------------|
| **AuthProvider** | Manages Cognito authentication flow, token refresh, secure storage |
| **PortfolioOverview** | Displays positions, values, P&L, cash balance |
| **RecommendationsPage** | Shows pending/historical recommendations with approve/reject actions |
| **MarketTrendsPage** | Interactive charts with MA50, MA200, RSI, sector performance |
| **PerformanceHistory** | Time-series charts of returns, win rate, track record |
| **AgentActivityPage** | Chronological log of agent runs, errors, decisions |
| **ApiClient** | Centralized HTTP client with JWT attachment, error handling, auto-refresh |

### Component Interfaces

```python
# MarketDataService Interface
class MarketDataService:
    def fetch_price_history(self, ticker: str, years: int = 3) -> PriceHistory:
        """Fetch daily OHLCV data. Raises TickerNotFoundError, ProhibitedInstrumentError, TimeoutError."""
        ...

    def fetch_fundamentals(self, ticker: str) -> Fundamentals:
        """Fetch P/E, dividend yield, market cap. Falls back to Alpha Vantage."""
        ...

# AnalysisEngine Interface
class AnalysisEngine:
    def analyse(self, ticker: str, price_history: PriceHistory, fundamentals: Fundamentals) -> AnalysisResult:
        """Returns sub-scores and overall ConvictionScore. Skips unavailable assessments."""
        ...

# RiskEngine Interface
class RiskEngine:
    def validate(self, recommendation: DraftRecommendation, portfolio: Portfolio) -> RiskResult:
        """Returns approved/rejected with violation details."""
        ...

# BrokerClient Interface
class BrokerClient:
    def resolve_ticker(self, standard_ticker: str) -> str:
        """Returns Trading 212 ticker or raises InstrumentNotAvailableError."""
        ...

    def submit_order(self, order: Order) -> OrderResult:
        """Submits order with rate limiting and idempotency protection."""
        ...

    def get_pending_orders(self) -> list[PendingOrder]:
        """Fetches current pending orders from Trading 212."""
        ...

# RecommendationGenerator Interface
class RecommendationGenerator:
    def generate(self, ticker: str, analysis: AnalysisResult, portfolio: Portfolio) -> Recommendation:
        """Produces a full recommendation with thesis, risks, allocation."""
        ...
```

## Data Models

### DynamoDB Table Design

#### Table: Recommendations

| Attribute | Type | Key | Description |
|-----------|------|-----|-------------|
| recommendation_id | String (ULID) | PK | Unique recommendation identifier |
| user_id | String | GSI-PK | Owner user ID |
| created_at | String (ISO 8601) | GSI-SK | Creation timestamp |
| ticker | String | — | Standard ticker symbol |
| trading212_ticker | String | — | Resolved Trading 212 ticker |
| action | String | — | BUY, SELL, HOLD, WAIT |
| conviction_score | Number | — | 1–100 |
| suggested_allocation_gbp | Number | — | Allocation in GBP |
| quantity | Number | — | Share quantity (up to 4 decimal places) |
| holding_period_months | Number | — | Expected holding period |
| thesis | String | — | Investment thesis (≤500 chars) |
| risks | List[String] | — | Identified risks (2–5 items) |
| sub_scores | Map | — | quality, valuation, trend, risk, upside |
| status | String | — | pending, approved, rejected, expired |
| decision_at | String (ISO 8601) | — | When approved/rejected |
| entry_price | Number | — | Price at time of approval |
| idempotency_key | String | — | Unique key for order deduplication |
| order_status | String | — | not_submitted, submitted, ambiguous, failed |
| risk_violations | List[Map] | — | Any risk rule violations |
| ai_generated | Boolean | — | Whether thesis was AI or template |
| expires_at | Number (TTL) | — | 60 minutes after creation (epoch seconds) |

**GSI: UserRecommendationsIndex** — PK: user_id, SK: created_at (descending)

#### Table: Portfolio

| Attribute | Type | Key | Description |
|-----------|------|-----|-------------|
| user_id | String | PK | Owner user ID |
| position_id | String | SK | Ticker symbol or "CASH" |
| quantity | Number | — | Share quantity held |
| average_cost | Number | — | Average purchase price (GBP) |
| current_price | Number | — | Latest market price |
| current_value | Number | — | quantity × current_price |
| unrealised_pnl | Number | — | Current P&L |
| last_updated | String (ISO 8601) | — | Last price update timestamp |

#### Table: PaperTrades

| Attribute | Type | Key | Description |
|-----------|------|-----|-------------|
| trade_id | String (ULID) | PK | Unique trade identifier |
| user_id | String | GSI-PK | Owner user ID |
| recommendation_id | String | — | Linked recommendation |
| ticker | String | — | Ticker symbol |
| entry_price | Number | — | Price at entry |
| exit_price | Number | — | Price at exit (null if open) |
| quantity | Number | — | Shares traded |
| entry_date | String (ISO 8601) | — | Entry timestamp |
| exit_date | String (ISO 8601) | — | Exit timestamp (null if open) |
| current_price | Number | — | Latest price |
| unrealised_pnl | Number | — | Open P&L |
| realised_pnl | Number | — | Closed P&L (null if open) |
| status | String | — | open, closed, stale |
| last_price_update | String (ISO 8601) | — | Last price refresh |

**GSI: UserTradesIndex** — PK: user_id, SK: entry_date

#### Table: AgentActivity

| Attribute | Type | Key | Description |
|-----------|------|-----|-------------|
| run_id | String (ULID) | PK | Unique run identifier |
| user_id | String | GSI-PK | Owner user ID |
| started_at | String (ISO 8601) | GSI-SK | Run start time |
| completed_at | String (ISO 8601) | — | Run end time |
| tickers_analysed | List[String] | — | Tickers processed |
| recommendations_generated | Number | — | Count of recommendations |
| errors | List[Map] | — | Error details if any |
| trigger_type | String | — | scheduled, manual |
| status | String | — | running, completed, failed |
| duration_ms | Number | — | Execution duration |

**GSI: UserActivityIndex** — PK: user_id, SK: started_at

#### Table: Configuration

| Attribute | Type | Key | Description |
|-----------|------|-----|-------------|
| user_id | String | PK | Owner user ID |
| config_key | String | SK | Parameter name |
| config_value | String | — | Parameter value |
| updated_at | String (ISO 8601) | — | Last modification |

#### Table: InstrumentCache

| Attribute | Type | Key | Description |
|-----------|------|-----|-------------|
| cache_key | String | PK | "instruments" (singleton) |
| instruments | Map | — | Mapping: standard_ticker → trading212_ticker |
| last_refreshed | String (ISO 8601) | — | Cache refresh timestamp |
| ttl | Number | — | 24-hour TTL (epoch seconds) |

### API Endpoint Specifications

#### GET /portfolio

**Response 200:**
```json
{
  "total_value": 10.50,
  "available_cash": 5.25,
  "overall_return_pct": 5.0,
  "positions": [
    {
      "ticker": "VWRL.L",
      "trading212_ticker": "VWRL_EQ",
      "quantity": 0.0512,
      "average_cost": 4.85,
      "current_price": 95.20,
      "current_value": 4.87,
      "unrealised_pnl": 0.02,
      "unrealised_pnl_pct": 0.41
    }
  ]
}
```

#### GET /recommendations

**Query Parameters:** `status` (optional: pending, approved, rejected, expired), `limit` (default: 20), `next_token` (pagination)

**Response 200:**
```json
{
  "recommendations": [
    {
      "recommendation_id": "01HX...",
      "ticker": "AAPL",
      "action": "BUY",
      "conviction_score": 78,
      "suggested_allocation_gbp": 3.50,
      "quantity": 0.0201,
      "holding_period_months": 18,
      "thesis": "Strong revenue growth...",
      "risks": ["Valuation above sector median", "China revenue exposure"],
      "status": "pending",
      "created_at": "2024-01-15T08:05:00Z",
      "expires_at": "2024-01-15T09:05:00Z"
    }
  ],
  "next_token": "..."
}
```

#### POST /recommendations/{id}/approve

**Response 200:**
```json
{
  "recommendation_id": "01HX...",
  "status": "approved",
  "decision_at": "2024-01-15T08:30:00Z",
  "order_status": "submitted",
  "entry_price": 185.50,
  "fill_price": 185.52
}
```

**Response 409 (Ambiguous order state):**
```json
{
  "error": "ORDER_AMBIGUOUS",
  "message": "Order submission result unclear. Please check Trading 212 and retry if needed.",
  "recommendation_id": "01HX..."
}
```

#### POST /recommendations/{id}/reject

**Response 200:**
```json
{
  "recommendation_id": "01HX...",
  "status": "rejected",
  "decision_at": "2024-01-15T08:30:00Z"
}
```

#### GET /performance

**Response 200:**
```json
{
  "total_return_gbp": 0.45,
  "total_return_pct": 4.5,
  "win_rate_pct": 66.7,
  "average_holding_days": 45,
  "closed_trades": 3,
  "open_trades": 2,
  "stale_trades": 0
}
```

#### GET /market-trends/{ticker}

**Response 200:**
```json
{
  "ticker": "VWRL.L",
  "price_history": [
    {"date": "2024-01-15", "open": 94.5, "high": 95.8, "low": 94.2, "close": 95.2, "volume": 125000}
  ],
  "moving_averages": {
    "ma50": [{"date": "2024-01-15", "value": 93.8}],
    "ma200": [{"date": "2024-01-15", "value": 91.2}]
  },
  "rsi_14": [{"date": "2024-01-15", "value": 58.3}],
  "sector_performance": {
    "sector": "Global Equity",
    "ytd_return_pct": 3.2
  }
}
```

#### GET /agent-activity

**Query Parameters:** `limit` (default: 20), `next_token` (pagination)

**Response 200:**
```json
{
  "activities": [
    {
      "run_id": "01HX...",
      "started_at": "2024-01-15T08:00:00Z",
      "completed_at": "2024-01-15T08:04:30Z",
      "tickers_analysed": ["VWRL.L", "AAPL", "MSFT"],
      "recommendations_generated": 1,
      "errors": [],
      "trigger_type": "scheduled",
      "status": "completed",
      "duration_ms": 270000
    }
  ],
  "next_token": "..."
}
```

### Error Responses (All Endpoints)

```json
{"error": "UNAUTHORIZED", "message": "Missing or invalid authentication token"}      // 401
{"error": "FORBIDDEN", "message": "Insufficient permissions"}                         // 403
{"error": "NOT_FOUND", "message": "Recommendation 01HX... not found"}                // 404
{"error": "INTERNAL_ERROR", "message": "An unexpected error occurred"}                // 500
```


## AWS Service Architecture

### Infrastructure Components (CDK)

```
ai-stock-trading-agent/
├── cdk/
│   ├── app.py                    # CDK app entry point
│   ├── stacks/
│   │   ├── compute_stack.py      # Lambda functions, ECS task definitions
│   │   ├── api_stack.py          # API Gateway, authorizers, routes
│   │   ├── data_stack.py         # DynamoDB tables, GSIs
│   │   ├── auth_stack.py         # Cognito user pool, app client
│   │   ├── frontend_stack.py     # S3 bucket, CloudFront distribution
│   │   ├── scheduler_stack.py    # EventBridge rules
│   │   ├── monitoring_stack.py   # CloudWatch log groups, alarms
│   │   └── secrets_stack.py      # Secrets Manager secrets
│   └── requirements.txt
```

### Lambda Functions

| Function | Trigger | Timeout | Memory | Purpose |
|----------|---------|---------|--------|---------|
| `api-portfolio` | API Gateway GET /portfolio | 30s | 256 MB | Return portfolio state |
| `api-recommendations` | API Gateway GET /recommendations | 30s | 256 MB | List recommendations |
| `api-approve` | API Gateway POST /recommendations/{id}/approve | 60s | 512 MB | Approve + submit order |
| `api-reject` | API Gateway POST /recommendations/{id}/reject | 10s | 256 MB | Reject recommendation |
| `api-performance` | API Gateway GET /performance | 30s | 256 MB | Return performance stats |
| `api-market-trends` | API Gateway GET /market-trends/{ticker} | 30s | 512 MB | Return chart data |
| `api-agent-activity` | API Gateway GET /agent-activity | 30s | 256 MB | Return activity log |
| `scheduled-analysis` | EventBridge cron | 900s (15 min) | 1024 MB | Run full analysis cycle |
| `price-updater` | EventBridge rate(24h) | 120s | 256 MB | Update paper trade prices |

### Security Configuration

- **API Gateway**: REST API with Cognito JWT authorizer on all routes
- **Lambda execution roles**: Least-privilege IAM policies (DynamoDB read/write, Secrets Manager read, CloudWatch write)
- **S3 bucket**: Private, accessible only via CloudFront OAI
- **CloudFront**: HTTPS-only, TLS 1.2 minimum
- **Cognito**: Password policy (min 8 chars, uppercase, lowercase, number, special char)
- **Secrets Manager**: Rotation enabled for API keys (90-day cycle)
- **DynamoDB**: Encryption at rest (AWS-managed key), point-in-time recovery enabled

### CORS Configuration

```python
cors_config = {
    "allow_origins": ["https://{cloudfront_domain}"],
    "allow_methods": ["GET", "POST", "OPTIONS"],
    "allow_headers": ["Authorization", "Content-Type"],
    "max_age": Duration.hours(1)
}
```

## Frontend Component Structure

```
frontend/
├── src/
│   ├── app/
│   │   ├── layout.tsx              # Root layout with AuthProvider
│   │   ├── page.tsx                # Redirect to /portfolio
│   │   ├── login/page.tsx          # Login page (Cognito hosted UI redirect)
│   │   ├── portfolio/page.tsx      # Portfolio Overview
│   │   ├── recommendations/page.tsx # Recommendations list + actions
│   │   ├── market-trends/page.tsx  # Market Trends charts
│   │   ├── performance/page.tsx    # Performance History
│   │   └── agent-activity/page.tsx # Agent Activity log
│   ├── components/
│   │   ├── auth/
│   │   │   ├── AuthProvider.tsx    # Cognito auth context
│   │   │   ├── ProtectedRoute.tsx  # Route guard
│   │   │   └── LoginButton.tsx     # Login/logout control
│   │   ├── portfolio/
│   │   │   ├── PositionsTable.tsx  # Holdings table
│   │   │   ├── PortfolioSummary.tsx# Total value, cash, return
│   │   │   └── PnlBadge.tsx       # Profit/loss indicator
│   │   ├── recommendations/
│   │   │   ├── RecommendationCard.tsx  # Single recommendation display
│   │   │   ├── ApproveButton.tsx       # Approve action with confirmation
│   │   │   ├── RejectButton.tsx        # Reject action
│   │   │   └── StatusBadge.tsx         # Status indicator
│   │   ├── charts/
│   │   │   ├── PriceChart.tsx      # OHLCV + moving averages
│   │   │   ├── RsiChart.tsx        # RSI indicator
│   │   │   ├── ReturnChart.tsx     # Performance time series
│   │   │   └── SectorChart.tsx     # Sector comparison
│   │   ├── activity/
│   │   │   ├── ActivityList.tsx    # Chronological run log
│   │   │   └── ErrorAlert.tsx      # Error display
│   │   └── shared/
│   │       ├── LoadingSpinner.tsx   # Loading state
│   │       ├── ErrorBanner.tsx      # Error display with retry
│   │       ├── RefreshButton.tsx    # Manual refresh control
│   │       └── Navbar.tsx           # Navigation
│   ├── hooks/
│   │   ├── useAuth.ts             # Auth state hook
│   │   ├── usePortfolio.ts        # Portfolio data fetching
│   │   ├── useRecommendations.ts  # Recommendations data + mutations
│   │   ├── usePerformance.ts      # Performance data
│   │   ├── useMarketTrends.ts     # Market data fetching
│   │   └── useAgentActivity.ts    # Activity log
│   ├── lib/
│   │   ├── api-client.ts          # Centralized API client (JWT, error handling)
│   │   ├── auth.ts                # Cognito configuration
│   │   └── constants.ts           # API base URL, refresh intervals
│   └── types/
│       └── index.ts               # TypeScript type definitions
├── next.config.js                 # Static export configuration
├── tailwind.config.js             # Tailwind CSS config
└── package.json
```

### Data Refresh Strategy

- Auto-refresh every 60 seconds using `setInterval` + SWR/React Query stale-while-revalidate
- Manual refresh button on each page
- Optimistic updates for approve/reject actions
- Last-loaded data retained on API errors with error banner overlay

## Error Handling

### Backend Error Handling Strategy

| Error Category | Handling | User Impact |
|----------------|----------|-------------|
| **Market data timeout** (>30s) | Return error with ticker + reason. Skip ticker in batch analysis. | Recommendation not generated for that ticker |
| **Alpha Vantage rate limit** | Track daily counter. Return null for unavailable fields. | Analysis proceeds with partial data, notice included |
| **OpenAI timeout/error** | Fall back to template-based thesis generation. Flag as non-AI. | Recommendation still generated with quantitative data |
| **Trading 212 rate limit (429)** | Wait Retry-After header duration (or 60s default). Retry. | Order submission delayed but not lost |
| **Trading 212 order error** | Log error, notify user, do not retry automatically. | User sees error on dashboard, can retry manually |
| **Trading 212 ambiguous failure** | Check pending orders. If not found, require human approval for retry. | User prompted to resolve manually |
| **DynamoDB transient error (5xx)** | Exponential backoff, retry up to 3 times. | Brief delay, transparent to user |
| **Lambda timeout** | CloudWatch alarm emitted. Visible on Agent Activity page. | User notified of failed run |
| **Invalid configuration** | Exit with non-zero code + descriptive error message. | Deployment fails with clear diagnostics |
| **Missing API key** | Exit with non-zero code + variable name in error. | System refuses to start |
| **Ticker not found** | Return error identifying unrecognised ticker. | Recommendation not generated |
| **Prohibited instrument** | Reject with instrument type identification. | User informed why request was declined |

### Frontend Error Handling

- **API unreachable**: Show error banner, retain last-loaded data, retry on next refresh cycle
- **401 Unauthorized**: Attempt token refresh. If refresh fails, redirect to login.
- **404 Not Found**: Show "resource not found" message
- **409 Conflict**: Show ambiguous order state with manual resolution guidance
- **500 Internal Error**: Show generic error message with retry option

### Retry Configuration

```python
RETRY_CONFIG = {
    "max_retries": 3,
    "base_delay_ms": 100,
    "max_delay_ms": 5000,
    "backoff_multiplier": 2,
    "retryable_status_codes": [429, 500, 502, 503, 504]
}
```

## Security Considerations

1. **Authentication**: All API endpoints protected by Cognito JWT authorizer. No unauthenticated access to data or actions.
2. **Credential management**: API keys stored in Secrets Manager (production) or .env (local dev only, excluded from version control). Never logged or returned in API responses.
3. **Least privilege IAM**: Each Lambda function has a scoped IAM role granting only the permissions it needs (specific DynamoDB table access, specific Secrets Manager secret ARNs).
4. **Transport security**: All communication over HTTPS (TLS 1.2+). CloudFront enforces HTTPS redirect.
5. **Token security**: Frontend stores tokens in memory (not localStorage). Refresh tokens enable seamless re-auth.
6. **Account lockout**: Cognito locks account after 5 failed login attempts for 15 minutes.
7. **CORS restriction**: API Gateway CORS allows only the CloudFront distribution domain.
8. **Input validation**: All API inputs validated server-side. Recommendation IDs checked for existence. Ticker symbols validated against allowed instrument list.
9. **Idempotency protection**: Each order submission uses a unique idempotency key to prevent duplicate trades from retries or network issues.
10. **Rate limiting**: Outbound Trading 212 requests rate-limited to prevent API ban. No inbound rate limiting needed (single user).
11. **Data encryption**: DynamoDB encryption at rest. S3 bucket encryption enabled. Secrets Manager values encrypted with KMS.
12. **Audit trail**: All recommendations, approvals, rejections, and order submissions logged with timestamps for full accountability.


## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Analysis sub-scores are bounded

*For any* valid market data input (price history, fundamentals), each analysis sub-score (quality, valuation, trend, risk, upside) produced by the AnalysisEngine SHALL be an integer between 1 and 100 inclusive.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5**

### Property 2: Conviction Score is a bounded weighted combination

*For any* set of valid sub-scores (each between 1 and 100), the ConvictionScore produced as their weighted combination SHALL be an integer between 1 and 100 inclusive, and when sub-scores are excluded due to missing data, the remaining sub-scores SHALL still produce a valid ConvictionScore in [1, 100].

**Validates: Requirements 2.6, 2.7**

### Property 3: Analysis result completeness

*For any* valid analysis run, the structured result SHALL contain the ticker symbol, each computed sub-score with its label, the overall ConvictionScore, a list of skipped assessments (if any) with reasons, and a timestamp.

**Validates: Requirements 2.8**

### Property 4: Risk engine enforces all position sizing rules

*For any* portfolio state and proposed recommendation, the RiskEngine SHALL reject the recommendation if ANY of the following conditions are true: (a) proposed position value > 50% of total account value, (b) remaining cash after purchase < 10% of total account value, (c) number of distinct open positions would exceed 3, or (d) fee ratio > 1% of position value. When multiple rules are violated simultaneously, ALL violations SHALL be enumerated in the rejection.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.7**

### Property 5: Recommendation field completeness and constraints

*For any* approved analysis (ConvictionScore ≥ 60, risk-approved), the generated recommendation SHALL contain all required fields with: thesis ≤ 500 characters, at least 2 and at most 5 risks, ConvictionScore in [0, 100], suggested allocation between £0.01 and available balance, holding period ≥ 12 months for Buy actions, and quantity with at most 4 decimal places.

**Validates: Requirements 4.1, 4.3, 4.4, 4.5, 13.6**

### Property 6: Low conviction produces WAIT_IN_CASH

*For any* set of analysed opportunities where all ConvictionScores are below 60, the Agent SHALL produce a recommendation with action "WAIT_IN_CASH" and suggested allocation of £0.00.

**Validates: Requirements 4.2**

### Property 7: Recommendation expiration at 60 minutes

*For any* recommendation that has not received human approval or rejection, if 60 minutes have elapsed since creation, the recommendation SHALL be marked as expired and SHALL NOT be actionable.

**Validates: Requirements 5.5**

### Property 8: Paper trade P&L calculation correctness

*For any* paper trade with entry price E, current price C, and quantity Q, the unrealised P&L SHALL equal (C - E) × Q, and the total return across closed trades SHALL equal the sum of individual realised P&L values.

**Validates: Requirements 6.3, 6.4**

### Property 9: Paper trade staleness detection

*For any* open paper trade, if the last_price_update timestamp is more than 48 hours in the past, the trade SHALL be flagged as stale.

**Validates: Requirements 6.5**

### Property 10: Instrument classification correctness

*For any* security, the InstrumentClassifier SHALL: (a) classify it as large-cap if market cap ≥ $10B USD (US) or £10B GBP (UK), (b) classify it as Prohibited if its underlying/wrapper involves a prohibited instrument type regardless of wrapper, (c) decline unclassifiable securities as Prohibited with user notification identifying the instrument type, and (d) only permit recommendations for allowed categories (broad market ETF, large-cap US/UK, high-quality growth, dividend, cash).

**Validates: Requirements 1.5, 7.1, 7.2, 7.3, 7.4, 7.5**

### Property 11: Alpha Vantage daily rate limit enforcement

*For any* sequence of Alpha Vantage requests within a calendar day, the MarketDataService SHALL allow at most 25 requests and reject subsequent requests until the next calendar day.

**Validates: Requirements 1.3**

### Property 12: Trading 212 rate limiter correctness

*For any* sequence of API requests to a given Trading 212 endpoint, the RateLimiter SHALL enforce the per-endpoint limit (50/min for market orders, 1/2s for limit orders, 1/5s for pending orders, 1/1s for single order fetch), queuing excess requests for delayed execution rather than dropping them, ensuring all requests are eventually executed.

**Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5**

### Property 13: Order formatting correctness

*For any* order submitted to Trading 212, the BrokerClient SHALL format it with: (a) positive quantity for Buy orders, (b) negative quantity for Sell orders, (c) strategy set to QUANTITY, (d) currency set to GBP, and (e) quantity precision of at most 4 decimal places.

**Validates: Requirements 13.1, 13.2, 13.3, 13.5, 13.6**

### Property 14: Ticker resolution from cached instrument list

*For any* standard ticker symbol that exists in the cached Trading 212 instrument list, the TickerResolver SHALL resolve it to the corresponding Trading_212_Ticker. For any ticker not in the list, it SHALL return an error. The cache SHALL be refreshed at most once per 24-hour period.

**Validates: Requirements 11.2, 11.4**

### Property 15: Idempotency key prevents duplicate submissions

*For any* recommendation that has an Idempotency_Key already marked as "submitted" in the store, the BrokerClient SHALL reject any subsequent order submission attempt for that recommendation.

**Validates: Requirements 14.5**

### Property 16: Pending order limit per ticker

*For any* ticker with 50 or more pending orders, the BrokerClient SHALL reject new order submissions for that ticker and notify the user.

**Validates: Requirements 14.6**

### Property 17: Configuration validation

*For any* configuration file, (a) missing parameters SHALL be assigned their documented defaults (cash reserve 10%, max position 50%, max positions 3, min conviction 60), (b) missing required API keys SHALL cause exit with error naming the missing variable, and (c) out-of-range parameter values SHALL cause exit with error identifying the parameter and its acceptable range.

**Validates: Requirements 10.4, 10.5, 10.7**

### Property 18: Quantitative data inclusion in recommendations

*For any* generated recommendation (whether AI-generated or template-based), the output SHALL include the quantitative data values (price, volume, P/E ratio, moving averages, and other consumed metrics) alongside the narrative thesis.

**Validates: Requirements 9.4**

## Testing Strategy

### Property-Based Testing

**Library**: [Hypothesis](https://hypothesis.readthedocs.io/) (Python PBT library)

**Configuration**: Minimum 100 examples per property test. Use `@settings(max_examples=100)` decorator.

**Tag format**: Each test tagged with comment: `# Feature: ai-stock-trading-agent, Property {N}: {title}`

**Applicable properties**: Properties 1–18 above are implemented as Hypothesis property tests targeting the pure business logic layer (AnalysisEngine, RiskEngine, InstrumentClassifier, RateLimiter, BrokerClient formatting, ConfigManager, PerformanceTracker).

### Unit Testing

**Framework**: pytest

**Focus areas**:
- OpenAI fallback to template (mock timeout scenarios)
- Specific risk violation error messages
- Recommendation approval/rejection state transitions
- Idempotency key generation and duplicate detection workflow
- Configuration loading from environment variables vs Secrets Manager
- Broker error handling (429, timeout, ambiguous failure recovery)
- Expiration logic at exact 60-minute boundary

### Integration Testing

**Framework**: pytest + moto (AWS service mocks) + responses (HTTP mocks)

**Focus areas**:
- DynamoDB table operations (write/read recommendations, portfolio, trades)
- API Gateway endpoint contract validation
- Trading 212 API interaction (mock server)
- EventBridge → Lambda trigger chain
- Cognito JWT token validation flow
- End-to-end: scheduled analysis → recommendation generation → approval → order submission

### Frontend Testing

**Framework**: Vitest + React Testing Library + Playwright (E2E)

**Focus areas**:
- Component rendering with various data states (empty, loading, error, populated)
- Approve/reject button interactions and optimistic updates
- Authentication flow (login, token refresh, session expiry)
- Responsive layout at 375px viewport
- Error banner display and data retention on API failure
- Auto-refresh behavior (60-second interval)

### Infrastructure Testing

**Framework**: AWS CDK assertions + pytest

**Focus areas**:
- CDK snapshot tests for all stacks
- IAM policy least-privilege verification
- DynamoDB table schema assertions
- API Gateway route configuration
- CloudFront distribution settings (HTTPS, OAI)
- EventBridge rule schedule expressions

