"""Lambda handler for GET /scanner/history endpoint.

Returns a paginated list of discovery history records from the DiscoveryHistory
DynamoDB table. Addition records include the ai_rationale field (string or null);
removal records omit ai_rationale entirely.
"""

import logging
from typing import Any

from src.handlers.utils import (
    error_response,
    get_query_parameter,
    get_user_id,
    success_response,
)
from src.models.scanner import DiscoveryRecord, HistoryAction
from src.services.discovery_history_service import DiscoveryHistoryService

logger = logging.getLogger(__name__)

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def format_history_record(record: DiscoveryRecord) -> dict[str, Any]:
    """Format a DiscoveryRecord into the API response shape.

    For addition records, includes ai_rationale (string or null).
    For removal records, omits ai_rationale entirely.

    Args:
        record: A DiscoveryRecord model instance.

    Returns:
        Dictionary suitable for JSON serialization.
    """
    result: dict[str, Any] = {
        "record_id": record.record_id,
        "ticker": record.ticker,
        "action": record.action.value,
        "timestamp": record.timestamp.isoformat(),
    }

    if record.conviction_score is not None:
        result["conviction_score"] = record.conviction_score

    if record.action == HistoryAction.ADDED:
        result["criteria_met"] = record.criteria_met
        result["reason"] = record.reason
        # Include ai_rationale for addition records (string or null)
        result["ai_rationale"] = record.ai_rationale
    elif record.action == HistoryAction.REMOVED:
        if record.consecutive_count is not None:
            result["consecutive_count"] = record.consecutive_count
        result["reason"] = record.reason
        # ai_rationale is intentionally omitted for removal records

    return result


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Lambda handler for GET /scanner/history.

    Query Parameters:
        limit: Number of records to return (default 20, max 100)
        next_token: Pagination token from previous response

    Returns:
        200: { records: [...], next_token: "..." | null }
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
        service = DiscoveryHistoryService()
        paginated = service.query_history(
            user_id=user_id,
            limit=limit,
            next_token=next_token,
        )

        # Format records for response
        records = [format_history_record(record) for record in paginated.records]

        result: dict[str, Any] = {
            "records": records,
            "next_token": paginated.next_token,
        }

        return success_response(result)

    except Exception as e:
        logger.exception(f"Error fetching scanner history: {e}")
        return error_response(
            500, "INTERNAL_ERROR", "An unexpected error occurred"
        )
