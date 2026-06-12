# Requirements Document

## Introduction

The Scanner AI Rationale feature adds an AI-generated screening rationale to each ticker discovered by the Market Scanner. When a ticker passes all screening criteria, the system uses Amazon Bedrock (Claude) to produce a brief plain-English explanation of why the screening criteria flagged it. This rationale is stored alongside the existing `criteria_met` field in the DiscoveryHistory record, making it available in the dashboard history and watchlist views. The feature operates inline during the scan cycle, adding approximately 2-3 seconds per passing ticker, and gracefully degrades to a null rationale on Bedrock failure without blocking ticker addition.

## Glossary

- **Rationale_Generator**: The component responsible for invoking Amazon Bedrock to produce AI-generated screening rationale text for a ticker that passes screening criteria
- **AI_Rationale**: A brief plain-English summary (2-4 sentences) explaining why a ticker was flagged by the screening criteria, stored as an optional text field in the DiscoveryHistory record
- **Bedrock_Client**: The Amazon Bedrock runtime client used to invoke the Claude model via IAM authentication for rationale generation
- **Screening_Context**: The data payload sent to the Bedrock_Client containing which screening criteria passed and their associated values (market cap, volume, price movement percentage, sector) for a given ticker
- **DiscoveryHistory_Record**: An existing audit log entry in the DiscoveryHistory DynamoDB table that captures watchlist addition and removal events, now extended with an optional ai_rationale field
- **Market_Scanner**: The component responsible for discovering new investment opportunities by screening instruments against configurable filtering criteria (defined in market-scanner spec)
- **Screening_Criteria**: The set of configurable filters (market capitalisation threshold, minimum daily volume, sector filter, price movement filter) used to screen instruments (defined in market-scanner spec)

## Requirements

### Requirement 1: Generate AI Rationale for Passing Tickers

**User Story:** As a solo investor, I want a plain-English explanation of why the scanner flagged a ticker, so that I can quickly understand the screening result without manually cross-referencing criteria values.

#### Acceptance Criteria

1. WHEN a ticker passes all Screening_Criteria during a scan cycle, THE Rationale_Generator SHALL invoke the Bedrock_Client with the Screening_Context for that ticker to produce an AI_Rationale before the ticker is added to the watchlist
2. THE Rationale_Generator SHALL send the Screening_Context to the Bedrock_Client containing: the ticker symbol, each screening criterion that passed, and the actual measured value for each criterion (market capitalisation value and currency, average daily volume, price change percentage and period, sector if sector filtering is enabled)
3. THE Rationale_Generator SHALL produce an AI_Rationale that is between 2 and 4 sentences in length
4. THE Rationale_Generator SHALL produce an AI_Rationale written in plain English suitable for at-a-glance reading on the dashboard
5. WHEN the Rationale_Generator produces a valid AI_Rationale, THE Market_Scanner SHALL attach the AI_Rationale text to the ticker's DiscoveryHistory_Record before persisting the record

### Requirement 2: Handle Bedrock Failures Gracefully

**User Story:** As a solo investor, I want the scanner to continue working even when the AI rationale service is unavailable, so that ticker discovery is never blocked by a non-critical enrichment step.

#### Acceptance Criteria

1. IF the Bedrock_Client returns an error or times out when generating an AI_Rationale, THEN THE Rationale_Generator SHALL return a null value for the AI_Rationale and THE Market_Scanner SHALL continue processing the ticker normally
2. IF the Bedrock_Client fails, THEN THE Market_Scanner SHALL add the ticker to the watchlist with a null AI_Rationale field in the DiscoveryHistory_Record
3. IF the Bedrock_Client fails, THEN THE Rationale_Generator SHALL log a warning containing the ticker symbol and the error type
4. THE Rationale_Generator SHALL enforce a per-request timeout for Bedrock invocations that keeps the added latency within 2-3 seconds per ticker under normal conditions
5. IF the Bedrock_Client returns an AI_Rationale that is empty or contains only whitespace, THEN THE Rationale_Generator SHALL treat it as a failure and store null

### Requirement 3: Store AI Rationale in DiscoveryHistory

**User Story:** As a solo investor, I want the AI rationale stored in the same audit record as the screening result, so that I have a complete history of why each ticker was flagged without needing to look in a separate location.

#### Acceptance Criteria

1. THE DiscoveryHistory_Record SHALL include an ai_rationale field of type Optional string that stores the generated AI_Rationale text or null when generation fails
2. WHEN a ticker is added to the watchlist by the Market_Scanner, THE DiscoveryHistory_Record SHALL persist the ai_rationale value (text or null) alongside the existing criteria_met field
3. THE ai_rationale field SHALL follow the same 90-day TTL expiration as the parent DiscoveryHistory_Record
4. WHEN a ticker is removed from the watchlist, THE removal DiscoveryHistory_Record SHALL NOT include an ai_rationale field (rationale applies only to addition records)

### Requirement 4: Display AI Rationale on Dashboard

**User Story:** As a solo investor, I want to see the AI rationale on the dashboard when viewing scanner history or the watchlist, so that I can quickly understand why each ticker was flagged.

#### Acceptance Criteria

1. WHEN the Web_Dashboard displays a DiscoveryHistory addition record that has a non-null ai_rationale, THE Web_Dashboard SHALL display the AI_Rationale text alongside the existing criteria_met information
2. WHEN the Web_Dashboard displays a DiscoveryHistory addition record that has a null ai_rationale, THE Web_Dashboard SHALL display the criteria_met information without an AI explanation section
3. WHEN the GET /scanner/history endpoint returns records, THE API response SHALL include the ai_rationale field for addition records (containing the rationale text or null)
4. WHEN the Web_Dashboard displays the watchlist view, THE Web_Dashboard SHALL display the AI_Rationale from the most recent addition record for each scanner-added ticker

### Requirement 5: Authenticate with Amazon Bedrock via IAM

**User Story:** As a solo investor, I want the system to use IAM-based authentication for Bedrock access, so that no additional API keys need to be managed or rotated.

#### Acceptance Criteria

1. THE Bedrock_Client SHALL authenticate with Amazon Bedrock using the Lambda execution role's IAM credentials
2. THE Bedrock_Client SHALL invoke the Claude model through the Amazon Bedrock InvokeModel API
3. THE Bedrock_Client SHALL NOT require any additional API key, secret, or token beyond the IAM role credentials attached to the Lambda execution environment

### Requirement 6: Respect Scan Budget Constraints

**User Story:** As a solo investor, I want the AI rationale generation to fit within the scanner's existing time budget, so that adding rationale generation does not cause the scanner phase to exceed its 5-minute limit.

#### Acceptance Criteria

1. THE Rationale_Generator SHALL add no more than 3 seconds of latency per passing ticker under normal operating conditions
2. WHILE the Market_Scanner is within its 5-minute scan budget, THE Rationale_Generator SHALL generate rationale for each passing ticker inline before adding it to the watchlist
3. IF generating rationale for all passing tickers would cause the Market_Scanner to exceed its 5-minute scan budget, THEN THE Market_Scanner SHALL skip rationale generation for remaining tickers and store null for their ai_rationale fields
4. THE Rationale_Generator SHALL process rationale requests sequentially (one ticker at a time) to maintain predictable latency behaviour within the Lambda execution environment
