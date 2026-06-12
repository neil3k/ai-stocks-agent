"""Unit tests for the price-updater Lambda handler.

Tests the EventBridge-triggered handler that updates current prices for all
open paper trades and portfolio positions, and flags stale trades.

Requirements: 6.3, 6.5
"""

import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import boto3
import pytest
from moto import mock_aws

from src.handlers.price_updater import (
    STALE_THRESHOLD_HOURS,
    _fetch_current_prices,
    _flag_trade_as_stale,
    _scan_open_paper_trades,
    _scan_portfolio_positions,
    _update_paper_trade_price,
    _update_portfolio_position_price,
    handler,
)


@pytest.fixture
def eventbridge_event():
    """Create a minimal EventBridge scheduled event."""
    return {
        "version": "0",
        "id": "12345678-1234-1234-1234-123456789012",
        "detail-type": "Scheduled Event",
        "source": "aws.events",
        "account": "123456789012",
        "time": "2024-01-15T08:00:00Z",
        "region": "us-east-1",
        "resources": [
            "arn:aws:events:us-east-1:123456789012:rule/price-updater-rule"
        ],
        "detail": {},
    }


@pytest.fixture
def setup_tables():
    """Create mocked DynamoDB PaperTrades and Portfolio tables."""
    with mock_aws():
        os.environ["PAPER_TRADES_TABLE_NAME"] = "PaperTrades"
        os.environ["PORTFOLIO_TABLE_NAME"] = "Portfolio"
        os.environ["AWS_DEFAULT_REGION"] = "us-east-1"
        os.environ["AWS_ACCESS_KEY_ID"] = "testing"
        os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"

        dynamodb = boto3.resource("dynamodb", region_name="us-east-1")

        # Create PaperTrades table
        trades_table = dynamodb.create_table(
            TableName="PaperTrades",
            KeySchema=[
                {"AttributeName": "trade_id", "KeyType": "HASH"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "trade_id", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )

        # Create Portfolio table
        portfolio_table = dynamodb.create_table(
            TableName="Portfolio",
            KeySchema=[
                {"AttributeName": "user_id", "KeyType": "HASH"},
                {"AttributeName": "position_id", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "user_id", "AttributeType": "S"},
                {"AttributeName": "position_id", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )

        yield trades_table, portfolio_table


class TestHandler:
    """Tests for the price-updater Lambda handler."""

    @patch("src.handlers.price_updater._fetch_current_prices")
    def test_returns_200_with_no_open_trades_or_positions(
        self, mock_fetch, eventbridge_event, setup_tables
    ):
        """Handler returns success with zero counts when no data exists."""
        mock_fetch.return_value = {}

        response = handler(eventbridge_event, None)

        assert response["statusCode"] == 200
        body = response["body"]
        assert body["tickers_updated"] == 0
        assert body["trades_updated"] == 0
        assert body["positions_updated"] == 0
        assert body["stale_trades_flagged"] == 0
        assert body["errors"] == []

    @patch("src.handlers.price_updater._fetch_current_prices")
    def test_updates_open_paper_trade_prices(
        self, mock_fetch, eventbridge_event, setup_tables
    ):
        """Handler updates current_price and unrealised_pnl for open trades."""
        trades_table, _ = setup_tables

        # Add an open paper trade
        trades_table.put_item(
            Item={
                "trade_id": "trade-001",
                "user_id": "user-1",
                "ticker": "AAPL",
                "entry_price": Decimal("150.00"),
                "quantity": Decimal("0.05"),
                "current_price": Decimal("150.00"),
                "unrealised_pnl": Decimal("0.00"),
                "status": "open",
                "last_price_update": "2024-01-14T08:00:00+00:00",
            }
        )

        mock_fetch.return_value = {"AAPL": 160.0}

        response = handler(eventbridge_event, None)

        assert response["statusCode"] == 200
        body = response["body"]
        assert body["trades_updated"] == 1
        assert body["tickers_updated"] == 1

        # Verify DynamoDB was updated
        item = trades_table.get_item(Key={"trade_id": "trade-001"})["Item"]
        assert float(item["current_price"]) == 160.0
        # unrealised_pnl = (160 - 150) * 0.05 = 0.5
        assert float(item["unrealised_pnl"]) == 0.5
        assert item["status"] == "open"

    @patch("src.handlers.price_updater._fetch_current_prices")
    def test_updates_portfolio_positions(
        self, mock_fetch, eventbridge_event, setup_tables
    ):
        """Handler updates current_price, current_value, and unrealised_pnl for positions."""
        _, portfolio_table = setup_tables

        # Add a portfolio position
        portfolio_table.put_item(
            Item={
                "user_id": "user-1",
                "position_id": "VWRL.L",
                "quantity": Decimal("0.1"),
                "average_cost": Decimal("90.00"),
                "current_price": Decimal("90.00"),
                "current_value": Decimal("9.00"),
                "unrealised_pnl": Decimal("0.00"),
                "last_updated": "2024-01-14T08:00:00+00:00",
            }
        )

        mock_fetch.return_value = {"VWRL.L": 95.0}

        response = handler(eventbridge_event, None)

        assert response["statusCode"] == 200
        body = response["body"]
        assert body["positions_updated"] == 1

        # Verify DynamoDB was updated
        item = portfolio_table.get_item(
            Key={"user_id": "user-1", "position_id": "VWRL.L"}
        )["Item"]
        assert float(item["current_price"]) == 95.0
        # current_value = 0.1 * 95.0 = 9.5
        assert float(item["current_value"]) == 9.5
        # unrealised_pnl = (95 - 90) * 0.1 = 0.5
        assert float(item["unrealised_pnl"]) == 0.5

    @patch("src.handlers.price_updater._fetch_current_prices")
    def test_flags_stale_trades_when_price_fetch_fails(
        self, mock_fetch, eventbridge_event, setup_tables
    ):
        """Trades where price fetch fails and last update > 48h are flagged stale."""
        trades_table, _ = setup_tables

        # Add a trade with a last_price_update older than 48 hours
        old_time = (
            datetime.now(timezone.utc) - timedelta(hours=50)
        ).isoformat()

        trades_table.put_item(
            Item={
                "trade_id": "trade-stale",
                "user_id": "user-1",
                "ticker": "OLD_TICKER",
                "entry_price": Decimal("100.00"),
                "quantity": Decimal("0.1"),
                "current_price": Decimal("100.00"),
                "unrealised_pnl": Decimal("0.00"),
                "status": "open",
                "last_price_update": old_time,
            }
        )

        # Price fetch fails for this ticker
        mock_fetch.return_value = {"OLD_TICKER": None}

        response = handler(eventbridge_event, None)

        assert response["statusCode"] == 200
        body = response["body"]
        assert body["stale_trades_flagged"] == 1

        # Verify trade is now flagged as stale
        item = trades_table.get_item(Key={"trade_id": "trade-stale"})["Item"]
        assert item["status"] == "stale"

    @patch("src.handlers.price_updater._fetch_current_prices")
    def test_does_not_flag_recently_updated_trades_as_stale(
        self, mock_fetch, eventbridge_event, setup_tables
    ):
        """Trades with recent updates are not flagged stale even if price fetch fails."""
        trades_table, _ = setup_tables

        # Add a trade with a last_price_update within 48 hours
        recent_time = (
            datetime.now(timezone.utc) - timedelta(hours=24)
        ).isoformat()

        trades_table.put_item(
            Item={
                "trade_id": "trade-recent",
                "user_id": "user-1",
                "ticker": "RECENT_TICKER",
                "entry_price": Decimal("100.00"),
                "quantity": Decimal("0.1"),
                "current_price": Decimal("100.00"),
                "unrealised_pnl": Decimal("0.00"),
                "status": "open",
                "last_price_update": recent_time,
            }
        )

        mock_fetch.return_value = {"RECENT_TICKER": None}

        response = handler(eventbridge_event, None)

        assert response["statusCode"] == 200
        body = response["body"]
        assert body["stale_trades_flagged"] == 0

        # Trade should still be open
        item = trades_table.get_item(Key={"trade_id": "trade-recent"})["Item"]
        assert item["status"] == "open"

    @patch("src.handlers.price_updater._fetch_current_prices")
    def test_handles_multiple_tickers(
        self, mock_fetch, eventbridge_event, setup_tables
    ):
        """Handler processes multiple tickers from trades and positions."""
        trades_table, portfolio_table = setup_tables

        # Add trades with different tickers
        trades_table.put_item(
            Item={
                "trade_id": "trade-aapl",
                "user_id": "user-1",
                "ticker": "AAPL",
                "entry_price": Decimal("150.00"),
                "quantity": Decimal("0.01"),
                "current_price": Decimal("150.00"),
                "unrealised_pnl": Decimal("0.00"),
                "status": "open",
                "last_price_update": "2024-01-14T08:00:00+00:00",
            }
        )
        trades_table.put_item(
            Item={
                "trade_id": "trade-msft",
                "user_id": "user-1",
                "ticker": "MSFT",
                "entry_price": Decimal("380.00"),
                "quantity": Decimal("0.005"),
                "current_price": Decimal("380.00"),
                "unrealised_pnl": Decimal("0.00"),
                "status": "open",
                "last_price_update": "2024-01-14T08:00:00+00:00",
            }
        )

        # Add a portfolio position with a different ticker
        portfolio_table.put_item(
            Item={
                "user_id": "user-1",
                "position_id": "VWRL.L",
                "quantity": Decimal("0.05"),
                "average_cost": Decimal("90.00"),
                "current_price": Decimal("90.00"),
                "current_value": Decimal("4.50"),
                "unrealised_pnl": Decimal("0.00"),
                "last_updated": "2024-01-14T08:00:00+00:00",
            }
        )

        mock_fetch.return_value = {
            "AAPL": 155.0,
            "MSFT": 400.0,
            "VWRL.L": 92.0,
        }

        response = handler(eventbridge_event, None)

        assert response["statusCode"] == 200
        body = response["body"]
        assert body["tickers_updated"] == 3
        assert body["trades_updated"] == 2
        assert body["positions_updated"] == 1

    @patch("src.handlers.price_updater._fetch_current_prices")
    def test_continues_on_individual_ticker_failure(
        self, mock_fetch, eventbridge_event, setup_tables
    ):
        """Handler continues updating other tickers when one fails."""
        trades_table, _ = setup_tables

        trades_table.put_item(
            Item={
                "trade_id": "trade-aapl",
                "user_id": "user-1",
                "ticker": "AAPL",
                "entry_price": Decimal("150.00"),
                "quantity": Decimal("0.01"),
                "current_price": Decimal("150.00"),
                "unrealised_pnl": Decimal("0.00"),
                "status": "open",
                "last_price_update": "2024-01-14T08:00:00+00:00",
            }
        )
        trades_table.put_item(
            Item={
                "trade_id": "trade-bad",
                "user_id": "user-1",
                "ticker": "BAD_TICKER",
                "entry_price": Decimal("50.00"),
                "quantity": Decimal("0.1"),
                "current_price": Decimal("50.00"),
                "unrealised_pnl": Decimal("0.00"),
                "status": "open",
                "last_price_update": "2024-01-14T08:00:00+00:00",
            }
        )

        # One ticker succeeds, one fails
        mock_fetch.return_value = {"AAPL": 155.0, "BAD_TICKER": None}

        response = handler(eventbridge_event, None)

        assert response["statusCode"] == 200
        body = response["body"]
        assert body["tickers_updated"] == 1
        assert body["trades_updated"] == 1
        assert "Price fetch failed: BAD_TICKER" in body["errors"]

    @patch("src.handlers.price_updater._fetch_current_prices")
    def test_excludes_cash_from_portfolio_updates(
        self, mock_fetch, eventbridge_event, setup_tables
    ):
        """Portfolio CASH position is not treated as a ticker to update."""
        _, portfolio_table = setup_tables

        # Add CASH position
        portfolio_table.put_item(
            Item={
                "user_id": "user-1",
                "position_id": "CASH",
                "current_value": Decimal("5.00"),
            }
        )

        mock_fetch.return_value = {}

        response = handler(eventbridge_event, None)

        assert response["statusCode"] == 200
        body = response["body"]
        assert body["positions_updated"] == 0

    @patch("src.handlers.price_updater._fetch_current_prices")
    def test_stale_trade_reactivated_on_successful_update(
        self, mock_fetch, eventbridge_event, setup_tables
    ):
        """A previously stale trade is set back to 'open' when price updates successfully."""
        trades_table, _ = setup_tables

        trades_table.put_item(
            Item={
                "trade_id": "trade-stale-reactivate",
                "user_id": "user-1",
                "ticker": "AAPL",
                "entry_price": Decimal("150.00"),
                "quantity": Decimal("0.01"),
                "current_price": Decimal("148.00"),
                "unrealised_pnl": Decimal("-0.02"),
                "status": "stale",
                "last_price_update": (
                    datetime.now(timezone.utc) - timedelta(hours=60)
                ).isoformat(),
            }
        )

        mock_fetch.return_value = {"AAPL": 155.0}

        response = handler(eventbridge_event, None)

        assert response["statusCode"] == 200
        body = response["body"]
        assert body["trades_updated"] == 1

        # Verify it's now open again
        item = trades_table.get_item(
            Key={"trade_id": "trade-stale-reactivate"}
        )["Item"]
        assert item["status"] == "open"
        assert float(item["current_price"]) == 155.0


class TestScanOpenPaperTrades:
    """Tests for _scan_open_paper_trades helper."""

    def test_returns_open_trades(self, setup_tables):
        """Returns trades with status 'open'."""
        trades_table, _ = setup_tables

        trades_table.put_item(
            Item={
                "trade_id": "open-1",
                "ticker": "AAPL",
                "status": "open",
            }
        )
        trades_table.put_item(
            Item={
                "trade_id": "closed-1",
                "ticker": "MSFT",
                "status": "closed",
            }
        )

        result = _scan_open_paper_trades(trades_table)

        assert len(result) == 1
        assert result[0]["trade_id"] == "open-1"

    def test_returns_stale_trades(self, setup_tables):
        """Returns trades with status 'stale' (can be re-activated)."""
        trades_table, _ = setup_tables

        trades_table.put_item(
            Item={
                "trade_id": "stale-1",
                "ticker": "AAPL",
                "status": "stale",
            }
        )

        result = _scan_open_paper_trades(trades_table)

        assert len(result) == 1
        assert result[0]["trade_id"] == "stale-1"

    def test_excludes_closed_trades(self, setup_tables):
        """Does not return trades with status 'closed'."""
        trades_table, _ = setup_tables

        trades_table.put_item(
            Item={
                "trade_id": "closed-1",
                "ticker": "AAPL",
                "status": "closed",
            }
        )

        result = _scan_open_paper_trades(trades_table)

        assert len(result) == 0

    def test_returns_empty_list_for_no_trades(self, setup_tables):
        """Returns empty list when table has no matching trades."""
        trades_table, _ = setup_tables

        result = _scan_open_paper_trades(trades_table)

        assert result == []


class TestScanPortfolioPositions:
    """Tests for _scan_portfolio_positions helper."""

    def test_returns_positions_excluding_cash(self, setup_tables):
        """Returns all positions except CASH."""
        _, portfolio_table = setup_tables

        portfolio_table.put_item(
            Item={
                "user_id": "user-1",
                "position_id": "AAPL",
                "quantity": Decimal("0.01"),
            }
        )
        portfolio_table.put_item(
            Item={
                "user_id": "user-1",
                "position_id": "CASH",
                "current_value": Decimal("5.00"),
            }
        )

        result = _scan_portfolio_positions(portfolio_table)

        assert len(result) == 1
        assert result[0]["position_id"] == "AAPL"

    def test_returns_empty_list_for_cash_only(self, setup_tables):
        """Returns empty list when only CASH position exists."""
        _, portfolio_table = setup_tables

        portfolio_table.put_item(
            Item={
                "user_id": "user-1",
                "position_id": "CASH",
                "current_value": Decimal("10.00"),
            }
        )

        result = _scan_portfolio_positions(portfolio_table)

        assert result == []


class TestFetchCurrentPrices:
    """Tests for _fetch_current_prices helper."""

    @patch("yfinance.Ticker")
    def test_fetches_price_from_current_price_field(self, mock_ticker_cls):
        """Uses currentPrice field when available."""
        mock_ticker = MagicMock()
        mock_ticker.info = {"currentPrice": 155.50}
        mock_ticker_cls.return_value = mock_ticker

        result = _fetch_current_prices({"AAPL"})

        assert result == {"AAPL": 155.50}

    @patch("yfinance.Ticker")
    def test_falls_back_to_regular_market_price(self, mock_ticker_cls):
        """Uses regularMarketPrice when currentPrice is unavailable."""
        mock_ticker = MagicMock()
        mock_ticker.info = {"regularMarketPrice": 155.0}
        mock_ticker_cls.return_value = mock_ticker

        result = _fetch_current_prices({"AAPL"})

        assert result == {"AAPL": 155.0}

    @patch("yfinance.Ticker")
    def test_falls_back_to_previous_close(self, mock_ticker_cls):
        """Uses previousClose when other price fields are unavailable."""
        mock_ticker = MagicMock()
        mock_ticker.info = {"previousClose": 154.0}
        mock_ticker_cls.return_value = mock_ticker

        result = _fetch_current_prices({"AAPL"})

        assert result == {"AAPL": 154.0}

    @patch("yfinance.Ticker")
    def test_returns_none_when_no_price_available(self, mock_ticker_cls):
        """Returns None for ticker when no price field is available."""
        mock_ticker = MagicMock()
        mock_ticker.info = {}
        mock_ticker_cls.return_value = mock_ticker

        result = _fetch_current_prices({"AAPL"})

        assert result == {"AAPL": None}

    @patch("yfinance.Ticker")
    def test_returns_none_on_exception(self, mock_ticker_cls):
        """Returns None for ticker when yfinance raises an exception."""
        mock_ticker_cls.side_effect = Exception("Network error")

        result = _fetch_current_prices({"AAPL"})

        assert result == {"AAPL": None}

    @patch("yfinance.Ticker")
    def test_handles_multiple_tickers_independently(self, mock_ticker_cls):
        """Each ticker is fetched independently; one failure doesn't affect others."""
        def ticker_side_effect(symbol):
            mock_t = MagicMock()
            if symbol == "AAPL":
                mock_t.info = {"currentPrice": 155.0}
            elif symbol == "BAD":
                raise Exception("Not found")
            elif symbol == "MSFT":
                mock_t.info = {"currentPrice": 400.0}
            return mock_t

        mock_ticker_cls.side_effect = ticker_side_effect

        result = _fetch_current_prices({"AAPL", "BAD", "MSFT"})

        assert result["AAPL"] == 155.0
        assert result["BAD"] is None
        assert result["MSFT"] == 400.0


class TestUpdatePaperTradePrice:
    """Tests for _update_paper_trade_price helper."""

    def test_updates_trade_with_correct_pnl(self, setup_tables):
        """Updates trade price and calculates correct unrealised PnL."""
        trades_table, _ = setup_tables
        now = datetime.now(timezone.utc)

        trades_table.put_item(
            Item={
                "trade_id": "trade-1",
                "ticker": "AAPL",
                "entry_price": Decimal("150.00"),
                "quantity": Decimal("0.1"),
                "status": "open",
            }
        )

        trade = {
            "trade_id": "trade-1",
            "entry_price": Decimal("150.00"),
            "quantity": Decimal("0.1"),
        }

        _update_paper_trade_price(trades_table, trade, 160.0, now)

        item = trades_table.get_item(Key={"trade_id": "trade-1"})["Item"]
        assert float(item["current_price"]) == 160.0
        # (160 - 150) * 0.1 = 1.0
        assert float(item["unrealised_pnl"]) == 1.0
        assert item["status"] == "open"
        assert item["last_price_update"] == now.isoformat()

    def test_handles_negative_pnl(self, setup_tables):
        """Correctly calculates negative unrealised PnL."""
        trades_table, _ = setup_tables
        now = datetime.now(timezone.utc)

        trades_table.put_item(
            Item={
                "trade_id": "trade-loss",
                "ticker": "AAPL",
                "entry_price": Decimal("150.00"),
                "quantity": Decimal("0.1"),
                "status": "open",
            }
        )

        trade = {
            "trade_id": "trade-loss",
            "entry_price": Decimal("150.00"),
            "quantity": Decimal("0.1"),
        }

        _update_paper_trade_price(trades_table, trade, 140.0, now)

        item = trades_table.get_item(Key={"trade_id": "trade-loss"})["Item"]
        assert float(item["current_price"]) == 140.0
        # (140 - 150) * 0.1 = -1.0
        assert float(item["unrealised_pnl"]) == -1.0


class TestFlagTradeAsStale:
    """Tests for _flag_trade_as_stale helper."""

    def test_sets_status_to_stale(self, setup_tables):
        """Marks trade status as stale."""
        trades_table, _ = setup_tables

        trades_table.put_item(
            Item={
                "trade_id": "trade-to-stale",
                "ticker": "AAPL",
                "status": "open",
            }
        )

        _flag_trade_as_stale(trades_table, "trade-to-stale")

        item = trades_table.get_item(Key={"trade_id": "trade-to-stale"})["Item"]
        assert item["status"] == "stale"


class TestUpdatePortfolioPositionPrice:
    """Tests for _update_portfolio_position_price helper."""

    def test_updates_position_values_correctly(self, setup_tables):
        """Updates position price, value, and PnL."""
        _, portfolio_table = setup_tables
        now = datetime.now(timezone.utc)

        portfolio_table.put_item(
            Item={
                "user_id": "user-1",
                "position_id": "VWRL.L",
                "quantity": Decimal("0.1"),
                "average_cost": Decimal("90.00"),
                "current_price": Decimal("90.00"),
                "current_value": Decimal("9.00"),
                "unrealised_pnl": Decimal("0.00"),
            }
        )

        position = {
            "user_id": "user-1",
            "position_id": "VWRL.L",
            "quantity": Decimal("0.1"),
            "average_cost": Decimal("90.00"),
        }

        _update_portfolio_position_price(portfolio_table, position, 95.0, now)

        item = portfolio_table.get_item(
            Key={"user_id": "user-1", "position_id": "VWRL.L"}
        )["Item"]
        assert float(item["current_price"]) == 95.0
        # current_value = 0.1 * 95.0 = 9.5
        assert float(item["current_value"]) == 9.5
        # unrealised_pnl = (95 - 90) * 0.1 = 0.5
        assert float(item["unrealised_pnl"]) == 0.5
        assert item["last_updated"] == now.isoformat()

    def test_handles_loss_position(self, setup_tables):
        """Correctly calculates negative PnL for losing position."""
        _, portfolio_table = setup_tables
        now = datetime.now(timezone.utc)

        portfolio_table.put_item(
            Item={
                "user_id": "user-1",
                "position_id": "MSFT",
                "quantity": Decimal("0.005"),
                "average_cost": Decimal("400.00"),
                "current_price": Decimal("400.00"),
                "current_value": Decimal("2.00"),
                "unrealised_pnl": Decimal("0.00"),
            }
        )

        position = {
            "user_id": "user-1",
            "position_id": "MSFT",
            "quantity": Decimal("0.005"),
            "average_cost": Decimal("400.00"),
        }

        _update_portfolio_position_price(portfolio_table, position, 380.0, now)

        item = portfolio_table.get_item(
            Key={"user_id": "user-1", "position_id": "MSFT"}
        )["Item"]
        assert float(item["current_price"]) == 380.0
        # current_value = 0.005 * 380 = 1.9
        assert float(item["current_value"]) == 1.9
        # unrealised_pnl = (380 - 400) * 0.005 = -0.1
        assert float(item["unrealised_pnl"]) == -0.1


class TestStalenessThreshold:
    """Tests verifying the 48-hour staleness threshold."""

    def test_stale_threshold_is_48_hours(self):
        """The stale threshold constant is 48 hours as per requirement 6.5."""
        assert STALE_THRESHOLD_HOURS == 48

    @patch("src.handlers.price_updater._utcnow")
    @patch("src.handlers.price_updater._fetch_current_prices")
    def test_trade_at_exactly_48_hours_is_not_stale(
        self, mock_fetch, mock_utcnow, eventbridge_event, setup_tables
    ):
        """Trade with last_price_update exactly 48 hours ago is NOT stale.

        The handler uses `<` comparison, so exactly 48h means NOT stale.
        We mock _utcnow to eliminate timing drift between test and handler.
        """
        trades_table, _ = setup_tables

        fixed_now = datetime(2024, 6, 15, 12, 0, 0, tzinfo=timezone.utc)
        mock_utcnow.return_value = fixed_now

        # Set last update to exactly 48 hours before fixed_now
        boundary_time = (fixed_now - timedelta(hours=48)).isoformat()

        trades_table.put_item(
            Item={
                "trade_id": "trade-boundary",
                "user_id": "user-1",
                "ticker": "BOUNDARY",
                "entry_price": Decimal("100.00"),
                "quantity": Decimal("0.1"),
                "current_price": Decimal("100.00"),
                "unrealised_pnl": Decimal("0.00"),
                "status": "open",
                "last_price_update": boundary_time,
            }
        )

        mock_fetch.return_value = {"BOUNDARY": None}

        response = handler(eventbridge_event, None)

        # At exactly 48 hours, the trade is NOT stale (need > 48 hours)
        body = response["body"]
        assert body["stale_trades_flagged"] == 0

    @patch("src.handlers.price_updater._fetch_current_prices")
    def test_trade_at_49_hours_is_stale(
        self, mock_fetch, eventbridge_event, setup_tables
    ):
        """Trade with last_price_update 49 hours ago IS stale."""
        trades_table, _ = setup_tables

        old_time = (
            datetime.now(timezone.utc) - timedelta(hours=49)
        ).isoformat()

        trades_table.put_item(
            Item={
                "trade_id": "trade-old",
                "user_id": "user-1",
                "ticker": "OLD",
                "entry_price": Decimal("100.00"),
                "quantity": Decimal("0.1"),
                "current_price": Decimal("100.00"),
                "unrealised_pnl": Decimal("0.00"),
                "status": "open",
                "last_price_update": old_time,
            }
        )

        mock_fetch.return_value = {"OLD": None}

        response = handler(eventbridge_event, None)

        body = response["body"]
        assert body["stale_trades_flagged"] == 1
