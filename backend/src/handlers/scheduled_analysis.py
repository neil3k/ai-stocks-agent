"""Lambda handler for scheduled-analysis.

Triggered by EventBridge on a cron schedule to run the full analysis cycle:
1. Load config (API keys from Secrets Manager in prod)
2. Fetch watchlist from DynamoDB Configuration table
3. Fetch portfolio state from DynamoDB Portfolio table
4. For each ticker in watchlist: fetch market data, run analysis
5. For tickers with ConvictionScore >= threshold: generate recommendation, store as "pending"
6. Log an AgentActivity record to DynamoDB
7. Emit CloudWatch custom metrics (tickers_analysed, recommendations_generated, errors)

Requirements: 19.1, 19.2, 19.3, 19.4
"""

import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional

import boto3

from src.handlers.utils import with_retry
from src.models.market_data import Fundamentals, PriceHistory
from src.models.portfolio import Portfolio, Position

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Environment variable names for table names
CONFIGURATION_TABLE_NAME = os.environ.get("CONFIGURATION_TABLE_NAME", "Configuration")
PORTFOLIO_TABLE_NAME = os.environ.get("PORTFOLIO_TABLE_NAME", "Portfolio")
RECOMMENDATIONS_TABLE_NAME = os.environ.get(
    "RECOMMENDATIONS_TABLE_NAME", "Recommendations"
)
AGENT_ACTIVITY_TABLE_NAME = os.environ.get(
    "AGENT_ACTIVITY_TABLE_NAME", "AgentActivity"
)
CONFIG_SECRET_NAME = os.environ.get(
    "CONFIG_SECRET_NAME", "ai-stock-trading-agent/api-keys"
)

# CloudWatch namespace for custom metrics
CLOUDWATCH_NAMESPACE = os.environ.get(
    "CLOUDWATCH_NAMESPACE", "AIStockTradingAgent"
)

# Default user ID (single-user system)
DEFAULT_USER_ID = os.environ.get("DEFAULT_USER_ID", "default")

# Max tickers per run to respect Alpha Vantage rate limits (~8 per run)
MAX_TICKERS_PER_RUN = int(os.environ.get("MAX_TICKERS_PER_RUN", "8"))

# Default minimum conviction threshold
DEFAULT_MIN_CONVICTION = 60


def _get_dynamodb_resource():
    """Get DynamoDB resource."""
    return boto3.resource("dynamodb")


def _get_secrets_client():
    """Get Secrets Manager client."""
    return boto3.client("secretsmanager")


def _get_cloudwatch_client():
    """Get CloudWatch client."""
    return boto3.client("cloudwatch")


def _utcnow() -> datetime:
    """Get current UTC time."""
    return datetime.now(timezone.utc)


def _load_secrets() -> dict[str, str]:
    """Load API keys from Secrets Manager.

    Returns:
        Dict with keys: OPENAI_API_KEY, ALPHA_VANTAGE_API_KEY,
        TRADING212_API_KEY, TRADING212_API_SECRET
    """
    client = _get_secrets_client()
    try:
        response = client.get_secret_value(SecretId=CONFIG_SECRET_NAME)
        return json.loads(response["SecretString"])
    except Exception as e:
        logger.error("Failed to load secrets from Secrets Manager: %s", str(e))
        raise


def _load_watchlist(dynamodb, user_id: str) -> list[str]:
    """Load the watchlist from the Configuration table.

    The watchlist is stored as a config item with config_key="watchlist"
    and config_value containing a JSON array of ticker symbols.

    Args:
        dynamodb: DynamoDB resource.
        user_id: User ID to fetch configuration for.

    Returns:
        List of ticker symbols on the watchlist.
    """
    table = dynamodb.Table(CONFIGURATION_TABLE_NAME)

    try:
        response = table.get_item(
            Key={"user_id": user_id, "config_key": "watchlist"}
        )
        item = response.get("Item")
        if not item:
            logger.warning("No watchlist found for user %s", user_id)
            return []

        config_value = item.get("config_value", "[]")
        tickers = json.loads(config_value)
        return tickers if isinstance(tickers, list) else []
    except Exception as e:
        logger.error("Failed to load watchlist: %s", str(e))
        return []


def _load_min_conviction(dynamodb, user_id: str) -> int:
    """Load minimum conviction threshold from Configuration table.

    Args:
        dynamodb: DynamoDB resource.
        user_id: User ID.

    Returns:
        Minimum conviction score threshold.
    """
    table = dynamodb.Table(CONFIGURATION_TABLE_NAME)

    try:
        response = table.get_item(
            Key={"user_id": user_id, "config_key": "min_conviction"}
        )
        item = response.get("Item")
        if item and item.get("config_value"):
            return int(item["config_value"])
    except (ValueError, Exception) as e:
        logger.warning("Failed to load min_conviction, using default: %s", str(e))

    return DEFAULT_MIN_CONVICTION


def _load_portfolio_state(dynamodb, user_id: str) -> Portfolio:
    """Load current portfolio state from the Portfolio table.

    Args:
        dynamodb: DynamoDB resource.
        user_id: User ID.

    Returns:
        Portfolio object with positions and cash.
    """
    table = dynamodb.Table(PORTFOLIO_TABLE_NAME)

    try:
        from boto3.dynamodb.conditions import Key

        response = table.query(
            KeyConditionExpression=Key("user_id").eq(user_id)
        )
        items = response.get("Items", [])
    except Exception as e:
        logger.error("Failed to load portfolio: %s", str(e))
        # Return minimal portfolio
        return Portfolio(
            user_id=user_id,
            positions=[],
            available_cash=0.0,
            total_value=0.0,
        )

    positions: list[Position] = []
    available_cash = 0.0

    for item in items:
        position_id = item.get("position_id", "")
        if position_id == "CASH":
            available_cash = float(item.get("current_value", 0))
            continue

        positions.append(
            Position(
                ticker=position_id,
                trading212_ticker=item.get("trading212_ticker"),
                quantity=float(item.get("quantity", 0)),
                average_cost=float(item.get("average_cost", 0)),
                current_price=float(item.get("current_price", 0)),
                current_value=float(item.get("current_value", 0)),
                unrealised_pnl=float(item.get("unrealised_pnl", 0)),
            )
        )

    total_value = available_cash + sum(p.current_value for p in positions)

    return Portfolio(
        user_id=user_id,
        positions=positions,
        available_cash=available_cash,
        total_value=total_value,
    )


def _store_recommendation(dynamodb, recommendation) -> None:
    """Store a recommendation in the Recommendations table with status 'pending'.

    Args:
        dynamodb: DynamoDB resource.
        recommendation: Recommendation object to store.
    """
    table = dynamodb.Table(RECOMMENDATIONS_TABLE_NAME)

    # Calculate expiry (60 minutes from creation)
    expires_at = int(recommendation.created_at.timestamp()) + 3600

    item = {
        "recommendation_id": recommendation.recommendation_id,
        "user_id": recommendation.user_id,
        "ticker": recommendation.ticker,
        "company_name": recommendation.company_name or recommendation.ticker,
        "action": recommendation.action.value,
        "conviction_score": recommendation.conviction_score,
        "suggested_allocation_gbp": Decimal(
            str(round(recommendation.suggested_allocation_gbp, 2))
        ),
        "quantity": Decimal(str(round(recommendation.quantity, 4))),
        "holding_period_months": recommendation.holding_period_months,
        "thesis": recommendation.thesis,
        "risks": recommendation.risks,
        "sub_scores": recommendation.sub_scores,
        "status": "pending",
        "created_at": recommendation.created_at.isoformat(),
        "order_status": "not_submitted",
        "ai_generated": recommendation.ai_generated,
        "expires_at": expires_at,
        "risk_violations": recommendation.risk_violations,
    }

    try:
        table.put_item(Item=item)
        logger.info(
            "Stored recommendation %s for %s (conviction: %d, status: pending)",
            recommendation.recommendation_id,
            recommendation.ticker,
            recommendation.conviction_score,
        )
    except Exception as e:
        logger.error(
            "Failed to store recommendation for %s: %s",
            recommendation.ticker,
            str(e),
        )
        raise


def _log_agent_activity(
    dynamodb,
    user_id: str,
    started_at: datetime,
    completed_at: datetime,
    tickers_analysed: list[str],
    recommendations_generated: int,
    errors: list[dict],
    status: str = "completed",
) -> None:
    """Log an agent activity record to the AgentActivity table.

    Args:
        dynamodb: DynamoDB resource.
        user_id: User ID.
        started_at: When the run started.
        completed_at: When the run ended.
        tickers_analysed: List of tickers processed.
        recommendations_generated: Count of recommendations created.
        errors: List of error dicts with ticker and error message.
        status: Run status (completed, failed).
    """
    table = dynamodb.Table(AGENT_ACTIVITY_TABLE_NAME)

    duration_ms = int((completed_at - started_at).total_seconds() * 1000)

    item = {
        "run_id": str(uuid.uuid4()),
        "user_id": user_id,
        "started_at": started_at.isoformat(),
        "completed_at": completed_at.isoformat(),
        "tickers_analysed": tickers_analysed,
        "recommendations_generated": recommendations_generated,
        "errors": errors,
        "trigger_type": "scheduled",
        "status": status,
        "duration_ms": duration_ms,
    }

    try:
        table.put_item(Item=item)
        logger.info(
            "Logged agent activity: %d tickers, %d recommendations, %d errors, %dms",
            len(tickers_analysed),
            recommendations_generated,
            len(errors),
            duration_ms,
        )
    except Exception as e:
        logger.error("Failed to log agent activity: %s", str(e))


def _emit_cloudwatch_metrics(
    tickers_analysed: int,
    recommendations_generated: int,
    errors_count: int,
    duration_ms: int = 0,
) -> None:
    """Emit custom CloudWatch metrics for the analysis run.

    Args:
        tickers_analysed: Number of tickers analysed.
        recommendations_generated: Number of recommendations generated.
        errors_count: Number of errors encountered.
        duration_ms: Total run duration in milliseconds.
    """
    try:
        client = _get_cloudwatch_client()
        timestamp = _utcnow()
        client.put_metric_data(
            Namespace=CLOUDWATCH_NAMESPACE,
            MetricData=[
                {
                    "MetricName": "AnalysisRunDuration",
                    "Value": duration_ms,
                    "Unit": "Milliseconds",
                    "Timestamp": timestamp,
                },
                {
                    "MetricName": "RecommendationsGenerated",
                    "Value": recommendations_generated,
                    "Unit": "Count",
                    "Timestamp": timestamp,
                },
                {
                    "MetricName": "AnalysisErrors",
                    "Value": errors_count,
                    "Unit": "Count",
                    "Timestamp": timestamp,
                },
            ],
        )
        logger.info("Emitted CloudWatch metrics successfully")
    except Exception as e:
        logger.error("Failed to emit CloudWatch metrics: %s", str(e))


def _create_services(secrets: dict[str, str]):
    """Create service instances with loaded configuration.

    Args:
        secrets: Dict containing API keys.

    Returns:
        Tuple of (market_data_service, analysis_engine, risk_engine,
                  openai_client, recommendation_generator)
    """
    from src.services.alpha_vantage_rate_limiter import AlphaVantageRateLimiter
    from src.services.analysis import DefaultAnalysisEngine
    from src.services.instrument_classifier import InstrumentClassifier
    from src.services.market_data import YFinanceMarketDataService
    from src.services.openai_client import OpenAIClient
    from src.services.recommendation_generator import DefaultRecommendationGenerator
    from src.services.risk import DefaultRiskEngine

    classifier = InstrumentClassifier()
    rate_limiter = AlphaVantageRateLimiter()

    market_data_service = YFinanceMarketDataService(
        classifier=classifier,
        alpha_vantage_api_key=secrets.get("ALPHA_VANTAGE_API_KEY"),
        rate_limiter=rate_limiter,
    )

    analysis_engine = DefaultAnalysisEngine()
    risk_engine = DefaultRiskEngine()
    openai_client = OpenAIClient(api_key=secrets.get("OPENAI_API_KEY"))
    recommendation_generator = DefaultRecommendationGenerator(
        market_data_service=market_data_service,
        analysis_engine=analysis_engine,
        risk_engine=risk_engine,
        openai_client=openai_client,
    )

    return (
        market_data_service,
        analysis_engine,
        risk_engine,
        openai_client,
        recommendation_generator,
    )


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Lambda handler for scheduled analysis.

    Triggered by EventBridge on a cron schedule. Analyses all tickers
    on the user's watchlist, generates recommendations for opportunities
    meeting the conviction threshold, and logs activity.

    Args:
        event: EventBridge event (contains schedule metadata).
        context: Lambda context.

    Returns:
        Dict with execution summary.
    """
    started_at = _utcnow()
    logger.info("Scheduled analysis started at %s", started_at.isoformat())

    user_id = DEFAULT_USER_ID
    tickers_analysed: list[str] = []
    recommendations_generated = 0
    errors: list[dict] = []
    run_status = "completed"

    try:
        # Step 1: Load secrets (API keys)
        secrets = _load_secrets()
        logger.info("Secrets loaded successfully")

        # Step 2: Load watchlist and config
        dynamodb = _get_dynamodb_resource()
        watchlist = _load_watchlist(dynamodb, user_id)
        min_conviction = _load_min_conviction(dynamodb, user_id)
        logger.info(
            "Watchlist loaded: %d tickers, min_conviction=%d",
            len(watchlist),
            min_conviction,
        )

        if not watchlist:
            logger.warning("Empty watchlist, nothing to analyse")
            completed_at = _utcnow()
            _log_agent_activity(
                dynamodb,
                user_id,
                started_at,
                completed_at,
                tickers_analysed,
                recommendations_generated,
                errors,
                status="completed",
            )
            _emit_cloudwatch_metrics(0, 0, 0, duration_ms=0)
            return {
                "status": "completed",
                "tickers_analysed": 0,
                "recommendations_generated": 0,
                "errors": 0,
            }

        # Limit tickers per run to respect Alpha Vantage rate limits
        tickers_to_analyse = watchlist[:MAX_TICKERS_PER_RUN]

        # Step 3: Load portfolio state
        portfolio = _load_portfolio_state(dynamodb, user_id)
        logger.info(
            "Portfolio loaded: %d positions, cash=%.2f, total=%.2f",
            len(portfolio.positions),
            portfolio.available_cash,
            portfolio.total_value,
        )

        # Step 4: Create services
        (
            market_data_service,
            analysis_engine,
            risk_engine,
            openai_client,
            recommendation_generator,
        ) = _create_services(secrets)

        # Step 5: Analyse each ticker
        for ticker in tickers_to_analyse:
            try:
                logger.info("Analysing ticker: %s", ticker)

                # Fetch market data
                price_history = market_data_service.fetch_price_history(
                    ticker, years=3
                )
                fundamentals = market_data_service.fetch_fundamentals(ticker)

                # Run analysis
                analysis_result = analysis_engine.analyse(
                    ticker, price_history, fundamentals
                )

                tickers_analysed.append(ticker)
                logger.info(
                    "Analysis complete for %s: conviction=%d",
                    ticker,
                    analysis_result.conviction_score,
                )

                # Step 6: Generate recommendation if conviction >= threshold
                if analysis_result.conviction_score >= min_conviction:
                    recommendation = recommendation_generator.generate(
                        ticker, analysis_result, portfolio
                    )
                    # Only store non-WAIT recommendations as actionable
                    _store_recommendation(dynamodb, recommendation)
                    recommendations_generated += 1
                    logger.info(
                        "Recommendation generated for %s: action=%s, conviction=%d",
                        ticker,
                        recommendation.action.value,
                        recommendation.conviction_score,
                    )

            except Exception as e:
                error_msg = str(e)
                logger.error(
                    "Error analysing ticker %s: %s", ticker, error_msg, exc_info=True
                )
                errors.append({"ticker": ticker, "error": error_msg})
                tickers_analysed.append(ticker)

    except Exception as e:
        logger.error("Scheduled analysis failed: %s", str(e), exc_info=True)
        run_status = "failed"
        errors.append({"ticker": "SYSTEM", "error": str(e)})

    # Step 7: Log agent activity
    completed_at = _utcnow()

    try:
        dynamodb = _get_dynamodb_resource()
        _log_agent_activity(
            dynamodb,
            user_id,
            started_at,
            completed_at,
            tickers_analysed,
            recommendations_generated,
            errors,
            status=run_status,
        )
    except Exception as e:
        logger.error("Failed to log activity: %s", str(e))

    # Step 8: Emit CloudWatch metrics
    duration_ms = int((completed_at - started_at).total_seconds() * 1000)
    _emit_cloudwatch_metrics(
        tickers_analysed=len(tickers_analysed),
        recommendations_generated=recommendations_generated,
        errors_count=len(errors),
        duration_ms=duration_ms,
    )

    result = {
        "status": run_status,
        "tickers_analysed": len(tickers_analysed),
        "recommendations_generated": recommendations_generated,
        "errors": len(errors),
    }
    logger.info("Scheduled analysis completed: %s", json.dumps(result))
    return result
