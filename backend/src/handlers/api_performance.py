"""Lambda handler for GET /performance endpoint.

Returns trading performance metrics including total return, win rate,
average holding days, and trade counts by status (closed, open, stale).

Queries the PaperTrades DynamoDB table for the authenticated user's trades
and computes aggregate statistics.
"""

import logging
import os
from datetime import datetime

from botocore.exceptions import ClientError

from src.handlers.utils import (
    error_response,
    get_dynamodb_table,
    get_user_id,
    success_response,
    with_retry,
)

logger = logging.getLogger(__name__)

PAPER_TRADES_TABLE = os.environ.get("PAPER_TRADES_TABLE", "PaperTrades")


def _query_user_trades(user_id: str) -> list[dict]:
    """Query all paper trades for a user from DynamoDB with retry logic.

    Uses the UserTradesIndex GSI to fetch all trades for the given user.
    Retries up to 3 times with exponential backoff on transient errors.

    Args:
        user_id: The authenticated user's ID.

    Returns:
        List of trade item dicts from DynamoDB.

    Raises:
        ClientError: On non-retryable DynamoDB errors or after retries exhausted.
    """
    table = get_dynamodb_table(PAPER_TRADES_TABLE)

    def _do_query() -> list[dict]:
        trades: list[dict] = []
        last_key = None

        while True:
            query_params = {
                "IndexName": "UserTradesIndex",
                "KeyConditionExpression": "user_id = :uid",
                "ExpressionAttributeValues": {":uid": user_id},
            }
            if last_key:
                query_params["ExclusiveStartKey"] = last_key

            response = table.query(**query_params)
            trades.extend(response.get("Items", []))

            last_key = response.get("LastEvaluatedKey")
            if not last_key:
                break

        return trades

    return with_retry(
        _do_query,
        retryable_exceptions=(ClientError,),
    )


def _compute_performance(trades: list[dict]) -> dict:
    """Compute performance metrics from a list of paper trade records.

    Calculates:
    - total_return_gbp: Sum of realised_pnl for closed trades
    - total_return_pct: Percentage return based on total investment cost
    - win_rate_pct: Percentage of closed trades with positive realised_pnl
    - average_holding_days: Mean days between entry_date and exit_date for closed trades
    - closed_trades: Count of trades with status "closed"
    - open_trades: Count of trades with status "open"
    - stale_trades: Count of trades with status "stale"

    Args:
        trades: List of trade item dicts from DynamoDB.

    Returns:
        Performance summary dict matching the API response schema.
    """
    closed = [t for t in trades if t.get("status") == "closed"]
    open_trades = [t for t in trades if t.get("status") == "open"]
    stale = [t for t in trades if t.get("status") == "stale"]

    # Total return: sum of realised P&L for closed trades
    total_return_gbp = 0.0
    for t in closed:
        pnl = t.get("realised_pnl")
        if pnl is not None:
            total_return_gbp += float(pnl)

    # Total return percentage: return relative to total cost basis of closed trades
    total_cost = 0.0
    for t in closed:
        entry_price = float(t.get("entry_price", 0))
        quantity = float(t.get("quantity", 0))
        total_cost += entry_price * quantity

    total_return_pct = 0.0
    if total_cost > 0:
        total_return_pct = round((total_return_gbp / total_cost) * 100, 1)

    # Win rate: percentage of closed trades with positive realised_pnl
    win_rate_pct = 0.0
    if closed:
        winners = [
            t for t in closed
            if t.get("realised_pnl") is not None and float(t["realised_pnl"]) > 0
        ]
        win_rate_pct = round((len(winners) / len(closed)) * 100, 1)

    # Average holding days: mean of (exit_date - entry_date) for closed trades
    average_holding_days = 0.0
    if closed:
        holding_days_list: list[float] = []
        for t in closed:
            entry_str = t.get("entry_date")
            exit_str = t.get("exit_date")
            if entry_str and exit_str:
                try:
                    entry_dt = datetime.fromisoformat(entry_str)
                    exit_dt = datetime.fromisoformat(exit_str)
                    delta = (exit_dt - entry_dt).total_seconds() / 86400.0
                    holding_days_list.append(delta)
                except (ValueError, TypeError):
                    logger.warning(
                        "Invalid date format in trade: entry=%s, exit=%s",
                        entry_str,
                        exit_str,
                    )
        if holding_days_list:
            average_holding_days = round(
                sum(holding_days_list) / len(holding_days_list), 1
            )

    return {
        "total_return_gbp": round(total_return_gbp, 2),
        "total_return_pct": total_return_pct,
        "win_rate_pct": win_rate_pct,
        "average_holding_days": average_holding_days,
        "closed_trades": len(closed),
        "open_trades": len(open_trades),
        "stale_trades": len(stale),
    }


def handler(event: dict, context) -> dict:
    """Lambda handler for GET /performance.

    Queries the PaperTrades table for the authenticated user and computes
    performance summary metrics.

    Args:
        event: API Gateway Lambda proxy event.
        context: Lambda context (unused).

    Returns:
        API Gateway proxy response with performance metrics.
    """
    try:
        user_id = get_user_id(event)
        trades = _query_user_trades(user_id)
        performance = _compute_performance(trades)
        return success_response(performance)
    except ClientError as e:
        logger.error("DynamoDB error in performance handler: %s", str(e))
        return error_response(
            "INTERNAL_ERROR", "An unexpected error occurred", 500
        )
    except Exception as e:
        logger.error("Unexpected error in performance handler: %s", str(e))
        return error_response(
            "INTERNAL_ERROR", "An unexpected error occurred", 500
        )
