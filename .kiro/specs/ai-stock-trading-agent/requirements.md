# Requirements Document

## Introduction

An AI-powered stock trading research and recommendation agent built in Python. The agent analyses market data, evaluates investment opportunities using fundamental and technical criteria, and produces actionable buy/hold/sell/wait recommendations for human review. The system prioritises capital preservation, fee efficiency, and long-term compounding over frequent trading activity. Starting capital is £10 GBP with a multi-year growth horizon. The agent integrates with Trading 212 as the broker, supporting both paper trading (demo) and live trading environments. No trades are executed automatically — all recommendations require explicit human approval.

## Glossary

- **Agent**: The AI-powered recommendation system that analyses market data and produces trade recommendations
- **Market_Data_Service**: The component responsible for fetching stock price data, fundamentals, and market indicators from yfinance (primary, using LSE .L suffix for UK stocks) and Alpha Vantage (fundamentals backup, free tier limited to 25 requests per day)
- **Analysis_Engine**: The component that performs fundamental, valuation, and technical analysis on fetched market data using pandas, numpy, and ta libraries
- **Risk_Engine**: The component that enforces position sizing rules, fee constraints, and portfolio risk limits
- **Recommendation_Store**: The SQLAlchemy-backed database that persists all generated recommendations and portfolio state
- **Broker_Client**: The component responsible for communicating with the Trading 212 API to submit orders, fetch positions, and retrieve account data
- **Portfolio**: The current state of holdings, cash balance, and total account value
- **Conviction_Score**: An integer score from 1 to 100 representing the Agent's confidence in an investment opportunity
- **Position**: A single holding of a specific security within the Portfolio
- **Fractional_Share**: A portion of a single share, allowing investment of small amounts into high-priced securities; supported natively by Trading 212
- **Allowed_Security**: A security classified as one of: broad market ETF, large-cap stock (US or UK), high-quality growth stock, dividend stock, or cash
- **Prohibited_Instrument**: Any instrument classified as: margin, leverage, options, CFDs, futures, short selling, cryptocurrency, penny stocks, illiquid securities, or leveraged ETFs
- **Fee_Ratio**: The ratio of trading fees to position value, expressed as a percentage
- **Paper_Trade**: A simulated trade logged for performance tracking without real money execution, executed against the Trading 212 demo environment
- **Human_Approval**: Explicit confirmation from the user before any trade order is submitted
- **Trading_212_Ticker**: The broker-specific instrument identifier used by Trading 212 (e.g. "AAPL_US_EQ", "VWRL_EQ"), distinct from standard exchange tickers; must be resolved from the /instruments endpoint
- **Idempotency_Key**: A unique identifier attached to each order submission to detect and prevent duplicate order creation, necessary because the Trading 212 API is not idempotent
- **Rate_Limiter**: The component that throttles outbound API requests to comply with Trading 212's per-endpoint rate limits
- **Demo_Environment**: The Trading 212 paper trading environment accessed via https://demo.trading212.com/api/v0
- **Live_Environment**: The Trading 212 live trading environment accessed via https://live.trading212.com/api/v0
- **AWS_Infrastructure**: The cloud hosting environment on Amazon Web Services comprising Lambda, API Gateway, DynamoDB, S3, CloudFront, EventBridge, CloudWatch, Cognito, and Secrets Manager
- **API_Gateway**: The AWS API Gateway service exposing the REST API for the Web_Dashboard to communicate with the backend Agent
- **Web_Dashboard**: The React single-page application hosted on S3 and served via CloudFront that provides the user interface for portfolio overview, recommendations management, market trends, performance history, and agent activity
- **Cognito_User_Pool**: The AWS Cognito User Pool providing user authentication, JWT token issuance, and login/logout/password-reset flows
- **JWT_Authorizer**: The API Gateway authorizer that validates Cognito-issued JSON Web Tokens on every API request
- **EventBridge_Scheduler**: The AWS EventBridge rule that triggers scheduled Agent analysis runs (e.g. daily at market open)
- **Secrets_Manager**: The AWS Secrets Manager service used to store and retrieve API keys and credentials in production environments
- **CloudWatch_Logger**: The AWS CloudWatch Logs service used for logging and monitoring Agent execution runs
- **Static_Frontend_Bucket**: The S3 bucket configured for static website hosting that stores the compiled Web_Dashboard assets
- **CloudFront_Distribution**: The AWS CloudFront CDN distribution serving the Static_Frontend_Bucket with HTTPS and caching

## Requirements

### Requirement 1: Fetch Market Data

**User Story:** As a solo investor, I want the agent to fetch current and historical market data for allowed securities from UK-focused data sources, so that I can base decisions on accurate, up-to-date information relevant to the London Stock Exchange and US markets.

#### Acceptance Criteria

1. WHEN a ticker symbol for an Allowed_Security is provided, THE Market_Data_Service SHALL retrieve daily price history from yfinance for at least the past 3 years, or all available daily price history if the security has been listed for fewer than 3 years, using the LSE suffix format (e.g. "VWRL.L", "HSBA.L") for UK-listed securities and standard tickers (e.g. "AAPL", "MSFT") for US-listed securities
2. WHEN a ticker symbol for an Allowed_Security is provided, THE Market_Data_Service SHALL retrieve fundamental data including price-to-earnings ratio, dividend yield, and market capitalisation from yfinance as the primary source, falling back to Alpha Vantage if yfinance returns incomplete data, and returning a null value for any individual field that is not available from either source
3. WHILE using Alpha Vantage as a data source, THE Market_Data_Service SHALL limit requests to no more than 25 per calendar day to remain within the free tier allocation
4. IF the Market_Data_Service cannot retrieve data for a requested ticker within 30 seconds, THEN THE Market_Data_Service SHALL return an error message indicating the failure reason and the ticker symbol that was requested
5. IF the Market_Data_Service receives a ticker for a Prohibited_Instrument, THEN THE Market_Data_Service SHALL reject the request and return an error indicating the instrument is not allowed
6. WHEN a ticker symbol is provided that does not match any known security, THE Market_Data_Service SHALL return an error message indicating the ticker symbol is unrecognised

### Requirement 2: Analyse Investment Opportunities

**User Story:** As a solo investor, I want the agent to evaluate each opportunity against quality, valuation, trend, and risk criteria, so that I receive a structured assessment before making decisions.

#### Acceptance Criteria

1. WHEN market data is available for a ticker, THE Analysis_Engine SHALL assess business quality by scoring revenue growth rate over the trailing 3 years, net profit margin, and return on equity, producing a quality sub-score between 1 and 100
2. WHEN market data is available for a ticker, THE Analysis_Engine SHALL assess valuation by comparing current P/E and P/S ratios to their 5-year historical averages and sector peer medians, producing a valuation sub-score between 1 and 100
3. WHEN market data is available for a ticker, THE Analysis_Engine SHALL assess price trend using 50-day and 200-day moving averages and 14-period relative strength index, producing a trend sub-score between 1 and 100
4. WHEN market data is available for a ticker, THE Analysis_Engine SHALL assess downside risk by estimating maximum drawdown from current levels based on historical drawdowns over the trailing 5 years, producing a risk sub-score between 1 and 100
5. WHEN market data is available for a ticker, THE Analysis_Engine SHALL estimate 3-year upside potential as a percentage return derived from the quality and valuation assessments
6. WHEN all five assessments are complete, THE Analysis_Engine SHALL produce a Conviction_Score between 1 and 100 as a weighted combination of the quality, valuation, trend, risk, and upside sub-scores
7. IF market data for a ticker is missing one or more data fields required by any assessment, THEN THE Analysis_Engine SHALL skip the affected assessment, exclude it from the Conviction_Score weighting, and include a notice identifying which assessments were unavailable and why
8. WHEN all five assessments are complete, THE Analysis_Engine SHALL return a structured result containing the ticker symbol, each sub-score with its label, the overall Conviction_Score, and a timestamp of when the analysis was performed

### Requirement 3: Enforce Position Sizing and Risk Rules

**User Story:** As a solo investor, I want the system to enforce strict position sizing rules, so that I avoid catastrophic losses and maintain liquidity.

#### Acceptance Criteria

1. THE Risk_Engine SHALL reject any recommendation where the proposed position value exceeds 50% of total account value, where total account value is defined as the sum of available cash and the current market value of all open positions
2. THE Risk_Engine SHALL reject any recommendation that would reduce available cash below 10% of total account value after the proposed purchase cost and associated fees are deducted
3. THE Risk_Engine SHALL reject any recommendation that would result in more than 3 simultaneous open positions, where each distinct asset symbol counts as one position regardless of how many times it has been purchased
4. THE Risk_Engine SHALL reject any recommendation where the Fee_Ratio exceeds 1% of the proposed position value
5. WHEN the Risk_Engine rejects a recommendation, THE Risk_Engine SHALL log the rejection reason to the Recommendation_Store including which rule was violated and the computed values that triggered the violation
6. WHEN the Risk_Engine rejects a recommendation, THE Risk_Engine SHALL indicate to the user that the recommendation was not actioned and identify which risk rule was violated
7. IF a recommendation violates multiple risk rules simultaneously, THEN THE Risk_Engine SHALL evaluate all rules and log each individual violation before rejecting the recommendation

### Requirement 4: Generate Trade Recommendations

**User Story:** As a solo investor, I want the agent to produce clear, structured recommendations with all relevant context, so that I can make informed approval decisions.

#### Acceptance Criteria

1. WHEN the Analysis_Engine completes assessment and the Risk_Engine approves, THE Agent SHALL generate a recommendation containing: ticker, company name, investment thesis (maximum 500 characters), identified risks (at least 1, maximum 5), Conviction_Score (integer from 0 to 100), suggested allocation in GBP (between £0.01 and the available portfolio balance), expected holding period expressed in whole months (minimum 1 month), and action (Buy, Hold, Sell, or Wait)
2. IF the highest Conviction_Score across all assessed opportunities is below 60, THEN THE Agent SHALL generate a recommendation with action set to "WAIT IN CASH" and suggested allocation of £0.00
3. THE Agent SHALL set the expected holding period to a minimum of 12 months for any Buy recommendation, to reflect a long-term compounding philosophy over frequent trading
4. THE Agent SHALL express suggested allocations using fractional share quantities with up to 4 decimal places of precision to enable investment of amounts as small as £0.01
5. WHEN the Agent generates a recommendation, THE Agent SHALL include all required fields with non-empty values before presenting the recommendation for human approval

### Requirement 5: Require Human Approval

**User Story:** As a solo investor, I want every trade recommendation to require my explicit approval, so that no orders are placed without my consent.

#### Acceptance Criteria

1. THE Agent SHALL present each recommendation to the user — including the ticker symbol, recommended action, quantity, and estimated cost — and wait for explicit Human_Approval before submitting any trade order
2. THE Agent SHALL NOT submit any trade order without receiving Human_Approval
3. WHEN the user rejects a recommendation, THE Agent SHALL log the rejection to the Recommendation_Store and take no further action on that recommendation
4. WHEN the user approves a recommendation, THE Agent SHALL log the approval to the Recommendation_Store and proceed to submit the corresponding trade order
5. IF the user has not responded to a recommendation within 60 minutes, THEN THE Agent SHALL mark the recommendation as expired in the Recommendation_Store, not submit any trade order, and require a new recommendation cycle before any order can be placed

### Requirement 6: Persist Recommendations and Track Performance

**User Story:** As a solo investor, I want every recommendation logged to a database with performance tracking, so that I can evaluate the agent's track record over time.

#### Acceptance Criteria

1. WHEN a recommendation is generated, THE Recommendation_Store SHALL persist the full recommendation details including timestamp, ticker, action, Conviction_Score, suggested allocation, and thesis within 5 seconds of generation
2. WHEN a recommendation is approved or rejected, THE Recommendation_Store SHALL update the record with the decision and decision timestamp, and SHALL record the market price of the ticker at the time of approval as the entry price for the Paper_Trade
3. WHEN a recommendation is approved, THE Recommendation_Store SHALL create a Paper_Trade record with entry price set to the ticker's market price at the time of approval, and unrealised gain or loss calculated against the current price updated at least once every 24 hours
4. WHEN requested by the user, THE Recommendation_Store SHALL produce a performance summary showing total return across all closed Paper_Trades, win rate defined as the percentage of closed Paper_Trades with a gain greater than zero, and average holding period of closed Paper_Trades measured in calendar days
5. IF a Paper_Trade has no price update within 48 hours, THEN THE Recommendation_Store SHALL flag the Paper_Trade as stale in the performance summary

### Requirement 7: Restrict to Allowed Instruments

**User Story:** As a solo investor, I want the system to only analyse and recommend allowed investment types, so that I stay within my risk tolerance and avoid speculative instruments.

#### Acceptance Criteria

1. THE Agent SHALL only generate recommendations for securities classified into one of the following allowed categories: broad market ETF, large-cap stock (US), large-cap stock (UK), high-quality growth stock, dividend stock, or cash
2. IF a user requests analysis of a Prohibited_Instrument (margin, leverage, options, CFDs, futures, short selling, cryptocurrency, penny stocks, illiquid securities, or leveraged ETFs), THEN THE Agent SHALL decline the request and inform the user which instrument type was identified and that it is not permitted
3. THE Agent SHALL classify a security as large-cap if its market capitalisation is at least $10 billion USD (US stocks) or £10 billion GBP (UK stocks)
4. IF a security's underlying asset, tracking index, or strategy involves a prohibited instrument (such as an ETF tracking cryptocurrency or a leveraged index), THEN THE Agent SHALL classify that security as a Prohibited_Instrument regardless of its wrapper type
5. IF a security cannot be classified into any of the allowed categories, THEN THE Agent SHALL treat it as a Prohibited_Instrument and decline to recommend it, informing the user that the security does not fall within the permitted investment types

### Requirement 8: Support Phased Deployment via Trading 212 Environments

**User Story:** As a solo investor, I want to paper trade using the Trading 212 demo environment for several months before switching to the live environment, so that I can validate the agent's recommendations without risking real capital.

#### Acceptance Criteria

1. THE Agent SHALL operate against the Trading 212 Demo_Environment (https://demo.trading212.com/api/v0) by default, logging each recommendation and simulated execution with the ticker symbol, action, quantity, simulated fill price, and timestamp
2. WHILE operating against the Demo_Environment, WHEN Human_Approval is received for a recommendation, THE Broker_Client SHALL submit the order to the Trading 212 demo API and record the fill price returned by the API as the simulated execution price
3. WHERE live trading is enabled, THE Agent SHALL require explicit user confirmation before transitioning from the Demo_Environment to the Live_Environment (https://live.trading212.com/api/v0)
4. WHERE live trading is enabled, THE Broker_Client SHALL connect to the Trading 212 Live_Environment and submit approved orders within 30 seconds of Human_Approval
5. WHERE live trading is enabled, IF the broker returns an error response or the order is rejected, THEN THE Agent SHALL notify the user with the error message returned by Trading 212 and remain in a safe state without executing the trade
6. THE Agent SHALL use the same Broker_Client implementation for both Demo_Environment and Live_Environment, differing only in the base URL used for API requests

### Requirement 9: Provide AI-Powered Analysis via OpenAI

**User Story:** As a solo investor, I want the agent to use OpenAI's language model to synthesise data into readable investment theses and risk assessments, so that recommendations are clear and well-reasoned.

#### Acceptance Criteria

1. WHEN generating a recommendation, THE Agent SHALL use the OpenAI API to produce an investment thesis between 100 and 500 words that contains at minimum a summary statement, supporting data points drawn from market data, fundamental metrics, and technical indicators, and a directional conclusion (buy, hold, or sell)
2. WHEN generating a recommendation, THE Agent SHALL use the OpenAI API to produce at least 2 distinct risks for the opportunity, where each risk references at least one underlying data point
3. IF the OpenAI API does not respond within 30 seconds or returns an error, THEN THE Agent SHALL fall back to a template-based output that includes the same sections as the AI-generated thesis (summary, supporting data points, risks, and directional conclusion) populated with available quantitative data
4. THE Agent SHALL include the quantitative data values used to generate the narrative (price, volume, P/E ratio, moving averages, and any other metrics consumed) alongside the AI-generated or template-based output so the user can independently verify claims
5. IF the fallback template-based output is used, THEN THE Agent SHALL indicate to the user that the output was generated without AI synthesis

### Requirement 10: Configuration and Environment Management

**User Story:** As a solo investor, I want API keys and configuration stored securely and separately from code, so that credentials are protected and settings are easy to change.

#### Acceptance Criteria

1. WHILE running in local development mode, THE Agent SHALL load API keys (OpenAI, Alpha Vantage, Trading 212 API Key, Trading 212 API Secret) from environment variables using python-dotenv; WHILE running in production (AWS), THE Agent SHALL load the same API keys from Secrets_Manager
2. THE Agent SHALL NOT store API keys or credentials in source code or version-controlled files
3. THE Agent SHALL provide a .env.example file that lists all required environment variable names (OPENAI_API_KEY, ALPHA_VANTAGE_API_KEY, TRADING212_API_KEY, TRADING212_API_SECRET, TRADING212_ENVIRONMENT) without containing actual secret values
4. THE Agent SHALL load configurable parameters (cash reserve percentage, maximum position percentage, maximum positions count, minimum conviction threshold) from a configuration file, using the following defaults when a parameter is absent: cash reserve percentage 10%, maximum position percentage 50%, maximum positions count 3, minimum conviction threshold 60
5. IF a required API key is missing at startup, THEN THE Agent SHALL exit with a non-zero exit code and an error message that includes the name of the missing environment variable
6. IF the configuration file is missing or contains a non-parseable value, THEN THE Agent SHALL exit with a non-zero exit code and an error message identifying the file path and the invalid parameter name
7. IF a configurable parameter value is outside its valid range (cash reserve percentage 0–100, maximum position percentage 0–100, maximum positions count 1–100, minimum conviction threshold 0–100), THEN THE Agent SHALL exit with a non-zero exit code and an error message identifying the parameter and its acceptable range
8. THE Agent SHALL determine the active Trading 212 environment (demo or live) from the TRADING212_ENVIRONMENT variable, defaulting to "demo" if the variable is absent
9. WHILE running in production (AWS), THE Agent SHALL detect the execution environment via the presence of the AWS_LAMBDA_FUNCTION_NAME or ECS_CONTAINER_METADATA_URI environment variable and use Secrets_Manager as the credential source without requiring python-dotenv

### Requirement 11: Resolve Trading 212 Ticker Format

**User Story:** As a solo investor, I want the agent to automatically resolve standard ticker symbols to Trading 212's internal instrument identifiers, so that orders are submitted with the correct ticker format.

#### Acceptance Criteria

1. WHEN the Agent starts, THE Broker_Client SHALL fetch the full instrument list from the Trading 212 /equity/metadata/instruments endpoint and cache the result in memory
2. WHEN a standard ticker symbol (e.g. "AAPL", "VWRL.L") is used in a recommendation, THE Broker_Client SHALL resolve it to the corresponding Trading_212_Ticker (e.g. "AAPL_US_EQ", "VWRL_EQ") by matching against the cached instrument list
3. IF a standard ticker cannot be resolved to a Trading_212_Ticker, THEN THE Broker_Client SHALL return an error indicating the instrument is not available on Trading 212 and the recommendation SHALL NOT proceed to order submission
4. THE Broker_Client SHALL refresh the cached instrument list at most once every 24 hours to account for newly listed or delisted instruments
5. WHEN the instrument list cache is older than 24 hours, THE Broker_Client SHALL refresh the cache before resolving any ticker, and IF the refresh fails, THEN THE Broker_Client SHALL continue using the stale cache and log a warning

### Requirement 12: Enforce Trading 212 API Rate Limits

**User Story:** As a solo investor, I want the agent to respect Trading 212's per-endpoint rate limits, so that API requests are not throttled or rejected.

#### Acceptance Criteria

1. THE Rate_Limiter SHALL enforce a maximum of 50 requests per minute for market order submissions and order cancellations
2. THE Rate_Limiter SHALL enforce a maximum of 1 request per 2 seconds for limit order, stop order, and stop-limit order submissions
3. THE Rate_Limiter SHALL enforce a maximum of 1 request per 5 seconds for fetching pending orders
4. THE Rate_Limiter SHALL enforce a maximum of 1 request per 1 second for fetching a single order by ID
5. WHEN a request would exceed the rate limit for its endpoint, THE Rate_Limiter SHALL queue the request and delay execution until the rate limit window allows it, rather than dropping or rejecting the request
6. IF the Trading 212 API returns an HTTP 429 (Too Many Requests) response, THEN THE Rate_Limiter SHALL wait for the duration specified in the Retry-After header (or 60 seconds if no header is present) before retrying the request

### Requirement 13: Handle Trading 212 Order Conventions

**User Story:** As a solo investor, I want the agent to correctly format orders using Trading 212's conventions (negative quantity for sells, GBP currency, quantity-based strategy), so that orders execute as intended.

#### Acceptance Criteria

1. WHEN submitting a Buy order, THE Broker_Client SHALL send a positive quantity value representing the number of shares (or fractional shares) to purchase
2. WHEN submitting a Sell order, THE Broker_Client SHALL send a negative quantity value representing the number of shares (or fractional shares) to sell
3. THE Broker_Client SHALL submit all orders using the QUANTITY strategy, as value-based orders are not supported by the Trading 212 API
4. THE Broker_Client SHALL set timeValidity to "GOOD_TILL_CANCEL" for all limit, stop, and stop-limit orders unless the user explicitly specifies "DAY" validity
5. THE Broker_Client SHALL only submit orders denominated in GBP, as the account operates in a single primary currency
6. THE Broker_Client SHALL support fractional share quantities with precision up to 4 decimal places in order submissions

### Requirement 14: Prevent Duplicate Orders (Non-Idempotency Protection)

**User Story:** As a solo investor, I want the agent to prevent duplicate orders caused by retries or network issues, so that I do not accidentally buy or sell more than intended.

#### Acceptance Criteria

1. WHEN submitting an order to Trading 212, THE Broker_Client SHALL generate a unique Idempotency_Key for each order intent and persist it to the Recommendation_Store before sending the API request
2. IF a network timeout or ambiguous error occurs during order submission, THEN THE Broker_Client SHALL NOT retry the request automatically; instead it SHALL query the GET /equity/orders endpoint to check whether the order was created
3. IF the order is found in pending orders after an ambiguous failure, THEN THE Broker_Client SHALL record the order as successfully submitted and not send a duplicate request
4. IF the order is not found in pending orders after an ambiguous failure, THEN THE Broker_Client SHALL notify the user of the ambiguous state and require explicit Human_Approval before retrying submission
5. THE Broker_Client SHALL reject any attempt to submit an order if an Idempotency_Key for the same recommendation has already been marked as submitted in the Recommendation_Store
6. THE Broker_Client SHALL enforce a maximum of 50 pending orders per ticker per account, rejecting any order submission that would exceed this limit and notifying the user

### Requirement 15: AWS Cloud Infrastructure

**User Story:** As a solo investor, I want the agent hosted on AWS with managed infrastructure, so that the system runs reliably without requiring my local machine to be online and scales with my usage.

#### Acceptance Criteria

1. THE AWS_Infrastructure SHALL host the Agent backend using AWS Lambda for scheduled analysis runs that complete within 15 minutes, or Amazon ECS for analysis tasks that require longer execution times
2. THE AWS_Infrastructure SHALL expose a REST API via API_Gateway for the Web_Dashboard to communicate with the backend services
3. THE AWS_Infrastructure SHALL use DynamoDB or RDS (PostgreSQL) as the backing store for the Recommendation_Store, replacing the local SQLAlchemy SQLite database used in development
4. THE AWS_Infrastructure SHALL be defined and deployed using Infrastructure as Code (AWS CDK or CloudFormation), with all resources defined in version-controlled templates
5. THE AWS_Infrastructure SHALL use a Static_Frontend_Bucket (S3) for hosting the compiled Web_Dashboard assets
6. THE CloudWatch_Logger SHALL capture all Agent execution logs including analysis results, recommendation generation events, errors, and warnings for each Agent run
7. THE EventBridge_Scheduler SHALL trigger Agent analysis runs on a configurable schedule (defaulting to 3 times per trading day on weekdays: 08:00 UTC, 12:00 UTC, and 15:00 UTC)
8. THE Secrets_Manager SHALL store all API keys (Trading 212 API Key, Trading 212 API Secret, OpenAI API Key, Alpha Vantage API Key) and the Agent SHALL retrieve them at runtime without persisting secrets to disk or environment files in production
9. IF an AWS service (Lambda, DynamoDB, API Gateway) returns a transient error (HTTP 5xx or throttling), THEN THE AWS_Infrastructure SHALL retry the operation up to 3 times with exponential backoff before reporting the failure

### Requirement 16: Authentication with AWS Cognito

**User Story:** As a solo investor, I want secure login to the dashboard using AWS Cognito, so that only I can view my portfolio and approve recommendations.

#### Acceptance Criteria

1. THE Cognito_User_Pool SHALL be provisioned with a single user account for the solo investor, with the architecture supporting additional user accounts in future without structural changes
2. THE Cognito_User_Pool SHALL issue JWT access tokens and ID tokens upon successful authentication with a configurable token expiry (defaulting to 1 hour for access tokens and 30 days for refresh tokens)
3. THE JWT_Authorizer SHALL validate Cognito-issued JWT tokens on every API_Gateway request, rejecting requests with missing, expired, or invalid tokens with an HTTP 401 response
4. THE Cognito_User_Pool SHALL support login, logout, and password reset flows either via the Cognito Hosted UI or a custom login page integrated into the Web_Dashboard
5. IF a user provides invalid credentials 5 times consecutively, THEN THE Cognito_User_Pool SHALL temporarily lock the account for 15 minutes before allowing further login attempts
6. THE Web_Dashboard SHALL store authentication tokens securely in memory or secure browser storage and SHALL NOT persist tokens in localStorage without encryption
7. WHEN a user's access token expires, THE Web_Dashboard SHALL use the refresh token to obtain a new access token without requiring the user to re-enter credentials

### Requirement 17: Web Dashboard Frontend

**User Story:** As a solo investor, I want a web-based dashboard to view my portfolio, approve recommendations, visualise market trends, and review performance, so that I can manage my investments from any device with a browser.

#### Acceptance Criteria

1. THE Web_Dashboard SHALL be a React or Next.js single-page application served via CloudFront_Distribution with HTTPS enabled
2. THE Web_Dashboard SHALL require successful Cognito authentication before displaying any portfolio data or allowing any actions
3. THE Web_Dashboard SHALL display a Portfolio Overview page showing current positions (ticker, quantity, current price, current value), total portfolio value, available cash balance, profit or loss per position, and overall return percentage
4. THE Web_Dashboard SHALL display a Recommendations page showing pending recommendations awaiting approval, with the ability to approve or reject each recommendation directly from the dashboard
5. THE Web_Dashboard SHALL display a Market Trends page showing interactive price charts with 50-day and 200-day moving averages, 14-period RSI, and sector performance for each security on the user's watchlist, rendered using a charting library (Recharts, Chart.js, or equivalent)
6. THE Web_Dashboard SHALL display a Performance History page showing historical track record including total return over time, win rate, and return percentage as time-series charts
7. THE Web_Dashboard SHALL display an Agent Activity page showing a chronological log of Agent runs including timestamps, tickers analysed, decisions made, and any errors encountered
8. THE Web_Dashboard SHALL refresh data at least every 60 seconds while the user is viewing the dashboard, or provide a manual refresh control
9. THE Web_Dashboard SHALL be mobile-responsive, rendering usable layouts on viewports as narrow as 375 pixels wide
10. IF the API returns an error or is unreachable, THEN THE Web_Dashboard SHALL display a user-friendly error message and retain the last successfully loaded data until a successful refresh occurs

### Requirement 18: REST API Layer

**User Story:** As a solo investor, I want a well-defined REST API between the dashboard and backend, so that the frontend and backend can evolve independently and all data access is secure and structured.

#### Acceptance Criteria

1. THE API_Gateway SHALL expose the following endpoints: GET /portfolio, GET /recommendations, POST /recommendations/{id}/approve, POST /recommendations/{id}/reject, GET /performance, GET /market-trends/{ticker}, and GET /agent-activity
2. THE API_Gateway SHALL protect all endpoints with the JWT_Authorizer, returning HTTP 401 for unauthenticated requests and HTTP 403 for requests with insufficient permissions
3. WHEN a GET /portfolio request is received, THE API_Gateway SHALL return the current positions (ticker, quantity, current price, current value, unrealised profit or loss), total portfolio value, and available cash balance
4. WHEN a GET /recommendations request is received, THE API_Gateway SHALL return all recommendations with their current status (pending, approved, rejected, expired), sorted by creation timestamp descending
5. WHEN a POST /recommendations/{id}/approve request is received, THE API_Gateway SHALL update the recommendation status to approved, trigger order submission via the Broker_Client, and return the updated recommendation
6. WHEN a POST /recommendations/{id}/reject request is received, THE API_Gateway SHALL update the recommendation status to rejected and return the updated recommendation
7. WHEN a GET /performance request is received, THE API_Gateway SHALL return summary statistics including total return, win rate, average holding period, and number of closed trades
8. WHEN a GET /market-trends/{ticker} request is received, THE API_Gateway SHALL return historical price data, 50-day and 200-day moving averages, 14-period RSI values, and sector performance data for the specified ticker
9. WHEN a GET /agent-activity request is received, THE API_Gateway SHALL return a paginated list of Agent run records including timestamp, tickers analysed, recommendations generated, and any errors
10. THE API_Gateway SHALL configure CORS to allow requests only from the CloudFront_Distribution domain serving the Web_Dashboard
11. IF a request references a recommendation ID that does not exist, THEN THE API_Gateway SHALL return HTTP 404 with an error message identifying the missing resource

### Requirement 19: Scheduled Agent Execution

**User Story:** As a solo investor, I want the agent to run automatically on a schedule, so that I receive fresh recommendations without having to manually trigger analysis.

#### Acceptance Criteria

1. THE EventBridge_Scheduler SHALL trigger the Agent analysis task on a configurable cron schedule, defaulting to 3 times per trading day on weekdays: 08:00 UTC (before London Stock Exchange opens), 12:00 UTC (midday, coinciding with US market opening), and 15:00 UTC (afternoon, before US market close approaches)
2. WHEN triggered by the EventBridge_Scheduler, THE Agent SHALL analyse all securities on the user's watchlist, generate recommendations for any opportunities meeting the minimum Conviction_Score threshold, and store them in the Recommendation_Store with status "pending"
3. WHEN one or more new recommendations are generated during a scheduled run, THE Web_Dashboard SHALL display the new pending recommendations on the Recommendations page within 60 seconds of generation; THE Market_Data_Service SHALL distribute the Alpha Vantage 25 requests per day limit across all scheduled runs (approximately 8 tickers per run if the watchlist exceeds 8 securities), prioritising tickers not yet refreshed that day
4. THE CloudWatch_Logger SHALL record the start time, end time, number of securities analysed, number of recommendations generated, and any errors for each scheduled Agent run
5. IF a scheduled Agent run fails to complete (Lambda timeout, runtime error, or infrastructure failure), THEN THE CloudWatch_Logger SHALL emit a CloudWatch Alarm and the failure SHALL be visible on the Agent Activity page of the Web_Dashboard
6. THE EventBridge_Scheduler schedule SHALL be configurable by updating the Infrastructure as Code template, supporting cron expressions for any desired frequency (daily, multiple times per day, or specific days of the week)
7. WHEN a scheduled run completes and new recommendations are available, THE Agent SHALL mark the recommendations as awaiting Human_Approval on the Web_Dashboard; no trade orders SHALL be submitted without explicit approval via the dashboard
