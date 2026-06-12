# Requirements Document

## Introduction

The Market Scanner feature extends the AI Stock Trading Agent with automatic discovery of new investment opportunities from the broader market. Rather than relying solely on a manually-curated watchlist, the scanner proactively screens FTSE 100, S&P 500 constituents, and popular UK/US ETFs for opportunities that meet configurable criteria. Stocks and ETFs passing initial screening proceed to full analysis via the existing AnalysisEngine. The watchlist is dynamically managed — tickers are auto-added when they score well and auto-removed when they consistently underperform — while respecting user overrides and existing allowed/prohibited instrument rules. The scanner integrates into the existing scheduled analysis pipeline, stores configuration in DynamoDB, and surfaces results on the Web Dashboard.

## Glossary

- **Market_Scanner**: The component responsible for discovering new investment opportunities by screening a broad universe of tradeable instruments against configurable filtering criteria
- **Market_Universe**: The complete set of tradeable instruments available for screening, sourced from the Trading 212 /equity/metadata/instruments endpoint and filtered to FTSE 100 constituents, S&P 500 constituents, and popular UK/US ETFs
- **Screening_Criteria**: A set of configurable filters (market capitalisation threshold, minimum daily volume, sector filter, price movement filter) used to quickly eliminate instruments before full analysis
- **Screening_Pass**: An instrument that satisfies all active Screening_Criteria filters and is eligible for full analysis by the Analysis_Engine
- **Discovery_History**: A persistent log of instruments discovered by the Market_Scanner, recording when each ticker was discovered, why it was added to or removed from the watchlist, and the screening scores at the time
- **Watchlist**: The list of ticker symbols that the scheduled analysis cycle processes for full Analysis_Engine evaluation
- **Auto_Add_Threshold**: A configurable Conviction_Score threshold (default 50) above which a Screening_Pass ticker is automatically added to the Watchlist
- **Auto_Remove_Threshold**: A configurable Conviction_Score threshold (default 40) below which a ticker is considered for automatic removal from the Watchlist
- **Consecutive_Removal_Count**: The number of consecutive analysis runs a ticker must score below the Auto_Remove_Threshold before automatic removal (default 5)
- **Pinned_Ticker**: A ticker that the user has manually marked to prevent automatic removal from the Watchlist
- **Blocked_Ticker**: A ticker that the user has manually marked to prevent automatic addition to the Watchlist
- **Maximum_Watchlist_Size**: The configurable upper limit on the number of tickers in the Watchlist (default 20), designed to keep full analysis within Lambda timeout constraints
- **Scanner_Configuration**: The set of parameters governing Market_Scanner behaviour, stored in the DynamoDB Configuration table (screening thresholds, sectors, maximum watchlist size, market cap minimum, volume minimum, price movement parameters)

## Requirements

### Requirement 1: Scan Broader Market Universe

**User Story:** As a solo investor, I want the agent to proactively scan the broader market for investment opportunities, so that I can discover promising stocks and ETFs beyond my manually-curated watchlist.

#### Acceptance Criteria

1. WHEN a scheduled scan is triggered, THE Market_Scanner SHALL retrieve the full list of tradeable instruments from the Trading 212 /equity/metadata/instruments endpoint and filter it to instruments belonging to the FTSE 100 index, S&P 500 index, or classified as popular UK/US ETFs
2. WHEN constructing the Market_Universe, THE Market_Scanner SHALL exclude any instrument classified as a Prohibited_Instrument by the existing InstrumentClassifier
3. WHEN constructing the Market_Universe, THE Market_Scanner SHALL exclude any ticker currently held as an open position in the Portfolio
4. WHEN constructing the Market_Universe, THE Market_Scanner SHALL exclude any ticker that has an active pending recommendation (status: pending) in the Recommendation_Store
5. WHEN constructing the Market_Universe, THE Market_Scanner SHALL exclude any ticker marked as a Blocked_Ticker by the user
6. THE Market_Scanner SHALL run as part of the existing EventBridge_Scheduler cycle (weekdays at 08:00, 12:00, and 15:00 UTC) or as a separate scheduled job configurable independently of the main analysis schedule

### Requirement 2: Apply Screening Criteria

**User Story:** As a solo investor, I want the scanner to apply fast, inexpensive filters before running full analysis, so that expensive API calls and compute time are only spent on promising candidates.

#### Acceptance Criteria

1. WHEN screening instruments from the Market_Universe, THE Market_Scanner SHALL filter by market capitalisation, retaining only instruments with market capitalisation at or above a configurable threshold (default: $10 billion USD for US stocks, £10 billion GBP for UK stocks)
2. WHEN screening instruments from the Market_Universe, THE Market_Scanner SHALL filter by average daily trading volume, retaining only instruments with a 20-day average daily volume at or above a configurable minimum (default: 500,000 shares)
3. WHERE sector filtering is enabled, THE Market_Scanner SHALL retain only instruments belonging to one or more user-configured sectors
4. WHEN screening instruments from the Market_Universe, THE Market_Scanner SHALL apply a price movement filter, retaining instruments whose price has declined by more than a configurable percentage over a configurable period (default: declined more than 5% in the last 10 trading days) OR gained by more than a configurable percentage over a configurable period (default: gained more than 8% in the last 10 trading days)
5. THE Market_Scanner SHALL retrieve screening data (price, volume, market capitalisation) exclusively from yfinance, without consuming Alpha Vantage API quota
6. WHEN an instrument fails any single screening filter, THE Market_Scanner SHALL exclude it from further processing for that scan cycle
7. IF yfinance returns incomplete or missing data for an instrument during screening, THEN THE Market_Scanner SHALL exclude that instrument from the current scan cycle and log a warning identifying the ticker and the missing data field

### Requirement 3: Manage Watchlist Automatically

**User Story:** As a solo investor, I want the watchlist to grow and shrink automatically based on scanner results and analysis scores, so that the analysis cycle always focuses on the most promising opportunities without manual curation.

#### Acceptance Criteria

1. WHEN an instrument passes all Screening_Criteria and its subsequent Conviction_Score from the Analysis_Engine is at or above the Auto_Add_Threshold, THE Market_Scanner SHALL add the ticker to the Watchlist
2. WHEN adding a ticker to the Watchlist would exceed the Maximum_Watchlist_Size, THE Market_Scanner SHALL not add the ticker and SHALL log a notice indicating the watchlist is at capacity
3. WHEN a ticker on the Watchlist scores below the Auto_Remove_Threshold for the number of consecutive analysis runs specified by the Consecutive_Removal_Count, THE Market_Scanner SHALL remove the ticker from the Watchlist
4. WHILE a ticker is marked as a Pinned_Ticker, THE Market_Scanner SHALL not automatically remove it from the Watchlist regardless of its Conviction_Score
5. WHILE a ticker is marked as a Blocked_Ticker, THE Market_Scanner SHALL not add it to the Watchlist regardless of its Conviction_Score
6. WHEN a ticker is added to or removed from the Watchlist, THE Market_Scanner SHALL create a Discovery_History record containing the ticker symbol, the action taken (added or removed), the timestamp, the Conviction_Score at the time, and the reason for the action
7. THE Market_Scanner SHALL enforce that the Watchlist size does not exceed the Maximum_Watchlist_Size at any point during processing

### Requirement 4: Maintain Discovery History

**User Story:** As a solo investor, I want a complete log of what the scanner discovered and why tickers were added or removed, so that I can audit the agent's discovery decisions over time.

#### Acceptance Criteria

1. WHEN the Market_Scanner completes a scan cycle, THE Market_Scanner SHALL persist a scan summary record containing: the scan timestamp, the number of instruments in the Market_Universe, the number of instruments that passed screening, the number of tickers added to the Watchlist, and the number of tickers removed from the Watchlist
2. WHEN the Market_Scanner adds a ticker to the Watchlist, THE Discovery_History SHALL record the ticker symbol, addition timestamp, the Conviction_Score, and which screening criteria the ticker satisfied
3. WHEN the Market_Scanner removes a ticker from the Watchlist, THE Discovery_History SHALL record the ticker symbol, removal timestamp, the Conviction_Score at removal, the number of consecutive runs below threshold, and the reason (auto-removal or user-initiated)
4. THE Discovery_History SHALL retain records for at least 90 days before allowing TTL-based expiration
5. WHEN a user queries Discovery_History, THE Market_Scanner SHALL return records in reverse chronological order with support for pagination (default page size: 20)

### Requirement 5: Support User Overrides for Watchlist

**User Story:** As a solo investor, I want to pin tickers to prevent auto-removal and block tickers from being auto-added, so that I maintain control over the scanner's behaviour.

#### Acceptance Criteria

1. WHEN a user pins a ticker, THE Market_Scanner SHALL mark the ticker as a Pinned_Ticker in the Configuration table and THE Market_Scanner SHALL not remove that ticker from the Watchlist through automatic processes
2. WHEN a user unpins a ticker, THE Market_Scanner SHALL remove the Pinned_Ticker designation and resume normal auto-removal evaluation for that ticker
3. WHEN a user blocks a ticker, THE Market_Scanner SHALL mark the ticker as a Blocked_Ticker in the Configuration table and THE Market_Scanner SHALL exclude that ticker from the Market_Universe in all subsequent scans
4. WHEN a user unblocks a ticker, THE Market_Scanner SHALL remove the Blocked_Ticker designation and allow the ticker to appear in future scans
5. WHEN a user manually adds a ticker to the Watchlist, THE Market_Scanner SHALL add the ticker regardless of whether it passes Screening_Criteria, provided it is an Allowed_Security and the Watchlist has not reached Maximum_Watchlist_Size
6. WHEN a user manually removes a ticker from the Watchlist, THE Market_Scanner SHALL remove it immediately and log a Discovery_History record with reason "user-initiated"

### Requirement 6: Store Scanner Configuration

**User Story:** As a solo investor, I want scanner settings stored in DynamoDB so that I can adjust screening thresholds without redeploying, and the scanner uses consistent settings across runs.

#### Acceptance Criteria

1. THE Market_Scanner SHALL load all Scanner_Configuration parameters from the DynamoDB Configuration table at the start of each scan cycle
2. THE Market_Scanner SHALL use the following default values when a configuration parameter is absent from the Configuration table: market_cap_min_usd 10000000000, market_cap_min_gbp 10000000000, volume_min 500000, price_drop_pct 5, price_gain_pct 8, price_period_days 10, auto_add_threshold 50, auto_remove_threshold 40, consecutive_removal_count 5, max_watchlist_size 20, sector_filter_enabled false, sectors empty list
3. IF a Scanner_Configuration parameter value is outside its valid range, THEN THE Market_Scanner SHALL log an error identifying the invalid parameter and its acceptable range and SHALL use the default value for that parameter instead of halting execution
4. WHEN a user updates a Scanner_Configuration parameter via the API, THE Market_Scanner SHALL use the updated value from the next scan cycle onward
5. THE Market_Scanner SHALL validate that max_watchlist_size is between 1 and 50, auto_add_threshold is between 1 and 100, auto_remove_threshold is between 1 and 100, consecutive_removal_count is between 1 and 20, volume_min is at least 1, and price_period_days is between 1 and 90

### Requirement 7: Integrate with Existing Analysis Pipeline

**User Story:** As a solo investor, I want scanner discoveries to flow through the same analysis and recommendation pipeline as manually-added tickers, so that all opportunities are evaluated consistently.

#### Acceptance Criteria

1. WHEN a ticker is added to the Watchlist by the Market_Scanner, THE scheduled analysis cycle SHALL include that ticker in its next full analysis run using the existing Analysis_Engine
2. WHEN the Market_Scanner discovers tickers that pass screening, THE Market_Scanner SHALL pass only those tickers that are successfully added to the Watchlist to the Analysis_Engine for full evaluation
3. WHEN a recommendation is generated from a scanner-discovered ticker, THE recommendation SHALL follow the same Human_Approval workflow as recommendations from manually-added tickers
4. WHEN a recommendation is generated from a scanner-discovered ticker, THE Recommendation_Store SHALL include a source field indicating the recommendation originated from the Market_Scanner
5. THE Market_Scanner SHALL complete its screening phase within 5 minutes to fit within the Lambda 15-minute timeout alongside the full analysis of watchlist tickers

### Requirement 8: Display Scanner Results on Dashboard

**User Story:** As a solo investor, I want to see scanner activity on the dashboard, so that I can monitor what the agent is discovering and how the watchlist is evolving.

#### Acceptance Criteria

1. WHEN a scan cycle completes, THE Web_Dashboard SHALL display the scan summary in the Agent Activity page, including: tickers scanned, tickers passing screening, tickers added to Watchlist, and tickers removed from Watchlist
2. THE Web_Dashboard SHALL provide a Scanner section accessible from the navigation that displays the current Watchlist with each ticker's latest Conviction_Score, how it was added (manual or scanner), and whether it is pinned
3. THE Web_Dashboard SHALL display the Discovery_History as a chronological list showing ticker, action (added/removed), date, score, and reason
4. THE Web_Dashboard SHALL display the current Scanner_Configuration values (market cap threshold, volume minimum, price movement parameters, auto-add threshold, auto-remove threshold, max watchlist size)
5. WHEN the API returns scanner data, THE Web_Dashboard SHALL render it within the same authentication and error-handling patterns used by existing dashboard pages (JWT authorisation, error banners, loading states, auto-refresh)

### Requirement 9: Expose Scanner API Endpoints

**User Story:** As a solo investor, I want API endpoints for scanner data and configuration, so that the dashboard can display and update scanner information.

#### Acceptance Criteria

1. THE API_Gateway SHALL expose a GET /scanner/watchlist endpoint that returns the current Watchlist with each ticker's latest Conviction_Score, source (manual or scanner), pinned status, and consecutive low-score count
2. THE API_Gateway SHALL expose a GET /scanner/history endpoint that returns Discovery_History records with pagination support (query parameters: limit, next_token)
3. THE API_Gateway SHALL expose a GET /scanner/config endpoint that returns the current Scanner_Configuration parameter values
4. THE API_Gateway SHALL expose a PUT /scanner/config endpoint that accepts updated Scanner_Configuration parameter values, validates them against acceptable ranges, and persists them to the Configuration table
5. THE API_Gateway SHALL expose a POST /scanner/watchlist/{ticker}/pin endpoint that marks a ticker as pinned and a DELETE /scanner/watchlist/{ticker}/pin endpoint that removes the pin
6. THE API_Gateway SHALL expose a POST /scanner/blocked/{ticker} endpoint that blocks a ticker and a DELETE /scanner/blocked/{ticker} endpoint that unblocks a ticker
7. THE JWT_Authorizer SHALL protect all scanner API endpoints with the same authentication requirements as existing endpoints

### Requirement 10: Respect Data Source Rate Limits

**User Story:** As a solo investor, I want the scanner to respect API rate limits for all data sources, so that the system remains functional and does not get throttled or banned.

#### Acceptance Criteria

1. WHILE screening instruments, THE Market_Scanner SHALL use only yfinance for price, volume, and market capitalisation data, consuming zero Alpha Vantage API quota during the screening phase
2. THE Market_Scanner SHALL implement request pacing for yfinance calls, waiting at least 200 milliseconds between consecutive requests to avoid triggering rate limiting
3. IF yfinance returns an HTTP 429 or connection error during screening, THEN THE Market_Scanner SHALL wait 30 seconds before retrying the request, and SHALL abandon the instrument after 2 failed retries, logging a warning
4. THE Market_Scanner SHALL limit the number of yfinance requests per scan cycle to a configurable maximum (default: 300) to bound execution time and avoid excessive API usage
5. WHEN the Market_Scanner reaches the maximum request limit before completing the full Market_Universe scan, THE Market_Scanner SHALL process remaining instruments in the next scan cycle, maintaining a cursor to resume from where scanning stopped
