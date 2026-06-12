"""Lambda handler for GET /portfolio.

Returns the current portfolio state including positions, total value,
available cash, and overall return percentage.
"""

import logging
import os
from decimal import Decimal
from typing import Any

from boto3.dynamodb.conditions import Key

from src.handlers.utils import (
    error_response,
    get_dynamodb_table,
    get_user_id,
    success_response,
    with_retry,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Table name from environment variable
PORTFOLIO_TABLE_NAME = os.environ.get("PORTFOLIO_TABLE_NAME", "Portfolio")


def _has_auth_context(event: dict[str, Any]) -> bool:
    """Check if the event has a valid authorizer context."""
    try:
        claims = event["requestContext"]["authorizer"]["claims"]
        return claims.get("sub") is not None
    except (KeyError, TypeError):
        pass

    try:
        sub = event["requestContext"]["authorizer"]["jwt"]["claims"]["sub"]
        return sub is not None
    except (KeyError, TypeError):
        pass

    return False


@with_retry
def _query_portfolio(table, user_id: str) -> list[dict[str, Any]]:
    """Query all portfolio items for the given user_id with retry."""
    response = table.query(
        KeyConditionExpression=Key("user_id").eq(user_id)
    )
    return response.get("Items", [])


def _decimal_to_float(value: Any) -> float:
    """Convert Decimal values from DynamoDB to float."""
    if isinstance(value, Decimal):
        return float(value)
    return float(value) if value is not None else 0.0


def _build_portfolio_response(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Build the portfolio response from DynamoDB items.

    The Portfolio table has:
    - PK: user_id
    - SK: position_id (ticker symbol or "CASH")
    - Fields: quantity, average_cost, current_price, current_value,
              unrealised_pnl, trading212_ticker, last_updated
    """
    positions = []
    available_cash = 0.0
    total_positions_value = 0.0

    for item in items:
        position_id = item.get("position_id", "")

        if position_id == "CASH":
            available_cash = _decimal_to_float(item.get("current_value", 0))
            continue

        quantity = _decimal_to_float(item.get("quantity", 0))
        average_cost = _decimal_to_float(item.get("average_cost", 0))
        current_price = _decimal_to_float(item.get("current_price", 0))
        current_value = _decimal_to_float(item.get("current_value", 0))
        unrealised_pnl = _decimal_to_float(item.get("unrealised_pnl", 0))

        # Calculate unrealised_pnl_pct
        cost_basis = average_cost * quantity
        unrealised_pnl_pct = (
            (unrealised_pnl / cost_basis * 100.0) if cost_basis > 0 else 0.0
        )

        total_positions_value += current_value

        positions.append(
            {
                "ticker": position_id,
                "trading212_ticker": item.get("trading212_ticker"),
                "quantity": quantity,
                "average_cost": average_cost,
                "current_price": current_price,
                "current_value": round(current_value, 2),
                "unrealised_pnl": round(unrealised_pnl, 2),
                "unrealised_pnl_pct": round(unrealised_pnl_pct, 2),
            }
        )

    total_value = available_cash + total_positions_value

    # Calculate overall return percentage
    # Total cost basis = sum of (average_cost * quantity) for all positions
    total_cost_basis = sum(p["average_cost"] * p["quantity"] for p in positions)
    # Initial investment = cost basis + current cash (what we started with)
    initial_investment = total_cost_basis + available_cash
    overall_return_pct = (
        ((total_value - initial_investment) / initial_investment * 100.0)
        if initial_investment > 0
        else 0.0
    )

    return {
        "total_value": round(total_value, 2),
        "available_cash": round(available_cash, 2),
        "overall_return_pct": round(overall_return_pct, 2),
        "positions": positions,
    }


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Lambda handler for GET /portfolio.

    Extracts user_id from the Cognito JWT authorizer context,
    queries DynamoDB for portfolio data, and returns a formatted response.
    """
    logger.info("Handling GET /portfolio request")

    # Check authentication
    if not _has_auth_context(event):
        return error_response(
            401, "UNAUTHORIZED", "Missing or invalid authentication token"
        )

    user_id = get_user_id(event)

    try:
        table = get_dynamodb_table(PORTFOLIO_TABLE_NAME)
        items = _query_portfolio(table, user_id)
        portfolio_data = _build_portfolio_response(items)
        return success_response(portfolio_data)
    except Exception as e:
        logger.error("Error fetching portfolio: %s", str(e), exc_info=True)
        return error_response(
            500, "INTERNAL_ERROR", "An unexpected error occurred"
        )
