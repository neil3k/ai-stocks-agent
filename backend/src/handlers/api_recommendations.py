"""Lambda handler for GET /recommendations.

Returns recommendations for the authenticated user, sorted by creation
timestamp descending. Supports optional status filtering, configurable
limit, and cursor-based pagination via next_token.

Uses the DynamoDB GSI UserRecommendationsIndex (PK: user_id, SK: created_at).
"""

import base64
import json
import logging
import os
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr, Key
from botocore.config import Config
from botocore.exceptions import ClientError

from src.handlers.utils import (
    error_response,
    get_query_parameter,
    success_response,
    with_retry,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Valid status values for filtering
VALID_STATUSES = {"pending", "approved", "rejected", "expired"}

# Default and maximum page size
DEFAULT_LIMIT = 20
MAX_LIMIT = 100

# Table and index names (configurable via environment variables)
TABLE_NAME = os.environ.get("RECOMMENDATIONS_TABLE", "Recommendations")
INDEX_NAME = os.environ.get("RECOMMENDATIONS_INDEX", "UserRecommendationsIndex")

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

    Supports both REST API (authorizer.claims.sub) and HTTP API
    (authorizer.jwt.claims.sub) authorizer formats.

    Args:
        event: API Gateway Lambda proxy event.

    Returns:
        The authenticated user's ID (Cognito sub claim), or None if missing.
    """
    try:
        claims = event["requestContext"]["authorizer"]["claims"]
        return claims.get("sub")
    except (KeyError, TypeError):
        pass

    try:
        return event["requestContext"]["authorizer"]["jwt"]["claims"]["sub"]
    except (KeyError, TypeError):
        pass

    return None


def _parse_limit(raw_limit: str | None) -> int:
    """Parse and validate the limit query parameter.

    Args:
        raw_limit: The raw string value from query params.

    Returns:
        A valid integer limit between 1 and MAX_LIMIT.
    """
    if raw_limit is None:
        return DEFAULT_LIMIT
    try:
        limit = int(raw_limit)
    except (ValueError, TypeError):
        return DEFAULT_LIMIT
    return max(1, min(limit, MAX_LIMIT))


def _encode_next_token(last_evaluated_key: dict) -> str:
    """Encode a DynamoDB LastEvaluatedKey as a base64 pagination token.

    Args:
        last_evaluated_key: The DynamoDB LastEvaluatedKey dict.

    Returns:
        A base64-encoded string token for the client.
    """
    json_bytes = json.dumps(last_evaluated_key, default=str).encode("utf-8")
    return base64.urlsafe_b64encode(json_bytes).decode("utf-8")


def _decode_next_token(token: str | None) -> dict | None:
    """Decode a base64 pagination token back to a DynamoDB ExclusiveStartKey.

    Args:
        token: The base64-encoded token from the client.

    Returns:
        The decoded DynamoDB key dict, or None if token is invalid/absent.
    """
    if not token:
        return None
    try:
        json_bytes = base64.urlsafe_b64decode(token.encode("utf-8"))
        return json.loads(json_bytes)
    except (ValueError, json.JSONDecodeError, Exception):
        logger.warning("Invalid next_token received, ignoring: %s", token[:50])
        return None


def _format_recommendation(item: dict) -> dict:
    """Format a DynamoDB item into the API response shape.

    Args:
        item: Raw DynamoDB item dict.

    Returns:
        Dict matching the API response schema for a recommendation.
    """
    return {
        "recommendation_id": item.get("recommendation_id", ""),
        "ticker": item.get("ticker", ""),
        "action": item.get("action", ""),
        "conviction_score": _safe_int(item.get("conviction_score")),
        "suggested_allocation_gbp": _safe_float(item.get("suggested_allocation_gbp")),
        "quantity": _safe_float(item.get("quantity")),
        "holding_period_months": _safe_int(item.get("holding_period_months")),
        "thesis": item.get("thesis", ""),
        "risks": item.get("risks", []),
        "status": item.get("status", ""),
        "created_at": item.get("created_at", ""),
        "expires_at": item.get("expires_at"),
    }


def _safe_int(value: Any) -> int:
    """Safely convert a value to int, defaulting to 0."""
    if value is None:
        return 0
    try:
        return int(value)
    except (ValueError, TypeError):
        return 0


def _safe_float(value: Any) -> float:
    """Safely convert a value to float, defaulting to 0.0."""
    if value is None:
        return 0.0
    try:
        return float(value)
    except (ValueError, TypeError):
        return 0.0


def _query_recommendations(
    table,
    user_id: str,
    status: str | None,
    limit: int,
    exclusive_start_key: dict | None,
) -> dict:
    """Query DynamoDB for recommendations using the GSI.

    Queries the UserRecommendationsIndex with ScanIndexForward=False for
    descending sort by created_at.

    Args:
        table: DynamoDB Table resource.
        user_id: The authenticated user's ID.
        status: Optional status filter.
        limit: Maximum number of items to return.
        exclusive_start_key: DynamoDB pagination key.

    Returns:
        The DynamoDB query response dict.
    """
    query_kwargs: dict[str, Any] = {
        "IndexName": INDEX_NAME,
        "KeyConditionExpression": Key("user_id").eq(user_id),
        "ScanIndexForward": False,  # Sort descending by created_at
        "Limit": limit,
    }

    if status:
        query_kwargs["FilterExpression"] = Attr("status").eq(status)

    if exclusive_start_key:
        query_kwargs["ExclusiveStartKey"] = exclusive_start_key

    return table.query(**query_kwargs)


def handler(event: dict, context: Any) -> dict:
    """Lambda handler for GET /recommendations.

    Query Parameters:
        status (optional): Filter by recommendation status
            (pending, approved, rejected, expired).
        limit (optional): Maximum results to return (default 20, max 100).
        next_token (optional): Pagination cursor from a previous response.

    Returns:
        API Gateway response with recommendations list and optional next_token.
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

        # Parse query parameters
        status = get_query_parameter(event, "status")
        if status and status not in VALID_STATUSES:
            return error_response(
                "INVALID_PARAMETER",
                f"Invalid status filter. Must be one of: {', '.join(sorted(VALID_STATUSES))}",
                400,
            )

        limit = _parse_limit(get_query_parameter(event, "limit"))
        next_token = get_query_parameter(event, "next_token")
        exclusive_start_key = _decode_next_token(next_token)

        # Query DynamoDB with retry for transient errors
        table = _get_table()
        response = with_retry(
            lambda: _query_recommendations(
                table, user_id, status, limit, exclusive_start_key
            ),
            retryable_exceptions=(ClientError,),
        )

        # Format recommendations
        items = response.get("Items", [])
        recommendations = [_format_recommendation(item) for item in items]

        # Build response
        result: dict[str, Any] = {
            "recommendations": recommendations,
        }

        # Include pagination token if more results exist
        last_evaluated_key = response.get("LastEvaluatedKey")
        if last_evaluated_key:
            result["next_token"] = _encode_next_token(last_evaluated_key)
        else:
            result["next_token"] = None

        return success_response(result)

    except ClientError as e:
        error_code = e.response.get("Error", {}).get("Code", "Unknown")
        logger.error("DynamoDB error querying recommendations: %s", error_code)
        return error_response(
            "INTERNAL_ERROR",
            "An unexpected error occurred",
            500,
        )
    except Exception:
        logger.exception("Unexpected error in api-recommendations handler")
        return error_response(
            "INTERNAL_ERROR",
            "An unexpected error occurred",
            500,
        )
