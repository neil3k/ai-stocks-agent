"""Lambda handler for POST /recommendations/{id}/reject.

Rejects a pending recommendation. Updates status to 'rejected' and records
the decision timestamp. No further action is taken on rejection.

Uses ApprovalService from services/approval_service.py.

Requirements: 18.6, 18.11
"""

import json
import logging
import os
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from handlers.utils import (
    error_response,
    get_path_parameter,
    retry_on_timeout,
    success_response,
)
from services.approval_service import (
    ApprovalService,
    MarketDataProvider,
    RecommendationAlreadyDecidedError,
    RecommendationExpiredError,
    RecommendationNotFoundError,
    RecommendationStore,
)
from models.recommendation import Recommendation, RecommendationStatus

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
    """DynamoDB-backed recommendation store for the reject handler."""

    def __init__(self, table):
        self._table = table

    def get(self, recommendation_id: str):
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
        """Not needed for reject handler - returns empty list."""
        return []


class NoOpMarketDataProvider(MarketDataProvider):
    """No-op market data provider.

    The reject handler does not need market price data,
    so this provider is a no-op placeholder.
    """

    def get_current_price(self, ticker: str) -> float:
        """Not used for rejection - raises if called."""
        raise NotImplementedError("Market data not needed for rejection")


def _item_to_recommendation(item: dict) -> Recommendation:
    """Convert a DynamoDB item to a Recommendation model.

    Args:
        item: Raw DynamoDB item dict.

    Returns:
        A Recommendation instance.
    """
    from datetime import datetime, timezone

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


def handler(event: dict, context: Any) -> dict:
    """Lambda handler for POST /recommendations/{id}/reject.

    Path Parameters:
        id: The recommendation ID to reject.

    Returns:
        200: Recommendation successfully rejected with {recommendation_id, status, decision_at}.
        401: Missing or invalid authentication token.
        404: Recommendation not found.
        409: Recommendation already approved/rejected (conflict).
        410: Recommendation has expired (gone).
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

        # Extract recommendation ID from path parameters
        recommendation_id = get_path_parameter(event, "id")
        if not recommendation_id:
            return error_response(
                "INVALID_PARAMETER",
                "Missing recommendation ID in path",
                400,
            )

        # Set up service dependencies
        table = _get_table()
        store = DynamoDBRecommendationStore(table)
        market_data = NoOpMarketDataProvider()
        approval_service = ApprovalService(
            store=store,
            market_data_provider=market_data,
        )

        # Reject the recommendation
        recommendation = approval_service.reject_recommendation(recommendation_id)

        # Build success response
        response_body = {
            "recommendation_id": recommendation.recommendation_id,
            "status": "rejected",
            "decision_at": recommendation.decision_at.isoformat() if recommendation.decision_at else None,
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
        logger.error("DynamoDB error in reject handler: %s", error_code)
        return error_response(
            "INTERNAL_ERROR",
            "An unexpected error occurred",
            500,
        )

    except Exception:
        logger.exception("Unexpected error in api-reject handler")
        return error_response(
            "INTERNAL_ERROR",
            "An unexpected error occurred",
            500,
        )
