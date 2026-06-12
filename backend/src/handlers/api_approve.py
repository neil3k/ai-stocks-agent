"""Lambda handler for POST /recommendations/{id}/approve.

Approves a pending recommendation, triggers order submission via BrokerClient,
and returns the updated recommendation with entry_price and order_status.

Handles:
- Successful approval and order submission (200)
- Recommendation not found (404)
- Expired recommendation (410 Gone)
- Ambiguous order state (409 Conflict)
- Already decided recommendations (409 Conflict)
- Transient errors with retry logic

Uses ApprovalService from services/approval_service.py for approval logic.
Uses Trading212BrokerClient for order submission after approval.

Requirements: 18.5, 18.11
"""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from handlers.utils import (
    build_response,
    error_response,
    get_path_parameter,
    retry_on_timeout,
    success_response,
)
from models.recommendation import Recommendation, RecommendationStatus, OrderStatus
from models.trading import Order, OrderResult, OrderSide, OrderType
from services.approval_service import (
    ApprovalService,
    MarketDataProvider,
    RecommendationAlreadyDecidedError,
    RecommendationExpiredError,
    RecommendationNotFoundError,
    RecommendationStore,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Table name (configurable via environment variable)
TABLE_NAME = os.environ.get("RECOMMENDATIONS_TABLE", "Recommendations")

# DynamoDB client configuration with built-in retries
DYNAMODB_CLIENT_CONFIG = Config(
    retries={"max_attempts": 3, "mode": "adaptive"},
    connect_timeout=5,
    read_timeout=10,
)


def _get_table():
    """Get the DynamoDB table resource."""
    dynamodb = boto3.resource("dynamodb", config=DYNAMODB_CLIENT_CONFIG)
    return dynamodb.Table(TABLE_NAME)


def _get_user_id(event: dict) -> str | None:
    """Extract user_id from the API Gateway JWT authorizer context.

    Args:
        event: API Gateway Lambda proxy event.

    Returns:
        The authenticated user's ID (Cognito sub claim), or None if missing.
    """
    try:
        claims = event["requestContext"]["authorizer"]["claims"]
        return claims["sub"]
    except (KeyError, TypeError):
        return None


class DynamoDBRecommendationStore(RecommendationStore):
    """DynamoDB-backed recommendation store for the approve handler."""

    def __init__(self, table):
        self._table = table

    def get(self, recommendation_id: str) -> Optional[Recommendation]:
        """Fetch a recommendation by ID from DynamoDB."""
        try:
            response = retry_on_timeout(
                lambda: self._table.get_item(
                    Key={"recommendation_id": recommendation_id}
                ),
                retryable_exceptions=(ClientError,),
            )
        except ClientError:
            logger.exception("DynamoDB error fetching recommendation %s", recommendation_id)
            raise

        item = response.get("Item")
        if item is None:
            return None

        return _item_to_recommendation(item)

    def save(self, recommendation: Recommendation) -> None:
        """Persist a recommendation to DynamoDB."""
        item = _recommendation_to_item(recommendation)
        try:
            retry_on_timeout(
                lambda: self._table.put_item(Item=item),
                retryable_exceptions=(ClientError,),
            )
        except ClientError:
            logger.exception("DynamoDB error saving recommendation %s", recommendation.recommendation_id)
            raise

    def get_pending(self) -> list[Recommendation]:
        """Not needed for approve handler - returns empty list."""
        return []


class LiveMarketDataProvider(MarketDataProvider):
    """Market data provider that fetches the current price.

    Used by the ApprovalService to record entry price at approval time.
    """

    def get_current_price(self, ticker: str) -> float:
        """Fetch the current market price for a ticker.

        Tries to get the live price from the market data service.
        Falls back to a simple estimation if unavailable.

        Args:
            ticker: Standard ticker symbol.

        Returns:
            Current market price as a float.
        """
        try:
            from services.market_data import MarketDataService

            service = MarketDataService()
            price = service.get_current_price(ticker)
            if price and price > 0:
                return float(price)
        except Exception as e:
            logger.warning(
                "Could not fetch live market price for %s: %s", ticker, e
            )

        # Fallback: return 0 (caller handles gracefully)
        return 0.0


def _item_to_recommendation(item: dict) -> Recommendation:
    """Convert a DynamoDB item to a Recommendation model.

    Args:
        item: Raw DynamoDB item dict.

    Returns:
        A Recommendation instance.
    """
    created_at_str = item.get("created_at", "")
    if isinstance(created_at_str, str) and created_at_str:
        try:
            created_at = datetime.fromisoformat(created_at_str.replace("Z", "+00:00"))
        except ValueError:
            created_at = datetime.now(timezone.utc)
    else:
        created_at = datetime.now(timezone.utc)

    decision_at = None
    decision_at_str = item.get("decision_at")
    if isinstance(decision_at_str, str) and decision_at_str:
        try:
            decision_at = datetime.fromisoformat(decision_at_str.replace("Z", "+00:00"))
        except ValueError:
            decision_at = None

    return Recommendation(
        recommendation_id=item.get("recommendation_id", ""),
        user_id=item.get("user_id", ""),
        ticker=item.get("ticker", ""),
        trading212_ticker=item.get("trading212_ticker"),
        company_name=item.get("company_name"),
        action=item.get("action", "BUY"),
        conviction_score=int(item.get("conviction_score", 0)),
        suggested_allocation_gbp=float(item.get("suggested_allocation_gbp", 0.0)),
        quantity=float(item.get("quantity", 0.0)),
        holding_period_months=int(item.get("holding_period_months", 1)),
        thesis=item.get("thesis", ""),
        risks=item.get("risks", ["Unknown risk"]),
        sub_scores=item.get("sub_scores", {}),
        status=item.get("status", "pending"),
        created_at=created_at,
        decision_at=decision_at,
        entry_price=float(item["entry_price"]) if item.get("entry_price") is not None else None,
        idempotency_key=item.get("idempotency_key"),
        order_status=item.get("order_status", "not_submitted"),
        risk_violations=item.get("risk_violations", []),
        ai_generated=item.get("ai_generated", True),
        expires_at=int(item["expires_at"]) if item.get("expires_at") is not None else None,
    )


def _recommendation_to_item(recommendation: Recommendation) -> dict:
    """Convert a Recommendation model to a DynamoDB item.

    Args:
        recommendation: The Recommendation instance.

    Returns:
        A dict suitable for DynamoDB put_item.
    """
    item = {
        "recommendation_id": recommendation.recommendation_id,
        "user_id": recommendation.user_id,
        "ticker": recommendation.ticker,
        "action": recommendation.action.value if hasattr(recommendation.action, "value") else recommendation.action,
        "conviction_score": recommendation.conviction_score,
        "suggested_allocation_gbp": str(recommendation.suggested_allocation_gbp),
        "quantity": str(recommendation.quantity),
        "holding_period_months": recommendation.holding_period_months,
        "thesis": recommendation.thesis,
        "risks": recommendation.risks,
        "sub_scores": recommendation.sub_scores,
        "status": recommendation.status.value if hasattr(recommendation.status, "value") else recommendation.status,
        "created_at": recommendation.created_at.isoformat(),
        "order_status": recommendation.order_status.value if hasattr(recommendation.order_status, "value") else recommendation.order_status,
        "risk_violations": recommendation.risk_violations,
        "ai_generated": recommendation.ai_generated,
    }

    if recommendation.trading212_ticker:
        item["trading212_ticker"] = recommendation.trading212_ticker
    if recommendation.company_name:
        item["company_name"] = recommendation.company_name
    if recommendation.decision_at:
        item["decision_at"] = recommendation.decision_at.isoformat()
    if recommendation.entry_price is not None:
        item["entry_price"] = str(recommendation.entry_price)
    if recommendation.idempotency_key:
        item["idempotency_key"] = recommendation.idempotency_key
    if recommendation.expires_at is not None:
        item["expires_at"] = recommendation.expires_at

    return item


def _submit_order_via_broker(recommendation: Recommendation) -> OrderResult:
    """Submit an order to Trading 212 via the BrokerClient.

    Creates BrokerClient and TickerResolver from environment configuration,
    resolves the ticker, formats the order, and submits.

    Args:
        recommendation: The approved Recommendation.

    Returns:
        OrderResult from the broker.

    Raises:
        AmbiguousOrderError: If order result is ambiguous.
        Exception: If order submission fails with non-retryable error.
    """
    from services.broker_client import Trading212BrokerClient, AmbiguousOrderError
    from services.ticker_resolver import TickerResolver
    from services.trading212_rate_limiter import Trading212RateLimiter

    # Get configuration from environment
    api_key = os.environ.get("TRADING212_API_KEY", "")
    environment = os.environ.get("TRADING212_ENVIRONMENT", "demo")

    base_url = (
        "https://live.trading212.com/api/v0"
        if environment == "live"
        else "https://demo.trading212.com/api/v0"
    )

    # Create dependencies
    rate_limiter = Trading212RateLimiter()
    ticker_resolver = TickerResolver(api_key=api_key, base_url=base_url)
    broker = Trading212BrokerClient(
        api_key=api_key,
        ticker_resolver=ticker_resolver,
        rate_limiter=rate_limiter,
        environment=environment,
    )

    # Resolve ticker to Trading 212 format
    trading212_ticker = recommendation.trading212_ticker
    if not trading212_ticker:
        trading212_ticker = broker.resolve_ticker(recommendation.ticker)

    # Determine order side based on action
    action = recommendation.action
    if hasattr(action, "value"):
        action_str = action.value
    else:
        action_str = str(action).upper()
    side = OrderSide.SELL if action_str == "SELL" else OrderSide.BUY

    # Format the order
    order = Trading212BrokerClient.format_order(
        trading212_ticker=trading212_ticker,
        side=side,
        quantity=recommendation.quantity,
        order_type=OrderType.MARKET,
    )

    # Submit the order
    result = broker.submit_order(order)
    return result


def handler(event: dict, context: Any) -> dict:
    """Lambda handler for POST /recommendations/{id}/approve.

    Approves a pending recommendation and triggers order submission
    via the Trading212BrokerClient.

    Path Parameters:
        id: The recommendation ID to approve.

    Returns:
        200: Successful approval with order details
             {recommendation_id, status, decision_at, order_status, entry_price, fill_price}
        401: Missing or invalid authentication token.
        404: Recommendation not found.
        409: Ambiguous order state / already decided.
        410: Recommendation has expired.
        500: Internal server error.
    """
    try:
        # Extract authenticated user ID
        user_id = _get_user_id(event)
        if not user_id:
            return error_response(
                "UNAUTHORIZED",
                "Missing or invalid authentication token",
                401,
            )

        # Extract recommendation_id from path parameters
        recommendation_id = get_path_parameter(event, "id")
        if not recommendation_id:
            return error_response(
                "INVALID_REQUEST",
                "Missing recommendation ID in path",
                400,
            )

        # Set up service dependencies
        table = _get_table()
        store = DynamoDBRecommendationStore(table)
        market_data = LiveMarketDataProvider()
        approval_service = ApprovalService(
            store=store,
            market_data_provider=market_data,
        )

        # Approve the recommendation via ApprovalService
        # This validates status, expiration, and records entry price
        recommendation = approval_service.approve_recommendation(recommendation_id)

        # Now trigger order submission via BrokerClient
        try:
            order_result = _submit_order_via_broker(recommendation)
        except Exception as e:
            # Check if it's an ambiguous order error
            if _is_ambiguous_error(e):
                # Update recommendation with ambiguous order status
                recommendation.order_status = OrderStatus.AMBIGUOUS
                store.save(recommendation)

                return build_response(409, {
                    "error": "ORDER_AMBIGUOUS",
                    "message": (
                        "Order submission result unclear. "
                        "Please check Trading 212 and retry if needed."
                    ),
                    "recommendation_id": recommendation_id,
                })

            # Non-ambiguous failure: log and return 500
            logger.exception(
                "Order submission failed for recommendation %s: %s",
                recommendation_id,
                e,
            )
            # Mark order as failed
            recommendation.order_status = OrderStatus.FAILED
            store.save(recommendation)

            return error_response(
                "ORDER_FAILED",
                f"Order submission failed: {str(e)}",
                500,
            )

        # Check order result status
        if order_result.status == "ambiguous":
            recommendation.order_status = OrderStatus.AMBIGUOUS
            store.save(recommendation)

            return build_response(409, {
                "error": "ORDER_AMBIGUOUS",
                "message": (
                    "Order submission result unclear. "
                    "Please check Trading 212 and retry if needed."
                ),
                "recommendation_id": recommendation_id,
            })

        # Successful order submission - update recommendation
        recommendation.order_status = OrderStatus.SUBMITTED
        store.save(recommendation)

        # Build success response
        response_body = {
            "recommendation_id": recommendation.recommendation_id,
            "status": "approved",
            "decision_at": recommendation.decision_at.isoformat() if recommendation.decision_at else None,
            "order_status": "submitted",
            "entry_price": recommendation.entry_price,
            "fill_price": order_result.fill_price,
        }

        return success_response(response_body)

    except RecommendationNotFoundError as e:
        logger.warning("Recommendation not found: %s", e.recommendation_id)
        return error_response(
            "NOT_FOUND",
            f"Recommendation {e.recommendation_id} not found",
            404,
        )

    except RecommendationExpiredError as e:
        logger.warning("Recommendation expired: %s", e.recommendation_id)
        return error_response(
            "GONE",
            f"Recommendation {e.recommendation_id} has expired. A new recommendation cycle is required.",
            410,
        )

    except RecommendationAlreadyDecidedError as e:
        logger.warning("Recommendation already decided: %s (status: %s)", e.recommendation_id, e.status)
        return error_response(
            "CONFLICT",
            f"Recommendation {e.recommendation_id} has already been {e.status}. Cannot modify decision.",
            409,
        )

    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code", "Unknown")
        logger.error("DynamoDB error in approve handler: %s", error_code)
        return error_response(
            "INTERNAL_ERROR",
            "An unexpected error occurred",
            500,
        )

    except Exception:
        logger.exception("Unexpected error in api-approve handler")
        return error_response(
            "INTERNAL_ERROR",
            "An unexpected error occurred",
            500,
        )


def _is_ambiguous_error(error: Exception) -> bool:
    """Check if an exception represents an ambiguous order state.

    Args:
        error: The exception to check.

    Returns:
        True if the error indicates an ambiguous order state.
    """
    # Check for AmbiguousOrderError from broker_client
    error_class_name = type(error).__name__
    if error_class_name == "AmbiguousOrderError":
        return True

    # Check for timeout/connection errors that could indicate ambiguity
    error_msg = str(error).lower()
    if any(keyword in error_msg for keyword in ["ambiguous", "timeout", "unclear"]):
        return True

    return False
