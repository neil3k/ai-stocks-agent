"""Unit tests for the api-portfolio Lambda handler."""

import json
import os
from decimal import Decimal
from unittest.mock import patch

import boto3
import pytest
from moto import mock_aws

from src.handlers.api_portfolio import (
    _build_portfolio_response,
    _decimal_to_float,
    handler,
)


@pytest.fixture
def api_event():
    """Create a minimal API Gateway event with Cognito authorizer context."""
    return {
        "httpMethod": "GET",
        "path": "/portfolio",
        "requestContext": {
            "authorizer": {
                "claims": {
                    "sub": "test-user-123",
                    "email": "test@example.com",
                }
            }
        },
        "headers": {"Authorization": "Bearer fake-token"},
        "body": None,
    }


@pytest.fixture
def api_event_no_auth():
    """Create an API Gateway event without authorizer context."""
    return {
        "httpMethod": "GET",
        "path": "/portfolio",
        "requestContext": {},
        "headers": {},
        "body": None,
    }


@pytest.fixture
def setup_dynamodb():
    """Create a mocked DynamoDB Portfolio table."""
    with mock_aws():
        os.environ["PORTFOLIO_TABLE_NAME"] = "Portfolio"
        os.environ["AWS_DEFAULT_REGION"] = "us-east-1"
        os.environ["AWS_ACCESS_KEY_ID"] = "testing"
        os.environ["AWS_SECRET_ACCESS_KEY"] = "testing"

        dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
        table = dynamodb.create_table(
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
        yield table


class TestHandler:
    """Tests for the portfolio Lambda handler."""

    def test_returns_401_when_no_auth(self, api_event_no_auth):
        """Handler returns 401 when user_id cannot be extracted."""
        response = handler(api_event_no_auth, None)

        assert response["statusCode"] == 401
        body = json.loads(response["body"])
        assert body["error"] == "UNAUTHORIZED"

    def test_returns_200_with_empty_portfolio(self, api_event, setup_dynamodb):
        """Handler returns 200 with empty portfolio when no items exist."""
        response = handler(api_event, None)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])
        assert body["total_value"] == 0.0
        assert body["available_cash"] == 0.0
        assert body["overall_return_pct"] == 0.0
        assert body["positions"] == []

    def test_returns_200_with_positions_and_cash(self, api_event, setup_dynamodb):
        """Handler returns correct portfolio with positions and cash."""
        table = setup_dynamodb

        # Add cash item
        table.put_item(
            Item={
                "user_id": "test-user-123",
                "position_id": "CASH",
                "current_value": Decimal("5.25"),
            }
        )

        # Add a position
        table.put_item(
            Item={
                "user_id": "test-user-123",
                "position_id": "VWRL.L",
                "trading212_ticker": "VWRL_EQ",
                "quantity": Decimal("0.0512"),
                "average_cost": Decimal("4.85"),
                "current_price": Decimal("95.20"),
                "current_value": Decimal("4.87"),
                "unrealised_pnl": Decimal("0.02"),
                "last_updated": "2024-01-15T08:00:00Z",
            }
        )

        response = handler(api_event, None)

        assert response["statusCode"] == 200
        body = json.loads(response["body"])

        assert body["available_cash"] == 5.25
        assert body["total_value"] == 10.12  # 5.25 + 4.87
        assert len(body["positions"]) == 1

        position = body["positions"][0]
        assert position["ticker"] == "VWRL.L"
        assert position["trading212_ticker"] == "VWRL_EQ"
        assert position["quantity"] == 0.0512
        assert position["average_cost"] == 4.85
        assert position["current_price"] == 95.20
        assert position["current_value"] == 4.87
        assert position["unrealised_pnl"] == 0.02

    def test_returns_500_on_dynamodb_error(self, api_event):
        """Handler returns 500 when DynamoDB raises a non-retryable error."""
        os.environ["PORTFOLIO_TABLE_NAME"] = "NonExistentTable"

        with mock_aws():
            # Don't create the table - this will cause an error
            response = handler(api_event, None)

        assert response["statusCode"] == 500
        body = json.loads(response["body"])
        assert body["error"] == "INTERNAL_ERROR"

    def test_response_has_cors_headers(self, api_event_no_auth):
        """All responses include CORS headers."""
        response = handler(api_event_no_auth, None)

        assert "headers" in response
        assert response["headers"]["Content-Type"] == "application/json"
        assert "Access-Control-Allow-Origin" in response["headers"]


class TestBuildPortfolioResponse:
    """Tests for the _build_portfolio_response helper."""

    def test_empty_items_returns_zero_values(self):
        """Empty item list returns zeroed portfolio."""
        result = _build_portfolio_response([])

        assert result["total_value"] == 0.0
        assert result["available_cash"] == 0.0
        assert result["overall_return_pct"] == 0.0
        assert result["positions"] == []

    def test_cash_only(self):
        """Portfolio with only cash returns correct values."""
        items = [
            {
                "position_id": "CASH",
                "current_value": Decimal("10.00"),
            }
        ]

        result = _build_portfolio_response(items)

        assert result["available_cash"] == 10.0
        assert result["total_value"] == 10.0
        assert result["positions"] == []

    def test_positions_with_profit(self):
        """Positions with unrealised profit calculate correctly."""
        items = [
            {
                "position_id": "CASH",
                "current_value": Decimal("5.00"),
            },
            {
                "position_id": "AAPL",
                "trading212_ticker": "AAPL_US_EQ",
                "quantity": Decimal("0.01"),
                "average_cost": Decimal("170.00"),
                "current_price": Decimal("185.00"),
                "current_value": Decimal("1.85"),
                "unrealised_pnl": Decimal("0.15"),
            },
        ]

        result = _build_portfolio_response(items)

        assert result["available_cash"] == 5.0
        assert result["total_value"] == 6.85  # 5.0 + 1.85
        assert len(result["positions"]) == 1

        pos = result["positions"][0]
        assert pos["ticker"] == "AAPL"
        assert pos["unrealised_pnl"] == 0.15
        # PnL pct = 0.15 / (170.00 * 0.01) * 100 = 8.82%
        assert pos["unrealised_pnl_pct"] == 8.82

    def test_multiple_positions(self):
        """Multiple positions are all included in response."""
        items = [
            {
                "position_id": "CASH",
                "current_value": Decimal("3.00"),
            },
            {
                "position_id": "VWRL.L",
                "quantity": Decimal("0.05"),
                "average_cost": Decimal("90.00"),
                "current_price": Decimal("95.00"),
                "current_value": Decimal("4.75"),
                "unrealised_pnl": Decimal("0.25"),
            },
            {
                "position_id": "MSFT",
                "quantity": Decimal("0.005"),
                "average_cost": Decimal("380.00"),
                "current_price": Decimal("400.00"),
                "current_value": Decimal("2.00"),
                "unrealised_pnl": Decimal("0.10"),
            },
        ]

        result = _build_portfolio_response(items)

        assert result["available_cash"] == 3.0
        assert result["total_value"] == 9.75  # 3.0 + 4.75 + 2.0
        assert len(result["positions"]) == 2


class TestDecimalToFloat:
    """Tests for the _decimal_to_float helper."""

    def test_converts_decimal(self):
        assert _decimal_to_float(Decimal("3.14")) == 3.14

    def test_converts_int(self):
        assert _decimal_to_float(5) == 5.0

    def test_converts_none_to_zero(self):
        assert _decimal_to_float(None) == 0.0
