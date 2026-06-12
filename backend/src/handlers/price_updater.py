"""Lambda handler for the price-updater function.

Triggered by EventBridge every 24 hours. Updates current_price for all open
paper trades and portfolio positions, then flags stale trades where the
last price update exceeds 48 hours.

Requirements: 6.3, 6.5
"""

import logging
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr, Key

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Table names from environment variables
PAPER_TRADES_TABLE_NAME = os.environ.get("PAPER_TRADES_TABLE_NAME", "PaperTrades")
PORTFOLIO_TABLE_NAME = os.environ.get("PORTFOLIO_TABLE_NAME", "Portfolio")

# Staleness threshold in hours
STALE_THRESHOLD_HOURS = 48


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _get_dynamodb_table(table_name: str):
    """Get a DynamoDB table resource."""
    dynamodb = boto3.resource("dynamodb")
    return dynamodb.Table(table_name)


def _scan_open_paper_trades(table) -> list[dict[str, Any]]:
    """Scan PaperTrades table for all open (and stale) trades.

    Returns items where status is 'open' or 'stale' (stale trades
    can be re-activated if a price update succeeds).
    """
    items: list[dict[str, Any]] = []
    scan_kwargs = {
        "FilterExpression": Attr("status").is_in(["open", "stale"]),
    }

    while True:
        response = table.scan(**scan_kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        scan_kwargs["ExclusiveStartKey"] = last_key

    return items


def _scan_portfolio_positions(table) -> list[dict[str, Any]]:
    """Scan Portfolio table for all position items (excluding CASH).

    Returns items where position_id is not 'CASH'.
    """
    items: list[dict[str, Any]] = []
    scan_kwargs = {
        "FilterExpression": Attr("position_id").ne("CASH"),
    }

    while True:
        response = table.scan(**scan_kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        scan_kwargs["ExclusiveStartKey"] = last_key

    return items


def _fetch_current_prices(tickers: set[str]) -> dict[str, float | None]:
    """Fetch current prices for the given tickers using MarketDataService.

    Handles individual ticker failures gracefully — returns None for
    tickers that cannot be fetched.

    Args:
        tickers: Set of standard ticker symbols.

    Returns:
        Dict mapping ticker to current price (or None on failure).
    """
    # Import here to avoid circular imports and allow mocking in tests
    import yfinance as yf

    prices: dict[str, float | None] = {}

    for ticker in tickers:
        try:
            yf_ticker = yf.Ticker(ticker)
            info = yf_ticker.info
            # Try multiple price fields in preference order
            price = (
                info.get("currentPrice")
                or info.get("regularMarketPrice")
                or info.get("previousClose")
            )
            if price is not None:
                prices[ticker] = float(price)
            else:
                logger.warning(
                    "No price data available for ticker '%s'", ticker
                )
                prices[ticker] = None
        except Exception as e:
            logger.error(
                "Failed to fetch price for ticker '%s': %s", ticker, str(e)
            )
            prices[ticker] = None

    return prices


def _update_paper_trade_price(
    table,
    trade: dict[str, Any],
    new_price: float,
    now: datetime,
) -> None:
    """Update a paper trade's current_price, unrealised_pnl, and timestamps."""
    trade_id = trade["trade_id"]
    entry_price = float(trade.get("entry_price", 0))
    quantity = float(trade.get("quantity", 0))
    unrealised_pnl = (new_price - entry_price) * quantity

    table.update_item(
        Key={"trade_id": trade_id},
        UpdateExpression=(
            "SET current_price = :price, "
            "unrealised_pnl = :pnl, "
            "last_price_update = :ts, "
            "#s = :status"
        ),
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={
            ":price": Decimal(str(round(new_price, 4))),
            ":pnl": Decimal(str(round(unrealised_pnl, 4))),
            ":ts": now.isoformat(),
            ":status": "open",
        },
    )


def _flag_trade_as_stale(table, trade_id: str) -> None:
    """Mark a paper trade as stale."""
    table.update_item(
        Key={"trade_id": trade_id},
        UpdateExpression="SET #s = :status",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":status": "stale"},
    )


def _update_portfolio_position_price(
    table,
    position: dict[str, Any],
    new_price: float,
    now: datetime,
) -> None:
    """Update a portfolio position's current_price, current_value, and unrealised_pnl."""
    user_id = position["user_id"]
    position_id = position["position_id"]
    quantity = float(position.get("quantity", 0))
    average_cost = float(position.get("average_cost", 0))
    current_value = quantity * new_price
    unrealised_pnl = (new_price - average_cost) * quantity

    table.update_item(
        Key={"user_id": user_id, "position_id": position_id},
        UpdateExpression=(
            "SET current_price = :price, "
            "current_value = :value, "
            "unrealised_pnl = :pnl, "
            "last_updated = :ts"
        ),
        ExpressionAttributeValues={
            ":price": Decimal(str(round(new_price, 4))),
            ":value": Decimal(str(round(current_value, 4))),
            ":pnl": Decimal(str(round(unrealised_pnl, 4))),
            ":ts": now.isoformat(),
        },
    )


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Lambda handler for the price-updater function.

    Triggered by EventBridge every 24 hours. Performs:
    1. Query all open paper trades from PaperTrades table
    2. Query all positions from Portfolio table
    3. Collect unique tickers across trades and positions
    4. Fetch current prices for each ticker via yfinance
    5. Update current_price and unrealised_pnl for each paper trade
    6. Update current_price and current_value for each portfolio position
    7. Flag trades where last_price_update > 48 hours as stale
    8. Log results

    Args:
        event: EventBridge event (not used).
        context: Lambda context (not used).

    Returns:
        Summary dict with counts of updates and any errors.
    """
    logger.info("Price updater started")
    now = _utcnow()

    # Step 1: Get all open paper trades
    trades_table = _get_dynamodb_table(PAPER_TRADES_TABLE_NAME)
    open_trades = _scan_open_paper_trades(trades_table)
    logger.info("Found %d open/stale paper trades", len(open_trades))

    # Step 2: Get all portfolio positions
    portfolio_table = _get_dynamodb_table(PORTFOLIO_TABLE_NAME)
    positions = _scan_portfolio_positions(portfolio_table)
    logger.info("Found %d portfolio positions", len(positions))

    # Step 3: Collect unique tickers
    tickers: set[str] = set()
    for trade in open_trades:
        ticker = trade.get("ticker")
        if ticker:
            tickers.add(ticker)
    for position in positions:
        # position_id is the ticker symbol (excluding CASH)
        position_id = position.get("position_id")
        if position_id and position_id != "CASH":
            tickers.add(position_id)

    logger.info("Unique tickers to update: %s", tickers)

    if not tickers:
        logger.info("No tickers to update. Exiting.")
        return {
            "statusCode": 200,
            "body": {
                "tickers_updated": 0,
                "trades_updated": 0,
                "positions_updated": 0,
                "stale_trades_flagged": 0,
                "errors": [],
            },
        }

    # Step 4: Fetch current prices
    prices = _fetch_current_prices(tickers)
    successful_tickers = {t for t, p in prices.items() if p is not None}
    failed_tickers = {t for t, p in prices.items() if p is None}

    if failed_tickers:
        logger.warning("Failed to fetch prices for: %s", failed_tickers)

    # Step 5: Update paper trades
    trades_updated = 0
    trade_errors: list[str] = []

    for trade in open_trades:
        ticker = trade.get("ticker")
        if not ticker or ticker not in successful_tickers:
            continue
        price = prices[ticker]
        try:
            _update_paper_trade_price(trades_table, trade, price, now)
            trades_updated += 1
        except Exception as e:
            error_msg = f"Failed to update trade {trade.get('trade_id')}: {e}"
            logger.error(error_msg)
            trade_errors.append(error_msg)

    # Step 6: Update portfolio positions
    positions_updated = 0
    position_errors: list[str] = []

    for position in positions:
        position_id = position.get("position_id")
        if not position_id or position_id not in successful_tickers:
            continue
        price = prices[position_id]
        try:
            _update_portfolio_position_price(portfolio_table, position, price, now)
            positions_updated += 1
        except Exception as e:
            error_msg = (
                f"Failed to update position {position_id} "
                f"for user {position.get('user_id')}: {e}"
            )
            logger.error(error_msg)
            position_errors.append(error_msg)

    # Step 7: Flag stale trades (last_price_update > 48 hours ago)
    stale_threshold = now - timedelta(hours=STALE_THRESHOLD_HOURS)
    stale_trades_flagged = 0

    for trade in open_trades:
        trade_id = trade.get("trade_id")
        ticker = trade.get("ticker")

        # If the trade was just updated successfully, skip stale check
        if ticker in successful_tickers:
            continue

        # Check if last_price_update exceeds threshold
        last_update_str = trade.get("last_price_update")
        if last_update_str:
            try:
                last_update = datetime.fromisoformat(last_update_str)
                if last_update < stale_threshold:
                    _flag_trade_as_stale(trades_table, trade_id)
                    stale_trades_flagged += 1
                    logger.info(
                        "Flagged trade %s (%s) as stale - last update: %s",
                        trade_id,
                        ticker,
                        last_update_str,
                    )
            except (ValueError, TypeError) as e:
                logger.warning(
                    "Could not parse last_price_update for trade %s: %s",
                    trade_id,
                    e,
                )

    # Step 8: Log results
    all_errors = (
        [f"Price fetch failed: {t}" for t in failed_tickers]
        + trade_errors
        + position_errors
    )

    result = {
        "tickers_updated": len(successful_tickers),
        "trades_updated": trades_updated,
        "positions_updated": positions_updated,
        "stale_trades_flagged": stale_trades_flagged,
        "errors": all_errors,
    }

    logger.info(
        "Price updater completed: %d tickers updated, %d trades updated, "
        "%d positions updated, %d stale trades flagged, %d errors",
        len(successful_tickers),
        trades_updated,
        positions_updated,
        stale_trades_flagged,
        len(all_errors),
    )

    return {"statusCode": 200, "body": result}
