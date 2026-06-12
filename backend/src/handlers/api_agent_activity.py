"""Lambda handler for GET /agent-activity endpoint.

Returns a paginated list of agent run records from the AgentActivity DynamoDB table.
Uses the UserActivityIndex GSI (PK: user_id, SK: started_at descending).
"""

import json
import logging
import os
import time
from typing import Any

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from src.handlers.utils import (
    RETRY_CONFIG,
    error_response,
    get_dynamodb_table,
    get_query_parameter,
    get_user_id,
    success_response,
)

logger = logging.getLogger(__name__)

AGENT_ACTIVITY_TABLE = os.environ.get("AGENT_ACTIVITY_TABLE", "AgentActivity")
USER_ACTIVITY_INDEX = "UserActivityIndex"
DEFAULT_LIMIT = 20
MAX_LIMIT = 100

# DynamoDB error codes that are safe to retry
_RETRYABLE_ERROR_CODES = {
    "ProvisionedThroughputExceededException",
    "ThrottlingException",
    "InternalServerError",
    "ServiceUnavailable",
}


def _is_retryable_error(error: ClientError) -> bool:
    """Check if a DynamoDB ClientError is retryable."""
    error_code = error.response.get("Error", {}).get("Code", "")
    return error_code in _RETRYABLE_ERROR_CODES


def query_agent_activity(
    table, user_id: str, limit: int, next_token: str | None = None
) -> dict[str, Any]:
    """Query agent activity records from DynamoDB with pagination and retry.

    Uses the UserActivityIndex GSI to query by user_id, sorted by started_at descending.
    Retries up to 3 times on transient DynamoDB errors with exponential backoff.
    """
    query_params: dict[str, Any] = {
        "IndexName": USER_ACTIVITY_INDEX,
        "KeyConditionExpression": Key("user_id").eq(user_id),
        "ScanIndexForward": False,  # Descending order (newest first)
        "Limit": limit,
    }

    if next_token:
        try:
            exclusive_start_key = json.loads(next_token)
            query_params["ExclusiveStartKey"] = exclusive_start_key
        except (json.JSONDecodeError, TypeError):
            # Invalid token - ignore and query from start
            logger.warning(f"Invalid next_token received: {next_token}")

    max_retries = RETRY_CONFIG["max_retries"]
    base_delay_ms = RETRY_CONFIG["base_delay_ms"]
    max_delay_ms = RETRY_CONFIG["max_delay_ms"]
    backoff_multiplier = RETRY_CONFIG["backoff_multiplier"]

    last_exception: ClientError | None = None
    for attempt in range(max_retries + 1):
        try:
            return table.query(**query_params)
        except ClientError as e:
            if not _is_retryable_error(e) or attempt == max_retries:
                raise
            last_exception = e
            delay_ms = min(
                base_delay_ms * (backoff_multiplier ** attempt), max_delay_ms
            )
            delay_s = delay_ms / 1000.0
            logger.warning(
                f"Transient DynamoDB error (attempt {attempt + 1}/{max_retries + 1}): "
                f"{e.response['Error']['Code']}. Retrying in {delay_s:.2f}s..."
            )
            time.sleep(delay_s)

    # Should not reach here, but satisfy type checker
    if last_exception:
        raise last_exception
    return {"Items": [], "Count": 0}


def format_activity_record(item: dict[str, Any]) -> dict[str, Any]:
    """Format a DynamoDB item into the API response shape."""
    return {
        "run_id": item.get("run_id", ""),
        "started_at": item.get("started_at", ""),
        "completed_at": item.get("completed_at", ""),
        "tickers_analysed": item.get("tickers_analysed", []),
        "recommendations_generated": int(item.get("recommendations_generated", 0)),
        "errors": item.get("errors", []),
        "trigger_type": item.get("trigger_type", ""),
        "status": item.get("status", ""),
        "duration_ms": int(item.get("duration_ms", 0)),
    }


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Lambda handler for GET /agent-activity.

    Query Parameters:
        limit: Number of records to return (default 20, max 100)
        next_token: Pagination token from previous response

    Returns:
        200: { activities: [...], next_token: "..." }
        401: Unauthorized
        500: Internal server error
    """
    # Extract user_id from JWT authorizer
    user_id = get_user_id(event)
    if not user_id or user_id == "default":
        return error_response(
            401, "UNAUTHORIZED", "Missing or invalid authentication token"
        )

    # Parse query parameters
    limit_str = get_query_parameter(event, "limit")
    try:
        limit = int(limit_str) if limit_str else DEFAULT_LIMIT
    except (ValueError, TypeError):
        limit = DEFAULT_LIMIT
    limit = max(1, min(limit, MAX_LIMIT))  # Clamp between 1 and MAX_LIMIT

    next_token = get_query_parameter(event, "next_token")

    try:
        table = get_dynamodb_table(AGENT_ACTIVITY_TABLE)
        response = query_agent_activity(table, user_id, limit, next_token)

        # Format activity records
        activities = [
            format_activity_record(item) for item in response.get("Items", [])
        ]

        # Build pagination token
        result: dict[str, Any] = {"activities": activities}

        last_evaluated_key = response.get("LastEvaluatedKey")
        if last_evaluated_key:
            result["next_token"] = json.dumps(last_evaluated_key, default=str)
        else:
            result["next_token"] = None

        return success_response(result)

    except Exception as e:
        logger.exception(f"Error fetching agent activity: {e}")
        return error_response(
            500, "INTERNAL_ERROR", "An unexpected error occurred"
        )
