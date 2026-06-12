"""Unit tests for the api-performance Lambda handler.

Tests the GET /performance endpoint including:
- Successful response with trade data
- Empty trades (no history)
- Correct computation of metrics (return, win rate, holding days, counts)
- Error handling for DynamoDB failures
- Retry logic for transient errors
"""

import json
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError

from src.handlers.api_performance import (
    _compute_performance,
    _query_user_trades,
    handler,
)
from src.handlers.utils import get_user_id


# --- Fixtures ---


def _make_event(user_id: str = "test-user-123") -> dict:
    """Create a minimal API Gateway proxy event."""
    return {
        "requestContext": {
            "authorizer": {
                "claims": {"sub": user_id}
            }
        },
        "httpMethod": "GET",
        "path": "/performance",
    }


def _make_trade(
    status: str = "closed",
    entry_price: float = 10.0,
    exit_price: float = 12.0,
    quantity: float = 1.0,
    entry_date: str = "2024-01-01T00:00:00+00:00",
    exit_date: str = "2024-02-15T00:00:00+00:00",
    realised_pnl: float = 2.0,
) -> dict:
    """Create a paper trade record dict as returned from DynamoDB."""
    trade = {
        "trade_id": "trade-001",
        "user_id": "test-user-123",
        "recommendation_id": "rec-001",
        "ticker": "AAPL",
        "entry_price": entry_price,
        "quantity": quantity,
        "entry_date": entry_date,
        "current_price": exit_price if status == "closed" else entry_price + 1,
        "status": status,
        "last_price_update": "2024-02-15T00:00:00+00:00",
    }
    if status == "closed":
        trade["exit_price"] = exit_price
        trade["exit_date"] = exit_date
        trade["realised_pnl"] = realised_pnl
        trade["unrealised_pnl"] = 0.0
    else:
        trade["exit_price"] = None
        trade["exit_date"] = None
        trade["realised_pnl"] = None
        trade["unrealised_pnl"] = (trade["current_price"] - entry_price) * quantity
    return trade


# --- Tests for _compute_performance ---


class TestComputePerformance:
    """Tests for the _compute_performance function."""

    def test_empty_trades(self):
        """No trades should return zero metrics."""
        result = _compute_performance([])
        assert result == {
            "total_return_gbp": 0.0,
            "total_return_pct": 0.0,
            "win_rate_pct": 0.0,
            "average_holding_days": 0.0,
            "closed_trades": 0,
            "open_trades": 0,
            "stale_trades": 0,
        }

    def test_single_winning_closed_trade(self):
        """Single winning closed trade should compute correct metrics."""
        trade = _make_trade(
            status="closed",
            entry_price=10.0,
            exit_price=12.0,
            quantity=2.0,
            entry_date="2024-01-01T00:00:00+00:00",
            exit_date="2024-01-31T00:00:00+00:00",
            realised_pnl=4.0,  # (12-10)*2
        )
        result = _compute_performance([trade])

        assert result["total_return_gbp"] == 4.0
        # total_cost = 10.0 * 2.0 = 20.0, return_pct = (4/20)*100 = 20.0
        assert result["total_return_pct"] == 20.0
        assert result["win_rate_pct"] == 100.0
        # 30 days holding
        assert result["average_holding_days"] == 30.0
        assert result["closed_trades"] == 1
        assert result["open_trades"] == 0
        assert result["stale_trades"] == 0

    def test_single_losing_closed_trade(self):
        """Single losing closed trade should have 0% win rate."""
        trade = _make_trade(
            status="closed",
            entry_price=10.0,
            exit_price=8.0,
            quantity=1.0,
            realised_pnl=-2.0,
        )
        result = _compute_performance([trade])

        assert result["total_return_gbp"] == -2.0
        assert result["win_rate_pct"] == 0.0
        assert result["closed_trades"] == 1

    def test_mixed_trades(self):
        """Mix of open, closed, and stale trades."""
        trades = [
            _make_trade(
                status="closed",
                entry_price=10.0,
                exit_price=15.0,
                quantity=1.0,
                realised_pnl=5.0,
                entry_date="2024-01-01T00:00:00+00:00",
                exit_date="2024-03-01T00:00:00+00:00",
            ),
            _make_trade(
                status="closed",
                entry_price=20.0,
                exit_price=18.0,
                quantity=1.0,
                realised_pnl=-2.0,
                entry_date="2024-02-01T00:00:00+00:00",
                exit_date="2024-03-01T00:00:00+00:00",
            ),
            _make_trade(status="open", entry_price=5.0, quantity=2.0),
            _make_trade(status="stale", entry_price=8.0, quantity=1.0),
        ]
        result = _compute_performance(trades)

        # total_return = 5.0 + (-2.0) = 3.0
        assert result["total_return_gbp"] == 3.0
        # 1 winner out of 2 closed = 50%
        assert result["win_rate_pct"] == 50.0
        assert result["closed_trades"] == 2
        assert result["open_trades"] == 1
        assert result["stale_trades"] == 1

    def test_only_open_trades(self):
        """Only open trades should give zero closed metrics."""
        trades = [
            _make_trade(status="open", entry_price=10.0, quantity=1.0),
            _make_trade(status="open", entry_price=20.0, quantity=2.0),
        ]
        result = _compute_performance(trades)

        assert result["total_return_gbp"] == 0.0
        assert result["total_return_pct"] == 0.0
        assert result["win_rate_pct"] == 0.0
        assert result["average_holding_days"] == 0.0
        assert result["closed_trades"] == 0
        assert result["open_trades"] == 2
        assert result["stale_trades"] == 0


# --- Tests for get_user_id ---


class TestGetUserId:
    """Tests for user ID extraction from events."""

    def test_extracts_user_id_from_claims(self):
        """Should extract sub from authorizer claims."""
        event = _make_event("user-abc")
        assert get_user_id(event) == "user-abc"

    def test_returns_default_when_no_authorizer(self):
        """Should return 'default' when no authorizer context exists."""
        event = {"requestContext": {}}
        assert get_user_id(event) == "default"

    def test_returns_default_when_no_request_context(self):
        """Should return 'default' when requestContext is missing."""
        event = {}
        assert get_user_id(event) == "default"


# --- Tests for handler ---


class TestHandler:
    """Integration tests for the performance handler."""

    @patch("src.handlers.api_performance._query_user_trades")
    def test_successful_response(self, mock_query):
        """Handler returns 200 with performance data."""
        mock_query.return_value = [
            _make_trade(
                status="closed",
                entry_price=10.0,
                exit_price=12.0,
                quantity=1.0,
                realised_pnl=2.0,
                entry_date="2024-01-01T00:00:00+00:00",
                exit_date="2024-01-31T00:00:00+00:00",
            ),
        ]

        event = _make_event("test-user")
        response = handler(event, None)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["total_return_gbp"] == 2.0
        assert body["win_rate_pct"] == 100.0
        assert body["closed_trades"] == 1
        assert body["open_trades"] == 0
        assert body["stale_trades"] == 0

    @patch("src.handlers.api_performance._query_user_trades")
    def test_empty_trades_response(self, mock_query):
        """Handler returns 200 with zero metrics when no trades exist."""
        mock_query.return_value = []

        event = _make_event("test-user")
        response = handler(event, None)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["total_return_gbp"] == 0.0
        assert body["closed_trades"] == 0

    @patch("src.handlers.api_performance._query_user_trades")
    def test_dynamodb_error_returns_500(self, mock_query):
        """Handler returns 500 on DynamoDB ClientError."""
        mock_query.side_effect = ClientError(
            {"Error": {"Code": "InternalServerError", "Message": "DynamoDB error"},
             "ResponseMetadata": {"HTTPStatusCode": 500}},
            "Query",
        )

        event = _make_event("test-user")
        response = handler(event, None)

        assert response["statusCode"] == 500
        body = json.loads(response["body"])
        assert body["error"] == "INTERNAL_ERROR"

    @patch("src.handlers.api_performance._query_user_trades")
    def test_unexpected_error_returns_500(self, mock_query):
        """Handler returns 500 on unexpected exceptions."""
        mock_query.side_effect = RuntimeError("something went wrong")

        event = _make_event("test-user")
        response = handler(event, None)

        assert response["statusCode"] == 500
        body = json.loads(response["body"])
        assert body["error"] == "INTERNAL_ERROR"

    @patch("src.handlers.api_performance._query_user_trades")
    def test_response_has_cors_headers(self, mock_query):
        """Response should include CORS headers."""
        mock_query.return_value = []

        event = _make_event("test-user")
        response = handler(event, None)

        assert "Access-Control-Allow-Origin" in response["headers"]
        assert response["headers"]["Content-Type"] == "application/json"

    @patch("src.handlers.api_performance._query_user_trades")
    def test_uses_default_user_when_no_claims(self, mock_query):
        """Handler uses 'default' user_id when no auth context is present."""
        mock_query.return_value = []

        event = {"requestContext": {}}
        response = handler(event, None)

        assert response["statusCode"] == 200
        mock_query.assert_called_once_with("default")


# --- Tests for retry logic ---


class TestRetryLogic:
    """Tests for the retry behavior in _query_user_trades."""

    @patch("src.handlers.api_performance.get_dynamodb_table")
    @patch("src.handlers.utils.time.sleep")
    def test_retries_on_transient_error(self, mock_sleep, mock_get_table):
        """Should retry on ProvisionedThroughputExceededException."""
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table

        # First call raises transient error, second succeeds
        throttle_error = ClientError(
            {
                "Error": {
                    "Code": "ProvisionedThroughputExceededException",
                    "Message": "Rate exceeded",
                },
                "ResponseMetadata": {"HTTPStatusCode": 400},
            },
            "Query",
        )
        mock_table.query.side_effect = [
            throttle_error,
            {"Items": [_make_trade(status="open")]},
        ]

        result = _query_user_trades("test-user")
        assert len(result) == 1
        assert mock_table.query.call_count == 2

    @patch("src.handlers.api_performance.get_dynamodb_table")
    @patch("src.handlers.utils.time.sleep")
    def test_exhausts_retries_on_persistent_error(self, mock_sleep, mock_get_table):
        """Should raise after exhausting all retries."""
        mock_table = MagicMock()
        mock_get_table.return_value = mock_table

        throttle_error = ClientError(
            {
                "Error": {
                    "Code": "ProvisionedThroughputExceededException",
                    "Message": "Rate exceeded",
                },
                "ResponseMetadata": {"HTTPStatusCode": 400},
            },
            "Query",
        )
        mock_table.query.side_effect = throttle_error

        with pytest.raises(ClientError):
            _query_user_trades("test-user")

        # max_retries=3 means 4 total attempts
        assert mock_table.query.call_count == 4
